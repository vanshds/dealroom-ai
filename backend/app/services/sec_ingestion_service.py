"""SEC EDGAR financial ingestion.

Pipeline: SecEdgarClient -> sec.parser -> canonical facts -> validation ->
this service's upsert logic -> the existing M2.1 financial tables.

Idempotency / restatement strategy (see docs/architecture/sec-ingestion.md
for the full write-up):

- FinancialPeriod identity is (company_id, fiscal_year, fiscal_period,
  period_type, period_start, period_end) - unchanged from M2.1. Re-ingesting
  the same company just finds the existing period row.
- FinancialStatement identity is (period_id, statement_type, source,
  source_reference) where source_reference is the SEC accession number
  (accn). Re-ingesting the same filing produces the same accn -> the same
  row -> unchanged. A genuine restatement (a new filing, new accn, for a
  period that already has a statement) creates an ADDITIONAL statement row
  rather than overwriting the old one - both remain queryable. This
  service never mutates an existing FinancialStatement's fields.
- FinancialValue identity is (statement_id, line_item_id). Since
  statement_id already encodes the accn, re-deriving the same statement's
  same line item is only ever "unchanged" (same historical fact) or
  "inserted" (first time). If a value ever came back different for an
  identity that already exists, this service does NOT overwrite it - it
  records a warning and skips, because SEC-reported historical facts don't
  change and a mismatch would indicate a bug worth investigating, not
  something to silently paper over.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.integrations.sec.client import SecEdgarClient
from app.integrations.sec.mapping import CONCEPTS_BY_CODE
from app.integrations.sec.parser import parse_company_facts
from app.integrations.sec.schemas import CanonicalValue, ParsedCompanyFinancials, StatementProvenance
from app.models.company import Company
from app.models.financial_line_item import FinancialLineItem
from app.models.financial_period import FinancialPeriod
from app.models.financial_statement import FinancialStatement
from app.models.financial_value import FinancialValue
from app.schemas.financial import (
    FinancialLineItemCreate,
    FinancialPeriodCreate,
    FinancialStatementCreate,
    FinancialValueCreate,
)
from app.schemas.sec_ingestion import SecIngestionResult

SEC_SOURCE = "sec_edgar"


def _get_or_create_period(db: Session, company_id: int, period, warnings: list[str]) -> tuple[FinancialPeriod | None, bool]:
    validated = FinancialPeriodCreate(
        company_id=company_id,
        fiscal_year=period.fiscal_year,
        fiscal_period=period.fiscal_period,
        period_type=period.period_type,
        period_start=period.period_start,
        period_end=period.period_end,
    )
    existing = (
        db.query(FinancialPeriod)
        .filter(
            FinancialPeriod.company_id == company_id,
            FinancialPeriod.fiscal_year == validated.fiscal_year,
            FinancialPeriod.fiscal_period == validated.fiscal_period,
            FinancialPeriod.period_type == validated.period_type,
            FinancialPeriod.period_start == validated.period_start,
            FinancialPeriod.period_end == validated.period_end,
        )
        .first()
    )
    if existing is not None:
        return existing, False

    row = FinancialPeriod(**validated.model_dump())
    db.add(row)
    db.flush()
    return row, True


def _get_or_create_line_item(db: Session, concept_code: str, warnings: list[str]) -> FinancialLineItem | None:
    concept = CONCEPTS_BY_CODE.get(concept_code)
    if concept is None:
        warnings.append(f"Unknown canonical concept code '{concept_code}', skipped")
        return None

    validated = FinancialLineItemCreate(
        statement_type=concept.statement_type,
        code=concept.code,
        name=concept.name,
    )
    existing = (
        db.query(FinancialLineItem)
        .filter(
            FinancialLineItem.statement_type == validated.statement_type,
            FinancialLineItem.code == validated.code,
        )
        .first()
    )
    if existing is not None:
        return existing

    row = FinancialLineItem(**validated.model_dump())
    db.add(row)
    db.flush()
    return row


def _get_or_create_statement(
    db: Session, period_id: int, prov: StatementProvenance, warnings: list[str]
) -> tuple[FinancialStatement | None, bool]:
    validated = FinancialStatementCreate(
        period_id=period_id,
        statement_type=prov.statement_type,
        source=prov.source,
        source_reference=prov.source_reference,
        reported_date=prov.reported_date,
        retrieved_at=prov.retrieved_at,
    )
    existing = (
        db.query(FinancialStatement)
        .filter(
            FinancialStatement.period_id == period_id,
            FinancialStatement.statement_type == validated.statement_type,
            FinancialStatement.source == validated.source,
            FinancialStatement.source_reference == validated.source_reference,
        )
        .first()
    )
    if existing is not None:
        return existing, False

    row = FinancialStatement(**validated.model_dump())
    db.add(row)
    db.flush()
    return row, True


def _upsert_value(
    db: Session, statement_id: int, line_item_id: int, canonical: CanonicalValue, warnings: list[str]
) -> str:
    try:
        validated = FinancialValueCreate(
            statement_id=statement_id,
            line_item_id=line_item_id,
            value=canonical.value,
            currency=canonical.currency,
            unit=canonical.unit,
            scale=canonical.scale,
            value_type=canonical.value_type,
            source=SEC_SOURCE,
            source_reference=canonical.source_reference,
        )
    except Exception as exc:  # pydantic ValidationError or similar
        warnings.append(
            f"{canonical.concept_code}: could not validate value, skipped ({exc})"
        )
        return "skipped"

    existing = (
        db.query(FinancialValue)
        .filter(
            FinancialValue.statement_id == statement_id,
            FinancialValue.line_item_id == line_item_id,
        )
        .first()
    )
    if existing is not None:
        if existing.value == validated.value and existing.currency == validated.currency:
            return "unchanged"
        warnings.append(
            f"{canonical.concept_code}: existing value {existing.value} differs from "
            f"newly parsed {validated.value} for the same statement/line-item identity - "
            "not overwriting; investigate manually"
        )
        return "skipped"

    row = FinancialValue(**validated.model_dump())
    db.add(row)
    db.flush()
    return "inserted"


def ingest_company_financials(
    db: Session,
    company_id: int,
    *,
    client: SecEdgarClient | None = None,
    raw_facts: dict | None = None,
) -> SecIngestionResult:
    """Ingest one company's SEC financials.

    Pass `raw_facts` directly (a pre-fetched/fixture Company Facts payload)
    for tests or offline runs; otherwise `client` is used to fetch it live.
    Exactly one of `client`/`raw_facts` should be meaningful - if both are
    given, `raw_facts` wins (useful for replaying a cached response through
    a real client-configured pipeline).
    """
    warnings: list[str] = []
    errors: list[str] = []

    company = db.get(Company, company_id)
    if company is None:
        return SecIngestionResult(company_id=company_id, cik=0, errors=[f"Company {company_id} not found."])

    if not company.source_company_id or not company.source_company_id.isdigit():
        return SecIngestionResult(
            company_id=company_id,
            cik=0,
            errors=[f"Company {company_id} has no valid SEC CIK (source_company_id)."],
        )
    cik = int(company.source_company_id)

    if raw_facts is None:
        if client is None:
            return SecIngestionResult(
                company_id=company_id, cik=cik, errors=["No SEC client or raw_facts provided."]
            )
        try:
            raw_facts = client.get_company_facts(cik)
        except Exception as exc:  # SecError subclasses
            return SecIngestionResult(
                company_id=company_id, cik=cik, errors=[f"SEC fetch failed: {exc}"]
            )

    parsed: ParsedCompanyFinancials = parse_company_facts(raw_facts, warnings=warnings)
    if parsed.errors:
        return SecIngestionResult(
            company_id=company_id,
            cik=cik,
            entity_name=parsed.entity_name,
            warnings=warnings,
            errors=list(parsed.errors),
        )

    result = SecIngestionResult(
        company_id=company_id,
        cik=cik,
        entity_name=parsed.entity_name,
        periods_discovered=len({s.period.key() for s in parsed.statements}),
        statements_discovered=len(parsed.statements),
        values_discovered=len(parsed.values),
        warnings=list(warnings),
    )

    # Multiple statements (income/balance/cash-flow) share the same period,
    # so periods must be deduped before creating them - otherwise the same
    # period would be looked-up/counted once per statement that references it.
    distinct_periods = {prov.period.key(): prov.period for prov in parsed.statements}
    period_ids: dict[tuple, int] = {}
    for key, period_def in distinct_periods.items():
        period, created = _get_or_create_period(db, company_id, period_def, warnings)
        if period is None:
            continue
        period_ids[key] = period.id
        if created:
            result.inserted += 1
        else:
            result.unchanged += 1

    statement_ids: dict[tuple[str, str], int] = {}
    for prov in parsed.statements:
        period_id = period_ids.get(prov.period.key())
        if period_id is None:
            result.skipped += 1
            continue
        statement, created = _get_or_create_statement(db, period_id, prov, warnings)
        if statement is None:
            result.skipped += 1
            continue
        statement_ids[(prov.statement_type, str(prov.period.period_end))] = statement.id
        if created:
            result.inserted += 1
        else:
            result.unchanged += 1

    seen_identities: set[tuple[int, str]] = set()
    for canonical in parsed.values:
        statement_id = statement_ids.get((canonical.statement_type, str(canonical.period.period_end)))
        if statement_id is None:
            result.skipped += 1
            continue
        # Two parsed periods can share a statement (same period_end); the
        # first value for a (statement, concept) identity wins.
        identity = (statement_id, canonical.concept_code)
        if identity in seen_identities:
            result.skipped += 1
            continue
        seen_identities.add(identity)
        line_item = _get_or_create_line_item(db, canonical.concept_code, warnings)
        if line_item is None:
            result.skipped += 1
            continue

        outcome = _upsert_value(db, statement_id, line_item.id, canonical, warnings)
        if outcome == "inserted":
            result.inserted += 1
        elif outcome == "unchanged":
            result.unchanged += 1
        else:
            result.skipped += 1

    db.commit()
    result.warnings = warnings
    return result
