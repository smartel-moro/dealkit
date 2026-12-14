"""Diluted-share approximation, Yahoo display names, adjusted EPS / earnings-quality flag."""
from datetime import date

import pytest

from dealkit.comps import diluted_shares_figure
from dealkit.financials import (latest_period_fact, resolve_adjusted_eps, resolve_dilution, resolve_flow)
from dealkit import tags as T
from dealkit.market import display_name
from dealkit.models import CompanyData, Fact, Figure


def flow(tag, value, start, end, form="10-Q", filed=None, accn="a"):
    return Fact(tag=tag, value=value, end=end, start=start, form=form, filed=filed or end, accn=accn)


# --- display name -------------------------------------------------------------------

def test_display_name_prefers_yahoo_mixed_case():
    assert display_name("Amazon.com, Inc.", "AMAZON COM INC") == "Amazon.com, Inc."
    assert display_name("  ", "AMAZON COM INC") == "AMAZON COM INC"
    assert display_name(None, "MICROSOFT CORP") == "MICROSOFT CORP"


# --- dilution ------------------------------------------------------------------------

def test_latest_period_fact_picks_shortest_duration_at_latest_end():
    facts = [
        flow("W", 100, date(2026, 1, 1), date(2026, 9, 30)),   # 9-month YTD
        flow("W", 110, date(2026, 7, 1), date(2026, 9, 30)),   # quarter
        flow("W", 90, date(2025, 7, 1), date(2025, 9, 30)),
    ]
    assert latest_period_fact(facts).value == 110


def test_dilution_factor_from_same_period_counts():
    facts = {
        "WeightedAverageNumberOfDilutedSharesOutstanding": [flow("WeightedAverageNumberOfDilutedSharesOutstanding", 12_300, date(2026, 7, 1), date(2026, 9, 30))],
        "WeightedAverageNumberOfSharesOutstandingBasic": [flow("WeightedAverageNumberOfSharesOutstandingBasic", 12_200, date(2026, 7, 1), date(2026, 9, 30))],
    }
    fig = resolve_dilution(facts)
    assert fig.status == "ok"
    assert fig.value == pytest.approx(12_300 / 12_200)
    assert fig.period_end == date(2026, 9, 30)


def test_dilution_missing_when_counts_absent_or_implausible():
    assert resolve_dilution({}).status == "missing"
    facts = {
        "WeightedAverageNumberOfDilutedSharesOutstanding": [flow("WeightedAverageNumberOfDilutedSharesOutstanding", 20_000, date(2026, 7, 1), date(2026, 9, 30))],
        "WeightedAverageNumberOfSharesOutstandingBasic": [flow("WeightedAverageNumberOfSharesOutstandingBasic", 12_200, date(2026, 7, 1), date(2026, 9, 30))],
    }
    assert resolve_dilution(facts).status == "missing"   # 1.64x is not dilution, it's a data problem


def test_diluted_shares_scales_basic_count_and_falls_back():
    basic = Figure("shares_outstanding", "Shares outstanding (basic)", 1_000.0, "shares", status="ok", source="Yahoo")
    ok = Figure("dilution_factor", "Dilution", 1.02, "x", status="ok", method="m", forms=["10-Q"], filed=[date(2026, 10, 30)], accns=["a"])
    d = diluted_shares_figure(basic, ok)
    assert d.value == pytest.approx(1_020.0) and d.status == "ok"
    missing = Figure("dilution_factor", "Dilution", None, "x", status="missing", note="no counts")
    f = diluted_shares_figure(basic, missing)
    assert f.value == 1_000.0 and f.status == "fallback" and "basic shares used" in f.note


def test_company_uses_diluted_shares_when_present():
    price = Figure("price", "Price", 10.0, "USD")
    basic = Figure("shares_outstanding", "Shares (basic)", 100.0, "shares")
    dil = Figure("shares_diluted", "Diluted", 103.0, "shares")
    c = CompanyData("X", "X Inc", 1, price, basic, {}, shares_diluted=dil)
    assert c.shares_for_market_cap is dil
    assert CompanyData("X", "X Inc", 1, price, basic, {}).shares_for_market_cap is basic


# --- adjusted EPS and earnings quality -----------------------------------------------

def _figs(ebit, ni, eps):
    mk = lambda m, l, v: Figure(m, l, v, "USD", tag=m, period_start=date(2025, 10, 1), period_end=date(2026, 9, 30),
                                forms=["10-Q"], filed=[date(2026, 10, 30)], accns=["x"], status="ok")
    return {"operating_income": mk("operating_income", "EBIT", ebit),
            "net_income": mk("net_income", "Net income", ni),
            "eps_diluted": mk("eps_diluted", "Diluted EPS", eps)}


def _facts(pretax, tax):
    pt = "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"
    return {pt: [flow(pt, pretax, date(2025, 10, 1), date(2026, 9, 30), form="10-K")],
            "IncomeTaxExpenseBenefit": [flow("IncomeTaxExpenseBenefit", tax, date(2025, 10, 1), date(2026, 9, 30), form="10-K")]}


