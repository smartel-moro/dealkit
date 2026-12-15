"""Discounted cash flow: the pure math behind the DCF workbook, and the
LTM-driven defaults for its Assumptions and WACC sheets.

Everything here mirrors an Excel formula in ``dcf_excel.py`` one for one, so
the CLI summary, the tests and the sheet always agree. No I/O in this module
except ``run_dcf`` at the bottom, which reuses the comps pipeline for the
EDGAR + Yahoo fetch and adds the figures a DCF needs on top (capex, net
working capital at two balance-sheet dates, prior-year debt, beta, the
10-year Treasury yield).

Conventions: five explicit years, end-of-year discounting (no mid-year
convention, no stub period), unlevered free cash flow::

    UFCF = EBIT x (1 - tax rate) + D&A - capex - increase in net working capital
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Callable, Optional

from .cache import Cache
from .comps import build_company
from .edgar import EdgarClient
from .financials import FactsByTag, resolve_flow, resolve_nwc, resolve_total_debt
from .market import beta_figure, fetch_risk_free, risk_free_figure
from .models import CompanyData, Figure
from . import tags as T

N_YEARS = 5
DEFAULT_TERMINAL_GROWTH = 0.025   # long-run nominal growth convention; must stay below WACC
DEFAULT_ERP = 0.05                # equity risk premium convention (see default_wacc_inputs)
DEFAULT_DEBT_SPREAD = 0.01        # pre-tax cost of debt = risk-free + this when no interest/debt data
DEFAULT_RISK_FREE = 0.04          # used only when the Treasury quote is unavailable (flagged)
DEFAULT_EXIT_MULTIPLE = 10.0      # used only when today's EV/EBITDA is unavailable (flagged)
STATUTORY_TAX = 0.21
CAPEX_CYCLE_RATIO = 2.0           # LTM capex this many times D&A is an investment cycle, flagged
GRID_OFFSETS = (-2, -1, 0, 1, 2)  # sensitivity grids: base +/- 2 steps each way
WACC_STEP, GROWTH_STEP, MULTIPLE_STEP = 0.005, 0.0025, 1.0   # default grid steps (input cells)


class DcfInputError(ValueError):
    """A figure without which no DCF can be built is missing (revenue or EBIT)."""


# --- pure math ---------------------------------------------------------------------------

def unlevered_fcf(ebit: float, tax_rate: float, da: float, capex: float, change_nwc: float) -> float:
    """NOPAT + D&A - capex - increase in NWC (a release of NWC adds cash)."""
    return ebit * (1 - tax_rate) + da - capex - change_nwc


@dataclass
class Assumptions:
    """Per-year operating drivers plus the two terminal-value inputs.

    ``basis`` says where each default came from (shown next to the input
    cells); ``flags`` lists the ones that are conventions rather than data.
    """
    growth: list[float]
    ebit_margin: list[float]
    tax_rate: list[float]
    da_pct: list[float]
    capex_pct: list[float]
    nwc_pct: list[float]
    terminal_growth: float
    exit_multiple: float
    basis: dict[str, str] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)


@dataclass
class ProjectedYear:
    year: int
    revenue: float
    growth: float
    ebit: float
    margin: float
    taxes: float
    nopat: float
    da: float
    capex: float
    nwc: float
    change_nwc: float
    ufcf: float

    @property
    def ebitda(self) -> float:
        return self.ebit + self.da


def project(base_revenue: float, base_nwc: float, assumptions: Assumptions) -> list[ProjectedYear]:
    """Five years of operating projections from the LTM base.

    NWC is carried as a level (% of that year's revenue); the cash-flow
    item is the change from the prior year, starting from the balance-sheet
    NWC, so an override of the NWC % in year 1 flows through correctly.
    """
    a = assumptions
    years: list[ProjectedYear] = []
    revenue, nwc = base_revenue, base_nwc
    for i in range(N_YEARS):
        prior_revenue, prior_nwc = revenue, nwc
        revenue = prior_revenue * (1 + a.growth[i])
        ebit = revenue * a.ebit_margin[i]
        taxes = ebit * a.tax_rate[i]
        da = revenue * a.da_pct[i]
        capex = revenue * a.capex_pct[i]
        nwc = revenue * a.nwc_pct[i]
        change = nwc - prior_nwc
        years.append(ProjectedYear(
            year=i + 1, revenue=revenue, growth=a.growth[i], ebit=ebit, margin=a.ebit_margin[i], taxes=taxes,
            nopat=ebit - taxes, da=da, capex=capex, nwc=nwc, change_nwc=change,
            ufcf=unlevered_fcf(ebit, a.tax_rate[i], da, capex, change),
        ))
    return years


@dataclass
class WaccResult:
    cost_of_equity: float
    after_tax_cost_of_debt: float
    equity_weight: float
    debt_weight: float
    wacc: float


def wacc(risk_free: float, beta: float, erp: float, pretax_cost_of_debt: float, tax_rate: float,
         equity_value: float, debt_value: float) -> WaccResult:
    """CAPM cost of equity, after-tax cost of debt, weights from market cap and total debt."""
    ke = risk_free + beta * erp
    kd = pretax_cost_of_debt * (1 - tax_rate)
    total = equity_value + debt_value
    we = equity_value / total if total else 1.0
    wd = debt_value / total if total else 0.0
    return WaccResult(ke, kd, we, wd, we * ke + wd * kd)


def terminal_value_gordon(ufcf_final: float, wacc: float, growth: float) -> Optional[float]:
    """UFCF(N) x (1 + g) / (WACC - g); None when g >= WACC (not meaningful)."""
    if wacc <= growth:
        return None
    return ufcf_final * (1 + growth) / (wacc - growth)


def terminal_value_exit(ebitda_final: float, multiple: float) -> float:
    return ebitda_final * multiple


def implied_growth(terminal_value: float, ufcf_final: float, wacc: float) -> Optional[float]:
    """The perpetual growth rate at which Gordon growth reproduces ``terminal_value``."""
    if terminal_value + ufcf_final == 0:
        return None
    return (terminal_value * wacc - ufcf_final) / (terminal_value + ufcf_final)


def discount_factor(wacc: float, year: int) -> float:
    return 1 / (1 + wacc) ** year


@dataclass
class MethodResult:
    """One terminal-value method, from terminal value down to upside vs the quote."""
    terminal_value: Optional[float]
    pv_terminal_value: Optional[float]
    enterprise_value: Optional[float]
    equity_value: Optional[float]
    implied_price: Optional[float]
    upside: Optional[float]
    terminal_share: Optional[float]                 # PV of TV as a share of EV
    implied_exit_multiple: Optional[float] = None   # Gordon method: TV / EBITDA(N)
    implied_growth: Optional[float] = None          # exit method: growth that reproduces the TV


@dataclass
class Valuation:
    discount_factors: list[float]
    pv_ufcfs: list[float]
    pv_ufcf: float
    gordon: MethodResult
    exit: MethodResult


def _bridge(ev: Optional[float], debt: Optional[float], cash: Optional[float], shares: Optional[float],
            price: Optional[float]) -> tuple[Optional[float], Optional[float], Optional[float]]:
    if ev is None or debt is None or cash is None:
        return None, None, None
    equity = ev - debt + cash
    implied = equity / shares if shares else None
    upside = implied / price - 1 if implied is not None and price else None
    return equity, implied, upside


def _method(tv: Optional[float], pv_ufcf: float, wacc_: float, debt, cash, shares, price) -> MethodResult:
    if tv is None:
        return MethodResult(None, None, None, None, None, None, None)
    pv_tv = tv * discount_factor(wacc_, N_YEARS)
    ev = pv_ufcf + pv_tv
    equity, implied, upside = _bridge(ev, debt, cash, shares, price)
    return MethodResult(tv, pv_tv, ev, equity, implied, upside, pv_tv / ev if ev else None)


def valuation(ufcfs: list[float], ebitda_final: float, wacc: float, terminal_growth: float, exit_multiple: float,
              debt: Optional[float], cash: Optional[float], shares: Optional[float],
              price: Optional[float]) -> Valuation:
    """PV of the explicit years + terminal value both ways, bridged to a share price."""
    factors = [discount_factor(wacc, t) for t in range(1, len(ufcfs) + 1)]
    pvs = [cf * f for cf, f in zip(ufcfs, factors)]
    pv_total = sum(pvs)
    gordon = _method(terminal_value_gordon(ufcfs[-1], wacc, terminal_growth), pv_total, wacc, debt, cash, shares, price)
    exit_ = _method(terminal_value_exit(ebitda_final, exit_multiple), pv_total, wacc, debt, cash, shares, price)
    if gordon.terminal_value is not None and ebitda_final:
        gordon.implied_exit_multiple = gordon.terminal_value / ebitda_final
    exit_.implied_growth = implied_growth(exit_.terminal_value, ufcfs[-1], wacc)
    return Valuation(factors, pvs, pv_total, gordon, exit_)


@dataclass
class Grid:
    row_label: str
    col_label: str
    row_values: list[float]
    col_values: list[float]
    cells: list[list[Optional[float]]]   # cells[row][col] = implied share price


def _grid(row_label, col_label, row_base, row_step, col_base, col_step, cell) -> Grid:
    rows = [row_base + k * row_step for k in GRID_OFFSETS]
    cols = [col_base + k * col_step for k in GRID_OFFSETS]
    return Grid(row_label, col_label, rows, cols, [[cell(r, c) for c in cols] for r in rows])


def sensitivity_growth(*, wacc: float, wacc_step: float, growth: float, growth_step: float, ufcfs, ebitda_final,
                       debt, cash, shares, price, exit_multiple: float = DEFAULT_EXIT_MULTIPLE) -> Grid:
    """Implied share price (Gordon growth) for WACC (rows) x terminal growth (columns)."""
    def cell(w, g):
        return valuation(ufcfs, ebitda_final, w, g, exit_multiple, debt, cash, shares, price).gordon.implied_price
    return _grid("WACC", "Terminal growth", wacc, wacc_step, growth, growth_step, cell)


def sensitivity_exit(*, wacc: float, wacc_step: float, exit_multiple: float, multiple_step: float, ufcfs,
                     ebitda_final, debt, cash, shares, price, terminal_growth: float = DEFAULT_TERMINAL_GROWTH) -> Grid:
    """Implied share price (exit multiple) for WACC (rows) x exit EV/EBITDA (columns)."""
    def cell(w, m):
        return valuation(ufcfs, ebitda_final, w, terminal_growth, m, debt, cash, shares, price).exit.implied_price
    return _grid("WACC", "Exit EV/EBITDA", wacc, wacc_step, exit_multiple, multiple_step, cell)


# --- defaults from the LTM data ------------------------------------------------------------

@dataclass
class DcfInputs:
    """Raw LTM / balance-sheet / market inputs (dollars, not millions); None = missing."""
    revenue: Optional[float]
    prior_revenue: Optional[float]
    ebit: Optional[float]
    da: Optional[float]
    capex: Optional[float]
    nwc: Optional[float]
    nwc_prior: Optional[float]
    pretax_income: Optional[float]
    income_tax: Optional[float]
    interest_expense: Optional[float]
    total_debt: Optional[float]
    total_debt_prior: Optional[float]
    cash: Optional[float]
    price: Optional[float]
    shares: Optional[float]
    beta: Optional[float]
    risk_free: Optional[float]

    @property
    def ltm_change_nwc(self) -> Optional[float]:
        if self.nwc is None or self.nwc_prior is None:
            return None
        return self.nwc - self.nwc_prior

    @property
    def market_cap(self) -> Optional[float]:
        if self.price is None or self.shares is None:
            return None
        return self.price * self.shares

    @property
    def enterprise_value(self) -> Optional[float]:
        mc = self.market_cap
        if mc is None or self.total_debt is None or self.cash is None:
            return None
        return mc + self.total_debt - self.cash

    @property
    def ebitda(self) -> Optional[float]:
        if self.ebit is None or self.da is None:
            return None
        return self.ebit + self.da


def effective_tax_rate(income_tax: Optional[float], pretax_income: Optional[float]) -> Optional[float]:
    """Income tax / pre-tax income when both exist and the result is plausible (0-50%)."""
    if income_tax is None or pretax_income is None or pretax_income <= 0:
        return None
    etr = income_tax / pretax_income
    return etr if 0 <= etr <= 0.5 else None


def default_assumptions(inputs: DcfInputs, terminal_growth: float = DEFAULT_TERMINAL_GROWTH) -> Assumptions:
    """Operating assumptions seeded from the LTM figures, each with its basis spelled out.

    Growth starts at LTM revenue growth and fades straight-line to the
    terminal rate by year 5 (a flat LTM rate for five years followed by a
    cliff to 2.5% is the classic DCF mistake). Margins and ratios are held
    at their LTM level. Anything that could not come from the data is a
    stated convention and goes in ``flags``.
    """
    if inputs.revenue is None or inputs.revenue <= 0 or inputs.ebit is None:
        missing = [n for n, v in (("revenue", inputs.revenue), ("EBIT", inputs.ebit)) if v is None]
        raise DcfInputError(f"cannot build a DCF without {' and '.join(missing) or 'positive revenue'}")
    rev = inputs.revenue
    basis: dict[str, str] = {}
    flags: list[str] = []
    n = N_YEARS

    if inputs.prior_revenue is not None and inputs.prior_revenue > 0:
        g0 = rev / inputs.prior_revenue - 1
        growth = [g0 + (terminal_growth - g0) * k / (n - 1) for k in range(n)]
        basis["growth"] = (f"Year 1 = LTM revenue growth {g0:.1%} (EDGAR: LTM revenue vs prior-year LTM), "
                           f"fading straight-line to the terminal growth rate {terminal_growth:.1%} by year 5")
    else:
        growth = [terminal_growth] * n
        basis["growth"] = ("prior-year revenue missing or not positive, so LTM growth is not meaningful; "
                           f"terminal growth rate {terminal_growth:.1%} used in every year")
        flags.append("revenue growth: " + basis["growth"])

    margin = inputs.ebit / rev
    basis["ebit_margin"] = f"LTM EBIT margin {margin:.1%} (EDGAR: operating income / revenue), held flat"

    etr = effective_tax_rate(inputs.income_tax, inputs.pretax_income)
    if etr is not None:
        tax = etr
        basis["tax_rate"] = f"LTM effective tax rate {etr:.1%} (EDGAR: income tax expense / pre-tax income), held flat"
    else:
        tax = STATUTORY_TAX
        basis["tax_rate"] = (f"statutory US federal rate {STATUTORY_TAX:.0%}: the LTM effective rate is "
                             "unavailable or implausible (outside 0-50%)")
        flags.append("tax rate: " + basis["tax_rate"])

    if inputs.da is not None:
        da_pct = inputs.da / rev
        basis["da_pct"] = f"LTM D&A {da_pct:.1%} of revenue (EDGAR cash-flow add-back), held flat"
    else:
        da_pct = 0.0
        basis["da_pct"] = "D&A missing from the filings; 0% assumed, so EBITDA = EBIT and nothing is added back"
        flags.append("D&A: " + basis["da_pct"])

    if inputs.capex is not None:
        capex_pct = inputs.capex / rev
        basis["capex_pct"] = f"LTM capex {capex_pct:.1%} of revenue (EDGAR: payments for PP&E), held flat"
        if inputs.da is not None and inputs.da > 0 and inputs.capex / inputs.da >= CAPEX_CYCLE_RATIO:
            ratio = inputs.capex / inputs.da
            basis["capex_pct"] += f"; {ratio:.1f}x D&A: an investment cycle, not a steady state"
            flags.append(
                f"capex: LTM capex is {ratio:.1f}x D&A ({capex_pct:.1%} of revenue). Held flat it is deducted in "
                "every projected year and the perpetuity-growth value capitalises it forever, so that method is very "
                "sensitive to this row; the exit multiple embeds the market's own view of when it normalises")
    else:
        capex_pct = da_pct
        basis["capex_pct"] = ("capex missing from the filings; set equal to D&A % of revenue "
                              "(maintenance-capex convention)")
        flags.append("capex: " + basis["capex_pct"])

    if inputs.nwc is not None:
        nwc_pct = inputs.nwc / rev
        basis["nwc_pct"] = (f"net working capital ex cash & debt {nwc_pct:.1%} of LTM revenue "
                            "(EDGAR balance sheet), held flat; the cash-flow item is the year-on-year change")
    else:
        nwc_pct = 0.0
        basis["nwc_pct"] = ("net working capital missing (no current assets / liabilities tags); "
                            "0% assumed, so no working-capital investment is modelled")
        flags.append("NWC: " + basis["nwc_pct"])

    basis["terminal_growth"] = (f"{terminal_growth:.1%}: long-run nominal growth convention (2-3%, in line with "
                                "inflation plus real GDP); must stay below WACC")

    ev, ebitda = inputs.enterprise_value, inputs.ebitda
    if ev is not None and ebitda is not None and ebitda > 0:
        exit_multiple = ev / ebitda
        basis["exit_multiple"] = (f"today's LTM EV/EBITDA of {exit_multiple:.1f}x at the quote (market cap + net "
                                  "debt over LTM EBITDA): assumes the company trades on the same multiple in year 5")
    else:
        exit_multiple = DEFAULT_EXIT_MULTIPLE
        basis["exit_multiple"] = (f"{DEFAULT_EXIT_MULTIPLE:.1f}x convention: today's EV/EBITDA could not be "
                                  "computed (EBITDA not positive or a bridge input missing)")
        flags.append("exit multiple: " + basis["exit_multiple"])

    return Assumptions(growth, [margin] * n, [tax] * n, [da_pct] * n, [capex_pct] * n, [nwc_pct] * n,
                       terminal_growth, exit_multiple, basis, flags)


@dataclass
class WaccInputs:
    risk_free: float
    beta: float
    erp: float
    pretax_cost_of_debt: float
    basis: dict[str, str] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    kd_from_data: bool = False   # True: interest / average debt, so the sheet writes it as a formula


def default_wacc_inputs(inputs: DcfInputs, risk_free_note: str = "", beta_note: str = "") -> WaccInputs:
    """Risk-free from the Treasury quote, beta from Yahoo, ERP by convention,
    pre-tax cost of debt = LTM interest expense / average total debt."""
    basis: dict[str, str] = {}
    flags: list[str] = []

    if inputs.risk_free is not None:
        rf = inputs.risk_free
        basis["risk_free"] = risk_free_note or "10-year US Treasury yield (^TNX on Yahoo Finance)"
    else:
        rf = DEFAULT_RISK_FREE
        basis["risk_free"] = (f"{DEFAULT_RISK_FREE:.1%} placeholder: the 10-year Treasury quote (^TNX) was "
                              "unavailable; replace with the current yield")
        flags.append("risk-free rate: " + basis["risk_free"])

    if inputs.beta is not None:
        beta = inputs.beta
        basis["beta"] = beta_note or "Yahoo Finance beta (5-year monthly returns vs the S&P 500)"
    else:
        beta = 1.0
        basis["beta"] = "Yahoo Finance publishes no beta for this ticker; market beta of 1.0 assumed"
        flags.append("beta: " + basis["beta"])

    basis["erp"] = (f"equity risk premium {DEFAULT_ERP:.1%}: convention. Damodaran's implied US ERP "
                    "(pages.stern.nyu.edu/~adamodar, updated monthly) is the usual reference; override here")

    debt, prior = inputs.total_debt, inputs.total_debt_prior
    kd = None
    from_data = False
    if inputs.interest_expense is not None and debt:
        if prior is not None:
            avg = (debt + prior) / 2
            how = f"average of latest ({debt / 1e6:,.0f}M) and prior-year ({prior / 1e6:,.0f}M) total debt"
        else:
            avg = debt
            how = "latest total debt (prior-year balance sheet missing, so no average)"
            flags.append("cost of debt: prior-year debt missing; latest total debt used instead of the average")
        if avg > 0:
            cand = inputs.interest_expense / avg
            if 0 < cand <= 0.20:
                kd, from_data = cand, True
                basis["pretax_cost_of_debt"] = (f"LTM interest expense ({inputs.interest_expense / 1e6:,.0f}M) / "
                                                f"{how} = {kd:.2%}")
            else:
                flags.append(f"cost of debt: interest / average debt = {cand:.1%} is implausible; "
                             "risk-free + spread used")
    if kd is None:
        kd = rf + DEFAULT_DEBT_SPREAD
        why = ("no interest expense in the filings" if inputs.interest_expense is None
               else "no debt on the balance sheet" if not debt else "implausible interest / debt ratio")
        basis["pretax_cost_of_debt"] = (f"risk-free + {DEFAULT_DEBT_SPREAD:.1%} spread convention = {kd:.2%} "
                                        f"({why}; the weight is zero anyway when there is no debt)")
        if debt and inputs.interest_expense is None:
            flags.append("cost of debt: " + basis["pretax_cost_of_debt"])

    return WaccInputs(rf, beta, DEFAULT_ERP, kd, basis, flags, kd_from_data=from_data)


# --- pipeline -------------------------------------------------------------------------------

def dcf_figures(facts: FactsByTag, figures: dict[str, Figure]) -> tuple[dict[str, Figure], list[Figure]]:
    """The figures a DCF needs beyond comps: LTM capex, net working capital at the
    latest and the prior-year balance sheet, and prior-year total debt (for the
    average debt behind the cost of debt). Plugs into ``comps.build_company``."""
    anchor = figures["revenue"].period_end
    out: dict[str, Figure] = {}
    parts: list[Figure] = []

    out["capex"] = resolve_flow(T.CAPEX, facts, as_of=anchor)

    bs_date = figures["cash"].period_end or figures["total_debt"].period_end
    nwc, nwc_parts = resolve_nwc(facts, at=bs_date)
    out["nwc"] = nwc
    parts += nwc_parts

    prior_at = (nwc.period_end or bs_date or anchor)
    prior_at = prior_at - timedelta(days=365) if prior_at else None
    if prior_at is None:
        nwc_prior = Figure("nwc_prior", "Net working capital (prior year)", None, "USD", status="missing",
                           note="no balance-sheet date to anchor the prior year on")
        debt_prior = Figure("total_debt_prior", "Total debt (prior year)", None, "USD", status="missing",
                            note="no balance-sheet date to anchor the prior year on")
    else:
        nwc_prior, prior_parts = resolve_nwc(facts, at=prior_at)
        debt_prior, debt_parts = resolve_total_debt(facts, at=prior_at)
        if debt_prior.value is None and nwc_prior.value is not None:
            debt_prior = Figure(           # same convention as the latest year: a balance sheet with no debt tag
                metric="total_debt_prior", label="Total debt", value=0.0, unit="USD", tag="(none)",
                period_end=nwc_prior.period_end, method="no debt tags at the prior-year balance sheet; assumed zero",
                status="fallback", note="no debt tags at the prior-year balance sheet; assumed debt-free")
        for p in [*prior_parts, *debt_parts]:
            p.label = f"{p.label} (prior year)"
        parts += prior_parts + (debt_parts if len(debt_parts) > 1 else [])
    nwc_prior.metric, nwc_prior.label = "nwc_prior", f"{nwc_prior.label} (prior year)"
    debt_prior.metric, debt_prior.label = "total_debt_prior", "Total debt (prior year)"
    out["nwc_prior"], out["total_debt_prior"] = nwc_prior, debt_prior
    return out, [*out.values(), *parts]


def inputs_from(company: CompanyData) -> DcfInputs:
    v = company.value
    return DcfInputs(
        revenue=v("revenue"), prior_revenue=v("prior_revenue"), ebit=v("operating_income"),
        da=v("depreciation_amortization"), capex=v("capex"), nwc=v("nwc"), nwc_prior=v("nwc_prior"),
        pretax_income=v("pretax_income"), income_tax=v("income_tax"), interest_expense=v("interest_expense"),
        total_debt=v("total_debt"), total_debt_prior=v("total_debt_prior"), cash=v("cash"),
        price=company.price.value, shares=company.shares_for_market_cap.value,
        beta=v("beta"), risk_free=v("risk_free"),
    )


@dataclass
class DcfResult:
    company: CompanyData
    inputs: DcfInputs
    assumptions: Assumptions
    wacc_inputs: WaccInputs
    sources: list[Figure]
    market_as_of: Optional[str] = None

    @property
    def flags(self) -> list[str]:
        """Data flags from the figures, then the assumption / WACC conventions."""
        return [*self.company.flags, *self.assumptions.flags, *self.wacc_inputs.flags]


def run_dcf(ticker: str, cache: Optional[Cache] = None, user_agent: Optional[str] = None,
            on_progress: Optional[Callable[[str], None]] = None) -> DcfResult:
    """Fetch one company and seed every DCF input and assumption from it."""
    cache = cache or Cache()
    edgar = EdgarClient(cache=cache, user_agent=user_agent)
    say = on_progress or (lambda msg: None)

    say(f"{ticker}: fetching EDGAR facts and market data")
    company, sources = build_company(ticker, edgar, cache, extra_figures=dcf_figures)
    say("fetching the 10-year Treasury yield")
    rf = risk_free_figure(fetch_risk_free(cache))
    beta = beta_figure(company.ticker, company.market_data)
    company.figures["beta"], company.figures["risk_free"] = beta, rf

    inputs = inputs_from(company)
    assumptions = default_assumptions(inputs)
    wacc_inputs = default_wacc_inputs(
        inputs,
        risk_free_note=f"{rf.label}: {rf.method}" if rf.value is not None else "",
        beta_note=f"{beta.label}: {beta.method}" if beta.value is not None else "",
    )
    return DcfResult(company, inputs, assumptions, wacc_inputs, [*sources, beta, rf],
                     market_as_of=company.market_data.get("as_of"))


@dataclass
class Computed:
    """Python-side mirror of the workbook: what the CLI prints and the tests check."""
    wacc: WaccResult
    years: list[ProjectedYear]
    valuation: Valuation
    growth_grid: Grid
    exit_grid: Grid
    ltm_ufcf: Optional[float]


def compute(res: DcfResult, wacc_step: float = WACC_STEP, growth_step: float = GROWTH_STEP,
            multiple_step: float = MULTIPLE_STEP) -> Computed:
    i, a, w = res.inputs, res.assumptions, res.wacc_inputs
    wr = wacc(w.risk_free, w.beta, w.erp, w.pretax_cost_of_debt, a.tax_rate[0],
              equity_value=i.market_cap or 0.0, debt_value=i.total_debt or 0.0)
    years = project(i.revenue, i.nwc if i.nwc is not None else 0.0, a)
    ufcfs = [y.ufcf for y in years]
    ebitda_final = years[-1].ebitda
    kw = dict(ufcfs=ufcfs, ebitda_final=ebitda_final, debt=i.total_debt, cash=i.cash, shares=i.shares, price=i.price)
    val = valuation(wacc=wr.wacc, terminal_growth=a.terminal_growth, exit_multiple=a.exit_multiple, **kw)
    g = sensitivity_growth(wacc=wr.wacc, wacc_step=wacc_step, growth=a.terminal_growth, growth_step=growth_step,
                           exit_multiple=a.exit_multiple, **kw)
    m = sensitivity_exit(wacc=wr.wacc, wacc_step=wacc_step, exit_multiple=a.exit_multiple, multiple_step=multiple_step,
                         terminal_growth=a.terminal_growth, **kw)
    ltm = None
    if None not in (i.ebit, i.da, i.capex, i.ltm_change_nwc):
        ltm = unlevered_fcf(i.ebit, a.tax_rate[0], i.da, i.capex, i.ltm_change_nwc)
    return Computed(wr, years, val, g, m, ltm)
