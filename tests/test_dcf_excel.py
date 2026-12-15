"""The DCF workbook: Assumptions / WACC / DCF sheets with live formulas, Sources and Tag Map."""
from datetime import date

import pytest
from openpyxl import load_workbook

from dealkit import dcf
from dealkit import recalc
from dealkit.dcf_excel import A, D, W, write_dcf_workbook
from dealkit.models import Figure
from tests.test_excel import company, fig

AS_OF = "2026-12-14T20:00+00:00"
YF = "Yahoo Finance via yfinance"


def result(**overrides):
    """A realistic target: $2.0B revenue growing 25%, 25% EBIT margin, 20% tax, net debt $600M, $100 shares."""
    c = company("TGT", "Target Corp")
    c.figures["pretax_income"] = fig("pretax_income", "Pre-tax income", 480e6)
    c.figures["income_tax"] = fig("income_tax", "Income tax expense", 96e6)
    c.figures["interest_expense"] = fig("interest_expense", "Interest expense", 40e6)
    c.figures["capex"] = fig("capex", "Capital expenditures", 150e6, tag="PaymentsToAcquirePropertyPlantAndEquipment")
    c.figures["nwc"] = fig("nwc", "Net working capital (ex cash & debt)", -200e6, tag="(AssetsCurrent - cash) - (LiabilitiesCurrent - debt)")
    c.figures["nwc_prior"] = fig("nwc_prior", "Net working capital (ex cash & debt) (prior year)", -160e6)
    c.figures["total_debt_prior"] = fig("total_debt_prior", "Total debt (prior year)", 1_200e6)
    c.figures["beta"] = Figure("beta", "Beta (levered, Yahoo Finance)", 1.2, "x", tag="info.beta", status="ok",
                               source=YF, period_end=date(2026, 12, 14), method="Yahoo quote summary")
    c.figures["risk_free"] = Figure("risk_free", "Risk-free rate (10-year US Treasury yield)", 0.04, "%", tag="^TNX",
                                    status="ok", source=YF, period_end=date(2026, 12, 14), method="^TNX quote / 100")
    for key, value in overrides.items():
        f = c.figures[key]
        f.value, f.status, f.note = value, "missing" if value is None else f.status, "no data for tags: X, Y"
    inputs = dcf.inputs_from(c)
    return dcf.DcfResult(c, inputs, dcf.default_assumptions(inputs), dcf.default_wacc_inputs(inputs),
                         sources=list(c.figures.values()), market_as_of=AS_OF)


@pytest.fixture
def res():
    return result()


@pytest.fixture
def book(res, tmp_path):
    path = tmp_path / "dcf.xlsx"
    write_dcf_workbook(res, path)
    return load_workbook(path)


def test_sheet_names_and_title(book):
    assert book.sheetnames == ["Assumptions", "WACC", "DCF", "Sources", "Tag Map"]
    assert book["Assumptions"]["A1"].value.startswith("DCF: Target Corp (TGT)")
    assert book._fonts[0].name == "Arial"


def test_ltm_inputs_are_blue_in_millions_with_a_source_column(book):
    ws = book["Assumptions"]
    rev = ws[A["revenue"]]
    assert rev.value == 2_000.0 and rev.font.color.rgb.endswith("0000FF") and '"M"' in rev.number_format
    assert ws[A["capex"]].value == 150.0 and ws[A["nwc"]].value == -200.0 and ws[A["nwc_prior"]].value == -160.0
    assert ws[A["debt_prior"]].value == 1_200.0 and ws[A["price"]].value == 100.0 and ws[A["shares"]].value == 50.0
    label_col, source_col = "A", "D"
    r = ws[A["capex"]].row
    assert "Capital expenditures" in ws[f"{label_col}{r}"].value
    assert "PaymentsToAcquirePropertyPlantAndEquipment" in ws[f"{source_col}{r}"].value
    assert "LTM to 2025-09-30" in ws[f"{source_col}{ws[A['revenue']].row}"].value


