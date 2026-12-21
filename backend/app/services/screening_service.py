"""Deterministic company screening logic."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.company import Company
from app.schemas.screening import ScreeningCriteria
from app.services.company_service import apply_company_filters


def screen_companies(
    db: Session,
    criteria: ScreeningCriteria,
    *,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Company], int]:
    """Return companies matching every supplied criterion, with pagination."""
    stmt = select(Company)

    stmt = apply_company_filters(
        stmt,
        legal_name=criteria.legal_name,
        ticker=criteria.ticker,
        country=criteria.country,
        sector=criteria.sector,
        industry=criteria.industry,
        is_public=criteria.is_public,
    )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.order_by(Company.id).offset((page - 1) * page_size).limit(page_size)
    items = list(db.scalars(stmt).all())

    return items, total
