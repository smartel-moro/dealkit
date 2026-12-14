"""IFRS / 20-F filers have no us-gaap facts: skipped with a reason, never a row of guesses."""
import pytest

from dealkit import comps
from dealkit.financials import UnsupportedFiler, describe_filer, parse_companyfacts

IFRS_PAYLOAD = {"facts": {
    "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"form": "20-F", "val": 1}]}}},
    "ifrs-full": {"Revenue": {"units": {"EUR": [{"form": "20-F", "val": 1, "end": "2025-12-31", "filed": "2026-02-26"}],
                                        "USD": [{"form": "20-F", "val": 1, "end": "2025-12-31", "filed": "2026-02-26"}]}}},
}}


def test_describe_filer_names_taxonomies_and_forms():
    d = describe_filer(IFRS_PAYLOAD)
    assert "ifrs-full" in d and "20-F" in d and "dei" not in d
    assert describe_filer({"facts": {}}) == "taxonomies: none; forms: none"


def test_parse_companyfacts_is_empty_for_ifrs_only_payload():
    assert parse_companyfacts(IFRS_PAYLOAD) == {}


class FakeEdgar:
    def lookup(self, ticker):
        return 1000184, "SAP SE"

    def company_facts(self, cik):
        return IFRS_PAYLOAD


def test_build_company_raises_unsupported_filer_before_touching_market_data():
    with pytest.raises(UnsupportedFiler, match="ifrs-full.*20-F.*not supported"):
        comps.build_company("SAP", FakeEdgar(), cache=None)


def test_run_comps_skips_unsupported_peer_with_reason(monkeypatch):
    from tests.test_excel import company
    monkeypatch.setenv("DEALKIT_USER_AGENT", "dealkit-tests/0 (tests@example.com)")

    def fake_build(ticker, edgar, cache):
        if ticker == "SAP":
            raise UnsupportedFiler("no us-gaap facts in 10-K/10-Q filings (taxonomies: ifrs-full; forms: 20-F)")
        return company(ticker, ticker), []

    monkeypatch.setattr(comps, "build_company", fake_build)
    res = comps.run_comps("MSFT", ["GOOGL", "SAP", "CRM"])
    assert [p.ticker for p in res.peers] == ["GOOGL", "CRM"]
    assert len(res.warnings) == 1 and res.warnings[0].startswith("SAP: skipped (no us-gaap facts")
