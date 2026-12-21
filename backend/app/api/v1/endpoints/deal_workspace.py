"""Deal Workspace endpoints: connects the persistent Deal (app.models.deal)
to the existing M4 (scenarios), M6 (documents), M7 (due diligence), and M8
(Deal Analyst/Memo/Management Call/IC Materials) engines.

Thin by design, same as every other endpoints module here: no financial
calculation, no LLM prompting, and no grounding logic lives in this file.
Every route either (a) persists/reads a row for an existing calculator's
input+output (scenarios), or (b) derives `company_id=deal.target_company_id`
plus an auto-filled `transaction_scenario`, calls the *unmodified* M7/M8
service, and optionally saves its response as a DealArtifact.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.exceptions import NotFoundError, ValidationFailedError
from app.models.deal import Deal
from app.schemas.deal_artifact import DealArtifactListResponse, DealArtifactRead
from app.schemas.deal_generation import DealScopedGenerationRequest
from app.schemas.deal_overview import DealOverview
from app.schemas.deal_scenario_record import (
    DealScenarioCreate,
    DealScenarioListResponse,
    DealScenarioRecordRead,
    DealScenarioUpdate,
)
from app.schemas.deal_analyst import DealAnalystRequest, DealAnalystResult
from app.schemas.deal_memo import DealMemoRequest, DealMemoResult
from app.schemas.deal_scenario import DealScenarioInputs
from app.schemas.due_diligence import DueDiligenceAnswer
from app.schemas.ic_material import ICMaterialRequest, ICMaterialResult
from app.schemas.management_call import ManagementCallRequest, ManagementCallResult
from app.schemas.risk import RiskExtractionResult
from app.services import deal_artifact_service, deal_scenario_record_service
from app.services.deal_analyst_service import generate_deal_analysis
from app.services.deal_memo_service import generate_deal_memo
from app.services.deal_overview_service import build_deal_overview
from app.services.deal_scenario_record_service import get_scenario as _get_scenario_record
from app.services.due_diligence_service import answer_question
from app.services.ic_material_service import generate_ic_materials
from app.services.deal_knowledge_service import build_deal_knowledge, intelligence_findings_for_deal, render_knowledge_facts
from app.services.management_call_service import generate_management_call_prep
from app.services.risk_extraction_service import extract_risks
from app.models.deal_scenario import DealScenario

router = APIRouter()


def _get_deal_or_404(db: Session, deal_id: int) -> Deal:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    return deal


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


@router.get("/{deal_id}/overview", response_model=DealOverview)
def get_overview(deal_id: int, db: Session = Depends(get_db)) -> DealOverview:
    return build_deal_overview(db, deal_id)


# ---------------------------------------------------------------------------
# Scenarios (M4.4 persistence)
# ---------------------------------------------------------------------------


@router.post("/{deal_id}/scenarios", response_model=DealScenarioRecordRead, status_code=201)
def create_scenario(deal_id: int, payload: DealScenarioCreate, db: Session = Depends(get_db)) -> DealScenario:
    return deal_scenario_record_service.create_scenario(db, deal_id, name=payload.name, inputs=payload.inputs)


@router.get("/{deal_id}/scenarios", response_model=DealScenarioListResponse)
def list_scenarios(deal_id: int, db: Session = Depends(get_db)) -> DealScenarioListResponse:
    items = deal_scenario_record_service.list_scenarios(db, deal_id)
    return DealScenarioListResponse(items=items, total=len(items))


@router.get("/{deal_id}/scenarios/{scenario_id}", response_model=DealScenarioRecordRead)
def get_scenario(deal_id: int, scenario_id: int, db: Session = Depends(get_db)) -> DealScenario:
    return _get_scenario_record(db, deal_id, scenario_id)


@router.patch("/{deal_id}/scenarios/{scenario_id}", response_model=DealScenarioRecordRead)
def update_scenario(
    deal_id: int, scenario_id: int, payload: DealScenarioUpdate, db: Session = Depends(get_db)
) -> DealScenario:
    return deal_scenario_record_service.recalculate_scenario(
        db, deal_id, scenario_id, name=payload.name, inputs=payload.inputs
    )


@router.delete("/{deal_id}/scenarios/{scenario_id}", status_code=204, response_model=None)
def delete_scenario(deal_id: int, scenario_id: int, db: Session = Depends(get_db)) -> None:
    deal_scenario_record_service.delete_scenario(db, deal_id, scenario_id)


# ---------------------------------------------------------------------------
# Generation + save helpers for M7/M8 (all operate on deal.target_company_id)
# ---------------------------------------------------------------------------


def _resolve_transaction_scenario(db: Session, deal: Deal, payload: DealScopedGenerationRequest):
    if payload.transaction_scenario is not None:
        return payload.transaction_scenario
    latest = db.query(DealScenario).filter(DealScenario.deal_id == deal.id).order_by(
        DealScenario.updated_at.desc(), DealScenario.id.desc()
    ).first()
    if latest is None:
        return None
    stored_inputs = DealScenarioInputs.model_validate(latest.inputs)
    # Same auto-resolution as saving a scenario (e.g. acquirer_share_price
    # from the buyer's latest market snapshot) - `latest.inputs` only ever
    # stores what the user actually typed, so it must be resolved again here
    # rather than assumed already-filled.
    resolved_inputs, _resolved_fields = deal_scenario_record_service._resolve_missing_inputs(db, stored_inputs)
    return resolved_inputs


@router.post("/{deal_id}/dd/risks", response_model=RiskExtractionResult)
def generate_risk_extraction(
    deal_id: int, payload: DealScopedGenerationRequest, db: Session = Depends(get_db)
) -> RiskExtractionResult:
    deal = _get_deal_or_404(db, deal_id)
    result = extract_risks(
        db,
        company_id=deal.target_company_id,
        document_type=payload.document_type,
        document_id=payload.document_id,
        top_k=payload.top_k,
    )
    deal_artifact_service.save_artifact(
        db, deal_id, "risk_extraction", result, model_name=result.model_name, grounding_status=result.grounding_status
    )
    return result


@router.get("/{deal_id}/dd/risks", response_model=DealArtifactRead | None)
def get_saved_risk_extraction(deal_id: int, db: Session = Depends(get_db)):
    return deal_artifact_service.get_latest_artifact(db, deal_id, "risk_extraction")


@router.post("/{deal_id}/dd/ask", response_model=DueDiligenceAnswer)
def ask_due_diligence(
    deal_id: int, payload: DealScopedGenerationRequest, db: Session = Depends(get_db)
) -> DueDiligenceAnswer:
    deal = _get_deal_or_404(db, deal_id)
    if not payload.dd_question:
        raise ValidationFailedError("dd_question is required.")
    return answer_question(
        db,
        company_id=deal.target_company_id,
        question=payload.dd_question,
        document_type=payload.document_type,
        document_id=payload.document_id,
        top_k=payload.top_k,
    )


@router.post("/{deal_id}/deal-analyst", response_model=DealAnalystResult)
def generate_deal_analyst(
    deal_id: int, payload: DealScopedGenerationRequest, db: Session = Depends(get_db)
) -> DealAnalystResult:
    deal = _get_deal_or_404(db, deal_id)
    request = DealAnalystRequest(
        company_id=deal.target_company_id,
        **{**payload.model_dump(exclude={"transaction_scenario"}), "transaction_scenario": _resolve_transaction_scenario(db, deal, payload)},
    )
    result = generate_deal_analysis(
        db, company_id=request.company_id, peer_filters=request.peer_filters,
        dcf_assumptions=request.dcf_assumptions, transaction_scenario=request.transaction_scenario,
        synergy_items=request.synergy_items, synergy_projection_years=request.synergy_projection_years,
        dd_question=request.dd_question, document_type=request.document_type, document_id=request.document_id,
        top_k=request.top_k, intelligence_facts=render_knowledge_facts(build_deal_knowledge(db, deal_id)),
    )
    result.intelligence_findings = intelligence_findings_for_deal(db, deal_id)
    deal_artifact_service.save_artifact(
        db, deal_id, "deal_analyst", result, model_name=result.model_name, grounding_status=result.grounding_status
    )
    return result


@router.get("/{deal_id}/deal-analyst", response_model=DealArtifactRead | None)
def get_saved_deal_analyst(deal_id: int, db: Session = Depends(get_db)):
    return deal_artifact_service.get_latest_artifact(db, deal_id, "deal_analyst")


@router.post("/{deal_id}/memo", response_model=DealMemoResult)
def generate_memo(deal_id: int, payload: DealScopedGenerationRequest, db: Session = Depends(get_db)) -> DealMemoResult:
    deal = _get_deal_or_404(db, deal_id)
    request = DealMemoRequest(
        company_id=deal.target_company_id,
        **{**payload.model_dump(exclude={"transaction_scenario"}), "transaction_scenario": _resolve_transaction_scenario(db, deal, payload)},
    )
    result = generate_deal_memo(db, request=request, intelligence_facts=render_knowledge_facts(build_deal_knowledge(db, deal_id)))
    result.intelligence_findings = intelligence_findings_for_deal(db, deal_id)
    deal_artifact_service.save_artifact(
        db, deal_id, "deal_memo", result, model_name=result.model_name, grounding_status=result.grounding_status
    )
    return result


@router.get("/{deal_id}/memo", response_model=DealArtifactRead | None)
def get_saved_memo(deal_id: int, db: Session = Depends(get_db)):
    return deal_artifact_service.get_latest_artifact(db, deal_id, "deal_memo")


@router.post("/{deal_id}/management-call", response_model=ManagementCallResult)
def generate_management_call(
    deal_id: int, payload: DealScopedGenerationRequest, db: Session = Depends(get_db)
) -> ManagementCallResult:
    deal = _get_deal_or_404(db, deal_id)
    request = ManagementCallRequest(
        company_id=deal.target_company_id,
        **{**payload.model_dump(exclude={"transaction_scenario"}), "transaction_scenario": _resolve_transaction_scenario(db, deal, payload)},
    )
    result = generate_management_call_prep(db, request=request)
    deal_artifact_service.save_artifact(
        db, deal_id, "management_call", result, model_name=result.model_name, grounding_status=result.grounding_status
    )
    return result


@router.get("/{deal_id}/management-call", response_model=DealArtifactRead | None)
def get_saved_management_call(deal_id: int, db: Session = Depends(get_db)):
    return deal_artifact_service.get_latest_artifact(db, deal_id, "management_call")


@router.post("/{deal_id}/ic-materials", response_model=ICMaterialResult)
def generate_ic_materials_endpoint(
    deal_id: int, payload: DealScopedGenerationRequest, db: Session = Depends(get_db)
) -> ICMaterialResult:
    deal = _get_deal_or_404(db, deal_id)
    request = ICMaterialRequest(
        company_id=deal.target_company_id,
        **{**payload.model_dump(exclude={"transaction_scenario"}), "transaction_scenario": _resolve_transaction_scenario(db, deal, payload)},
    )
    result = generate_ic_materials(db, request=request, intelligence_facts=render_knowledge_facts(build_deal_knowledge(db, deal_id)))
    result.intelligence_findings = intelligence_findings_for_deal(db, deal_id)
    deal_artifact_service.save_artifact(
        db, deal_id, "ic_materials", result, model_name=result.model_name, grounding_status=result.grounding_status
    )
    return result


@router.get("/{deal_id}/ic-materials", response_model=DealArtifactRead | None)
def get_saved_ic_materials(deal_id: int, db: Session = Depends(get_db)):
    return deal_artifact_service.get_latest_artifact(db, deal_id, "ic_materials")


@router.get("/{deal_id}/artifacts/{artifact_type}/history", response_model=DealArtifactListResponse)
def get_artifact_history(deal_id: int, artifact_type: str, db: Session = Depends(get_db)) -> DealArtifactListResponse:
    items = deal_artifact_service.list_artifact_history(db, deal_id, artifact_type)
    return DealArtifactListResponse(items=items, total=len(items))
