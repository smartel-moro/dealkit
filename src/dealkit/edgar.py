"""SEC EDGAR client: ticker -> CIK lookup and the XBRL companyfacts endpoint.

Both endpoints are free and need no key, but the SEC requires a User-Agent
identifying you with a contact email (``DEALKIT_USER_AGENT``; see
``config.user_agent``) and caps traffic at 10 req/s.
"""
from __future__ import annotations

import time
from typing import Optional

import requests

from . import config
from .cache import Cache

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"


class EdgarError(RuntimeError):
    pass


class TickerNotFound(EdgarError):
    pass


def normalize_ticker(ticker: str) -> str:
    """EDGAR spells share classes with a dash: BRK.B -> BRK-B."""
    return ticker.strip().upper().replace(".", "-")


class EdgarClient:
    def __init__(self, cache: Optional[Cache] = None, user_agent: Optional[str] = None,
                 min_interval: float = 0.12, timeout: float = 30.0):
        self.cache = cache or Cache()
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": config.user_agent(user_agent),
            "Accept-Encoding": "gzip, deflate",
        })
        self.min_interval = min_interval
        self.timeout = timeout
        self._last_request = 0.0

    # -- transport -------------------------------------------------------------

    def _get_json(self, url: str, ttl, retries: int = 3) -> dict:
        cached = self.cache.get(url, ttl)
        if cached is not None:
            return cached
        for attempt in range(retries):
            wait = self.min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code in (429, 503) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            if resp.status_code == 404:
                raise EdgarError(f"EDGAR returned 404 for {url}")
            resp.raise_for_status()
            data = resp.json()
            self.cache.set(url, data)
            return data
        raise EdgarError(f"EDGAR kept rate-limiting {url}")

    # -- public API -----------------------------------------------------------------

    def ticker_table(self) -> dict[str, dict]:
        """{TICKER: {"cik_str": int, "ticker": str, "title": str}}"""
        raw = self._get_json(TICKERS_URL, config.TICKERS_TTL)
        return {row["ticker"].upper(): row for row in raw.values()}

    def lookup(self, ticker: str) -> tuple[int, str]:
        """Return (CIK, company name) for a ticker."""
        t = normalize_ticker(ticker)
        row = self.ticker_table().get(t)
        if row is None:
            raise TickerNotFound(f"{ticker!r} is not in EDGAR's ticker list "
                                 "(US-listed SEC registrants only)")
        return int(row["cik_str"]), row["title"]

    def company_facts(self, cik: int) -> dict:
        return self._get_json(COMPANYFACTS_URL.format(cik=cik), config.COMPANYFACTS_TTL)

    @staticmethod
    def filing_index_url(cik: int, accn: str) -> str:
        return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn.replace('-', '')}/"

    @staticmethod
    def companyfacts_url(cik: int) -> str:
        return COMPANYFACTS_URL.format(cik=cik)
