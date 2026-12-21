"""Repeatable importer for the real company-universe snapshot."""

from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.company import Company
from app.schemas.company_universe import CompanyUniverseRecord

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCE_PATH = REPOSITORY_ROOT / "data" / "reference" / "companies.csv"
DEMO_COMPANY_NAMES = {
    "Acme Industrial Holdings, Inc.",
    "Northbridge Software Group Ltd.",
    "Meridian Specialty Foods GmbH",
    "Sakura Precision Robotics K.K.",
    "Beacon Health Diagnostics Corp.",
}


@dataclass(frozen=True)
class ImportReport:
    source_rows: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    invalid: int = 0
    duplicates: int = 0
    removed_demo: int = 0
    errors: tuple[str, ...] = ()

    @property
    def final_rows_processed(self) -> int:
        return self.inserted + self.updated + self.unchanged


def _record_values(record: CompanyUniverseRecord) -> dict[str, object]:
    return record.model_dump(exclude={"source", "source_company_id"}) | {
        "source": record.source,
        "source_company_id": record.source_company_id,
    }


def import_company_universe(
    db: Session,
    source_path: Path = DEFAULT_SOURCE_PATH,
    *,
    remove_demo: bool = True,
) -> ImportReport:
    """Validate and upsert a CSV snapshot by `(source, source_company_id)`."""
    import csv

    errors: list[str] = []
    records: list[CompanyUniverseRecord] = []
    seen_ids: set[tuple[str, str]] = set()
    source_rows = 0
    invalid = 0
    duplicates = 0

    with source_path.open(newline="", encoding="utf-8-sig") as source_file:
        for line_number, row in enumerate(csv.DictReader(source_file), start=2):
            source_rows += 1
            try:
                record = CompanyUniverseRecord.model_validate(row)
            except ValidationError as exc:
                invalid += 1
                errors.append(f"line {line_number}: {exc.errors()[0]['msg']}")
                continue

            identity = (record.source, record.source_company_id)
            if identity in seen_ids:
                duplicates += 1
                errors.append(f"line {line_number}: duplicate {identity[0]}:{identity[1]}")
                continue
            seen_ids.add(identity)
            records.append(record)

    removed_demo = 0
    if remove_demo:
        result = db.execute(
            delete(Company).where(
                Company.source.is_(None),
                Company.legal_name.in_(DEMO_COMPANY_NAMES),
            )
        )
        removed_demo = result.rowcount or 0

    inserted = 0
    updated = 0
    unchanged = 0
    for record_number, record in enumerate(records, start=1):
        values = _record_values(record)
        existing = db.scalar(
            select(Company).where(
                Company.source == record.source,
                Company.source_company_id == record.source_company_id,
            )
        )
        if existing is None and record.ticker and record.exchange:
            existing = db.scalar(
                select(Company).where(
                    Company.source.is_(None),
                    Company.ticker == record.ticker,
                    Company.exchange == record.exchange,
                )
            )

        if existing is None:
            db.add(Company(**values))
            inserted += 1
        else:
            changed = any(getattr(existing, field) != value for field, value in values.items())
            if changed:
                for field, value in values.items():
                    setattr(existing, field, value)
                updated += 1
            else:
                unchanged += 1

        if record_number % 100 == 0:
            db.flush()

    db.commit()
    return ImportReport(
        source_rows=source_rows,
        inserted=inserted,
        updated=updated,
        unchanged=unchanged,
        invalid=invalid,
        duplicates=duplicates,
        removed_demo=removed_demo,
        errors=tuple(errors),
    )
