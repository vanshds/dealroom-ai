"""Market Data Service. Ingests and provides market data."""

import logging
from sqlalchemy.orm import Session
from app.integrations.fmp.adapter import FMPAdapter
from app.models.company import Company
from app.models.market_data import (
    CorporateAction,
    MarketDataProvenance,
    MarketPrice,
    MarketSnapshot,
    Security,
    SharesOutstandingHistory,
)
from app.core.config import get_settings

logger = logging.getLogger(__name__)

def ingest_company_market_data(db: Session, company_id: int, adapter: FMPAdapter | None = None) -> dict:
    adapter = adapter or FMPAdapter()
    
    company = db.get(Company, company_id)
    if not company or not company.ticker:
        return {"status": "skipped", "reason": "No ticker available"}
        
    symbol = company.ticker
    
    # 1. Security
    sec_create = adapter.fetch_security_identity(company_id, symbol)
    if not sec_create:
        return {"status": "error", "reason": f"FMP Profile not found for {symbol}"}
        
    security = db.query(Security).filter(Security.company_id == company_id, Security.provider_symbol == symbol).first()
    if not security:
        security = Security(**sec_create.model_dump())
        db.add(security)
        db.flush()
        
    # 2. Market Prices
    prices = adapter.fetch_historical_prices(company_id, security.id, symbol, years=get_settings().market_data_history_years)
    existing_prices = {
        (p.price_date, p.provider_name) 
        for p in db.query(MarketPrice.price_date, MarketPrice.provider_name)
        .filter(MarketPrice.security_id == security.id).all()
    }
    
    new_prices = []
    for p in prices:
        if (p.price_date, p.provider_name) not in existing_prices:
            new_prices.append(MarketPrice(**p.model_dump()))
            existing_prices.add((p.price_date, p.provider_name))
            
    if new_prices:
        db.bulk_save_objects(new_prices)
        
    # 3. Shares History
    shares = adapter.fetch_shares_history(company_id, security.id, symbol)
    existing_shares = {
        s.as_of_date for s in db.query(SharesOutstandingHistory.as_of_date).filter(SharesOutstandingHistory.security_id == security.id).all()
    }
    new_shares = []
    for s in shares:
        if s.as_of_date not in existing_shares:
            new_shares.append(SharesOutstandingHistory(**s.model_dump()))
            existing_shares.add(s.as_of_date)
            
    if new_shares:
        db.bulk_save_objects(new_shares)

    # 4. Market Snapshots - one per fiscal period end reported by FMP's
    # enterprise-values endpoint (see FMPAdapter.fetch_market_snapshots).
    # market_cap/net_debt/enterprise_value are computed by the adapter from
    # raw share price/shares/debt/cash inputs, never copied from FMP's own
    # precomputed ratio fields.
    existing_snapshots = {
        s.as_of_date for s in db.query(MarketSnapshot.as_of_date).filter(MarketSnapshot.security_id == security.id).all()
    }

    snapshots = adapter.fetch_market_snapshots(company_id, security.id, symbol)
    new_snapshots = []
    for s in snapshots:
        if s.as_of_date not in existing_snapshots:
            new_snapshots.append(MarketSnapshot(**s.model_dump()))
            existing_snapshots.add(s.as_of_date)

    if new_snapshots:
        db.bulk_save_objects(new_snapshots)
        
    # 4. Corporate Actions
    actions = adapter.fetch_corporate_actions(security.id, symbol)
    existing_actions = {
        (a.action_type, a.ex_date) for a in db.query(CorporateAction.action_type, CorporateAction.ex_date)
        .filter(CorporateAction.security_id == security.id).all()
    }
    
    new_actions = []
    for a in actions:
        if (a.action_type, a.ex_date) not in existing_actions:
            new_actions.append(CorporateAction(**a.model_dump()))
            existing_actions.add((a.action_type, a.ex_date))
            
    if new_actions:
        db.bulk_save_objects(new_actions)
        
    db.commit()
    
    return {
        "status": "success",
        "company_id": company_id,
        "symbol": symbol,
        "prices_inserted": len(new_prices),
        "snapshots_inserted": len(new_snapshots),
        "actions_inserted": len(new_actions)
    }

def get_latest_market_snapshot(db: Session, company_id: int) -> MarketSnapshot | None:
    return db.query(MarketSnapshot).filter(
        MarketSnapshot.company_id == company_id,
        MarketSnapshot.market_cap.isnot(None)
    ).order_by(MarketSnapshot.as_of_date.desc()).first()

def get_latest_share_price(db: Session, company_id: int) -> MarketPrice | None:
    return db.query(MarketPrice).filter(
        MarketPrice.company_id == company_id,
        MarketPrice.close_price.isnot(None)
    ).order_by(MarketPrice.price_date.desc()).first()
