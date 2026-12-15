"""DCF inputs from EDGAR facts (capex, net working capital, prior-year debt) and the pure DCF math."""
from datetime import date

import pytest

from dealkit import financials as fin
from dealkit import tags as T
from tests.test_financials import mk


# --- capex ------------------------------------------------------------------------------

def test_capex_resolves_payments_for_ppe_as_ltm():
    tag = "PaymentsToAcquirePropertyPlantAndEquipment"
    facts = {tag: [mk(tag, 400, "2024-07-01", "2025-06-30", form="10-K"),
                   mk(tag, 150, "2025-07-01", "2025-09-30"),
                   mk(tag, 100, "2024-07-01", "2024-09-30")]}
    fig = fin.resolve_flow(T.CAPEX, facts, as_of=date(2025, 9, 30))
    assert fig.metric == "capex" and fig.status == "ok"
    assert fig.value == pytest.approx(450)
    assert fig.period_end == date(2025, 9, 30)


def test_capex_falls_back_to_productive_assets_tag():
    tag = "PaymentsToAcquireProductiveAssets"
    facts = {tag: [mk(tag, 400, "2024-07-01", "2025-06-30", form="10-K")]}
    fig = fin.resolve_flow(T.CAPEX, facts)
    assert fig.value == 400 and fig.status == "fallback" and "fallback tag" in fig.note


# --- net working capital ----------------------------------------------------------------

def _balance_sheet(end, ca, cl, cash, debt_cur, cp):
    return [
        mk("AssetsCurrent", ca, None, end),
        mk("LiabilitiesCurrent", cl, None, end),
        mk("CashCashEquivalentsAndShortTermInvestments", cash, None, end),
        mk("LongTermDebtCurrent", debt_cur, None, end),
        mk("CommercialPaper", cp, None, end),
    ]


def _by_tag(facts):
    out = {}
    for f in facts:
        out.setdefault(f.tag, []).append(f)
    return out


NOW = _balance_sheet("2025-09-30", ca=1_000, cl=800, cash=300, debt_cur=50, cp=20)
PRIOR = _balance_sheet("2024-09-30", ca=900, cl=700, cash=250, debt_cur=40, cp=0)


def test_nwc_is_current_assets_ex_cash_less_current_liabilities_ex_debt():
    fig, parts = fin.resolve_nwc(_by_tag(NOW + PRIOR), at=date(2025, 9, 30))
    assert fig.metric == "nwc" and fig.status == "ok"
    assert fig.value == (1_000 - 300) - (800 - 50 - 20)
    assert fig.period_end == date(2025, 9, 30)
    assert {p.tag for p in parts} == {"AssetsCurrent", "LiabilitiesCurrent",
                                      "CashCashEquivalentsAndShortTermInvestments",
                                      "LongTermDebtCurrent", "CommercialPaper"}
    assert "AssetsCurrent" in fig.method and "LiabilitiesCurrent" in fig.method


def test_nwc_at_prior_balance_sheet_date_uses_that_date_only():
    fig, _ = fin.resolve_nwc(_by_tag(NOW + PRIOR), at=date(2024, 9, 30))
    assert fig.value == (900 - 250) - (700 - 40)
    assert fig.period_end == date(2024, 9, 30)


def test_nwc_without_current_debt_tags_is_ok_and_without_current_assets_is_missing():
    facts = _by_tag([mk("AssetsCurrent", 500, None, "2025-09-30"),
                     mk("LiabilitiesCurrent", 300, None, "2025-09-30"),
                     mk("CashAndCashEquivalentsAtCarryingValue", 100, None, "2025-09-30")])
    fig, parts = fin.resolve_nwc(facts, at=date(2025, 9, 30))
    assert fig.value == (500 - 100) - 300 and fig.status == "fallback"   # cash-only is a fallback composite
    missing, parts = fin.resolve_nwc({"LiabilitiesCurrent": facts["LiabilitiesCurrent"]}, at=date(2025, 9, 30))
    assert missing.value is None and missing.status == "missing" and "AssetsCurrent" in missing.note
    assert parts == []