def test_alphabet_style_investment_gains_are_flagged_and_stripped():
    # EBIT 157, pre-tax 287.6 (130.6 of non-operating gains), tax 51.9, NI 235.7, EPS 19.15
    figs = _figs(157.0, 235.7, 19.15)
    adj, pretax, tax = resolve_adjusted_eps(figs, _facts(287.6, 51.9))
    assert pretax.value == 287.6 and tax.value == 51.9
    assert adj.status == "check" and figs["eps_diluted"].status == "check"
    assert "45%" in figs["eps_diluted"].note                      # 130.6 / 287.6
    etr = 51.9 / 287.6
    expected_ni = 235.7 - 130.6 * (1 - etr)
    assert adj.value == pytest.approx(19.15 * expected_ni / 235.7, rel=1e-4)
    assert adj.value < 11                                           # ~10.5: P/E goes from 14x to ~26x


def test_small_nonoperating_items_are_not_flagged():
    figs = _figs(163.2, 142.6, 19.15)                               # Microsoft-like: 14.4 of 177.6 = 8%
    adj, _, _ = resolve_adjusted_eps(figs, _facts(177.6, 35.0))
    assert adj.status == "ok" and figs["eps_diluted"].status == "ok"
    assert adj.value == pytest.approx(19.15 * (142.6 - 14.4 * (1 - 35.0 / 177.6)) / 142.6, rel=1e-4)


def test_adjusted_eps_missing_without_pretax_or_with_losses():
    figs = _figs(100.0, 80.0, 1.0)
    adj, pretax, _ = resolve_adjusted_eps(figs, {})
    assert adj.status == "missing" and pretax.status == "missing"
    figs = _figs(100.0, -5.0, -0.1)
    adj, _, _ = resolve_adjusted_eps(figs, _facts(90.0, 1.0))
    assert adj.status == "missing"


def test_statutory_rate_when_effective_rate_implausible():
    figs = _figs(100.0, 150.0, 1.5)                                 # tax benefit on positive pre-tax: ETR < 0
    adj, _, _ = resolve_adjusted_eps(figs, _facts(140.0, -10.0))
    assert "statutory" in adj.method
    assert adj.value == pytest.approx(1.5 * (150.0 - 40.0 * 0.79) / 150.0, rel=1e-4)


# --- stale tags --------------------------------------------------------------------------

def _ltm_set(tag, fy_end_year, fy, ytd, prior_ytd):
    """FY ending May 31 + YTD to Aug 31 + prior YTD: enough for a proper LTM to Aug 31."""
    y = fy_end_year
    return [flow(tag, fy, date(y - 1, 6, 1), date(y, 5, 31), form="10-K"),
            flow(tag, ytd, date(y, 6, 1), date(y, 8, 31)),
            flow(tag, prior_ytd, date(y - 1, 6, 1), date(y - 1, 8, 31))]


def test_resolve_flow_ignores_a_tag_abandoned_years_ago():
    old = T.PRETAX_INCOME.candidates[0]
    facts = {old: _ltm_set(old, 2018, 12.89e9, 2.54e9, 2.50e9)}        # Oracle: last filed in 2018
    fig = resolve_flow(T.PRETAX_INCOME, facts, as_of=date(2026, 8, 31))
    assert fig.status == "missing" and "stale data ignored" in fig.note and "2018-08-31" in fig.note
    # unanchored, the old data is still the best available
    assert resolve_flow(T.PRETAX_INCOME, facts).value == pytest.approx(12.89e9 + 2.54e9 - 2.50e9)


def test_resolve_flow_still_accepts_an_annual_only_tag_within_a_year():
    tag = T.DEPRECIATION_AMORTIZATION.candidates[0]
    facts = {tag: [flow(tag, 50.0, date(2025, 1, 1), date(2025, 12, 31), form="10-K")]}
    fig = resolve_flow(T.DEPRECIATION_AMORTIZATION, facts, as_of=date(2026, 9, 30))   # 9 months behind: used, but flagged
    assert fig.value == 50.0 and fig.status == "fallback"
    assert "273 days before the LTM window" in fig.note
    # the same tag with data for the anchor period is not flagged
    facts[tag].append(flow(tag, 60.0, date(2025, 10, 1), date(2026, 9, 30), form="10-K"))
    assert resolve_flow(T.DEPRECIATION_AMORTIZATION, facts, as_of=date(2026, 9, 30)).status == "ok"


def test_latest_period_fact_ignores_stale_periods():
    facts = [flow("W", 100, date(2018, 6, 1), date(2018, 8, 31))]
    assert latest_period_fact(facts, as_of=date(2026, 8, 31)) is None
    assert latest_period_fact(facts).value == 100


def test_pretax_income_derived_from_net_income_plus_tax_when_tag_is_stale():
    # Oracle LTM to Aug-26: EBIT 23.06, NI 18.92, tax 2.81, EPS 6.38; pre-tax tag only has 2018 data
    figs = _figs(23.06, 18.92, 6.38)
    old = T.PRETAX_INCOME.candidates[0]
    facts = {old: _ltm_set(old, 2018, 12.89, 2.54, 2.50),
             "IncomeTaxExpenseBenefit": [flow("IncomeTaxExpenseBenefit", 2.81, date(2025, 10, 1), date(2026, 9, 30), form="10-K")]}
    adj, pretax, tax = resolve_adjusted_eps(figs, facts, as_of=date(2026, 9, 30))
    assert pretax.status == "fallback" and pretax.value == pytest.approx(21.73)
    assert "derived" in pretax.method and "2018" in pretax.method
    assert adj.status == "ok" and figs["eps_diluted"].status == "ok"          # 1.33 / 21.73 = 6%: no flag
    assert adj.value == pytest.approx(6.38 * (18.92 + 1.33 * (1 - 2.81 / 21.73)) / 18.92, rel=1e-3)
