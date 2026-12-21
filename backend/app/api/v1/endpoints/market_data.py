"""Market Data API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.models.company import Company
from app.models.market_data import (
    CorporateAction,
    MarketPrice,
    MarketSnapshot,
    Security,
    SharesOutstandingHistory,
)
from app.schemas.market_data import (
    CorporateActionRead,
    MarketPriceRead,
    MarketSnapshotRead,
    SecurityRead,
    SharesOutstandingHistoryRead,
)
from app.services import finnhub_backfill_service, market_data_service

router = APIRouter()

@router.post("/{company_id}/market-data/ingest")
def ingest_market_data(company_id: int, db: Session = Depends(get_db)) -> dict:
    company = db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")

    result = market_data_service.ingest_company_market_data(db, company_id)
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("reason"))

    return result


@router.post("/{company_id}/market-snapshot/backfill")
def backfill_market_snapshot(company_id: int, db: Session = Depends(get_db)) -> dict:
    """On-demand snapshot fetch from Finnhub for one company FMP hasn't
    covered - never bulk, never part of the FMP pipeline (see
    app.services.finnhub_backfill_service)."""
    company = db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")

    result = finnhub_backfill_service.backfill_market_snapshot(db, company_id)
    if result.get("status") in ("error", "provider_error", "not_configured"):
        raise HTTPException(status_code=502, detail=result.get("reason"))

    return result

@router.get("/{company_id}/securities", response_model=list[SecurityRead])
def get_securities(company_id: int, db: Session = Depends(get_db)):
    return db.query(Security).filter(Security.company_id == company_id).all()

@router.get("/{company_id}/market-prices", response_model=list[MarketPriceRead])
def get_market_prices(company_id: int, db: Session = Depends(get_db)):
    return db.query(MarketPrice).filter(MarketPrice.company_id == company_id).order_by(MarketPrice.price_date.desc()).all()

@router.get("/{company_id}/shares-history", response_model=list[SharesOutstandingHistoryRead])
def get_shares_history(company_id: int, db: Session = Depends(get_db)):
    return db.query(SharesOutstandingHistory).filter(SharesOutstandingHistory.company_id == company_id).order_by(SharesOutstandingHistory.as_of_date.desc()).all()

@router.get("/{company_id}/corporate-actions", response_model=list[CorporateActionRead])
def get_corporate_actions(company_id: int, db: Session = Depends(get_db)):
    # Join with Security to filter by company_id
    actions = db.query(CorporateAction).join(Security).filter(Security.company_id == company_id).order_by(CorporateAction.ex_date.desc()).all()
    return actions

@router.get("/{company_id}/market-snapshot", response_model=MarketSnapshotRead | None)
def get_market_snapshot(company_id: int, db: Session = Depends(get_db)):
    # A company existing with no market data ingested yet is a normal,
    # explicit "unavailable" state (200 + null) - not an error. A 404 is
    # reserved for the company itself not existing, matching every other
    # endpoint's convention in this project (see company_financials.py).
    company = db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    snapshot = market_data_service.get_latest_market_snapshot(db, company_id)
    if snapshot is None:
        return None
    result = MarketSnapshotRead.model_validate(snapshot)
    if result.net_debt is None or result.enterprise_value is None:
        # Finnhub snapshots carry only price/shares/market cap. Fill net debt
        # and EV from the latest SEC balance sheet with the same formula the
        # analysis engine uses (EV = market cap + net debt + preferred +
        # minority interest, optional items defaulting to 0 when untagged).
        from app.services.financial_data_access import latest_annual_values

        _, values = latest_annual_values(db, company_id)
        debt, cash = values.get("total_debt"), values.get("cash_and_equivalents")
        if debt is not None and cash is not None and result.market_cap is not None:
            net_debt = debt - cash
            if result.net_debt is None:
                result.net_debt = net_debt
            if result.enterprise_value is None:
                result.enterprise_value = (
                    result.market_cap + net_debt + values.get("preferred_stock", 0) + values.get("minority_interest", 0)
                )
    return result
