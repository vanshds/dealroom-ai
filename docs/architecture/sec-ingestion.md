# SEC EDGAR Financial Ingestion (M2.2A - Pilot)

> **This is a 5-company pilot, not the 499-company production ingestion.**
> M2.2A exists to prove the ingestion architecture is sound end-to-end
> (SEC client → parser → canonical mapping → M2.1 financial tables) against
> real SEC data for a small, deliberately chosen set of companies. It does
> **not** claim full SEC/XBRL coverage, full statement-line coverage, or
> production-scale rollout. That is explicitly deferred (see "Known
> limitations" below and the project's milestone plan).

## 1. Architecture

```
SEC EDGAR (data.sec.gov)
    |
    v
SecEdgarClient (backend/app/integrations/sec/client.py)
    - Company Submissions + Company Facts endpoints only
    - descriptive User-Agent, timeouts, bounded retries, SSL verified
    |
    v  raw JSON (optionally cached to data/raw-sec/)
    |
    v
parse_company_facts (backend/app/integrations/sec/parser.py)
    - canonical concept mapping (backend/app/integrations/sec/mapping.py)
    - period derivation, dedup, validation -> warnings for anything unsafe
    |
    v  ParsedCompanyFinancials (periods, statements, values, warnings)
    |
    v
ingest_company_financials (backend/app/services/sec_ingestion_service.py)
    - validates via the existing app/schemas/financial.py schemas
    - get-or-create upserts into the existing M2.1 tables
    |
    v
financial_periods / financial_statements / financial_line_items / financial_values
(unchanged from M2.1 - no new tables, no schema migration)
```

No new database tables were created for M2.2A. The SEC integration writes
into exactly the same `financial_periods` / `financial_statements` /
`financial_line_items` / `financial_values` tables M2.1 defined.

## 2. Required configuration: `SEC_USER_AGENT`

SEC requires a descriptive `User-Agent` header identifying the calling
application and a contact address for every automated request (see
[SEC's developer FAQ](https://www.sec.gov/os/webmaster-faq#developers)).

Set it in `backend/.env`:

```
SEC_USER_AGENT=<your app name> <your contact email>
```

`backend/app/core/config.py`'s `Settings.sec_user_agent` has **no default**
on purpose. If it's missing, `SecEdgarClient.__init__` raises
`SecConfigurationError` immediately - before any HTTP request is made, not
after SEC rejects a malformed one.

## 3. Raw data handling

Company Facts responses are several megabytes of mostly-irrelevant XBRL
tags per company (Apple's alone is ~3.7 MB across 500+ tags; this pilot
uses 13 of them). Two options were considered for retaining that raw
provenance:

- **Store it in Postgres** (e.g. a JSON column on `financial_values` or a
  new raw-response table): rejected. It would bloat the database with data
  the application never queries, couple a schema migration to SEC's own
  JSON shape, and duplicate information that's already fully captured in
  structured form (accession number, tag, filed date - see Provenance
  below).
- **Cache to local files** (chosen): the CLI pilot (`ingest_sec_pilot.py`)
  writes each fetched Company Facts response to
  `data/raw-sec/<CIK>/companyfacts_<UTC timestamp>.json` before parsing it.
  This is a development convenience for manual inspection/replay, gitignored,
  and never read back by the running application - see
  `data/raw-sec/README.md`.

## 4. Canonical line-item mapping

SEC XBRL tag usage varies by company and by era (e.g. ASC 606 changed which
revenue tag companies use; banks don't use `CostOfRevenue`/`GrossProfit` at
all). `backend/app/integrations/sec/mapping.py` defines, per canonical
concept, an ordered list of **candidate tags** built from inspecting real
Company Facts payloads for all 5 pilot companies (Apple, Microsoft, Amazon,
JPMorgan Chase, Coca-Cola) - not copied from a generic reference. The
parser uses the first candidate tag actually present in a given company's
facts.

| Concept code | Statement | Candidate tags (in preference order) |
|---|---|---|
| `revenue` | income_statement | RevenueFromContractWithCustomerExcludingAssessedTax, RevenueFromContractWithCustomerIncludingAssessedTax, Revenues, SalesRevenueNet, InterestAndDividendIncomeOperating |
| `cost_of_revenue` | income_statement | CostOfRevenue, CostOfGoodsAndServicesSold, CostOfGoodsSold |
| `gross_profit` | income_statement | GrossProfit |
| `operating_income` | income_statement | OperatingIncomeLoss |
| `net_income` | income_statement | NetIncomeLoss, ProfitLoss |
| `cash_and_equivalents` | balance_sheet | CashAndCashEquivalentsAtCarryingValue, CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents |
| `total_assets` | balance_sheet | Assets |
| `total_liabilities` | balance_sheet | Liabilities |
| `stockholders_equity` | balance_sheet | StockholdersEquity, StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest |
| `operating_cash_flow` | cash_flow | NetCashProvidedByUsedInOperatingActivities, NetCashProvidedByUsedInOperatingActivitiesContinuingOperations |
| `capital_expenditures` | cash_flow | PaymentsToAcquirePropertyPlantAndEquipment, PaymentsForCapitalExpenditures, PaymentsToAcquireProductiveAssets |
| `investing_cash_flow` | cash_flow | NetCashProvidedByUsedInInvestingActivities, NetCashProvidedByUsedInInvestingActivitiesContinuingOperations |
| `financing_cash_flow` | cash_flow | NetCashProvidedByUsedInFinancingActivities, NetCashProvidedByUsedInFinancingActivitiesContinuingOperations |

JPMorgan (a bank) genuinely lacks `cost_of_revenue`, `gross_profit`,
`operating_income`, and `capital_expenditures` tags - these are skipped for
it with a warning, not fabricated. Amazon and Coca-Cola lack a
`total_liabilities` tag in some years - same treatment.

The `financial_line_items` catalog row for each concept is created once
(get-or-create, keyed on `(statement_type, code)`) and reused across every
company and period - adding a new concept later is a data insert, not a
migration, exactly as M2.1 intended.

## 5. Supported statement types

`income_statement`, `balance_sheet`, `cash_flow` - the same three
`FinancialStatement.statement_type` values M2.1 already constrains via a
`CHECK`. No new statement types were introduced.

## 6. Period handling

SEC's own `fy`/`fp` fields on a fact describe **the filing** that disclosed
it, not necessarily the fiscal period the value covers - a 10-K filed in
fiscal year 2019 routinely contains a comparative figure for fiscal year
2017, still tagged `fy=2019` by SEC's API. Relying on `fy`/`fp` directly
would mislabel historical data.

Instead:

1. **Duration facts** (income statement, cash flow - each has `start` and
   `end`) are classified purely by span length: 350-380 days -> annual
   (`fiscal_period="FY"`), 80-100 days -> quarterly (`fiscal_period` taken
   from SEC's `fp`, only if it's `Q1`-`Q4`). Anything else - commonly a
   180-day or 270-day year-to-date cumulative figure, which many companies
   report for cash-flow items instead of a discrete quarter - is **skipped
   with a warning**, never guessed at.
2. **Instant facts** (balance sheet - a single `end` date) are matched to
   an already-established period by exact `end` date. No period is
   invented for an instant fact that doesn't line up with a real duration
   period.
3. `fiscal_year` is labeled by **the calendar year the period ends in**
   (`period_end.year`) - a documented simplification. For a non-calendar
   fiscal year (e.g. Apple's ends in late September), this labels e.g. the
   period 2023-10-01..2024-09-28 as `fiscal_year=2024`, which is also how
   Apple itself refers to that year. `period_start`/`period_end` are always
   the real dates from SEC, regardless of calendar alignment - verified
   live against 19 years of Apple's actual non-calendar fiscal years.
4. When the same period is reported by multiple filings (normal - a period
   first appears in its own filing, then again as a prior-year comparative
   in later ones), the **earliest-filed** occurrence is treated as
   canonical. This is what keeps a rerun (or a later ingestion of the same
   company) from re-discovering the "same" period from five different
   comparative filings.

**Known gap:** standalone Q4 figures for income-statement/cash-flow
concepts are generally **not** separately tagged by SEC XBRL - companies'
10-Ks report the full year, and Q4 alone would have to be derived
(FY − Q1 − Q2 − Q3), which is a *derived* calculation, not a *reported*
fact. Since this pilot only ingests `value_type="reported"` data, Q4
standalone flow figures are absent by design, not by bug. Balance-sheet
concepts don't have this gap - a Q4/FY-end instant value is a normal
year-end snapshot.

## 7. Provenance strategy

- `FinancialStatement.source = "sec_edgar"`, `source_reference` = the SEC
  accession number (`accn`) of the filing that first disclosed that
  period's statement.
- `FinancialValue.source_reference` = `"<accession>#<xbrl tag>"` - e.g.
  `0000320193-24-000123#RevenueFromContractWithCustomerExcludingAssessedTax`
  - preserving both *which filing* and *which exact XBRL tag* produced
  that specific number, even when a value's own tag differs from the
  statement's anchor tag.
- `FinancialStatement.reported_date` / `retrieved_at` are populated (filing
  date, and ingestion wall-clock time).
- Every SEC-derived value has `value_type="reported"` - never `"derived"`.

This directly supports the requested example (Apple / FY2026 / Income
Statement / Revenue / 123456 / USD / currency / millions / reported / SEC /
some filing reference) without any schema change - every field maps to an
existing column.

## 8. Units and scale

SEC's raw `val` field is already the full, un-scaled dollar amount (e.g.
Apple's FY2024 revenue is stored as `391035000000`, not `391035` "in
millions"). This pilot stores that value **as-is**: `unit="currency"`,
`scale="units"`, `currency="USD"`. No silent scaling is performed anywhere
in the pipeline - if a future data source reports pre-scaled figures (e.g.
"in millions"), that transformation must be recorded in `scale`
explicitly, not assumed. All monetary values are stored as `Decimal`
through `NUMERIC(28,10)` - never Python `float` - confirmed by both the
parser's use of `Decimal(str(val))` and a live `pg_typeof` check showing
`numeric` in the actual database.

Per-share, percentage, and shares-outstanding concepts are out of scope
for this pilot (none of the 13 canonical concepts need them) and are not
implemented.

## 9. Idempotency and restatements

Reusing M2.1's existing uniqueness constraints, unchanged:

- `FinancialPeriod`: unique on `(company_id, fiscal_year, fiscal_period, period_type, period_start, period_end)`. Re-ingesting finds the existing row.
- `FinancialStatement`: unique on `(period_id, statement_type, source, source_reference)`, where `source_reference` is the SEC accession number. Re-ingesting the *same filing* reproduces the same accession number → the same row → unchanged. A genuine **restatement** (a new filing, new accession number, for a period that already has a statement) creates an **additional** statement row rather than overwriting the old one - both remain queryable side by side. This service never mutates an existing statement's fields.
- `FinancialValue`: unique on `(statement_id, line_item_id)`. Since `statement_id` already encodes the accession number, re-deriving the same statement's same line item is only ever "unchanged" (same historical fact) or "inserted" (first time). If a value ever came back different for an identity that already exists, the service does **not** overwrite it - it records a warning and skips, since a mismatch would indicate a bug worth investigating manually, not something to silently paper over.

Verified live: running the 5-company pilot twice produced identical row
counts (`financial_periods=368, financial_statements=991,
financial_line_items=13, financial_values=3393`) and `inserted=0` on the
second run for every company.

**A real bug was found and fixed during this verification**: two
genuinely different periods for the same company can share the same
`period_end` date (e.g. a 181-day H1-YTD span and a 90-day Q2 span both
ending 2018-03-31, both disclosed in the same Apple 10-Q). The parser's
period-registration was originally keyed by `(concept, end_date)` alone,
which let the YTD observation "borrow" the quarter's period identity even
though it had already been correctly excluded from period detection - the
service's own "never overwrite on mismatch" safeguard (section 9) caught
every instance of this (1,227 across the 5 pilot companies) and refused to
insert the wrong value, but the root cause is now fixed in the parser
(keyed by the full `(concept, start, end)` triple instead), and a
regression test (`test_distinct_periods_sharing_an_end_date_are_not_cross_contaminated`)
covers it. The pilot's financial data was purged and re-ingested after the
fix - the counts above are from the corrected run.

## 10. How to run the 5-company pilot

```bash
cd backend
# ensure SEC_USER_AGENT is set in .env (see section 2)
python -m app.db.ingest_sec_pilot
```

Optional flags: `--tickers AAPL,MSFT` (defaults to the full pilot set:
`AAPL,MSFT,AMZN,JPM,KO`), `--no-cache-raw` (skip writing to
`data/raw-sec/`). The command never accepts a "run against all companies"
option - the 499-company rollout is a separate, later milestone.

## 11. Known SEC/XBRL limitations (pilot scope)

- Only 13 canonical concepts across 3 statement types are mapped - not a
  full income statement/balance sheet/cash flow line-by-line reconstruction.
- Standalone Q4 income-statement/cash-flow figures are generally absent
  (see section 6) - this is an SEC XBRL characteristic, not a bug.
- Year-to-date cumulative cash-flow figures (common for Q2/Q3 in 10-Qs) are
  intentionally excluded rather than misclassified as discrete quarters.
- No per-share, percentage, or shares-outstanding concepts.
- No handling of non-USD reporting currencies (all 5 pilot companies report
  in USD; a foreign-currency filer would need explicit support, not
  currently implemented).
- Only 5 companies have been ingested. **This is not production coverage
  of the 499-company universe** - that is a distinct, later milestone
  requiring its own review of failure modes at scale (rate limiting over
  hundreds of companies, a wider variety of tag conventions, non-USD
  reporters, etc.).
