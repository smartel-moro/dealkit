"""``dealkit`` command line."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import List, Optional

import typer
from rich import box
from rich.console import Console
from rich.table import Table

from . import __version__
from . import config
from . import tags as T
from .cache import Cache
from .comps import run_comps, summary_row
from .dcf import DcfInputError, compute, run_dcf
from .dcf_excel import write_dcf_workbook
from .edgar import EdgarError
from .financials import UnsupportedFiler
from .excel import write_comps_workbook
from .recalc import SOFFICE_ENV, RecalcError, recalc_workbook

app = typer.Typer(
    help="dealkit: trading comps and DCF from SEC EDGAR + Yahoo Finance, exported to banker-style Excel workbooks.",
    no_args_is_help=True, add_completion=False,
)
console = Console()
err = Console(stderr=True)


def parse_peers(values: Optional[List[str]], extra: List[str]) -> List[str]:
    """Accept ``--peers A B C``, ``--peers A,B,C`` or repeated ``--peers A --peers B``."""
    raw: List[str] = []
    for chunk in (values or []) + list(extra):
        raw.extend(p for p in chunk.replace(",", " ").split() if p)
    seen: list[str] = []
    for p in raw:
        up = p.upper()
        if up not in seen:
            seen.append(up)
    return seen


def _fmt_m(v) -> str:
    """$ millions in, compact string out ($1,234.5M or $1.2B)."""
    if v is None:
        return "n/a"
    return f"${v / 1000:,.1f}B" if abs(v) >= 1000 else f"${v:,.1f}M"


def _fmt_x(v) -> str:
    if v is None:
        return "n/a"
    return v if isinstance(v, str) else f"{v:.1f}x"


def _fmt_pct(v) -> str:
    if v is None:
        return "n/a"
    return v if isinstance(v, str) else f"{v * 100:.1f}%"


def _print_summary(result) -> None:
    table = Table(title=f"Trading comps: {result.target.ticker} (USD, LTM)", header_style="bold",
                  box=box.SIMPLE_HEAD, padding=(0, 1))
    for col, justify in [("Ticker", "left"), ("LTM", "left"), ("EV", "right"), ("Revenue", "right"),
                         ("EBITDA", "right"), ("EV/Rev", "right"), ("EV/EBITDA", "right"), ("P/E", "right"),
                         ("Adj P/E", "right"), ("Growth", "right"), ("Margin", "right")]:
        table.add_column(col, justify=justify, no_wrap=True)
    for i, company in enumerate(result.companies):
        row = summary_row(company)
        style = "bold yellow" if i == 0 else ""
        table.add_row(
            row["ticker"], row["period_end"].strftime("%b-%y") if row["period_end"] else "n/a",
            _fmt_m(row["enterprise_value"]), _fmt_m(row["revenue"]),
            _fmt_m(row["ebitda"]), _fmt_x(row["ev_revenue"]), _fmt_x(row["ev_ebitda"]), _fmt_x(row["pe"]),
            _fmt_x(row["adj_pe"]), _fmt_pct(row["revenue_growth"]), _fmt_pct(row["ebitda_margin"]), style=style,
        )
        if i == 0 and result.peers:
            table.add_section()
    console.print(table)
    for company in result.companies:
        for flag in company.flags:
            console.print(f"  [yellow]![/yellow] {company.ticker}: {flag}")
    for w in result.warnings:
        console.print(f"  [red]![/red] {w}")


@app.callback()
def _root(version: bool = typer.Option(False, "--version", help="Show version and exit.")):
    if version:
        console.print(f"dealkit {__version__}")
        raise typer.Exit()


@app.command(context_settings={"allow_extra_args": True})
def comps(
    ctx: typer.Context,
    target: str = typer.Argument(..., help="Target company ticker, e.g. MSFT."),
    peers: Optional[List[str]] = typer.Option(None, "--peers", "-p",
                                              help="Peer tickers (space- or comma-separated, or repeat the flag)."),
    no_recalc: bool = typer.Option(False, "--no-recalc",
                                   help="Skip the LibreOffice pass that stores computed values in the file."),
    out: Optional[Path] = typer.Option(None, "--out", "-o",
                                       help="Output .xlsx path. Default: comps_<TARGET>_<YYYYMMDD>.xlsx"),
    no_cache: bool = typer.Option(False, "--no-cache", help="Ignore cached API responses (still writes them)."),
    user_agent: Optional[str] = typer.Option(None, "--user-agent", envvar=config.USER_AGENT_ENV,
                                             help="EDGAR User-Agent with your email, e.g. "
                                                  f"'{config.USER_AGENT_EXAMPLE}'. Required."),
):
    """Build a trading comps sheet for TARGET against its PEERS."""
    peer_list = parse_peers(peers, ctx.args)
    if not peer_list:
        err.print("[red]Give at least one peer:[/red] dealkit comps MSFT --peers GOOGL AAPL")
        raise typer.Exit(code=2)
    try:
        ua = config.user_agent(user_agent)
    except config.MissingUserAgent as exc:
        err.print(f"[red]No EDGAR User-Agent configured.[/red]\n{exc}", highlight=False)
        raise typer.Exit(code=2)

    cache = Cache(enabled=not no_cache)
    try:
        with console.status("Starting...") as status:
            result = run_comps(target, peer_list, cache=cache, user_agent=ua,
                               on_progress=lambda msg: status.update(msg))
    except UnsupportedFiler as exc:
        err.print(f"[red]{target.upper()}:[/red] {exc}")
        raise typer.Exit(code=1)
    except EdgarError as exc:
        err.print(f"[red]EDGAR error:[/red] {exc}")
        raise typer.Exit(code=1)
    except Exception as exc:  # network, yfinance, etc.
        err.print(f"[red]Failed:[/red] {type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)

    _print_summary(result)
    if not result.peers:
        err.print("[red]No usable peers; sheet not written.[/red]")
        raise typer.Exit(code=1)

    out = out or Path(f"comps_{result.target.ticker}_{date.today():%Y%m%d}.xlsx")
    write_comps_workbook(result.target, result.peers, out, source_rows=result.sources, warnings=result.warnings,
                         market_as_of=result.market_as_of)
    console.print(f"\n[green]Wrote[/green] {out}  (sheets: Comps, Sources, Tag Map)")
    if not no_recalc:
        _recalc(out)


def _print_dcf_summary(res) -> None:
    c = compute(res)
    i, a, w, v = res.inputs, res.assumptions, res.wacc_inputs, c.valuation
    end = res.company.ltm_period_end
    console.print(f"[bold]DCF: {res.company.name} ({res.company.ticker})[/bold]  LTM {end:%b-%y}" if end else
                  f"[bold]DCF: {res.company.name} ({res.company.ticker})[/bold]")
    console.print(
        f"  WACC {_fmt_pct(c.wacc.wacc)} = {_fmt_pct(c.wacc.equity_weight)} x cost of equity {_fmt_pct(c.wacc.cost_of_equity)}"
        f" (rf {_fmt_pct(w.risk_free)} + beta {w.beta:.2f} x ERP {_fmt_pct(w.erp)})"
        f" + {_fmt_pct(c.wacc.debt_weight)} x after-tax cost of debt {_fmt_pct(c.wacc.after_tax_cost_of_debt)}"
        f" (pre-tax {_fmt_pct(w.pretax_cost_of_debt)})")
    console.print(
        f"  Drivers: revenue growth {_fmt_pct(a.growth[0])} fading to {_fmt_pct(a.growth[-1])}, EBIT margin "
        f"{_fmt_pct(a.ebit_margin[0])}, tax {_fmt_pct(a.tax_rate[0])}, D&A {_fmt_pct(a.da_pct[0])}, capex "
        f"{_fmt_pct(a.capex_pct[0])}, NWC {_fmt_pct(a.nwc_pct[0])} of revenue; terminal growth "
        f"{_fmt_pct(a.terminal_growth)}, exit {_fmt_x(a.exit_multiple)} EV/EBITDA")
    m = 1e6
    ltm = None if c.ltm_ufcf is None else c.ltm_ufcf / m
    console.print(f"  LTM unlevered FCF {_fmt_m(ltm)}; year-5 UFCF {_fmt_m(c.years[-1].ufcf / m)}; "
                  f"sum of PV (years 1-5) {_fmt_m(v.pv_ufcf / m)}")

    table = Table(header_style="bold", box=box.SIMPLE_HEAD, padding=(0, 1))
    for col, justify in [("Method", "left"), ("Terminal value", "right"), ("PV of TV", "right"), ("EV", "right"),
                         ("Equity value", "right"), ("Implied price", "right"), ("Current", "right"),
                         ("Upside", "right"), ("TV % of EV", "right")]:
        table.add_column(col, justify=justify, no_wrap=True)
    for label, r in ((f"Perpetuity growth ({_fmt_pct(a.terminal_growth)})", v.gordon),
                     (f"Exit multiple ({_fmt_x(a.exit_multiple)})", v.exit)):
        table.add_row(
            label, _fmt_m(None if r.terminal_value is None else r.terminal_value / m),
            _fmt_m(None if r.pv_terminal_value is None else r.pv_terminal_value / m),
            _fmt_m(None if r.enterprise_value is None else r.enterprise_value / m),
            _fmt_m(None if r.equity_value is None else r.equity_value / m),
            "n/a" if r.implied_price is None else f"${r.implied_price:,.2f}",
            "n/a" if i.price is None else f"${i.price:,.2f}",
            _fmt_pct(r.upside), _fmt_pct(r.terminal_share),
            style="bold" if r is v.gordon else "",
        )
    console.print(table)
    for flag in res.flags:
        console.print(f"  [yellow]![/yellow] {flag}")


@app.command()
def dcf(
    ticker: str = typer.Argument(..., help="Company ticker, e.g. MSFT."),
    no_recalc: bool = typer.Option(False, "--no-recalc",
                                   help="Skip the LibreOffice pass that stores computed values in the file."),
    out: Optional[Path] = typer.Option(None, "--out", "-o",
                                       help="Output .xlsx path. Default: dcf_<TICKER>_<YYYYMMDD>.xlsx"),
    no_cache: bool = typer.Option(False, "--no-cache", help="Ignore cached API responses (still writes them)."),
    user_agent: Optional[str] = typer.Option(None, "--user-agent", envvar=config.USER_AGENT_ENV,
                                             help="EDGAR User-Agent with your email, e.g. "
                                                  f"'{config.USER_AGENT_EXAMPLE}'. Required."),
):
    """Build a DCF workbook for TICKER: Assumptions, WACC, DCF (with sensitivity grids), Sources."""
    try:
        ua = config.user_agent(user_agent)
    except config.MissingUserAgent as exc:
        err.print(f"[red]No EDGAR User-Agent configured.[/red]\n{exc}", highlight=False)
        raise typer.Exit(code=2)

    cache = Cache(enabled=not no_cache)
    try:
        with console.status("Starting...") as status:
            result = run_dcf(ticker, cache=cache, user_agent=ua, on_progress=lambda msg: status.update(msg))
    except (UnsupportedFiler, DcfInputError) as exc:
        err.print(f"[red]{ticker.upper()}:[/red] {exc}")
        raise typer.Exit(code=1)
    except EdgarError as exc:
        err.print(f"[red]EDGAR error:[/red] {exc}")
        raise typer.Exit(code=1)
    except Exception as exc:  # network, yfinance, etc.
        err.print(f"[red]Failed:[/red] {type(exc).__name__}: {exc}")
        raise typer.Exit(code=1)

    _print_dcf_summary(result)
    out = out or Path(f"dcf_{result.company.ticker}_{date.today():%Y%m%d}.xlsx")
    write_dcf_workbook(result, out)
    console.print(f"\n[green]Wrote[/green] {out}  (sheets: Assumptions, WACC, DCF, Sources, Tag Map)")
    if not no_recalc:
        _recalc(out)


def _recalc(path: Path) -> None:
    """Store computed values so previews and pandas see numbers, not blanks."""
    try:
        res = recalc_workbook(path)
    except RecalcError as e:
        console.print(f"[yellow]Recalc skipped:[/yellow] {e}")
        return
    console.print(("[green]" if res.ok else "[yellow]") + res.summary() + "[/]")


@app.command()
def recalc(
    path: Path = typer.Argument(..., exists=True, dir_okay=False, help="Workbook to recalculate in place."),
    soffice: Optional[str] = typer.Option(None, "--soffice", envvar=SOFFICE_ENV,
                                          help="LibreOffice binary (auto-detected when omitted)."),
):
    """Fill in an .xlsx's cached formula values with a headless LibreOffice recalculation."""
    try:
        res = recalc_workbook(path, soffice=soffice)
    except RecalcError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    console.print(res.summary())
    if res.errors:
        raise typer.Exit(1)


@app.command()
def tags():
    """Show which us-gaap XBRL tags map to each metric (fallback order)."""
    table = Table(title="dealkit EDGAR tag map", header_style="bold")
    table.add_column("Metric")
    table.add_column("Statement")
    table.add_column("Tags, in priority order")
    for spec in T.ALL_SPECS:
        kind = "flow (LTM)" if spec.kind == "flow" else "balance sheet"
        table.add_row(spec.label, kind, "\n".join(
            f"{i + 1}. {t}" + ("" if i < spec.equivalent else "  (fallback)") for i, t in enumerate(spec.candidates)))
    console.print(table)
    console.print("Composites: total debt = non-current + current + short-term borrowings; "
                  "cash = reported total, else cash + ST investments; "
                  "D&A = combined tag, else depreciation + amortization of intangibles; "
                  "NWC (DCF) = (current assets - cash) - (current liabilities - current debt).")


@app.command("clear-cache")
def clear_cache():
    """Delete cached EDGAR / Yahoo responses."""
    c = Cache()
    console.print(f"Removed {c.clear()} cached files from {c.directory}")


if __name__ == "__main__":
    app()
