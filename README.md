# dealkit

Open-source M&A tooling in Python. **Phase 1: a trading comps engine.**

Give it a target ticker and a list of peers. It pulls real financials from
SEC EDGAR's free XBRL API, builds last-twelve-months (LTM) figures, takes the
share price and share count from Yahoo Finance, computes the standard
valuation multiples, and exports a banker-style Excel comps sheet in which
every derived number is a live formula and every input is traced back to the
filing it came from.

```bash
dealkit comps MSFT --peers GOOGL AAPL AMZN META
```

```
                                  Trading comps: MSFT (USD, LTM)
  Ticker   LTM             EV   Revenue    EBITDA   EV/Rev   EV/EBITDA     P/E   Growth   Margin
 ────────────────────────────────────────────────────────────────────────────────────────────────
  MSFT     Sep-26   $3,237.8B   $346.4B   $205.7B     9.3x       15.7x   23.0x    17.9%    59.4%
  GOOGL    Sep-26   $3,166.3B   $471.1B   $185.0B     6.7x       17.1x   14.0x    22.2%    39.3%
  AAPL     Sep-26   $4,944.7B   $478.8B   $171.5B    10.3x       28.8x   37.7x    15.1%    35.8%
  AMZN     Sep-26   $2,795.2B   $797.5B   $183.7B     3.5x       15.2x   20.4x    15.4%    23.0%
  META     Sep-26   $1,758.2B   $241.6B   $104.3B     7.3x       16.9x   23.5x    27.5%    43.2%
  ! MSFT: D&A: no combined D&A tag; built as depreciation + amortization of intangibles
  ! GOOGL: D&A: amortization not separately tagged; D&A = depreciation only (may understate)
Wrote comps_MSFT_20261213.xlsx  (sheets: Comps, Sources, Tag Map)
```

*(Run on 2026-12-13. Numbers will differ when you run it: filings and prices move.)*

![The Comps sheet in Excel: target row highlighted, blue inputs, black formulas, peer statistics](docs/screenshot.png)

## Why this exists

Comps are the first thing an analyst builds and the first thing an associate
checks. The checks are always the same: *where did this number come from, is
it LTM, is the multiple a formula or a paste?* dealkit is built around those
three questions.

- **Every figure has a source.** The `Sources` tab lists the XBRL tag, the
  period, the form (10-K / 10-Q), the filing date and the accession number for
  every input, with a link to the filing on EDGAR.
- **LTM is built properly.** `FY + current YTD - prior-year YTD`, with
  tolerance for 52/53-week fiscal calendars, falling back to a four-quarter
  sum or (flagged) the latest fiscal year.
- **Multiples are formulas.** Market cap, net debt, EV, EBITDA, EV/Revenue,
  EV/EBITDA, P/E, growth, margin and the peer mean/median/high/low are all
  Excel formulas pointing at blue input cells. Change an input and the sheet
  updates.
- **Missing data is flagged, not faked.** A tag that cannot be found becomes
  a red `n/a` with a cell comment listing every tag that was tried, a note in
  the `Data Flags` column, and a `missing` row in `Sources`. Nothing crashes.

## Setup

Requires Python 3.10+.

```bash
git clone https://github.com/smartel-moro/dealkit && cd dealkit
uv sync                      # or: python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
```

The SEC requires every EDGAR client to identify itself with a `User-Agent`
header that includes a contact email. dealkit ships no default and will not
run without one, so set it once (and add the line to `~/.zshrc` to keep it):

```bash
export DEALKIT_USER_AGENT="dealkit/0.1 (you@example.com)"
```

Without it, `dealkit comps` stops immediately and prints these instructions.
You can also pass `--user-agent "..."` on a single run.

Then:

```bash
uv run dealkit comps MSFT --peers GOOGL AAPL AMZN META          # writes comps_MSFT_<date>.xlsx
uv run dealkit comps NKE --peers ADDYY,LULU,DECK --out nike.xlsx # commas work too
uv run dealkit tags                                              # show the XBRL tag map
uv run dealkit clear-cache
```

Options for `comps`: `--out/-o PATH`, `--no-cache`, `--user-agent`.