def test_ltm_derived_rows_are_formulas_on_the_input_cells(book):
    ws = book["Assumptions"]
    rev, prior, ebit, da, capex, nwc, nwc_prior = (A[k] for k in ("revenue", "prior_revenue", "ebit", "da", "capex", "nwc", "nwc_prior"))
    assert ws[A["ltm_growth"]].value == f'=IFERROR({rev}/{prior}-1,"n/a")'
    assert ws[A["ltm_margin"]].value == f'=IFERROR({ebit}/{rev},"n/a")'
    assert ws[A["ltm_etr"]].value == f'=IFERROR({A["tax"]}/{A["pretax"]},"n/a")'
    assert ws[A["ltm_capex_pct"]].value == f'=IFERROR({capex}/{rev},"n/a")'
    assert ws[A["ltm_change_nwc"]].value == f'=IFERROR({nwc}-{nwc_prior},"n/a")'
    assert ws[A["ltm_ufcf"]].value == (
        f'=IFERROR({ebit}*(1-{A["tax_rate_y1"]})+{da}-{capex}-{A["ltm_change_nwc"]},"n/a")')
    assert ws[A["market_cap"]].value == f'=IFERROR({A["price"]}*{A["shares"]},"n/a")'
    assert ws[A["ev"]].value == f'=IFERROR({A["market_cap"]}+{A["debt"]}-{A["cash"]},"n/a")'
    assert ws[A["ltm_ufcf"]].font.color.rgb.endswith("000000")


def test_driver_inputs_default_to_ltm_values_with_reference_and_basis(book, res):
    ws = book["Assumptions"]
    a = res.assumptions
    g1, g5 = ws[A["growth_y1"]], ws[A["growth_y5"]]
    assert g1.value == pytest.approx(0.25) and g5.value == pytest.approx(a.terminal_growth)
    assert g1.font.color.rgb.endswith("0000FF") and "%" in g1.number_format
    r = g1.row
    assert ws[f"G{r}"].value == f"={A['ltm_growth']}"            # black reference next to the blue inputs
    assert "LTM revenue growth 25.0%" in ws[f"H{r}"].value
    assert ws[A["margin_y1"]].value == pytest.approx(0.25) and ws[A["tax_rate_y1"]].value == pytest.approx(0.20)
    assert ws[A["da_pct_y1"]].value == pytest.approx(0.05) and ws[A["capex_pct_y1"]].value == pytest.approx(0.075)
    assert ws[A["nwc_pct_y1"]].value == pytest.approx(-0.10)
    assert ws[A["terminal_growth"]].value == dcf.DEFAULT_TERMINAL_GROWTH
    assert ws[A["exit_multiple"]].value == pytest.approx((100 * 50 + 1_000 - 400) / 600)
    assert ws[f"G{ws[A['exit_multiple']].row}"].value == f"={A['ev_ebitda']}"
    assert ws[A["wacc_step"]].value == dcf.WACC_STEP and ws[A["growth_step"]].value == dcf.GROWTH_STEP
    assert ws[A["multiple_step"]].value == dcf.MULTIPLE_STEP


