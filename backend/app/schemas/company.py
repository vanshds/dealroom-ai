"""Pydantic schemas for the Company API contract.

Kept separate from app.models.company.Company (the ORM entity) so the
database's internal shape and the API's public shape can evolve
independently.
"""

from datetime import datetime
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CompanyBase(BaseModel):
    legal_name: str = Field(..., min_length=1, max_length=255)
    ticker: str | None = Field(default=None, max_length=20)
    exchange: str | None = Field(default=None, max_length=50)
    country: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    sector: str | None = Field(default=None, max_length=100)
    industry: str | None = Field(default=None, max_length=100)
    description: str | None = None
    website: str | None = Field(default=None, max_length=255)
    currency: str = Field(..., pattern=r"^[A-Z]{3}$", description="ISO 4217 currency code")
    is_public: bool = False

    @field_validator("website")
    @classmethod
    def validate_website(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Website must be an absolute HTTP or HTTPS URL")
        return value


class CompanyCreate(CompanyBase):
    pass


class CompanyRead(CompanyBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime
    source: str | None = None
    source_company_id: str | None = None


class CompanyListResponse(BaseModel):
    items: list[CompanyRead]
    total: int
    page: int
    page_size: int
    pages: int


class CompanyUniverseStats(BaseModel):
    """Dashboard aggregates based on the actual data present in the database.

    Market data is provider-neutral and requires a usable security mapping plus at
    least one price, share-history, or market-snapshot record. Valuation readiness
    is split by methodology so the dashboard reflects what the engine can do
    without pretending every missing metric is a total failure.
    """

    total_companies: int
    companies_with_financial_data: int
    companies_with_market_data: int
    dcf_ready_companies: int
    comps_ready_companies: int
    full_valuation_ready_companies: int
    companies_with_valuation_ready_data: int
