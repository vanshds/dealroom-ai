"""Validation schema for the imported company-universe snapshot."""

from pydantic import BaseModel, Field, field_validator


class CompanyUniverseRecord(BaseModel):
    source: str = Field(min_length=1, max_length=100)
    source_company_id: str = Field(min_length=1, max_length=100)
    legal_name: str = Field(min_length=1, max_length=255)
    ticker: str | None = Field(default=None, max_length=20, pattern=r"^[A-Z0-9][A-Z0-9.-]{0,19}$")
    exchange: str | None = Field(default=None, max_length=50)
    country: str = Field(pattern=r"^[A-Z]{2}$")
    sector: str | None = Field(default=None, max_length=100)
    industry: str | None = Field(default=None, max_length=100)
    website: str | None = Field(default=None, max_length=255)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    is_public: bool = True

    @field_validator("source", "source_company_id", "legal_name", "ticker", "exchange", "sector", "industry", "website", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        return stripped or None

    @field_validator("country", "currency", mode="before")
    @classmethod
    def normalize_code(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return value.strip().upper()

    @field_validator("ticker", "exchange", mode="before")
    @classmethod
    def normalize_market_text(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return value.strip().upper() or None
