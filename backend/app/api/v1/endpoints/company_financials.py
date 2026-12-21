"""Financial data, analysis, and comparable-companies endpoints for a
company (M9.5, M9.6, M9.7). Mounted at the same `/companies` prefix as
app.api.v1.endpoints.companies - kept in a separate file so that
already-tested module is never touched. Thin by design: shapes HTTP
request/response around app.services.financial_statements_service /
financial_analysis_service / comparable_companies_service."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.comparable_companies import ComparableCompaniesResult, PeerFilters
from app.schemas.financial_analysis import CompanyFinancialMetrics
from app.schemas.financial_statements import CompanyFinancialsResponse
from app.services import company_service
from app.services.comparable_companies_service import build_comparable_companies_analysis
from app.services.financial_analysis_service import compute_company_metrics
from app.services.financial_statements_service import get_company_financials

router = APIRouter()


@router.get("/{company_id}/financials", response_model=CompanyFinancialsResponse)
def get_financials(
    company_id: int,
    period_type: str | None = Query(default=None, pattern="^(annual|quarterly)$"),
    db: Session = Depends(get_db),
) -> CompanyFinancialsResponse:
    company_service.get_company(db, company_id)  # 404s if the company doesn't exist
    return get_company_financials(db, company_id, period_type=period_type)


@router.get("/{company_id}/analysis", response_model=CompanyFinancialMetrics)
def get_analysis(company_id: int, db: Session = Depends(get_db)) -> CompanyFinancialMetrics:
    company_service.get_company(db, company_id)
    return compute_company_metrics(db, company_id)


@router.post("/{company_id}/comps", response_model=ComparableCompaniesResult)
def get_comps(
    company_id: int, filters: PeerFilters | None = None, db: Session = Depends(get_db)
) -> ComparableCompaniesResult:
    company_service.get_company(db, company_id)
    return build_comparable_companies_analysis(db, company_id, filters)
