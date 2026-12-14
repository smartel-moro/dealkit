"""Pure valuation math. No I/O, no pandas: easy to test, easy to read.

Conventions
-----------
* Inputs are floats in a consistent unit (the caller decides: raw dollars or
  millions) or ``None`` when the source data was missing.
* A multiple returns a float, the string ``"NM"`` (not meaningful: the
  denominator is zero or negative, the standard banker convention) or
  ``None`` when an input was missing.
"""
from __future__ import annotations

from statistics import mean, median
from typing import Union

Number = Union[float, int]
Multiple = Union[float, str, None]  # float | "NM" | None

NM = "NM"


def _missing(*values) -> bool:
    return any(v is None for v in values)


# --- EV bridge -------------------------------------------------------------

def market_cap(price: Number | None, shares: Number | None) -> float | None:
    if _missing(price, shares):
        return None
    return float(price) * float(shares)


def net_debt(debt: Number | None, cash: Number | None) -> float | None:
    """Total debt less cash & short-term investments. Negative = net cash."""
    if _missing(debt, cash):
        return None
    return float(debt) - float(cash)


def enterprise_value(market_cap: Number | None, net_debt: Number | None) -> float | None:
    if _missing(market_cap, net_debt):
        return None
    return float(market_cap) + float(net_debt)


def ebitda(operating_income: Number | None, da: Number | None) -> float | None:
    """EBITDA = operating income (EBIT) + depreciation & amortization."""
    if _missing(operating_income, da):
        return None
    return float(operating_income) + float(da)


# --- multiples -------------------------------------------------------------

def _ratio(numerator: Number | None, denominator: Number | None) -> Multiple:
    if _missing(numerator, denominator):
        return None
    if float(denominator) <= 0:
        return NM
    return float(numerator) / float(denominator)


def ev_to_revenue(ev: Number | None, revenue: Number | None) -> Multiple:
    return _ratio(ev, revenue)


def ev_to_ebitda(ev: Number | None, ebitda: Number | None) -> Multiple:
    return _ratio(ev, ebitda)


def price_to_earnings(price: Number | None, eps: Number | None) -> Multiple:
    return _ratio(price, eps)


# --- growth & margin -------------------------------------------------------

def growth(current: Number | None, prior: Number | None) -> Multiple:
    """Period-over-period growth as a fraction (0.10 == 10%)."""
    if _missing(current, prior):
        return None
    if float(prior) <= 0:
        return NM
    return float(current) / float(prior) - 1.0


def margin(numerator: Number | None, revenue: Number | None) -> Multiple:
    """numerator / revenue as a fraction."""
    return _ratio(numerator, revenue)


# --- summary statistics ----------------------------------------------------

def summary_stats(values: list[Multiple]) -> dict[str, float | None]:
    """Mean / median / high / low over the numeric values only.

    ``"NM"`` and ``None`` are skipped, matching what Excel's AVERAGE/MEDIAN/
    MAX/MIN do with text cells in the exported sheet.
    """
    nums = [float(v) for v in values if isinstance(v, (int, float))]
    if not nums:
        return {"mean": None, "median": None, "high": None, "low": None}
    return {
        "mean": mean(nums),
        "median": median(nums),
        "high": max(nums),
        "low": min(nums),
    }


# --- one comps row -----------------------------------------------------------

def compute_row(
    *,
    price: Number | None,
    shares: Number | None,
    debt: Number | None,
    cash: Number | None,
    revenue: Number | None,
    prior_revenue: Number | None,
    operating_income: Number | None,
    da: Number | None,
    net_income: Number | None,
    eps: Number | None,
) -> dict[str, Multiple]:
    """Compute every derived figure for one company from its raw inputs.

    This mirrors the Excel formulas exactly, so the CLI summary and the
    sheet always agree.
    """
    mc = market_cap(price, shares)
    nd = net_debt(debt, cash)
    ev = enterprise_value(mc, nd)
    ebitda_ = ebitda(operating_income, da)
    return {
        "market_cap": mc,
        "net_debt": nd,
        "enterprise_value": ev,
        "ebitda": ebitda_,
        "net_income": net_income,
        "ev_revenue": ev_to_revenue(ev, revenue),
        "ev_ebitda": ev_to_ebitda(ev, ebitda_),
        "pe": price_to_earnings(price, eps),
        "revenue_growth": growth(revenue, prior_revenue),
        "ebitda_margin": margin(ebitda_, revenue),
    }
