"""API tests for deterministic screening against the imported real universe."""

from math import ceil

from fastapi.testclient import TestClient


def all_companies(client: TestClient) -> list[dict]:
    response = client.get("/api/v1/companies", params={"page": 1, "page_size": 100})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] >= 499
    items = list(body["items"])
    for page in range(2, body["pages"] + 1):
        response = client.get(
            "/api/v1/companies", params={"page": page, "page_size": 100}
        )
        assert response.status_code == 200, response.text
        items.extend(response.json()["items"])
    return items


def screen(client: TestClient, criteria: dict | None = None, **overrides: object) -> dict:
    response = client.post(
        "/api/v1/companies/screen",
        json={"criteria": criteria or {}, **overrides},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_screen_no_criteria_returns_imported_universe(api_client: TestClient) -> None:
    companies = all_companies(api_client)
    body = screen(api_client)

    assert body["total"] == len(companies)
    assert [item["id"] for item in body["items"]] == [item["id"] for item in companies[:20]]
    assert body["criteria"]["is_public"] is None
    assert all(item["source"] == "sp500-sec-cik" for item in body["items"])


def test_screen_by_country(api_client: TestClient) -> None:
    companies = all_companies(api_client)
    expected = [item for item in companies if item["country"] == "US"]

    body = screen(api_client, {"country": "us"})

    assert body["total"] == len(expected)
    assert all(item["country"] == "US" for item in body["items"])


def test_screen_by_sector(api_client: TestClient) -> None:
    companies = all_companies(api_client)
    expected = [item for item in companies if item["sector"] == "Information Technology"]

    body = screen(api_client, {"sector": "information technology"})

    assert body["total"] == len(expected)
    assert all(item["sector"] == "Information Technology" for item in body["items"])


def test_screen_by_industry(api_client: TestClient) -> None:
    companies = all_companies(api_client)
    expected = [item for item in companies if item["industry"] == "Application Software"]

    body = screen(api_client, {"industry": "application software"})

    assert body["total"] == len(expected)
    assert all(item["industry"] == "Application Software" for item in body["items"])


def test_screen_by_public_and_private_status(api_client: TestClient) -> None:
    companies = all_companies(api_client)
    public = screen(api_client, {"is_public": True})

    private_payload = {
        "legal_name": "Screening Private Regression Co.",
        "country": "US",
        "currency": "USD",
        "is_public": False,
    }
    created = api_client.post("/api/v1/companies", json=private_payload)
    assert created.status_code == 201, created.text
    private = screen(api_client, {"is_public": False, "legal_name": "Screening Private"})

    assert public["total"] == len(companies)
    assert all(item["is_public"] for item in public["items"])
    assert private["total"] == 1
    assert private["items"][0]["legal_name"] == private_payload["legal_name"]


def test_screen_by_partial_name_and_exact_ticker(api_client: TestClient) -> None:
    name_result = screen(api_client, {"legal_name": "apple"})
    ticker_result = screen(api_client, {"ticker": "aapl"})

    assert name_result["total"] == 1
    assert name_result["items"][0]["ticker"] == "AAPL"
    assert ticker_result["total"] == 1
    assert ticker_result["items"][0]["ticker"] == "AAPL"


def test_screen_combines_criteria_with_and_logic(api_client: TestClient) -> None:
    companies = all_companies(api_client)
    expected = [
        item
        for item in companies
        if item["country"] == "US"
        and item["sector"] == "Health Care"
        and item["is_public"] is True
    ]

    body = screen(
        api_client,
        {"country": "US", "sector": "Health Care", "is_public": True},
    )

    assert body["total"] == len(expected)
    assert {item["legal_name"] for item in body["items"]} == {
        item["legal_name"] for item in expected[:20]
    }


def test_screen_zero_matches(api_client: TestClient) -> None:
    body = screen(api_client, {"legal_name": "No Such Company 999"})

    assert body["items"] == []
    assert body["total"] == 0
    assert body["pages"] == 0


def test_screen_pagination_and_metadata(api_client: TestClient) -> None:
    companies = all_companies(api_client)
    first_page = screen(api_client, {}, page=1, page_size=50)
    second_page = screen(api_client, {}, page=2, page_size=50)

    assert first_page["total"] == len(companies)
    assert first_page["page_size"] == 50
    assert first_page["pages"] == ceil(len(companies) / 50)
    assert len(first_page["items"]) == 50
    assert len(second_page["items"]) == 50
    assert {item["id"] for item in first_page["items"]}.isdisjoint(
        {item["id"] for item in second_page["items"]}
    )


def test_screen_rejects_invalid_criteria_and_pagination(api_client: TestClient) -> None:
    invalid_country = api_client.post(
        "/api/v1/companies/screen", json={"criteria": {"country": "USA"}}
    )
    invalid_page = api_client.post(
        "/api/v1/companies/screen", json={"criteria": {}, "page": 0}
    )
    invalid_page_size = api_client.post(
        "/api/v1/companies/screen", json={"criteria": {}, "page_size": 101}
    )

    assert invalid_country.status_code == 422
    assert invalid_page.status_code == 422
    assert invalid_page_size.status_code == 422
