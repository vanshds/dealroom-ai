"""FMP Schemas for Data Normalization."""

import datetime
from pydantic import BaseModel, Field

class FMPProfile(BaseModel):
    symbol: str
    mktCap: float | None = None
    currency: str | None = None
    cik: str | None = None
    isin: str | None = None
    cusip: str | None = None
    exchangeShortName: str | None = None
    companyName: str | None = None

class FMPHistoricalPrice(BaseModel):
    date: datetime.date
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    adjClose: float | None = None
    volume: int | None = None

class FMPSharesFloat(BaseModel):
    symbol: str
    date: datetime.date
    freeFloat: float | None = None
    floatShares: float | None = None
    outstandingShares: float | None = None
    source: str | None = None

class FMPEnterpriseValue(BaseModel):
    symbol: str
    date: datetime.date
    stockPrice: float | None = None
    numberOfShares: float | None = None
    marketCapitalization: float | None = None
    minusCashAndCashEquivalents: float | None = None
    addTotalDebt: float | None = None
    enterpriseValue: float | None = None

class FMPStockSplit(BaseModel):
    date: datetime.date
    numerator: float
    denominator: float

class FMPDividend(BaseModel):
    date: datetime.date
    adjDividend: float | None = None
    dividend: float | None = None
    recordDate: str | None = None
    paymentDate: str | None = None
    declarationDate: str | None = None
