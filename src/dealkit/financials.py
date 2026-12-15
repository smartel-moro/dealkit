"""Turn raw EDGAR facts into LTM figures with provenance.

The hard part of comps is not the arithmetic, it is getting a clean
last-twelve-months (LTM) number out of filings that only report fiscal years
(10-K) and year-to-date periods (10-Q). The standard bridge is::

    LTM = latest fiscal year + current YTD - prior-year YTD

``ltm()`` implements that, with fallbacks (sum of four discrete quarters,
then the latest annual figure flagged as approximate) and tolerance for
52/53-week fiscal calendars.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from .models import Fact, Figure
from . import tags as T

ACCEPTED_FORMS = {
    "10-K", "10-K/A", "10-KT", "10-KT/A",
    "10-Q", "10-Q/A", "10-QT", "10-QT/A",
    "20-F", "20-F/A", "40-F", "40-F/A",
}

ANNUAL_MIN, ANNUAL_MAX = 350, 380      # days; 52/53-week years are 364/371
QUARTER_MIN, QUARTER_MAX = 80, 100
DATE_TOL_DAYS = 10                     # fiscal calendars drift a few days a year

FactsByTag = dict[str, list[Fact]]


# --- parsing ------------------------------------------------------------------

class UnsupportedFiler(ValueError):
    """No us-gaap facts in 10-K / 10-Q filings: typically a foreign private issuer
    reporting under IFRS on Form 20-F / 40-F, which dealkit does not read yet."""


def describe_filer(payload: dict) -> str:
    """'taxonomies: ifrs-full; forms: 20-F' for an UnsupportedFiler message."""
    from collections import Counter
    facts = payload.get("facts", {})
    taxonomies = sorted(k for k in facts if k not in ("dei", "ffd", "ecd"))   # cover-page / fee / comp noise
    forms = Counter(
        e.get("form") for tax in facts.values() for body in tax.values()
        for entries in body.get("units", {}).values() for e in entries
    )
    total = sum(forms.values()) or 1
    top = ", ".join(str(f) for f, n in forms.most_common(3) if n >= 0.02 * total)
    return f"taxonomies: {', '.join(taxonomies) or 'none'}; forms: {top or 'none'}"


def parse_companyfacts(payload: dict) -> FactsByTag:
    """Flatten EDGAR's companyfacts JSON into ``{tag: [Fact, ...]}``.

    Only us-gaap facts from periodic reports (10-K / 10-Q families) are kept;
    8-K earnings releases and the like are dropped.
    """
    out: FactsByTag = {}
    gaap = payload.get("facts", {}).get("us-gaap", {})
    for tag, body in gaap.items():
        for unit, entries in body.get("units", {}).items():
            for e in entries:
                if e.get("form") not in ACCEPTED_FORMS:
                    continue
                try:
                    fact = Fact(
                        tag=tag,
                        value=float(e["val"]),
                        end=date.fromisoformat(e["end"]),
                        start=date.fromisoformat(e["start"]) if e.get("start") else None,
                        form=e["form"],
                        filed=date.fromisoformat(e["filed"]),
                        accn=e.get("accn", ""),
                        fy=e.get("fy"),
                        fp=e.get("fp"),
                        unit=unit,
                    )
                except (KeyError, ValueError, TypeError):
                    continue
                out.setdefault(tag, []).append(fact)
    return out


# --- helpers ------------------------------------------------------------------

def _near(a: date, b: date, tol: int = DATE_TOL_DAYS) -> bool:
    return abs((a - b).days) <= tol


def _dedupe(facts: list[Fact]) -> list[Fact]:
    """One fact per (start, end) period: the most recently filed value wins.

    The same period shows up in several filings (the 10-Q that reported it,
    then the next year's comparative column). Taking the latest filing picks
    up restatements automatically.
    """
    best: dict[tuple, Fact] = {}
    for f in facts:
        key = (f.start, f.end)
        cur = best.get(key)
        if cur is None or (f.filed, f.accn) > (cur.filed, cur.accn):
            best[key] = f
    return list(best.values())


def _is_annual(f: Fact) -> bool:
    return ANNUAL_MIN <= f.duration_days <= ANNUAL_MAX


def _is_quarter(f: Fact) -> bool:
    return QUARTER_MIN <= f.duration_days <= QUARTER_MAX


# --- LTM --------------------------------------------------------------------------

@dataclass
class LTMResult:
    value: float
    start: date
    end: date
    method: str
    components: list[Fact] = field(default_factory=list)
    approximate: bool = False


def _pick_period_end(ends: list[date], as_of: Optional[date]) -> Optional[date]:
    if not ends:
        return None
    if as_of is None:
        return ends[-1]
    close = [e for e in ends if _near(e, as_of)]
    if close:
        return min(close, key=lambda e: abs((e - as_of).days))
    earlier = [e for e in ends if e <= as_of]
    return earlier[-1] if earlier else None


def _quarter_chain(flows: list[Fact], end: date) -> Optional[list[Fact]]:
    chain: list[Fact] = []
    cursor = end
    for _ in range(4):
        qs = [f for f in flows if _is_quarter(f) and _near(f.end, cursor, 7)]
        if not qs:
            return None
        q = max(qs, key=lambda f: f.filed)
        chain.append(q)
        cursor = q.start - timedelta(days=1)
    return list(reversed(chain))


def ltm(facts: list[Fact], as_of: Optional[date] = None) -> Optional[LTMResult]:
    """Last-twelve-months value for one tag's duration facts.

    ``as_of`` pins the period end (used for prior-year LTM in growth calcs);
    by default the most recent period is used.
    """
    flows = _dedupe([f for f in facts if not f.is_instant])
    if not flows:
        return None

    ends = sorted({f.end for f in flows})
    E = _pick_period_end(ends, as_of)
    if E is None:
        return None
    ending_at_E = [f for f in flows if f.end == E]

    # 1. A twelve-month fact ends exactly here: a 10-K fiscal year, or a
    #    trailing-twelve-month column some filers (Amazon) put in their 10-Q.
    annual_at_E = [f for f in ending_at_E if _is_annual(f)]
    if annual_at_E:
        a = max(annual_at_E, key=lambda f: f.filed)
        return LTMResult(a.value, a.start, a.end, _twelve_month_label(a), [a])

    # 2. FY + current YTD - prior YTD.
    ytds = [f for f in ending_at_E if f.duration_days < ANNUAL_MIN]
    if ytds:
        ytd = max(ytds, key=lambda f: f.duration_days)
        fy_candidates = [f for f in flows if _is_annual(f)
                         and _near(f.end, ytd.start - timedelta(days=1))]
        if fy_candidates:
            fy = max(fy_candidates, key=lambda f: f.filed)
            priors = [f for f in flows
                      if f.end < E
                      and _near(f.start, fy.start)
                      and abs(f.duration_days - ytd.duration_days) <= DATE_TOL_DAYS]
            if priors:
                p = max(priors, key=lambda f: f.filed)
                return LTMResult(
                    round(fy.value + ytd.value - p.value, 6),
                    p.end + timedelta(days=1), E,
                    f"LTM to {E}: FY{fy.end.year} ({fy.form}) + YTD to {ytd.end} "
                    f"({ytd.form}) - YTD to {p.end}",
                    [fy, ytd, p],
                )

    # 3. Four consecutive discrete quarters.
    chain = _quarter_chain(flows, E)
    if chain:
        return LTMResult(round(sum(f.value for f in chain), 6), chain[0].start, E,
                         f"LTM to {E}: sum of 4 quarters", chain)

    # 4. Give up on LTM: latest annual at or before E, flagged.
    annuals = [f for f in flows if _is_annual(f) and f.end <= E]
    if annuals:
        a = max(annuals, key=lambda f: (f.end, f.filed))
        return LTMResult(a.value, a.start, a.end,
                         f"{_twelve_month_label(a)}; LTM bridge unavailable",
                         [a], approximate=True)
    return None


def _twelve_month_label(f: Fact) -> str:
    if f.form.startswith("10-K"):
        return f"FY{f.end.year} annual ({f.form} filed {f.filed})"
    return f"Trailing twelve months to {f.end} as reported in {f.form} (filed {f.filed})"


def latest_period_fact(facts: list[Fact], as_of: Optional[date] = None) -> Optional[Fact]:
    """The most recent discrete-period duration fact (shortest duration ending
    at the latest period end). For averages such as weighted share counts,
    which must not be summed into an LTM."""
    flows = _dedupe([f for f in facts if not f.is_instant])
    if not flows:
        return None
    E = _pick_period_end(sorted({f.end for f in flows}), as_of)
    if E is None or _stale(E, as_of):
        return None
    return min((f for f in flows if f.end == E), key=lambda f: (f.duration_days, -f.filed.toordinal()))


# --- instants -----------------------------------------------------------------------

def latest_instant(facts: list[Fact], at: Optional[date] = None) -> Optional[Fact]:
    """Most recent balance-sheet fact (latest filing wins on ties).

    With ``at``, only facts dated within a few days of ``at`` qualify, so that
    components summed together come from the same balance sheet.
    """
    inst = [f for f in facts if f.is_instant]
    if at is not None:
        inst = [f for f in inst if _near(f.end, at, 7)]
    if not inst:
        return None
    return max(inst, key=lambda f: (f.end, f.filed, f.accn))


# --- resolution: spec -> Figure ---------------------------------------------------------

def _missing(spec: T.TagSpec, extra: str = "") -> Figure:
    note = f"no data for tags: {', '.join(spec.candidates)}"
    if extra:
        note = f"{extra}; {note}"
    return Figure(spec.metric, spec.label, None, spec.unit, status="missing", note=note)


MAX_STALE_DAYS = 400   # an anchored figure may lag the anchor by one fiscal year (annual-only tags), no more


def _stale(end: date, as_of: Optional[date]) -> bool:
    return as_of is not None and (as_of - end).days > MAX_STALE_DAYS


def resolve_flow(spec: T.TagSpec, facts: FactsByTag, as_of: Optional[date] = None) -> Figure:
    """LTM figure for a flow metric, trying each candidate tag in order.

    The freshest period wins; ties go to the higher-priority tag. With an
    ``as_of`` anchor, a tag whose latest data ends more than a fiscal year
    before it is ignored: a filer that stopped using a tag (Oracle dropped its
    pre-tax income tag in 2018) must not contribute a years-old number.
    """
    found: list[tuple[int, str, LTMResult]] = []
    stale: list[str] = []
    for i, tag in enumerate(spec.candidates):
        tag_facts = facts.get(tag)
        if not tag_facts:
            continue
        res = ltm(tag_facts, as_of=as_of)
        if res is None:
            continue
        if _stale(res.end, as_of):
            stale.append(f"{tag} (latest {res.end})")
            continue
        found.append((i, tag, res))
    best = max(found, key=lambda t: (t[2].end, not t[2].approximate, -t[0])) if found else None

    # A filer that switches between synonymous tags mid-year (Salesforce moved interest
    # expense from InterestExpenseDebt to InterestExpenseNonoperating in 2026) leaves no
    # single tag able to bridge the window. Only then, pool the equivalent tags; never
    # when one tag covers the window on its own, since synonyms can still differ in scope.
    if as_of is not None and spec.equivalent > 1 and (
            best is None or best[2].approximate or not _near(best[2].end, as_of)):
        pooled = [f for t in spec.candidates[:spec.equivalent] for f in facts.get(t, [])]
        res = ltm(pooled, as_of=as_of) if pooled else None
        if res is not None and _near(res.end, as_of) and not res.approximate:
            tags_used = sorted({c.tag for c in res.components})
            if len(tags_used) > 1:
                notes = [f"LTM bridged across equivalent tags ({' + '.join(tags_used)}): the filer switched tags"]
                if spec.note:
                    notes.append(spec.note)
                return Figure(
                    metric=spec.metric, label=spec.label, value=res.value, unit=spec.unit, tag=" + ".join(tags_used),
                    period_start=res.start, period_end=res.end, method=res.method,
                    forms=sorted({c.form for c in res.components}), filed=sorted({c.filed for c in res.components}),
                    accns=sorted({c.accn for c in res.components}), status="fallback", note="; ".join(notes),
                )

    if best is None:
        fig = _missing(spec)
        if stale:
            fig.note += f"; stale data ignored: {', '.join(stale)}"
        return fig

    i, tag, res = best
    is_fallback_tag = i >= spec.equivalent
    notes = []
    if is_fallback_tag:
        notes.append(f"fallback tag {tag} (preferred: {spec.candidates[0]})")
    if res.approximate:
        notes.append("LTM bridge unavailable; latest fiscal-year figure used")
    behind = as_of is not None and not _near(res.end, as_of)
    if behind:
        notes.append(f"period ends {res.end}, {(as_of - res.end).days} days before the LTM window ({as_of}); "
                     "the tag is missing from the latest filings")
    if spec.note:
        notes.append(spec.note)
    return Figure(
        metric=spec.metric, label=spec.label, value=res.value, unit=spec.unit, tag=tag,
        period_start=res.start, period_end=res.end, method=res.method,
        forms=sorted({c.form for c in res.components}),
        filed=sorted({c.filed for c in res.components}),
        accns=sorted({c.accn for c in res.components}),
        status="fallback" if (is_fallback_tag or res.approximate or behind) else "ok",
        note="; ".join(notes),
    )


def resolve_instant(spec: T.TagSpec, facts: FactsByTag, at: Optional[date] = None) -> Figure:
    found: list[tuple[int, Fact]] = []
    for i, tag in enumerate(spec.candidates):
        f = latest_instant(facts.get(tag, []), at=at)
        if f is not None:
            found.append((i, f))
    if not found:
        return _missing(spec)
    i, f = max(found, key=lambda t: (t[1].end, -t[0]))
    is_fallback_tag = i >= spec.equivalent
    note = f"fallback tag {f.tag} (preferred: {spec.candidates[0]})" if is_fallback_tag else ""
    return Figure(
        metric=spec.metric, label=spec.label, value=f.value, unit=spec.unit, tag=f.tag,
        period_end=f.end, method=f"balance sheet as of {f.end} ({f.form} filed {f.filed})",
        forms=[f.form], filed=[f.filed], accns=[f.accn],
        status="fallback" if is_fallback_tag else "ok", note=note,
    )


def _sum_parts(metric: str, label: str, parts: list[Figure], status: str, note: str) -> Figure:
    value = sum(p.value for p in parts)
    ends = [p.period_end for p in parts if p.period_end]
    if any(p.status == "fallback" for p in parts) and status == "ok":
        status = "fallback"
        note = "; ".join(filter(None, [note, "one or more components used a fallback tag"]))
    return Figure(
        metric=metric, label=label, value=value, unit="USD",
        tag=" + ".join(p.tag or "?" for p in parts),
        period_end=max(ends) if ends else None,
        method="sum of components: " + " + ".join(p.tag or "?" for p in parts),
        forms=sorted({f for p in parts for f in p.forms}),
        filed=sorted({d for p in parts for d in p.filed}),
        accns=sorted({a for p in parts for a in p.accns}),
        status=status, note=note,
    )


def resolve_da(facts: FactsByTag, as_of: Optional[date] = None) -> tuple[Figure, list[Figure]]:
    """Depreciation & amortization.

    Prefer a single combined tag. Microsoft and Alphabet only tag the pieces,
    so fall back to Depreciation + AmortizationOfIntangibleAssets, and finally
    to Depreciation alone (flagged: it understates D&A).
    """
    combined = resolve_flow(T.DEPRECIATION_AMORTIZATION, facts, as_of=as_of)
    if combined.value is not None:
        return combined, []

    dep = resolve_flow(T.DEPRECIATION_ONLY, facts, as_of=as_of)
    if dep.value is None:
        tried = T.DEPRECIATION_AMORTIZATION.candidates + T.DEPRECIATION_ONLY.candidates
        return Figure("depreciation_amortization", "D&A", None, "USD", status="missing",
                      note=f"no data for tags: {', '.join(tried)}"), []

    amort = resolve_flow(T.AMORTIZATION_ONLY, facts, as_of=dep.period_end)
    if amort.value is not None and amort.period_end == dep.period_end:
        fig = Figure(
            metric="depreciation_amortization", label="D&A",
            value=round(dep.value + amort.value, 6), unit="USD",
            tag=f"{dep.tag} + {amort.tag}",
            period_start=dep.period_start, period_end=dep.period_end,
            method=f"sum of components: {dep.tag} + {amort.tag}; {dep.method}",
            forms=sorted(set(dep.forms + amort.forms)),
            filed=sorted(set(dep.filed + amort.filed)),
            accns=sorted(set(dep.accns + amort.accns)),
            status="fallback",
            note="no combined D&A tag; built as depreciation + amortization of intangibles",
        )
        return fig, [dep, amort]

    fig = Figure(**{**dep.__dict__, "metric": "depreciation_amortization", "label": "D&A",
                    "status": "fallback",
                    "note": "amortization not separately tagged; D&A = depreciation only (may understate)"})
    return fig, [dep]


def resolve_total_debt(facts: FactsByTag, at: Optional[date] = None) -> tuple[Figure, list[Figure]]:
    """Total debt = non-current LTD + current portion + short-term borrowings.

    Falls back to a total-LTD tag (which already includes the current
    portion) plus short-term borrowings. Returns the figure and the component
    figures for the Sources tab. ``at`` pins the balance-sheet date (the DCF
    needs the prior year-end too, for average debt); default is the latest.
    """
    noncurrent = resolve_instant(T.DEBT_NONCURRENT, facts, at=at)
    if noncurrent.value is not None:
        at = noncurrent.period_end
        parts = [noncurrent]
        for spec in (T.DEBT_CURRENT, T.DEBT_SHORT_TERM):
            fig = resolve_instant(spec, facts, at=at)
            if fig.value is not None:
                parts.append(fig)
        if len(parts) == 1:
            catch = resolve_instant(T.DEBT_CURRENT_CATCHALL, facts, at=at)
            if catch.value is not None:
                parts.append(catch)
        return _sum_parts("total_debt", "Total debt", parts, "ok", ""), parts

    all_in = resolve_instant(T.DEBT_ALL_IN, facts, at=at)
    if all_in.value is not None:
        fig = Figure(**{**all_in.__dict__, "metric": "total_debt", "label": "Total debt",
                        "status": "fallback",
                        "note": "no non-current/current split reported; combined long- and short-term debt tag used"})
        return fig, [all_in]

    total = resolve_instant(T.DEBT_TOTAL_INCL_CURRENT, facts, at=at)
    if total.value is not None:
        parts = [total]
        st = resolve_instant(T.DEBT_SHORT_TERM, facts, at=total.period_end)
        if st.value is not None:
            parts.append(st)
        return _sum_parts("total_debt", "Total debt", parts, "fallback",
                          "no non-current/current split reported; total long-term debt tag used"), parts

    tried = [t for s in (T.DEBT_NONCURRENT, T.DEBT_ALL_IN, T.DEBT_TOTAL_INCL_CURRENT) for t in s.candidates]
    return Figure("total_debt", "Total debt", None, "USD", status="missing",
                  note=f"no debt tags found (company may carry no debt): {', '.join(tried)}"), []


def resolve_cash(facts: FactsByTag, at: Optional[date] = None) -> tuple[Figure, list[Figure]]:
    """Cash & short-term investments: reported total if available, else cash + STI."""
    total = resolve_instant(T.CASH_TOTAL, facts, at=at)
    cash = resolve_instant(T.CASH_ONLY, facts, at=at)
    if total.value is not None and (cash.value is None or total.period_end >= cash.period_end):
        fig = Figure(**{**total.__dict__, "metric": "cash", "label": "Cash & ST investments"})
        return fig, [total]
    if cash.value is None:
        tried = T.CASH_TOTAL.candidates + T.CASH_ONLY.candidates
        return Figure("cash", "Cash & ST investments", None, "USD", status="missing",
                      note=f"no data for tags: {', '.join(tried)}"), []
    sti = resolve_instant(T.SHORT_TERM_INVESTMENTS, facts, at=cash.period_end)
    if sti.value is not None:
        return _sum_parts("cash", "Cash & ST investments", [cash, sti], "ok", ""), [cash, sti]
    return _sum_parts("cash", "Cash & ST investments", [cash], "fallback",
                      "no short-term investments tag found; cash & equivalents only"), [cash]


def resolve_nwc(facts: FactsByTag, at: Optional[date] = None) -> tuple[Figure, list[Figure]]:
    """Net working capital excluding cash and debt, at one balance-sheet date::

        NWC = (current assets - cash & ST investments) - (current liabilities - current debt)

    Current debt is the current portion of long-term debt plus short-term
    borrowings (catch-all ``DebtCurrent`` if no split exists); a filer with no
    current-debt tag is taken to have none. Default date: the latest balance
    sheet. The DCF calls this twice, a year apart, for the change in NWC.
    """
    label = "Net working capital (ex cash & debt)"
    ca = resolve_instant(T.ASSETS_CURRENT, facts, at=at)
    if ca.value is None:
        where = f" within {DATE_TOL_DAYS} days of {at}" if at else ""
        return Figure("nwc", label, None, "USD", status="missing",
                      note=f"no current assets{where}; no data for tags: {', '.join(T.ASSETS_CURRENT.candidates)}"), []
    at = ca.period_end
    cl = resolve_instant(T.LIABILITIES_CURRENT, facts, at=at)
    if cl.value is None:
        return Figure("nwc", label, None, "USD", status="missing",
                      note=f"no current liabilities as of {at}; no data for tags: "
                           f"{', '.join(T.LIABILITIES_CURRENT.candidates)}"), []
    cash, cash_parts = resolve_cash(facts, at=at)
    if cash.value is None:
        return Figure("nwc", label, None, "USD", status="missing",
                      note=f"no cash & ST investments as of {at}: {cash.note}"), []
    debt_parts = [f for f in (resolve_instant(spec, facts, at=at) for spec in (T.DEBT_CURRENT, T.DEBT_SHORT_TERM))
                  if f.value is not None]
    if not debt_parts:
        catch = resolve_instant(T.DEBT_CURRENT_CATCHALL, facts, at=at)
        if catch.value is not None:
            debt_parts = [catch]
    debt_cur = sum(f.value for f in debt_parts)
    parts = [ca, cl, *cash_parts, *debt_parts]
    fallback = cash.status == "fallback" or any(p.status == "fallback" for p in parts)
    notes = []
    if cash.status == "fallback":
        notes.append(f"cash: {cash.note}")
    if any(p.status == "fallback" for p in (ca, cl, *debt_parts)):
        notes.append("one or more components used a fallback tag")
    fig = Figure(
        metric="nwc", label=label, value=round((ca.value - cash.value) - (cl.value - debt_cur), 6), unit="USD",
        tag=f"({ca.tag} - {cash.tag}) - ({cl.tag} - {' - '.join(p.tag for p in debt_parts) or '0'})",
        period_end=at,
        method=(f"({ca.tag} {ca.value:,.0f} - cash & ST investments {cash.value:,.0f}) - "
                f"({cl.tag} {cl.value:,.0f} - current debt {debt_cur:,.0f}) as of {at}"),
        forms=sorted({f for p in parts for f in p.forms}), filed=sorted({d for p in parts for d in p.filed}),
        accns=sorted({a for p in parts for a in p.accns}),
        status="fallback" if fallback else "ok", note="; ".join(notes),
    )
    return fig, parts


# --- dilution and earnings quality -----------------------------------------------------------

def resolve_dilution(facts: FactsByTag, as_of: Optional[date] = None) -> Figure:
    """Diluted / basic weighted-average shares for the latest reported period.

    Applied to Yahoo's current basic share count, this approximates diluted
    shares outstanding without a treasury-stock-method build.
    """
    label = "Dilution factor (diluted / basic weighted-average shares)"
    dil = latest_period_fact(facts.get(T.SHARES_DILUTED_WA.candidates[0], []), as_of)
    bas = latest_period_fact(facts.get(T.SHARES_BASIC_WA.candidates[0], []), as_of)
    if dil is None or bas is None or bas.value <= 0 or dil.end != bas.end:
        return Figure("dilution_factor", label, None, "x", status="missing",
                      note="no diluted and basic weighted-average share counts for the same period")
    factor = dil.value / bas.value
    if not 0.97 <= factor <= 1.15:
        return Figure("dilution_factor", label, None, "x", status="missing",
                      note=f"implausible diluted/basic ratio {factor:.3f}; ignored")
    return Figure(
        metric="dilution_factor", label=label, value=round(factor, 6), unit="x",
        tag=f"{dil.tag} / {bas.tag}", period_start=dil.start, period_end=dil.end,
        method=f"{dil.value:,.0f} / {bas.value:,.0f} for {dil.start}..{dil.end} ({dil.form} filed {dil.filed})",
        forms=[dil.form], filed=[dil.filed], accns=sorted({dil.accn, bas.accn}), status="ok",
    )


QUALITY_THRESHOLD = 0.10  # one-off non-operating items above this share of pre-tax income get flagged


def resolve_adjusted_eps(figures: dict[str, Figure], facts: FactsByTag,
                         as_of: Optional[date] = None) -> tuple[Figure, Figure, Figure, Figure]:
    """Adjusted EPS = reported diluted EPS with one-off non-operating items stripped out.

    Interest expense is a recurring cost of the capital structure, so it stays
    in: adjusted pre-tax income = EBIT - interest expense, and the one-offs are
    whatever separates that from reported pre-tax income (gains on equity
    stakes, impairments, FX, settlements). They come out at the effective tax
    rate. When they exceed ``QUALITY_THRESHOLD`` of pre-tax income, the
    reported EPS and the adjusted EPS are marked ``check`` so the P/E gets a
    visible flag (Alphabet's and Amazon's 2026 investment gains are the
    motivating case). A borrower with interest expense and nothing else below
    the line therefore gets an adjusted EPS equal to its reported EPS.

    Returns (adjusted_eps, pretax_income, income_tax, interest_expense).
    """
    pretax = resolve_flow(T.PRETAX_INCOME, facts, as_of=as_of)
    tax = resolve_flow(T.INCOME_TAX, facts, as_of=as_of)
    interest = resolve_flow(T.INTEREST_EXPENSE, facts, as_of=as_of)
    ebit, ni, eps = figures["operating_income"], figures["net_income"], figures["eps_diluted"]
    label = "Adj. diluted EPS (ex one-off non-operating items)"

    if pretax.value is None and ni.value is not None and tax.value is not None and ni.period_end == tax.period_end:
        why = pretax.note
        pretax = Figure(
            metric="pretax_income", label=T.PRETAX_INCOME.label, value=round(ni.value + tax.value, 6), unit="USD",
            tag=f"{ni.tag} + {tax.tag}", period_start=ni.period_start, period_end=ni.period_end,
            method=f"derived: net income {ni.value:,.0f} + income tax {tax.value:,.0f} (no usable pre-tax tag: {why})",
            forms=sorted(set(ni.forms + tax.forms)), filed=sorted(set(ni.filed + tax.filed)),
            accns=sorted(set(ni.accns + tax.accns)), status="fallback",
            note="pre-tax income derived as net income + income tax expense; ignores NCI and discontinued operations",
        )

    if any(f.value is None for f in (pretax, ebit, ni, eps)):
        return Figure("adjusted_eps", label, None, "USD/shares", status="missing",
                      note="pre-tax income, EBIT, net income or EPS missing; cannot adjust"), pretax, tax, interest
    if ni.value <= 0:
        return Figure("adjusted_eps", label, None, "USD/shares", status="missing",
                      note="net income is not positive; adjusted EPS not meaningful"), pretax, tax, interest

    if interest.value is None:
        interest_value = 0.0
        interest_note = ("no interest expense tag found (tried: "
                         f"{', '.join(T.INTEREST_EXPENSE.candidates)}); treated as 0, so for a borrower the "
                         "adjusted EPS is overstated by the after-tax interest")
    else:
        interest_value, interest_note = interest.value, ""
    adj_pretax = ebit.value - interest_value
    oneoffs = pretax.value - adj_pretax
    share = abs(oneoffs) / abs(pretax.value) if pretax.value else 0.0
    if tax.value is not None and pretax.value > 0 and 0 <= tax.value / pretax.value <= 0.5:
        etr, etr_note = tax.value / pretax.value, "effective rate"
    else:
        etr, etr_note = 0.21, "statutory 21% assumed: effective rate unavailable or implausible"
    adj_ni = ni.value - oneoffs * (1 - etr)
    adj_eps = eps.value * adj_ni / ni.value
    flagged = share > QUALITY_THRESHOLD

    method = (f"one-off non-operating items = pre-tax {pretax.value:,.0f} - (EBIT {ebit.value:,.0f} - interest expense "
              f"{interest_value:,.0f}) = {oneoffs:,.0f} ({share:.0%} of pre-tax income); tax rate {etr:.1%} ({etr_note}); "
              f"adj. net income = {ni.value:,.0f} - {oneoffs:,.0f} x (1 - {etr:.3f}) = {adj_ni:,.0f}; "
              f"adj. EPS = reported {eps.value:.2f} x {adj_ni:,.0f} / {ni.value:,.0f}")
    fig = Figure(
        metric="adjusted_eps", label=label, value=round(adj_eps, 4), unit="USD/shares",
        tag=f"derived from {eps.tag}, {ni.tag}, {ebit.tag}, {pretax.tag}, {interest.tag or 'n/a'}, {tax.tag or 'n/a'}",
        period_start=eps.period_start, period_end=eps.period_end, method=method,
        forms=sorted(set(eps.forms + pretax.forms)), filed=sorted(set(eps.filed + pretax.filed)),
        accns=sorted(set(eps.accns + pretax.accns)),
        status="check" if flagged else ("fallback" if interest.value is None else "ok"),
        note=interest_note,
    )
    if flagged:
        eps.status = "check"
        if eps.note:                      # keep the LTM-EPS methodology, but in the method column
            eps.method = f"{eps.method}; {eps.note}"
        eps.note = (f"earnings quality: one-off non-operating items are {share:.0%} of pre-tax income "
                    f"({_short_money(oneoffs)} of {_short_money(pretax.value)}, interest expense excluded); "
                    "the reported P/E includes them, compare Adj. P/E")
    return fig, pretax, tax, interest


def _short_money(v: float) -> str:
    a = abs(v)
    s = f"${a/1e9:,.1f}B" if a >= 1e9 else f"${a/1e6:,.1f}M" if a >= 1e6 else f"${a:,.0f}"
    return f"-{s}" if v < 0 else s


# --- assembly -----------------------------------------------------------------------------

def assemble_figures(facts: FactsByTag) -> tuple[dict[str, Figure], list[Figure]]:
    """All metrics for one company.

    Returns ``(figures, source_rows)``: ``figures`` is keyed by metric and feeds
    the comps sheet; ``source_rows`` additionally includes the balance-sheet
    components that were summed, for the Sources tab.
    """
    figures: dict[str, Figure] = {}
    sources: list[Figure] = []

    revenue = resolve_flow(T.REVENUE, facts)
    figures["revenue"] = revenue
    anchor = revenue.period_end  # keep every flow on the same LTM window

    if anchor is not None:
        prior = resolve_flow(T.REVENUE, facts, as_of=anchor - timedelta(days=365))
        prior.metric, prior.label = "prior_revenue", "Revenue (prior-year LTM)"
        if prior.value is not None and prior.period_end is not None and not _near(prior.period_end, anchor - timedelta(days=365), 45):
            prior.status, prior.note = "fallback", f"prior period ends {prior.period_end}, not one year before {anchor}"
    else:
        prior = Figure("prior_revenue", "Revenue (prior-year LTM)", None, "USD",
                       status="missing", note="current revenue missing")
    figures["prior_revenue"] = prior

    figures["operating_income"] = resolve_flow(T.OPERATING_INCOME, facts, as_of=anchor)
    da, da_parts = resolve_da(facts, as_of=anchor)
    figures["depreciation_amortization"] = da
    figures["net_income"] = resolve_flow(T.NET_INCOME, facts, as_of=anchor)
    figures["eps_diluted"] = resolve_flow(T.EPS_DILUTED, facts, as_of=anchor)
    adj_eps, pretax, tax, interest = resolve_adjusted_eps(figures, facts, as_of=anchor)
    figures["adjusted_eps"] = adj_eps
    figures["pretax_income"] = pretax
    figures["income_tax"] = tax
    figures["interest_expense"] = interest
    figures["dilution_factor"] = resolve_dilution(facts, as_of=anchor)

    debt, debt_parts = resolve_total_debt(facts)
    cash, cash_parts = resolve_cash(facts)
    if debt.value is None and cash.value is not None:
        # The balance sheet is there but carries no debt tag at all: XBRL has no
        # way to say "zero", so treat it as debt-free and say so loudly.
        debt = Figure(
            metric="total_debt", label="Total debt", value=0.0, unit="USD", tag="(none)",
            period_end=cash.period_end, method="no debt tags in filings; assumed zero",
            status="fallback",
            note="no debt tags found in filings; assumed debt-free, verify the balance sheet "
                 f"(tags tried: {debt.note.split(': ', 1)[-1] if debt.note else 'n/a'})",
        )
    figures["total_debt"] = debt
    figures["cash"] = cash

    sources.extend(figures.values())
    # Components are only interesting when something was actually summed.
    for parts in (da_parts, debt_parts, cash_parts):
        if len(parts) > 1:
            sources.extend(parts)
    return figures, sources
