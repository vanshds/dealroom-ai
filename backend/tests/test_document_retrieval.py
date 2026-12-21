"""Tests for semantic retrieval (M6.7) - real DB, real pgvector queries."""

from __future__ import annotations

from app.schemas.company import CompanyCreate
from app.services import company_service, deal_document_service, document_storage
from app.services.document_pipeline_service import process_document
from app.services.document_retrieval_service import search_by_text, semantic_search
from tests.pdf_test_helpers import build_pdf


def _new_company(db_session, name: str) -> int:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name=name, country="US", currency="USD")
    )
    return company.id


def _upload_and_process(db_session, company_id: int, text_pages: list[str], document_type: str = "other", title: str = "Doc"):
    content = build_pdf(text_pages)
    stored = document_storage.store_file(company_id, content, "application/pdf")
    document, _created = deal_document_service.create_document(
        db_session,
        company_id=company_id,
        document_type=document_type,
        title=title,
        file_name="doc.pdf",
        file_hash=stored.file_hash,
        mime_type="application/pdf",
        file_size=stored.file_size,
        source="test",
        source_reference=stored.storage_path,
    )
    return process_document(db_session, document.id)


def test_semantic_search_returns_results_with_full_provenance(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Retrieval Co.")
    document = _upload_and_process(
        db_session, company_id, ["The merger agreement outlines termination fees"], title="Merger Agreement"
    )

    results = search_by_text(db_session, company_id=company_id, query_text="termination fees", top_k=5)

    assert len(results) > 0
    result = results[0]
    assert result.document_id == document.id
    assert result.document_title == "Merger Agreement"
    assert result.source_reference is not None
    assert result.page_start >= 1
    assert 0 <= result.chunk_index
    assert isinstance(result.similarity_score, float)


def test_company_isolation_never_returns_another_companys_chunks(db_session, document_storage_path) -> None:
    company_a = _new_company(db_session, "Isolation Co. A")
    company_b = _new_company(db_session, "Isolation Co. B")

    _upload_and_process(db_session, company_a, ["Company A confidential content"], title="A Doc")
    _upload_and_process(db_session, company_b, ["Company B confidential content"], title="B Doc")

    results_a = search_by_text(db_session, company_id=company_a, query_text="confidential content", top_k=10)
    results_b = search_by_text(db_session, company_id=company_b, query_text="confidential content", top_k=10)

    assert all(r.document_title == "A Doc" for r in results_a)
    assert all(r.document_title == "B Doc" for r in results_b)


def test_document_type_filtering(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Type Filter Co.")
    _upload_and_process(
        db_session, company_id, ["annual report content"], document_type="annual_report", title="Annual"
    )
    _upload_and_process(
        db_session, company_id, ["merger agreement content"], document_type="merger_agreement", title="Merger"
    )

    results = search_by_text(
        db_session, company_id=company_id, query_text="content", document_type="merger_agreement", top_k=10
    )

    assert len(results) > 0
    assert all(r.document_type == "merger_agreement" for r in results)


def test_document_id_filtering_scopes_to_one_document(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Doc Filter Co.")
    doc_1 = _upload_and_process(db_session, company_id, ["first document content"], title="Doc One")
    doc_2 = _upload_and_process(db_session, company_id, ["second document content"], title="Doc Two")

    results = search_by_text(db_session, company_id=company_id, query_text="content", document_id=doc_1.id, top_k=10)

    assert len(results) > 0
    assert all(r.document_id == doc_1.id for r in results)
    assert doc_2.id not in [r.document_id for r in results]


def test_empty_retrieval_returns_gracefully_for_company_with_no_documents(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "No Documents Co.")

    results = search_by_text(db_session, company_id=company_id, query_text="anything", top_k=10)

    assert results == []


def test_top_k_is_configurable_and_respected(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Top K Co.")
    _upload_and_process(
        db_session,
        company_id,
        [f"page {i} with unique searchable content number {i}" for i in range(10)],
        title="Many Pages Doc",
    )

    results = search_by_text(db_session, company_id=company_id, query_text="searchable content", top_k=3)
    assert len(results) <= 3


def test_ordering_is_deterministic_for_repeated_identical_queries(db_session, document_storage_path) -> None:
    company_id = _new_company(db_session, "Deterministic Order Co.")
    _upload_and_process(
        db_session, company_id, ["alpha beta gamma", "delta epsilon zeta"], title="Deterministic Doc"
    )

    first = search_by_text(db_session, company_id=company_id, query_text="alpha", top_k=10)
    second = search_by_text(db_session, company_id=company_id, query_text="alpha", top_k=10)

    assert [r.chunk_id for r in first] == [r.chunk_id for r in second]


def test_semantic_search_accepts_a_precomputed_query_embedding(db_session, document_storage_path) -> None:
    from app.services.embedding_service import get_embedding_provider

    company_id = _new_company(db_session, "Precomputed Vector Co.")
    _upload_and_process(db_session, company_id, ["precomputed vector search content"], title="Vector Doc")

    provider = get_embedding_provider()
    query_vector = provider.embed_batch(["precomputed vector search"]).results[0].vector

    results = semantic_search(db_session, company_id=company_id, query_embedding=query_vector, top_k=5)
    assert len(results) > 0


def test_fuse_rankings_prefers_chunks_ranked_by_multiple_retrievers() -> None:
    from app.schemas.document_retrieval import RetrievalResult
    from app.services.document_retrieval_service import expand_query, fuse_rankings

    def r(cid):
        return RetrievalResult(chunk_id=cid, document_id=1, chunk_index=cid, page_start=1, page_end=1, text="t",
                               similarity_score=0.5, document_title="d", document_type="10-K", source_reference=None)

    fused = fuse_rankings([[r(1), r(2), r(3)], [r(2), r(3)], [r(2), r(1)]], top_k=3)
    assert [x.chunk_id for x in fused] == [2, 1, 3]
    assert fuse_rankings([[r(5)], [r(5)]], top_k=1)[0].chunk_id == 5
    assert expand_query("What are the litigation risks?")[1] == "litigation risks"
