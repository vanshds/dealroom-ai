"""Persistent deal CRUD endpoints."""

from math import ceil

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.exceptions import ValidationFailedError
from app.schemas.deal import DealCreate, DealListResponse, DealRead, DealUpdate
from app.services import deal_service

router = APIRouter()


@router.post("", response_model=DealRead, status_code=201)
def create_deal(payload: DealCreate, db: Session = Depends(get_db)) -> DealRead:
    try:
        return deal_service.create_deal(db, payload)
    except ValueError as exc:
        raise ValidationFailedError(str(exc)) from exc


@router.get("", response_model=DealListResponse)
def list_deals(
    db: Session = Depends(get_db),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> DealListResponse:
    items, total = deal_service.list_deals(db, page=page, page_size=page_size)
    return DealListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=ceil(total / page_size) if total else 0,
    )


@router.get("/{deal_id}", response_model=DealRead)
def get_deal(deal_id: int, db: Session = Depends(get_db)) -> DealRead:
    return deal_service.get_deal(db, deal_id)


@router.patch("/{deal_id}", response_model=DealRead)
def update_deal(deal_id: int, payload: DealUpdate, db: Session = Depends(get_db)) -> DealRead:
    try:
        return deal_service.update_deal(db, deal_id, payload)
    except ValueError as exc:
        raise ValidationFailedError(str(exc)) from exc