def test_nwc_missing_when_no_balance_sheet_near_the_date():
    fig, _ = fin.resolve_nwc(_by_tag(NOW), at=date(2024, 9, 30))
    assert fig.value is None and fig.status == "missing"


# --- prior-year total debt --------------------------------------------------------------

def test_total_debt_can_be_anchored_to_a_prior_balance_sheet():
    facts = _by_tag(
        [mk("LongTermDebtNoncurrent", 900, None, "2025-09-30"), mk("LongTermDebtCurrent", 100, None, "2025-09-30"),
         mk("LongTermDebtNoncurrent", 950, None, "2024-09-30"), mk("LongTermDebtCurrent", 80, None, "2024-09-30"),
         mk("CommercialPaper", 10, None, "2024-09-30")])
    latest, _ = fin.resolve_total_debt(facts)
    prior, parts = fin.resolve_total_debt(facts, at=date(2024, 9, 30))
    assert latest.value == 1_000 and latest.period_end == date(2025, 9, 30)
    assert prior.value == 1_040 and prior.period_end == date(2024, 9, 30) and prior.status == "ok"
    assert all(p.period_end == date(2024, 9, 30) for p in parts)
    none, _ = fin.resolve_total_debt(facts, at=date(2023, 9, 30))
    assert none.value is None and none.status == "missing"


# --- pure DCF math (mirrors the Excel formulas) ------------------------------------------

from dealkit import dcf  # noqa: E402


def test_unlevered_fcf_is_nopat_plus_da_less_capex_less_nwc_build():
    assert dcf.unlevered_fcf(ebit=100.0, tax_rate=0.2, da=10.0, capex=15.0, change_nwc=5.0) == pytest.approx(70.0)
    assert dcf.unlevered_fcf(ebit=100.0, tax_rate=0.2, da=10.0, capex=15.0, change_nwc=-5.0) == pytest.approx(80.0)


def _flat(a: dcf.Assumptions = None, **kw):
    base = dict(growth=[0.10] * 5, ebit_margin=[0.30] * 5, tax_rate=[0.20] * 5, da_pct=[0.05] * 5,
                capex_pct=[0.08] * 5, nwc_pct=[-0.10] * 5, terminal_growth=0.025, exit_multiple=12.0)
    base.update(kw)
    return dcf.Assumptions(**base)


def test_projection_compounds_revenue_and_applies_the_ratios_year_by_year():
    years = dcf.project(base_revenue=1_000.0, base_nwc=-100.0, assumptions=_flat())
    assert [y.year for y in years] == [1, 2, 3, 4, 5]
    y1, y2 = years[0], years[1]
    assert y1.revenue == pytest.approx(1_100.0) and y2.revenue == pytest.approx(1_210.0)
    assert y1.ebit == pytest.approx(330.0)
    assert y1.taxes == pytest.approx(66.0) and y1.nopat == pytest.approx(264.0)
    assert y1.da == pytest.approx(55.0) and y1.capex == pytest.approx(88.0)
    assert y1.nwc == pytest.approx(-110.0) and y1.change_nwc == pytest.approx(-10.0)   # NWC release: source of cash
    assert y1.ufcf == pytest.approx(264.0 + 55.0 - 88.0 + 10.0)
    assert y2.change_nwc == pytest.approx(-121.0 + 110.0)
    assert y1.ebitda == pytest.approx(385.0)


