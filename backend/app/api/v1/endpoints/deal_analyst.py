"""AI Deal Analyst API endpoints (M8.6).

Thin by design: shapes HTTP request/response around
app.services.deal_analyst_service / deal_memo_service /
management_call_service / ic_material_service - no business logic here.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.deal_analyst import DealAnalystRequest, DealAnalystResult
from app.schemas.deal_memo import DealMemoRequest, DealMemoResult
from app.schemas.ic_material import ICMaterialRequest, ICMaterialResult
from app.schemas.management_call import ManagementCallRequest, ManagementCallResult
from app.services.deal_analyst_service import generate_deal_analysis
from app.services.deal_memo_service import generate_deal_memo
from app.services.ic_material_service import generate_ic_materials
from app.services.management_call_service import generate_management_call_prep

router = APIRouter()


@router.post("/analyze", response_model=DealAnalystResult)
def analyze(payload: DealAnalystRequest, db: Session = Depends(get_db)) -> DealAnalystResult:
    return generate_deal_analysis(
        db, company_id=payload.company_id, peer_filters=payload.peer_filters,
        dcf_assumptions=payload.dcf_assumptions, transaction_scenario=payload.transaction_scenario,
        synergy_items=payload.synergy_items, synergy_projection_years=payload.synergy_projection_years,
        dd_question=payload.dd_question, document_type=payload.document_type, document_id=payload.document_id,
        top_k=payload.top_k,
    )


@router.post("/memo", response_model=DealMemoResult)
def memo(payload: DealMemoRequest, db: Session = Depends(get_db)) -> DealMemoResult:
    return generate_deal_memo(db, request=payload)


@router.post("/management-call", response_model=ManagementCallResult)
def management_call(payload: ManagementCallRequest, db: Session = Depends(get_db)) -> ManagementCallResult:
    return generate_management_call_prep(db, request=payload)


@router.post("/ic-materials", response_model=ICMaterialResult)
def ic_materials(payload: ICMaterialRequest, db: Session = Depends(get_db)) -> ICMaterialResult:
    return generate_ic_materials(db, request=payload)
