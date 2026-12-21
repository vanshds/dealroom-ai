"""Tests for document-supported risk extraction (M7.5)."""

from __future__ import annotations

from app.schemas.company import CompanyCreate
from app.schemas.risk import LLMExtractedRisk, LLMRiskExtractionOutput
from app.services import company_service, deal_document_service, document_storage
from app.services.document_pipeline_service import process_document
from app.services.document_retrieval_service import search_by_text
from app.services.llm_provider import MockLLMProvider
from app.services.risk_extraction_service import RISK_RETRIEVAL_QUERY, extract_risks
from tests.pdf_test_helpers import build_pdf


def _new_company(db_session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _upload_and_process(db_session, company_id: int, text_pages: list[str], title: str = "Doc"):
    content = build_pdf(text_pages)
    stored = document_storage.store_file(company_id, content, "application/pdf")
    document, _created = deal_document_service.create_document(
        db_session,
        company_id=company_id,
        document_type="other",
        title=title,
        file_name="doc.pdf",
        file_hash=stored.file_hash,
        mime_type="application/pdf",
        file_size=stored.file_size,
        source="test",
        source_reference=stored.storage_path,
    )
    return process_document(db_session, document.id)


def test_explicit_source_severity_word_is_preserved_with_attribution(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Risk Material Co.")
    _upload_and_process(
        db_session, company_id, ["The company faces a material risk related to ongoing litigation."], title="Risk Memo"
    )

    provider = MockLLMProvider()
    provider.queue_response(
        LLMRiskExtractionOutput(
            risks=[
                LLMExtractedRisk(
                    title="Ongoing litigation",
                    category="litigation",
                    description="The company faces a material risk related to ongoing litigation.",
                    source_characterization="material",
                    cited_evidence_indices=[0],
                )
            ],
            grounding_assessment="grounded",
            cited_evidence_indices=[0],
        )
    )

    result = extract_risks(db_session, company_id=company_id, provider=provider)

    assert result.grounding_status == "grounded"
    assert len(result.risks) == 1
    assert result.risks[0].severity == "material"


def test_severity_word_not_actually_in_evidence_falls_back_to_identified(db_session, document_storage_path) -> None:
    """Guards against the LLM inventing a severity characterization that
    isn't really in the source text."""
    company_id = _new_company(db_session, "Risk Fake Severity Co.")
    _upload_and_process(db_session, company_id, ["The company has an ongoing dispute with a vendor."], title="Dispute Memo")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMRiskExtractionOutput(
            risks=[
                LLMExtractedRisk(
                    title="Vendor dispute",
                    category="litigation",
                    description="Ongoing dispute with a vendor.",
                    source_characterization="critical",  # not actually in the evidence text
                    cited_evidence_indices=[0],
                )
            ],
            grounding_assessment="grounded",
            cited_evidence_indices=[0],
        )
    )

    result = extract_risks(db_session, company_id=company_id, provider=provider)

    assert result.risks[0].severity == "identified"


def test_risk_with_no_valid_citation_is_dropped_not_fabricated(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Risk No Citation Co.")
    _upload_and_process(db_session, company_id, ["Some evidence text."], title="Doc")

    provider = MockLLMProvider()
    provider.queue_response(
        LLMRiskExtractionOutput(
            risks=[
                LLMExtractedRisk(
                    title="Invented risk",
                    category="other",
                    description="Not really supported.",
                    source_characterization="",
                    cited_evidence_indices=[99],  # out of range - hallucinated
                )
            ],
            grounding_assessment="grounded",
            cited_evidence_indices=[],
        )
    )

    result = extract_risks(db_session, company_id=company_id, provider=provider)

    assert result.risks == []
    assert result.grounding_status == "insufficient_evidence"


def test_no_evidence_returns_insufficient_evidence(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Risk No Evidence Co.")
    provider = MockLLMProvider()

    result = extract_risks(db_session, company_id=company_id, provider=provider)

    assert result.grounding_status == "insufficient_evidence"
    assert result.risks == []
    assert provider.call_log == []


def test_model_reports_no_risks_found(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Risk None Found Co.")
    _upload_and_process(db_session, company_id, ["Fully benign content, nothing risky here."], title="Benign Doc")

    provider = MockLLMProvider()
    provider.queue_response(LLMRiskExtractionOutput(risks=[], grounding_assessment="insufficient_evidence", cited_evidence_indices=[]))

    result = extract_risks(db_session, company_id=company_id, provider=provider)

    assert result.risks == []
    assert result.grounding_status == "insufficient_evidence"


def test_multiple_risks_each_get_their_own_citations(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Risk Multi Co.")
    _upload_and_process(
        db_session,
        company_id,
        ["Page one discusses significant customer concentration risk.", "Page two discusses high regulatory risk."],
        title="Multi Risk Doc",
    )

    # Determine the real (similarity-search-ordered) evidence indices instead
    # of assuming page order, since semantic search may not preserve it.
    evidence = search_by_text(db_session, company_id=company_id, query_text=RISK_RETRIEVAL_QUERY, top_k=20)
    concentration_index = next(i for i, e in enumerate(evidence) if "concentration" in e.text)
    regulatory_index = next(i for i, e in enumerate(evidence) if "regulatory" in e.text)

    provider = MockLLMProvider()
    provider.queue_response(
        LLMRiskExtractionOutput(
            risks=[
                LLMExtractedRisk(
                    title="Customer concentration",
                    category="customer_concentration",
                    description="Significant customer concentration risk.",
                    source_characterization="significant",
                    cited_evidence_indices=[concentration_index],
                ),
                LLMExtractedRisk(
                    title="Regulatory exposure",
                    category="regulatory_risk",
                    description="High regulatory risk.",
                    source_characterization="high",
                    cited_evidence_indices=[regulatory_index],
                ),
            ],
            grounding_assessment="grounded",
            cited_evidence_indices=[concentration_index, regulatory_index],
        )
    )

    result = extract_risks(db_session, company_id=company_id, provider=provider)

    assert len(result.risks) == 2
    severities = {r.title: r.severity for r in result.risks}
    assert severities["Customer concentration"] == "significant"
    assert severities["Regulatory exposure"] == "high"
