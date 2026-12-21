"""Company API endpoints.

Thin by design: request/response shaping and HTTP status codes only.
Business logic and querying live in app.services.company_service.
"""

from math import ceil

from fastapi import APIRouter, Depends, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.exceptions import ConflictError
from app.models.company import Company
from app.schemas.company import CompanyCreate, CompanyListResponse, CompanyRead, CompanyUniverseStats
from app.schemas.screening import ScreeningRequest, ScreeningResponse
from app.services import company_service, screening_service

router = APIRouter()


@router.post("", response_model=CompanyRead, status_code=201)
def create_company(payload: CompanyCreate, db: Session = Depends(get_db)) -> Company:
    try:
        return company_service.create_company(db, payload)
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "A company with this ticker and exchange already exists."
        ) from exc


@router.post("/screen", response_model=ScreeningResponse)
def screen_companies(payload: ScreeningRequest, db: Session = Depends(get_db)) -> ScreeningResponse:
    items, total = screening_service.screen_companies(
        db,
        payload.criteria,
        page=payload.page,
        page_size=payload.page_size,
    )
    return ScreeningResponse(
        items=items,
        total=total,
        page=payload.page,
        page_size=payload.page_size,
        pages=ceil(total / payload.page_size) if total else 0,
        criteria=payload.criteria,
    )


@router.get("/universe-stats", response_model=CompanyUniverseStats)
def get_universe_stats(db: Session = Depends(get_db)) -> dict:
    """Dashboard aggregates. Must be registered before /{company_id} -
    otherwise FastAPI would try to parse "universe-stats" as a company_id."""
    return company_service.get_universe_stats(db)


@router.get("/{company_id}", response_model=CompanyRead)
def get_company(company_id: int, db: Session = Depends(get_db)) -> Company:
    return company_service.get_company(db, company_id)


@router.get("", response_model=CompanyListResponse)
def list_companies(
    db: Session = Depends(get_db),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, min_length=1, description="Free-text search: legal name OR ticker, partial, case-insensitive"),
    legal_name: str | None = Query(default=None, description="Case-insensitive partial match"),
    ticker: str | None = Query(default=None, description="Case-insensitive exact match"),
    country: str | None = Query(default=None, description="ISO 3166-1 alpha-2, case-insensitive exact match"),
    sector: str | None = Query(default=None, description="Case-insensitive exact match"),
    industry: str | None = Query(default=None, description="Case-insensitive exact match"),
    is_public: bool | None = Query(default=None),
) -> CompanyListResponse:
    items, total = company_service.search_companies(
        db,
        q=q,
        legal_name=legal_name,
        ticker=ticker,
        country=country,
        sector=sector,
        industry=industry,
        is_public=is_public,
        page=page,
        page_size=page_size,
    )
    return CompanyListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=ceil(total / page_size) if total else 0,
    )
