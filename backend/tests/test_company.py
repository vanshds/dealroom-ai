import pytest
from pydantic import ValidationError
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import NotFoundError
from app.db.session import engine
from app.schemas.company import CompanyCreate
from app.services import company_service


def test_companies_table_created_by_migration() -> None:
    inspector = inspect(engine)
    assert "companies" in inspector.get_table_names()

    columns = {col["name"] for col in inspector.get_columns("companies")}
    expected = {
        "id",
        "legal_name",
        "ticker",
        "exchange",
        "country",
        "sector",
        "industry",
        "description",
        "website",
        "currency",
        "is_public",
        "source",
        "source_company_id",
        "created_at",
        "updated_at",
    }
    assert expected.issubset(columns)

    unique_constraints = inspector.get_unique_constraints("companies")
    assert any(
        set(uc["column_names"]) == {"ticker", "exchange"} for uc in unique_constraints
    )
    assert any(
        set(uc["column_names"]) == {"source", "source_company_id"}
        for uc in unique_constraints
    )


def _sample_company_data(**overrides: object) -> CompanyCreate:
    data: dict[str, object] = {
        "legal_name": "Test Portfolio Company Inc.",
        "ticker": "TPCI",
        "exchange": "NASDAQ",
        "country": "US",
        "sector": "Industrials",
        "industry": "Industrial Machinery",
        "description": "Unit test fixture company.",
        "website": "https://example.com/test-portfolio-co",
        "currency": "USD",
        "is_public": True,
    }
    data.update(overrides)
    return CompanyCreate(**data)


def test_create_company(db_session) -> None:
    company = company_service.create_company(db_session, _sample_company_data())

    assert company.id is not None
    assert company.legal_name == "Test Portfolio Company Inc."
    assert company.ticker == "TPCI"
    assert company.created_at is not None
    assert company.updated_at is not None


def test_get_company(db_session) -> None:
    created = company_service.create_company(db_session, _sample_company_data(ticker="TPC2"))

    fetched = company_service.get_company(db_session, created.id)

    assert fetched.id == created.id
    assert fetched.legal_name == created.legal_name


def test_get_company_not_found(db_session) -> None:
    with pytest.raises(NotFoundError):
        company_service.get_company(db_session, 999_999_999)


def test_list_companies(db_session) -> None:
    company_service.create_company(
        db_session, _sample_company_data(ticker="TPC3", legal_name="Alpha Test Co.")
    )
    company_service.create_company(
        db_session, _sample_company_data(ticker="TPC4", legal_name="Beta Test Co.")
    )

    companies = company_service.list_companies(db_session, limit=1000)
    names = {c.legal_name for c in companies}

    assert {"Alpha Test Co.", "Beta Test Co."}.issubset(names)


def test_company_create_rejects_empty_legal_name() -> None:
    with pytest.raises(ValidationError):
        CompanyCreate(legal_name="", country="US", currency="USD")


def test_company_create_rejects_invalid_country_code() -> None:
    with pytest.raises(ValidationError):
        CompanyCreate(legal_name="Bad Country Co.", country="USA", currency="USD")


def test_company_create_rejects_invalid_currency_code() -> None:
    with pytest.raises(ValidationError):
        CompanyCreate(legal_name="Bad Currency Co.", country="US", currency="US")


def test_company_create_rejects_non_http_website() -> None:
    with pytest.raises(ValidationError):
        CompanyCreate(
            legal_name="Bad Website Co.",
            country="US",
            currency="USD",
            website="javascript:alert(1)",
        )


def test_ticker_exchange_uniqueness_constraint(db_session) -> None:
    company_service.create_company(
        db_session, _sample_company_data(ticker="DUPX", exchange="NYSE")
    )

    with pytest.raises(IntegrityError):
        company_service.create_company(
            db_session,
            _sample_company_data(legal_name="Different Name Co.", ticker="DUPX", exchange="NYSE"),
        )
