"""AI Due Diligence Copilot API endpoints (M7.11).

Thin by design: every endpoint just shapes the HTTP request/response around
the corresponding app.services.* function - no grounding, citation, or
security logic lives here.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.dd_analysis import CategoryAnalysisRequest, CategoryAnalysisResult
from app.schemas.dd_checklist import DDChecklistRequest, DDChecklistResult
from app.schemas.dd_followup import FollowUpRequest, FollowUpResponse
from app.schemas.dd_summary import DDSummaryRequest, DDSummaryResult
from app.schemas.document_comparison import DocumentComparisonRequest, DocumentComparisonResult
from app.schemas.due_diligence import DueDiligenceAnswer, DueDiligenceQuestionRequest
from app.schemas.risk import RiskExtractionRequest, RiskExtractionResult
from app.services.dd_analysis_service import analyze_category
from app.services.dd_checklist_service import build_checklist
from app.services.dd_followup_service import generate_followups_for_company
from app.services.dd_summary_service import build_summary
from app.services.document_comparison_service import compare_documents
from app.services.due_diligence_service import answer_question
from app.services.risk_extraction_service import extract_risks

router = APIRouter()


@router.post("/ask", response_model=DueDiligenceAnswer)
def ask(payload: DueDiligenceQuestionRequest, db: Session = Depends(get_db)) -> DueDiligenceAnswer:
    return answer_question(
        db,
        company_id=payload.company_id,
        question=payload.question,
        document_type=payload.document_type,
        document_id=payload.document_id,
        top_k=payload.top_k,
    )


@router.post("/analyze", response_model=CategoryAnalysisResult)
def analyze(payload: CategoryAnalysisRequest, db: Session = Depends(get_db)) -> CategoryAnalysisResult:
    return analyze_category(
        db,
        company_id=payload.company_id,
        category=payload.category,
        document_type=payload.document_type,
        document_id=payload.document_id,
        top_k=payload.top_k,
    )


@router.post("/risks", response_model=RiskExtractionResult)
def risks(payload: RiskExtractionRequest, db: Session = Depends(get_db)) -> RiskExtractionResult:
    return extract_risks(
        db,
        company_id=payload.company_id,
        document_type=payload.document_type,
        document_id=payload.document_id,
        top_k=payload.top_k,
    )


@router.post("/compare", response_model=DocumentComparisonResult)
def compare(payload: DocumentComparisonRequest, db: Session = Depends(get_db)) -> DocumentComparisonResult:
    return compare_documents(
        db, company_id=payload.company_id, document_id_a=payload.document_id_a, document_id_b=payload.document_id_b
    )


@router.post("/checklist", response_model=DDChecklistResult)
def checklist(payload: DDChecklistRequest, db: Session = Depends(get_db)) -> DDChecklistResult:
    return build_checklist(db, company_id=payload.company_id, document_type=payload.document_type)


@router.post("/summary", response_model=DDSummaryResult)
def summary(payload: DDSummaryRequest, db: Session = Depends(get_db)) -> DDSummaryResult:
    return build_summary(db, company_id=payload.company_id, document_type=payload.document_type)


@router.post("/followups", response_model=FollowUpResponse)
def followups(payload: FollowUpRequest, db: Session = Depends(get_db)) -> FollowUpResponse:
    questions = generate_followups_for_company(db, company_id=payload.company_id, document_type=payload.document_type)
    return FollowUpResponse(company_id=payload.company_id, questions=questions)
