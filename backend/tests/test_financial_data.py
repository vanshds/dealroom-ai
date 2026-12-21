import datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.company import CompanyCreate
from app.schemas.financial import FinancialPeriodCreate, FinancialValueCreate
from app.services import company_service


def company_ids(db_session) -> tuple[int, int]:
    """Two freshly created, isolated companies - NOT arbitrary existing
    ones. Since M2.2D, every real company in the universe already has real
    SEC financial data (including, for many, an exact calendar-year FY2025
    period), which would collide with this module's synthetic period_for()
    fixtures on the FinancialPeriod uniqueness constraint."""
    first = company_service.create_company(
        db_session, CompanyCreate(legal_name="Financial Data Test Co. A", country="US", currency="USD")
    )
    second = company_service.create_company(
        db_session, CompanyCreate(legal_name="Financial Data Test Co. B", country="US", currency="USD")
    )
    return first.id, second.id


def get_or_create_line_item(db_session, statement_type: str, code: str, name: str) -> FinancialLineItem:
    """financial_line_items is a shared catalog (unique on statement_type+code) -
    tests must not assume it's empty, since real ingestion populates it too."""
    existing = (
        db_session.query(FinancialLineItem)
        .filter(FinancialLineItem.statement_type == statement_type, FinancialLineItem.code == code)
        .first()
    )
    if existing is not None:
        return existing
    item = FinancialLineItem(statement_type=statement_type, code=code, name=name)
    db_session.add(item)
    db_session.flush()
    return item


def period_for(db_session, company_id: int, *, year: int = 2025, quarter: bool = False) -> FinancialPeriod:
    period = FinancialPeriod(
        company_id=company_id,
        fiscal_year=year,
        fiscal_period="Q1" if quarter else "FY",
        period_type="quarterly" if quarter else "annual",
        period_start=datetime.date(year, 1, 1),
        period_end=datetime.date(year, 3, 31) if quarter else datetime.date(year, 12, 31),
    )
    db_session.add(period)
    db_session.flush()
    return period


def test_create_period_with_actual_annual_and_quarter_dates(db_session) -> None:
    company_id, other_company_id = company_ids(db_session)

    annual = period_for(db_session, company_id)
    quarterly = period_for(db_session, other_company_id, quarter=True)

    assert annual.period_type == "annual"
    assert annual.period_end == datetime.date(2025, 12, 31)
    assert quarterly.period_type == "quarterly"
    assert quarterly.period_end == datetime.date(2025, 3, 31)


def test_period_schema_rejects_invalid_dates_and_labels() -> None:
    with pytest.raises(ValidationError):
        FinancialPeriodCreate(
            company_id=1,
            fiscal_year=2025,
            fiscal_period="FY",
            period_type="annual",
            period_start=datetime.date(2025, 12, 31),
            period_end=datetime.date(2025, 1, 1),
        )

    with pytest.raises(ValidationError):
        FinancialPeriodCreate(
            company_id=1,
            fiscal_year=2025,
            fiscal_period="Q1",
            period_type="annual",
            period_start=datetime.date(2025, 1, 1),
            period_end=datetime.date(2025, 12, 31),
        )


def test_create_all_statement_types_and_multiple_line_items(db_session) -> None:
    company_id, _ = company_ids(db_session)
    period = period_for(db_session, company_id)
    # financial_line_items is a shared catalog (unique on statement_type+code),
    # not test-owned data - get-or-create rather than assuming it's empty,
    # since real ingestion (e.g. M2.2A's SEC pilot) legitimately populates it.
    line_items = [
        get_or_create_line_item(db_session, "income_statement", "revenue", "Revenue"),
        get_or_create_line_item(db_session, "income_statement", "ebitda", "EBITDA"),
        get_or_create_line_item(db_session, "balance_sheet", "cash", "Cash"),
        get_or_create_line_item(db_session, "cash_flow", "free_cash_flow", "Free Cash Flow"),
    ]
    db_session.flush()

    statements = [
        FinancialStatement(
            period_id=period.id,
            statement_type=statement_type,
            source="test-fixture",
            source_reference=f"fixture-{statement_type}",
        )
        for statement_type in ("income_statement", "balance_sheet", "cash_flow")
    ]
    db_session.add_all(statements)
    db_session.flush()

    assert {statement.statement_type for statement in period.statements} == {
        "income_statement",
        "balance_sheet",
        "cash_flow",
    }
    assert len(line_items) == 4


