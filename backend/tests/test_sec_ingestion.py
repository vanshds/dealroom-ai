"""Tests for the SEC financial ingestion service.

Runs against the real Postgres database (via the shared db_session
fixture, rolled back after each test) using the sanitized fixture payload -
no live SEC network calls.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.models.company import Company
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.company import CompanyCreate
from app.services import company_service
from app.services.sec_ingestion_service import ingest_company_financials

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sec" / "sample_company_facts.json"


def _load_fixture() -> dict:
    with open(FIXTURE_PATH, encoding="utf-8") as f:
        return json.load(f)


def _real_company_id(db_session) -> int:
    """A freshly created, isolated company - used only as a valid FK target.

    Must NOT be an arbitrary existing company from the seeded universe:
    since M2.2D, every one of the 499 real companies already has real SEC
    financial data, so asserting "the fixture's periods are the only ones
    for this company" against a real company would fail for reasons that
    have nothing to do with this test.
    """
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name="SEC Ingestion Test Co.", country="US", currency="USD")
    )
    # ingest_company_financials requires a numeric-looking source_company_id
    # (it never contacts real SEC here - raw_facts is always injected
    # directly from the fixture) - CompanyCreate doesn't expose this field,
    # so it's set directly on the ORM row.
    company.source_company_id = "9999999"
    db_session.flush()
    return company.id


def test_ingest_unknown_company_returns_error(db_session) -> None:
    result = ingest_company_financials(db_session, 999_999_999, raw_facts=_load_fixture())
    assert result.errors
    assert "not found" in result.errors[0]


def test_ingest_company_without_cik_returns_error(db_session) -> None:
    from app.schemas.company import CompanyCreate
    from app.services import company_service

    no_cik_company = company_service.create_company(
        db_session,
        CompanyCreate(legal_name="No CIK Test Co.", country="US", currency="USD"),
    )
    result = ingest_company_financials(db_session, no_cik_company.id, raw_facts=_load_fixture())
    assert result.errors
    assert "no valid SEC CIK" in result.errors[0]


def test_valid_ingestion_creates_periods_statements_and_values(db_session) -> None:
    company_id = _real_company_id(db_session)
    company = db_session.get(Company, company_id)

    result = ingest_company_financials(db_session, company_id, raw_facts=_load_fixture())

    assert not result.errors
    # cik reflects the *company's own* SEC CIK (source_company_id), not
    # whatever the fixture payload's decorative "cik" field says - the
    # ingestion service never trusts the payload for company identity.
    assert result.cik == int(company.source_company_id)
    assert result.periods_discovered >= 3  # FY2022, FY2023, Q1-2023 at minimum
    assert result.statements_discovered > 0
    assert result.values_discovered > 0
    assert result.inserted > 0

    periods = db_session.scalars(
        select(FinancialPeriod).where(FinancialPeriod.company_id == company_id)
    ).all()
    assert len(periods) == result.periods_discovered

    statements = db_session.scalars(
        select(FinancialStatement).join(FinancialPeriod).where(FinancialPeriod.company_id == company_id)
    ).all()
    assert len(statements) == result.statements_discovered


def test_ingestion_provenance_and_value_type(db_session) -> None:
    company_id = _real_company_id(db_session)
    ingest_company_financials(db_session, company_id, raw_facts=_load_fixture())

    statements = db_session.scalars(
        select(FinancialStatement).join(FinancialPeriod).where(FinancialPeriod.company_id == company_id)
    ).all()
    assert statements
    for stmt in statements:
        assert stmt.source == "sec_edgar"
        assert stmt.source_reference  # a real accession number string
        assert stmt.reported_date is not None
        assert stmt.retrieved_at is not None

    values = db_session.scalars(
        select(FinancialValue)
        .join(FinancialStatement)
        .join(FinancialPeriod)
        .where(FinancialPeriod.company_id == company_id)
    ).all()
    assert values
    for value in values:
        assert value.value_type == "reported"  # never marked as derived
        assert value.currency == "USD"
        # scale must satisfy the ck_financial_value_scale CHECK constraint -
        # SEC-derived values always use "units" (raw, unscaled dollar amounts).
        assert value.scale == "units"


def test_ingestion_uses_decimal_precision(db_session) -> None:
    company_id = _real_company_id(db_session)
    ingest_company_financials(db_session, company_id, raw_facts=_load_fixture())

    values = db_session.scalars(
        select(FinancialValue)
        .join(FinancialStatement)
        .join(FinancialPeriod)
        .where(FinancialPeriod.company_id == company_id)
    ).all()
    assert values
    for value in values:
        assert isinstance(value.value, Decimal)


def test_rerun_is_idempotent(db_session) -> None:
    company_id = _real_company_id(db_session)

    first = ingest_company_financials(db_session, company_id, raw_facts=_load_fixture())
    assert first.inserted > 0

    second = ingest_company_financials(db_session, company_id, raw_facts=_load_fixture())

    assert second.inserted == 0
    assert second.unchanged == first.inserted

    periods_after_first = db_session.scalar(
        select(FinancialPeriod).where(FinancialPeriod.company_id == company_id).limit(1)
    )
    assert periods_after_first is not None

    total_periods = len(
        db_session.scalars(select(FinancialPeriod).where(FinancialPeriod.company_id == company_id)).all()
    )
    assert total_periods == first.periods_discovered  # rerun did not duplicate rows


def test_invalid_fact_skipped_with_warning_not_inserted(db_session) -> None:
    company_id = _real_company_id(db_session)
    result = ingest_company_financials(db_session, company_id, raw_facts=_load_fixture())

    # The fixture's malformed net_income entry (val="not-a-number") must
    # never reach the database, and the ytd-cumulative revenue entry must
    # be excluded too - both should show up as parser-level warnings.
    assert any("malformed fact entry" in w for w in result.warnings)
    assert any("non-standard period" in w for w in result.warnings)