def test_wacc_sheet_is_capm_plus_weights_as_formulas_with_green_cross_sheet_links(book):
    ws = book["WACC"]
    assert ws[W["risk_free"]].value == 0.04 and ws[W["beta"]].value == 1.2 and ws[W["erp"]].value == dcf.DEFAULT_ERP
    assert ws[W["risk_free"]].font.color.rgb.endswith("0000FF")
    assert ws[W["cost_of_equity"]].value == f"={W['risk_free']}+{W['beta']}*{W['erp']}"
    assert ws[W["interest"]].value == f"=Assumptions!{A['interest']}"
    assert ws[W["interest"]].font.color.rgb.endswith("008000")                      # green = other sheet
    assert ws[W["avg_debt"]].value == f"=AVERAGE(Assumptions!{A['debt']},Assumptions!{A['debt_prior']})"
    assert ws[W["pretax_kd"]].value == f'=IFERROR({W["interest"]}/{W["avg_debt"]},"n/a")'
    assert ws[W["pretax_kd"]].font.color.rgb.endswith("000000")
    assert ws[W["tax_rate"]].value == f"=Assumptions!{A['tax_rate_y1']}"
    assert ws[W["after_tax_kd"]].value == f"={W['pretax_kd']}*(1-{W['tax_rate']})"
    assert ws[W["equity"]].value == f"=Assumptions!{A['market_cap']}"
    assert ws[W["debt"]].value == f"=Assumptions!{A['debt']}"
    assert ws[W["equity_weight"]].value == f"={W['equity']}/({W['equity']}+{W['debt']})"
    assert ws[W["wacc"]].value == (f"={W['equity_weight']}*{W['cost_of_equity']}"
                                   f"+{W['debt_weight']}*{W['after_tax_kd']}")
    r = ws[W["erp"]].row
    assert "Damodaran" in ws[f"C{r}"].value


def test_dcf_sheet_projects_from_the_assumption_cells(book):
    ws = book["DCF"]
    assert ws[D["wacc"]].value == f"=WACC!{W['wacc']}" and ws[D["wacc"]].font.color.rgb.endswith("008000")
    assert ws["B7"].value == f"=Assumptions!{A['revenue']}"
    assert ws["C7"].value == f"=B7*(1+Assumptions!{A['growth_y1']})"
    assert ws["D7"].value == f"=C7*(1+Assumptions!{A['growth_y2']})"
    assert ws["G7"].value == f"=F7*(1+Assumptions!{A['growth_y5']})"
    assert ws["C9"].value == f"=C7*Assumptions!{A['margin_y1']}"
    assert ws["C11"].value == f"=-C9*Assumptions!{A['tax_rate_y1']}"
    assert ws["C12"].value == "=C9+C11"
    assert ws["C13"].value == f"=C7*Assumptions!{A['da_pct_y1']}"
    assert ws["C14"].value == f"=-C7*Assumptions!{A['capex_pct_y1']}"
    assert ws["C15"].value == f"=C7*Assumptions!{A['nwc_pct_y1']}"
    assert ws["B15"].value == f"=IF(ISNUMBER(Assumptions!{A['nwc']}),Assumptions!{A['nwc']},0)"
    assert ws["C16"].value == "=-(C15-B15)"
    assert ws["C17"].value == "=C12+C13+C14+C16"
    assert ws["C18"].value == "=C9+C13"
    assert ws["C6"].value == 1 and ws["G6"].value == 5
    assert ws["C21"].value == f"=1/(1+{D['wacc_abs']})^C6" and ws["C22"].value == "=C17*C21"
    assert ws[D["pv_sum"]].value == "=SUM(C22:G22)"
    assert ws["B17"].value == f"=Assumptions!{A['ltm_ufcf']}"            # LTM column is the actual, for reference
    assert "$" in ws["C7"].number_format and "%" in ws["C8"].number_format


