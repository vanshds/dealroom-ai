"""API tests for the Synergy Simulator endpoint. No database needed."""

from fastapi.testclient import TestClient


def test_simulate_synergies_full_realization(client: TestClient) -> None:
    response = client.post(
        "/api/v1/synergy/simulate",
        json={
            "items": [
                {
                    "category": "cost",
                    "name": "Facilities consolidation",
                    "annual_run_rate_amount": "1000",
                    "realization_percent": "1",
                    "realization_year": 1,
                    "tax_rate": "0.25",
                }
            ],
            "projection_years": 2,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["items"][0]["years"][0]["tax_effected_synergy"]["value"] == "750.00"


def test_simulate_synergies_missing_tax_rate_is_unavailable_not_zero(client: TestClient) -> None:
    response = client.post(
        "/api/v1/synergy/simulate",
        json={
            "items": [
                {
                    "category": "revenue",
                    "name": "Cross-sell",
                    "annual_run_rate_amount": "500",
                    "realization_percent": "0.5",
                    "realization_year": 2,
                }
            ],
            "projection_years": 1,
        },
    )
    assert response.status_code == 200
    body = response.json()
    year_1 = body["items"][0]["years"][0]
    # realization_year=2, realization_percent=0.5 -> year1 fraction = 0.5 * 1/2 = 0.25
    assert year_1["annual_realized_synergy"] == "125.00"
    assert year_1["tax_effected_synergy"]["value"] is None
    assert year_1["tax_effected_synergy"]["reason"] is not None
