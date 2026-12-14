import sys
import types

from dealkit import market
from dealkit.cache import Cache


class FakeTicker:
    fast_info = {"lastPrice": 10.0, "shares": 100.0, "currency": "USD"}
    info = {"longName": "Example Corp"}

    def __init__(self, ticker):
        pass


def test_market_cache_entry_without_name_is_refetched(tmp_path, monkeypatch):
    cache = Cache(directory=tmp_path)
    cache.set("yfinance:EX", {"price": 1.0, "shares": 1.0, "currency": "USD", "as_of": "old"})
    # yfinance is imported lazily inside fetch_market_data, so stand in for the module itself
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=FakeTicker))
    data = market.fetch_market_data("EX", cache)
    assert data["name"] == "Example Corp" and data["price"] == 10.0 and data["shares"] == 100.0
    assert market.fetch_market_data("EX", cache) == data          # now served from cache