API responses are cached in `~/.cache/dealkit` (override with
`DEALKIT_CACHE_DIR`): company facts for 24 h, the ticker list for 7 days,
quotes for 1 h. The SEC's 10 requests/second limit is respected.

## How the numbers are built

| Figure | Source | Method |
|---|---|---|
| Share price, shares outstanding | Yahoo Finance (`yfinance`) | Latest quote; basic shares outstanding |
| Revenue, EBIT, D&A, net income, diluted EPS | EDGAR companyfacts, us-gaap | LTM (see below) |
| Total debt | EDGAR | Non-current LTD + current portion + short-term borrowings / commercial paper |
| Cash & ST investments | EDGAR | Reported total, else cash & equivalents + short-term investments |
| Prior-year revenue | EDGAR | Same LTM routine, anchored one year earlier |

**LTM.** For the latest reported period end *E*: if a twelve-month fact ends
at *E* (a 10-K, or the trailing-twelve-month column Amazon puts in its 10-Q),
use it. Otherwise `LTM = FY + YTD(E) - YTD(E - 1 year)`, matching periods
within ±10 days so 52/53-week calendars (Apple) line up. If the prior-year
comparative is missing, sum four discrete quarters; if that fails, use the
latest fiscal year and flag the figure as approximate. The same period that
was reported in several filings is de-duplicated by keeping the most recently
filed value, so restatements win. Every flow metric is anchored to the
revenue period so one row is one window.

**Derived (as Excel formulas).** Market cap = price × shares.
Net debt = total debt − cash & ST investments. EV = market cap + net debt.
EBITDA = EBIT + D&A. Multiples return `NM` when the denominator is zero or
negative and `n/a` when an input is missing; `AVERAGE`/`MEDIAN`/`MAX`/`MIN`
skip those automatically.

### EDGAR tag map

Companies tag the same line differently (Alphabet files `Revenues`,
Microsoft files `RevenueFromContractWithCustomerExcludingAssessedTax`), so
each metric tries tags in order. Using one of the leading *equivalent* tags
is silent; anything after them is reported as a `fallback`. Full list:
`dealkit tags`, or `src/dealkit/tags.py`.

| Metric | Tags (priority order) |
|---|---|
| Revenue | `Revenues` · `RevenueFromContractWithCustomerExcludingAssessedTax` · `RevenueFromContractWithCustomerIncludingAssessedTax` · `SalesRevenueNet` · `SalesRevenueGoodsNet` · `RevenuesNetOfInterestExpense` |
| EBIT | `OperatingIncomeLoss` |
| D&A | `DepreciationDepletionAndAmortization` · `DepreciationAmortizationAndAccretionNet` · `DepreciationAndAmortization` · `DepreciationAmortizationAndOther`; else `Depreciation` + `AmortizationOfIntangibleAssets`; else `Depreciation` alone (flagged) |
| Net income | `NetIncomeLoss` · `NetIncomeLossAvailableToCommonStockholdersBasic` · `ProfitLoss` |
| Diluted EPS | `EarningsPerShareDiluted` · `EarningsPerShareBasicAndDiluted` · `EarningsPerShareBasic` |
| Cash & ST inv. | `CashCashEquivalentsAndShortTermInvestments`; else `CashAndCashEquivalentsAtCarryingValue` (or restricted-cash variant, `Cash`) + `ShortTermInvestments` / `MarketableSecuritiesCurrent` / `AvailableForSaleSecuritiesDebtSecuritiesCurrent` / `DebtSecuritiesAvailableForSaleCurrent` |
| Debt, non-current | `LongTermDebtNoncurrent` · `LongTermNotesAndLoans` · `LongTermNotesPayable` · `LongTermDebtAndCapitalLeaseObligations` · `LongTermDebtAndFinanceLeaseObligationsNoncurrent` |
| Debt, current portion | `LongTermDebtCurrent` · `NotesPayableCurrent` · `LongTermDebtAndCapitalLeaseObligationsCurrent` · `LongTermDebtAndFinanceLeaseObligationsCurrent` |
| Short-term borrowings | `ShortTermBorrowings` · `CommercialPaper` (catch-all `DebtCurrent` only if no split exists) |
| Debt, all-in total (fallback) | `DebtLongtermAndShorttermCombinedAmount` (nothing added to it) |
| Debt, total incl. current (fallback) | `LongTermDebt` · `LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities` · `DebtAndCapitalLeaseObligations` · `DebtInstrumentCarryingAmount`, plus short-term borrowings |

