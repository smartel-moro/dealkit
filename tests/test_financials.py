"""LTM construction and tag resolution from synthetic EDGAR facts."""
from datetime import date

import pytest

from dealkit import financials as fin
from dealkit.models import Fact
from dealkit.tags import TagSpec


def d(s: str) -> date:
    return date.fromisoformat(s)


def mk(tag, val, start, end, form="10-Q", filed=None, accn=None):
    """Build a Fact; flows pass a start date, instants pass start=None."""
    end_d = d(end)
    return Fact(
        tag=tag, value=float(val), end=end_d,
        start=d(start) if start else None,
        form=form, filed=d(filed) if filed else end_d, accn=accn or f"acc-{tag}-{end}",
    )


# Microsoft-style June fiscal year. FY2025 = Jul-2024..Jun-2025.
FY25 = mk("Revenues", 1000, "2024-07-01", "2025-06-30", form="10-K", filed="2025-07-30")
FY24 = mk("Revenues", 900, "2023-07-01", "2024-06-30", form="10-K", filed="2024-07-30")
Q1_26_YTD = mk("Revenues", 300, "2025-07-01", "2025-09-30", filed="2025-10-29")
Q1_25_YTD = mk("Revenues", 250, "2024-07-01", "2024-09-30", filed="2024-10-29")
Q1_24_YTD = mk("Revenues", 220, "2023-07-01", "2023-09-30", filed="2023-10-29")


# --- LTM ----------------------------------------------------------------------

def test_ltm_is_fy_plus_ytd_minus_prior_ytd():
    res = fin.ltm([FY25, FY24, Q1_26_YTD, Q1_25_YTD])
    assert res is not None
    assert res.value == pytest.approx(1000 + 300 - 250)
    assert res.end == d("2025-09-30")
    assert res.start == d("2024-10-01")
    assert "LTM" in res.method
    assert {f.accn for f in res.components} == {FY25.accn, Q1_26_YTD.accn, Q1_25_YTD.accn}


def test_ltm_equals_annual_when_latest_period_is_fiscal_year_end():
    res = fin.ltm([FY25, FY24, Q1_25_YTD])
    assert res.value == 1000
    assert res.end == d("2025-06-30")
    assert res.components == [FY25]


def test_ltm_handles_nine_month_ytd():
    q3_ytd = mk("Revenues", 800, "2024-07-01", "2025-03-31", filed="2025-04-25")
    prior_q3_ytd = mk("Revenues", 700, "2023-07-01", "2024-03-31", filed="2024-04-25")
    res = fin.ltm([FY24, q3_ytd, prior_q3_ytd])
    assert res.value == pytest.approx(900 + 800 - 700)
    assert res.end == d("2025-03-31")


def test_ltm_tolerates_52_53_week_fiscal_calendars():
    # Apple-style: FY ends on the last Saturday of September.
    fy = mk("Revenues", 1000, "2023-10-01", "2024-09-28", form="10-K")
    ytd = mk("Revenues", 300, "2024-09-29", "2024-12-28")
    prior_ytd = mk("Revenues", 250, "2023-10-01", "2023-12-30")
    res = fin.ltm([fy, ytd, prior_ytd])
    assert res.value == pytest.approx(1050)


def test_ltm_dedupes_restated_periods_keeping_latest_filing():
    restated = mk("Revenues", 260, "2024-07-01", "2024-09-30", filed="2025-10-29", accn="restated")
    res = fin.ltm([FY25, Q1_26_YTD, Q1_25_YTD, restated])
    assert res.value == pytest.approx(1000 + 300 - 260)


def test_ltm_as_of_prior_year_for_growth():
    res = fin.ltm([FY25, FY24, Q1_26_YTD, Q1_25_YTD, Q1_24_YTD], as_of=d("2024-09-30"))
    assert res.value == pytest.approx(900 + 250 - 220)
    assert res.end == d("2024-09-30")


