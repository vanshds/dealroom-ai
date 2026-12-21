"""Tests for the on-demand Finnhub market-snapshot backfill.

All external HTTP calls are mocked - no real Finnhub API key is required.
Separate from the FMP ingestion pipeline entirely (see
app.services.finnhub_backfill_service's own module docstring for why).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
import requests

from app.integrations.finnhub.client import FinnhubClient, FinnhubError
from app.models.market_data import MarketSnapshot, Security
from app.schemas.company import CompanyCreate
from app.services import company_service
from app.services.finnhub_backfill_service import backfill_market_snapshot
from backfill_finnhub_market_data import get_uncovered_companies


def _new_company(db_session, name="Backfill Test Co.", ticker="BTC1"):
    return company_service.create_company(
        db_session,
        CompanyCreate(legal_name=name, country="US", currency="USD", ticker=ticker, exchange="NYSE", is_public=True),
    )


def _mock_settings(api_key="test_finnhub_key"):
    s = MagicMock()
    s.finnhub_api_key = api_key
    s.finnhub_base_url = "https://finnhub.io/api/v1"
    s.finnhub_timeout = 15
    return s


# ---------------------------------------------------------------------------
# FinnhubClient
# ---------------------------------------------------------------------------


class TestFinnhubClientAuthentication:
    def test_raises_when_no_api_key(self):
        with patch("app.integrations.finnhub.client.get_settings", return_value=_mock_settings(api_key=None)):
            with pytest.raises(ValueError, match="FINNHUB_API_KEY"):
                FinnhubClient()

    def test_key_not_logged(self, caplog):
        with patch("app.integrations.finnhub.client.get_settings", return_value=_mock_settings("SUPER_SECRET_XYZ")):
            client = FinnhubClient()
            with patch.object(client.session, "get") as mock_get:
                mock_get.side_effect = requests.exceptions.ConnectionError(
                    "Failed to establish a new connection: token=SUPER_SECRET_XYZ"
                )
                with pytest.raises(FinnhubError):
                    client._get("quote", params={"symbol": "TST"})
            assert "SUPER_SECRET_XYZ" not in caplog.text

    def test_4xx_raises_finnhub_error(self):
        with patch("app.integrations.finnhub.client.get_settings", return_value=_mock_settings()):
            client = FinnhubClient()
            with patch.object(client.session, "get") as mock_get:
                r = MagicMock()
                r.ok = False
                r.status_code = 403
                mock_get.return_value = r
                with pytest.raises(FinnhubError, match="403"):
                    client.get_quote("TST")


# ---------------------------------------------------------------------------
# backfill_market_snapshot
# ---------------------------------------------------------------------------


def _patch_finnhub(quote: dict, profile: dict):
    return patch.multiple(
        "app.services.finnhub_backfill_service.FinnhubClient",
        __init__=lambda self, *a, **k: None,
        get_quote=lambda self, symbol: quote,
        get_company_profile=lambda self, symbol: profile,
    )


def test_backfill_creates_snapshot_with_dealroom_computed_market_cap(db_session) -> None:
    company = _new_company(db_session, "Finnhub Target Co.", "FHTC")

    with _patch_finnhub(
        quote={"c": 101.29, "t": 1758758400},
        profile={"shareOutstanding": 1730.38, "marketCapitalization": 175000.0},  # close to ours (<20%): our own price x shares still wins
    ):
        result = backfill_market_snapshot(db_session, company.id)

    assert result["status"] == "success"
    # DealRoom computes market cap itself (price x shares) - never copies
    # the provider's own marketCapitalization field.
    expected_market_cap = Decimal("101.29") * (Decimal("1730.38") * Decimal(1_000_000))
    assert Decimal(result["market_cap"]) == expected_market_cap

    snapshot = db_session.get(MarketSnapshot, result["snapshot_id"])
    assert snapshot.source_provider == "Finnhub"
    assert snapshot.share_price == Decimal("101.29")


def test_backfill_reuses_existing_security_for_company(db_session) -> None:
    company = _new_company(db_session, "Existing Security Co.", "EXSC")
    existing_security = Security(
        company_id=company.id, security_id="prior_mapping", ticker="EXSC",
        provider_symbol="EXSC", mapping_confidence="high", mapping_source="test",
    )
    db_session.add(existing_security)
    db_session.flush()

    with _patch_finnhub(quote={"c": 50.0, "t": 1758758400}, profile={"shareOutstanding": 100.0}):
        result = backfill_market_snapshot(db_session, company.id)

    assert result["status"] == "success"
    snapshot = db_session.get(MarketSnapshot, result["snapshot_id"])
    assert snapshot.security_id == existing_security.id
    assert db_session.query(Security).filter(Security.company_id == company.id).count() == 1


def test_backfill_skips_when_snapshot_already_exists_for_that_date(db_session) -> None:
    company = _new_company(db_session, "Duplicate Date Co.", "DDCO")
    quote = {"c": 50.0, "t": 1758758400}
    profile = {"shareOutstanding": 100.0}

    with _patch_finnhub(quote=quote, profile=profile):
        first = backfill_market_snapshot(db_session, company.id)
        second = backfill_market_snapshot(db_session, company.id)

    assert first["status"] == "success"
    assert second["status"] == "skipped"


def test_backfill_reports_error_when_no_ticker(db_session) -> None:
    company = company_service.create_company(
        db_session, CompanyCreate(legal_name="No Ticker Co.", country="US", currency="USD", ticker=None)
    )

    result = backfill_market_snapshot(db_session, company.id)

    assert result["status"] == "skipped"
    assert "ticker" in result["reason"].lower()


def test_backfill_reports_error_when_company_not_found(db_session) -> None:
    result = backfill_market_snapshot(db_session, 999999999)

    assert result["status"] == "error"
    assert "not found" in result["reason"].lower()


def test_bulk_candidates_skip_only_companies_with_mapped_market_artifacts(db_session) -> None:
    uncovered = _new_company(db_session, "Uncovered Public Co.", "UNCV")
    mapped_without_data = _new_company(db_session, "Mapping Only Co.", "MAPO")
    covered = _new_company(db_session, "Covered Snapshot Co.", "COVR")

    mapped_security = Security(
        company_id=mapped_without_data.id,
        security_id="mapo-security",
        ticker="MAPO",
        provider_symbol="MAPO",
        mapping_confidence="medium",
        mapping_source="test",
    )
    covered_security = Security(
        company_id=covered.id,
        security_id="covr-security",
        ticker="COVR",
        provider_symbol="COVR",
        mapping_confidence="medium",
        mapping_source="test",
    )
    db_session.add_all([mapped_security, covered_security])
    db_session.flush()
    db_session.add(
        MarketSnapshot(
            company_id=covered.id,
            security_id=covered_security.id,
            as_of_date=date(2025, 1, 2),
            share_price=Decimal("10"),
            shares_outstanding=Decimal("100"),
            market_cap=Decimal("1000"),
            source_provider="test",
        )
    )
    db_session.flush()

    candidates = dict(get_uncovered_companies(db_session))

    assert candidates[uncovered.id] == "UNCV"
    assert candidates[mapped_without_data.id] == "MAPO"
    assert covered.id not in candidates


def test_backfill_reports_provider_error_when_quote_missing_usable_data(db_session) -> None:
    company = _new_company(db_session, "No Quote Co.", "NOQT")

    with _patch_finnhub(quote={}, profile={}):
        result = backfill_market_snapshot(db_session, company.id)

    assert result["status"] == "error"
    assert "NOQT" in result["reason"]


def test_backfill_flags_and_corrects_share_class_mismatch(db_session) -> None:
    """Berkshire-style: the profile reports Class A share count while the quote
    is the Class B price, so price x shares is ~1000x too small. When it
    disagrees with the provider's own market cap by >20%, shares are derived
    from the provider cap and the row is flagged - never stored silently wrong."""
    company = _new_company(db_session, "Share Class Co.", "SHCL")

    with _patch_finnhub(
        quote={"c": 500.0, "t": 1758758400},
        profile={"shareOutstanding": 1.44, "marketCapitalization": 960000.0},
    ):
        result = backfill_market_snapshot(db_session, company.id)

    assert result["status"] == "success"
    snapshot = db_session.get(MarketSnapshot, result["snapshot_id"])
    assert snapshot.quality_status == "shares_derived_from_provider_market_cap"
    assert abs(snapshot.market_cap - Decimal(960000) * Decimal(1_000_000)) < Decimal(1000)
    assert snapshot.shares_outstanding > Decimal(1_000_000_000)


def test_backfill_leaves_quality_status_empty_when_cross_check_passes(db_session) -> None:
    company = _new_company(db_session, "Consistent Co.", "CNSS")

    with _patch_finnhub(
        quote={"c": 50.0, "t": 1758758400},
        profile={"shareOutstanding": 100.0, "marketCapitalization": 5000.0},
    ):
        result = backfill_market_snapshot(db_session, company.id)

    snapshot = db_session.get(MarketSnapshot, result["snapshot_id"])
    assert snapshot.quality_status is None
    assert snapshot.market_cap == Decimal("50.0") * Decimal(100) * Decimal(1_000_000)