def test_wacc_arithmetic():
    w = dcf.wacc(risk_free=0.04, beta=1.2, erp=0.05, pretax_cost_of_debt=0.06, tax_rate=0.25,
                 equity_value=900.0, debt_value=100.0)
    assert w.cost_of_equity == pytest.approx(0.04 + 1.2 * 0.05)
    assert w.after_tax_cost_of_debt == pytest.approx(0.045)
    assert (w.equity_weight, w.debt_weight) == (pytest.approx(0.9), pytest.approx(0.1))
    assert w.wacc == pytest.approx(0.9 * 0.10 + 0.1 * 0.045)
    debt_free = dcf.wacc(0.04, 1.0, 0.05, 0.06, 0.25, equity_value=500.0, debt_value=0.0)
    assert debt_free.wacc == pytest.approx(0.09) and debt_free.debt_weight == 0.0


def test_terminal_value_both_ways_and_the_cross_checks():
    assert dcf.terminal_value_gordon(ufcf_final=100.0, wacc=0.09, growth=0.025) == pytest.approx(100 * 1.025 / 0.065)
    assert dcf.terminal_value_exit(ebitda_final=200.0, multiple=12.0) == pytest.approx(2_400.0)
    assert dcf.implied_growth(terminal_value=2_400.0, ufcf_final=100.0, wacc=0.09) == pytest.approx(
        (2_400.0 * 0.09 - 100.0) / (2_400.0 + 100.0))
    assert dcf.terminal_value_gordon(100.0, wacc=0.02, growth=0.025) is None      # g >= WACC: not meaningful


def test_valuation_discounts_at_year_end_and_bridges_to_a_share_price():
    ufcfs = [100.0, 110.0, 120.0, 130.0, 140.0]
    v = dcf.valuation(ufcfs=ufcfs, ebitda_final=300.0, wacc=0.10, terminal_growth=0.02, exit_multiple=10.0,
                      debt=500.0, cash=200.0, shares=100.0, price=20.0)
    pv = sum(cf / 1.1 ** t for t, cf in enumerate(ufcfs, start=1))
    assert v.pv_ufcf == pytest.approx(pv)
    tv_g = 140.0 * 1.02 / 0.08
    assert v.gordon.terminal_value == pytest.approx(tv_g)
    assert v.gordon.pv_terminal_value == pytest.approx(tv_g / 1.1 ** 5)
    assert v.gordon.enterprise_value == pytest.approx(pv + tv_g / 1.1 ** 5)
    assert v.gordon.equity_value == pytest.approx(v.gordon.enterprise_value - 500.0 + 200.0)
    assert v.gordon.implied_price == pytest.approx(v.gordon.equity_value / 100.0)
    assert v.gordon.upside == pytest.approx(v.gordon.implied_price / 20.0 - 1)
    assert v.gordon.terminal_share == pytest.approx(v.gordon.pv_terminal_value / v.gordon.enterprise_value)
    assert v.exit.terminal_value == pytest.approx(3_000.0)
    assert v.exit.enterprise_value == pytest.approx(pv + 3_000.0 / 1.1 ** 5)
    assert v.gordon.implied_exit_multiple == pytest.approx(tv_g / 300.0)
    assert v.exit.implied_growth == pytest.approx((3_000.0 * 0.10 - 140.0) / (3_000.0 + 140.0))


def test_valuation_with_missing_pieces_is_none_not_a_crash():
    v = dcf.valuation(ufcfs=[100.0] * 5, ebitda_final=300.0, wacc=0.10, terminal_growth=0.02, exit_multiple=10.0,
                      debt=None, cash=200.0, shares=100.0, price=20.0)
    assert v.gordon.enterprise_value is not None and v.gordon.equity_value is None and v.gordon.upside is None