def test_ltm_falls_back_to_four_quarter_sum_when_no_annual_anchor():
    qs = [
        mk("Revenues", 100, "2024-10-01", "2024-12-31"),
        mk("Revenues", 110, "2025-01-01", "2025-03-31"),
        mk("Revenues", 120, "2025-04-01", "2025-06-30"),
        mk("Revenues", 130, "2025-07-01", "2025-09-30"),
    ]
    res = fin.ltm(qs)
    assert res.value == pytest.approx(460)
    assert "4 quarters" in res.method


def test_ltm_falls_back_to_latest_annual_when_ytd_bridge_impossible():
    # YTD exists but the prior-year YTD comparative is missing.
    res = fin.ltm([FY25, Q1_26_YTD])
    assert res.value == 1000
    assert res.end == d("2025-06-30")
    assert res.approximate is True


def test_ltm_returns_none_with_no_duration_facts():
    assert fin.ltm([]) is None
    assert fin.ltm([mk("Cash", 5, None, "2025-06-30")]) is None


# --- instants -----------------------------------------------------------------

def test_latest_instant_picks_most_recent_end_then_latest_filing():
    older = mk("Cash", 10, None, "2025-06-30", form="10-K", filed="2025-07-30")
    newer = mk("Cash", 12, None, "2025-09-30", filed="2025-10-29")
    restated_newer = mk("Cash", 13, None, "2025-09-30", filed="2025-11-15", accn="later")
    assert fin.latest_instant([older, newer, restated_newer]) == restated_newer


def test_latest_instant_ignores_flow_facts():
    assert fin.latest_instant([FY25]) is None


# --- tag resolution -------------------------------------------------------------

SPEC = TagSpec("revenue", "Revenue", "USD", "flow", ("Revenues", "SalesRevenueNet"))


def test_resolve_flow_uses_first_candidate_when_it_has_current_data():
    facts = {"Revenues": [FY25, FY24, Q1_26_YTD, Q1_25_YTD]}
    fig = fin.resolve_flow(SPEC, facts)
    assert fig.status == "ok"
    assert fig.tag == "Revenues"
    assert fig.value == pytest.approx(1050)
    assert fig.period_end == d("2025-09-30")
    assert "10-K" in fig.forms and "10-Q" in fig.forms


def test_resolve_flow_falls_back_to_tag_with_fresher_data():
    stale = [mk("Revenues", 500, "2019-01-01", "2019-12-31", form="10-K")]
    fresh = [mk("SalesRevenueNet", v, s, e, form=f) for v, s, e, f in [
        (1000, "2024-07-01", "2025-06-30", "10-K"),
        (300, "2025-07-01", "2025-09-30", "10-Q"),
        (250, "2024-07-01", "2024-09-30", "10-Q"),
    ]]
    fig = fin.resolve_flow(SPEC, {"Revenues": stale, "SalesRevenueNet": fresh})
    assert fig.tag == "SalesRevenueNet"
    assert fig.status == "fallback"
    assert fig.value == pytest.approx(1050)


def test_resolve_flow_missing_when_no_candidate_has_data():
    fig = fin.resolve_flow(SPEC, {"SomethingElse": [FY25]})
    assert fig.status == "missing"
    assert fig.value is None
    assert "Revenues" in fig.note and "SalesRevenueNet" in fig.note


def test_resolve_prior_year_flow_for_growth():
    facts = {"Revenues": [FY25, FY24, Q1_26_YTD, Q1_25_YTD, Q1_24_YTD]}
    cur = fin.resolve_flow(SPEC, facts)
    prior = fin.resolve_flow(SPEC, facts, as_of=cur.period_end.replace(year=cur.period_end.year - 1))
    assert prior.value == pytest.approx(930)


# --- composites: debt and cash ------------------------------------------------------

def test_total_debt_sums_noncurrent_current_and_commercial_paper():
    facts = {
        "LongTermDebtNoncurrent": [mk("LongTermDebtNoncurrent", 900, None, "2025-09-30")],
        "LongTermDebtCurrent": [mk("LongTermDebtCurrent", 100, None, "2025-09-30")],
        "CommercialPaper": [mk("CommercialPaper", 50, None, "2025-09-30")],
    }
    fig, parts = fin.resolve_total_debt(facts)
    assert fig.value == 1050
    assert fig.status == "ok"
    assert {p.tag for p in parts} == {"LongTermDebtNoncurrent", "LongTermDebtCurrent", "CommercialPaper"}


