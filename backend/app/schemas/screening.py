"""Pydantic schemas for deterministic company screening."""

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.company import CompanyRead


class ScreeningCriteria(BaseModel):
    legal_name: str | None = Field(default=None, max_length=255)
    ticker: str | None = Field(default=None, max_length=20)
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    sector: str | None = Field(default=None, max_length=100)
    industry: str | None = Field(default=None, max_length=100)
    is_public: bool | None = None

    @field_validator("legal_name", "ticker", "sector", "industry", mode="before")
    @classmethod
    def normalize_text(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        return stripped or None

    @field_validator("country", mode="before")
    @classmethod
    def normalize_country(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        return stripped.upper() or None


class ScreeningRequest(BaseModel):
    criteria: ScreeningCriteria = Field(default_factory=ScreeningCriteria)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class ScreeningResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[CompanyRead]
    total: int
    page: int
    page_size: int
    pages: int
    criteria: ScreeningCriteria