def test_sensitivity_grids_vary_wacc_against_growth_and_against_the_exit_multiple():
    kw = dict(ufcfs=[100.0, 110.0, 120.0, 130.0, 140.0], ebitda_final=300.0, debt=500.0, cash=200.0,
              shares=100.0, price=20.0)
    base = dcf.valuation(wacc=0.10, terminal_growth=0.02, exit_multiple=10.0, **kw)
    g = dcf.sensitivity_growth(wacc=0.10, wacc_step=0.005, growth=0.02, growth_step=0.0025, **kw)
    assert g.row_values == pytest.approx([0.09, 0.095, 0.10, 0.105, 0.11])
    assert g.col_values == pytest.approx([0.015, 0.0175, 0.02, 0.0225, 0.025])
    assert g.cells[2][2] == pytest.approx(base.gordon.implied_price)
    assert g.cells[0][4] > g.cells[4][0]                                  # low WACC, high growth: highest price
    m = dcf.sensitivity_exit(wacc=0.10, wacc_step=0.005, exit_multiple=10.0, multiple_step=1.0, **kw)
    assert m.col_values == pytest.approx([8.0, 9.0, 10.0, 11.0, 12.0])
    assert m.cells[2][2] == pytest.approx(base.exit.implied_price)
    assert m.cells[0][4] > m.cells[4][0]


# --- defaults from the LTM data ---------------------------------------------------------------

def _inputs(**kw):
    base = dict(revenue=1_000.0, prior_revenue=900.0, ebit=300.0, da=50.0, capex=80.0, nwc=-100.0, nwc_prior=-90.0,
                pretax_income=310.0, income_tax=62.0, interest_expense=6.0, total_debt=100.0, total_debt_prior=140.0,
                cash=200.0, price=20.0, shares=100.0, beta=1.1, risk_free=0.04)
    base.update(kw)
    return dcf.DcfInputs(**base)


def test_default_assumptions_come_from_the_ltm_figures_and_say_so():
    a = dcf.default_assumptions(_inputs())
    assert a.growth[0] == pytest.approx(1_000.0 / 900.0 - 1)
    assert a.growth[-1] == pytest.approx(a.terminal_growth)                     # fades to the terminal rate
    assert all(a.growth[i] > a.growth[i + 1] for i in range(4))
    assert a.ebit_margin == [pytest.approx(0.30)] * 5
    assert a.tax_rate == [pytest.approx(0.20)] * 5
    assert a.da_pct == [pytest.approx(0.05)] * 5
    assert a.capex_pct == [pytest.approx(0.08)] * 5
    assert a.nwc_pct == [pytest.approx(-0.10)] * 5
    assert a.terminal_growth == dcf.DEFAULT_TERMINAL_GROWTH
    ev = 20.0 * 100.0 + 100.0 - 200.0
    assert a.exit_multiple == pytest.approx(ev / 350.0)                          # today's LTM EV/EBITDA
    assert "LTM revenue growth" in a.basis["growth"] and "11.1%" in a.basis["growth"]
    assert "LTM EBIT margin" in a.basis["ebit_margin"] and "30.0%" in a.basis["ebit_margin"]
    assert "effective tax rate" in a.basis["tax_rate"]
    assert "EV/EBITDA" in a.basis["exit_multiple"]
    assert a.flags == []


def test_default_tax_rate_falls_back_to_statutory_when_the_effective_rate_is_implausible():
    a = dcf.default_assumptions(_inputs(income_tax=-5.0))
    assert a.tax_rate == [0.21] * 5 and "statutory" in a.basis["tax_rate"]
    assert any("tax" in f for f in a.flags)


def test_defaults_with_missing_inputs_use_flagged_conventions_not_fakes():
    a = dcf.default_assumptions(_inputs(prior_revenue=None, capex=None, nwc=None, nwc_prior=None))
    assert a.growth == [a.terminal_growth] * 5 and "missing" in a.basis["growth"]
    assert a.capex_pct == a.da_pct and "D&A" in a.basis["capex_pct"]                # maintenance capex = D&A
    assert a.nwc_pct == [0.0] * 5 and "missing" in a.basis["nwc_pct"]
    assert len(a.flags) == 3
    nm = dcf.default_assumptions(_inputs(prior_revenue=0.0))
    assert nm.growth == [nm.terminal_growth] * 5


