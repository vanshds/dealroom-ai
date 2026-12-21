"""FMP Adapter - normalizes FMP's stable-API responses into DealRoom's
market-data schemas. All parsing here targets response shapes verified
live against the real API (see client.py's module docstring)."""

import datetime
import logging
from decimal import Decimal

from dateutil.relativedelta import relativedelta

from app.integrations.fmp.client import FMPClient
from app.schemas.market_data import (
    CorporateActionCreate,
    MarketPriceCreate,
    MarketSnapshotCreate,
    SecurityCreate,
    SharesOutstandingHistoryCreate,
)

logger = logging.getLogger(__name__)


def _to_decimal(value) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


def _to_date(value: str) -> datetime.date:
    # enterprise-values/profile dates are sometimes "YYYY-MM-DD HH:MM:SS"
    return datetime.datetime.strptime(value[:10], "%Y-%m-%d").date()


class FMPAdapter:
    def __init__(self, client: FMPClient | None = None):
        self.client = client or FMPClient()
        self.provider_name = "FMP"

    def fetch_security_identity(self, company_id: int, symbol: str) -> SecurityCreate | None:
        profiles = self.client.get_profile(symbol)
        if not profiles:
            return None

        profile = profiles[0]

        return SecurityCreate(
            company_id=company_id,
            security_id=f"fmp_{symbol}",
            ticker=profile.get("symbol"),
            exchange=profile.get("exchange"),
            cik=profile.get("cik"),
            provider_symbol=symbol,
            isin=profile.get("isin"),
            cusip=profile.get("cusip"),
            mapping_confidence="high",
            mapping_source="FMP Profile",
        )

    def fetch_historical_prices(
        self, company_id: int, security_id: int, symbol: str, years: int = 5
    ) -> list[MarketPriceCreate]:
        date_to = datetime.date.today()
        date_from = date_to - relativedelta(years=years)

        raw_rows = self.client.get_historical_prices_raw(symbol, date_from, date_to)
        adjusted_rows = self.client.get_historical_prices_dividend_adjusted(symbol, date_from, date_to)
        adjusted_close_by_date = {}
        for row in adjusted_rows:
            try:
                adjusted_close_by_date[_to_date(row["date"])] = _to_decimal(row.get("adjClose"))
            except Exception as exc:  # noqa: BLE001 - one bad row must not break the whole batch
                logger.warning("Failed to parse adjusted price row for %s: %s", symbol, type(exc).__name__)

        result = []
        for row in raw_rows:
            try:
                price_date = _to_date(row["date"])
                result.append(
                    MarketPriceCreate(
                        company_id=company_id,
                        security_id=security_id,
                        provider_name=self.provider_name,
                        provider_symbol=symbol,
                        price_date=price_date,
                        open_price=_to_decimal(row.get("open")),
                        high_price=_to_decimal(row.get("high")),
                        low_price=_to_decimal(row.get("low")),
                        close_price=_to_decimal(row.get("close")),
                        adjusted_close=adjusted_close_by_date.get(price_date),
                        volume=row.get("volume"),
                        source_reference="historical-price-eod/full",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to parse price row for %s: %s", symbol, type(exc).__name__)

        return result

    def fetch_shares_history(self, company_id: int, security_id: int, symbol: str) -> list[SharesOutstandingHistoryCreate]:
        """Historical shares outstanding, sourced from enterprise-values
        (reported per fiscal period end, alongside debt/cash - see
        fetch_market_snapshot_inputs). FMP does not separate basic vs.
        diluted shares in this endpoint, so shares_diluted is left None
        rather than assumed equal to shares_basic."""
        rows = self.client.get_enterprise_values(symbol)
        result = []
        for row in rows:
            try:
                result.append(
                    SharesOutstandingHistoryCreate(
                        company_id=company_id,
                        security_id=security_id,
                        as_of_date=_to_date(row["date"]),
                        shares_basic=_to_decimal(row.get("numberOfShares")),
                        shares_diluted=None,  # not separated by this endpoint
                        source_provider=self.provider_name,
                        source_reference="enterprise-values",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to parse shares row for %s: %s", symbol, type(exc).__name__)
        return result

    def fetch_market_snapshots(
        self, company_id: int, security_id: int, symbol: str
    ) -> list[MarketSnapshotCreate]:
        """Builds one snapshot per fiscal period end reported by
        enterprise-values. market_cap/net_debt/enterprise_value are always
        computed by DealRoom from the raw share price/shares/debt/cash
        inputs below - FMP's own precomputed marketCapitalization/
        enterpriseValue fields are never used as authoritative, per the
        project's "never trust a provider's own calculated ratio" rule."""
        rows = self.client.get_enterprise_values(symbol)
        result = []
        for row in rows:
            try:
                as_of_date = _to_date(row["date"])
                share_price = _to_decimal(row.get("stockPrice"))
                shares_outstanding = _to_decimal(row.get("numberOfShares"))
                debt_total = _to_decimal(row.get("addTotalDebt"))
                cash_total = _to_decimal(row.get("minusCashAndCashEquivalents"))

                market_cap = share_price * shares_outstanding if share_price is not None and shares_outstanding is not None else None
                net_debt = debt_total - cash_total if debt_total is not None and cash_total is not None else None
                enterprise_value = market_cap + net_debt if market_cap is not None and net_debt is not None else None

                result.append(
                    MarketSnapshotCreate(
                        company_id=company_id,
                        security_id=security_id,
                        as_of_date=as_of_date,
                        share_price=share_price,
                        shares_outstanding=shares_outstanding,
                        diluted_shares=None,
                        market_cap=market_cap,
                        debt_total=debt_total,
                        cash_total=cash_total,
                        net_debt=net_debt,
                        enterprise_value=enterprise_value,
                        source_provider=self.provider_name,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to parse enterprise-values row for %s: %s", symbol, type(exc).__name__)
        return result

    def fetch_corporate_actions(self, security_id: int, symbol: str) -> list[CorporateActionCreate]:
        result = []

        for row in self.client.get_stock_splits(symbol):
            try:
                numerator = row.get("numerator")
                denominator = row.get("denominator")
                ratio = _to_decimal(numerator) / _to_decimal(denominator) if denominator else None
                result.append(
                    CorporateActionCreate(
                        security_id=security_id,
                        action_type="stock_split",
                        ex_date=_to_date(row["date"]),
                        ratio=ratio,
                        description=row.get("splitType"),
                        source_provider=self.provider_name,
                        source_reference="splits",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to parse split row for %s: %s", symbol, type(exc).__name__)

        for row in self.client.get_dividends(symbol):
            try:
                result.append(
                    CorporateActionCreate(
                        security_id=security_id,
                        action_type="dividend",
                        ex_date=_to_date(row["date"]),
                        record_date=_to_date(row["recordDate"]) if row.get("recordDate") else None,
                        ratio=_to_decimal(row.get("adjDividend")),
                        source_provider=self.provider_name,
                        source_reference="dividends",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to parse dividend row for %s: %s", symbol, type(exc).__name__)

        return result
