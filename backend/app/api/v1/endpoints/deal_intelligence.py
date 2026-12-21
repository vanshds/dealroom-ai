"""Deal intelligence endpoints (investigator, deal truth, management
meetings, stress, memory, knowledge). Thin: every route delegates to a
service; no calculation, prompting or grounding logic lives here. All routes
are scoped to /deals/{deal_id} and every service re-checks that the record
belongs to that deal (404 otherwise)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.models.deal import Deal
from app.models.deal_intelligence import Claim, InvestigationFinding
from app.schemas.deal_memory import (
    MemoryCaptureRequest,
    MemoryCaptureResult,
    MemoryEntryRead,
    OutcomeCreate,
    OutcomeRead,
    SimilarDealsResponse,
)
from app.schemas.deal_stress import ApplyScenarioRequest, StressRunRead, StressRunRequest, WhatIfRequest, WhatIfResult
from app.schemas.deal_truth import ClaimRead, DealTruthDashboard, DealTruthRunRequest
from app.schemas.investigation import (
    FindingRead,
    FindingStatusUpdate,
    InvestigationConfig,
    InvestigationDetail,
    InvestigationRead,
)
from app.schemas.management_meeting import (
    MeetingAction,
    MeetingActionResult,
    MeetingDetail,
    MeetingRead,
    OpenRequestRead,
    OpenRequestUpdate,
    SpeakerRename,
    TranscriptSubmit,
)
from app.services import (
    ai_investigator_service,
    deal_memory_service,
    deal_stress_service,
    deal_truth_service,
    management_intelligence_service,
)
from app.services.deal_knowledge_service import build_deal_knowledge

router = APIRouter()


def _deal_or_404(db: Session, deal_id: int) -> Deal:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    return deal


# --- Autonomous DD Investigator ---------------------------------------------------------


@router.post("/{deal_id}/investigations", response_model=InvestigationDetail, status_code=201)
def run_investigation(deal_id: int, config: InvestigationConfig | None = None, db: Session = Depends(get_db)) -> InvestigationDetail:
    _deal_or_404(db, deal_id)
    return ai_investigator_service.run_investigation(db, deal_id, config)


@router.get("/{deal_id}/investigations", response_model=list[InvestigationRead])
def list_investigations(deal_id: int, db: Session = Depends(get_db)):
    _deal_or_404(db, deal_id)
    return ai_investigator_service.list_investigations(db, deal_id)


@router.get("/{deal_id}/investigations/{investigation_id}", response_model=InvestigationDetail)
def get_investigation(deal_id: int, investigation_id: int, db: Session = Depends(get_db)) -> InvestigationDetail:
    return ai_investigator_service.get_investigation(db, deal_id, investigation_id)


@router.get("/{deal_id}/findings", response_model=list[FindingRead])
def list_findings(deal_id: int, db: Session = Depends(get_db)):
    _deal_or_404(db, deal_id)
    return ai_investigator_service.latest_findings(db, deal_id)


@router.patch("/{deal_id}/findings/{finding_id}", response_model=FindingRead)
def update_finding_status(deal_id: int, finding_id: int, payload: FindingStatusUpdate, db: Session = Depends(get_db)):
    finding = db.get(InvestigationFinding, finding_id)
    if finding is None or finding.deal_id != deal_id:
        raise NotFoundError(f"Finding {finding_id} not found for deal {deal_id}.")
    finding.status = payload.status
    db.commit()
    db.refresh(finding)
    return finding


# --- Deal Truth ---------------------------------------------------------------------------


@router.post("/{deal_id}/truth/run", response_model=DealTruthDashboard)
def run_truth(deal_id: int, payload: DealTruthRunRequest | None = None, db: Session = Depends(get_db)) -> DealTruthDashboard:
    payload = payload or DealTruthRunRequest()
    return deal_truth_service.run_deal_truth(db, deal_id, use_llm=payload.use_llm, max_llm_chunks=payload.max_llm_chunks)


@router.get("/{deal_id}/truth", response_model=DealTruthDashboard)
def get_truth(deal_id: int, db: Session = Depends(get_db)) -> DealTruthDashboard:
    return deal_truth_service.get_deal_truth(db, deal_id)


@router.get("/{deal_id}/truth/claims", response_model=list[ClaimRead])
def list_claims(deal_id: int, status: str | None = None, metric: str | None = None, db: Session = Depends(get_db)):
    _deal_or_404(db, deal_id)
    stmt = select(Claim).where(Claim.deal_id == deal_id, Claim.in_deal_truth.is_(True))
    if status:
        stmt = stmt.where(Claim.status == status)
    if metric:
        stmt = stmt.where(Claim.metric == metric)
    return list(db.scalars(stmt.order_by(Claim.metric, Claim.id)).all())


# --- Management meetings --------------------------------------------------------------------


@router.post("/{deal_id}/meetings/audio", response_model=MeetingDetail, status_code=201)
async def upload_meeting_audio(
    deal_id: int,
    file: UploadFile = File(...),
    title: str = Form(...),
    use_llm: bool = Form(True),
    db: Session = Depends(get_db),
) -> MeetingDetail:
    settings = get_settings()
    audio = await file.read()
    return management_intelligence_service.create_meeting_from_audio(
        db, deal_id, title=title, filename=file.filename or "audio", audio=audio, mime_type=file.content_type,
        use_llm=use_llm, max_bytes=settings.speech_max_file_bytes,
    )


@router.post("/{deal_id}/meetings/transcript", response_model=MeetingDetail, status_code=201)
def submit_meeting_transcript(deal_id: int, payload: TranscriptSubmit, db: Session = Depends(get_db)) -> MeetingDetail:
    return management_intelligence_service.create_meeting_from_transcript(
        db, deal_id, title=payload.title, transcript_text=payload.transcript_text, use_llm=payload.use_llm
    )


@router.get("/{deal_id}/meetings", response_model=list[MeetingRead])
def list_meetings(deal_id: int, db: Session = Depends(get_db)):
    return management_intelligence_service.list_meetings(db, deal_id)


@router.get("/{deal_id}/meetings/{meeting_id}", response_model=MeetingDetail)
def get_meeting(deal_id: int, meeting_id: int, db: Session = Depends(get_db)) -> MeetingDetail:
    return management_intelligence_service.get_meeting(db, deal_id, meeting_id)


@router.patch("/{deal_id}/meetings/{meeting_id}/speakers", response_model=MeetingDetail)
def rename_speakers(deal_id: int, meeting_id: int, payload: SpeakerRename, db: Session = Depends(get_db)) -> MeetingDetail:
    return management_intelligence_service.rename_speakers(db, deal_id, meeting_id, payload.speaker_map)


@router.post("/{deal_id}/meetings/{meeting_id}/actions", response_model=MeetingActionResult)
def meeting_action(deal_id: int, meeting_id: int, payload: MeetingAction, db: Session = Depends(get_db)) -> MeetingActionResult:
    return management_intelligence_service.apply_action(db, deal_id, meeting_id, payload.action, payload.target_id)


@router.get("/{deal_id}/open-requests", response_model=list[OpenRequestRead])
def list_open_requests(deal_id: int, db: Session = Depends(get_db)):
    return management_intelligence_service.list_open_requests(db, deal_id)


@router.patch("/{deal_id}/open-requests/{request_id}", response_model=OpenRequestRead)
def update_open_request(deal_id: int, request_id: int, payload: OpenRequestUpdate, db: Session = Depends(get_db)):
    return management_intelligence_service.update_open_request(db, deal_id, request_id, payload.status)


# --- Deal stress ------------------------------------------------------------------------------


@router.post("/{deal_id}/stress/run", response_model=StressRunRead, status_code=201)
def run_stress(deal_id: int, payload: StressRunRequest, db: Session = Depends(get_db)) -> StressRunRead:
    return deal_stress_service.run_stress(
        db, deal_id, scenario_id=payload.scenario_id, max_runs=payload.max_runs, use_llm=payload.use_llm,
        dcf_assumptions=payload.dcf_assumptions,
    )


@router.get("/{deal_id}/stress", response_model=list[StressRunRead])
def list_stress_runs(deal_id: int, db: Session = Depends(get_db)):
    _deal_or_404(db, deal_id)
    return deal_stress_service.list_stress_runs(db, deal_id)


@router.get("/{deal_id}/stress/{run_id}", response_model=StressRunRead)
def get_stress_run(deal_id: int, run_id: int, db: Session = Depends(get_db)):
    from app.models.deal_intelligence import DealStressRun

    run = db.get(DealStressRun, run_id)
    if run is None or run.deal_id != deal_id:
        raise NotFoundError(f"Stress run {run_id} not found for deal {deal_id}.")
    return run


@router.post("/{deal_id}/stress/what-if", response_model=WhatIfResult)
def stress_what_if(deal_id: int, payload: WhatIfRequest, db: Session = Depends(get_db)) -> WhatIfResult:
    return deal_stress_service.run_what_if(db, deal_id, payload.scenario_id, payload.overrides)


@router.post("/{deal_id}/stress/apply", response_model=WhatIfResult, status_code=201)
def stress_apply(deal_id: int, payload: ApplyScenarioRequest, db: Session = Depends(get_db)) -> WhatIfResult:
    return deal_stress_service.apply_as_scenario(db, deal_id, payload.scenario_id, payload.overrides, payload.name)


# --- Deal memory ---------------------------------------------------------------------------------


@router.post("/{deal_id}/memory/capture", response_model=MemoryCaptureResult)
def capture_memory(deal_id: int, payload: MemoryCaptureRequest | None = None, db: Session = Depends(get_db)) -> MemoryCaptureResult:
    return deal_memory_service.capture_deal(db, deal_id, payload)


@router.get("/{deal_id}/memory/entries", response_model=list[MemoryEntryRead])
def list_memory_entries(deal_id: int, db: Session = Depends(get_db)):
    return deal_memory_service.list_own_entries(db, deal_id)


@router.get("/{deal_id}/memory/similar", response_model=SimilarDealsResponse)
def similar_deals(deal_id: int, db: Session = Depends(get_db)) -> SimilarDealsResponse:
    return deal_memory_service.find_similar_deals(db, deal_id)


@router.post("/{deal_id}/memory/outcomes", response_model=OutcomeRead, status_code=201)
def create_outcome(deal_id: int, payload: OutcomeCreate, db: Session = Depends(get_db)):
    return deal_memory_service.record_outcome(db, deal_id, payload)


@router.get("/{deal_id}/memory/outcomes", response_model=list[OutcomeRead])
def list_outcomes(deal_id: int, db: Session = Depends(get_db)):
    return deal_memory_service.list_outcomes(db, deal_id)


# --- Aggregate -----------------------------------------------------------------------------------


@router.get("/{deal_id}/knowledge")
def get_knowledge(deal_id: int, db: Session = Depends(get_db)) -> dict:
    _deal_or_404(db, deal_id)
    return build_deal_knowledge(db, deal_id)
