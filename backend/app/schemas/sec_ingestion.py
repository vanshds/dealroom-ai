"""Result schema for a single company's SEC ingestion run."""

from pydantic import BaseModel


class SecIngestionResult(BaseModel):
    company_id: int
    cik: int
    entity_name: str | None = None
    periods_discovered: int = 0
    statements_discovered: int = 0
    values_discovered: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    warnings: list[str] = []
    errors: list[str] = []

    @property
    def ok(self) -> bool:
        return not self.errors