Only us-gaap facts from 10-K / 10-Q family filings are used; 8-K earnings
releases are ignored. Foreign private issuers filing IFRS (20-F / 40-F) come
back as `n/a` rows rather than errors.

## The Excel output

**Comps** sheet. Title and units line, grouped headers (Market Data · EV
Bridge · LTM Financials · Valuation Multiples · Operating Metrics), the
target highlighted in the first row, peers below, a blank row, then
`Peer Mean / Median / High / Low` computed over the peer rows only, then a
legend and methodology notes. Blue font = hardcoded input, black = formula.
Formats: `$1,234.5M`, `12.3x`, `12.3%`, negatives in parentheses. Only flagged
cells carry a comment, so a red triangle means "check this": fallback figures
explain the substitution, missing inputs are red `n/a` listing the tags tried.
Every other figure's provenance lives in the Sources tab. Panes freeze on the
identifier columns.

**Sources** sheet. One row per figure per company: metric, value as
reported, unit, source, XBRL tag(s), period start/end, method (e.g.
`LTM to 2026-09-30: FY2026 (10-K) + YTD to 2026-09-30 (10-Q) - YTD to 2025-09-30`),
form(s), filed date(s), accession number(s), status (`ok` / `fallback` /
`missing`), note, and a link to the filing index on EDGAR (or the Yahoo
quote page for market data). Components that were summed (debt pieces,
cash + investments, depreciation + amortization) get their own rows.

**Tag Map** sheet. The table above, embedded in the workbook.

## Project structure

```
dealkit/
├── pyproject.toml
├── src/dealkit/
│   ├── cli.py          # typer app: comps, tags, clear-cache
│   ├── comps.py        # pipeline: tickers -> CompanyData (+ CLI summary mirror)
│   ├── edgar.py        # ticker->CIK, companyfacts, rate limiting, retries
│   ├── market.py       # price & shares via yfinance
│   ├── financials.py   # LTM bridge, tag resolution, debt/cash/D&A composites
│   ├── tags.py         # metric -> us-gaap tags, in fallback order
│   ├── multiples.py    # pure valuation math (mirrors the Excel formulas)
│   ├── excel.py        # openpyxl writer: Comps / Sources / Tag Map
│   ├── models.py       # Fact, Figure (with provenance), CompanyData
│   ├── cache.py        # JSON file cache with TTL
│   └── config.py       # User-Agent resolution (env var, required) and cache TTLs
├── tests/              # 79 tests, no network needed
└── docs/
```

## Tests

```bash
uv run pytest
```

The suite covers the multiple calculations (`NM` / `None` propagation,
summary stats), the LTM bridge on synthetic facts (June and 52/53-week
fiscal years, restatements, prior-year anchoring, each fallback), tag
resolution and the debt / cash / D&A composites, companyfacts parsing, the
workbook (formulas reference the right cells, colours, formats, flags,
peer-only statistics, Sources rows, Arial default font), the User-Agent
requirement and CLI argument parsing. Nothing in the
tests touches the network.

## Known simplifications

- EV ignores preferred stock, minority interest and operating leases.
- Shares outstanding are basic (Yahoo Finance), not diluted via the
  treasury-stock method.
- LTM EPS is `FY EPS + YTD EPS - prior YTD EPS`, the usual approximation.
- A company whose filings carry no debt tag at all (Shopify after its
  converts matured) is treated as debt-free: total debt is written as `0`,
  flagged `fallback`, with the tags tried in the cell comment. XBRL cannot
  distinguish "zero" from "not tagged", so verify against the balance sheet.
- Finance lease liabilities are not included in debt.
- No calendarization: each company is on its own fiscal LTM window (the
  `LTM Period` column shows which).

## Roadmap

- Phase 2: precedent transactions.
- Phase 3: DCF with WACC build and sensitivity tables.
- Diluted share count (options / RSUs from the 10-K), NCI and preferred in
  the EV bridge, forward multiples from consensus estimates, calendarization.

## License

MIT
