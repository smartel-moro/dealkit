"""Pipeline: tickers in, CompanyData out."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from .cache import Cache
from .edgar import EdgarClient, TickerNotFound, normalize_ticker
from .financials import FactsByTag, UnsupportedFiler, assemble_figures, describe_filer, parse_companyfacts
from .market import display_name, fetch_market_data, market_figures
from .models import CompanyData, Figure
from . import multiples


@dataclass
class CompsResult:
    target: CompanyData
    peers: list[CompanyData]
    sources: dict[str, list[Figure]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    market_as_of: Optional[str] = None

    @property
    def companies(self) -> list[CompanyData]:
        return [self.target, *self.peers]


def diluted_shares_figure(basic: Figure, dilution: Figure) -> Figure:
    """Yahoo's current basic share count scaled by EDGAR's diluted/basic ratio."""
    label = "Diluted shares (approx.)"
    if basic.value is None:
        return Figure("shares_diluted", label, None, "shares", status="missing",
                      note="no share count returned by Yahoo Finance", source=basic.source)
    if dilution.value is None:
        return Figure("shares_diluted", label, basic.value, "shares", tag="basic shares, undiluted",
                      period_end=basic.period_end, source=basic.source, status="fallback",
                      method="basic shares outstanding; no dilution data in filings",
                      note=f"basic shares used: {dilution.note}")
    return Figure(
        metric="shares_diluted", label=label, value=basic.value * dilution.value, unit="shares",
        tag="Yahoo basic shares x EDGAR dilution factor", period_end=basic.period_end,
        method=f"{basic.value:,.0f} basic (Yahoo) x {dilution.value:.4f} dilution factor ({dilution.method})",
        forms=dilution.forms, filed=dilution.filed, accns=dilution.accns,
        source="Yahoo Finance x SEC EDGAR", status="ok",
        note="approximation: current basic count x latest-period diluted/basic weighted-average ratio, "
             "not a treasury-stock-method build",
    )


ExtraFigures = Callable[[FactsByTag, dict[str, Figure]], tuple[dict[str, Figure], list[Figure]]]


def build_company(ticker: str, edgar: EdgarClient, cache: Cache,
                  extra_figures: Optional[ExtraFigures] = None) -> tuple[CompanyData, list[Figure]]:
    """EDGAR facts -> LTM figures, plus the Yahoo quote. ``extra_figures`` lets the
    DCF add the figures comps do not need (capex, working capital, prior-year debt)
    from the same parsed facts; it returns (figures, source rows) like ``assemble_figures``."""
    cik, edgar_title = edgar.lookup(ticker)
    payload = edgar.company_facts(cik)
    facts = parse_companyfacts(payload)
    if not facts:
        raise UnsupportedFiler(
            f"no us-gaap facts in 10-K/10-Q filings ({describe_filer(payload)}); "
            "IFRS filers on Form 20-F/40-F are not supported yet")
    figures, sources = assemble_figures(facts)
    if extra_figures is not None:
        more, more_sources = extra_figures(facts, figures)
        figures.update(more)
        sources = [*sources, *more_sources]
    market = fetch_market_data(normalize_ticker(ticker), cache)
    price, basic = market_figures(ticker, market)
    diluted = diluted_shares_figure(basic, figures["dilution_factor"])
    company = CompanyData(
        ticker=normalize_ticker(ticker), name=display_name(market.get("name"), edgar_title), cik=cik,
        price=price, shares_outstanding=basic, shares_diluted=diluted, figures=figures,
        currency=market.get("currency", "USD"), market_data=market,
    )
    company._market_as_of = market.get("as_of")  # type: ignore[attr-defined]
    return company, [diluted, *sources]


def run_comps(target: str, peers: list[str], cache: Optional[Cache] = None,
              user_agent: Optional[str] = None,
              on_progress: Optional[Callable[[str], None]] = None) -> CompsResult:
    """Fetch target + peers. A peer that EDGAR doesn't know is skipped with a warning;
    an unknown target is an error."""
    cache = cache or Cache()
    edgar = EdgarClient(cache=cache, user_agent=user_agent)
    say = on_progress or (lambda msg: None)

    say(f"{target}: fetching EDGAR facts and market data")
    tgt, tgt_sources = build_company(target, edgar, cache)
    result = CompsResult(target=tgt, peers=[], sources={tgt.ticker: tgt_sources},
                         market_as_of=getattr(tgt, "_market_as_of", None))

    for p in peers:
        if normalize_ticker(p) == tgt.ticker:
            result.warnings.append(f"{p}: is the target, skipped as a peer")
            continue
        say(f"{p}: fetching EDGAR facts and market data")
        try:
            comp, src = build_company(p, edgar, cache)
        except (TickerNotFound, UnsupportedFiler) as exc:
            result.warnings.append(f"{p}: skipped ({exc})")
            continue
        result.peers.append(comp)
        result.sources[comp.ticker] = src
    return result


def summary_row(company: CompanyData) -> dict:
    """Python-side mirror of the sheet's formulas, in $ millions, for the CLI table."""
    m = 1e6
    v = company.value
    shares = company.shares_for_market_cap.value
    row = multiples.compute_row(
        price=company.price.value,
        shares=None if shares is None else shares / m,
        debt=None if v("total_debt") is None else v("total_debt") / m,
        cash=None if v("cash") is None else v("cash") / m,
        revenue=None if v("revenue") is None else v("revenue") / m,
        prior_revenue=None if v("prior_revenue") is None else v("prior_revenue") / m,
        operating_income=None if v("operating_income") is None else v("operating_income") / m,
        da=None if v("depreciation_amortization") is None else v("depreciation_amortization") / m,
        net_income=None if v("net_income") is None else v("net_income") / m,
        eps=v("eps_diluted"),
    )
    row["revenue"] = None if v("revenue") is None else v("revenue") / m
    row["adj_pe"] = multiples.price_to_earnings(company.price.value, v("adjusted_eps"))
    row["ticker"], row["name"], row["period_end"] = company.ticker, company.name, company.ltm_period_end
    return row
