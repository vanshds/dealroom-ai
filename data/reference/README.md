# Company Universe Snapshot

`companies.csv` is a metadata-only snapshot for M1.6. It contains 499 validated public issuers after deduplicating the S&P 500 constituent list by SEC CIK and rejecting one constituent whose headquarters location was `none`.

## Sources

- S&P 500 constituents: https://raw.githubusercontent.com/datasets/s-and-p-500-companies/master/data/constituents.csv
- SEC ticker, issuer CIK, and exchange mapping: https://www.sec.gov/files/company_tickers_exchange.json
- Retrieval date: 2026-09-25

## Fields

The snapshot contains `source`, `source_company_id`, `legal_name`, `ticker`, `exchange`, `country`, `sector`, `industry`, `website`, `currency`, and `is_public`.

## Transformations

- The SEC CIK is the stable `source_company_id`; `source` is `sp500-sec-cik`.
- S&P symbols with `.` are normalized to `-` for the SEC ticker join.
- Exchange names are uppercased.
- S&P GICS Sector and GICS Sub-Industry become `sector` and `industry`.
- Headquarters location is mapped to an ISO country code for Ireland, Netherlands, United Kingdom, Bermuda, Switzerland, and Canada; other valid S&P headquarters locations are treated as United States.
- `currency` is USD because this is a US-listed S&P 500 universe.
- `website` and `description` remain empty because neither source supplies them and they are never guessed.
- Duplicate share classes with the same CIK collapse to one issuer row.
- The row with headquarters location `none` is rejected instead of receiving an inferred country.

Run `python -m app.db.refresh_company_universe` from `backend/` to refresh the snapshot from those sources, then run `python -m app.db.seed` to validate and upsert it into PostgreSQL.
