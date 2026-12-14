"""Pipeline: tickers in, CompanyData out."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from .cache import Cache
from .edgar import EdgarClient, TickerNotFound, normalize_ticker
from .financials import assemble_figures, parse_companyfacts
from .market import fetch_market_data, market_figures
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


def build_company(ticker: str, edgar: EdgarClient, cache: Cache) -> tuple[CompanyData, list[Figure]]:
    cik, name = edgar.lookup(ticker)
    facts = parse_companyfacts(edgar.company_facts(cik))
    figures, sources = assemble_figures(facts)
    market = fetch_market_data(normalize_ticker(ticker), cache)
    price, shares = market_figures(ticker, market)
    company = CompanyData(
        ticker=normalize_ticker(ticker), name=name, cik=cik,
        price=price, shares_outstanding=shares, figures=figures,
        currency=market.get("currency", "USD"),
    )
    company._market_as_of = market.get("as_of")  # type: ignore[attr-defined]
    return company, sources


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
        except TickerNotFound as exc:
            result.warnings.append(f"{p}: skipped ({exc})")
            continue
        result.peers.append(comp)
        result.sources[comp.ticker] = src
    return result


def summary_row(company: CompanyData) -> dict:
    """Python-side mirror of the sheet's formulas, in $ millions, for the CLI table."""
    m = 1e6
    v = company.value
    row = multiples.compute_row(
        price=company.price.value,
        shares=None if company.shares_outstanding.value is None else company.shares_outstanding.value / m,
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
    row["ticker"], row["name"], row["period_end"] = company.ticker, company.name, company.ltm_period_end
    return row