def test_default_wacc_inputs_cost_of_debt_from_interest_over_average_debt():
    w = dcf.default_wacc_inputs(_inputs())
    assert w.pretax_cost_of_debt == pytest.approx(6.0 / 120.0)
    assert "average" in w.basis["pretax_cost_of_debt"]
    assert w.erp == dcf.DEFAULT_ERP and "Damodaran" in w.basis["erp"]
    assert w.beta == 1.1 and w.risk_free == 0.04
    assert w.flags == []
    only_latest = dcf.default_wacc_inputs(_inputs(total_debt_prior=None))
    assert only_latest.pretax_cost_of_debt == pytest.approx(6.0 / 100.0) and only_latest.flags
    no_interest = dcf.default_wacc_inputs(_inputs(interest_expense=None))
    assert no_interest.pretax_cost_of_debt == pytest.approx(0.04 + dcf.DEFAULT_DEBT_SPREAD)
    assert "spread" in no_interest.basis["pretax_cost_of_debt"]
    no_beta = dcf.default_wacc_inputs(_inputs(beta=None, risk_free=None))
    assert no_beta.beta == 1.0 and no_beta.risk_free == dcf.DEFAULT_RISK_FREE and len(no_beta.flags) == 2


# --- Yahoo inputs: beta and the 10-year Treasury -----------------------------------------------

from dealkit.market import beta_figure, risk_free_figure  # noqa: E402

AS_OF = "2026-12-14T20:00+00:00"
YF = "Yahoo Finance via yfinance"


def test_beta_figure_from_yahoo_info():
    fig = beta_figure("MSFT", {"beta": 0.95, "as_of": AS_OF, "source": YF})
    assert (fig.metric, fig.value, fig.status, fig.tag, fig.unit) == ("beta", 0.95, "ok", "info.beta", "x")
    assert fig.source == YF and fig.period_end == date(2026, 12, 14)
    missing = beta_figure("MSFT", {"beta": None, "as_of": AS_OF, "source": YF})
    assert missing.value is None and missing.status == "missing" and "beta" in missing.note


def test_risk_free_figure_converts_the_percent_quote_to_a_decimal():
    fig = risk_free_figure({"yield": 4.12, "symbol": "^TNX", "as_of": AS_OF, "source": YF})
    assert fig.metric == "risk_free" and fig.value == pytest.approx(0.0412) and fig.unit == "%"
    assert fig.tag == "^TNX" and fig.status == "ok" and "10-year" in fig.label.lower() or "10-Year" in fig.label
    assert risk_free_figure({"yield": None, "symbol": "^TNX", "as_of": AS_OF, "source": YF}).status == "missing"


# --- the extra EDGAR figures a DCF needs, and the pipeline on fakes -------------------------------

from dealkit import comps  # noqa: E402
from dealkit.cache import Cache  # noqa: E402
from dealkit.models import Figure  # noqa: E402
from tests.test_financials import FY24, FY25, Q1_24_YTD, Q1_25_YTD, Q1_26_YTD  # noqa: E402


def _ltm_set(tag, fy, ytd, prior_ytd):
    """FY to Jun-25 + YTD to Sep-25 - YTD to Sep-24: an LTM to 2025-09-30 of fy + ytd - prior_ytd."""
    return [mk(tag, fy, "2024-07-01", "2025-06-30", form="10-K", filed="2025-07-30"),
            mk(tag, ytd, "2025-07-01", "2025-09-30", filed="2025-10-29"),
            mk(tag, prior_ytd, "2024-07-01", "2024-09-30", filed="2024-10-29")]


