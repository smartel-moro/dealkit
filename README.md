# dealkit

Open-source M&A tooling in Python. **Phase 1: a trading comps engine.**

Give it a target ticker and a list of peers. It pulls real financials from
SEC EDGAR's free XBRL API, builds last-twelve-months (LTM) figures, takes the
share price and share count from Yahoo Finance, computes the standard
valuation multiples, and exports a banker-style Excel comps sheet in which
every derived number is a live formula and every input is traced back to the
filing it came from.

```bash
dealkit comps MSFT --peers GOOGL AMZN ORCL SAP CRM
```
                                       Trading comps: MSFT (USD, LTM)
  Ticker   LTM             EV   Revenue    EBITDA   EV/Rev   EV/EBITDA     P/E   Adj P/E   Growth   Margin
 ──────────────────────────────────────────────────────────────────────────────────────────────────────────
  MSFT     Sep-26   $3,246.6B   $346.4B   $205.7B     9.4x       15.8x   23.0x     25.0x    17.9%    59.4%
  GOOGL    Sep-26   $3,196.5B   $471.1B   $185.0B     6.8x       17.3x   14.0x     25.7x    22.2%    39.3%
  AMZN     Sep-26   $2,828.6B   $797.5B   $183.7B     3.5x       15.4x   20.4x     34.1x    15.4%    23.0%
  ORCL     Aug-26     $394.7B    $71.8B    $33.9B     5.5x       11.6x   15.2x     14.4x    21.6%    47.3%
  CRM      Oct-26     $164.6B    $45.3B    $13.2B     3.6x       12.5x   14.7x     20.1x    12.4%    29.1%
  ! MSFT: D&A: no combined D&A tag; built as depreciation + amortization of intangibles
  ! GOOGL: D&A: amortization not separately tagged; D&A = depreciation only (may understate)
  ! GOOGL: Diluted EPS: earnings quality: non-operating items are 45% of pre-tax income ($130.7B of $287.6B); the reported P/E includes them, compare Adj. P/E
  ! AMZN: Diluted EPS: earnings quality: non-operating items are 40% of pre-tax income ($69.8B of $174.2B); the reported P/E includes them, compare Adj. P/E
  ! ORCL: D&A: no combined D&A tag; built as depreciation + amortization of intangibles
  ! ORCL: Pre-tax income: pre-tax income derived as net income + income tax expense; ignores NCI and discontinued operations
  ! CRM: Diluted EPS: earnings quality: non-operating items are 27% of pre-tax income ($3.4B of $12.6B); the reported P/E includes them, compare Adj. P/E
  ! SAP: skipped (no us-gaap facts in 10-K/10-Q filings (taxonomies: ifrs-full; forms: 20-F); IFRS filers on Form 20-F/40-F are not supported yet)
Wrote comps_MSFT.xlsx  (sheets: Comps, Sources, Tag Map)
Recalculated 86/86 formulas with LibreOffice
```
                                       Trading comps: MSFT (USD, LTM)
  Ticker   LTM             EV   Revenue    EBITDA   EV/Rev   EV/EBITDA     P/E   Adj P/E   Growth   Margin
 ──────────────────────────────────────────────────────────────────────────────────────────────────────────
  MSFT     Sep-26   $3,246.6B   $346.4B   $205.7B     9.4x       15.8x   23.0x     25.0x    17.9%    59.4%
  GOOGL    Sep-26   $3,196.5B   $471.1B   $185.0B     6.8x       17.3x   14.0x     25.7x    22.2%    39.3%
  AMZN     Sep-26   $2,828.6B   $797.5B   $183.7B     3.5x       15.4x   20.4x     34.1x    15.4%    23.0%
  ORCL     Aug-26     $394.7B    $71.8B    $33.9B     5.5x       11.6x   15.2x     14.4x    21.6%    47.3%
  CRM      Oct-26     $164.6B    $45.3B    $13.2B     3.6x       12.5x   14.7x     20.1x    12.4%    29.1%
  ! MSFT: D&A: no combined D&A tag; built as depreciation + amortization of intangibles
  ! GOOGL: D&A: amortization not separately tagged; D&A = depreciation only (may understate)
  ! GOOGL: Diluted EPS: earnings quality: non-operating items are 45% of pre-tax income ($130.7B of $287.6B); the reported P/E includes them, compare Adj. P/E
  ! AMZN: Diluted EPS: earnings quality: non-operating items are 40% of pre-tax income ($69.8B of $174.2B); the reported P/E includes them, compare Adj. P/E
  ! ORCL: D&A: no combined D&A tag; built as depreciation + amortization of intangibles
  ! ORCL: Pre-tax income: pre-tax income derived as net income + income tax expense; ignores NCI and discontinued operations
  ! CRM: Diluted EPS: earnings quality: non-operating items are 27% of pre-tax income ($3.4B of $12.6B); the reported P/E includes them, compare Adj. P/E
  ! SAP: skipped (no us-gaap facts in 10-K/10-Q filings (taxonomies: ifrs-full; forms: 20-F); IFRS filers on Form 20-F/40-F are not supported yet)
Wrote comps_MSFT.xlsx  (sheets: Comps, Sources, Tag Map)
Recalculated 86/86 formulas with LibreOffice
```

