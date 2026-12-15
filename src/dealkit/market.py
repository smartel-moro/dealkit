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
    if cached is not None and ("name" not in cached or "beta" not in cached):
        cached = None          # entry written by an older dealkit without name / beta: refetch
    if cached is not None:
        return cached

    import yfinance as yf  # imported lazily: slow import, and tests never need it

    tk = yf.Ticker(ticker)
    price = shares = currency = name = beta = None
    try:
        fi = tk.fast_info
        price = _fast_info_value(fi, "lastPrice", "last_price", "regularMarketPrice")
        shares = _fast_info_value(fi, "shares")
        currency = _fast_info_value(fi, "currency")
    except Exception:  # yfinance raises assorted things on bad tickers / rate limits
        pass
    try:  # the company's display name lives in the slower quote summary
        info = tk.info or {}
        name = info.get("longName") or info.get("shortName")
        price = price or info.get("currentPrice") or info.get("regularMarketPrice")
        shares = shares or info.get("sharesOutstanding") or info.get("impliedSharesOutstanding")
        currency = currency or info.get("currency")
        beta = info.get("beta")
    except Exception:
        pass

    data = {
        "price": float(price) if price is not None else None,
        "shares": float(shares) if shares is not None else None,
        "name": name,
        "beta": float(beta) if beta is not None and beta == beta else None,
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
    shares = Figure("shares_outstanding", "Shares outstanding (basic)", data["shares"], "shares",
                    tag="fast_info.shares",
                    status="ok" if data["shares"] is not None else "missing",
                    note="" if data["shares"] is not None else "no share count returned", **common)
    return price, shares


def display_name(yahoo_name: Optional[str], edgar_title: str) -> str:
    """Yahoo's mixed-case company name when available; EDGAR's ticker-file
    title (often ALL CAPS, e.g. 'AMAZON COM INC') otherwise."""
    name = (yahoo_name or "").strip()
    return name or edgar_title


def beta_figure(ticker: str, data: dict) -> Figure:
    """Yahoo's published levered beta, as a Figure for the WACC sheet and Sources tab."""
    as_of = date.fromisoformat(data["as_of"][:10])
    beta = data.get("beta")
    return Figure(
        "beta", "Beta (levered, Yahoo Finance)", beta, "x", tag="info.beta", period_end=as_of,
        source=data["source"],
        method=f"Yahoo Finance quote summary for {ticker} as of {data['as_of']} UTC: "
               "levered beta from 5 years of monthly returns against the S&P 500",
        status="ok" if beta is not None else "missing",
        note="" if beta is not None else "Yahoo Finance publishes no beta for this ticker",
    )


TREASURY_SYMBOL = "^TNX"   # CBOE 10-Year Treasury Note Yield index, quoted in percent


def fetch_risk_free(cache: Optional[Cache] = None) -> dict:
    """The 10-year US Treasury yield via Yahoo Finance (^TNX). {"yield": percent or None, ...}."""
    cache = cache or Cache()
    key = f"yfinance:{TREASURY_SYMBOL}"
    cached = cache.get(key, config.MARKET_TTL)
    if cached is not None:
        return cached

    import yfinance as yf

    quote = None
    try:
        fi = yf.Ticker(TREASURY_SYMBOL).fast_info
        quote = _fast_info_value(fi, "lastPrice", "last_price", "regularMarketPrice", "previousClose", "previous_close")
    except Exception:
        pass
    data = {
        "yield": float(quote) if quote is not None else None,
        "symbol": TREASURY_SYMBOL,
        "as_of": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "source": "Yahoo Finance via yfinance",
    }
    if data["yield"] is not None:
        cache.set(key, data)
    return data


def risk_free_figure(data: dict) -> Figure:
    """^TNX is quoted in percent (4.12 = 4.12%); the Figure holds the decimal."""
    as_of = date.fromisoformat(data["as_of"][:10])
    pct = data.get("yield")
    symbol = data.get("symbol", TREASURY_SYMBOL)
    return Figure(
        "risk_free", "Risk-free rate (10-year US Treasury yield)", None if pct is None else pct / 100, "%",
        tag=symbol, period_end=as_of, source=data["source"],
        method=f"CBOE 10-Year Treasury Note Yield index ({symbol}) quote as of {data['as_of']} UTC, "
               "quoted in percent and divided by 100",
        status="ok" if pct is not None else "missing",
        note="" if pct is not None else f"no quote returned for {symbol}",
    )
