"""Unit tests for the pure valuation math in dealkit.multiples.

All inputs are plain floats (or None for "source data missing").
Multiples return a float, the string "NM" (not meaningful, e.g. negative
denominator) or None (an input was missing).
"""
import math

import pytest

from dealkit import multiples as m


# --- EV bridge -------------------------------------------------------------

def test_market_cap_is_price_times_shares():
    assert m.market_cap(price=100.0, shares=50.0) == 5_000.0


def test_market_cap_missing_input_is_none():
    assert m.market_cap(None, 50.0) is None
    assert m.market_cap(100.0, None) is None


def test_net_debt_is_debt_minus_cash():
    assert m.net_debt(debt=1_000.0, cash=400.0) == 600.0


def test_net_debt_can_be_negative_for_net_cash_companies():
    assert m.net_debt(debt=100.0, cash=400.0) == -300.0


def test_enterprise_value_is_market_cap_plus_net_debt():
    assert m.enterprise_value(market_cap=5_000.0, net_debt=-300.0) == 4_700.0


def test_ebitda_is_operating_income_plus_da():
    assert m.ebitda(operating_income=800.0, da=200.0) == 1_000.0


def test_ebitda_missing_component_is_none():
    assert m.ebitda(800.0, None) is None


# --- multiples -------------------------------------------------------------

def test_ev_to_revenue():
    assert m.ev_to_revenue(ev=4_700.0, revenue=2_350.0) == pytest.approx(2.0)


def test_ev_to_ebitda():
    assert m.ev_to_ebitda(ev=4_700.0, ebitda=470.0) == pytest.approx(10.0)


def test_ev_to_ebitda_negative_ebitda_is_not_meaningful():
    assert m.ev_to_ebitda(ev=4_700.0, ebitda=-50.0) == "NM"
    assert m.ev_to_ebitda(ev=4_700.0, ebitda=0.0) == "NM"


def test_price_to_earnings():
    assert m.price_to_earnings(price=100.0, eps=5.0) == pytest.approx(20.0)


def test_price_to_earnings_negative_eps_is_not_meaningful():
    assert m.price_to_earnings(price=100.0, eps=-1.0) == "NM"


def test_multiples_propagate_missing_inputs_as_none():
    assert m.ev_to_revenue(None, 100.0) is None
    assert m.ev_to_ebitda(100.0, None) is None
    assert m.price_to_earnings(None, 5.0) is None


# --- growth & margin -------------------------------------------------------

def test_revenue_growth():
    assert m.growth(current=110.0, prior=100.0) == pytest.approx(0.10)


def test_revenue_growth_prior_zero_or_negative_is_not_meaningful():
    assert m.growth(current=110.0, prior=0.0) == "NM"
    assert m.growth(current=110.0, prior=-5.0) == "NM"


def test_ebitda_margin():
    assert m.margin(numerator=250.0, revenue=1_000.0) == pytest.approx(0.25)


def test_margin_with_zero_revenue_is_not_meaningful():
    assert m.margin(numerator=250.0, revenue=0.0) == "NM"


# --- summary statistics ----------------------------------------------------

def test_summary_stats_ignore_nm_and_none():
    stats = m.summary_stats([10.0, 20.0, "NM", None, 30.0])
    assert stats["mean"] == pytest.approx(20.0)
    assert stats["median"] == pytest.approx(20.0)
    assert stats["high"] == 30.0
    assert stats["low"] == 10.0


def test_summary_stats_with_no_numeric_values_are_none():
    stats = m.summary_stats(["NM", None])
    assert stats == {"mean": None, "median": None, "high": None, "low": None}


def test_summary_stats_median_of_even_count():
    assert m.summary_stats([1.0, 2.0, 3.0, 4.0])["median"] == pytest.approx(2.5)


# --- end-to-end row --------------------------------------------------------

def test_compute_row_from_inputs():
    row = m.compute_row(
        price=100.0, shares=50.0, debt=1_000.0, cash=400.0,
        revenue=2_000.0, prior_revenue=1_600.0,
        operating_income=500.0, da=100.0, net_income=380.0, eps=7.6,
    )
    assert row["market_cap"] == 5_000.0
    assert row["net_debt"] == 600.0
    assert row["enterprise_value"] == 5_600.0
    assert row["ebitda"] == 600.0
    assert row["ev_revenue"] == pytest.approx(2.8)
    assert row["ev_ebitda"] == pytest.approx(5_600.0 / 600.0)
    assert row["pe"] == pytest.approx(100.0 / 7.6)
    assert row["revenue_growth"] == pytest.approx(0.25)
    assert row["ebitda_margin"] == pytest.approx(0.30)


def test_compute_row_with_missing_da_leaves_ebitda_metrics_none_but_others_intact():
    row = m.compute_row(
        price=100.0, shares=50.0, debt=1_000.0, cash=400.0,
        revenue=2_000.0, prior_revenue=1_600.0,
        operating_income=500.0, da=None, net_income=380.0, eps=7.6,
    )
    assert row["ebitda"] is None
    assert row["ev_ebitda"] is None
    assert row["ebitda_margin"] is None
    assert row["ev_revenue"] == pytest.approx(2.8)
    assert not math.isnan(row["pe"])
