"""Backfill real Finnhub market snapshots for public companies missing data.

Usage:
    python backfill_finnhub_market_data.py --dry-run
    python backfill_finnhub_market_data.py
    python backfill_finnhub_market_data.py --limit 10

Each company's snapshot is committed independently. Successful companies
are automatically skipped on a later run because coverage is re-read from
the database; failed/provider-rejected symbols remain eligible for retry.
Two requests per company are paced at no faster than one company every two
seconds to stay within Finnhub's 60 requests/minute free-tier limit.
"""

from __future__ import annotations

import argparse
import logging
import time
from collections import Counter

from sqlalchemy import and_, or_, select

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.company import Company
from app.models.market_data import MarketPrice, MarketSnapshot, Security, SharesOutstandingHistory
from app.services.finnhub_backfill_service import backfill_market_snapshot

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)
MIN_DELAY_SECONDS = 2.0


def get_uncovered_companies(db) -> list[tuple[int, str]]:
    """Return public ticker companies without mapped, persisted market data."""
    has_security = select(Security.id).where(Security.company_id == Company.id).exists()
    has_price = select(MarketPrice.id).where(MarketPrice.company_id == Company.id).exists()
    has_shares = select(SharesOutstandingHistory.id).where(
        SharesOutstandingHistory.company_id == Company.id
    ).exists()
    has_snapshot = select(MarketSnapshot.id).where(MarketSnapshot.company_id == Company.id).exists()
    is_market_ready = and_(has_security, or_(has_price, has_shares, has_snapshot))

    statement = (
        select(Company.id, Company.ticker)
        .where(Company.is_public.is_(True), Company.ticker.is_not(None), ~is_market_ready)
        .order_by(Company.id)
    )
    return [(company_id, ticker) for company_id, ticker in db.execute(statement).all()]


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill missing company market snapshots from Finnhub")
    parser.add_argument("--limit", type=int, help="Process at most this many uncovered companies")
    parser.add_argument("--delay-seconds", type=float, default=MIN_DELAY_SECONDS)
    parser.add_argument("--dry-run", action="store_true", help="List uncovered candidates without provider calls")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be a positive integer")
    if args.delay_seconds < MIN_DELAY_SECONDS:
        parser.error(f"--delay-seconds must be at least {MIN_DELAY_SECONDS} for Finnhub pacing")

    if not get_settings().finnhub_api_key:
        logger.error("FINNHUB_API_KEY is not configured; no provider requests were made.")
        return 2

    with SessionLocal() as db:
        companies = get_uncovered_companies(db)

    if args.limit is not None:
        companies = companies[: args.limit]
    if args.dry_run:
        sample_tickers = ", ".join(ticker for _, ticker in companies[:20])
        logger.info("Dry run: %d uncovered companies; sample tickers: %s", len(companies), sample_tickers)
        return 0
    if not companies:
        logger.info("No uncovered public ticker companies found.")
        return 0

    logger.info("Backfilling %d companies from Finnhub at %.1fs minimum pacing.", len(companies), args.delay_seconds)
    counts: Counter[str] = Counter()
    failures: list[str] = []
    for index, (company_id, ticker) in enumerate(companies, start=1):
        logger.info("[%d/%d] %s", index, len(companies), ticker)
        with SessionLocal() as db:
            try:
                result = backfill_market_snapshot(db, company_id)
                status = result.get("status", "error")
                counts[status] += 1
                if status == "success":
                    logger.info("  Saved Finnhub snapshot for %s (%s).", ticker, result.get("as_of_date"))
                else:
                    failures.append(ticker)
                    logger.warning("  %s: %s", status, result.get("reason", "unknown reason"))
            except Exception as exc:  # one bad record must not stop the universe backfill
                db.rollback()
                counts["unexpected_error"] += 1
                failures.append(ticker)
                logger.exception("  Failed %s (%s).", ticker, type(exc).__name__)
        if index < len(companies):
            time.sleep(args.delay_seconds)

    logger.info("Finished: %s", dict(counts))
    if failures:
        logger.warning("Still uncovered or failed tickers (%d): %s", len(failures), ", ".join(failures))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())