*(Run on 2026-12-14. Numbers will differ when you run it: filings and prices move.)*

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
  EV/EBITDA, P/E, adjusted P/E, growth, margin and the peer mean/median/high/low
  are all Excel formulas pointing at blue input cells. Change an input and the
  sheet updates.
- **Earnings quality is checked.** When non-operating items (investment
  gains, interest) are more than 10% of pre-tax income, the EPS cells are
  flagged and an adjusted EPS / P/E with those items stripped out sits next to
  the reported one. In 2026 that is the difference between Alphabet and Amazon
  looking cheap on P/E and looking expensive.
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

Optional: [LibreOffice](https://www.libreoffice.org/) (`brew install --cask
libreoffice` on macOS). openpyxl writes formulas without results, so after
writing the workbook dealkit runs a headless LibreOffice pass and stores each
formula's computed value in the file. GitHub's preview, Quick Look, pandas and
`load_workbook(data_only=True)` then show numbers instead of blanks. Without
LibreOffice the workbook is still complete: Excel computes everything when it
opens the file, and dealkit says the pass was skipped.

Then:

```bash
uv run dealkit comps MSFT --peers GOOGL AMZN ORCL SAP CRM        # writes comps_MSFT_<date>.xlsx
uv run dealkit comps NKE --peers ADDYY,LULU,DECK --out nike.xlsx # commas work too
uv run dealkit recalc nike.xlsx                                  # store computed values in any workbook
uv run dealkit tags                                              # show the XBRL tag map
uv run dealkit clear-cache
```

Options for `comps`: `--out/-o PATH`, `--no-cache`, `--no-recalc`, `--user-agent`.

API responses are cached in `~/.cache/dealkit` (override with
`DEALKIT_CACHE_DIR`): company facts for 24 h, the ticker list for 7 days,
quotes for 1 h. The SEC's 10 requests/second limit is respected.

## How the numbers are built

| Figure | Source | Method |
|---|---|---|
| Share price, basic shares outstanding | Yahoo Finance (`yfinance`) | Latest quote |
| Diluted shares (approx.) | Yahoo × EDGAR | Basic shares × (diluted ÷ basic weighted-average shares of the latest reported period) |
| Revenue, EBIT, D&A, net income, diluted EPS, pre-tax income, income tax | EDGAR companyfacts, us-gaap | LTM (see below) |
| Adjusted EPS | Derived | Reported EPS with non-operating items (pre-tax income − EBIT) removed at the effective tax rate |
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

Every flow metric is anchored to the revenue window, and a tag whose latest
data ends more than a fiscal year before that window is ignored rather than
used: Oracle stopped filing the standard pre-tax income tag in 2018, and the
2018 number must not show up in a 2026 row. When no pre-tax tag survives,
pre-tax income is derived as net income + income tax expense and flagged.

**Derived (as Excel formulas).** Market cap = price × diluted shares.
Net debt = total debt − cash & ST investments. EV = market cap + net debt.
EBITDA = EBIT + D&A. Adjusted P/E = price ÷ adjusted EPS. Multiples return
`NM` when the denominator is zero or negative and `n/a` when an input is
missing; `AVERAGE`/`MEDIAN`/`MAX`/`MIN` skip those automatically.

**Earnings quality.** GAAP net income includes whatever sits below operating
income: interest, and the mark-ups on equity stakes that Alphabet and Amazon
have been booking in 2026. Non-operating items = pre-tax income − EBIT. If
they exceed 10% of pre-tax income, the reported EPS is kept but flagged
(`check`), and the adjusted EPS strips them out at the company's effective tax
rate (statutory 21% if the effective rate is unusable). Alphabet LTM Sep-26:
pre-tax $287.6B against EBIT $157.0B, so 45% of pre-tax income is
non-operating; reported EPS $19.15 becomes $10.45 adjusted, and the P/E goes
from 14.0x to 25.7x. The adjustment is deliberately blunt
(it does not separate recurring interest income from one-off gains) and it
says so in the cell comment.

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
| Pre-tax income | `IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest` · `IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments`; else net income + income tax (flagged) |
| Income tax | `IncomeTaxExpenseBenefit` |
| Weighted-average shares | `WeightedAverageNumberOfDilutedSharesOutstanding` ÷ `WeightedAverageNumberOfSharesOutstandingBasic` (latest period, ratio only) |
| Cash & ST inv. | `CashCashEquivalentsAndShortTermInvestments`; else `CashAndCashEquivalentsAtCarryingValue` (or restricted-cash variant, `Cash`) + `ShortTermInvestments` / `MarketableSecuritiesCurrent` / `AvailableForSaleSecuritiesDebtSecuritiesCurrent` / `DebtSecuritiesAvailableForSaleCurrent` |
| Debt, non-current | `LongTermDebtNoncurrent` · `LongTermNotesAndLoans` · `LongTermNotesPayable` · `LongTermDebtAndCapitalLeaseObligations` · `LongTermDebtAndFinanceLeaseObligationsNoncurrent` |
| Debt, current portion | `LongTermDebtCurrent` · `NotesPayableCurrent` · `LongTermDebtAndCapitalLeaseObligationsCurrent` · `LongTermDebtAndFinanceLeaseObligationsCurrent` |
| Short-term borrowings | `ShortTermBorrowings` · `CommercialPaper` (catch-all `DebtCurrent` only if no split exists) |
| Debt, all-in total (fallback) | `DebtLongtermAndShorttermCombinedAmount` (nothing added to it) |
| Debt, total incl. current (fallback) | `LongTermDebt` · `LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities` · `DebtAndCapitalLeaseObligations` · `DebtInstrumentCarryingAmount`, plus short-term borrowings |

Only us-gaap facts from 10-K / 10-Q family filings are used; 8-K earnings
releases are ignored. A foreign private issuer filing IFRS on Form 20-F / 40-F
has no us-gaap facts at all (SAP in the example above: EDGAR holds `ifrs-full`
facts in EUR from 20-F filings), so dealkit skips it with a warning that names
what it found, in the terminal and in the sheet's notes, rather than printing
a row of guesses. An IFRS tag map with currency conversion is on the roadmap.

## The Excel output

**Comps** sheet. Title and units line, grouped headers (Market Data · EV
Bridge · LTM Financials · Valuation Multiples · Operating Metrics), the
target highlighted in the first row, peers below, a blank row, then
`Peer Mean / Median / High / Low` computed over the peer rows only, then a
legend, methodology notes and any skipped peers. Blue font = hardcoded input,
black = formula. Formats: `$1,234.5M`, `12.3x`, `12.3%`, negatives in
parentheses. Only flagged cells carry a comment, so a red triangle means
"check this": fallback figures explain the substitution, earnings-quality
flags give the non-operating share and the adjustment, missing inputs are red
`n/a` listing the tags tried. Every other figure's provenance lives in the
Sources tab. Panes freeze on the identifier columns.

The file opens with numbers everywhere, not just in Excel: the LibreOffice
pass described under Setup stores every formula's computed value in the file
while leaving the formulas live (`dealkit recalc FILE` does the same for any
workbook). The pass recalculates a copy and splices only the values back, so
nothing LibreOffice would restyle touches the original.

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
│   ├── cli.py          # typer app: comps, recalc, tags, clear-cache
│   ├── comps.py        # pipeline: tickers -> CompanyData (+ CLI summary mirror)
│   ├── edgar.py        # ticker->CIK, companyfacts, rate limiting, retries
│   ├── market.py       # price, basic shares & company name via yfinance
│   ├── financials.py   # LTM bridge, tag resolution, composites, dilution, adjusted EPS
│   ├── tags.py         # metric -> us-gaap tags, in fallback order
│   ├── multiples.py    # pure valuation math (mirrors the Excel formulas)
│   ├── excel.py        # openpyxl writer: Comps / Sources / Tag Map
│   ├── recalc.py       # headless LibreOffice pass; computed values spliced into the file
│   ├── models.py       # Fact, Figure (with provenance), CompanyData
│   ├── cache.py        # JSON file cache with TTL
│   └── config.py       # User-Agent resolution (env var, required) and cache TTLs
├── tests/              # 104 tests, no network needed
└── docs/
```

## Tests

```bash
uv run pytest
```

The suite covers the multiple calculations (`NM` / `None` propagation,
summary stats), the LTM bridge on synthetic facts (June and 52/53-week
fiscal years, restatements, prior-year anchoring, each fallback, stale tags),
tag resolution and the debt / cash / D&A composites, the dilution factor, the
earnings-quality flag and adjusted EPS (Alphabet-shaped and Oracle-shaped
cases), companyfacts parsing and the IFRS-filer skip, the workbook (formulas
reference the right cells, colours, formats, flags, comments only on flagged
cells, peer-only statistics, Sources rows, Arial default font), the value
splice behind `recalc`, the User-Agent requirement and CLI argument parsing.
Nothing in the tests touches the network; the one test that runs LibreOffice
is skipped when it is not installed.

## Known simplifications

- EV ignores preferred stock, minority interest and operating leases.
- Diluted shares are Yahoo's current basic count × the latest diluted/basic
  weighted-average ratio from the filing, not a treasury-stock-method build
  from the options and RSU tables (for the names above the difference is
  under 1.3%).
- Adjusted EPS removes *all* non-operating items at the effective tax rate.
  It does not separate recurring interest income from one-off investment
  gains, and the 10% flag threshold is a convention, not a standard.
- LTM EPS is `FY EPS + YTD EPS - prior YTD EPS`, the usual approximation.
- IFRS filers (Form 20-F / 40-F) are skipped, not translated.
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
- Treasury-stock-method dilution from the options / RSU tables, NCI and
  preferred in the EV bridge, forward multiples from consensus estimates,
  calendarization.
- IFRS (`ifrs-full`) tag map with currency conversion for foreign private
  issuers such as SAP.

## License

MIT
