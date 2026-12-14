"""Share price and shares outstanding via yfinance (Yahoo Finance).

Market data is the one input EDGAR cannot give us at today's date. Shares
outstanding from Yahoo is the basic count; the Sources tab says so.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from . import config
from .cache import Cache
from .models import Figure


def _fast_info_value(fast_info, *names):
    for name in names:
        try:
            val = fast_info[name]
        except (KeyError, AttributeError, TypeError):
            val = getattr(fast_info, name, None)
        if val is not None and val == val:  # not NaN
            return val
    return None


def fetch_market_data(ticker: str, cache: Optional[Cache] = None) -> dict:
    """Return {"price", "shares", "currency", "as_of", "source"} (values may be None)."""
    cache = cache or Cache()
    key = f"yfinance:{ticker.upper()}"
    cached = cache.get(key, config.MARKET_TTL)
    if cached is not None:
        return cached

    import yfinance as yf  # imported lazily: slow import, and tests never need it

    tk = yf.Ticker(ticker)
    price = shares = currency = None
    try:
        fi = tk.fast_info
        price = _fast_info_value(fi, "lastPrice", "last_price", "regularMarketPrice")
        shares = _fast_info_value(fi, "shares")
        currency = _fast_info_value(fi, "currency")
    except Exception:  # yfinance raises assorted things on bad tickers / rate limits
        pass
    if price is None or shares is None:
        try:
            info = tk.info or {}
            price = price or info.get("currentPrice") or info.get("regularMarketPrice")
            shares = shares or info.get("sharesOutstanding") or info.get("impliedSharesOutstanding")
            currency = currency or info.get("currency")
        except Exception:
            pass

    data = {
        "price": float(price) if price is not None else None,
        "shares": float(shares) if shares is not None else None,
        "currency": currency or "USD",
        "as_of": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "source": "Yahoo Finance via yfinance",
    }
    if data["price"] is not None and data["shares"] is not None:
        cache.set(key, data)
    return data


def market_figures(ticker: str, data: dict) -> tuple[Figure, Figure]:
    as_of = date.fromisoformat(data["as_of"][:10])
    common = dict(source=data["source"], period_end=as_of,
                  method=f"Yahoo Finance quote as of {data['as_of']} UTC")
    price = Figure("price", "Share price", data["price"], data.get("currency", "USD"),
                   tag="fast_info.lastPrice",
                   status="ok" if data["price"] is not None else "missing",
                   note="" if data["price"] is not None else "no quote returned", **common)
    shares = Figure("shares_outstanding", "Shares outstanding", data["shares"], "shares",
                    tag="fast_info.shares",
                    status="ok" if data["shares"] is not None else "missing",
                    note="basic shares outstanding (not diluted)" if data["shares"] is not None
                    else "no share count returned", **common)
    return price, shares
