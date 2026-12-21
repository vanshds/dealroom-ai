"""Business logic for persistent deal entities."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.company import Company
from app.models.deal import Deal
from app.schemas.deal import DealCreate, DealUpdate


def _validate_company_pair(db: Session, buyer_company_id: int, target_company_id: int) -> None:
    if buyer_company_id <= 0 or target_company_id <= 0:
        raise ValueError("Buyer and target company IDs must be positive integers.")
    if buyer_company_id == target_company_id:
        raise ValueError("A deal must have different buyer and target companies.")

    buyer = db.get(Company, buyer_company_id)
    if buyer is None:
        raise NotFoundError(f"Buyer company {buyer_company_id} not found.")

    target = db.get(Company, target_company_id)
    if target is None:
        raise NotFoundError(f"Target company {target_company_id} not found.")


def create_deal(db: Session, payload: DealCreate) -> Deal:
    _validate_company_pair(db, payload.buyer_company_id, payload.target_company_id)
    deal = Deal(**payload.model_dump())
    db.add(deal)
    db.commit()
    db.refresh(deal)
    return deal


def get_deal(db: Session, deal_id: int) -> Deal:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    return deal


def list_deals(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Deal], int]:
    stmt = select(Deal)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.order_by(Deal.updated_at.desc(), Deal.id.desc()).offset((page - 1) * page_size).limit(page_size)
    items = list(db.scalars(stmt).all())
    return items, total


def update_deal(db: Session, deal_id: int, payload: DealUpdate) -> Deal:
    deal = get_deal(db, deal_id)
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return deal

    if "buyer_company_id" in updates or "target_company_id" in updates:
        buyer_company_id = updates.get("buyer_company_id", deal.buyer_company_id)
        target_company_id = updates.get("target_company_id", deal.target_company_id)
        _validate_company_pair(db, buyer_company_id, target_company_id)

    for key, value in updates.items():
        setattr(deal, key, value)

    db.commit()
    db.refresh(deal)
    return deal