def test_terminal_value_both_ways_and_the_equity_bridge(book):
    ws = book["DCF"]
    g, x = D["gordon_col"], D["exit_col"]       # the two method columns
    assert ws[f"{g}26"].value == f"=Assumptions!{A['terminal_growth']}"
    assert ws[f"{x}26"].value == f"=Assumptions!{A['exit_multiple']}"
    assert ws[f"{g}27"].value == f'=IF({D["wacc_abs"]}<={g}26,"NM",G17*(1+{g}26)/({D["wacc_abs"]}-{g}26))'
    assert ws[f"{x}27"].value == f"=G18*{x}26"
    assert ws[f"{g}28"].value == f'=IFERROR({g}27*G21,"NM")'
    assert ws[f"{g}29"].value == f'=IFERROR({D["pv_sum_abs"]}+{g}28,"NM")'
    assert ws[f"{g}30"].value == f'=IFERROR(-Assumptions!{A["debt"]},"n/a")'
    assert ws[f"{g}31"].value == f"=Assumptions!{A['cash']}" and ws[f"{x}31"].value == f"=Assumptions!{A['cash']}"
    assert ws[f"{g}32"].value == f'=IFERROR({g}29+{g}30+{g}31,"n/a")'
    assert ws[f"{g}33"].value == f"=Assumptions!{A['shares']}"
    assert ws[f"{g}34"].value == f'=IFERROR({g}32/{g}33,"n/a")'
    assert ws[f"{g}35"].value == f"=Assumptions!{A['price']}"
    assert ws[f"{g}36"].value == f'=IFERROR({g}34/{g}35-1,"n/a")'
    assert ws[f"{g}37"].value == f'=IFERROR({g}28/{g}29,"n/a")'
    assert ws[f"{g}38"].value == f'=IFERROR({g}27/G18,"n/a")'                                   # implied exit multiple
    assert ws[f"{x}38"].value == f'=IFERROR(({x}27*{D["wacc_abs"]}-G17)/({x}27+G17),"n/a")'      # implied growth
    assert D["implied_price_gordon"] == f"{g}34" and D["implied_price_exit"] == f"{x}34"


def test_sensitivity_grids_are_formulas_cell_by_cell_on_the_header_cells(book):
    ws = book["DCF"]
    top, left = D["grid1_top"], D["grid1_left"]          # header row / header column of grid 1
    centre_row = top + 3
    assert ws[f"{left}{centre_row}"].value == f"={D['wacc_abs']}"
    assert ws[f"{left}{centre_row - 1}"].value == f"={left}{centre_row}-Assumptions!${A['wacc_step'][0]}${A['wacc_step'][1:]}"
    assert ws[f"{left}{centre_row + 2}"].value == f"={left}{centre_row + 1}+Assumptions!${A['wacc_step'][0]}${A['wacc_step'][1:]}"
    assert ws[f"E{top}"].value == f"=Assumptions!{A['terminal_growth']}"
    assert ws[f"D{top}"].value == f"=E{top}-Assumptions!${A['growth_step'][0]}${A['growth_step'][1:]}"
    assert ws[f"G{top}"].value == f"=F{top}+Assumptions!${A['growth_step'][0]}${A['growth_step'][1:]}"
    r = top + 1
    assert ws[f"C{r}"].value == (
        f'=IFERROR(IF(${left}{r}<=C${top},"NM",(NPV(${left}{r},$C$17:$G$17)'
        f'+$G$17*(1+C${top})/(${left}{r}-C${top})/(1+${left}{r})^$G$6'
        f'+${D["gordon_col"]}$30+${D["gordon_col"]}$31)/${D["gordon_col"]}$33),"n/a")')
    assert ws[f"G{top + 5}"].value.startswith(f'=IFERROR(IF(${left}{top + 5}<=G${top}')
    top2 = D["grid2_top"]
    assert ws[f"E{top2}"].value == f"=Assumptions!{A['exit_multiple']}"
    assert ws[f"C{top2}"].value == f"=D{top2}-Assumptions!${A['multiple_step'][0]}${A['multiple_step'][1:]}"
    assert ws[f"C{top2 + 1}"].value == (
        f'=IFERROR((NPV(${left}{top2 + 1},$C$17:$G$17)+$G$18*C${top2}/(1+${left}{top2 + 1})^$G$6'
        f'+${D["gordon_col"]}$30+${D["gordon_col"]}$31)/${D["gordon_col"]}$33,"n/a")')
    assert '"x"' in ws[f"C{top2}"].number_format and "%" in ws[f"C{top}"].number_format
    assert "$" in ws[f"C{r}"].number_format


