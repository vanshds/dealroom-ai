"""Bulk Finnhub market-snapshot backfill for the whole company universe.

One quote + one profile call per company (2 calls), paced under Finnhub's
free-tier 60 calls/minute. Resumable via backfill_state.json; every failure
(and its reason) is written to backfill_failures.json so gaps are reported,
never silently dropped. Never touches FMP.
"""

import json
import logging
import sys
import time
from pathlib import Path

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.company import Company
from app.models.market_data import MarketSnapshot
from app.services.finnhub_backfill_service import backfill_market_snapshot

logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")

BASE = Path(__file__).parent
STATE_FILE = BASE / "backfill_state.json"
FAILURES_FILE = BASE / "backfill_failures.json"
DELAY_SECONDS = 2.3  # 2 calls/company -> ~52 calls/min, under the 60/min cap
RATE_LIMIT_BACKOFF = 35


def _load(path: Path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def main() -> None:
    restart = "--restart" in sys.argv
    done: set[int] = set() if restart else set(_load(STATE_FILE, {"done": []})["done"])
    failures: dict[str, str] = {} if restart else _load(FAILURES_FILE, {})

    db = SessionLocal()
    have_cap = {
        r[0] for r in db.execute(select(MarketSnapshot.company_id).where(MarketSnapshot.market_cap.isnot(None)).distinct())
    }
    companies = [
        c
        for c in db.scalars(select(Company).where(Company.ticker.isnot(None)).order_by(Company.id)).all()
        if c.id not in have_cap and c.id not in done
    ]
    print(f"{len(have_cap)} already have market cap; {len(companies)} to backfill", flush=True)

    ok = 0
    for i, c in enumerate(companies, 1):
        result = backfill_market_snapshot(db, c.id)
        if result["status"] == "provider_error" and "429" in result.get("reason", ""):
            time.sleep(RATE_LIMIT_BACKOFF)
            result = backfill_market_snapshot(db, c.id)

        # Share-class tickers: SEC/FMP style "BF-B" -> Finnhub style "BF.B"
        if result["status"] == "error" and c.ticker and "-" in c.ticker:
            result = backfill_market_snapshot(db, c.id, symbol=c.ticker.replace("-", "."))

        if result["status"] in ("success", "skipped"):
            ok += 1
            done.add(c.id)
            failures.pop(c.ticker, None)
        else:
            failures[c.ticker] = f"{result['status']}: {result.get('reason')}"

        if i % 10 == 0:
            STATE_FILE.write_text(json.dumps({"done": sorted(done)}))
            FAILURES_FILE.write_text(json.dumps(failures, indent=1))
            print(f"[{i}/{len(companies)}] ok={ok} failed={len(failures)}", flush=True)
        time.sleep(DELAY_SECONDS)

    STATE_FILE.write_text(json.dumps({"done": sorted(done)}))
    FAILURES_FILE.write_text(json.dumps(failures, indent=1))
    print(f"DONE ok={ok} failed={len(failures)}", flush=True)


if __name__ == "__main__":
    main()
