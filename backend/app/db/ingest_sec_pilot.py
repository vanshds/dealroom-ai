"""M2.2A SEC EDGAR ingestion pilot CLI.

Usage (from backend/, with the venv active and SEC_USER_AGENT set in .env):

    python -m app.db.ingest_sec_pilot
    python -m app.db.ingest_sec_pilot --tickers AAPL,MSFT
    python -m app.db.ingest_sec_pilot --no-cache-raw

Defaults to the 5-company M2.2A pilot set (AAPL, MSFT, AMZN, JPM, KO) -
these were verified to exist in the `companies` table with a valid SEC CIK
before being chosen; see docs/architecture/sec-ingestion.md. This command
intentionally does not accept a "run against everything" flag - the
499-company rollout is out of scope for M2.2A by design.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.integrations.sec.client import SecEdgarClient
from app.integrations.sec.exceptions import SecError
from app.models.company import Company
from app.services.sec_ingestion_service import ingest_company_financials

DEFAULT_PILOT_TICKERS = ["AAPL", "MSFT", "AMZN", "JPM", "KO"]
RAW_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "raw-sec"


def _save_raw(cik: int, endpoint: str, payload: dict) -> Path:
    out_dir = RAW_DATA_DIR / f"{cik:010d}"
    out_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = out_dir / f"{endpoint}_{timestamp}.json"
    out_path.write_text(json.dumps(payload), encoding="utf-8")
    return out_path


def run_pilot(tickers: list[str], cache_raw: bool = True) -> int:
    settings = get_settings()
    try:
        client = SecEdgarClient(user_agent=settings.sec_user_agent)
    except SecError as exc:
        print(f"CONFIGURATION ERROR: {exc}", file=sys.stderr)
        return 1

    db = SessionLocal()
    company_results = []
    try:
        print(f"SEC EDGAR ingestion pilot - {len(tickers)} companies: {', '.join(tickers)}")
        print("This is a pilot (M2.2A) - NOT the full 499-company rollout.\n")

        for ticker in tickers:
            print(f"--- {ticker} ---")
            company = (
                db.query(Company)
                .filter(func.upper(Company.ticker) == ticker.upper())
                .first()
            )
            if company is None:
                print(f"  SKIPPED: no company with ticker={ticker!r} in the database.")
                company_results.append({"ticker": ticker, "error": "not found in database"})
                continue

            cik = company.source_company_id
            print(f"  Company: {company.legal_name} (id={company.id}, CIK={cik})")

            try:
                raw_facts = client.get_company_facts(int(cik))
            except SecError as exc:
                print(f"  SEC FETCH FAILED: {exc}")
                company_results.append(
                    {"ticker": ticker, "company_id": company.id, "cik": cik, "error": str(exc)}
                )
                continue

            if cache_raw:
                path = _save_raw(int(cik), "companyfacts", raw_facts)
                print(f"  Cached raw response -> {path.relative_to(RAW_DATA_DIR.parents[2])}")

            result = ingest_company_financials(db, company.id, raw_facts=raw_facts)
            print(
                f"  periods_discovered={result.periods_discovered} "
                f"statements_discovered={result.statements_discovered} "
                f"values_discovered={result.values_discovered}"
            )
            print(
                f"  inserted={result.inserted} updated={result.updated} "
                f"unchanged={result.unchanged} skipped={result.skipped}"
            )
            if result.warnings:
                print(f"  warnings ({len(result.warnings)}):")
                for w in result.warnings[:10]:
                    print(f"    - {w}")
                if len(result.warnings) > 10:
                    print(f"    ... and {len(result.warnings) - 10} more")
            if result.errors:
                print(f"  ERRORS: {result.errors}")

            company_results.append(result.model_dump())
            print()
    finally:
        db.close()

    succeeded = sum(1 for r in company_results if not r.get("error") and not r.get("errors"))
    print("=== Pilot summary ===")
    print(f"{succeeded}/{len(tickers)} companies ingested without fatal errors.")

    if succeeded == 0:
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tickers",
        type=str,
        default=",".join(DEFAULT_PILOT_TICKERS),
        help="Comma-separated tickers to ingest (default: the 5-company M2.2A pilot set).",
    )
    parser.add_argument(
        "--no-cache-raw",
        action="store_true",
        help="Don't write raw SEC responses to data/raw-sec/.",
    )
    args = parser.parse_args()
    tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    return run_pilot(tickers, cache_raw=not args.no_cache_raw)


if __name__ == "__main__":
    sys.exit(main())