CAPEX = "PaymentsToAcquirePropertyPlantAndEquipment"
PRETAX = "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"
ALL_FACTS = (
    [FY25, FY24, Q1_26_YTD, Q1_25_YTD, Q1_24_YTD]                      # revenue LTM 1050, prior 930
    + _ltm_set("OperatingIncomeLoss", 300, 90, 75)                      # 315
    + _ltm_set("DepreciationDepletionAndAmortization", 50, 15, 12)       # 53
    + _ltm_set("NetIncomeLoss", 240, 70, 60)
    + _ltm_set("EarningsPerShareDiluted", 2.4, 0.7, 0.6)
    + _ltm_set(PRETAX, 310, 92, 77)                                     # 325
    + _ltm_set("IncomeTaxExpenseBenefit", 62, 18.4, 15.4)               # 65
    + _ltm_set("InterestExpenseNonoperating", 6, 1.5, 1.5)              # 6
    + _ltm_set(CAPEX, 80, 25, 20)                                       # 85
    + NOW + PRIOR
    + [mk("LongTermDebtNoncurrent", 900, None, "2025-09-30"), mk("LongTermDebtNoncurrent", 950, None, "2024-09-30")]
)


def test_dcf_figures_add_capex_nwc_at_two_dates_and_prior_year_debt():
    facts = _by_tag(ALL_FACTS)
    base, _ = fin.assemble_figures(facts)
    extra, parts = dcf.dcf_figures(facts, base)
    assert extra["capex"].value == pytest.approx(85) and extra["capex"].period_end == date(2025, 9, 30)
    assert extra["nwc"].value == (1_000 - 300) - (800 - 50 - 20) and extra["nwc"].period_end == date(2025, 9, 30)
    assert extra["nwc_prior"].value == (900 - 250) - (700 - 40) and extra["nwc_prior"].period_end == date(2024, 9, 30)
    assert extra["nwc_prior"].label.endswith("(prior year)")
    assert extra["total_debt_prior"].value == 950 + 40 and extra["total_debt_prior"].period_end == date(2024, 9, 30)
    assert extra["total_debt_prior"].label.endswith("(prior year)")
    assert base["total_debt"].value == 900 + 50 + 20
    tags = {p.tag for p in parts}
    assert {"AssetsCurrent", "LiabilitiesCurrent", "LongTermDebtNoncurrent"} <= tags
    assert all(p.period_end in (date(2025, 9, 30), date(2024, 9, 30)) for p in parts)


def test_dcf_figures_flag_what_is_missing_instead_of_failing():
    facts = _by_tag([FY25, FY24, Q1_26_YTD, Q1_25_YTD, Q1_24_YTD] + NOW)   # no capex, no prior balance sheet
    base, _ = fin.assemble_figures(facts)
    extra, _ = dcf.dcf_figures(facts, base)
    assert extra["capex"].status == "missing" and CAPEX in extra["capex"].note
    assert extra["nwc"].value is not None
    assert extra["nwc_prior"].status == "missing" and extra["total_debt_prior"].status == "missing"


def _payload(facts):
    gaap: dict = {}
    for f in facts:
        e = {"end": f.end.isoformat(), "val": f.value, "form": f.form, "filed": f.filed.isoformat(),
             "accn": f.accn, "fy": f.end.year, "fp": "FY" if f.form == "10-K" else "Q1"}
        if f.start:
            e["start"] = f.start.isoformat()
        gaap.setdefault(f.tag, {"units": {}})["units"].setdefault(f.unit, []).append(e)
    return {"cik": 1, "entityName": "TEST CORP", "facts": {"us-gaap": gaap}}


class FakeEdgar:
    def __init__(self, **kwargs):
        pass

    def lookup(self, ticker):
        return 1, "TEST CORP"

    def company_facts(self, cik):
        return _payload(ALL_FACTS)


MARKET = {"price": 20.0, "shares": 100e6, "name": "Test Corp", "currency": "USD", "as_of": AS_OF, "source": YF,
          "beta": 1.1}
TREASURY = {"yield": 4.0, "symbol": "^TNX", "as_of": AS_OF, "source": YF}


@pytest.fixture
def fake_pipeline(monkeypatch, tmp_path):
    monkeypatch.setenv("DEALKIT_USER_AGENT", "dealkit-tests/0 (tests@example.com)")
    monkeypatch.setattr(comps, "fetch_market_data", lambda ticker, cache=None: dict(MARKET))
    monkeypatch.setattr(dcf, "fetch_risk_free", lambda cache=None: dict(TREASURY))
    monkeypatch.setattr(dcf, "EdgarClient", FakeEdgar)
    return Cache(tmp_path)


