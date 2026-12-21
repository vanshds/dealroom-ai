"""Shared fixtures-as-functions for the AI intelligence tests: deals with
real financial rows, processed documents with chunks and embeddings."""

from __future__ import annotations

import hashlib
import itertools
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.deal_document import DealDocument
from app.models.document_chunk import DocumentChunk
from app.models.document_embedding import DocumentEmbedding
from app.models.document_page import DocumentPage
from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.models.market_data import MarketSnapshot, Security
from app.schemas.company import CompanyCreate
from app.schemas.deal import DealCreate
from app.schemas.deal_scenario import DealScenarioInputs
from app.services import company_service, deal_service
from app.services.embedding_service import get_embedding_provider

_counter = itertools.count(1)

STATEMENT_TYPE = {
    "revenue": "income_statement", "cost_of_revenue": "income_statement", "gross_profit": "income_statement",
    "operating_income": "income_statement", "net_income": "income_statement",
    "total_assets": "balance_sheet", "stockholders_equity": "balance_sheet", "total_debt": "balance_sheet",
    "cash_and_equivalents": "balance_sheet", "current_assets": "balance_sheet", "current_liabilities": "balance_sheet",
    "operating_cash_flow": "cash_flow", "capital_expenditures": "cash_flow", "depreciation_and_amortization": "cash_flow",
}


def unique_suffix() -> str:
    return f"{next(_counter):04d}"


def new_company(db: Session, name: str, *, sector: str | None = "Industrials", industry: str | None = "Machinery") -> Company:
    suffix = unique_suffix()
    company = company_service.create_company(
        db,
        CompanyCreate(
            legal_name=f"{name} {suffix}", country="US", currency="USD", is_public=True, sector=sector, industry=industry,
            ticker=f"T{suffix}{next(_counter)}"[:10], exchange="NASDAQ",
        ),
    )
    return company


def new_deal(db: Session, buyer_id: int, target_id: int, name: str = "Test Deal"):
    return deal_service.create_deal(
        db, DealCreate(name=name, deal_type="buy_side", buyer_company_id=buyer_id, target_company_id=target_id)
    )


def new_deal_with_companies(db: Session, *, sector: str | None = "Industrials", industry: str | None = "Machinery"):
    buyer = new_company(db, "Buyer", sector=sector, industry=industry)
    target = new_company(db, "Target", sector=sector, industry=industry)
    return new_deal(db, buyer.id, target.id), buyer, target


def add_annual_period(db: Session, company_id: int, fiscal_year: int, values: dict[str, Decimal]) -> None:
    period = FinancialPeriod(
        company_id=company_id, fiscal_year=fiscal_year, fiscal_period="FY", period_type="annual",
        period_start=date(fiscal_year, 1, 1), period_end=date(fiscal_year, 12, 31),
    )
    db.add(period)
    db.flush()
    statements: dict[str, FinancialStatement] = {}
    for code in values:
        statement_type = STATEMENT_TYPE[code]
        if statement_type not in statements:
            statement = FinancialStatement(period_id=period.id, statement_type=statement_type, source="test", source_reference="t")
            db.add(statement)
            db.flush()
            statements[statement_type] = statement
    for code, value in values.items():
        statement_type = STATEMENT_TYPE[code]
        item = (
            db.query(FinancialLineItem)
            .filter(FinancialLineItem.statement_type == statement_type, FinancialLineItem.code == code)
            .first()
        )
        if item is None:
            item = FinancialLineItem(statement_type=statement_type, code=code, name=code.replace("_", " ").title())
            db.add(item)
            db.flush()
        db.add(FinancialValue(statement_id=statements[statement_type].id, line_item_id=item.id, value=value))
    db.flush()


def add_market_snapshot(db: Session, company_id: int, *, price: Decimal, shares: Decimal) -> None:
    security = Security(
        company_id=company_id, security_id=f"test_{company_id}_{next(_counter)}", ticker="TST",
        provider_symbol="TST", mapping_confidence="high", mapping_source="test",
    )
    db.add(security)
    db.flush()
    db.add(
        MarketSnapshot(
            company_id=company_id, security_id=security.id, as_of_date=date(2026, 1, 15),
            share_price=price, shares_outstanding=shares, market_cap=price * shares, source_provider="test",
        )
    )
    db.flush()


def add_processed_document(
    db: Session,
    *,
    company_id: int,
    deal_id: int | None,
    title: str,
    chunks: list[str],
    document_type: str = "management_presentation",
) -> DealDocument:
    """A processed document whose chunks (one per list entry, one page each)
    are embedded with the configured (deterministic dev) provider."""
    suffix = unique_suffix()
    document = DealDocument(
        company_id=company_id, deal_id=deal_id, document_type=document_type, title=title,
        file_name=f"{title}.txt", file_hash=hashlib.sha256(f"{title}{suffix}{company_id}".encode()).hexdigest(),
        mime_type="text/plain", file_size=sum(len(c) for c in chunks), status="processed",
    )
    db.add(document)
    db.flush()
    provider = get_embedding_provider()
    batch = provider.embed_batch(chunks)
    for index, (text, embedded) in enumerate(zip(chunks, batch.results)):
        chunk = DocumentChunk(
            document_id=document.id, chunk_index=index, page_start=index + 1, page_end=index + 1, text=text,
            character_count=len(text), chunk_hash=hashlib.sha256(text.encode()).hexdigest(),
        )
        db.add(chunk)
        db.flush()
        db.add(DocumentPage(document_id=document.id, page_number=index + 1, text=text, character_count=len(text)))
        db.add(
            DocumentEmbedding(
                chunk_id=chunk.id, embedding=embedded.vector, embedding_model=provider.model,
                embedding_dimension=provider.dimension,
            )
        )
    db.flush()
    return document


def scenario_inputs(buyer_id: int, target_id: int, **overrides) -> DealScenarioInputs:
    defaults = dict(
        buyer_company_id=buyer_id, target_company_id=target_id,
        offer_price_per_share=Decimal("50"), target_shares_outstanding=Decimal("1000"),
        buyer_shares_outstanding=Decimal("5000"),
        cash_consideration_percent=Decimal("1"), stock_consideration_percent=Decimal("0"),
    )
    defaults.update(overrides)
    return DealScenarioInputs(**defaults)
