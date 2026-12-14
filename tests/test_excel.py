"""The exported workbook: layout, live formulas, colours, flags, sources."""
from datetime import date

import pytest
from openpyxl import load_workbook

from dealkit.excel import write_comps_workbook, COLUMNS, col_letter
from dealkit.models import CompanyData, Figure


def fig(metric, label, value, unit="USD", tag="SomeTag", status="ok", note=""):
    return Figure(metric, label, value, unit, tag=tag, period_start=date(2024, 10, 1),
                  period_end=date(2025, 9, 30), method="LTM", forms=["10-K", "10-Q"],
                  filed=[date(2025, 10, 29)], accns=["0001-25-000001"], status=status, note=note)


def company(ticker, name, *, da=100.0, debt=1_000.0, cik=123, da_fallback=False):
    figures = {
        "revenue": fig("revenue", "Revenue", 2_000e6),
        "prior_revenue": fig("prior_revenue", "Revenue (prior-year LTM)", 1_600e6),
        "operating_income": fig("operating_income", "EBIT", 500e6),
        "depreciation_amortization": (
            fig("depreciation_amortization", "D&A", da * 1e6, tag="Depreciation + AmortizationOfIntangibleAssets",
                status="fallback", note="no combined D&A tag; built as depreciation + amortization of intangibles")
            if da_fallback else
            fig("depreciation_amortization", "D&A", da * 1e6) if da is not None
            else Figure("depreciation_amortization", "D&A", None, "USD", status="missing",
                        note="no data for tags: DepreciationDepletionAndAmortization, Depreciation")
        ),
        "net_income": fig("net_income", "Net income", 380e6),
        "eps_diluted": fig("eps_diluted", "Diluted EPS", 7.6, unit="USD/shares"),
        "total_debt": fig("total_debt", "Total debt", debt * 1e6),
        "cash": fig("cash", "Cash & ST investments", 400e6),
    }
    price = Figure("price", "Share price", 100.0, "USD", status="ok", source="Yahoo Finance via yfinance",
                   period_end=date(2025, 12, 1), method="quote")
    shares = Figure("shares_outstanding", "Shares outstanding", 50e6, "shares", status="ok",
                    source="Yahoo Finance via yfinance", period_end=date(2025, 12, 1), method="quote")
    return CompanyData(ticker=ticker, name=name, cik=cik, price=price, shares_outstanding=shares, figures=figures)


@pytest.fixture
def workbook(tmp_path):
    target = company("TGT", "Target Corp")
    peers = [company("PA", "Peer A", da_fallback=True), company("PB", "Peer B", da=None)]
    path = tmp_path / "comps.xlsx"
    write_comps_workbook(target, peers, path, source_rows={"TGT": [], "PA": [], "PB": []})
    return load_workbook(path)


def C(key):  # column letter for a column key
    return col_letter(key)


def test_sheet_names(workbook):
    assert workbook.sheetnames == ["Comps", "Sources", "Tag Map"]


def test_target_row_is_first_and_highlighted(workbook):
    ws = workbook["Comps"]
    assert ws[f"{C('ticker')}6"].value == "TGT"
    assert ws[f"{C('company')}6"].fill.fgColor.rgb.endswith("FFF2CC")
    assert ws[f"{C('ticker')}7"].value == "PA"
    assert ws[f"{C('ticker')}8"].value == "PB"


def test_inputs_are_blue_values_in_millions(workbook):
    ws = workbook["Comps"]
    rev = ws[f"{C('revenue')}6"]
    assert rev.value == 2_000.0           # stored in $M
    assert rev.font.color.rgb.endswith("0000FF")
    assert '"M"' in rev.number_format
    assert ws[f"{C('shares')}6"].value == 50.0  # millions of shares


def test_derived_cells_are_live_formulas_in_black(workbook):
    ws = workbook["Comps"]
    mc = ws[f"{C('market_cap')}6"]
    assert mc.value == f'=IFERROR({C("price")}6*{C("shares")}6,"n/a")'
    assert mc.font.color.rgb.endswith("000000")
    assert ws[f"{C('net_debt')}6"].value == f'=IFERROR({C("debt")}6-{C("cash")}6,"n/a")'
    assert ws[f"{C('ev')}6"].value == f'=IFERROR({C("market_cap")}6+{C("net_debt")}6,"n/a")'
    assert ws[f"{C('ebitda')}7"].value == f'=IFERROR({C("ebit")}7+{C("da")}7,"n/a")'


def test_multiples_reference_input_cells_and_guard_denominators(workbook):
    ws = workbook["Comps"]
    ev, rev, ebitda, price, eps = C("ev"), C("revenue"), C("ebitda"), C("price"), C("eps")
    assert ws[f"{C('ev_revenue')}7"].value == f'=IFERROR(IF({rev}7<=0,"NM",{ev}7/{rev}7),"n/a")'
    assert ws[f"{C('ev_ebitda')}7"].value == f'=IFERROR(IF({ebitda}7<=0,"NM",{ev}7/{ebitda}7),"n/a")'
    assert ws[f"{C('pe')}7"].value == f'=IFERROR(IF({eps}7<=0,"NM",{price}7/{eps}7),"n/a")'
    assert '"x"' in ws[f"{C('ev_ebitda')}7"].number_format
    assert "%" in ws[f"{C('margin')}7"].number_format


