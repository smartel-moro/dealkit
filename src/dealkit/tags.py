"""Metric -> us-gaap XBRL tag mapping, in fallback order.

Companies tag the same line item differently (Alphabet files ``Revenues``,
Microsoft files ``RevenueFromContractWithCustomerExcludingAssessedTax``), so
every metric carries an ordered list of candidates. The first candidate with
data for the most recent period wins; anything past the first is reported as
a ``fallback`` in the Sources tab.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TagSpec:
    metric: str
    label: str
    unit: str            # "USD" or "USD/shares"
    kind: str            # "flow" (income/cash-flow statement) or "instant" (balance sheet)
    candidates: tuple[str, ...]
    note: str = ""
    # How many leading candidates are interchangeable synonyms. Using one of
    # those is not flagged as a fallback; anything after them is.
    equivalent: int = 1


# --- income statement (flows, LTM) -----------------------------------------

REVENUE = TagSpec(
    "revenue", "Revenue", "USD", "flow",
    (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "RevenuesNetOfInterestExpense",
    ),
    equivalent=3,
)

OPERATING_INCOME = TagSpec(
    "operating_income", "EBIT (operating income)", "USD", "flow",
    ("OperatingIncomeLoss",),
)

DEPRECIATION_AMORTIZATION = TagSpec(
    "depreciation_amortization", "D&A", "USD", "flow",
    (
        "DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAndAmortization",
        "DepreciationAmortizationAndOther",
    ),
    note="Cash-flow statement add-back.",
    equivalent=3,
)
# When no combined D&A tag exists (Microsoft, Alphabet), build it from parts.
DEPRECIATION_ONLY = TagSpec(
    "depreciation_only", "Depreciation", "USD", "flow",
    ("Depreciation", "DepreciationNonproduction"),
    equivalent=2,
)
AMORTIZATION_ONLY = TagSpec(
    "amortization_only", "Amortization of intangibles", "USD", "flow",
    ("AmortizationOfIntangibleAssets", "AmortizationOfIntangibleAssetsExcludingGoodwill"),
    equivalent=2,
)

NET_INCOME = TagSpec(
    "net_income", "Net income", "USD", "flow",
    (
        "NetIncomeLoss",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
        "ProfitLoss",
    ),
)

EPS_DILUTED = TagSpec(
    "eps_diluted", "Diluted EPS", "USD/shares", "flow",
    (
        "EarningsPerShareDiluted",
        "EarningsPerShareBasicAndDiluted",
        "EarningsPerShareBasic",  # last resort, flagged
    ),
    note="LTM EPS = FY EPS + current YTD EPS - prior YTD EPS (standard approximation).",
)

PRETAX_INCOME = TagSpec(
    "pretax_income", "Pre-tax income", "USD", "flow",
    (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ),
    equivalent=2,
    note="Used with EBIT to measure non-operating items for the earnings-quality check.",
)
INCOME_TAX = TagSpec(
    "income_tax", "Income tax expense", "USD", "flow",
    ("IncomeTaxExpenseBenefit",),
)
INTEREST_EXPENSE = TagSpec(
    "interest_expense", "Interest expense", "USD", "flow",
    ("InterestExpenseNonoperating", "InterestExpense", "InterestExpenseDebt"),
    equivalent=3,
    note="Recurring cost of the capital structure: kept in adjusted EPS, not stripped as a one-off.",
)
SHARES_DILUTED_WA = TagSpec(
    "shares_diluted_wa", "Diluted weighted-average shares", "shares", "flow",
    ("WeightedAverageNumberOfDilutedSharesOutstanding",),
    note="Latest reported period, not summed: used only as a ratio to basic.",
)
SHARES_BASIC_WA = TagSpec(
    "shares_basic_wa", "Basic weighted-average shares", "shares", "flow",
    ("WeightedAverageNumberOfSharesOutstandingBasic",),
)
CAPEX = TagSpec(
    "capex", "Capital expenditures", "USD", "flow",
    ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    note="Cash-flow statement outflow, reported as a positive number; subtracted in unlevered free cash flow.",
)

# --- balance sheet (instants, latest) ---------------------------------------

CASH_TOTAL = TagSpec(
    "cash_total", "Cash & ST investments (reported total)", "USD", "instant",
    ("CashCashEquivalentsAndShortTermInvestments",),
)
CASH_ONLY = TagSpec(
    "cash_only", "Cash & equivalents", "USD", "instant",
    (
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "Cash",
    ),
)
SHORT_TERM_INVESTMENTS = TagSpec(
    "short_term_investments", "Short-term investments", "USD", "instant",
    (
        "ShortTermInvestments",
        "MarketableSecuritiesCurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
        "DebtSecuritiesAvailableForSaleCurrent",
    ),
    equivalent=4,
)

ASSETS_CURRENT = TagSpec(
    "assets_current", "Total current assets", "USD", "instant",
    ("AssetsCurrent",),
    note="Net working capital = (current assets - cash & ST investments) - (current liabilities - current debt).",
)
LIABILITIES_CURRENT = TagSpec(
    "liabilities_current", "Total current liabilities", "USD", "instant",
    ("LiabilitiesCurrent",),
)

DEBT_NONCURRENT = TagSpec(
    "debt_noncurrent", "Long-term debt (non-current)", "USD", "instant",
    (
        "LongTermDebtNoncurrent",
        "LongTermNotesAndLoans",          # Oracle
        "LongTermNotesPayable",
        "LongTermDebtAndCapitalLeaseObligations",
        "LongTermDebtAndFinanceLeaseObligationsNoncurrent",
    ),
    equivalent=3,
)
DEBT_CURRENT = TagSpec(
    "debt_current", "Current portion of long-term debt", "USD", "instant",
    (
        "LongTermDebtCurrent",
        "NotesPayableCurrent",
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
        "LongTermDebtAndFinanceLeaseObligationsCurrent",
    ),
    equivalent=2,
)
DEBT_SHORT_TERM = TagSpec(
    "debt_short_term", "Short-term borrowings / commercial paper", "USD", "instant",
    ("ShortTermBorrowings", "CommercialPaper"),
    equivalent=2,
)
DEBT_ALL_IN = TagSpec(
    "debt_all_in", "Total debt, long- and short-term combined", "USD", "instant",
    ("DebtLongtermAndShorttermCombinedAmount",),
    note="Already includes current portion and short-term borrowings; nothing is added to it.",
)
DEBT_TOTAL_INCL_CURRENT = TagSpec(
    "debt_total", "Total long-term debt (incl. current portion)", "USD", "instant",
    (
        "LongTermDebt",
        "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
        "DebtAndCapitalLeaseObligations",
        "DebtInstrumentCarryingAmount",
    ),
)
DEBT_CURRENT_CATCHALL = TagSpec(
    "debt_current_catchall", "Debt, current (catch-all)", "USD", "instant",
    ("DebtCurrent",),
    note="Used only when no separate current-portion or short-term borrowing tag exists.",
)

FLOW_SPECS: tuple[TagSpec, ...] = (
    REVENUE, OPERATING_INCOME, DEPRECIATION_AMORTIZATION, DEPRECIATION_ONLY,
    AMORTIZATION_ONLY, NET_INCOME, EPS_DILUTED, PRETAX_INCOME, INCOME_TAX, INTEREST_EXPENSE,
    SHARES_DILUTED_WA, SHARES_BASIC_WA, CAPEX,
)
INSTANT_SPECS: tuple[TagSpec, ...] = (
    CASH_TOTAL, CASH_ONLY, SHORT_TERM_INVESTMENTS, ASSETS_CURRENT, LIABILITIES_CURRENT,
    DEBT_NONCURRENT, DEBT_CURRENT, DEBT_SHORT_TERM, DEBT_ALL_IN, DEBT_TOTAL_INCL_CURRENT,
    DEBT_CURRENT_CATCHALL,
)
ALL_SPECS = FLOW_SPECS + INSTANT_SPECS


def all_tags() -> set[str]:
    return {t for spec in ALL_SPECS for t in spec.candidates}
