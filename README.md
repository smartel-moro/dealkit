# dealkit

[![tests](https://github.com/smartel-moro/dealkit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/smartel-moro/dealkit/actions/workflows/tests.yml)

Open-source M&A tooling in Python. **Phase 1: a trading comps engine.
Phase 3: a DCF on the same engine.**

Give it a target ticker and a list of peers. It pulls real financials from
SEC EDGAR's free XBRL API, builds last-twelve-months (LTM) figures, takes the
share price and share count from Yahoo Finance, computes the standard
valuation multiples, and exports a banker-style Excel comps sheet in which
every derived number is a live formula and every input is traced back to the
filing it came from. Give it one ticker and `dealkit dcf` builds a five-year
DCF the same way: Assumptions, WACC and DCF sheets, every assumption a blue
input cell with its basis written beside it, terminal value both ways, two
sensitivity grids built formula by formula ([details](#dcf)).

```bash
dealkit comps MSFT --peers GOOGL AMZN ORCL SAP CRM
```

```
                                       Trading comps: MSFT (USD, LTM)
  Ticker   LTM             EV   Revenue    EBITDA   EV/Rev   EV/EBITDA     P/E   Adj P/E   Growth   Margin
 ──────────────────────────────────────────────────────────────────────────────────────────────────────────
  MSFT     Sep-26   $3,246.6B   $346.4B   $205.7B     9.4x       15.8x   23.0x     25.5x    17.9%    59.4%
  GOOGL    Sep-26   $3,196.5B   $471.1B   $185.0B     6.8x       17.3x   14.0x     26.2x    22.2%    39.3%
  AMZN     Sep-26   $2,828.6B   $797.5B   $183.7B     3.5x       15.4x   20.4x     35.7x    15.4%    23.0%
  ORCL     Aug-26     $394.7B    $71.8B    $33.9B     5.5x       11.6x   15.2x     18.4x    21.6%    47.3%
  CRM      Oct-26     $164.6B    $45.3B    $13.2B     3.6x       12.5x   14.7x     23.6x    12.4%    29.1%
  ! MSFT: D&A: no combined D&A tag; built as depreciation + amortization of intangibles
  ! GOOGL: D&A: amortization not separately tagged; D&A = depreciation only (may understate)
  ! GOOGL: Diluted EPS: earnings quality: one-off non-operating items are 46% of pre-tax income ($133.7B of $287.6B, interest expense excluded); the reported P/E includes them, compare Adj. P/E
  ! AMZN: Diluted EPS: earnings quality: one-off non-operating items are 43% of pre-tax income ($74.3B of $174.2B, interest expense excluded); the reported P/E includes them, compare Adj. P/E
  ! ORCL: D&A: no combined D&A tag; built as depreciation + amortization of intangibles
  ! ORCL: Diluted EPS: earnings quality: one-off non-operating items are 17% of pre-tax income ($3.8B of $21.7B, interest expense excluded); the reported P/E includes them, compare Adj. P/E
  ! ORCL: Pre-tax income: pre-tax income derived as net income + income tax expense; ignores NCI and discontinued operations
  ! CRM: Diluted EPS: earnings quality: one-off non-operating items are 38% of pre-tax income ($4.8B of $12.6B, interest expense excluded); the reported P/E includes them, compare Adj. P/E
  ! CRM: Interest expense: LTM bridged across equivalent tags (InterestExpenseDebt + InterestExpenseNonoperating): the filer switched tags; Recurring cost of the capital structure: kept in adjusted EPS, not stripped as a one-off.
  ! SAP: skipped (no us-gaap facts in 10-K/10-Q filings (taxonomies: ifrs-full; forms: 20-F); IFRS filers on Form 20-F/40-F are not supported yet)
Wrote comps_MSFT.xlsx  (sheets: Comps, Sources, Tag Map)
Recalculated 86/86 formulas with LibreOffice
```

*(Run on 2026-12-14. Numbers will differ when you run it: filings and prices
move. SAP is skipped on purpose: it files under IFRS on Form 20-F, which has
no US GAAP facts for dealkit to read; see [EDGAR tag map](#edgar-tag-map).)*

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
- **Earnings quality is checked.** When one-off non-operating items (gains
  on equity stakes, impairments, anything below operating income other than
  interest expense) are more than 10% of pre-tax income, the EPS cells are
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

Without it, `dealkit comps` and `dealkit dcf` stop immediately and print these instructions.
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
uv run dealkit dcf MSFT                                          # writes dcf_MSFT_<date>.xlsx (see DCF below)
uv run dealkit recalc nike.xlsx                                  # store computed values in any workbook
uv run dealkit tags                                              # show the XBRL tag map
uv run dealkit clear-cache
```

Options for `comps` and `dcf`: `--out/-o PATH`, `--no-cache`, `--no-recalc`, `--user-agent`.

API responses are cached in `~/.cache/dealkit` (override with
`DEALKIT_CACHE_DIR`): company facts for 24 h, the ticker list for 7 days,
quotes for 1 h. The SEC's 10 requests/second limit is respected.

## How the numbers are built

| Figure | Source | Method |
|---|---|---|
| Share price, basic shares outstanding | Yahoo Finance (`yfinance`) | Latest quote |
| Diluted shares (approx.) | Yahoo × EDGAR | Basic shares × (diluted ÷ basic weighted-average shares of the latest reported period) |
| Revenue, EBIT, D&A, net income, diluted EPS, pre-tax income, income tax, interest expense | EDGAR companyfacts, us-gaap | LTM (see below) |
| Adjusted EPS | Derived | Reported EPS with one-off non-operating items removed at the effective tax rate; one-offs = pre-tax income − (EBIT − interest expense) |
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
A filer that switches between synonymous tags mid-year (Salesforce moved
interest expense from `InterestExpenseDebt` to `InterestExpenseNonoperating`
in 2026) gets its bridge built across both tags, flagged; this never happens
when one tag covers the window on its own, since synonyms can differ in scope.

**Derived (as Excel formulas).** Market cap = price × diluted shares.
Net debt = total debt − cash & ST investments. EV = market cap + net debt.
EBITDA = EBIT + D&A. Adjusted P/E = price ÷ adjusted EPS. Multiples return
`NM` when the denominator is zero or negative and `n/a` when an input is
missing; `AVERAGE`/`MEDIAN`/`MAX`/`MIN` skip those automatically.

**Earnings quality.** GAAP net income includes whatever sits below operating
income: interest on the company's debt, which recurs, and things like the
mark-ups on equity stakes that Alphabet and Amazon have been booking in 2026,
which do not. dealkit keeps the interest and strips the rest: adjusted pre-tax
income = EBIT − interest expense, and one-offs = reported pre-tax income −
adjusted pre-tax income. If the one-offs exceed 10% of pre-tax income, the
reported EPS is kept but flagged (`check`), and the adjusted EPS removes them
at the company's effective tax rate (statutory 21% if the effective rate is
unusable). A borrower with nothing but interest below the line gets an
adjusted EPS equal to its reported EPS. Alphabet LTM Sep-26: pre-tax $287.6B
against EBIT $157.0B less $3.1B of interest, so $133.7B
(46% of pre-tax income) is one-off; reported EPS $19.15 becomes
$10.25 adjusted, and the P/E goes from 14.0x to
26.2x. When no interest expense tag exists the adjustment treats
interest as zero and says so, since it cannot then tell interest from
one-offs.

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
| Interest expense | `InterestExpenseNonoperating` · `InterestExpense` · `InterestExpenseDebt` (missing: treated as 0 and flagged) |
| Weighted-average shares | `WeightedAverageNumberOfDilutedSharesOutstanding` ÷ `WeightedAverageNumberOfSharesOutstandingBasic` (latest period, ratio only) |
| Cash & ST inv. | `CashCashEquivalentsAndShortTermInvestments`; else `CashAndCashEquivalentsAtCarryingValue` (or restricted-cash variant, `Cash`) + `ShortTermInvestments` / `MarketableSecuritiesCurrent` / `AvailableForSaleSecuritiesDebtSecuritiesCurrent` / `DebtSecuritiesAvailableForSaleCurrent` |
| Debt, non-current | `LongTermDebtNoncurrent` · `LongTermNotesAndLoans` · `LongTermNotesPayable` · `LongTermDebtAndCapitalLeaseObligations` · `LongTermDebtAndFinanceLeaseObligationsNoncurrent` |
| Debt, current portion | `LongTermDebtCurrent` · `NotesPayableCurrent` · `LongTermDebtAndCapitalLeaseObligationsCurrent` · `LongTermDebtAndFinanceLeaseObligationsCurrent` |
| Short-term borrowings | `ShortTermBorrowings` · `CommercialPaper` (catch-all `DebtCurrent` only if no split exists) |
| Debt, all-in total (fallback) | `DebtLongtermAndShorttermCombinedAmount` (nothing added to it) |
| Debt, total incl. current (fallback) | `LongTermDebt` · `LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities` · `DebtAndCapitalLeaseObligations` · `DebtInstrumentCarryingAmount`, plus short-term borrowings |
| Capex (DCF) | `PaymentsToAcquirePropertyPlantAndEquipment` · `PaymentsToAcquireProductiveAssets` |
| Current assets / liabilities (DCF working capital) | `AssetsCurrent` · `LiabilitiesCurrent` |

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

## DCF

Phase 3. One ticker in, a five-year DCF workbook out, built on the same LTM
engine and under the same rules: every assumption is a blue input cell with
its basis written next to it, everything downstream is a live formula, every
figure pulled from EDGAR or Yahoo has a row in `Sources`, and whatever is
missing is flagged, never faked.

```bash
dealkit dcf MSFT
```

```
DCF: Microsoft Corporation (MSFT)  LTM Sep-26, price $428.19
  WACC 10.1%: cost of equity 10.1% (rf 4.9% + 1.06 x ERP 5.0%), after-tax cost of debt 6.6%, E 98.9% / D 1.1%
  Drivers: growth 17.9% -> 2.5%, EBIT margin 47.1%, tax 19.7%, D&A 12.3%, capex 39.2%, NWC -7.5% of revenue
  Terminal: growth 2.5%, exit 15.4x EV/EBITDA. UFCF: LTM $23.5B, year 5 $61.9B, PV years 1-5 $214.6B

  Method                            TV    PV of TV          EV      Equity   Implied   Upside   TV/EV
 ─────────────────────────────────────────────────────────────────────────────────────────────────────
  Perpetuity growth (2.5%)     $833.7B     $515.2B     $729.8B     $758.8B   $101.91   -76.2%   70.6%
  Exit multiple (15.4x)      $5,104.8B   $3,154.7B   $3,369.3B   $3,398.3B   $456.38     6.6%   93.6%

  ! D&A: no combined D&A tag; built as depreciation + amortization of intangibles
  ! capex: LTM capex is 3.2x D&A (39.2% of revenue). Held flat it is deducted in every projected year and the
perpetuity-growth value capitalises it forever, so that method is very sensitive to this row; the exit
multiple embeds the market's own view of when it normalises

Wrote dcf_MSFT_20261214.xlsx  (sheets: Assumptions, WACC, DCF, Sources, Tag Map)
Recalculated 209/209 formulas with LibreOffice
```

*(Run on 2026-12-14; the workbook is in [docs/example_dcf_MSFT.xlsx](docs/example_dcf_MSFT.xlsx).
The two methods disagree on purpose: see [reading the MSFT result](#reading-the-msft-result).)*

### What it pulls

On top of the comps figures (revenue and prior-year revenue, EBIT, D&A,
pre-tax income, income tax, interest expense, total debt, cash & short-term
investments, price, diluted shares), `dcf` resolves:

| Figure | Source | Method |
|---|---|---|
| Capex | EDGAR `PaymentsToAcquirePropertyPlantAndEquipment` (fallback `PaymentsToAcquireProductiveAssets`) | LTM, anchored to the revenue window like every other flow |
| Net working capital, latest and prior year | EDGAR `AssetsCurrent`, `LiabilitiesCurrent`, the cash composite, the current-debt tags | (current assets − cash & ST investments) − (current liabilities − current portion of debt − short-term borrowings), at the latest balance sheet and at the one a year earlier |
| Total debt, prior year | EDGAR, the comps debt composite at the prior-year balance sheet | average debt for the cost of debt |
| Beta | Yahoo Finance `info['beta']` | levered, 5-year monthly returns vs the S&P 500; missing → 1.0, flagged |
| Risk-free rate | Yahoo Finance `^TNX` (CBOE 10-Year Treasury Note Yield index) | quote ÷ 100; missing → 4.0% placeholder, flagged |

LTM unlevered free cash flow = EBIT × (1 − tax rate) + D&A − capex − increase
in net working capital. It sits in the DCF sheet's first column as the actual
the projections grow out of.

### The workbook

**Assumptions.** Three blocks. *LTM base*: the inputs above as blue cells in
$ millions, each with a one-line source (tag, period, any fallback note; the
full method and accession are in `Sources`). *LTM derived*: formulas on those
inputs (growth, EBIT margin, effective tax rate, D&A / capex / NWC as % of
revenue, change in NWC, LTM UFCF, market cap, EV, EV/EBITDA). *Projection
drivers*: one row per driver with five blue year cells, the LTM reference
next to them as a formula, and a sentence saying where the default came from:

| Driver | Default | Basis stated in the sheet |
|---|---|---|
| Revenue growth | LTM growth in year 1, fading straight-line to the terminal rate by year 5 | a flat LTM rate for five years followed by a cliff is the classic DCF mistake |
| EBIT margin, tax rate, D&A %, capex %, NWC % of revenue | LTM level, held flat | tax falls back to the 21% statutory rate (flagged) when the effective rate is outside 0–50%; capex above 2× D&A is flagged as an investment cycle |
| Terminal growth | 2.5% | long-run nominal growth convention; must stay below WACC |
| Exit EV/EBITDA | today's LTM EV/EBITDA at the quote | assumes the company trades on the same multiple in year 5 |
| Sensitivity steps | WACC ± 0.5%, growth ± 0.25%, multiple ± 1.0x | input cells as well |

Missing inputs (no capex tag, no current-assets tag, no prior-year balance
sheet) become red `n/a` with a comment and a documented convention in the
driver row (capex = D&A %, NWC = 0%), each listed as a `Flag:` line under the
legend. Revenue or EBIT missing is fatal: `dcf` says so and writes nothing.

**WACC.** Cost of equity by CAPM: risk-free + beta × equity risk premium,
the ERP defaulting to 5.0% as a stated convention with Damodaran's implied
US ERP named as the usual reference. Pre-tax cost of debt = LTM interest
expense ÷ average of the latest and prior-year total debt, kept as a formula
when the filings support it and written as a flagged input (risk-free +
1.0%) when there is no interest expense, no debt or an implausible ratio.
Tax rate linked to the year-1 assumption, weights from market capitalization
and book debt, WACC as a formula. Green cells pull from `Assumptions`.

**DCF.** An LTM column of actuals (linked in green) and five projection years:
revenue, EBIT, taxes on EBIT, NOPAT, D&A, capex, NWC level and change, UFCF,
memo EBITDA. Discount factors `1/(1+WACC)^year`, PV of each year, their sum.
Then, side by side, the perpetuity-growth and exit-multiple columns: terminal
value, its PV, enterprise value, less debt, plus cash, equity value, diluted
shares, implied share price against the quote, upside, terminal value as a
share of EV, and a cross-check row (the exit multiple the perpetuity TV
implies; the perpetual growth the exit TV implies). Two 5 × 5 sensitivity
grids follow, WACC × terminal growth and WACC × exit multiple. Each cell is a
full re-computation, `(NPV(wacc, UFCF₁…₅) + TV ÷ (1+wacc)⁵ − debt + cash) ÷
shares`, referencing its row and column header, so the grids work in
LibreOffice and Google Sheets as well as Excel (data tables would not).

**Sources** and **Tag Map** as in the comps workbook, plus rows for beta and
`^TNX` that link to Yahoo.

### Reading the MSFT result

Both columns run on the same cash flows and differ by $350 a share because of
one row. Microsoft's LTM capex is $136B, 39% of revenue and 3.2× D&A, in the
middle of the AI build-out. Held flat, which is the default because it is the
LTM figure (the run flags it), it is deducted in every projected year, so
year-5 UFCF is $62B on $332B of EBITDA. The perpetuity method capitalises that
reinvestment forever and its terminal value works out to 2.5× year-5 EBITDA;
the exit method, at today's 15.4×, takes the market's view that capex
normalises and backs out an implied perpetual growth of 8.8%. Fade capex to
the D&A level (12% of revenue) by year 5 in the blue cells and the perpetuity
value moves from $102 to $304. The rest of the gap is the discount rate: with
a 4.9% ten-year yield and a 1.06 beta, a 10.1% WACC against 2.5% terminal
growth values steady-state free cash flow at about 13×, while the market pays
15.4× EBITDA; the WACC × growth grid shows how far rates would have to move.
The sheet does not pick a side. It makes the assumption that matters visible
and editable, which is what the DCF is for.

### Known simplifications (DCF)

- End-of-year discounting, no mid-year convention, no stub period: year 1
  starts at the LTM period end, not at today's date.
- Beta is Yahoo's published levered beta, not a bottom-up or re-levered peer
  beta; the equity risk premium is a stated convention, not a market
  estimate.
- Cost of debt uses book debt and reported interest expense. For filers whose
  interest expense includes finance-lease interest while finance leases are
  not in the debt figure, the rate is overstated (Microsoft's 8.2% pre-tax;
  its weight is 1%).
- Capex is payments for PP&E only: finance-lease additions and capitalised
  software are not included.
- Drivers are held at their LTM level by default (growth fades). There is no
  automatic terminal-year normalisation; type it into the year-5 cells.
- Same EV bridge as comps: no preferred stock, minority interest or leases.

## Project structure

```
dealkit/
├── .github/workflows/tests.yml   # CI: the suite on Python 3.10 and 3.13, plus a LibreOffice run on 3.12
├── pyproject.toml
├── src/dealkit/
│   ├── cli.py          # typer app: comps, dcf, recalc, tags, clear-cache
│   ├── comps.py        # pipeline: tickers -> CompanyData (+ CLI summary mirror)
│   ├── dcf.py          # DCF math mirroring the sheet, LTM-driven defaults, the dcf pipeline
│   ├── dcf_excel.py    # openpyxl writer: Assumptions / WACC / DCF (+ Sources, Tag Map)
│   ├── edgar.py        # ticker->CIK, companyfacts, rate limiting, retries
│   ├── market.py       # price, shares, beta & company name via yfinance; 10-year Treasury (^TNX)
│   ├── financials.py   # LTM bridge, tag resolution, composites (debt, cash, D&A, NWC), dilution, adjusted EPS
│   ├── tags.py         # metric -> us-gaap tags, in fallback order
│   ├── multiples.py    # pure valuation math (mirrors the Excel formulas)
│   ├── excel.py        # openpyxl writer: Comps / Sources / Tag Map
│   ├── recalc.py       # headless LibreOffice pass; computed values spliced into the file
│   ├── models.py       # Fact, Figure (with provenance), CompanyData
│   ├── cache.py        # JSON file cache with TTL
│   └── config.py       # User-Agent resolution (env var, required) and cache TTLs
├── tests/              # 149 tests, no network needed
└── docs/               # example workbooks (comps and DCF for MSFT), README screenshot
```

## Tests

```bash
uv run pytest
```

The same suite runs in GitHub Actions on every push and pull request
([workflow](.github/workflows/tests.yml)): once each on Python 3.10 and 3.13,
and once more on Python 3.12 with LibreOffice installed, so the tests that
recalculate the generated workbooks run there instead of being skipped.

The suite covers the multiple calculations (`NM` / `None` propagation,
summary stats), the LTM bridge on synthetic facts (June and 52/53-week
fiscal years, restatements, prior-year anchoring, each fallback, stale tags),
tag resolution and the debt / cash / D&A composites, the dilution factor, the
earnings-quality flag and adjusted EPS (Alphabet-shaped and Oracle-shaped
cases), companyfacts parsing and the IFRS-filer skip, the workbook (formulas
reference the right cells, colours, formats, flags, comments only on flagged
cells, peer-only statistics, Sources rows, Arial default font), the value
splice behind `recalc`, the User-Agent requirement and CLI argument parsing.
For the DCF: capex, working-capital and prior-year debt resolution, the UFCF
build, the projection, WACC arithmetic, both terminal values and their
cross-checks, the sensitivity grids, the LTM-driven defaults and their flags,
the pipeline on fake EDGAR and Yahoo payloads, and the workbook (every formula
points at the right `Assumptions` / `WACC` cell, colours, the grids), ending
with a LibreOffice recalculation that must come back with zero formula errors
and match the Python mirror to the cent. Nothing in the tests touches the
network; the tests that run LibreOffice are skipped when it is not installed.

## Known simplifications

- EV ignores preferred stock, minority interest and operating leases.
- Diluted shares are Yahoo's current basic count × the latest diluted/basic
  weighted-average ratio from the filing, not a treasury-stock-method build
  from the options and RSU tables (for the names above the difference is
  under 1.3%).
- Adjusted EPS removes every non-operating item except interest expense, at
  the effective tax rate. Recurring interest *income* is therefore stripped
  along with one-off gains, and the 10% flag threshold is a convention, not a
  standard.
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
- DCF: mid-year convention and stub period, bottom-up / re-levered beta from
  the comps peer set, an explicit terminal-year normalisation (capex toward
  D&A, reinvestment = g ÷ ROIC), scenario columns.
- Treasury-stock-method dilution from the options / RSU tables, NCI and
  preferred in the EV bridge, forward multiples from consensus estimates,
  calendarization.
- IFRS (`ifrs-full`) tag map with currency conversion for foreign private
  issuers such as SAP.

## License

MIT