def test_total_debt_without_current_pieces_is_just_noncurrent_but_ok():
    facts = {"LongTermDebtNoncurrent": [mk("LongTermDebtNoncurrent", 900, None, "2025-09-30")]}
    fig, _ = fin.resolve_total_debt(facts)
    assert fig.value == 900
    assert fig.status == "ok"


def test_total_debt_falls_back_to_total_tag_including_current():
    facts = {
        "LongTermDebt": [mk("LongTermDebt", 1000, None, "2025-09-30")],
        "ShortTermBorrowings": [mk("ShortTermBorrowings", 20, None, "2025-09-30")],
    }
    fig, _ = fin.resolve_total_debt(facts)
    assert fig.value == 1020
    assert fig.status == "fallback"


def test_total_debt_missing_when_nothing_reported():
    fig, parts = fin.resolve_total_debt({})
    assert fig.value is None and fig.status == "missing" and parts == []


def test_cash_prefers_reported_total_else_sums_cash_and_sti():
    total = {"CashCashEquivalentsAndShortTermInvestments": [mk("CashCashEquivalentsAndShortTermInvestments", 500, None, "2025-09-30")]}
    fig, _ = fin.resolve_cash(total)
    assert fig.value == 500 and fig.status == "ok"

    parts_only = {
        "CashAndCashEquivalentsAtCarryingValue": [mk("CashAndCashEquivalentsAtCarryingValue", 200, None, "2025-09-30")],
        "MarketableSecuritiesCurrent": [mk("MarketableSecuritiesCurrent", 300, None, "2025-09-30")],
    }
    fig, parts = fin.resolve_cash(parts_only)
    assert fig.value == 500 and fig.status == "ok"
    assert len(parts) == 2


def test_cash_only_without_sti_is_flagged_fallback():
    facts = {"CashAndCashEquivalentsAtCarryingValue": [mk("CashAndCashEquivalentsAtCarryingValue", 200, None, "2025-09-30")]}
    fig, _ = fin.resolve_cash(facts)
    assert fig.value == 200 and fig.status == "fallback"


# --- parsing companyfacts JSON --------------------------------------------------------

def test_parse_companyfacts_filters_forms_and_builds_facts():
    payload = {
        "cik": 789019,
        "entityName": "MICROSOFT CORP",
        "facts": {
            "us-gaap": {
                "Revenues": {"units": {"USD": [
                    {"start": "2024-07-01", "end": "2025-06-30", "val": 1000, "fy": 2025, "fp": "FY",
                     "form": "10-K", "filed": "2025-07-30", "accn": "0001-25-1"},
                    {"start": "2024-07-01", "end": "2025-06-30", "val": 999, "fy": 2025, "fp": "FY",
                     "form": "8-K", "filed": "2025-07-29", "accn": "0001-25-0"},
                ]}},
                "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [
                    {"end": "2025-06-30", "val": 50, "fy": 2025, "fp": "FY",
                     "form": "10-K", "filed": "2025-07-30", "accn": "0001-25-1"},
                ]}},
                "EarningsPerShareDiluted": {"units": {"USD/shares": [
                    {"start": "2024-07-01", "end": "2025-06-30", "val": 3.5, "fy": 2025, "fp": "FY",
                     "form": "10-K", "filed": "2025-07-30", "accn": "0001-25-1"},
                ]}},
            },
            "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": []}}},
        },
    }
    facts = fin.parse_companyfacts(payload)
    assert [f.value for f in facts["Revenues"]] == [1000.0]  # 8-K dropped
    assert facts["CashAndCashEquivalentsAtCarryingValue"][0].is_instant
    assert facts["EarningsPerShareDiluted"][0].unit == "USD/shares"


# --- D&A composite and TTM labelling ------------------------------------------------

