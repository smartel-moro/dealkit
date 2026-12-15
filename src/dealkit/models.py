"""Data containers shared across the pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional


@dataclass(frozen=True)
class Fact:
    """One XBRL fact from EDGAR's companyfacts endpoint.

    ``start`` is None for instant (balance-sheet) facts.
    """
    tag: str
    value: float
    end: date
    start: Optional[date]
    form: str
    filed: date
    accn: str
    fy: Optional[int] = None
    fp: Optional[str] = None
    unit: str = "USD"

    @property
    def is_instant(self) -> bool:
        return self.start is None

    @property
    def duration_days(self) -> int:
        if self.start is None:
            return 0
        return (self.end - self.start).days + 1


@dataclass
class Figure:
    """A single metric for one company, with full provenance for the Sources tab.

    ``status`` is one of:
      * ``ok``        first-choice tag found and period resolved
      * ``fallback``  a lower-priority tag or an approximation was used (see note)
      * ``check``     the figure is as filed but needs judgment (earnings quality)
      * ``missing``   nothing usable in the filings; value is None
    """
    metric: str
    label: str
    value: Optional[float]
    unit: str
    tag: Optional[str] = None
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    method: str = ""
    forms: list[str] = field(default_factory=list)
    filed: list[date] = field(default_factory=list)
    accns: list[str] = field(default_factory=list)
    status: str = "missing"
    note: str = ""
    source: str = "SEC EDGAR companyfacts"

    @property
    def is_missing(self) -> bool:
        return self.value is None


@dataclass
class CompanyData:
    """Everything the exporter needs for one row of the comps sheet."""
    ticker: str
    name: str
    cik: Optional[int]
    price: Figure
    shares_outstanding: Figure            # basic, from Yahoo
    figures: dict[str, Figure]            # metric key -> Figure
    currency: str = "USD"
    shares_diluted: Optional[Figure] = None  # basic x EDGAR dilution factor; falls back to basic
    market_data: dict = field(default_factory=dict)   # raw Yahoo payload (price, shares, beta, as_of)

    @property
    def shares_for_market_cap(self) -> Figure:
        return self.shares_diluted or self.shares_outstanding

    def value(self, metric: str) -> Optional[float]:
        fig = self.figures.get(metric)
        return None if fig is None else fig.value

    @property
    def ltm_period_end(self) -> Optional[date]:
        rev = self.figures.get("revenue")
        return rev.period_end if rev else None

    @property
    def flags(self) -> list[str]:
        """Human-readable data-quality flags for the sheet."""
        out: list[str] = []
        for fig in [self.price, self.shares_for_market_cap, *self.figures.values()]:
            if fig.status == "missing":
                out.append(f"{fig.label}: missing ({fig.note or 'no usable tag'})")
            elif fig.status == "fallback":
                out.append(f"{fig.label}: {fig.note or 'fallback tag'}")
            elif fig.status == "check" and fig.note:
                out.append(f"{fig.label}: {fig.note}")
        return out
