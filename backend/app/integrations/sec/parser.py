"""Extracts canonical financial facts from a raw SEC Company Facts payload.

This is the one place that has to deal with the real messiness of SEC XBRL
data. The policy implemented here (and why) is documented in
docs/architecture/sec-ingestion.md; the short version:

1. SEC's own `fy`/`fp` fields on a fact describe the FILING that disclosed
   it, not necessarily the fiscal period the value covers (a 10-K filed in
   FY2019 routinely contains comparative FY2017 figures still tagged
   fy=2019 in the API). So period identity is derived from each fact's own
   `start`/`end` dates, never from `fy`/`fp` directly - `fp` is only used
   to label which quarter a already-duration-classified fact belongs to.

2. Duration facts (income statement, cash flow) are classified purely by
   how many days they span: ~350-380 days -> annual, ~80-100 days ->
   quarterly. Anything else (90-day cash-flow deltas aren't always
   reported; many companies only tag YTD-cumulative cash flow in 10-Qs,
   which spans ~180 or ~270 days) is SKIPPED with a warning rather than
   guessed at - conflating a cumulative and a discrete period would
   silently corrupt the number.

3. Instant facts (balance sheet - a single `end` date, no `start`) are
   matched to a period already established from duration facts by exact
   `end` date. If no duration-based period ends on that exact date, the
   instant fact is skipped with a warning rather than invented a period
   for it.

4. When the same (start, end) period is reported by multiple filings
   (normal - a period first appears in its own 10-Q/10-K and then again as
   a comparative in later filings), the earliest-`filed` entry is treated
   as canonical. This is what keeps a rerun from re-discovering the "same"
   period five times from five different comparative filings.

5. Values are never scaled - SEC's raw `val` is already the full dollar
   amount, so scale="units" is honest, not a simplification.

6. A concept is extracted from EVERY candidate tag present in the
   company's facts, not just the first one found (see
   `_collect_concept_observations`). Companies often change XBRL tags over
   time (e.g. the 2018 ASC 606 transition), so stopping at the first tag
   found would silently drop real historical data still reported only
   under an older tag. When two different tags both report the exact same
   (start, end) period, the one with the higher-priority tag (earlier in
   `candidate_tags`) wins - deterministic, never both.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from app.integrations.sec.mapping import (
    CANONICAL_CONCEPTS,
    COMPETING_BORROWING_TAGS,
    CONCEPTS_BY_CODE,
    GUARDED_DEBT_TAGS,
    ConceptDefinition,
)
from app.integrations.sec.schemas import (
    CanonicalPeriod,
    CanonicalValue,
    ParsedCompanyFinancials,
    StatementProvenance,
)

ANNUAL_DURATION_DAYS = (350, 380)
QUARTERLY_DURATION_DAYS = (80, 100)
VALID_QUARTER_LABELS = {"Q1", "Q2", "Q3", "Q4"}


class _RawObservation:
    __slots__ = ("tag", "tag_priority", "start", "end", "value", "accn", "form", "filed", "fp")

    def __init__(self, tag, tag_priority, start, end, value, accn, form, filed, fp):
        self.tag = tag
        self.tag_priority = tag_priority  # index into the concept's candidate_tags tuple
        self.start = start
        self.end = end
        self.value = value
        self.accn = accn
        self.form = form
        self.filed = filed
        self.fp = fp


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def _canonical_entries_for_tag(
    gaap: dict, tag: str, tag_priority: int, warnings: list[str]
) -> list[_RawObservation]:
    """Extract one canonical (earliest-filed) observation per distinct period for a single tag.

    This only resolves duplicates *within* one tag (the same period reported
    by multiple filings under that same tag). Merging observations *across*
    different candidate tags for the same concept happens one level up, in
    `_collect_concept_observations`.
    """
    concept = gaap.get(tag)
    if not concept:
        return []

    usd_entries = concept.get("units", {}).get("USD", [])
    groups: dict[tuple[date | None, date], list[dict]] = defaultdict(list)

    for entry in usd_entries:
        try:
            end = _parse_date(entry["end"])
            start = _parse_date(entry.get("start"))
            filed = _parse_date(entry["filed"])
            accn = entry["accn"]
            form = entry["form"]
            Decimal(str(entry["val"]))  # validate early, skip malformed below
        except (KeyError, ValueError, InvalidOperation):
            warnings.append(f"{tag}: skipped malformed fact entry {entry!r}")
            continue
        if end is None or filed is None:
            warnings.append(f"{tag}: skipped fact entry with missing end/filed date")
            continue
        groups[(start, end)].append(entry)

    observations: list[_RawObservation] = []
    for (start, end), entries in groups.items():
        earliest = min(entries, key=lambda e: e["filed"])
        observations.append(
            _RawObservation(
                tag=tag,
                tag_priority=tag_priority,
                start=start,
                end=end,
                value=Decimal(str(earliest["val"])),
                accn=earliest["accn"],
                form=earliest["form"],
                filed=_parse_date(earliest["filed"]),
                fp=earliest.get("fp"),
            )
        )
    return observations


def _collect_concept_observations(
    gaap: dict, concept: ConceptDefinition, warnings: list[str]
) -> list[_RawObservation]:
    """Collect observations for a concept from EVERY candidate tag present in
    the company's facts - not just the first one found.

    Companies often change XBRL tags over time (e.g. the 2018 ASC 606
    revenue-recognition transition moved most filers from `SalesRevenueNet`/
    `Revenues` to `RevenueFromContractWithCustomerExcludingAssessedTax`).
    Stopping at the first candidate tag present silently drops every period
    still only reported under an older tag, even though it's real data in
    the same payload. Instead: gather observations from all candidate tags
    the company actually uses, and when more than one tag reports the SAME
    (start, end) period, keep the one from whichever tag ranks earliest in
    `candidate_tags` (the existing, documented priority order) - never both.
    """
    merged: dict[tuple[date | None, date], _RawObservation] = {}
    any_tag_present = False

    for priority, tag in enumerate(concept.candidate_tags):
        if tag not in gaap:
            continue
        any_tag_present = True
        for obs in _canonical_entries_for_tag(gaap, tag, priority, warnings):
            key = (obs.start, obs.end)
            existing = merged.get(key)
            if existing is None or obs.tag_priority < existing.tag_priority:
                merged[key] = obs
            # else: a higher-priority tag already covers this exact period -
            # keep it, discard this lower-priority duplicate silently (it's
            # the same economic fact under an older tag name, not new data).

    if not any_tag_present:
        warnings.append(f"{concept.code}: no candidate SEC tag present for this company")

    return [
        obs for obs in merged.values()
        if obs.tag not in GUARDED_DEBT_TAGS or _alias_debt_value_is_trustworthy(gaap, concept, obs, warnings)
    ]


def _instant_usd_value(gaap: dict, tag: str, end: date) -> Decimal | None:
    """The latest-filed instant USD fact for `tag` at balance-sheet date `end`, or None."""
    best = None
    for entry in gaap.get(tag, {}).get("units", {}).get("USD", []):
        if entry.get("end") != end.isoformat() or "start" in entry:
            continue
        if best is None or entry.get("filed", "") >= best.get("filed", ""):
            best = entry
    if best is None:
        return None
    try:
        return Decimal(str(best["val"]))
    except (InvalidOperation, KeyError):
        return None


def _alias_debt_value_is_trustworthy(gaap: dict, concept: ConceptDefinition, obs: _RawObservation, warnings: list[str]) -> bool:
    """Guard for the lower-priority debt alias tags.

    - a $0 on a single instrument tag does not establish that the company has no debt;
    - a TOTAL (total_debt) must not be smaller than any of its own parts: another borrowing instrument, or a
      long-term/current debt component, reported for the same date that exceeds it means the alias is not the total;
    - a long-term/current component is rejected when separate, different-sized borrowing instruments are also
      reported for that date (the alias would be only one of several, understating debt).
    DealRoom prefers an honest 'unavailable, with the reason' over a figure the filing itself contradicts."""
    value = obs.value
    if value == 0:
        warnings.append(f"{concept.code}: {obs.tag} reports $0 for {obs.end}; a zero on one instrument does not establish zero debt - ignored")
        return False

    competing: dict[str, Decimal] = {}
    for tag in COMPETING_BORROWING_TAGS:
        found = _instant_usd_value(gaap, tag, obs.end)
        if found is not None and found != 0:
            competing[tag] = abs(found)

    if concept.code == "total_debt":
        parts = dict(competing)
        for code in ("long_term_debt", "current_debt"):
            for tag in CONCEPTS_BY_CODE[code].candidate_tags:
                found = _instant_usd_value(gaap, tag, obs.end)
                if found is not None:
                    parts[tag] = abs(found)
        larger = {t: v for t, v in parts.items() if v > abs(value) * Decimal("1.02")}
        if larger:
            tag, part = max(larger.items(), key=lambda kv: kv[1])
            warnings.append(
                f"total_debt: {obs.tag} ({value}) for {obs.end} is smaller than {tag} ({part}) reported for the same date - "
                "not a reliable total, ignored"
            )
            return False
        return True

    different = {t: v for t, v in competing.items() if abs(v - abs(value)) > abs(value) * Decimal("0.01")}
    if different:
        listed = ", ".join(sorted(different))
        warnings.append(
            f"{concept.code}: {obs.tag} ({value}) for {obs.end} ignored - the filing also reports separate borrowing instruments "
            f"({listed}) that cannot be summed safely, so this tag alone would understate debt"
        )
        return False
    return True


def _classify_duration(start: date, end: date) -> tuple[str, str] | None:
    """Returns (period_type, fiscal_period_hint) or None if not a clean annual/quarterly span."""
    days = (end - start).days
    if ANNUAL_DURATION_DAYS[0] <= days <= ANNUAL_DURATION_DAYS[1]:
        return "annual", "FY"
    if QUARTERLY_DURATION_DAYS[0] <= days <= QUARTERLY_DURATION_DAYS[1]:
        return "quarterly", "Q?"  # actual quarter label resolved from `fp`
    return None


def parse_company_facts(raw_facts: dict, warnings: list[str] | None = None) -> ParsedCompanyFinancials:
    """Parse a raw SEC Company Facts payload into canonical financial facts.

    `raw_facts` is the full decoded JSON from GET /api/xbrl/companyfacts/CIK##########.json.
    """
    warnings = warnings if warnings is not None else []
    errors: list[str] = []

    cik = raw_facts.get("cik")
    entity_name = raw_facts.get("entityName")
    gaap = raw_facts.get("facts", {}).get("us-gaap", {})

    if not gaap:
        errors.append("No us-gaap facts present in payload.")
        return ParsedCompanyFinancials(
            cik=cik or 0, entity_name=entity_name, statements=[], values=[], warnings=warnings, errors=errors
        )

    # Pass 1: collect every concept's observations from ALL of its candidate
    # tags (not just the first one present) - see _collect_concept_observations.
    per_concept: dict[str, list[_RawObservation]] = {}
    for concept in CANONICAL_CONCEPTS:
        per_concept[concept.code] = _collect_concept_observations(gaap, concept, warnings)

    # Pass 2: build the period registry from duration facts only.
    period_registry: dict[date, CanonicalPeriod] = {}  # keyed by period_end
    # Keyed by the FULL (concept, start, end) triple, not just (concept, end) -
    # two genuinely different periods (e.g. a skipped 181-day YTD span and a
    # valid 90-day quarter) can share the same end date, and must not be
    # conflated just because they end on the same day.
    duration_obs_by_concept_period: dict[tuple[str, date, date], _RawObservation] = {}

    for concept in CANONICAL_CONCEPTS:
        for obs in per_concept[concept.code]:
            if obs.start is None:
                continue  # instant fact, handled in pass 3
            classification = _classify_duration(obs.start, obs.end)
            if classification is None:
                warnings.append(
                    f"{concept.code} ({obs.tag}): skipped non-standard period "
                    f"{obs.start}..{obs.end} ({(obs.end - obs.start).days} days) - "
                    "not a clean annual or quarterly span"
                )
                continue
            period_type, hint = classification
            if hint == "Q?":
                fiscal_period = obs.fp if obs.fp in VALID_QUARTER_LABELS else None
                if fiscal_period is None:
                    warnings.append(
                        f"{concept.code} ({obs.tag}): quarterly-length period "
                        f"{obs.start}..{obs.end} has no usable quarter label (fp={obs.fp!r}), skipped"
                    )
                    continue
            else:
                fiscal_period = "FY"

            period = CanonicalPeriod(
                fiscal_year=obs.end.year,
                fiscal_period=fiscal_period,
                period_type=period_type,
                period_start=obs.start,
                period_end=obs.end,
            )
            existing = period_registry.get(obs.end)
            if existing is not None and existing.key() != period.key():
                # Same end date, different period identity already registered
                # (e.g. an annual and a quarterly period happen to end on the
                # same day). Keep the first; this is rare and logged.
                warnings.append(
                    f"{concept.code}: period ending {obs.end} conflicts with an "
                    "already-registered period of a different type/quarter; keeping the first"
                )
            else:
                period_registry[obs.end] = period
            duration_obs_by_concept_period[(concept.code, obs.start, obs.end)] = obs

    if not period_registry:
        errors.append("No usable annual or quarterly periods could be derived from this company's facts.")
        return ParsedCompanyFinancials(
            cik=cik or 0, entity_name=entity_name, statements=[], values=[], warnings=warnings, errors=errors
        )

    # Pass 3: resolve every concept's observations (duration + instant) against the registry.
    values: list[CanonicalValue] = []
    statement_provenance: dict[tuple[str, str], StatementProvenance] = {}  # (statement_type, period_end) -> ...
    retrieved_at = datetime.now(timezone.utc)

    for concept in CANONICAL_CONCEPTS:
        for obs in per_concept[concept.code]:
            if obs.start is not None:
                key = (concept.code, obs.start, obs.end)
                if key not in duration_obs_by_concept_period:
                    continue  # already warned about / skipped in pass 2
                period = period_registry.get(obs.end)
                if period is None or period.period_start != obs.start:
                    continue  # this (start,end) didn't win the period_end slot
            else:
                period = period_registry.get(obs.end)
                if period is None:
                    warnings.append(
                        f"{concept.code} ({obs.tag}): instant fact at {obs.end} has no "
                        "matching annual/quarterly period from duration facts, skipped"
                    )
                    continue

            canonical_value = CanonicalValue(
                period=period,
                statement_type=concept.statement_type,
                concept_code=concept.code,
                value=obs.value,
                sec_tag=obs.tag,
                sec_accession=obs.accn,
                sec_form=obs.form,
                sec_filed=obs.filed,
            )
            values.append(canonical_value)

            if canonical_value.is_comparative_or_restated:
                warnings.append(
                    f"{concept.code} ({obs.tag}): value for period ending {period.period_end} "
                    f"was filed {canonical_value.filing_lag_days} days after the period ended "
                    f"(accession {obs.accn}, filed {obs.filed}) - likely a comparative or "
                    "restated figure disclosed in a later filing, not the period's own "
                    "original report; not an indication the value is incorrect"
                )

            stmt_key = (concept.statement_type, str(period.period_end))
            current = statement_provenance.get(stmt_key)
            # Prefer the anchor concept's own filing as the statement's
            # provenance; otherwise take whichever concept we see first.
            if current is None or concept.is_anchor:
                statement_provenance[stmt_key] = StatementProvenance(
                    statement_type=concept.statement_type,
                    period=period,
                    source_reference=obs.accn,
                    reported_date=obs.filed,
                    retrieved_at=retrieved_at,
                )

    # Flag statements whose own provenance (not just an individual value)
    # comes from a filing well after the period ended - checked once per
    # statement here, rather than per-value above, to avoid emitting the
    # same "this filing is late" warning twice for the anchor concept.
    for stmt in statement_provenance.values():
        if stmt.is_comparative_or_restated:
            warnings.append(
                f"{stmt.statement_type} statement for period ending {stmt.period.period_end}: "
                f"provenance filing ({stmt.source_reference}, filed {stmt.reported_date}) is "
                f"{stmt.filing_lag_days} days after the period ended - likely a comparative or "
                "restated disclosure, not the period's own original filing; not an indication "
                "anything is incorrect"
            )

    return ParsedCompanyFinancials(
        cik=cik or 0,
        entity_name=entity_name,
        statements=list(statement_provenance.values()),
        values=values,
        warnings=warnings,
        errors=errors,
    )
