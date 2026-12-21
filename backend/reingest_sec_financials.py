"""Full-universe SEC financial re-ingestion.

Every company already has some baseline financial data from an earlier
bulk ingestion, but that ingestion predates several concept mappings added
since (total_debt via long_term_debt/current_debt components,
preferred_stock, minority_interest, current_assets, current_liabilities) -
only 14 companies have been re-ingested with the current mapping so far.
This re-runs ingest_company_financials for every company with a valid SEC
CIK, which is idempotent (SEC EDGAR is the source of truth pulled fresh
each time) and additive (new concepts get filled in, nothing is deleted).

Unrelated to FMP - this is SEC EDGAR only, no API key, no market data.
"""

import json
import sys
import time
import logging
from pathlib import Path

from sqlalchemy import select

from app.db.session import SessionLocal
from app.core.config import get_settings
from app.integrations.sec.client import SecEdgarClient
from app.models.company import Company
from app.services.sec_ingestion_service import ingest_company_financials

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

STATE_FILE = Path(__file__).parent / "sec_reingest_state.json"
DELAY_SECONDS = 0.3


def _load_completed(restart: bool) -> set[int]:
    if restart or not STATE_FILE.exists():
        return set()
    try:
        return set(json.loads(STATE_FILE.read_text()).get("completed_company_ids", []))
    except Exception:
        return set()


def _save_completed(completed: set[int]) -> None:
    STATE_FILE.write_text(json.dumps({"completed_company_ids": sorted(completed)}))


def main():
    restart = "--restart" in sys.argv
    db = SessionLocal()
    settings = get_settings()
    client = SecEdgarClient(user_agent=settings.sec_user_agent)

    companies = list(
        db.scalars(
            select(Company).where(Company.source_company_id.isnot(None)).order_by(Company.id)
        ).all()
    )
    companies = [c for c in companies if c.source_company_id and c.source_company_id.isdigit()]

    completed = _load_completed(restart)
    remaining = [c for c in companies if c.id not in completed]
    logger.info(f"{len(completed)} already done, {len(remaining)} remaining out of {len(companies)} total.")

    success = failed = 0
    failed_tickers = []

    for i, company in enumerate(remaining):
        logger.info(f"[{i + 1}/{len(remaining)}] {company.ticker} (ID: {company.id})...")
        try:
            result = ingest_company_financials(db, company.id, client=client)
            db.commit()
            if result.errors:
                failed += 1
                failed_tickers.append(company.ticker)
                logger.error(f"  errors: {result.errors}")
            else:
                success += 1
                completed.add(company.id)
                _save_completed(completed)
        except Exception as exc:  # noqa: BLE001 - one company must never abort the batch
            db.rollback()
            failed += 1
            failed_tickers.append(company.ticker)
            logger.exception(f"  unexpected error: {type(exc).__name__}")

        time.sleep(DELAY_SECONDS)

    logger.info(f"Done. Success: {success}, Failed: {failed}")
    if failed_tickers:
        logger.info(f"Failed tickers: {', '.join(failed_tickers)}")


if __name__ == "__main__":
    main()
