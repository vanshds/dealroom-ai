"""Deal Truth Engine orchestration.

Collects normalized claims from every source tied to a deal (linked
documents, the SEC/market database via the existing deterministic engines,
saved deal scenarios, and management meetings), persists them, runs the
pure contradiction detector, and reports the dashboard. It never decides
which of two disagreeing figures is correct.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.deal import Deal
from app.models.deal_document import DealDocument
from app.models.deal_intelligence import Claim, ClaimContradiction
from app.models.deal_scenario import DealScenario
from app.models.document_chunk import DocumentChunk
from app.models.document_page import DocumentPage
from app.prompts.claim_extraction import SYSTEM_PROMPT as CLAIM_SYSTEM_PROMPT
from app.prompts.claim_extraction import build_user_message as claim_user_message
from app.schemas.deal_truth import ContradictionRead, DealTruthDashboard, LLMClaimSuggestions
from app.services.claim_extraction_service import (
    METRIC_UNITS,
    ExtractedClaim,
    extract_claims_from_text,
    validate_llm_claim_suggestions,
)
from app.services.table_claim_extraction_service import extract_table_claims
from app.services.contradiction_service import ClaimView, classify_claims, detect_contradictions
from app.services.due_diligence_service import run_grounded_extraction
from app.services.financial_analysis_service import compute_company_metrics
from app.services.financial_data_access import load_values_by_period
from app.services.llm_provider import LLMProvider, get_llm_provider

DATABASE_LABEL = "SEC filings & market data (database)"
_REPLACED_SOURCES = ("document", "database", "scenario")


def _get_deal(db: Session, deal_id: int) -> Deal:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    return deal


def _citation(document: DealDocument, chunk: DocumentChunk, quote: str) -> dict:
    return {
        "document_id": document.id,
        "chunk_id": chunk.id,
        "document_title": document.title,
        "document_type": document.document_type,
        "page_start": chunk.page_start,
        "page_end": chunk.page_end,
        "quote": quote,
    }


def _from_extracted(deal_id: int, extracted: ExtractedClaim, *, source_type: str, source_id: int | None,
                    label: str, citation: dict | None) -> Claim:
    return Claim(
        deal_id=deal_id, source_type=source_type, source_id=source_id, source_label=label,
        metric=extracted.metric, value=extracted.value, unit=extracted.unit, period=extracted.period,
        period_end=extracted.period_end, claim_kind=extracted.claim_kind, qualifier=extracted.qualifier,
        text=extracted.quote, citation=citation, confidence=extracted.confidence, status="unchecked",
    )


def _chunk_for_table_row(chunks: list[DocumentChunk], page_number: int, quote: str) -> DocumentChunk | None:
    """The chunk that holds a table row: one covering the page whose text contains the row label."""
    label = quote.split("|")[-1].strip()[:18] if "|" in quote else quote[:18]
    row_label = label.split()[0] if label.split() else ""
    covering = [c for c in chunks if c.page_start <= page_number <= c.page_end]
    for chunk in covering:
        if row_label and row_label in chunk.text:
            return chunk
    return covering[0] if covering else None


def collect_document_claims(
    db: Session, deal: Deal, *, provider: LLMProvider | None, use_llm: bool, max_llm_chunks: int,
    notes: list[str] | None = None,
) -> tuple[list[Claim], str | None]:
    """Claims from the documents linked to this deal only (deal isolation).
    Returns (claims, llm_error) - an LLM failure never discards the
    deterministic claims."""
    documents = list(
        db.scalars(
            select(DealDocument)
            .where(DealDocument.deal_id == deal.id, DealDocument.status == "processed")
            .order_by(DealDocument.id)
        ).all()
    )
    claims: list[Claim] = []
    seen: set[tuple] = set()
    llm_error: str | None = None
    llm_budget = max_llm_chunks if use_llm else 0

    for document in documents:
        chunks = db.scalars(
            select(DocumentChunk).where(DocumentChunk.document_id == document.id).order_by(DocumentChunk.chunk_index)
        ).all()
        for chunk in chunks:
            extracted = extract_claims_from_text(chunk.text)
            if not extracted and llm_budget > 0 and llm_error is None:
                llm_budget -= 1
                provider = provider or get_llm_provider()
                suggestions, error = run_grounded_extraction(
                    provider,
                    system_prompt=CLAIM_SYSTEM_PROMPT,
                    user_message=claim_user_message(chunk.text),
                    output_schema=LLMClaimSuggestions,
                )
                if error is not None:
                    llm_error = error
                elif suggestions is not None:
                    extracted = validate_llm_claim_suggestions(chunk.text, suggestions.quotes)
            for item in extracted:
                key = (document.id, item.metric, item.value, item.period, item.quote)
                if key in seen:
                    continue
                seen.add(key)
                claims.append(
                    _from_extracted(
                        deal.id, item, source_type="document", source_id=document.id,
                        label=document.title, citation=_citation(document, chunk, item.quote),
                    )
                )

        # Tables: extracted per PAGE (a table is often split across chunks, which would lose its header row).
        prose_keys = {(c.metric, c.value, c.period) for c in claims if c.source_id == document.id}
        pages = db.scalars(
            select(DocumentPage).where(DocumentPage.document_id == document.id).order_by(DocumentPage.page_number)
        ).all()
        for page in pages:
            table = extract_table_claims(page.text)
            if notes is not None:
                if table.tables_found:
                    notes.append(f"{document.title} p.{page.page_number}: {table.tables_found} table(s) read, {len(table.claims)} figure claims")
                for skipped in table.skipped:
                    notes.append(f"{document.title} p.{page.page_number}: row '{skipped['label']}' not interpreted - {skipped['reason']}")
            for item in table.claims:
                if (item.metric, item.value, item.period) in prose_keys:
                    continue  # the same figure was already read from prose
                prose_keys.add((item.metric, item.value, item.period))
                chunk = _chunk_for_table_row(list(chunks), page.page_number, item.quote)
                citation = {
                    "document_id": document.id, "chunk_id": chunk.id if chunk else None, "document_title": document.title,
                    "document_type": document.document_type, "page_start": page.page_number, "page_end": page.page_number,
                    "quote": item.quote, "source": "table", "column": item.extra.get("column_header"),
                }
                claims.append(
                    _from_extracted(deal.id, item, source_type="document", source_id=document.id, label=document.title, citation=citation)
                )
    return claims, llm_error


def collect_database_claims(db: Session, deal: Deal) -> list[Claim]:
    """Reference claims from the deterministic engines (SEC financials and
    derived metrics). These are labelled as database claims - reference
    points, produced without any LLM."""
    company_id = deal.target_company_id
    claims: list[Claim] = []

    def add(metric: str, value: Decimal | None, *, period: str | None, period_year: int | None, text: str) -> None:
        if value is None:
            return
        claims.append(
            Claim(
                deal_id=deal.id, source_type="database", source_id=None, source_label=DATABASE_LABEL,
                metric=metric, value=Decimal(value), unit=METRIC_UNITS[metric], period=period,
                period_end=datetime.date(period_year, 12, 31) if period_year else None,
                claim_kind="historical", qualifier=None, text=text,
                citation={"source": "database", "company_id": company_id}, confidence=1.0, status="verified",
            )
        )

    by_period = load_values_by_period(db, company_id)
    annual = sorted((p for p in by_period if p.period_type == "annual"), key=lambda p: p.period_end)
    for period in annual:
        values = by_period[period]
        label = f"FY{period.fiscal_year}"
        for concept, metric in (("revenue", "revenue"), ("net_income", "net_income"), ("total_debt", "total_debt")):
            add(metric, values.get(concept), period=label, period_year=period.fiscal_year,
                text=f"{metric.replace('_', ' ').title()} {label} per SEC filing")

    metrics = compute_company_metrics(db, company_id)
    latest = metrics.latest_period
    label = f"FY{latest.fiscal_year}" if latest else None
    year = latest.fiscal_year if latest else None
    for metric, result in (
        ("revenue_growth", metrics.revenue_growth),
        ("gross_margin", metrics.gross_profit_margin),
        ("operating_margin", metrics.operating_margin),
        ("net_margin", metrics.net_margin),
        ("ebitda_margin", metrics.ebitda_margin),
        ("free_cash_flow", metrics.free_cash_flow),
        ("ebitda", metrics.ebitda),
        ("net_debt", metrics.net_debt),
    ):
        if result is not None and result.value is not None:
            add(metric, Decimal(result.value), period=label, period_year=year,
                text=f"{metric.replace('_', ' ').title()} {label}, computed by the deterministic financial engine")
    return claims


def collect_scenario_claims(db: Session, deal: Deal) -> list[Claim]:
    claims: list[Claim] = []
    scenarios = db.scalars(select(DealScenario).where(DealScenario.deal_id == deal.id).order_by(DealScenario.id)).all()
    for scenario in scenarios:
        synergy = (scenario.inputs or {}).get("synergy_amount")
        if synergy is not None and Decimal(str(synergy)) > 0:
            claims.append(
                Claim(
                    deal_id=deal.id, source_type="scenario", source_id=scenario.id,
                    source_label=f"Deal scenario: {scenario.name}", metric="synergies",
                    value=Decimal(str(synergy)), unit="usd", period=None, period_end=None,
                    claim_kind="target", qualifier=None,
                    text=f"Synergy amount of {synergy} assumed in scenario '{scenario.name}'",
                    citation={"scenario_id": scenario.id}, confidence=1.0, status="unchecked",
                )
            )
    return claims


def _to_view(claim: Claim) -> ClaimView:
    return ClaimView(
        id=claim.id, source_type=claim.source_type, source_id=claim.source_id, source_label=claim.source_label,
        metric=claim.metric, value=claim.value, unit=claim.unit, period=claim.period,
        claim_kind=claim.claim_kind, qualifier=claim.qualifier, quote=claim.text, citation=claim.citation,
        period_year=claim.period_end.year if claim.period_end else None,
    )


def run_deal_truth(
    db: Session,
    deal_id: int,
    *,
    provider: LLMProvider | None = None,
    use_llm: bool = False,
    max_llm_chunks: int = 10,
) -> DealTruthDashboard:
    deal = _get_deal(db, deal_id)

    db.execute(delete(ClaimContradiction).where(ClaimContradiction.deal_id == deal_id))
    db.execute(delete(Claim).where(Claim.deal_id == deal_id, Claim.source_type.in_(_REPLACED_SOURCES)))

    notes: list[str] = []
    doc_claims, llm_error = collect_document_claims(
        db, deal, provider=provider, use_llm=use_llm, max_llm_chunks=max_llm_chunks, notes=notes
    )
    new_claims = doc_claims + collect_database_claims(db, deal) + collect_scenario_claims(db, deal)
    db.add_all(new_claims)
    db.flush()

    evaluate_claims(db, deal_id)
    dashboard = get_deal_truth(db, deal_id)
    dashboard.extraction_notes = notes
    if llm_error is not None and dashboard.state == "COMPLETED":
        dashboard.state = "PARTIAL"
        dashboard.message = "Deterministic claims were extracted, but the AI-assisted pass failed (provider error)."
    db.commit()
    return dashboard


def evaluate_claims(db: Session, deal_id: int) -> list[ClaimContradiction]:
    """(Re)runs detection over every in-scope claim of the deal (including
    meeting claims) and rewrites claim statuses and contradictions."""
    db.execute(delete(ClaimContradiction).where(ClaimContradiction.deal_id == deal_id))
    claims = list(
        db.scalars(select(Claim).where(Claim.deal_id == deal_id, Claim.in_deal_truth.is_(True)).order_by(Claim.id)).all()
    )
    views = [_to_view(c) for c in claims]
    detected = detect_contradictions(views)
    reference_years = [v.period_year for v in views if v.source_type == "database" and v.period_year]
    statuses = classify_claims(views, detected, latest_reference_year=max(reference_years) if reference_years else None)
    for claim in claims:
        claim.status = statuses.get(claim.id, "unchecked")

    rows = [
        ClaimContradiction(
            deal_id=deal_id, metric=d.metric, period=d.period, kind=d.kind, severity=d.severity,
            claim_ids=d.claim_ids, comparison=d.comparison, implication=d.implication,
            follow_up_question=d.follow_up_question,
        )
        for d in detected
    ]
    db.add_all(rows)
    db.flush()
    return rows


def get_deal_truth(db: Session, deal_id: int) -> DealTruthDashboard:
    _get_deal(db, deal_id)
    claims = list(db.scalars(select(Claim).where(Claim.deal_id == deal_id, Claim.in_deal_truth.is_(True))).all())
    contradictions = list(
        db.scalars(
            select(ClaimContradiction).where(ClaimContradiction.deal_id == deal_id).order_by(ClaimContradiction.id)
        ).all()
    )
    if not claims:
        return DealTruthDashboard(state="NO_EVIDENCE", message="Deal Truth has not been run yet, or no claims were found.")

    by_source: dict[str, int] = {}
    counts = {"verified": 0, "conflicting": 0, "unsupported": 0, "stale": 0}
    for claim in claims:
        by_source[claim.source_type] = by_source.get(claim.source_type, 0) + 1
        if claim.status in counts:
            counts[claim.status] += 1
    non_database = sum(n for src, n in by_source.items() if src != "database")
    last_run = db.scalar(select(func.max(Claim.created_at)).where(Claim.deal_id == deal_id))
    return DealTruthDashboard(
        state="COMPLETED" if non_database else "NO_EVIDENCE",
        message=None if non_database else "Only database reference claims exist - there are no document, scenario or meeting claims to compare against yet.",
        total_claims=len(claims),
        verified_claims=counts["verified"],
        conflicting_claims=counts["conflicting"],
        unsupported_claims=counts["unsupported"],
        stale_claims=counts["stale"],
        high_impact_inconsistencies=sum(1 for c in contradictions if c.severity == "high"),
        claims_by_source=by_source,
        contradictions=[ContradictionRead.model_validate(c) for c in contradictions],
        last_run_at=last_run,
    )
