"""Tests for follow-up diligence question generation (M7.10)."""

from __future__ import annotations

from app.schemas.dd_checklist import DDChecklistItem
from app.schemas.dd_followup import LLMFollowUpOutput
from app.schemas.risk import Risk
from app.services.dd_followup_service import generate_followups_from_gaps, generate_followups_from_risks
from app.services.llm_provider import MockLLMProvider


def _risk(title: str, description: str, severity: str = "identified") -> Risk:
    return Risk(title=title, category="customer_concentration", description=description, severity=severity, evidence=[], citations=[])


def _gap(question: str, category: str = "litigation", evidence_available: bool = False) -> DDChecklistItem:
    return DDChecklistItem(
        category=category, question=question, status="insufficient_evidence", evidence_available=evidence_available,
        answer=None, citations=[],
    )


def test_followup_question_is_generated_from_a_risk_and_is_evidence_driven() -> None:
    risk = _risk(
        "Customer concentration increased",
        "The top customer now represents 45% of revenue, up from 30% last year.",
        severity="significant",
    )
    provider = MockLLMProvider()
    provider.queue_response(
        LLMFollowUpOutput(
            question="Please provide a breakdown of revenue by the top 5 customers and their contract durations.",
            grounding_assessment="grounded",
            cited_evidence_indices=[],
        )
    )

    followups = generate_followups_from_risks([risk], provider=provider)

    assert len(followups) == 1
    assert "top 5 customers" in followups[0].question
    assert followups[0].category == "customer_concentration"
    assert followups[0].source_finding.startswith("Customer concentration increased")


def test_followup_inherits_the_risks_own_citations() -> None:
    from app.schemas.due_diligence import Citation

    citation = Citation(
        document_id=1, document_title="Doc", document_type="other", chunk_id=1, page_start=1, page_end=1,
        source_reference="ref", relevance_score=0.9,
    )
    risk = Risk(title="R", category="other", description="D", severity="identified", evidence=[], citations=[citation])

    provider = MockLLMProvider()
    provider.queue_response(LLMFollowUpOutput(question="A question?", grounding_assessment="grounded", cited_evidence_indices=[]))

    followups = generate_followups_from_risks([risk], provider=provider)

    assert followups[0].citations == [citation]


def test_no_followup_generated_when_model_finds_nothing_to_ask() -> None:
    risk = _risk("Minor issue", "A trivial matter.")
    provider = MockLLMProvider()
    provider.queue_response(LLMFollowUpOutput(question="", grounding_assessment="insufficient_evidence", cited_evidence_indices=[]))

    followups = generate_followups_from_risks([risk], provider=provider)

    assert followups == []


def test_followup_from_evidence_gap_has_no_citations() -> None:
    gap = _gap("What is the litigation exposure?")
    provider = MockLLMProvider()
    provider.queue_response(
        LLMFollowUpOutput(question="Please provide details on any pending litigation.", grounding_assessment="grounded", cited_evidence_indices=[])
    )

    followups = generate_followups_from_gaps([gap], provider=provider)

    assert len(followups) == 1
    assert followups[0].citations == []


def test_answered_checklist_items_are_not_treated_as_gaps() -> None:
    answered_item = _gap("Already answered?", evidence_available=True)
    provider = MockLLMProvider()

    followups = generate_followups_from_gaps([answered_item], provider=provider)

    assert followups == []
    assert provider.call_log == []


def test_empty_risk_and_gap_lists_produce_no_followups() -> None:
    provider = MockLLMProvider()
    assert generate_followups_from_risks([], provider=provider) == []
    assert generate_followups_from_gaps([], provider=provider) == []
