"""API tests for the Company endpoints.

Runs against the real Postgres database (via the `api_client` fixture's
transactional session override) - no database mocking.
"""

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from app.models.company import Company
from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.models.market_data import MarketPrice, Security
from app.services import company_service

VALID_COMPANY_PAYLOAD = {
    "legal_name": "API Test Portfolio Co.",
    "ticker": "ATPC",
    "exchange": "NASDAQ",
    "country": "US",
    "sector": "Industrials",
    "industry": "Industrial Machinery",
    "description": "API test fixture company.",
    "website": "https://example.com/api-test-co",
    "currency": "USD",
    "is_public": True,
}


def _create(client: TestClient, **overrides: object) -> dict:
    payload = {**VALID_COMPANY_PAYLOAD, **overrides}
    response = client.post("/api/v1/companies", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_company_success(api_client: TestClient) -> None:
    body = _create(api_client)

    assert body["id"] is not None
    assert body["legal_name"] == VALID_COMPANY_PAYLOAD["legal_name"]
    assert body["ticker"] == "ATPC"
    assert "created_at" in body
    assert "updated_at" in body


def test_get_company_success(api_client: TestClient) -> None:
    created = _create(api_client, ticker="ATPC2")

    response = api_client.get(f"/api/v1/companies/{created['id']}")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == created["id"]
    assert body["legal_name"] == created["legal_name"]


def test_get_company_not_found(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/companies/999999999")

    assert response.status_code == 404
    body = response.json()
    assert body["error"] == "NotFoundError"
    assert "detail" in body


def test_get_company_invalid_id_type(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/companies/not-a-number")

    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "ValidationError"


def test_list_companies(api_client: TestClient) -> None:
    _create(api_client, ticker="LIST1", legal_name="List Test Alpha Co.")
    _create(api_client, ticker="LIST2", legal_name="List Test Beta Co.")

    response = api_client.get("/api/v1/companies")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] >= 2
    assert body["page"] == 1
    names = {item["legal_name"] for item in body["items"]}
    assert "List Test Alpha Co." in names or body["total"] > body["page_size"]


def test_pagination(api_client: TestClient) -> None:
    for i in range(5):
        _create(api_client, ticker=f"PAGE{i}", legal_name=f"Pagination Test Co {i}")

    first_page = api_client.get(
        "/api/v1/companies", params={"page": 1, "page_size": 2, "legal_name": "Pagination Test Co"}
    ).json()
    second_page = api_client.get(
        "/api/v1/companies", params={"page": 2, "page_size": 2, "legal_name": "Pagination Test Co"}
    ).json()

    assert first_page["total"] == 5
    assert first_page["page_size"] == 2
    assert len(first_page["items"]) == 2
    assert len(second_page["items"]) == 2
    first_ids = {item["id"] for item in first_page["items"]}
    second_ids = {item["id"] for item in second_page["items"]}
    assert first_ids.isdisjoint(second_ids)


def test_filter_by_legal_name(api_client: TestClient) -> None:
    _create(api_client, ticker="FLN1", legal_name="Zeta Uniquely Named Corp.")

    response = api_client.get("/api/v1/companies", params={"legal_name": "uniquely named"})

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["legal_name"] == "Zeta Uniquely Named Corp."


def test_filter_by_ticker(api_client: TestClient) -> None:
    _create(api_client, ticker="FTIK", legal_name="Ticker Filter Co.")

    response = api_client.get("/api/v1/companies", params={"ticker": "FTIK"})

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["ticker"] == "FTIK"


def test_search_q_matches_by_partial_legal_name(api_client: TestClient) -> None:
    """A single search box term should find a company by name without the
    caller having to know it's searching `legal_name` specifically - this
    backs the company picker combobox, which is one search box, not a
    field-per-column form."""
    _create(api_client, ticker="QMSN", legal_name="Quantum Search Microsoft-Style Corp.")

    response = api_client.get("/api/v1/companies", params={"q": "microsoft-style"})

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["ticker"] == "QMSN"


def test_search_q_matches_by_ticker(api_client: TestClient) -> None:
    _create(api_client, ticker="QSRCH", legal_name="Something Else Entirely Inc.")

    response = api_client.get("/api/v1/companies", params={"q": "qsrch"})

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["ticker"] == "QSRCH"


def test_search_q_is_case_insensitive_and_partial(api_client: TestClient) -> None:
    _create(api_client, ticker="QPART", legal_name="Partial Match Search Target Co.")

    response = api_client.get("/api/v1/companies", params={"q": "SEARCH TARGET"})

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["ticker"] == "QPART"


def test_search_q_no_results_returns_empty_not_error(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/companies", params={"q": "zzz_definitely_no_such_company_zzz"})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 0
    assert body["items"] == []


def test_filter_by_country(api_client: TestClient) -> None:
    _create(api_client, ticker="FCTY", legal_name="Country Filter Co.", country="DE")

    response = api_client.get("/api/v1/companies", params={"country": "DE", "legal_name": "Country Filter Co."})

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["country"] == "DE"


def test_filter_by_sector(api_client: TestClient) -> None:
    _create(api_client, ticker="FSEC", legal_name="Sector Filter Co.", sector="Health Care")

    response = api_client.get("/api/v1/companies", params={"sector": "Health Care", "legal_name": "Sector Filter Co."})

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["sector"] == "Health Care"


def test_filter_by_industry(api_client: TestClient) -> None:
    _create(api_client, ticker="FIND", legal_name="Industry Filter Co.", industry="Diagnostics & Research")

    response = api_client.get(
        "/api/v1/companies", params={"industry": "Diagnostics & Research", "legal_name": "Industry Filter Co."}
    )

    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["industry"] == "Diagnostics & Research"


def test_filter_by_is_public(api_client: TestClient) -> None:
    _create(api_client, ticker="FPUB", legal_name="Public Filter Co.", is_public=True)
    _create(api_client, ticker=None, exchange=None, legal_name="Private Filter Co.", is_public=False)

    response = api_client.get(
        "/api/v1/companies", params={"is_public": "false", "legal_name": "Filter Co."}
    )

    body = response.json()
    assert all(item["is_public"] is False for item in body["items"])
    assert any(item["legal_name"] == "Private Filter Co." for item in body["items"])


def test_create_company_invalid_request_data(api_client: TestClient) -> None:
    response = api_client.post(
        "/api/v1/companies",
        json={"legal_name": "", "country": "USA", "currency": "US"},
    )

    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "ValidationError"
    assert isinstance(body["detail"], list)


def test_create_company_rejects_non_http_website(api_client: TestClient) -> None:
    response = api_client.post(
        "/api/v1/companies",
        json={**VALID_COMPANY_PAYLOAD, "ticker": "BADURL", "website": "javascript:alert(1)"},
    )

    assert response.status_code == 422
    assert response.json()["error"] == "ValidationError"


def test_create_company_duplicate_ticker_exchange(api_client: TestClient) -> None:
    _create(api_client, ticker="DUPE", exchange="NYSE", legal_name="First Duplicate Co.")

    response = api_client.post(
        "/api/v1/companies",
        json={**VALID_COMPANY_PAYLOAD, "ticker": "DUPE", "exchange": "NYSE", "legal_name": "Second Duplicate Co."},
    )

    assert response.status_code == 409
    body = response.json()
    assert body["error"] == "ConflictError"


def test_universe_stats_returns_cheap_db_aggregates(api_client: TestClient) -> None:
    """Dashboard aggregates must be plain DB counts, never external calls -
    this must stay fast and never 404/500 regardless of universe size."""
    response = api_client.get("/api/v1/companies/universe-stats")

    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["total_companies"], int)
    assert isinstance(body["companies_with_financial_data"], int)
    assert isinstance(body["companies_with_market_data"], int)
    assert isinstance(body["companies_with_valuation_ready_data"], int)
    # valuation-ready requires both financial AND market data, so it can
    # never exceed either individual count.
    assert body["companies_with_valuation_ready_data"] <= body["companies_with_financial_data"]
    assert body["companies_with_valuation_ready_data"] <= body["companies_with_market_data"]


def test_universe_stats_route_does_not_shadow_company_id_route(api_client: TestClient) -> None:
    """Regression guard: /companies/universe-stats must not be swallowed by
    the /companies/{company_id} route (which would try to parse
    "universe-stats" as an int and 422)."""
    response = api_client.get("/api/v1/companies/universe-stats")

    assert response.status_code == 200


def _make_financial_company(db_session, ticker: str, legal_name: str) -> Company:
    company = Company(
        legal_name=legal_name,
        ticker=ticker,
        exchange="NASDAQ",
        country="US",
        sector="Technology",
        industry="Software",
        currency="USD",
        is_public=True,
    )
    db_session.add(company)
    db_session.flush()

    period = FinancialPeriod(
        company_id=company.id,
        fiscal_year=2024,
        fiscal_period="FY",
        period_type="annual",
        period_start=date(2023, 1, 1),
        period_end=date(2023, 12, 31),
    )
    db_session.add(period)
    db_session.flush()

    statement = FinancialStatement(
        period_id=period.id,
        statement_type="income_statement",
        source="test",
        source_reference="test-income",
    )
    db_session.add(statement)
    db_session.flush()

    def _get_or_create_line_item(statement_type: str, code: str, name: str) -> FinancialLineItem:
        item = db_session.query(FinancialLineItem).filter_by(statement_type=statement_type, code=code).first()
        if item is not None:
            return item
        item = FinancialLineItem(statement_type=statement_type, code=code, name=name)
        db_session.add(item)
        db_session.flush()
        return item

    income_revenue = _get_or_create_line_item("income_statement", "revenue", "Revenue")
    net_income = _get_or_create_line_item("income_statement", "net_income", "Net Income")
    operating_income = _get_or_create_line_item("income_statement", "operating_income", "Operating Income")
    depreciation = _get_or_create_line_item(
        "income_statement",
        "depreciation_and_amortization",
        "Depreciation & Amortization",
    )
    equity = _get_or_create_line_item("balance_sheet", "stockholders_equity", "Shareholders Equity")

    db_session.add_all(
        [
            FinancialValue(
                statement_id=statement.id,
                line_item_id=income_revenue.id,
                value=Decimal("1000"),
                currency="USD",
                unit="currency",
                scale="units",
                value_type="reported",
            ),
            FinancialValue(
                statement_id=statement.id,
                line_item_id=net_income.id,
                value=Decimal("200"),
                currency="USD",
                unit="currency",
                scale="units",
                value_type="reported",
            ),
            FinancialValue(
                statement_id=statement.id,
                line_item_id=operating_income.id,
                value=Decimal("300"),
                currency="USD",
                unit="currency",
                scale="units",
                value_type="reported",
            ),
            FinancialValue(
                statement_id=statement.id,
                line_item_id=depreciation.id,
                value=Decimal("50"),
                currency="USD",
                unit="currency",
                scale="units",
                value_type="reported",
            ),
            FinancialValue(
                statement_id=statement.id,
                line_item_id=equity.id,
                value=Decimal("5000"),
                currency="USD",
                unit="currency",
                scale="units",
                value_type="reported",
            ),
        ]
    )
    db_session.flush()
    return company


def test_market_data_readiness_requires_security_and_market_inputs(db_session) -> None:
    company = _make_financial_company(db_session, "READ1", "Readiness Company One")
    readiness = company_service.market_data_readiness_for_company(db_session, company.id)

    assert readiness["has_market_data"] is False
    assert readiness["has_security_mapping"] is False

    security = Security(
        company_id=company.id,
        security_id="READ1-SEC",
        ticker="READ1",
        provider_symbol="READ1",
        mapping_confidence="high",
        mapping_source="test",
    )
    db_session.add(security)
    db_session.flush()
    db_session.add(
        MarketPrice(
            company_id=company.id,
            security_id=security.id,
            provider_name="Alpha Vantage",
            provider_symbol="READ1",
            price_date=date(2024, 2, 1),
            close_price=Decimal("42.50"),
            source_reference="test-price",
        )
    )
    db_session.flush()

    readiness = company_service.market_data_readiness_for_company(db_session, company.id)
    assert readiness["has_security_mapping"] is True
    assert readiness["has_market_price"] is True
    assert readiness["has_market_data"] is True


def test_valuation_readiness_allows_dcf_without_comps(db_session) -> None:
    company = _make_financial_company(db_session, "READ2", "Readiness Company Two")
    readiness = company_service.valuation_readiness_for_company(db_session, company.id)

    assert readiness["dcf_ready"] is True
    assert readiness["comps_ready"] is False
    assert readiness["full_valuation_ready"] is False


def test_universe_stats_include_granular_valuation_counts(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/companies/universe-stats")

    assert response.status_code == 200
    body = response.json()
    for key in (
        "total_companies",
        "companies_with_financial_data",
        "companies_with_market_data",
        "dcf_ready_companies",
        "comps_ready_companies",
        "full_valuation_ready_companies",
        "companies_with_valuation_ready_data",
    ):
        assert key in body
        assert isinstance(body[key], int)
