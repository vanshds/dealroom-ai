"""On-demand market-snapshot backfill from Finnhub.

Separate from app.services.market_data_service (the FMP ingestion
pipeline) by design: this is never run in bulk across the company
universe, only for one company at a time, on request - e.g. a deal's
target company that FMP's already-ingested universe doesn't cover. FMP
remains untouched and unaffected by this module.

Same "DealRoom calculates valuation metrics itself" principle as the FMP
adapter: market_cap is computed here from raw price x shares, never copied
from Finnhub's own `marketCapitalization` field.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.integrations.finnhub.client import FinnhubClient, FinnhubError
from app.models.company import Company
from app.models.market_data import MarketSnapshot, Security


def backfill_market_snapshot(db: Session, company_id: int, *, symbol: str | None = None) -> dict:
    company = db.get(Company, company_id)
    if company is None:
        return {"status": "error", "reason": f"Company {company_id} not found."}

    effective_symbol = symbol or company.ticker
    if not effective_symbol:
        return {"status": "skipped", "reason": "No ticker available for this company."}

    try:
        client = FinnhubClient()
        try:
            quote = client.get_quote(effective_symbol)
            profile = client.get_company_profile(effective_symbol)
        finally:
            session = getattr(client, "session", None)
            if session is not None:
                session.close()
    except FinnhubError as exc:
        return {"status": "provider_error", "reason": str(exc)}
    except ValueError as exc:
        # FINNHUB_API_KEY not configured.
        return {"status": "not_configured", "reason": str(exc)}

    price = quote.get("c")
    shares_millions = profile.get("shareOutstanding")
    if not price or not shares_millions:
        return {
            "status": "error",
            "reason": f"Finnhub returned no usable quote/shares data for '{effective_symbol}'.",
        }

    share_price = Decimal(str(price))
    shares_outstanding = Decimal(str(shares_millions)) * Decimal(1_000_000)
    market_cap = share_price * shares_outstanding

    # Cross-check against the provider's own market cap. A large disagreement
    # means a share-class/unit mismatch (e.g. Berkshire: the profile reports
    # Class A shares while the quote is the Class B price). A wrong cap would
    # silently corrupt every multiple and comp, so in that case derive shares
    # from the provider cap and flag the row instead of storing price x wrong-shares.
    quality_status = None
    provider_cap_millions = profile.get("marketCapitalization")
    if provider_cap_millions:
        provider_cap = Decimal(str(provider_cap_millions)) * Decimal(1_000_000)
        if provider_cap > 0 and abs(market_cap - provider_cap) / provider_cap > Decimal("0.20"):
            shares_outstanding = provider_cap / share_price
            market_cap = share_price * shares_outstanding
            quality_status = "shares_derived_from_provider_market_cap"

    as_of_date = (
        datetime.datetime.fromtimestamp(quote["t"], tz=datetime.timezone.utc).date()
        if quote.get("t")
        else datetime.date.today()
    )

    security = db.query(Security).filter(Security.company_id == company_id).first()
    if security is None:
        security = Security(
            company_id=company_id,
            security_id=f"finnhub_{effective_symbol}",
            ticker=effective_symbol,
            provider_symbol=effective_symbol,
            mapping_confidence="medium",
            mapping_source="Finnhub profile2",
        )
        db.add(security)
        db.flush()

    existing = (
        db.query(MarketSnapshot)
        .filter(MarketSnapshot.security_id == security.id, MarketSnapshot.as_of_date == as_of_date)
        .first()
    )
    if existing is not None:
        return {"status": "skipped", "reason": "A snapshot already exists for this date.", "snapshot_id": existing.id}

    snapshot = MarketSnapshot(
        company_id=company_id,
        security_id=security.id,
        as_of_date=as_of_date,
        share_price=share_price,
        shares_outstanding=shares_outstanding,
        market_cap=market_cap,
        source_provider="Finnhub",
        quality_status=quality_status,
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)

    return {
        "status": "success",
        "snapshot_id": snapshot.id,
        "share_price": str(share_price),
        "shares_outstanding": str(shares_outstanding),
        "market_cap": str(market_cap),
        "as_of_date": as_of_date.isoformat(),
    }