def test_sources_tab_lists_edgar_and_yahoo_inputs(book):
    ws = book["Sources"]
    header = [c.value for c in ws[1]]
    rows = [r for r in ws.iter_rows(min_row=2, values_only=True) if r[0] == "TGT"]
    metrics = {r[header.index("Metric")]: r for r in rows}
    assert "Capital expenditures" in metrics and "Net working capital (ex cash & debt) (prior year)" in metrics
    assert metrics["Beta (levered, Yahoo Finance)"][header.index("Source")] == YF
    assert metrics["Risk-free rate (10-year US Treasury yield)"][header.index("XBRL Tag / Field")] == "^TNX"
    assert metrics["Beta (levered, Yahoo Finance)"][header.index("Link")].startswith("https://finance.yahoo.com")
    assert book["Tag Map"]["A1"].value == "Metric key"
    keys = [r[0] for r in book["Tag Map"].iter_rows(min_row=2, values_only=True)]
    assert "capex" in keys and "nwc" in keys


def test_flags_and_conventions_are_listed_under_the_assumptions(tmp_path):
    res_ = result(capex=None, nwc=None, nwc_prior=None)
    path = tmp_path / "flagged.xlsx"
    write_dcf_workbook(res_, path)
    wb = load_workbook(path)
    ws = wb["Assumptions"]
    capex = ws[A["capex"]]
    assert capex.value == "n/a" and capex.font.color.rgb.endswith("C00000") and capex.comment is not None
    assert ws[A["capex_pct_y1"]].value == pytest.approx(0.05)          # = D&A %, the flagged convention
    texts = [c.value for row in ws.iter_rows(min_col=1, max_col=1) for c in row if isinstance(c.value, str)]
    assert any(t.startswith("Flag: capex:") and "D&A" in t for t in texts)
    assert any(t.startswith("Flag: NWC:") for t in texts)
    assert any(t.startswith("Legend:") for t in texts)
    assert wb["DCF"]["B14"].value == f'=IFERROR(-Assumptions!{A["capex"]},"n/a")'


@pytest.mark.skipif(recalc.find_soffice() is None, reason="LibreOffice not installed")
@pytest.mark.parametrize("overrides", [{}, {"capex": None, "nwc": None, "nwc_prior": None, "total_debt_prior": None}])
def test_recalculated_workbook_has_no_errors_and_matches_the_python_mirror(tmp_path, overrides):
    res_ = result(**overrides)
    path = tmp_path / "dcf.xlsx"
    write_dcf_workbook(res_, path)
    out = recalc.recalc_workbook(path)
    assert out.errors == {} and out.filled == out.formulas
    c = dcf.compute(res_)
    wb = load_workbook(path, data_only=True)
    assert wb["WACC"][W["wacc"]].value == pytest.approx(c.wacc.wacc, rel=1e-9)
    assert wb["DCF"][D["implied_price_gordon"]].value == pytest.approx(c.valuation.gordon.implied_price, rel=1e-9)
    assert wb["DCF"][D["implied_price_exit"]].value == pytest.approx(c.valuation.exit.implied_price, rel=1e-9)
    assert wb["DCF"]["G7"].value == pytest.approx(c.years[-1].revenue / 1e6, rel=1e-9)
    top, left = D["grid1_top"], D["grid1_left"]
    assert wb["DCF"][f"C{top + 1}"].value == pytest.approx(c.growth_grid.cells[0][0], rel=1e-9)
    assert wb["DCF"][f"G{top + 5}"].value == pytest.approx(c.growth_grid.cells[4][4], rel=1e-9)
    top2 = D["grid2_top"]
    assert wb["DCF"][f"E{top2 + 3}"].value == pytest.approx(c.exit_grid.cells[2][2], rel=1e-9)
    ltm = wb["Assumptions"][A["ltm_ufcf"]].value
    assert ltm == "n/a" if c.ltm_ufcf is None else ltm == pytest.approx(c.ltm_ufcf / 1e6, rel=1e-9)