def test_da_prefers_combined_tag():
    facts = {
        "DepreciationDepletionAndAmortization": [mk("DepreciationDepletionAndAmortization", 100, "2024-07-01", "2025-06-30", form="10-K")],
        "Depreciation": [mk("Depreciation", 80, "2024-07-01", "2025-06-30", form="10-K")],
    }
    fig, parts = fin.resolve_da(facts)
    assert fig.value == 100 and fig.status == "ok" and parts == []


def test_da_builds_depreciation_plus_amortization_when_no_combined_tag():
    facts = {
        "Depreciation": [mk("Depreciation", 80, "2024-07-01", "2025-06-30", form="10-K")],
        "AmortizationOfIntangibleAssets": [mk("AmortizationOfIntangibleAssets", 20, "2024-07-01", "2025-06-30", form="10-K")],
    }
    fig, parts = fin.resolve_da(facts)
    assert fig.value == 100
    assert fig.status == "fallback"
    assert "amortization" in fig.note
    assert [p.tag for p in parts] == ["Depreciation", "AmortizationOfIntangibleAssets"]


def test_da_depreciation_only_is_flagged():
    facts = {"Depreciation": [mk("Depreciation", 80, "2024-07-01", "2025-06-30", form="10-K")]}
    fig, _ = fin.resolve_da(facts)
    assert fig.value == 80 and fig.status == "fallback" and "understate" in fig.note


def test_twelve_month_fact_from_10q_is_labelled_ttm_not_fiscal_year():
    ttm = mk("NetIncomeLoss", 500, "2024-10-01", "2025-09-30", form="10-Q", filed="2025-10-30")
    res = fin.ltm([ttm])
    assert res.value == 500
    assert "Trailing twelve months" in res.method and "FY" not in res.method


def test_ltm_sum_has_no_float_noise():
    fy = mk("EarningsPerShareDiluted", 10.01, "2024-07-01", "2025-06-30", form="10-K")
    ytd = mk("EarningsPerShareDiluted", 3.33, "2025-07-01", "2025-09-30")
    prior = mk("EarningsPerShareDiluted", 3.03, "2024-07-01", "2024-09-30")
    assert fin.ltm([fy, ytd, prior]).value == 10.31


def test_total_debt_uses_combined_tag_without_double_counting_short_term():
    facts = {
        "DebtLongtermAndShorttermCombinedAmount": [mk("DebtLongtermAndShorttermCombinedAmount", 1000, None, "2025-09-30")],
        "ShortTermBorrowings": [mk("ShortTermBorrowings", 20, None, "2025-09-30")],
    }
    fig, parts = fin.resolve_total_debt(facts)
    assert fig.value == 1000 and fig.status == "fallback" and len(parts) == 1


def test_total_debt_recognises_notes_payable_tags():
    facts = {
        "LongTermNotesAndLoans": [mk("LongTermNotesAndLoans", 900, None, "2025-09-30")],
        "NotesPayableCurrent": [mk("NotesPayableCurrent", 100, None, "2025-09-30")],
    }
    fig, _ = fin.resolve_total_debt(facts)
    assert fig.value == 1000 and fig.status == "ok"


def test_assemble_treats_absent_debt_tags_as_flagged_zero_when_balance_sheet_exists():
    facts = {
        "Revenues": [FY25, FY24, Q1_26_YTD, Q1_25_YTD, Q1_24_YTD],
        "CashAndCashEquivalentsAtCarryingValue": [mk("CashAndCashEquivalentsAtCarryingValue", 200, None, "2025-09-30")],
    }
    figures, _ = fin.assemble_figures(facts)
    debt = figures["total_debt"]
    assert debt.value == 0.0
    assert debt.status == "fallback"
    assert "assumed" in debt.note


def test_assemble_keeps_debt_missing_when_no_balance_sheet_at_all():
    figures, _ = fin.assemble_figures({"Revenues": [FY25, FY24, Q1_26_YTD, Q1_25_YTD]})
    assert figures["total_debt"].value is None and figures["total_debt"].status == "missing"
    assert figures["cash"].status == "missing"
