"""End-to-end verification (M7.18): Company -> upload -> M6 processing ->
extraction -> chunks -> embeddings -> retrieval -> M7 Q&A -> grounded
answer -> citation, with the full chain traceable back to its source, and
company isolation holding across the whole pipeline."""

from __future__ import annotations

from sqlalchemy import select

from app.models.document_chunk import DocumentChunk
from app.models.document_embedding import DocumentEmbedding
from app.models.document_page import DocumentPage
from app.schemas.company import CompanyCreate
from app.schemas.due_diligence import LLMQAOutput
from app.services import company_service, deal_document_service, document_storage
from app.services.document_pipeline_service import process_document
from app.services.due_diligence_service import answer_question
from app.services.llm_provider import MockLLMProvider
from tests.pdf_test_helpers import build_pdf


def test_full_pipeline_from_upload_to_grounded_answer_is_fully_traceable(db_session, document_storage_path) -> None:
    # 1. Company
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name="E2E Verification Co.", country="US", currency="USD")
    )

    # 2. Upload
    content = build_pdf(["The target company's top customer represents 42% of total annual revenue."])
    stored = document_storage.store_file(company.id, content, "application/pdf")
    document, created = deal_document_service.create_document(
        db_session,
        company_id=company.id,
        document_type="due_diligence",
        title="Customer Concentration Memo",
        file_name="memo.pdf",
        file_hash=stored.file_hash,
        mime_type="application/pdf",
        file_size=stored.file_size,
        source="test",
        source_reference=stored.storage_path,
    )
    assert created is True
    assert document.status == "uploaded"

    # 3. M6 processing: extraction -> pages -> chunks -> embeddings
    processed = process_document(db_session, document.id)
    assert processed.status == "processed"

    pages = db_session.scalars(select(DocumentPage).where(DocumentPage.document_id == document.id)).all()
    assert len(pages) == 1
    assert "42%" in pages[0].text

    chunks = db_session.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document.id)).all()
    assert len(chunks) >= 1

    chunk_ids = [c.id for c in chunks]
    embeddings = db_session.scalars(select(DocumentEmbedding).where(DocumentEmbedding.chunk_id.in_(chunk_ids))).all()
    assert len(embeddings) == len(chunks)

    # 4. M7 Q&A: retrieval -> evidence-grounded answer -> citations
    provider = MockLLMProvider()
    provider.queue_response(
        LLMQAOutput(
            answer="The top customer represents 42% of total annual revenue (Evidence 0).",
            grounding_assessment="grounded",
            cited_evidence_indices=[0],
        )
    )

    answer = answer_question(
        db_session, company_id=company.id, question="What is the customer concentration?", provider=provider
    )

    assert answer.grounding_status == "grounded"
    assert len(answer.citations) == 1

    # 5. Trace: Answer -> Citation -> Chunk -> Page -> Document -> Company
    citation = answer.citations[0]
    assert citation.document_id == document.id

    cited_chunk = next(c for c in chunks if c.id == citation.chunk_id)
    assert cited_chunk.document_id == document.id
    assert cited_chunk.page_start == citation.page_start
    assert cited_chunk.page_end == citation.page_end

    cited_page = next(p for p in pages if p.page_number == citation.page_start)
    assert cited_page.document_id == document.id

    traced_document = deal_document_service.get_document(db_session, citation.document_id)
    assert traced_document.company_id == company.id
    assert traced_document.title == "Customer Concentration Memo"

    assert citation.source_reference == document.source_reference


def test_company_a_documents_never_appear_in_company_b_answers(db_session, document_storage_path) -> None:
    company_a = company_service.create_company(
        db_session, CompanyCreate(legal_name="E2E Isolation Co. A", country="US", currency="USD")
    )
    company_b = company_service.create_company(
        db_session, CompanyCreate(legal_name="E2E Isolation Co. B", country="US", currency="USD")
    )

    for company, label in ((company_a, "A"), (company_b, "B")):
        content = build_pdf([f"Company {label} has highly sensitive proprietary financial disclosures."])
        stored = document_storage.store_file(company.id, content, "application/pdf")
        document, _created = deal_document_service.create_document(
            db_session,
            company_id=company.id,
            document_type="due_diligence",
            title=f"Company {label} Sensitive Memo",
            file_name=f"{label}.pdf",
            file_hash=stored.file_hash,
            mime_type="application/pdf",
            file_size=stored.file_size,
            source="test",
            source_reference=stored.storage_path,
        )
        process_document(db_session, document.id)

    provider = MockLLMProvider()
    provider.queue_response(
        LLMQAOutput(answer="Sensitive disclosure details.", grounding_assessment="grounded", cited_evidence_indices=[0])
    )

    answer_for_a = answer_question(
        db_session, company_id=company_a.id, question="sensitive proprietary financial disclosures", provider=provider
    )

    assert all(c.document_title == "Company A Sensitive Memo" for c in answer_for_a.citations)
    assert all(e.document_title == "Company A Sensitive Memo" for e in answer_for_a.evidence)
    assert not any(c.document_title == "Company B Sensitive Memo" for c in answer_for_a.citations)
