"""FMP market-data ingestion orchestrator.

Usage:
    python ingest_market_data.py --company-id 274
    python ingest_market_data.py --tickers AAPL,MSFT,NVDA
    python ingest_market_data.py --all
    python ingest_market_data.py --all --restart   # ignore prior progress, redo everyone

--all is restartable: after each company succeeds, its id is appended to
ingestion_state.json. A restarted run skips ids already recorded there
(pass --restart to ignore that file and start clean) - this keeps a 499-
company run from having to redo already-completed companies after a crash
or a Ctrl-C, without a full job-tracking table. Idempotency in the
database (never duplicating a row) does not depend on this file at all -
it just avoids redundant API calls on a restart.

A single company's failure never aborts the batch - see the per-company
try/except below. A short pause between companies keeps this from
hammering FMP's rate limits (see MARKET_DATA_INGEST_DELAY_SECONDS).
"""

import argparse
import json
import sys
import time
import logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from pathlib import Path

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.company import Company
from app.services.market_data_service import ingest_company_market_data
from app.integrations.fmp.adapter import FMPAdapter
from app.integrations.fmp.client import FMPError

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

STATE_FILE = Path(__file__).parent / "ingestion_state.json"
DELAY_SECONDS_BETWEEN_COMPANIES = 0.3  # politeness pacing, not a hard rate limiter

# Observed in practice: an FMP HTTPS connection can hang indefinitely with no
# data exchanged, past what the client's own configured connect/read timeout
# should allow (seen reproducibly against the same remote edge on Windows).
# This is a hard wall-clock ceiling per company so one stuck socket can never
# stall the whole ~499-company batch - each attempt gets its own DB session
# and FMPAdapter (fresh requests.Session/connection pool) run on a worker
# thread; on timeout the company is recorded as failed and the thread is
# abandoned (never joined, never reused) rather than risking a shared
# SQLAlchemy session/socket being touched from two threads at once.
PER_COMPANY_TIMEOUT_SECONDS = 120


def _ingest_one_company_isolated(company_id: int) -> dict:
    db = SessionLocal()
    try:
        adapter = FMPAdapter()
        return ingest_company_market_data(db, company_id, adapter=adapter)
    finally:
        db.close()


def _load_completed_ids(restart: bool) -> set[int]:
    if restart or not STATE_FILE.exists():
        return set()
    try:
        return set(json.loads(STATE_FILE.read_text()).get("completed_company_ids", []))
    except Exception:  # noqa: BLE001 - a corrupt/unreadable state file just means "start fresh"
        return set()


def _save_completed_ids(completed_ids: set[int]) -> None:
    STATE_FILE.write_text(json.dumps({"completed_company_ids": sorted(completed_ids)}))


def main():
    parser = argparse.ArgumentParser(description="Ingest market data from FMP")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--company-id", type=int, help="Ingest for a single company ID")
    group.add_argument("--tickers", type=str, help="Comma-separated list of tickers to ingest")
    group.add_argument("--all", action="store_true", help="Ingest for all companies (WARNING: takes time and API calls)")
    parser.add_argument("--restart", action="store_true", help="With --all, ignore prior progress and redo every company")

    args = parser.parse_args()

    db = SessionLocal()

    companies = []
    if args.company_id:
        c = db.get(Company, args.company_id)
        if c:
            companies.append(c)
    elif args.tickers:
        tickers = [t.strip() for t in args.tickers.split(",")]
        companies = db.scalars(select(Company).where(Company.ticker.in_(tickers))).all()
    elif args.all:
        companies = db.scalars(select(Company).where(Company.is_public == True, Company.ticker.isnot(None))).all()  # noqa: E712

    if not companies:
        logger.error("No companies found to ingest.")
        sys.exit(1)

    completed_ids = _load_completed_ids(args.restart) if args.all else set()
    if completed_ids:
        remaining = [c for c in companies if c.id not in completed_ids]
        logger.info(f"Resuming: {len(completed_ids)} companies already completed in a prior run, {len(remaining)} remaining.")
        companies = remaining

    logger.info(f"Starting ingestion for {len(companies)} companies...")

    start_time = time.monotonic()
    success = 0
    skipped = 0
    failed = 0
    error_categories: Counter[str] = Counter()
    totals = Counter()
    failed_companies: list[str] = []

    executor = ThreadPoolExecutor(max_workers=1)
    for i, c in enumerate(companies):
        logger.info(f"[{i + 1}/{len(companies)}] Processing {c.ticker} (ID: {c.id})...")
        try:
            future = executor.submit(_ingest_one_company_isolated, c.id)
            try:
                result = future.result(timeout=PER_COMPANY_TIMEOUT_SECONDS)
            except FutureTimeoutError:
                logger.error(
                    f"Timed out after {PER_COMPANY_TIMEOUT_SECONDS}s ingesting {c.ticker} "
                    f"(hung connection) - abandoning attempt and continuing."
                )
                failed += 1
                failed_companies.append(c.ticker)
                error_categories["timeout"] += 1
                # The hung worker thread is abandoned, not joined - a fresh
                # executor guarantees the next company never shares its
                # session/socket with it.
                executor = ThreadPoolExecutor(max_workers=1)
                if i < len(companies) - 1:
                    time.sleep(DELAY_SECONDS_BETWEEN_COMPANIES)
                continue
            if result.get("status") == "success":
                logger.info(
                    f"Success for {c.ticker}: {result.get('prices_inserted')} prices, "
                    f"{result.get('snapshots_inserted')} snapshots, {result.get('actions_inserted')} actions."
                )
                success += 1
                totals["prices_inserted"] += result.get("prices_inserted", 0)
                totals["snapshots_inserted"] += result.get("snapshots_inserted", 0)
                totals["actions_inserted"] += result.get("actions_inserted", 0)
                if args.all:
                    completed_ids.add(c.id)
                    _save_completed_ids(completed_ids)
            elif result.get("status") == "skipped":
                logger.warning(f"Skipped {c.ticker}: {result.get('reason')}")
                skipped += 1
            else:
                logger.error(f"Error for {c.ticker}: {result.get('reason')}")
                failed += 1
                failed_companies.append(c.ticker)
                error_categories["provider_error"] += 1
        except FMPError as exc:
            logger.error(f"FMP error ingesting {c.ticker}: {exc}")
            failed += 1
            failed_companies.append(c.ticker)
            error_categories["fmp_error"] += 1
            db.rollback()
        except Exception as exc:  # noqa: BLE001 - one company's unexpected failure must never abort the batch
            logger.exception(f"Unexpected error ingesting {c.ticker}: {type(exc).__name__}")
            failed += 1
            failed_companies.append(c.ticker)
            error_categories["unexpected_error"] += 1
            db.rollback()

        if i < len(companies) - 1:
            time.sleep(DELAY_SECONDS_BETWEEN_COMPANIES)

    duration = time.monotonic() - start_time
    logger.info(
        f"Ingestion complete. Success: {success}, Skipped: {skipped}, Failed: {failed}, "
        f"Duration: {duration:.1f}s"
    )
    logger.info(
        f"Totals - prices: {totals['prices_inserted']}, snapshots: {totals['snapshots_inserted']}, "
        f"actions: {totals['actions_inserted']}"
    )
    if error_categories:
        logger.info(f"Errors by category: {dict(error_categories)}")
    if failed_companies:
        logger.info(f"Failed tickers: {', '.join(failed_companies)}")


if __name__ == "__main__":
    main()
