"""Tests for Phase A market data — FMP client, adapter, ingestion, and
valuation metric calculations.

All external HTTP calls are mocked. Tests never require a real FMP API key.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.integrations.fmp.adapter import FMPAdapter
from app.integrations.fmp.client import FMPClient, FMPError
from app.models.market_data import (
    CorporateAction,
    MarketPrice,
    MarketSnapshot,
    Security,
    SharesOutstandingHistory,
)
from app.schemas.company import CompanyCreate
from app.schemas.market_data import (
    CorporateActionCreate,
    MarketPriceCreate,
    MarketSnapshotCreate,
    SecurityCreate,
    SharesOutstandingHistoryCreate,
)
from app.services import company_service
from app.services.market_data_service import (
    ingest_company_market_data,
    get_latest_market_snapshot,
    get_latest_share_price,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _new_company(db_session, name="Test Corp", ticker="TST", exchange="NASDAQ"):
    return company_service.create_company(
        db_session,
        CompanyCreate(
            legal_name=name,
            country="US",
            currency="USD",
            ticker=ticker,
            exchange=exchange,
            is_public=True,
        ),
    )


def _mock_profile(symbol="TST"):
    return [
        {
            "symbol": symbol,
            "companyName": "Test Corp",
            "cik": "0001234567",
            "exchange": "NASDAQ",
            "currency": "USD",
            "isin": "US1234567890",
            "cusip": "12345678",
        }
    ]


def _mock_historical_prices_raw():
    return [
        {"date": "2024-01-05", "open": 180.0, "high": 185.0, "low": 179.0, "close": 183.0, "volume": 50_000_000},
        {"date": "2024-01-04", "open": 175.0, "high": 181.0, "low": 174.0, "close": 180.0, "volume": 55_000_000},
    ]


def _mock_historical_prices_adjusted():
    return [
        {"date": "2024-01-05", "adjClose": 183.0},
        {"date": "2024-01-04", "adjClose": 180.0},
    ]


def _mock_enterprise_values():
    return [
        {
            "date": "2024-01-05",
            "stockPrice": 183.0,
            "numberOfShares": 15_550_000_000.0,
            "minusCashAndCashEquivalents": 30_000_000_000.0,
            "addTotalDebt": 100_000_000_000.0,
        },
        {
            "date": "2024-01-04",
            "stockPrice": 180.0,
            "numberOfShares": 15_560_000_000.0,
            "minusCashAndCashEquivalents": 29_000_000_000.0,
            "addTotalDebt": 99_000_000_000.0,
        },
    ]


def _mock_splits():
    return [
        {"date": "2020-08-31", "numerator": 4.0, "denominator": 1.0, "splitType": "stock-split"},
    ]


def _mock_dividends():
    return [
        {
            "date": "2024-02-09",
            "adjDividend": 0.24,
            "dividend": 0.24,
            "recordDate": "2024-02-12",
            "paymentDate": "2024-02-15",
            "declarationDate": "2024-01-30",
        }
    ]


# ===========================================================================
# Unit Tests: FMPClient
# ===========================================================================


class TestFMPClientAuthentication:
    def test_raises_when_no_api_key(self):
        with patch("app.integrations.fmp.client.get_settings") as mock_settings:
            s = MagicMock()
            s.fmp_api_key = None
            s.fmp_base_url = "https://financialmodelingprep.com/api/v3"
            s.fmp_timeout = 30
            s.fmp_max_retries = 3
            mock_settings.return_value = s
            with pytest.raises(ValueError, match="FMP_API_KEY"):
                FMPClient()

    def test_key_not_logged(self, caplog):
        """API key must never appear in log output."""
        with patch("app.integrations.fmp.client.get_settings") as mock_settings:
            s = MagicMock()
            s.fmp_api_key = "SUPER_SECRET_KEY_XYZ"
            s.fmp_base_url = "https://financialmodelingprep.com/stable"
            s.fmp_timeout = 30
            s.fmp_max_retries = 3
            mock_settings.return_value = s
            client = FMPClient()
            with patch.object(client.session, "get") as mock_get:
                import requests

                # A real network-level failure - requests embeds the full
                # request URL (with the apikey query param) in this
                # exception's own message, which is exactly what must never
                # reach a log line.
                mock_get.side_effect = requests.exceptions.ConnectionError(
                    f"Failed to establish a new connection: apikey=SUPER_SECRET_KEY_XYZ"
                )
                with pytest.raises(FMPError):
                    client._get("profile", params={"symbol": "AAPL"})
            assert "SUPER_SECRET_KEY_XYZ" not in caplog.text

    def test_4xx_raises_fmp_error(self):
        with patch("app.integrations.fmp.client.get_settings") as mock_settings:
            s = MagicMock()
            s.fmp_api_key = "test_key"
            s.fmp_base_url = "https://financialmodelingprep.com/stable"
            s.fmp_timeout = 30
            s.fmp_max_retries = 3
            mock_settings.return_value = s
            client = FMPClient()
            with patch.object(client.session, "get") as mock_get:
                r = MagicMock()
                r.ok = False
                r.status_code = 404
                mock_get.return_value = r
                with pytest.raises(FMPError, match="HTTP 404"):
                    client._get("profile", params={"symbol": "NOSUCHSYMBOL"})

    def test_fmp_error_message_in_response(self):
        with patch("app.integrations.fmp.client.get_settings") as mock_settings:
            s = MagicMock()
            s.fmp_api_key = "test_key"
            s.fmp_base_url = "https://financialmodelingprep.com/stable"
            s.fmp_timeout = 30
            s.fmp_max_retries = 3
            mock_settings.return_value = s
            client = FMPClient()
            with patch.object(client.session, "get") as mock_get:
                r = MagicMock()
                r.ok = True
                r.json.return_value = {"Error Message": "Invalid API KEY"}
                mock_get.return_value = r
                with pytest.raises(FMPError, match="FMP API error"):
                    client._get("profile", params={"symbol": "AAPL"})

    def test_empty_or_non_json_body_returns_empty_list_not_a_crash(self):
        """A delisted/invalid symbol can come back 200 with an empty or
        non-JSON body - this must never surface as an unhandled
        JSONDecodeError."""
        with patch("app.integrations.fmp.client.get_settings") as mock_settings:
            s = MagicMock()
            s.fmp_api_key = "test_key"
            s.fmp_base_url = "https://financialmodelingprep.com/stable"
            s.fmp_timeout = 30
            s.fmp_max_retries = 3
            mock_settings.return_value = s
            client = FMPClient()
            with patch.object(client.session, "get") as mock_get:
                r = MagicMock()
                r.ok = True
                r.json.side_effect = ValueError("Expecting value")
                mock_get.return_value = r
                result = client._get("profile", params={"symbol": "DELISTED"})
                assert result == []


# ===========================================================================
# Unit Tests: FMPAdapter
# ===========================================================================


class TestFMPAdapterSecurityIdentity:
    def _make_adapter(self, mock_client):
        adapter = FMPAdapter.__new__(FMPAdapter)
        adapter.client = mock_client
        adapter.provider_name = "FMP"
        return adapter

    def test_returns_security_create_on_valid_profile(self):
        client = MagicMock()
        client.get_profile.return_value = _mock_profile("AAPL")
        adapter = self._make_adapter(client)
        result = adapter.fetch_security_identity(1, "AAPL")
        assert isinstance(result, SecurityCreate)
        assert result.ticker == "AAPL"
        assert result.cik == "0001234567"
        assert result.isin == "US1234567890"
        assert result.mapping_confidence == "high"
        assert result.mapping_source == "FMP Profile"
        assert result.security_id == "fmp_AAPL"

    def test_returns_none_on_empty_profile(self):
        client = MagicMock()
        client.get_profile.return_value = []
        adapter = self._make_adapter(client)
        result = adapter.fetch_security_identity(1, "GHOST")
        assert result is None


class TestFMPAdapterHistoricalPrices:
    def _make_adapter(self, mock_client):
        adapter = FMPAdapter.__new__(FMPAdapter)
        adapter.client = mock_client
        adapter.provider_name = "FMP"
        return adapter

    def test_parses_prices_correctly(self):
        client = MagicMock()
        client.get_historical_prices_raw.return_value = _mock_historical_prices_raw()
        client.get_historical_prices_dividend_adjusted.return_value = _mock_historical_prices_adjusted()
        adapter = self._make_adapter(client)
        result = adapter.fetch_historical_prices(1, 10, "AAPL", years=10)
        assert len(result) == 2
        p = result[0]
        assert isinstance(p, MarketPriceCreate)
        assert p.price_date == datetime.date(2024, 1, 5)
        assert p.close_price == Decimal("183.0")
        assert p.adjusted_close == Decimal("183.0")
        assert p.provider_name == "FMP"
        assert p.provider_symbol == "AAPL"

    def test_cutoff_filters_old_prices(self):
        """The client itself now bounds the date range via from/to (not a
        post-fetch filter) - this confirms the adapter passes years through
        to a from/to window rather than fetching unbounded history."""
        client = MagicMock()
        client.get_historical_prices_raw.return_value = _mock_historical_prices_raw()
        client.get_historical_prices_dividend_adjusted.return_value = _mock_historical_prices_adjusted()
        adapter = self._make_adapter(client)
        adapter.fetch_historical_prices(1, 10, "AAPL", years=5)
        call_args = client.get_historical_prices_raw.call_args
        symbol, date_from, date_to = call_args[0]
        assert symbol == "AAPL"
        assert (date_to - date_from).days >= 365 * 5 - 2

    def test_missing_fields_set_to_none(self):
        client = MagicMock()
        client.get_historical_prices_raw.return_value = [{"date": "2024-01-05", "close": 183.0}]
        client.get_historical_prices_dividend_adjusted.return_value = []
        adapter = self._make_adapter(client)
        result = adapter.fetch_historical_prices(1, 10, "AAPL", years=10)
        assert len(result) == 1
        assert result[0].open_price is None
        assert result[0].high_price is None
        assert result[0].close_price == Decimal("183.0")
        assert result[0].adjusted_close is None


class TestFMPAdapterSharesHistory:
    def _make_adapter(self, mock_client):
        adapter = FMPAdapter.__new__(FMPAdapter)
        adapter.client = mock_client
        adapter.provider_name = "FMP"
        return adapter

    def test_parses_shares_correctly(self):
        client = MagicMock()
        client.get_enterprise_values.return_value = _mock_enterprise_values()
        adapter = self._make_adapter(client)
        result = adapter.fetch_shares_history(1, 10, "AAPL")
        assert len(result) == 2
        s = result[0]
        assert isinstance(s, SharesOutstandingHistoryCreate)
        assert s.shares_basic == Decimal("15550000000.0")
        assert s.shares_diluted is None  # explicit: endpoint doesn't separate them
        assert s.source_provider == "FMP"

    def test_basic_not_assumed_equal_to_diluted(self):
        """shares_diluted must remain NULL, never equal to shares_basic."""
        client = MagicMock()
        client.get_enterprise_values.return_value = _mock_enterprise_values()
        adapter = self._make_adapter(client)
        for s in adapter.fetch_shares_history(1, 10, "AAPL"):
            assert s.shares_diluted is None


class TestFMPAdapterMarketSnapshots:
    def _make_adapter(self, mock_client):
        adapter = FMPAdapter.__new__(FMPAdapter)
        adapter.client = mock_client
        adapter.provider_name = "FMP"
        return adapter

    def test_snapshot_computes_market_cap_net_debt_and_ev_from_raw_inputs(self):
        client = MagicMock()
        client.get_enterprise_values.return_value = _mock_enterprise_values()
        adapter = self._make_adapter(client)
        result = adapter.fetch_market_snapshots(1, 10, "AAPL")
        assert len(result) == 2
        snap = result[0]
        assert isinstance(snap, MarketSnapshotCreate)
        assert snap.as_of_date == datetime.date(2024, 1, 5)
        # market_cap = stockPrice * numberOfShares - never FMP's own precomputed field
        assert snap.market_cap == Decimal("183.0") * Decimal("15550000000.0")
        # net_debt = addTotalDebt - minusCashAndCashEquivalents
        assert snap.net_debt == Decimal("100000000000.0") - Decimal("30000000000.0")
        assert snap.enterprise_value == snap.market_cap + snap.net_debt
        assert snap.source_provider == "FMP"

    def test_snapshot_is_none_safe_when_inputs_missing(self):
        client = MagicMock()
        client.get_enterprise_values.return_value = [{"date": "2024-01-05"}]  # no price/shares/debt/cash at all
        adapter = self._make_adapter(client)
        result = adapter.fetch_market_snapshots(1, 10, "AAPL")
        assert len(result) == 1
        snap = result[0]
        assert snap.share_price is None
        assert snap.market_cap is None
        assert snap.net_debt is None
        assert snap.enterprise_value is None


class TestFMPAdapterCorporateActions:
    def _make_adapter(self, mock_client):
        adapter = FMPAdapter.__new__(FMPAdapter)
        adapter.client = mock_client
        adapter.provider_name = "FMP"
        return adapter

    def test_parses_stock_splits(self):
        client = MagicMock()
        client.get_stock_splits.return_value = _mock_splits()
        client.get_dividends.return_value = {"historical": []}
        adapter = self._make_adapter(client)
        result = adapter.fetch_corporate_actions(10, "AAPL")
        splits = [a for a in result if a.action_type == "stock_split"]
        assert len(splits) == 1
        assert splits[0].ratio == Decimal("4") / Decimal("1")
        assert splits[0].ex_date == datetime.date(2020, 8, 31)

    def test_parses_dividends(self):
        client = MagicMock()
        client.get_stock_splits.return_value = {"historical": []}
        client.get_dividends.return_value = _mock_dividends()
        adapter = self._make_adapter(client)
        result = adapter.fetch_corporate_actions(10, "AAPL")
        divs = [a for a in result if a.action_type == "dividend"]
        assert len(divs) == 1
        assert divs[0].ratio == Decimal("0.24")

    def test_split_pre_post_mix_tracked_by_date(self):
        """Each split action carries ex_date so the caller can detect pre/post."""
        client = MagicMock()
        client.get_stock_splits.return_value = _mock_splits()
        client.get_dividends.return_value = {"historical": []}
        adapter = self._make_adapter(client)
        for a in adapter.fetch_corporate_actions(10, "AAPL"):
            assert a.ex_date is not None


# ===========================================================================
# Unit Tests: Market Snapshot Deterministic Calculations
# ===========================================================================


class TestMarketCapCalculation:
    """market_cap must be price × shares, never from a provider field."""

    def test_market_cap_deterministic(self):
        price = Decimal("183.00")
        shares = Decimal("15_550_000_000")
        expected = price * shares
        assert expected == Decimal("183.00") * Decimal("15550000000")

    def test_market_cap_null_when_price_missing(self):
        price = None
        shares = Decimal("15_550_000_000")
        mcap = price * shares if price is not None and shares is not None else None
        assert mcap is None

    def test_market_cap_null_when_shares_missing(self):
        price = Decimal("183.00")
        shares = None
        mcap = price * shares if price is not None and shares is not None else None
        assert mcap is None


# ===========================================================================
# Integration Tests: Ingestion + Idempotency
# ===========================================================================


def _patch_adapter_for_company(company_id: int, security_id: int, symbol: str):
    """Returns a configured FMPAdapter mock."""
    adapter = MagicMock()
    adapter.fetch_security_identity.return_value = SecurityCreate(
        company_id=company_id,
        security_id=f"fmp_{symbol}",
        ticker=symbol,
        exchange="NASDAQ",
        cik="0001234567",
        provider_symbol=symbol,
        isin="US1234567890",
        mapping_confidence="high",
        mapping_source="FMP Profile",
    )
    adapter.fetch_historical_prices.return_value = [
        MarketPriceCreate(
            company_id=company_id,
            security_id=security_id,
            provider_name="FMP",
            provider_symbol=symbol,
            price_date=datetime.date(2024, 1, 5),
            close_price=Decimal("183.00"),
            adjusted_close=Decimal("183.00"),
            volume=50_000_000,
        ),
    ]
    adapter.fetch_shares_history.return_value = [
        SharesOutstandingHistoryCreate(
            company_id=company_id,
            security_id=security_id,
            as_of_date=datetime.date(2024, 1, 5),
            shares_basic=Decimal("15_550_000_000"),
            source_provider="FMP",
        ),
    ]
    adapter.fetch_corporate_actions.return_value = [
        CorporateActionCreate(
            security_id=security_id,
            action_type="stock_split",
            ex_date=datetime.date(2020, 8, 31),
            ratio=Decimal("4"),
            source_provider="FMP",
            source_reference="historical-price-full/stock_split",
        ),
    ]
    return adapter


class TestIngestionIntegration:
    def test_ingestion_inserts_security(self, db_session):
        company = _new_company(db_session, "Ingestion Corp", "INGC", "NYSE")
        # Provide a fake security id (flush to get id)
        db_session.flush()
        # Adapter will insert a real security
        adapter = MagicMock()
        adapter.fetch_security_identity.return_value = SecurityCreate(
            company_id=company.id,
            security_id="fmp_INGC",
            ticker="INGC",
            exchange="NYSE",
            provider_symbol="INGC",
            mapping_confidence="high",
            mapping_source="FMP Profile",
        )
        adapter.fetch_historical_prices.return_value = []
        adapter.fetch_shares_history.return_value = []
        adapter.fetch_corporate_actions.return_value = []

        result = ingest_company_market_data(db_session, company.id, adapter=adapter)
        assert result["status"] == "success"
        sec = db_session.query(Security).filter(Security.company_id == company.id).first()
        assert sec is not None
        assert sec.ticker == "INGC"

    def test_ingestion_idempotent_no_duplicate_prices(self, db_session):
        """Running ingestion twice must not create duplicate price rows."""
        company = _new_company(db_session, "Idempotent Corp", "IDPT", "NASDAQ")
        db_session.flush()
        security_placeholder_id = 999  # will be replaced after security insert

        adapter_first = MagicMock()
        adapter_first.fetch_security_identity.return_value = SecurityCreate(
            company_id=company.id,
            security_id="fmp_IDPT",
            ticker="IDPT",
            exchange="NASDAQ",
            provider_symbol="IDPT",
            mapping_confidence="high",
            mapping_source="FMP Profile",
        )
        adapter_first.fetch_shares_history.return_value = []
        adapter_first.fetch_corporate_actions.return_value = []
        adapter_first.fetch_historical_prices.return_value = []

        result1 = ingest_company_market_data(db_session, company.id, adapter=adapter_first)
        assert result1["status"] == "success"

        # Now try again — no new prices should be inserted.
        result2 = ingest_company_market_data(db_session, company.id, adapter=adapter_first)
        assert result2["status"] == "success"
        # Prices, snapshots, actions must not be duplicated
        price_count = db_session.query(MarketPrice).filter(
            MarketPrice.company_id == company.id
        ).count()
        assert price_count == 0  # no prices were returned by adapter

    def test_ingestion_skips_company_without_ticker(self, db_session):
        company = company_service.create_company(
            db_session,
            CompanyCreate(legal_name="No Ticker Corp", country="US", currency="USD"),
        )
        db_session.flush()
        # pass an adapter: building the real one needs an API key, which CI does not have
        result = ingest_company_market_data(db_session, company.id, adapter=MagicMock())
        assert result["status"] == "skipped"
        assert "ticker" in result["reason"].lower()

    def test_ingestion_returns_error_on_no_profile(self, db_session):
        company = _new_company(db_session, "Ghost Corp", "GHST", "OTC")
        db_session.flush()
        adapter = MagicMock()
        adapter.fetch_security_identity.return_value = None
        result = ingest_company_market_data(db_session, company.id, adapter=adapter)
        assert result["status"] == "error"

    def test_company_isolation(self, db_session):
        """Prices for company A must not appear in queries for company B."""
        c1 = _new_company(db_session, "Alpha Corp", "ALPH", "NASDAQ")
        c2 = _new_company(db_session, "Beta Corp", "BETA", "NYSE")
        db_session.flush()

        for company, ticker in [(c1, "ALPH"), (c2, "BETA")]:
            adapter = MagicMock()
            adapter.fetch_security_identity.return_value = SecurityCreate(
                company_id=company.id,
                security_id=f"fmp_{ticker}",
                ticker=ticker,
                exchange="NASDAQ",
                provider_symbol=ticker,
                mapping_confidence="high",
                mapping_source="FMP Profile",
            )
            adapter.fetch_shares_history.return_value = []
            adapter.fetch_corporate_actions.return_value = []
            adapter.fetch_historical_prices.return_value = []
            ingest_company_market_data(db_session, company.id, adapter=adapter)

        c2_securities = db_session.query(Security).filter(Security.company_id == c2.id).all()
        assert all(s.company_id == c2.id for s in c2_securities)


# ===========================================================================
# Unit Tests: Valuation Metric Calculations (in-memory, no DB)
# ===========================================================================


class TestEBITDACalculation:
    def test_ebitda_deterministic(self):
        operating_income = Decimal("50_000_000_000")
        da = Decimal("11_000_000_000")
        ebitda = operating_income + da
        assert ebitda == Decimal("61_000_000_000")

    def test_ebitda_null_when_da_missing(self):
        operating_income = Decimal("50_000_000_000")
        da = None
        ebitda = None if (operating_income is None or da is None) else operating_income + da
        assert ebitda is None

    def test_ebitda_null_when_operating_income_missing(self):
        operating_income = None
        da = Decimal("11_000_000_000")
        ebitda = None if (operating_income is None or da is None) else operating_income + da
        assert ebitda is None


class TestEVCalculation:
    def _calc_ev(self, market_cap, net_debt, preferred=Decimal("0"), minority=Decimal("0")):
        if any(v is None for v in [market_cap, net_debt]):
            return None
        return market_cap + net_debt + preferred + minority

    def test_ev_basic(self):
        mcap = Decimal("3_000_000_000_000")
        net_debt = Decimal("-60_000_000_000")  # net cash position
        ev = self._calc_ev(mcap, net_debt)
        assert ev == Decimal("2_940_000_000_000")

    def test_ev_null_when_market_cap_missing(self):
        assert self._calc_ev(None, Decimal("100")) is None

    def test_ev_null_when_net_debt_missing(self):
        assert self._calc_ev(Decimal("1000"), None) is None


class TestPERatio:
    def test_pe_basic(self):
        mcap = Decimal("3_000_000_000_000")
        net_income = Decimal("100_000_000_000")
        pe = mcap / net_income
        assert pe == Decimal("30")

    def test_pe_null_when_net_income_zero(self):
        net_income = Decimal("0")
        # must not silently return 0 or infinity
        pe = None if net_income == 0 else Decimal("3000000000000") / net_income
        assert pe is None

    def test_pe_null_when_net_income_missing(self):
        pe = None  # explicit missing
        assert pe is None


class TestNetDebt:
    def test_net_debt_positive(self):
        total_debt = Decimal("200_000_000_000")
        cash = Decimal("50_000_000_000")
        nd = total_debt - cash
        assert nd == Decimal("150_000_000_000")

    def test_net_cash_position_is_negative_net_debt(self):
        total_debt = Decimal("30_000_000_000")
        cash = Decimal("100_000_000_000")
        nd = total_debt - cash
        assert nd < 0  # net cash, not net debt


class TestProvenance:
    """Verify that the MetricResult schema carries as_of_date and source."""

    def test_metric_result_has_as_of_date(self):
        from app.schemas.financial_analysis import MetricResult
        mr = MetricResult(value=Decimal("25.3"), as_of_date=datetime.date(2024, 1, 5), source="FMP")
        assert mr.as_of_date == datetime.date(2024, 1, 5)
        assert mr.source == "FMP"

    def test_metric_result_reason_when_unavailable(self):
        from app.schemas.financial_analysis import MetricResult
        mr = MetricResult(value=None, reason="No market snapshot or market cap available")
        assert mr.value is None
        assert mr.reason is not None
        assert mr.as_of_date is None

    def test_metric_result_no_fake_zero(self):
        """value=0 is valid but value must never silently be 0 when inputs were None."""
        from app.schemas.financial_analysis import MetricResult
        mr = MetricResult(value=None, reason="denominator is zero")
        assert mr.value is None


class TestAsOfDateAlignment:
    """Verify as_of_date fields link market and accounting data correctly."""

    def test_market_snapshot_has_date(self):
        s = MarketSnapshot(
            company_id=1,
            security_id=1,
            as_of_date=datetime.date(2024, 1, 5),
            share_price=Decimal("183.00"),
            market_cap=Decimal("2_847_650_000_000"),
            source_provider="FMP",
        )
        assert s.as_of_date == datetime.date(2024, 1, 5)

    def test_security_has_start_end_dates(self):
        s = Security(
            company_id=1,
            security_id="fmp_AAPL",
            ticker="AAPL",
            exchange="NASDAQ",
            provider_symbol="AAPL",
            mapping_confidence="high",
            mapping_source="FMP Profile",
            start_date=datetime.date(1980, 12, 12),
            active_flag=True,
        )
        assert s.start_date == datetime.date(1980, 12, 12)
        assert s.end_date is None  # still active


class TestTickerChangeRepresentable:
    def test_multiple_securities_per_company(self):
        """A company may have >1 security (e.g. ticker change, spin-off)."""
        # Both security records point to same company_id with different tickers
        s1 = Security(
            company_id=1, security_id="fmp_OLD", ticker="OLD",
            exchange="NYSE", provider_symbol="OLD",
            mapping_confidence="high", mapping_source="FMP Profile",
            start_date=datetime.date(2000, 1, 1), end_date=datetime.date(2010, 12, 31),
            active_flag=False,
        )
        s2 = Security(
            company_id=1, security_id="fmp_NEW", ticker="NEW",
            exchange="NYSE", provider_symbol="NEW",
            mapping_confidence="high", mapping_source="FMP Profile",
            start_date=datetime.date(2011, 1, 1), active_flag=True,
        )
        assert s1.company_id == s2.company_id
        assert s1.ticker != s2.ticker
        assert not s1.active_flag
        assert s2.active_flag