def test_run_dcf_assembles_inputs_defaults_and_sources(fake_pipeline):
    res = dcf.run_dcf("TEST", cache=fake_pipeline)
    i = res.inputs
    assert res.company.ticker == "TEST" and res.company.name == "Test Corp"
    assert (i.revenue, i.prior_revenue, i.ebit, i.da) == (1050, 930, 315, 53)
    assert (i.capex, i.nwc, i.nwc_prior) == (85, -30, -10)
    assert (i.total_debt, i.total_debt_prior, i.cash) == (970, 990, 300)
    assert (i.pretax_income, i.income_tax, i.interest_expense) == (325, 65, 6)
    assert (i.price, i.shares, i.beta, i.risk_free) == (20.0, 100e6, 1.1, 0.04)
    assert res.assumptions.growth[0] == pytest.approx(1050 / 930 - 1)
    assert res.assumptions.ebit_margin[0] == pytest.approx(315 / 1050)
    assert res.wacc_inputs.pretax_cost_of_debt == pytest.approx(6 / 980)
    assert res.wacc_inputs.beta == 1.1 and res.wacc_inputs.risk_free == 0.04
    metrics = {f.metric for f in res.sources}
    assert {"revenue", "capex", "nwc", "nwc_prior", "total_debt_prior", "beta", "risk_free", "shares_diluted"} <= metrics
    assert "beta" in res.company.figures and "risk_free" in res.company.figures
    assert res.market_as_of == AS_OF


def test_compute_mirrors_the_sheet_end_to_end(fake_pipeline):
    res = dcf.run_dcf("TEST", cache=fake_pipeline)
    c = dcf.compute(res)
    a = res.assumptions
    assert c.wacc.wacc == pytest.approx(
        dcf.wacc(0.04, 1.1, dcf.DEFAULT_ERP, 6 / 980, a.tax_rate[0], 20.0 * 100e6, 970).wacc)
    assert len(c.years) == 5 and c.years[0].revenue == pytest.approx(1050 * (1 + a.growth[0]))
    assert c.valuation.gordon.implied_price is not None and c.valuation.exit.implied_price is not None
    assert c.growth_grid.cells[2][2] == pytest.approx(c.valuation.gordon.implied_price)
    assert c.exit_grid.cells[2][2] == pytest.approx(c.valuation.exit.implied_price)
    assert c.ltm_ufcf == pytest.approx(315 * (1 - a.tax_rate[0]) + 53 - 85 - (-30 - -10))


def test_run_dcf_refuses_a_company_without_ebit(fake_pipeline, monkeypatch):
    class NoEbit(FakeEdgar):
        def company_facts(self, cik):
            return _payload([f for f in ALL_FACTS if f.tag != "OperatingIncomeLoss"])
    monkeypatch.setattr(dcf, "EdgarClient", NoEbit)
    with pytest.raises(dcf.DcfInputError, match="EBIT"):
        dcf.run_dcf("TEST", cache=fake_pipeline)


def test_capex_far_above_da_is_flagged_as_an_investment_cycle_not_silently_held_flat():
    # Microsoft LTM Sep-26: capex 39% of revenue against D&A 12%: held flat it dominates the perpetuity value
    a = dcf.default_assumptions(_inputs(capex=392.0, da=123.0))
    assert a.capex_pct == [pytest.approx(0.392)] * 5                       # still the LTM figure, not a guess
    assert any(f.startswith("capex:") and "3.2x D&A" in f and "perpetuity" in f for f in a.flags)
    assert "3.2x D&A" in a.basis["capex_pct"]
    assert dcf.default_assumptions(_inputs(capex=150.0, da=123.0)).flags == []   # 1.2x: normal
