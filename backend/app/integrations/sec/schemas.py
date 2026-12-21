"""Lightweight internal types for SEC data the parser produces.

These are NOT a full mirror of the SEC Company Facts JSON shape (that
payload has 500+ tags per company and we only need ~13 of them) - only
enough structure to move validated, typed data from the parser to the
ingestion service. The raw JSON itself is handled as plain dicts in
client.py/parser.py and, for the pilot, optionally cached to disk (see
data/raw-sec/README.md) - never stored whole in Postgres.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

# A period's own original filing (10-K/10-Q) is due within 60-90 days of the
# period end for essentially all filer categories (SEC Reg. S-K deadlines).
# A fact filed well beyond that window is not the period's own report - it's
# necessarily a comparative or restated figure disclosed in some later
# filing (e.g. shown alongside a subsequent year's results, or re-tagged
# under a newer XBRL taxonomy). 180 days gives a generous buffer over the
# ~90-day maximum original-filing deadline before treating a fact as "late"
# - short enough to reliably catch genuine later-filing cases (which in
# practice run to hundreds of days or years), long enough that no
# legitimately-on-time original filing is ever misflagged. This does not
# mean the value is wrong - only that it wasn't sourced from that period's
# own original filing.
LATE_FILING_THRESHOLD_DAYS = 180


class CanonicalPeriod(BaseModel):
    fiscal_year: int
    fiscal_period: str  # "FY" | "Q1" | "Q2" | "Q3" | "Q4"
    period_type: str  # "annual" | "quarterly"
    period_start: date
    period_end: date

    model_config = ConfigDict(frozen=True)

    def key(self) -> tuple[int, str, str, date, date]:
        return (self.fiscal_year, self.fiscal_period, self.period_type, self.period_start, self.period_end)


class StatementProvenance(BaseModel):
    """Provenance for one (period, statement_type) - i.e. one FinancialStatement row."""

    statement_type: str
    period: CanonicalPeriod
    source: str = "sec_edgar"
    source_reference: str  # SEC accession number (accn)
    reported_date: date | None
    retrieved_at: datetime

    @property
    def filing_lag_days(self) -> int | None:
        if self.reported_date is None:
            return None
        return (self.reported_date - self.period.period_end).days

    @property
    def is_comparative_or_restated(self) -> bool:
        """True when this statement's filing was submitted long enough after
        the period ended that it almost certainly isn't that period's own
        original filing - see LATE_FILING_THRESHOLD_DAYS. Not a claim that
        anything is wrong; a legitimate comparative/restated disclosure."""
        lag = self.filing_lag_days
        return lag is not None and lag > LATE_FILING_THRESHOLD_DAYS


class CanonicalValue(BaseModel):
    """One extracted fact, ready to become a FinancialValue row."""

    period: CanonicalPeriod
    statement_type: str
    concept_code: str
    value: Decimal
    currency: str = "USD"
    unit: str = "currency"
    scale: str = "units"
    value_type: str = "reported"
    sec_tag: str
    sec_accession: str
    sec_form: str
    sec_filed: date

    @property
    def source_reference(self) -> str:
        """Preserves both the filing (accession) and the exact XBRL tag used."""
        return f"{self.sec_accession}#{self.sec_tag}"

    @property
    def filing_lag_days(self) -> int:
        return (self.sec_filed - self.period.period_end).days

    @property
    def is_comparative_or_restated(self) -> bool:
        """True when this value's filing was submitted long enough after the
        period ended that it almost certainly isn't that period's own
        original filing - see LATE_FILING_THRESHOLD_DAYS. Not a claim that
        the value is wrong; a legitimate comparative/restated disclosure
        (e.g. Apple's FY2017 revenue, first reported under the modern XBRL
        revenue tag in the FY2019 10-K) is expected to trip this."""
        return self.filing_lag_days > LATE_FILING_THRESHOLD_DAYS


class ParsedCompanyFinancials(BaseModel):
    cik: int
    entity_name: str | None
    statements: list[StatementProvenance]
    values: list[CanonicalValue]
    warnings: list[str]
    errors: list[str]
