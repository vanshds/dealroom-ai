"""DCF and valuation workbench endpoints (M9.8). Thin by design: shapes
HTTP request/response around app.services.dcf_service /
valuation_workbench_service."""

from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.comparable_companies import PeerFilters
from app.schemas.dcf import DCFAssumptions, DCFResult
from app.schemas.valuation_workbench import ValuationSummary
from app.services import company_service
from app.services.dcf_service import run_dcf
from app.services.valuation_workbench_service import build_valuation_workbench

router = APIRouter()


class DCFRequest(BaseModel):
    company_id: int
    assumptions: DCFAssumptions


@router.post("/dcf", response_model=DCFResult)
def dcf(payload: DCFRequest, db: Session = Depends(get_db)) -> DCFResult:
    company_service.get_company(db, payload.company_id)
    return run_dcf(db, payload.company_id, payload.assumptions)


class ValuationWorkbenchRequest(BaseModel):
    company_id: int
    dcf_assumptions: DCFAssumptions
    peer_filters: PeerFilters | None = None
    sensitivity_wacc_values: list[Decimal] | None = None
    sensitivity_terminal_growth_values: list[Decimal] | None = None


@router.post("/workbench", response_model=ValuationSummary)
def workbench(payload: ValuationWorkbenchRequest, db: Session = Depends(get_db)) -> ValuationSummary:
    company_service.get_company(db, payload.company_id)
    return build_valuation_workbench(
        db, payload.company_id, payload.dcf_assumptions, payload.peer_filters,
        payload.sensitivity_wacc_values, payload.sensitivity_terminal_growth_values,
    )
