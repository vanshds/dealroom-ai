"""Historical price engine + corporate-action store.

Prices are fetched from the provider once, cached in PostgreSQL exactly as returned, and refreshed when stale.
Everything downstream reads DataFrames built from the cache - never from synthesised numbers.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.portfolio.market_data import DataGapError, MarketDataProvider, SecurityInfo, get_market_provider
from app.portfolio.models import PfCorporateAction, PfPrice, PfPriceCoverage, PfSecurity

STALE_AFTER = dt.timedelta(hours=6)
START_TOLERANCE_DAYS = 10  # a start date may be a weekend/holiday; we buy at the first trading day within this window


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def get_or_create_security(db: Session, info: SecurityInfo) -> PfSecurity:
    security = db.scalars(select(PfSecurity).where(PfSecurity.symbol == info.symbol)).first()
    if security is None:
        try:
            with db.begin_nested():  # another request can add the same symbol first; keep the rest of this transaction
                security = PfSecurity(
                    symbol=info.symbol, name=info.name, exchange=info.exchange, currency=info.currency, market=info.market,
                    sector=info.sector, industry=info.industry, quote_type=info.quote_type,
                )
                db.add(security)
        except IntegrityError:
            security = db.scalars(select(PfSecurity).where(PfSecurity.symbol == info.symbol)).one()
    else:  # keep classification fresh without ever clobbering known values with blanks
        security.sector = info.sector or security.sector
        security.industry = info.industry or security.industry
        security.name = info.name or security.name
    return security


def resolve_security(db: Session, symbol: str, provider: MarketDataProvider | None = None) -> PfSecurity:
    """Find a security by exact provider symbol, looking it up from the provider if we have never seen it."""
    existing = db.scalars(select(PfSecurity).where(PfSecurity.symbol == symbol)).first()
    if existing is not None:
        return existing
    provider = provider or get_market_provider()
    matches = [s for s in provider.search(symbol, None, 10) if s.symbol.upper() == symbol.upper()]
    if matches:
        return get_or_create_security(db, matches[0])
    # Symbol search found nothing (e.g. an index): derive minimal info from a history pull.
    today = dt.date.today()
    result = provider.history(symbol, today - dt.timedelta(days=10), today)
    if result.info is None or not result.bars:
        raise DataGapError(f"Unknown symbol '{symbol}'.")
    return get_or_create_security(db, result.info)


def ensure_history(db: Session, security: PfSecurity, start: dt.date, provider: MarketDataProvider | None = None, today: dt.date | None = None,
                   stale_after: dt.timedelta | None = None) -> None:
    """Make sure the cache holds daily history from `start` to the latest available day, fetching only when needed."""
    provider = provider or get_market_provider()
    today = today or dt.date.today()
    coverage = db.get(PfPriceCoverage, security.id)
    needs_earlier = coverage is None or start < coverage.requested_start
    limit = stale_after or STALE_AFTER
    # with a custom (short) limit, refetch even if today's bar exists: the latest bar moves during the session
    stale = coverage is not None and (utcnow() - coverage.fetched_at) > limit and (coverage.last_date < today or stale_after is not None)
    if not (needs_earlier or stale):
        return

    fetch_start = min(start, coverage.requested_start) if coverage else start
    result = None
    if not needs_earlier:  # only the days since the last saved bar are new: don't download and re-save years of prices
        recent = provider.history(security.symbol, coverage.last_date - dt.timedelta(days=START_TOLERANCE_DAYS), today)
        if _same_adjustment(db, security.id, recent):
            result = recent
    if result is None:
        result = provider.history(security.symbol, fetch_start - dt.timedelta(days=START_TOLERANCE_DAYS), today)
    if not result.bars:
        raise DataGapError(f"The provider returned no price history for {security.symbol} between {fetch_start} and {today}.")

    # Save in a short transaction of its own: holding price-row locks until the whole request ends made page requests
    # that load at the same time block each other and deadlock. A security this request has only just created is not
    # visible outside its transaction, so that one is saved there.
    with Session(bind=db.get_bind()) as writer:
        if writer.get(PfSecurity, security.id) is not None:
            _save_history(writer, security.id, result, fetch_start)
            writer.commit()
        else:
            _save_history(db, security.id, result, fetch_start)
    if coverage is not None:
        db.expire(coverage)


def _same_adjustment(db: Session, security_id: int, recent) -> bool:
    """A new split or dividend re-states every older adjusted close; the oldest re-downloaded day shows whether it has."""
    if not recent.bars:
        return False
    oldest = min(recent.bars, key=lambda b: b.date)
    saved = db.scalar(select(PfPrice.adj_close).where(PfPrice.security_id == security_id, PfPrice.price_date == oldest.date))
    return saved is not None and abs(float(oldest.adj_close) - float(saved)) <= abs(float(saved)) * 1e-4


def _save_history(db: Session, security_id: int, result, fetch_start: dt.date) -> None:
    rows = [{"security_id": security_id, "price_date": b.date, "close": b.close, "adj_close": b.adj_close, "volume": b.volume} for b in result.bars]
    for i in range(0, len(rows), 2000):
        stmt = pg_insert(PfPrice).values(rows[i:i + 2000])
        db.execute(stmt.on_conflict_do_update(constraint="uq_pf_prices_security_date",
                                              set_={"close": stmt.excluded.close, "adj_close": stmt.excluded.adj_close, "volume": stmt.excluded.volume}))
    actions = [{"security_id": security_id, "action_date": d, "kind": "split", "value": v} for d, v in result.splits]
    actions += [{"security_id": security_id, "action_date": d, "kind": "dividend", "value": v} for d, v in result.dividends]
    if actions:
        stmt = pg_insert(PfCorporateAction).values(actions)
        db.execute(stmt.on_conflict_do_update(constraint="uq_pf_actions", set_={"value": stmt.excluded.value}))

    first, last = min(b.date for b in result.bars), max(b.date for b in result.bars)
    stmt = pg_insert(PfPriceCoverage).values(security_id=security_id, first_date=first, last_date=last, requested_start=fetch_start, fetched_at=utcnow())
    db.execute(stmt.on_conflict_do_update(index_elements=["security_id"], set_={
        "first_date": func.least(PfPriceCoverage.first_date, stmt.excluded.first_date), "last_date": stmt.excluded.last_date,
        "requested_start": func.least(PfPriceCoverage.requested_start, stmt.excluded.requested_start), "fetched_at": stmt.excluded.fetched_at}))



def load_series(db: Session, security: PfSecurity, start: dt.date | None = None, end: dt.date | None = None) -> pd.DataFrame:
    """DataFrame indexed by date with columns close, adj_close, volume (floats), ascending."""
    stmt = select(PfPrice.price_date, PfPrice.close, PfPrice.adj_close, PfPrice.volume).where(PfPrice.security_id == security.id)
    if start:
        stmt = stmt.where(PfPrice.price_date >= start)
    if end:
        stmt = stmt.where(PfPrice.price_date <= end)
    rows = db.execute(stmt.order_by(PfPrice.price_date)).all()
    frame = pd.DataFrame(
        {"close": [float(r.close) for r in rows], "adj_close": [float(r.adj_close) for r in rows], "volume": [r.volume for r in rows]},
        index=pd.to_datetime([r.price_date for r in rows]),
    )
    frame.index.name = "date"
    return frame


def load_actions(db: Session, security: PfSecurity, start: dt.date | None = None) -> list[tuple[dt.date, str, Decimal]]:
    stmt = select(PfCorporateAction.action_date, PfCorporateAction.kind, PfCorporateAction.value).where(PfCorporateAction.security_id == security.id)
    if start:
        stmt = stmt.where(PfCorporateAction.action_date >= start)
    return [(r.action_date, r.kind, r.value) for r in db.execute(stmt.order_by(PfCorporateAction.action_date)).all()]


def first_trading_day_on_or_after(series: pd.DataFrame, day: dt.date, symbol: str) -> pd.Timestamp:
    """The execution date for a purchase made on `day`: the first trading day on/after it, within the tolerance window.
    Never reaches back before the day and never invents a price when the security had not started trading."""
    target = pd.Timestamp(day)
    window = series.loc[(series.index >= target) & (series.index <= target + pd.Timedelta(days=START_TOLERANCE_DAYS))]
    if window.empty:
        first = series.index.min().date() if not series.empty else None
        if first and first > day + dt.timedelta(days=START_TOLERANCE_DAYS):
            raise DataGapError(f"{symbol} has no price history on or near {day}: its data begins on {first}.")
        raise DataGapError(f"{symbol} has no trading-day price within {START_TOLERANCE_DAYS} days after {day}.")
    return window.index[0]


def fx_symbol(from_ccy: str, to_ccy: str) -> str:
    return f"{from_ccy}{to_ccy}=X"  # quotes `to` per 1 `from`


def fx_series(db: Session, from_ccy: str, to_ccy: str, start: dt.date, provider: MarketDataProvider | None = None) -> pd.Series:
    """Daily conversion rate (units of `to_ccy` per 1 `from_ccy`), forward-filled over non-trading days."""
    if from_ccy == to_ccy:
        raise ValueError("no FX needed for identical currencies")
    symbol = fx_symbol(from_ccy, to_ccy)
    security = db.scalars(select(PfSecurity).where(PfSecurity.symbol == symbol)).first()
    if security is None:
        security = get_or_create_security(db, SecurityInfo(symbol=symbol, name=f"{from_ccy}/{to_ccy} exchange rate", exchange="CCY", currency=to_ccy, market="OTHER", quote_type="CURRENCY"))
    ensure_history(db, security, start, provider)
    frame = load_series(db, security)
    if frame.empty:
        raise DataGapError(f"No {from_ccy}/{to_ccy} exchange-rate history is available, so holdings in {from_ccy} cannot be converted to {to_ccy}.")
    return frame["close"].replace(0, np.nan).ffill()
