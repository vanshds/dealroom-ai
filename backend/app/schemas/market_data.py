"""Market Data Pydantic schemas."""

import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class SecurityBase(BaseModel):
    company_id: int
    security_id: str
    ticker: str | None = None
    exchange: str | None = None
    cik: str | None = None
    provider_symbol: str | None = None
    isin: str | None = None
    cusip: str | None = None
    start_date: datetime.date | None = None
    end_date: datetime.date | None = None
    active_flag: bool = True
    mapping_confidence: str | None = None
    mapping_source: str | None = None


class SecurityCreate(SecurityBase):
    pass


class SecurityRead(SecurityBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


class MarketPriceBase(BaseModel):
    company_id: int
    security_id: int
    provider_id: str | None = None
    provider_name: str
    provider_symbol: str
    exchange: str | None = None
    price_date: datetime.date
    open_price: Decimal | None = None
    high_price: Decimal | None = None
    low_price: Decimal | None = None
    close_price: Decimal | None = None
    adjusted_close: Decimal | None = None
    volume: int | None = None
    currency: str | None = None
    source_reference: str | None = None
    quality_status: str | None = None
    raw_payload_hash: str | None = None


class MarketPriceCreate(MarketPriceBase):
    pass


class MarketPriceRead(MarketPriceBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    retrieval_timestamp: datetime.datetime


class SharesOutstandingHistoryBase(BaseModel):
    company_id: int
    security_id: int
    as_of_date: datetime.date
    shares_basic: Decimal | None = None
    shares_diluted: Decimal | None = None
    share_class: str | None = None
    source_provider: str
    source_reference: str | None = None
    effective_date: datetime.date | None = None
    quality_status: str | None = None


class SharesOutstandingHistoryCreate(SharesOutstandingHistoryBase):
    pass


class SharesOutstandingHistoryRead(SharesOutstandingHistoryBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    retrieval_timestamp: datetime.datetime


class CorporateActionBase(BaseModel):
    security_id: int
    action_type: str
    effective_date: datetime.date | None = None
    ex_date: datetime.date
    record_date: datetime.date | None = None
    ratio: Decimal | None = None
    description: str | None = None
    adjustment_factor: Decimal | None = None
    source_provider: str
    source_reference: str | None = None


class CorporateActionCreate(CorporateActionBase):
    pass


class CorporateActionRead(CorporateActionBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    retrieval_timestamp: datetime.datetime


class MarketSnapshotBase(BaseModel):
    company_id: int
    security_id: int
    as_of_date: datetime.date
    share_price: Decimal | None = None
    shares_outstanding: Decimal | None = None
    diluted_shares: Decimal | None = None
    market_cap: Decimal | None = None
    debt_total: Decimal | None = None
    cash_total: Decimal | None = None
    net_debt: Decimal | None = None
    enterprise_value: Decimal | None = None
    source_provider: str
    quality_status: str | None = None


class MarketSnapshotCreate(MarketSnapshotBase):
    pass


class MarketSnapshotRead(MarketSnapshotBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    retrieval_timestamp: datetime.datetime


class MarketDataProvenanceBase(BaseModel):
    provider_name: str
    endpoint: str
    request_identifier: str | None = None
    response_hash: str | None = None
    raw_payload_reference: str | None = None
    normalized_table: str | None = None
    status: str
    notes: str | None = None


class MarketDataProvenanceCreate(MarketDataProvenanceBase):
    pass


class MarketDataProvenanceRead(MarketDataProvenanceBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    retrieval_timestamp: datetime.datetime
    created_at: datetime.datetime

