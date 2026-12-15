"""Banker-style Excel export.

Layout of the ``Comps`` sheet::

    row 1   title
    row 2   units / as-of line
    row 4   column groups (Market Data | EV Bridge | LTM Financials | ...)
    row 5   column headers
    row 6   target (highlighted)
    row 7+  peers
            blank
            Peer Mean / Median / High / Low   (over the peer rows only)
            legend & methodology notes

Every derived number (market cap, net debt, EV, EBITDA, the multiples, growth,
margin, the summary statistics) is a live Excel formula pointing at the input
cells, so a reviewer can trace and override anything. Inputs are blue, formulas
black. Only flagged inputs carry a cell comment: fallback figures explain the
substitution, missing ones are red ``n/a`` listing the tags tried. Everything
else is documented in the Sources tab, not in triangles.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.indexed_list import IndexedList

from . import __version__
from . import tags as T
from .edgar import EdgarClient
from .models import CompanyData, Figure

FONT = "Arial"
BLUE, BLACK, RED, WHITE, GREY = "FF0000FF", "FF000000", "FFC00000", "FFFFFFFF", "FF595959"
GREEN = "FF008000"   # formulas that pull from another sheet
FILL_TARGET = PatternFill("solid", fgColor="FFFFF2CC")
FILL_HEADER = PatternFill("solid", fgColor="FF1F3864")
FILL_GROUP = PatternFill("solid", fgColor="FFD9E1F2")
FILL_STATS = PatternFill("solid", fgColor="FFF2F2F2")
THIN = Side(style="thin", color="FF808080")

FMT_USD_M = '$#,##0.0"M";($#,##0.0"M");"-"'
FMT_SHARES_M = '#,##0.0"M"'
FMT_PRICE = '$#,##0.00'
FMT_EPS = '$#,##0.00;($#,##0.00)'
FMT_X = '0.0"x"'
FMT_PCT = '0.0%;(0.0%);"-"'

TITLE_ROW, SUB_ROW, GROUP_ROW, HEADER_ROW, FIRST_ROW = 1, 2, 4, 5, 6


@dataclass(frozen=True)
class Column:
    key: str
    header: str
    group: str
    kind: str                      # "text" | "input" | "formula"
    fmt: Optional[str]
    width: float
    formula: Optional[str] = None  # template: {r} = row, {key} = column letter
    metric: Optional[str] = None   # Figure key feeding an input column
    scale: float = 1.0             # raw value is divided by this before writing
    stats: bool = False            # include in the Peer Mean/Median/High/Low rows


COLUMNS: tuple[Column, ...] = (
    Column("company", "Company", "", "text", None, 26),
    Column("ticker", "Ticker", "", "text", None, 8),
    Column("period", "LTM Period", "", "text", None, 11),
    Column("price", "Share Price", "Market Data", "input", FMT_PRICE, 11, metric="price"),
    Column("shares", "Diluted Shares (M)", "Market Data", "input", FMT_SHARES_M, 16,
           metric="shares_diluted", scale=1e6),
    Column("market_cap", "Market Cap ($M)", "Market Data", "formula", FMT_USD_M, 15,
           '=IFERROR({price}{r}*{shares}{r},"n/a")', stats=True),
    Column("debt", "Total Debt ($M)", "EV Bridge", "input", FMT_USD_M, 14, metric="total_debt", scale=1e6),
    Column("cash", "Cash & ST Inv. ($M)", "EV Bridge", "input", FMT_USD_M, 16, metric="cash", scale=1e6),
    Column("net_debt", "Net Debt ($M)", "EV Bridge", "formula", FMT_USD_M, 14,
           '=IFERROR({debt}{r}-{cash}{r},"n/a")'),
    Column("ev", "Enterprise Value ($M)", "EV Bridge", "formula", FMT_USD_M, 18,
           '=IFERROR({market_cap}{r}+{net_debt}{r},"n/a")', stats=True),
    Column("revenue", "Revenue ($M)", "LTM Financials", "input", FMT_USD_M, 14, metric="revenue", scale=1e6),
    Column("prior_revenue", "Prior-Yr Revenue ($M)", "LTM Financials", "input", FMT_USD_M, 17,
           metric="prior_revenue", scale=1e6),
    Column("ebit", "EBIT ($M)", "LTM Financials", "input", FMT_USD_M, 13, metric="operating_income", scale=1e6),
    Column("da", "D&A ($M)", "LTM Financials", "input", FMT_USD_M, 12,
           metric="depreciation_amortization", scale=1e6),
    Column("ebitda", "EBITDA ($M)", "LTM Financials", "formula", FMT_USD_M, 13,
           '=IFERROR({ebit}{r}+{da}{r},"n/a")', stats=True),
    Column("net_income", "Net Income ($M)", "LTM Financials", "input", FMT_USD_M, 14,
           metric="net_income", scale=1e6),
    Column("eps", "Diluted EPS", "LTM Financials", "input", FMT_EPS, 11, metric="eps_diluted"),
    Column("adj_eps", "Adj. EPS", "LTM Financials", "input", FMT_EPS, 11, metric="adjusted_eps"),
    Column("ev_revenue", "EV / Revenue", "Valuation Multiples", "formula", FMT_X, 12,
           '=IFERROR(IF({revenue}{r}<=0,"NM",{ev}{r}/{revenue}{r}),"n/a")', stats=True),
    Column("ev_ebitda", "EV / EBITDA", "Valuation Multiples", "formula", FMT_X, 12,
           '=IFERROR(IF({ebitda}{r}<=0,"NM",{ev}{r}/{ebitda}{r}),"n/a")', stats=True),
    Column("pe", "P / E", "Valuation Multiples", "formula", FMT_X, 10,
           '=IFERROR(IF({eps}{r}<=0,"NM",{price}{r}/{eps}{r}),"n/a")', stats=True),
    Column("adj_pe", "Adj. P / E", "Valuation Multiples", "formula", FMT_X, 11,
           '=IFERROR(IF({adj_eps}{r}<=0,"NM",{price}{r}/{adj_eps}{r}),"n/a")', stats=True),
    Column("growth", "Revenue Growth", "Operating Metrics", "formula", FMT_PCT, 13,
           '=IFERROR(IF({prior_revenue}{r}<=0,"NM",{revenue}{r}/{prior_revenue}{r}-1),"n/a")', stats=True),
    Column("margin", "EBITDA Margin", "Operating Metrics", "formula", FMT_PCT, 13,
           '=IFERROR(IF({revenue}{r}<=0,"NM",{ebitda}{r}/{revenue}{r}),"n/a")', stats=True),
    Column("flags", "Data Flags", "", "text", None, 48),
)

_INDEX = {c.key: i + 1 for i, c in enumerate(COLUMNS)}
_LETTERS = {c.key: get_column_letter(i + 1) for i, c in enumerate(COLUMNS)}


def col_letter(key: str) -> str:
    return _LETTERS[key]


def _formula(col: Column, row: int) -> str:
    assert col.formula is not None
    return col.formula.format(r=row, **_LETTERS)


def _font(color: str = BLACK, bold: bool = False, italic: bool = False, size: int = 10) -> Font:
    return Font(name=FONT, size=size, bold=bold, italic=italic, color=color)


def _figure_for(company: CompanyData, col: Column) -> Optional[Figure]:
    if col.metric == "price":
        return company.price
    if col.metric == "shares_outstanding":
        return company.shares_outstanding
    if col.metric == "shares_diluted":
        return company.shares_for_market_cap
    return company.figures.get(col.metric) if col.metric else None


# --- Comps sheet ---------------------------------------------------------------------

def _write_company_row(ws, row: int, company: CompanyData, is_target: bool) -> None:
    ws.row_dimensions[row].height = 15.75
    fill = FILL_TARGET if is_target else None
    period_end = company.ltm_period_end
    for col in COLUMNS:
        cell = ws.cell(row=row, column=_INDEX[col.key])
        if col.kind == "text":
            cell.value = {
                "company": company.name,
                "ticker": company.ticker,
                "period": period_end.strftime("%b-%y") if period_end else "n/a",
                "flags": "; ".join(company.flags),
            }[col.key]
            cell.font = _font(bold=is_target, italic=(col.key == "flags"),
                              color=GREY if col.key == "flags" else BLACK,
                              size=8 if col.key == "flags" else 10)
            # flags never wrap: the text overflows to the right (nothing sits there),
            # so a long flag cannot make Excel auto-fit the row taller than its neighbours
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
        elif col.kind == "input":
            fig = _figure_for(company, col)
            if fig is None or fig.value is None:
                cell.value = "n/a"
                cell.font = _font(RED, italic=True, bold=is_target)
                cell.alignment = Alignment(horizontal="right")
                if fig is not None:
                    cell.comment = Comment(f"{fig.label}: MISSING. {fig.note}", "dealkit")
            else:
                cell.value = fig.value / col.scale
                cell.font = _font(BLUE, bold=is_target)
                cell.number_format = col.fmt
                if fig.status in ("fallback", "check"):
                    # Only flagged cells get a comment, so a red triangle means
                    # "check this". Provenance for every figure is in Sources.
                    cell.comment = Comment(
                        f"{fig.label} [{fig.status}] {fig.tag}\n{fig.method}\n{fig.note}".strip(),
                        "dealkit")
        else:  # formula
            cell.value = _formula(col, row)
            cell.font = _font(BLACK, bold=is_target)
            cell.number_format = col.fmt
            cell.alignment = Alignment(horizontal="right")
        if fill is not None:
            cell.fill = fill


def _write_headers(ws, target: CompanyData, market_as_of: Optional[str], generated: date) -> None:
    ws.cell(row=TITLE_ROW, column=1, value=f"Trading Comparables: {target.name} ({target.ticker})").font = _font(bold=True, size=14)
    sub = ("USD in millions, except per-share data. Financials are LTM from SEC EDGAR XBRL "
           "filings; market data from Yahoo Finance"
           + (f" as of {market_as_of}" if market_as_of else "")
           + f". Generated {generated.isoformat()} by dealkit v{__version__}.")
    ws.cell(row=SUB_ROW, column=1, value=sub).font = _font(GREY, italic=True, size=9)

    # column groups (merged) ------------------------------------------------------
    start = None
    for i, col in enumerate(COLUMNS, start=1):
        prev_group = COLUMNS[i - 2].group if i > 1 else None
        if col.group and col.group != prev_group:
            start = i
        is_last_of_group = col.group and (i == len(COLUMNS) or COLUMNS[i].group != col.group)
        if col.group and is_last_of_group:
            if start != i:
                ws.merge_cells(start_row=GROUP_ROW, start_column=start, end_row=GROUP_ROW, end_column=i)
            cell = ws.cell(row=GROUP_ROW, column=start, value=col.group)
            cell.font = _font(bold=True, size=9)
            cell.fill = FILL_GROUP
            cell.alignment = Alignment(horizontal="center")
            for c in range(start, i + 1):
                ws.cell(row=GROUP_ROW, column=c).fill = FILL_GROUP
                ws.cell(row=GROUP_ROW, column=c).border = Border(bottom=THIN)

    # column headers ------------------------------------------------------------------
    for col in COLUMNS:
        cell = ws.cell(row=HEADER_ROW, column=_INDEX[col.key], value=col.header)
        cell.font = _font(WHITE, bold=True, size=9)
        cell.fill = FILL_HEADER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[col_letter(col.key)].width = col.width
    ws.row_dimensions[HEADER_ROW].height = 30


def _write_stats(ws, first_peer_row: int, last_peer_row: int, start_row: int) -> int:
    rows = [("Peer Mean", "AVERAGE"), ("Peer Median", "MEDIAN"), ("Peer High", "MAX"), ("Peer Low", "MIN")]
    for offset, (label, fn) in enumerate(rows):
        r = start_row + offset
        ws.cell(row=r, column=1, value=label).font = _font(bold=True)
        for col in COLUMNS:
            cell = ws.cell(row=r, column=_INDEX[col.key])
            cell.fill = FILL_STATS
            if offset == 0:
                cell.border = Border(top=THIN)
            if col.stats:
                letter = col_letter(col.key)
                cell.value = f'=IFERROR({fn}({letter}{first_peer_row}:{letter}{last_peer_row}),"n/a")'
                cell.font = _font(bold=True)
                cell.number_format = col.fmt
                cell.alignment = Alignment(horizontal="right")
    return start_row + len(rows)


def _write_notes(ws, start_row: int, warnings: Optional[list[str]] = None) -> None:
    notes = [
        "Legend: blue = hardcoded input pulled from SEC EDGAR (financials) or Yahoo Finance (price, shares); "
        "black = Excel formula. Target row highlighted; summary rows cover peers only.",
        "NM = not meaningful (zero or negative denominator). n/a = source figure missing: hover the cell "
        "comment, read the Data Flags column, and see the Sources tab for the tags tried.",
        "Enterprise Value = Market Cap + Total Debt - Cash & Short-Term Investments. No adjustment for "
        "preferred stock, minority interest or operating leases.",
        "EBITDA = Operating Income (EBIT) + Depreciation & Amortization (cash-flow add-back). "
        "LTM = latest fiscal year + current year-to-date - prior-year year-to-date.",
        "Diluted shares = Yahoo Finance basic shares outstanding x (diluted / basic weighted-average shares "
        "from the latest filing); an approximation, not a treasury-stock-method build. LTM EPS is summed from "
        "reported diluted EPS figures.",
        "Adj. EPS strips one-off non-operating items from net income at the effective tax rate: one-offs = "
        "pre-tax income - (EBIT - interest expense), so interest, a recurring cost, stays in. When one-offs exceed "
        "10% of pre-tax income the EPS cells are flagged: the reported P/E then rides on gains or losses that do "
        "not recur, and Adj. P/E is the comparable figure.",
    ]
    notes += [f"Skipped: {w}" for w in (warnings or [])]
    for i, text in enumerate(notes):
        cell = ws.cell(row=start_row + i, column=1, value=text)
        cell.font = _font(GREY, italic=True, size=8)


def _write_comps_sheet(ws, target: CompanyData, peers: list[CompanyData],
                       market_as_of: Optional[str], generated: date,
                       warnings: Optional[list[str]] = None) -> None:
    ws.title = "Comps"
    _write_headers(ws, target, market_as_of, generated)
    _write_company_row(ws, FIRST_ROW, target, is_target=True)
    for i, peer in enumerate(peers):
        _write_company_row(ws, FIRST_ROW + 1 + i, peer, is_target=False)
    first_peer, last_peer = FIRST_ROW + 1, FIRST_ROW + max(len(peers), 1)
    for col in COLUMNS:
        ws.cell(row=HEADER_ROW, column=_INDEX[col.key]).border = Border(bottom=THIN)
    next_row = _write_stats(ws, first_peer, last_peer, last_peer + 2)
    _write_notes(ws, next_row + 1, warnings)
    ws.freeze_panes = ws.cell(row=FIRST_ROW, column=_INDEX["price"])
    ws.sheet_view.showGridLines = False


# --- Sources sheet -------------------------------------------------------------------

SOURCE_HEADERS = [
    "Ticker", "Company", "Metric", "Value (as reported)", "Unit", "Source", "XBRL Tag / Field",
    "Period Start", "Period End", "Method", "Form(s)", "Filed", "Accession(s)", "Status", "Note", "Link",
]


def _write_sources_sheet(ws, companies: list[CompanyData],
                         source_rows: Optional[dict[str, list[Figure]]]) -> None:
    ws.title = "Sources"
    for i, h in enumerate(SOURCE_HEADERS, start=1):
        cell = ws.cell(row=1, column=i, value=h)
        cell.font = _font(WHITE, bold=True, size=9)
        cell.fill = FILL_HEADER
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    r = 2
    for company in companies:
        rows = [company.price, company.shares_outstanding]
        extra = (source_rows or {}).get(company.ticker)
        if company.shares_diluted is not None and not (extra and company.shares_diluted in extra):
            rows.append(company.shares_diluted)
        rows += extra if extra else list(company.figures.values())
        for fig in rows:
            link = None
            if fig.source.startswith("Yahoo"):
                symbol = fig.tag if (fig.tag or "").startswith("^") else company.ticker   # ^TNX for the Treasury
                link = f"https://finance.yahoo.com/quote/{symbol.replace('^', '%5E')}"
            elif company.cik and fig.accns:
                link = EdgarClient.filing_index_url(company.cik, fig.accns[0])
            elif company.cik:
                link = EdgarClient.companyfacts_url(company.cik)
            values = [
                company.ticker, company.name, fig.label, fig.value, fig.unit, fig.source, fig.tag or "",
                fig.period_start.isoformat() if fig.period_start else "",
                fig.period_end.isoformat() if fig.period_end else "",
                fig.method, ", ".join(fig.forms), ", ".join(d.isoformat() for d in fig.filed),
                ", ".join(fig.accns), fig.status, fig.note, link or "",
            ]
            for c, v in enumerate(values, start=1):
                cell = ws.cell(row=r, column=c, value=v)
                cell.font = _font(size=9, color=RED if fig.status == "missing"
                                  else "FFC65911" if fig.status == "check" else BLACK)
                if c == 4 and isinstance(v, (int, float)):
                    cell.number_format = "#,##0.00" if fig.unit != "USD" else "#,##0"
                    cell.font = _font(BLUE, size=9)
            if link:
                lc = ws.cell(row=r, column=len(values))
                lc.hyperlink = link
                lc.font = _font("FF0563C1", size=9)
            r += 1
    for i, w in enumerate([8, 24, 28, 18, 10, 22, 44, 11, 11, 60, 12, 22, 24, 9, 60, 50], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(SOURCE_HEADERS))}{max(r - 1, 2)}"
    foot = ws.cell(row=r + 1, column=1,
                   value="Financial data: SEC EDGAR XBRL companyfacts API "
                         "(https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json), us-gaap taxonomy, "
                         "10-K/10-Q filings only. Market data: Yahoo Finance via the yfinance package.")
    foot.font = _font(GREY, italic=True, size=8)


# --- Tag Map sheet -------------------------------------------------------------------

def _write_tagmap_sheet(ws) -> None:
    ws.title = "Tag Map"
    headers = ["Metric key", "Label", "Statement", "us-gaap tags tried, in priority order", "Note"]
    for i, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=i, value=h)
        cell.font = _font(WHITE, bold=True, size=9)
        cell.fill = FILL_HEADER
    r = 2
    for spec in T.ALL_SPECS:
        kind = "Income / cash-flow statement (LTM)" if spec.kind == "flow" else "Balance sheet (latest)"
        for c, v in enumerate([spec.metric, spec.label, kind, " > ".join(spec.candidates), spec.note], start=1):
            ws.cell(row=r, column=c, value=v).font = _font(size=9)
        r += 1
    composites = [
        ("total_debt", "Total debt", "Composite", "debt_noncurrent + debt_current + debt_short_term "
         "(fallback: debt_total + debt_short_term; catch-all DebtCurrent if no split)", ""),
        ("cash", "Cash & ST investments", "Composite", "cash_total, else cash_only + short_term_investments", ""),
        ("depreciation_amortization", "D&A", "Composite",
         "depreciation_amortization, else depreciation_only + amortization_only, else depreciation_only", ""),
        ("prior_revenue", "Revenue (prior-year LTM)", "Derived", "revenue LTM re-run as of one year earlier", ""),
        ("shares_diluted", "Diluted shares (approx.)", "Derived",
         "Yahoo basic shares outstanding x (shares_diluted_wa / shares_basic_wa) for the latest period", ""),
        ("adjusted_eps", "Adj. diluted EPS", "Derived",
         "one_offs = pretax_income - (operating_income - interest_expense); "
         "eps_diluted x (net_income - one_offs x (1 - income_tax / pretax_income)) / net_income; "
         "flagged 'check' when one_offs exceed 10% of pre-tax income", ""),
        ("nwc", "Net working capital (ex cash & debt)", "Composite (DCF)",
         "(assets_current - cash) - (liabilities_current - debt_current - debt_short_term); "
         "catch-all DebtCurrent if no split; no current-debt tag = none", ""),
        ("nwc_prior / total_debt_prior", "Prior-year NWC and total debt", "Derived (DCF)",
         "the same composites at the balance sheet one year before the latest one "
         "(change in NWC over the LTM window; average debt behind the cost of debt)", ""),
    ]
    for row in composites:
        for c, v in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=v).font = _font(size=9, italic=True)
        r += 1
    for i, w in enumerate([26, 30, 30, 110, 60], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"


# --- entry point -----------------------------------------------------------------------

def _set_default_font(wb: Workbook, font: Font) -> None:
    """Make ``font`` the workbook default (the "Normal" style), so empty cells
    and Excel's font box agree with the Arial used everywhere else, instead of
    openpyxl's Calibri 11. Must run before any cell is styled."""
    wb._fonts = IndexedList([font])
    wb._named_styles["Normal"].font = font


def write_comps_workbook(target: CompanyData, peers: list[CompanyData], path: Path,
                         source_rows: Optional[dict[str, list[Figure]]] = None,
                         market_as_of: Optional[str] = None,
                         generated: Optional[date] = None,
                         warnings: Optional[list[str]] = None) -> Path:
    wb = Workbook()
    _set_default_font(wb, _font())
    _write_comps_sheet(wb.active, target, peers, market_as_of, generated or date.today(), warnings)
    _write_sources_sheet(wb.create_sheet(), [target, *peers], source_rows)
    _write_tagmap_sheet(wb.create_sheet())
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
