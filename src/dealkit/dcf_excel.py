"""The DCF workbook: Assumptions, WACC, DCF, Sources and Tag Map.

Same conventions as the comps workbook (``excel.py``): Arial, blue = hardcoded
input, black = formula, and here green = a formula that pulls from another
sheet. Every number a reader would want to challenge is an input cell with
its basis written next to it; everything downstream is a live formula, so the
model survives being overridden cell by cell. The two sensitivity grids are
built formula by formula (not Excel data tables, which LibreOffice cannot
evaluate), each cell re-running the whole valuation for its row/column pair.

Cell addresses are kept in ``A`` (Assumptions), ``W`` (WACC) and ``D`` (DCF)
so the writer, the tests and the README all point at the same cells.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import __version__
from . import dcf as M
from .excel import (BLACK, BLUE, FILL_GROUP, FILL_HEADER, FILL_STATS, FILL_TARGET, FMT_PCT, FMT_PRICE, FMT_SHARES_M,
                    FMT_USD_M, FMT_X, GREEN, GREY, RED, THIN, WHITE, _font, _set_default_font, _write_sources_sheet,
                    _write_tagmap_sheet)
from .models import Figure

FMT_FACTOR = "0.0000"
FMT_BETA = "0.00"
FILL_INPUT = PatternFill("solid", fgColor="FFFFFBE6")
YEAR_COLS = ("B", "C", "D", "E", "F", "G")          # DCF sheet: LTM, Year 1..5
DRIVER_COLS = ("B", "C", "D", "E", "F")             # Assumptions sheet: Year 1..5

# --- Assumptions sheet map ---------------------------------------------------------------------
BASE_ROWS = (   # key, label, figure lookup, number format, scale
    ("revenue", "Revenue (LTM)", "revenue", FMT_USD_M, 1e6),
    ("prior_revenue", "Revenue (prior-year LTM)", "prior_revenue", FMT_USD_M, 1e6),
    ("ebit", "EBIT (operating income, LTM)", "operating_income", FMT_USD_M, 1e6),
    ("da", "D&A (LTM)", "depreciation_amortization", FMT_USD_M, 1e6),
    ("pretax", "Pre-tax income (LTM)", "pretax_income", FMT_USD_M, 1e6),
    ("tax", "Income tax expense (LTM)", "income_tax", FMT_USD_M, 1e6),
    ("interest", "Interest expense (LTM)", "interest_expense", FMT_USD_M, 1e6),
    ("capex", "Capital expenditures (LTM)", "capex", FMT_USD_M, 1e6),
    ("nwc", "Net working capital ex cash & debt (latest)", "nwc", FMT_USD_M, 1e6),
    ("nwc_prior", "Net working capital ex cash & debt (prior year)", "nwc_prior", FMT_USD_M, 1e6),
    ("debt", "Total debt (latest)", "total_debt", FMT_USD_M, 1e6),
    ("debt_prior", "Total debt (prior year)", "total_debt_prior", FMT_USD_M, 1e6),
    ("cash", "Cash & ST investments (latest)", "cash", FMT_USD_M, 1e6),
    ("price", "Share price", "price", FMT_PRICE, 1.0),
    ("shares", "Diluted shares (M)", "shares", FMT_SHARES_M, 1e6),
)
BASE_FIRST = 5
DERIVED_ROWS = (   # key, label, formula template over A[...], number format
    ("ltm_growth", "Revenue growth (LTM vs prior-year LTM)", '=IFERROR({revenue}/{prior_revenue}-1,"n/a")', FMT_PCT),
    ("ltm_margin", "EBIT margin", '=IFERROR({ebit}/{revenue},"n/a")', FMT_PCT),
    ("ltm_etr", "Effective tax rate", '=IFERROR({tax}/{pretax},"n/a")', FMT_PCT),
    ("ltm_da_pct", "D&A % of revenue", '=IFERROR({da}/{revenue},"n/a")', FMT_PCT),
    ("ltm_capex_pct", "Capex % of revenue", '=IFERROR({capex}/{revenue},"n/a")', FMT_PCT),
    ("ltm_nwc_pct", "Net working capital % of revenue", '=IFERROR({nwc}/{revenue},"n/a")', FMT_PCT),
    ("ltm_change_nwc", "Increase in net working capital (LTM)", '=IFERROR({nwc}-{nwc_prior},"n/a")', FMT_USD_M),
    ("ltm_ufcf", "Unlevered free cash flow (LTM)",
     '=IFERROR({ebit}*(1-{tax_rate_y1})+{da}-{capex}-{ltm_change_nwc},"n/a")', FMT_USD_M),
    ("market_cap", "Market capitalization", '=IFERROR({price}*{shares},"n/a")', FMT_USD_M),
    ("ev", "Enterprise value (market cap + debt - cash)", '=IFERROR({market_cap}+{debt}-{cash},"n/a")', FMT_USD_M),
    ("ev_ebitda", "EV / LTM EBITDA", '=IFERROR(IF({ebit}+{da}<=0,"NM",{ev}/({ebit}+{da})),"n/a")', FMT_X),
)
DERIVED_FIRST = BASE_FIRST + len(BASE_ROWS) + 1          # 21
DRIVER_HEADER = DERIVED_FIRST + len(DERIVED_ROWS) + 1    # 33
DRIVERS = (   # key, label, Assumptions attribute, reference key, number format
    ("growth", "Revenue growth", "growth", "ltm_growth", FMT_PCT),
    ("margin", "EBIT margin", "ebit_margin", "ltm_margin", FMT_PCT),
    ("tax_rate", "Tax rate on EBIT", "tax_rate", "ltm_etr", FMT_PCT),
    ("da_pct", "D&A % of revenue", "da_pct", "ltm_da_pct", FMT_PCT),
    ("capex_pct", "Capex % of revenue", "capex_pct", "ltm_capex_pct", FMT_PCT),
    ("nwc_pct", "Net working capital % of revenue", "nwc_pct", "ltm_nwc_pct", FMT_PCT),
)
DRIVER_FIRST = DRIVER_HEADER + 1                          # 34
TERMINAL_FIRST = DRIVER_FIRST + len(DRIVERS) + 1          # 41
STEP_FIRST = TERMINAL_FIRST + 3                           # 44
NOTES_FIRST = STEP_FIRST + 4                              # 48

A: dict[str, str] = {}
for _i, (_k, *_rest) in enumerate(BASE_ROWS):
    A[_k] = f"B{BASE_FIRST + _i}"
for _i, (_k, *_rest) in enumerate(DERIVED_ROWS):
    A[_k] = f"B{DERIVED_FIRST + _i}"
for _i, (_k, *_rest) in enumerate(DRIVERS):
    for _y, _col in enumerate(DRIVER_COLS, start=1):
        A[f"{_k}_y{_y}"] = f"{_col}{DRIVER_FIRST + _i}"
A["terminal_growth"], A["exit_multiple"] = f"B{TERMINAL_FIRST}", f"B{TERMINAL_FIRST + 1}"
A["wacc_step"], A["growth_step"], A["multiple_step"] = (f"B{STEP_FIRST + i}" for i in range(3))

# --- WACC sheet map ------------------------------------------------------------------------------
W = {
    "risk_free": "B5", "beta": "B6", "erp": "B7", "cost_of_equity": "B8",
    "interest": "B11", "avg_debt": "B12", "pretax_kd": "B13", "tax_rate": "B15", "after_tax_kd": "B16",
    "equity": "B19", "debt": "B20", "equity_weight": "B21", "debt_weight": "B22", "wacc": "B24",
}

# --- DCF sheet map -------------------------------------------------------------------------------
D = {
    "header_row": 4, "label_row": 5, "year_row": 6,
    "revenue": 7, "growth": 8, "ebit": 9, "margin": 10, "taxes": 11, "nopat": 12, "da": 13, "capex": 14,
    "nwc": 15, "change_nwc": 16, "ufcf": 17, "ebitda": 18,
    "wacc": "B20", "wacc_abs": "$B$20", "factor": 21, "pv": 22, "pv_sum": "B23", "pv_sum_abs": "$B$23",
    "tv_header": 25, "gordon_col": "C", "exit_col": "D",
    "implied_price_gordon": "C34", "implied_price_exit": "D34",
    "grid1_title": 41, "grid1_top": 42, "grid1_left": "B",
    "grid2_title": 50, "grid2_top": 51,
    "notes": 58,
}


def _abs(addr: str) -> str:
    col = addr.rstrip("0123456789")
    return f"${col}${addr[len(col):]}"


def _style(cell, fmt: Optional[str] = None, color: str = BLACK, bold: bool = False, fill=None, align: str = "right"):
    cell.font = _font(color, bold=bold)
    if fmt:
        cell.number_format = fmt
    cell.alignment = Alignment(horizontal=align, vertical="center")
    if fill is not None:
        cell.fill = fill


def _section(ws, row: int, text: str, width: int = 8) -> None:
    for c in range(1, width + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill = FILL_GROUP
        cell.border = Border(bottom=THIN)
    ws.cell(row=row, column=1, value=text).font = _font(bold=True, size=9)


def _label(ws, addr_or_row, text: str, bold: bool = False, indent: int = 0, italic: bool = False) -> None:
    row = addr_or_row if isinstance(addr_or_row, int) else int(addr_or_row.lstrip("ABCDEFGHIJ"))
    cell = ws.cell(row=row, column=1, value=text)
    cell.font = _font(bold=bold, italic=italic)
    cell.alignment = Alignment(indent=indent)


def _source_text(fig: Figure) -> str:
    if fig.value is None:
        return f"MISSING: {fig.note or 'no usable tag'}"
    src = "SEC EDGAR" if fig.source.startswith("SEC EDGAR") else fig.source.replace(" via yfinance", "")
    period = ""
    if fig.period_start and fig.period_end:
        period = f", LTM to {fig.period_end}"
    elif fig.period_end:
        period = f", as of {fig.period_end}"
    out = f"{src}: {fig.tag or ''}{period}"
    if fig.status in ("fallback", "check") and fig.note:
        out += f"  [{fig.status}: {fig.note}]"
    return out


def _input(ws, addr: str, fig: Optional[Figure], fmt: str, scale: float = 1.0, bold: bool = False):
    """A blue hardcoded input, or a red n/a with the reason when the figure is missing."""
    cell = ws[addr]
    if fig is None or fig.value is None:
        cell.value = "n/a"
        _style(cell, None, RED, bold)
        cell.font = _font(RED, italic=True, bold=bold)
        if fig is not None:
            cell.comment = Comment(f"{fig.label}: MISSING. {fig.note}", "dealkit")
    else:
        cell.value = fig.value / scale
        _style(cell, fmt, BLUE, bold)
        if fig.status in ("fallback", "check"):
            cell.comment = Comment(f"{fig.label} [{fig.status}] {fig.tag}\n{fig.method}\n{fig.note}".strip(), "dealkit")
    cell.fill = FILL_INPUT
    return cell


def _formula(ws, addr: str, formula: str, fmt: Optional[str], color: str = BLACK, bold: bool = False):
    cell = ws[addr]
    cell.value = formula
    _style(cell, fmt, color, bold)
    return cell


def _link(ws, addr: str, other_sheet_addr: str, fmt: Optional[str], bold: bool = False):
    """Green = pulled from another sheet."""
    return _formula(ws, addr, f"={other_sheet_addr}", fmt, GREEN, bold)


def _subtitle(res: M.DcfResult, generated: date) -> str:
    end = res.company.ltm_period_end
    return ("USD in millions, except per-share data. LTM financials to "
            f"{end.isoformat() if end else 'n/a'} from SEC EDGAR XBRL filings; market data from Yahoo Finance"
            + (f" as of {res.market_as_of}" if res.market_as_of else "")
            + f". Generated {generated.isoformat()} by dealkit v{__version__}.")


# --- Assumptions -------------------------------------------------------------------------------------

def _write_assumptions(ws, res: M.DcfResult, generated: date) -> None:
    ws.title = "Assumptions"
    c = res.company
    ws["A1"] = f"DCF: {c.name} ({c.ticker})"
    ws["A1"].font = _font(bold=True, size=14)
    ws["A2"] = _subtitle(res, generated)
    ws["A2"].font = _font(GREY, italic=True, size=9)

    # LTM base: blue inputs with their source --------------------------------------------------------
    _section(ws, BASE_FIRST - 1, "LTM base (blue = input from SEC EDGAR / Yahoo Finance; see Sources for provenance)")
    for col, text in (("B", "Value"), ("C", "Unit"), ("D", "Source")):
        cell = ws[f"{col}{BASE_FIRST - 1}"]
        cell.value = text
        cell.font = _font(bold=True, size=9)
        cell.alignment = Alignment(horizontal="center" if col != "D" else "left")
    lookup = {"price": c.price, "shares": c.shares_for_market_cap}
    for i, (key, label, metric, fmt, scale) in enumerate(BASE_ROWS):
        r = BASE_FIRST + i
        fig = lookup.get(metric) or c.figures.get(metric)
        _label(ws, r, label)
        _input(ws, A[key], fig, fmt, scale)
        unit = "$M" if scale == 1e6 and fmt == FMT_USD_M else "M shares" if key == "shares" else "$ / share"
        ws[f"C{r}"].value = unit
        ws[f"C{r}"].font = _font(GREY, size=9)
        ws[f"C{r}"].alignment = Alignment(horizontal="center")
        ws[f"D{r}"].value = _source_text(fig) if fig is not None else "n/a"
        ws[f"D{r}"].font = _font(GREY if fig is None or fig.value is not None else RED, size=8, italic=True)

    # LTM derived: formulas ------------------------------------------------------------------------------
    _section(ws, DERIVED_FIRST - 1, "LTM derived (formulas on the inputs above)")
    for i, (key, label, template, fmt) in enumerate(DERIVED_ROWS):
        r = DERIVED_FIRST + i
        _label(ws, r, label, bold=(key == "ltm_ufcf"))
        _formula(ws, A[key], template.format(**A), fmt, bold=(key == "ltm_ufcf"))
        if key == "ltm_ufcf":
            ws[f"D{r}"].value = "EBIT x (1 - year-1 tax rate) + D&A - capex - increase in NWC"
            ws[f"D{r}"].font = _font(GREY, size=8, italic=True)

    # Projection drivers: blue inputs per year, LTM reference, basis ------------------------------------
    _section(ws, DRIVER_HEADER, "Projection drivers (blue = edit me; defaults seeded from the LTM data)")
    heads = {"B": "Year 1", "C": "Year 2", "D": "Year 3", "E": "Year 4", "F": "Year 5", "G": "LTM ref.",
             "H": "Basis for the default"}
    for col, text in heads.items():
        cell = ws[f"{col}{DRIVER_HEADER}"]
        cell.value = text
        cell.font = _font(bold=True, size=9)
        cell.alignment = Alignment(horizontal="center" if col != "H" else "left")
    a = res.assumptions
    for i, (key, label, attr, ref, fmt) in enumerate(DRIVERS):
        r = DRIVER_FIRST + i
        _label(ws, r, label)
        values = getattr(a, attr)
        for y, col in enumerate(DRIVER_COLS):
            cell = ws[f"{col}{r}"]
            cell.value = values[y]
            _style(cell, fmt, BLUE, fill=FILL_INPUT)
        _formula(ws, f"G{r}", f"={A[ref]}", fmt)
        ws[f"H{r}"].value = a.basis.get(key if key != "margin" else "ebit_margin", "")
        ws[f"H{r}"].font = _font(GREY, size=8, italic=True)

    # Terminal value inputs -------------------------------------------------------------------------------
    _label(ws, TERMINAL_FIRST, "Terminal growth rate (perpetuity method)")
    _style(ws[A["terminal_growth"]], FMT_PCT, BLUE, fill=FILL_INPUT)
    ws[A["terminal_growth"]].value = a.terminal_growth
    ws[f"H{TERMINAL_FIRST}"].value = a.basis.get("terminal_growth", "")
    _label(ws, TERMINAL_FIRST + 1, "Exit EV / EBITDA multiple (exit method)")
    _style(ws[A["exit_multiple"]], FMT_X, BLUE, fill=FILL_INPUT)
    ws[A["exit_multiple"]].value = a.exit_multiple
    _formula(ws, f"G{TERMINAL_FIRST + 1}", f"={A['ev_ebitda']}", FMT_X)
    ws[f"H{TERMINAL_FIRST + 1}"].value = a.basis.get("exit_multiple", "")
    for r in (TERMINAL_FIRST, TERMINAL_FIRST + 1):
        ws[f"H{r}"].font = _font(GREY, size=8, italic=True)

    # Sensitivity steps ------------------------------------------------------------------------------------
    for i, (key, label, value, fmt, basis) in enumerate((
            ("wacc_step", "Sensitivity step: WACC", M.WACC_STEP, FMT_PCT, "+/- 2 steps around the WACC sheet's result"),
            ("growth_step", "Sensitivity step: terminal growth", M.GROWTH_STEP, FMT_PCT,
             "+/- 2 steps around the terminal growth rate"),
            ("multiple_step", "Sensitivity step: exit multiple", M.MULTIPLE_STEP, FMT_X,
             "+/- 2 steps around the exit multiple"))):
        r = STEP_FIRST + i
        _label(ws, r, label)
        ws[A[key]].value = value
        _style(ws[A[key]], fmt, BLUE, fill=FILL_INPUT)
        ws[f"H{r}"].value = basis
        ws[f"H{r}"].font = _font(GREY, size=8, italic=True)

    # Legend and flags -------------------------------------------------------------------------------------
    notes = [
        "Legend: blue = hardcoded input (LTM data from SEC EDGAR, market data from Yahoo Finance, or an assumption "
        "whose basis is stated next to it); black = formula; green = formula pulling from another sheet. "
        "Red n/a = source figure missing: hover the comment, see the Sources tab for the tags tried.",
        "Change any blue cell and the WACC and DCF sheets, including both sensitivity grids, update. Revenue growth "
        "defaults to the LTM rate in year 1 fading straight-line to the terminal rate; every other driver is held "
        "at its LTM level.",
        "No mid-year convention and no stub period: cash flows are discounted at full year-ends from the LTM period "
        "end. Net working capital excludes cash & short-term investments and all debt.",
    ]
    notes += [f"Flag: {f}" for f in res.flags]
    for i, text in enumerate(notes):
        cell = ws.cell(row=NOTES_FIRST + i, column=1, value=text)
        cell.font = _font(RED if text.startswith("Flag:") else GREY, italic=True, size=8)

    for col, width in (("A", 44), ("B", 13), ("C", 13), ("D", 13), ("E", 13), ("F", 13), ("G", 12), ("H", 110)):
        ws.column_dimensions[col].width = width
    ws.column_dimensions["D"].width = 13
    ws.freeze_panes = "B5"
    ws.sheet_view.showGridLines = False


# --- WACC ------------------------------------------------------------------------------------------------

def _write_wacc(ws, res: M.DcfResult) -> None:
    ws.title = "WACC"
    c, w = res.company, res.wacc_inputs
    ws["A1"] = f"WACC: {c.name} ({c.ticker})"
    ws["A1"].font = _font(bold=True, size=14)
    ws["A2"] = "Weighted average cost of capital. Blue = input (basis in column C), black = formula, green = from Assumptions."
    ws["A2"].font = _font(GREY, italic=True, size=9)
    ws["C4"].value = "Basis"
    ws["C4"].font = _font(bold=True, size=9)

    _section(ws, 4, "Cost of equity (CAPM: risk-free + beta x equity risk premium)", width=3)
    ws["C4"].value, ws["C4"].font = "Basis", _font(bold=True, size=9)
    rows = (("risk_free", "Risk-free rate (10-year US Treasury)", w.risk_free, FMT_PCT),
            ("beta", "Beta (levered)", w.beta, FMT_BETA),
            ("erp", "Equity risk premium", w.erp, FMT_PCT))
    for key, label, value, fmt in rows:
        _label(ws, W[key], label)
        ws[W[key]].value = value
        _style(ws[W[key]], fmt, BLUE, fill=FILL_INPUT)
        ws[f"C{W[key][1:]}"].value = w.basis.get(key, "")
    _label(ws, W["cost_of_equity"], "Cost of equity", bold=True)
    _formula(ws, W["cost_of_equity"], f"={W['risk_free']}+{W['beta']}*{W['erp']}", FMT_PCT, bold=True)

    _section(ws, 10, "Cost of debt", width=3)
    _label(ws, W["interest"], "Interest expense (LTM)", indent=1)
    _link(ws, W["interest"], f"Assumptions!{A['interest']}", FMT_USD_M)
    _label(ws, W["avg_debt"], "Average total debt (latest and prior year)", indent=1)
    _link(ws, W["avg_debt"], f"AVERAGE(Assumptions!{A['debt']},Assumptions!{A['debt_prior']})", FMT_USD_M)
    _label(ws, W["pretax_kd"], "Pre-tax cost of debt")
    if w.kd_from_data:
        _formula(ws, W["pretax_kd"], f'=IFERROR({W["interest"]}/{W["avg_debt"]},"n/a")', FMT_PCT)
    else:
        ws[W["pretax_kd"]].value = w.pretax_cost_of_debt
        _style(ws[W["pretax_kd"]], FMT_PCT, BLUE, fill=FILL_INPUT)
    ws[f"C{W['pretax_kd'][1:]}"].value = w.basis.get("pretax_cost_of_debt", "")
    _label(ws, W["tax_rate"], "Tax rate (year-1 assumption)", indent=1)
    _link(ws, W["tax_rate"], f"Assumptions!{A['tax_rate_y1']}", FMT_PCT)
    _label(ws, W["after_tax_kd"], "After-tax cost of debt", bold=True)
    _formula(ws, W["after_tax_kd"], f"={W['pretax_kd']}*(1-{W['tax_rate']})", FMT_PCT, bold=True)

    _section(ws, 18, "Capital structure (market value of equity, book value of debt)", width=3)
    _label(ws, W["equity"], "Equity value (market capitalization)", indent=1)
    _link(ws, W["equity"], f"Assumptions!{A['market_cap']}", FMT_USD_M)
    _label(ws, W["debt"], "Total debt", indent=1)
    _link(ws, W["debt"], f"Assumptions!{A['debt']}", FMT_USD_M)
    _label(ws, W["equity_weight"], "Equity weight  E / (D + E)")
    _formula(ws, W["equity_weight"], f"={W['equity']}/({W['equity']}+{W['debt']})", FMT_PCT)
    _label(ws, W["debt_weight"], "Debt weight  D / (D + E)")
    _formula(ws, W["debt_weight"], f"={W['debt']}/({W['equity']}+{W['debt']})", FMT_PCT)
    ws[f"C{W['debt'][1:]}"].value = ("book value of debt as a proxy for market value; equity at the current quote "
                                      "x diluted shares")

    _label(ws, W["wacc"], "WACC", bold=True)
    cell = _formula(ws, W["wacc"], f"={W['equity_weight']}*{W['cost_of_equity']}+{W['debt_weight']}*{W['after_tax_kd']}",
                    FMT_PCT, bold=True)
    cell.fill = FILL_TARGET
    cell.border = Border(top=THIN, bottom=THIN)
    ws[f"C{W['wacc'][1:]}"].value = "E/(D+E) x cost of equity + D/(D+E) x after-tax cost of debt"
    for r in range(5, 25):
        if ws[f"C{r}"].value and r != 4:
            ws[f"C{r}"].font = _font(GREY, size=8, italic=True)
    for col, width in (("A", 44), ("B", 14), ("C", 120)):
        ws.column_dimensions[col].width = width
    ws.sheet_view.showGridLines = False


# --- DCF ------------------------------------------------------------------------------------------------

def _write_dcf(ws, res: M.DcfResult) -> None:
    ws.title = "DCF"
    c = res.company
    ws["A1"] = f"Discounted cash flow: {c.name} ({c.ticker})"
    ws["A1"].font = _font(bold=True, size=14)
    ws["A2"] = ("USD in millions, except per-share data. Five explicit years from the LTM base, end-of-year "
                "discounting at the WACC sheet's rate, terminal value by perpetuity growth and by exit multiple.")
    ws["A2"].font = _font(GREY, italic=True, size=9)

    # column headers --------------------------------------------------------------------------------------
    hr, lr, yr = D["header_row"], D["label_row"], D["year_row"]
    end = c.ltm_period_end
    for i, col in enumerate(YEAR_COLS):
        head = ws[f"{col}{hr}"]
        head.value = "LTM" if i == 0 else f"Year {i}"
        head.font = _font(WHITE, bold=True, size=9)
        head.fill = FILL_HEADER
        head.alignment = Alignment(horizontal="center")
        lab = ws[f"{col}{lr}"]
        if end is not None:
            try:
                dt = end.replace(year=end.year + i)
            except ValueError:            # Feb 29
                dt = end.replace(year=end.year + i, day=28)
            lab.value = dt.strftime("%b-%y") + ("A" if i == 0 else "E")
        lab.font = _font(GREY, size=8, italic=True)
        lab.alignment = Alignment(horizontal="center")
        ws[f"{col}{yr}"].value = i
        _style(ws[f"{col}{yr}"], "0", GREY)
    ws[f"A{hr}"].value, ws[f"A{hr}"].font, ws[f"A{hr}"].fill = "($ in millions)", _font(WHITE, bold=True, size=9), FILL_HEADER
    ws[f"A{lr}"].value, ws[f"A{lr}"].font = "Period end (A = actual, E = estimate)", _font(GREY, size=8, italic=True)
    ws[f"A{yr}"].value, ws[f"A{yr}"].font = "Year (for discounting)", _font(GREY, size=8, italic=True)

    R = D
    base = "B"
    # LTM column: links to the Assumptions inputs (green), the actuals for reference ----------------------
    _link(ws, f"{base}{R['revenue']}", f"Assumptions!{A['revenue']}", FMT_USD_M, bold=True)
    _link(ws, f"{base}{R['growth']}", f"Assumptions!{A['ltm_growth']}", FMT_PCT)
    _link(ws, f"{base}{R['ebit']}", f"Assumptions!{A['ebit']}", FMT_USD_M)
    _formula(ws, f"{base}{R['margin']}", f'=IFERROR({base}{R["ebit"]}/{base}{R["revenue"]},"n/a")', FMT_PCT)
    _formula(ws, f"{base}{R['taxes']}", f'=IFERROR(-{base}{R["ebit"]}*Assumptions!{A["tax_rate_y1"]},"n/a")', FMT_USD_M, GREEN)
    _formula(ws, f"{base}{R['nopat']}", f'=IFERROR({base}{R["ebit"]}+{base}{R["taxes"]},"n/a")', FMT_USD_M)
    _link(ws, f"{base}{R['da']}", f"Assumptions!{A['da']}", FMT_USD_M)
    _formula(ws, f"{base}{R['capex']}", f'=IFERROR(-Assumptions!{A["capex"]},"n/a")', FMT_USD_M, GREEN)
    _formula(ws, f"{base}{R['nwc']}", f"=IF(ISNUMBER(Assumptions!{A['nwc']}),Assumptions!{A['nwc']},0)", FMT_USD_M, GREEN)
    _formula(ws, f"{base}{R['change_nwc']}", f'=IFERROR(-Assumptions!{A["ltm_change_nwc"]},"n/a")', FMT_USD_M, GREEN)
    _link(ws, f"{base}{R['ufcf']}", f"Assumptions!{A['ltm_ufcf']}", FMT_USD_M, bold=True)
    _formula(ws, f"{base}{R['ebitda']}", f'=IFERROR({base}{R["ebit"]}+{base}{R["da"]},"n/a")', FMT_USD_M)
    ws[f"{base}{R['nwc']}"].comment = Comment(
        "Starting NWC for the projection. If the balance-sheet NWC is missing (red n/a on Assumptions) the "
        "projection starts from 0 and NWC % defaults to 0%, so no working-capital investment is modelled.", "dealkit")

    # projection years ------------------------------------------------------------------------------------
    labels = {
        "revenue": ("Revenue", True), "growth": ("  growth", False), "ebit": ("EBIT", False),
        "margin": ("  EBIT margin", False), "taxes": ("Less: taxes on EBIT", False), "nopat": ("NOPAT", True),
        "da": ("Plus: D&A", False), "capex": ("Less: capital expenditures", False),
        "nwc": ("  Net working capital (level)", False), "change_nwc": ("Less: increase in net working capital", False),
        "ufcf": ("Unlevered free cash flow", True), "ebitda": ("Memo: EBITDA", False),
    }
    for key, (text, bold) in labels.items():
        _label(ws, R[key], text, bold=bold, italic=key in ("growth", "margin", "nwc", "ebitda"))
    for y, col in enumerate(YEAR_COLS[1:], start=1):
        prev = YEAR_COLS[y - 1]
        f = {
            "revenue": f"={prev}{R['revenue']}*(1+Assumptions!{A[f'growth_y{y}']})",
            "growth": f"=Assumptions!{A[f'growth_y{y}']}",
            "ebit": f"={col}{R['revenue']}*Assumptions!{A[f'margin_y{y}']}",
            "margin": f"={col}{R['ebit']}/{col}{R['revenue']}",
            "taxes": f"=-{col}{R['ebit']}*Assumptions!{A[f'tax_rate_y{y}']}",
            "nopat": f"={col}{R['ebit']}+{col}{R['taxes']}",
            "da": f"={col}{R['revenue']}*Assumptions!{A[f'da_pct_y{y}']}",
            "capex": f"=-{col}{R['revenue']}*Assumptions!{A[f'capex_pct_y{y}']}",
            "nwc": f"={col}{R['revenue']}*Assumptions!{A[f'nwc_pct_y{y}']}",
            "change_nwc": f"=-({col}{R['nwc']}-{prev}{R['nwc']})",
            "ufcf": f"={col}{R['nopat']}+{col}{R['da']}+{col}{R['capex']}+{col}{R['change_nwc']}",
            "ebitda": f"={col}{R['ebit']}+{col}{R['da']}",
        }
        for key, formula in f.items():
            fmt = FMT_PCT if key in ("growth", "margin") else FMT_USD_M
            color = GREEN if "Assumptions!" in formula else BLACK
            _formula(ws, f"{col}{R[key]}", formula, fmt, color, bold=key in ("revenue", "nopat", "ufcf"))
    for col in YEAR_COLS:
        ws[f"{col}{R['ufcf']}"].border = Border(top=THIN)
        ws[f"{col}{R['ufcf']}"].fill = FILL_STATS

    # discounting ------------------------------------------------------------------------------------------
    _label(ws, R["wacc"], "WACC", bold=True)
    _link(ws, R["wacc"], f"WACC!{W['wacc']}", FMT_PCT, bold=True)
    _label(ws, R["factor"], "Discount factor  1 / (1 + WACC)^year")
    _label(ws, R["pv"], "PV of unlevered free cash flow")
    for col in YEAR_COLS[1:]:
        _formula(ws, f"{col}{R['factor']}", f"=1/(1+{R['wacc_abs']})^{col}{yr}", FMT_FACTOR)
        _formula(ws, f"{col}{R['pv']}", f"={col}{R['ufcf']}*{col}{R['factor']}", FMT_USD_M)
    _label(ws, R["pv_sum"], "Sum of PV of UFCF (years 1-5)", bold=True)
    _formula(ws, R["pv_sum"], f"=SUM(C{R['pv']}:G{R['pv']})", FMT_USD_M, bold=True)

    # terminal value and equity bridge, both methods side by side ----------------------------------------------
    g, x = R["gordon_col"], R["exit_col"]
    t = R["tv_header"]
    _section(ws, t, "Terminal value and equity bridge", width=4)
    for col, text in ((g, "Perpetuity growth"), (x, "Exit multiple")):
        cell = ws[f"{col}{t}"]
        cell.value, cell.font, cell.alignment = text, _font(bold=True, size=9), Alignment(horizontal="center")
    last = YEAR_COLS[-1]                      # G: year 5
    rows = [
        (t + 1, "Terminal growth rate / exit EV/EBITDA multiple",
         f"=Assumptions!{A['terminal_growth']}", f"=Assumptions!{A['exit_multiple']}", (FMT_PCT, FMT_X), False),
        (t + 2, "Terminal value (end of year 5)",
         f'=IF({R["wacc_abs"]}<={g}{t + 1},"NM",{last}{R["ufcf"]}*(1+{g}{t + 1})/({R["wacc_abs"]}-{g}{t + 1}))',
         f"={last}{R['ebitda']}*{x}{t + 1}", (FMT_USD_M, FMT_USD_M), False),
        (t + 3, "PV of terminal value", f'=IFERROR({g}{t + 2}*{last}{R["factor"]},"NM")',
         f'=IFERROR({x}{t + 2}*{last}{R["factor"]},"NM")', (FMT_USD_M, FMT_USD_M), False),
        (t + 4, "Enterprise value", f'=IFERROR({R["pv_sum_abs"]}+{g}{t + 3},"NM")',
         f'=IFERROR({R["pv_sum_abs"]}+{x}{t + 3},"NM")', (FMT_USD_M, FMT_USD_M), True),
        (t + 5, "Less: total debt", f'=IFERROR(-Assumptions!{A["debt"]},"n/a")',
         f'=IFERROR(-Assumptions!{A["debt"]},"n/a")', (FMT_USD_M, FMT_USD_M), False),
        (t + 6, "Plus: cash & ST investments", f"=Assumptions!{A['cash']}", f"=Assumptions!{A['cash']}",
         (FMT_USD_M, FMT_USD_M), False),
        (t + 7, "Equity value", f'=IFERROR({g}{t + 4}+{g}{t + 5}+{g}{t + 6},"n/a")',
         f'=IFERROR({x}{t + 4}+{x}{t + 5}+{x}{t + 6},"n/a")', (FMT_USD_M, FMT_USD_M), True),
        (t + 8, "Diluted shares (M)", f"=Assumptions!{A['shares']}", f"=Assumptions!{A['shares']}",
         (FMT_SHARES_M, FMT_SHARES_M), False),
        (t + 9, "Implied share price", f'=IFERROR({g}{t + 7}/{g}{t + 8},"n/a")', f'=IFERROR({x}{t + 7}/{x}{t + 8},"n/a")',
         (FMT_PRICE, FMT_PRICE), True),
        (t + 10, "Current share price", f"=Assumptions!{A['price']}", f"=Assumptions!{A['price']}",
         (FMT_PRICE, FMT_PRICE), False),
        (t + 11, "Upside / (downside) vs current price", f'=IFERROR({g}{t + 9}/{g}{t + 10}-1,"n/a")',
         f'=IFERROR({x}{t + 9}/{x}{t + 10}-1,"n/a")', (FMT_PCT, FMT_PCT), True),
        (t + 12, "PV of terminal value as % of EV", f'=IFERROR({g}{t + 3}/{g}{t + 4},"n/a")',
         f'=IFERROR({x}{t + 3}/{x}{t + 4},"n/a")', (FMT_PCT, FMT_PCT), False),
        (t + 13, "Cross-check: implied exit multiple / implied perpetual growth",
         f'=IFERROR({g}{t + 2}/{last}{R["ebitda"]},"n/a")',
         f'=IFERROR(({x}{t + 2}*{R["wacc_abs"]}-{last}{R["ufcf"]})/({x}{t + 2}+{last}{R["ufcf"]}),"n/a")',
         (FMT_X, FMT_PCT), False),
    ]
    for r, label, fg, fx, (fmt_g, fmt_x), bold in rows:
        _label(ws, r, label, bold=bold)
        for col, formula, fmt in ((g, fg, fmt_g), (x, fx, fmt_x)):
            color = GREEN if "Assumptions!" in formula else BLACK
            cell = _formula(ws, f"{col}{r}", formula, fmt, color, bold=bold)
            if r == t + 9:
                cell.fill = FILL_TARGET
                cell.border = Border(top=THIN, bottom=THIN)
    assert f"{g}{t + 9}" == R["implied_price_gordon"] and f"{x}{t + 9}" == R["implied_price_exit"]
    debt_c, cash_c, sh_c = _abs(f"{g}{t + 5}"), _abs(f"{g}{t + 6}"), _abs(f"{g}{t + 8}")
    ufcf_rng = f"$C${R['ufcf']}:$G${R['ufcf']}"
    ufcf5, ebitda5, n = f"${last}${R['ufcf']}", f"${last}${R['ebitda']}", f"${last}${yr}"

    # sensitivity grids, formula by formula -------------------------------------------------------------------
    def grid(title_row: int, top: int, title: str, centre_formula: str, step_addr: str, fmt_head: str, cell_formula):
        left = R["grid1_left"]
        ws.cell(row=title_row, column=1, value=title).font = _font(bold=True, size=9)
        cols = ("C", "D", "E", "F", "G")
        corner = ws[f"{left}{top}"]
        corner.value, corner.font, corner.alignment = "WACC ↓  /  →", _font(bold=True, size=8), Alignment(horizontal="center")
        corner.fill = FILL_GROUP
        step = f"Assumptions!{_abs(step_addr)}"
        head = {"E": centre_formula, "D": f"=E{top}-{step}", "C": f"=D{top}-{step}", "F": f"=E{top}+{step}",
                "G": f"=F{top}+{step}"}
        for col in cols:
            cell = _formula(ws, f"{col}{top}", head[col], fmt_head, bold=True)
            cell.fill = FILL_GROUP
        wstep = f"Assumptions!{_abs(A['wacc_step'])}"
        centre = top + 3
        side = {centre: f"={R['wacc_abs']}", centre - 1: f"={left}{centre}-{wstep}", centre - 2: f"={left}{centre - 1}-{wstep}",
                centre + 1: f"={left}{centre}+{wstep}", centre + 2: f"={left}{centre + 1}+{wstep}"}
        for r in range(top + 1, top + 6):
            cell = _formula(ws, f"{left}{r}", side[r], FMT_PCT, bold=True)
            cell.fill = FILL_GROUP
            for col in cols:
                out = _formula(ws, f"{col}{r}", cell_formula(f"${left}{r}", f"{col}${top}"), FMT_PRICE)
                if r == centre and col == "E":
                    out.fill = FILL_TARGET
                    out.font = _font(bold=True)

    def gordon_cell(w, gg):
        return (f'=IFERROR(IF({w}<={gg},"NM",(NPV({w},{ufcf_rng})+{ufcf5}*(1+{gg})/({w}-{gg})/(1+{w})^{n}'
                f'+{debt_c}+{cash_c})/{sh_c}),"n/a")')

    def exit_cell(w, mm):
        return f'=IFERROR((NPV({w},{ufcf_rng})+{ebitda5}*{mm}/(1+{w})^{n}+{debt_c}+{cash_c})/{sh_c},"n/a")'

    grid(R["grid1_title"], R["grid1_top"],
         "Implied share price: WACC (down) x terminal growth rate (across), perpetuity growth method",
         f"=Assumptions!{A['terminal_growth']}", A["growth_step"], FMT_PCT, gordon_cell)
    grid(R["grid2_title"], R["grid2_top"],
         "Implied share price: WACC (down) x exit EV/EBITDA multiple (across), exit multiple method",
         f"=Assumptions!{A['exit_multiple']}", A["multiple_step"], FMT_X, exit_cell)

    notes = [
        "Legend: black = formula, green = formula pulling from Assumptions or WACC. There are no hardcoded numbers on "
        "this sheet: change the blue cells on Assumptions / WACC and everything here updates.",
        "UFCF = EBIT x (1 - tax rate) + D&A - capex - increase in net working capital. Discount factor = 1 / (1 + WACC)^year, "
        "end-of-year convention, no stub period. Terminal value is discounted with the year-5 factor.",
        "Perpetuity growth TV = UFCF(5) x (1 + g) / (WACC - g), NM when g >= WACC. Exit TV = EBITDA(5) x multiple. "
        "The cross-check row shows the exit multiple the perpetuity TV implies, and the perpetual growth the exit TV implies.",
        "Sensitivity cells are full re-computations (NPV of the five UFCFs + discounted terminal value, bridged to equity "
        "and per share) with the row's WACC and the column's growth or multiple; grid steps are on Assumptions.",
        "Equity bridge = EV - total debt + cash & ST investments; no adjustment for preferred, minority interest or leases.",
    ]
    for i, text in enumerate(notes):
        ws.cell(row=R["notes"] + i, column=1, value=text).font = _font(GREY, italic=True, size=8)

    ws.column_dimensions["A"].width = 52
    for col in YEAR_COLS:
        ws.column_dimensions[col].width = 14
    ws.freeze_panes = f"B{yr + 1}"
    ws.sheet_view.showGridLines = False


# --- entry point ---------------------------------------------------------------------------------------------

def write_dcf_workbook(res: M.DcfResult, path: Path, generated: Optional[date] = None) -> Path:
    wb = Workbook()
    _set_default_font(wb, _font())
    _write_assumptions(wb.active, res, generated or date.today())
    _write_wacc(wb.create_sheet(), res)
    _write_dcf(wb.create_sheet(), res)
    _write_sources_sheet(wb.create_sheet(), [res.company], {res.company.ticker: res.sources})
    _write_tagmap_sheet(wb.create_sheet())
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