def test_missing_input_is_flagged_not_crashed(workbook):
    ws = workbook["Comps"]
    da = ws[f"{C('da')}8"]
    assert da.value == "n/a"
    assert da.comment is not None and "DepreciationDepletionAndAmortization" in da.comment.text
    assert "D&A" in ws[f"{C('flags')}8"].value


def test_summary_rows_cover_peers_only(workbook):
    ws = workbook["Comps"]
    labels = {ws[f"A{r}"].value: r for r in range(9, 16) if ws[f"A{r}"].value}
    assert {"Peer Mean", "Peer Median", "Peer High", "Peer Low"} <= set(labels)
    col = C("ev_ebitda")
    assert ws[f"{col}{labels['Peer Mean']}"].value == f'=IFERROR(AVERAGE({col}7:{col}8),"n/a")'
    assert ws[f"{col}{labels['Peer Median']}"].value == f'=IFERROR(MEDIAN({col}7:{col}8),"n/a")'
    assert ws[f"{col}{labels['Peer High']}"].value == f'=IFERROR(MAX({col}7:{col}8),"n/a")'
    assert ws[f"{col}{labels['Peer Low']}"].value == f'=IFERROR(MIN({col}7:{col}8),"n/a")'


def test_sources_tab_lists_every_figure_with_tag_and_period(workbook):
    ws = workbook["Sources"]
    header = [c.value for c in ws[1]]
    for col in ("Ticker", "Metric", "XBRL Tag / Field", "Period End", "Form(s)", "Status"):
        assert col in header
    rows = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        if r[header.index("Ticker")] is None:
            break  # end of the table (footer follows after a blank row)
        rows.append(r)
    tickers = {r[header.index("Ticker")] for r in rows}
    assert tickers == {"TGT", "PA", "PB"}
    metrics_for_pb = {r[header.index("Metric")] for r in rows if r[header.index("Ticker")] == "PB"}
    assert "D&A" in metrics_for_pb and "Share price" in metrics_for_pb
    da_row = next(r for r in rows if r[header.index("Ticker")] == "PB" and r[header.index("Metric")] == "D&A")
    assert da_row[header.index("Status")] == "missing"


def test_column_spec_is_consistent():
    keys = [c.key for c in COLUMNS]
    assert len(keys) == len(set(keys))
    assert keys[0] == "company" and keys[-1] == "flags"


def test_workbook_default_font_is_arial(workbook):
    ws = workbook["Comps"]
    assert workbook._fonts[0].name == "Arial"          # stylesheet default font
    assert ws["A40"].font.name == "Arial"              # an unstyled cell inherits it
    assert workbook._named_styles["Normal"].font.name == "Arial"


def test_only_flagged_inputs_carry_comments(workbook):
    ws = workbook["Comps"]
    # ok inputs: no triangle, even though the figure has a methodology note in Sources
    assert ws[f"{C('revenue')}6"].comment is None
    assert ws[f"{C('eps')}6"].comment is None
    assert ws[f"{C('shares')}6"].comment is None
    # fallback input: comment explains the substitution
    da_pa = ws[f"{C('da')}7"].comment
    assert da_pa is not None and "fallback" in da_pa.text and "AmortizationOfIntangibleAssets" in da_pa.text
    # missing input: comment lists the tags tried (from the earlier test)
    assert ws[f"{C('da')}8"].comment is not None
    total = sum(1 for row in ws.iter_rows() for c in row if c.comment is not None)
    assert total == 2


def test_check_status_cells_get_comment_and_adj_pe_column(tmp_path):
    from openpyxl import load_workbook
    from dealkit.excel import write_comps_workbook
    t = company("T", "Target")
    t.figures["eps_diluted"].status = "check"
    t.figures["eps_diluted"].note = "earnings quality: non-operating items are 45% of pre-tax income"
    t.figures["adjusted_eps"] = fig("adjusted_eps", "Adj. diluted EPS", 10.5, "USD/shares", status="check")
    p = tmp_path / "c.xlsx"
    write_comps_workbook(t, [company("PA", "Peer A")], p)
    ws = load_workbook(p)["Comps"]
    assert ws[f"{C('eps')}6"].comment is not None and "45%" in ws[f"{C('eps')}6"].comment.text
    assert ws[f"{C('adj_eps')}6"].value == 10.5
    assert ws[f"{C('adj_pe')}6"].value.startswith("=IFERROR(IF(")
    assert C("adj_eps") in ws[f"{C('adj_pe')}6"].value
    headers = [c.value for c in ws[5]]
    assert "Adj. P / E" in headers and "Diluted Shares (M)" in headers


def test_skipped_peers_are_listed_in_the_notes(tmp_path):
    from openpyxl import load_workbook
    from dealkit.excel import write_comps_workbook
    p = tmp_path / "w.xlsx"
    write_comps_workbook(company("T", "Target"), [company("PA", "Peer A")], p,
                         warnings=["SAP: skipped (no us-gaap facts in 10-K/10-Q filings)"])
    ws = load_workbook(p)["Comps"]
    texts = [c.value for row in ws.iter_rows(min_col=1, max_col=1) for c in row if isinstance(c.value, str)]
    assert any(t.startswith("Skipped: SAP: skipped (no us-gaap") for t in texts)