def test_financial_value_preserves_decimal_currency_scale_type_and_provenance(db_session) -> None:
    company_id, _ = company_ids(db_session)
    period = period_for(db_session, company_id)
    line_item = get_or_create_line_item(db_session, "income_statement", "revenue", "Revenue")
    statement = FinancialStatement(
        period=period,
        statement_type="income_statement",
        source="test-provider",
        source_reference="document-2025",
    )
    db_session.add_all([line_item, statement])
    db_session.flush()

    value = FinancialValue(
        statement=statement,
        line_item=line_item,
        value=Decimal("1250.1250000000"),
        currency="USD",
        unit="currency",
        scale="millions",
        value_type="reported",
        source="test-provider",
        source_reference="document-2025#revenue",
    )
    derived = FinancialValue(
        statement=statement,
        line_item=get_or_create_line_item(db_session, "income_statement", "ebitda", "EBITDA"),
        value=Decimal("120.5"),
        currency="USD",
        unit="currency",
        scale="millions",
        value_type="derived",
    )
    db_session.add_all([value, derived])
    db_session.flush()

    assert value.value == Decimal("1250.1250000000")
    assert value.scale == "millions"
    assert value.value_type == "reported"
    assert value.source_reference == "document-2025#revenue"
    assert derived.value_type == "derived"


def test_value_schema_normalizes_currency_and_requires_valid_numeric_value() -> None:
    value = FinancialValueCreate(
        statement_id=1,
        line_item_id=1,
        value="100.25",
        currency="usd",
        scale="millions",
    )

    assert value.value == Decimal("100.25")
    assert value.currency == "USD"

    with pytest.raises(ValidationError):
        FinancialValueCreate(statement_id=1, line_item_id=1, value="not-a-number")


def test_foreign_key_integrity_and_duplicate_prevention(db_session) -> None:
    company_id, _ = company_ids(db_session)
    period = period_for(db_session, company_id)

    duplicate_period = FinancialPeriod(
        company_id=company_id,
        fiscal_year=period.fiscal_year,
        fiscal_period=period.fiscal_period,
        period_type=period.period_type,
        period_start=period.period_start,
        period_end=period.period_end,
    )
    db_session.add(duplicate_period)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    invalid_period = FinancialPeriod(
        company_id=999_999_999,
        fiscal_year=2025,
        fiscal_period="FY",
        period_type="annual",
        period_start=datetime.date(2025, 1, 1),
        period_end=datetime.date(2025, 12, 31),
    )
    db_session.add(invalid_period)
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_value_schema_accepts_valid_scales_case_insensitively() -> None:
    for raw_scale, expected in [("units", "units"), ("Millions", "millions"), ("BILLIONS", "billions"), ("  thousands  ", "thousands")]:
        value = FinancialValueCreate(statement_id=1, line_item_id=1, value="1", scale=raw_scale)
        assert value.scale == expected


def test_value_schema_rejects_unsupported_scale() -> None:
    with pytest.raises(ValidationError):
        FinancialValueCreate(statement_id=1, line_item_id=1, value="1", scale="lakhs")


def test_scale_check_constraint_rejects_invalid_scale_bypassing_schema(db_session) -> None:
    """Defense in depth: even a direct ORM write that skips Pydantic
    entirely must be blocked by the DB CHECK constraint."""
    company_id, _ = company_ids(db_session)
    period = period_for(db_session, company_id, year=2024)
    line_item = get_or_create_line_item(db_session, "income_statement", "revenue", "Revenue")
    statement = FinancialStatement(
        period=period, statement_type="income_statement", source="test", source_reference="scale-test"
    )
    db_session.add(statement)
    db_session.flush()

    bad_value = FinancialValue(
        statement_id=statement.id, line_item_id=line_item.id, value=Decimal("1"), scale="Millions"
    )
    db_session.add(bad_value)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_existing_units_scale_remains_valid_under_new_constraint(db_session) -> None:
    """The scale used by every existing SEC-ingested value ('units') and the
    pre-existing manual-entry scale ('millions', used above in
    test_financial_value_preserves_decimal_currency_scale_type_and_provenance)
    must both still be accepted after adding the CHECK constraint."""
    company_id, _ = company_ids(db_session)
    period = period_for(db_session, company_id, year=2023)
    line_item = get_or_create_line_item(db_session, "income_statement", "net_income", "Net Income")
    statement = FinancialStatement(
        period=period, statement_type="income_statement", source="test", source_reference="scale-compat-test"
    )
    db_session.add(statement)
    db_session.flush()

    units_value = FinancialValue(
        statement_id=statement.id, line_item_id=line_item.id, value=Decimal("42"), scale="units"
    )
    db_session.add(units_value)
    db_session.flush()  # must not raise

    assert units_value.scale == "units"
