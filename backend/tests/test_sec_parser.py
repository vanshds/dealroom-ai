"""Tests for the SEC Company Facts parser.

Uses a hand-built, sanitized fixture (tests/fixtures/sec/sample_company_facts.json)
- not real filed data - designed to exercise annual/quarterly extraction,
non-standard-duration skipping, instant-fact period matching, duplicate/
comparative-filing dedup, malformed values, and missing concepts.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.integrations.sec.parser import parse_company_facts

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sec" / "sample_company_facts.json"


def _load_fixture() -> dict:
    with open(FIXTURE_PATH, encoding="utf-8") as f:
        return json.load(f)


def test_parses_annual_and_quarterly_periods_from_fixture() -> None:
    parsed = parse_company_facts(_load_fixture())

    assert parsed.cik == 9999999
    assert parsed.entity_name == "Sanitized Test Company Inc."
    assert not parsed.errors

    period_keys = {(v.period.fiscal_year, v.period.fiscal_period, v.period.period_type) for v in parsed.values}
    assert (2022, "FY", "annual") in period_keys
    assert (2023, "FY", "annual") in period_keys
    assert (2023, "Q1", "quarterly") in period_keys


def test_multiple_candidate_tags_are_all_collected_not_just_first_present() -> None:
    """The fixture defines revenue under TWO tags: the modern
    RevenueFromContractWithCustomerExcludingAssessedTax (FY2022-2023) and the
    legacy SalesRevenueNet (FY2020-2022, representing a company that changed
    XBRL tags over time, e.g. at ASC 606 adoption). Both must contribute -
    older periods must not be dropped just because a higher-priority tag
    also exists for the company."""
    parsed = parse_company_facts(_load_fixture())
    revenue_values = [v for v in parsed.values if v.concept_code == "revenue"]
    tags_used = {v.sec_tag for v in revenue_values}
    assert "RevenueFromContractWithCustomerExcludingAssessedTax" in tags_used
    assert "SalesRevenueNet" in tags_used


def test_older_periods_recovered_from_legacy_tag() -> None:
    """FY2020 and FY2021 revenue exist ONLY under the legacy SalesRevenueNet
    tag in the fixture - they must be recovered, not silently dropped just
    because a higher-priority tag also exists for this company overall."""
    parsed = parse_company_facts(_load_fixture())
    revenue_by_year = {
        v.period.fiscal_year: v for v in parsed.values if v.concept_code == "revenue" and v.period.fiscal_period == "FY"
    }
    assert 2020 in revenue_by_year
    assert revenue_by_year[2020].value == Decimal("800000000")
    assert revenue_by_year[2020].sec_tag == "SalesRevenueNet"

    assert 2021 in revenue_by_year
    assert revenue_by_year[2021].value == Decimal("900000000")
    assert revenue_by_year[2021].sec_tag == "SalesRevenueNet"


def test_overlapping_period_across_tags_resolved_by_priority_no_duplicate() -> None:
    """FY2022 revenue is reported under BOTH tags in the fixture with
    DIFFERENT values (1,000,000,000 under the higher-priority modern tag vs
    999,000,000 under the legacy tag). Exactly one canonical value must
    result, and it must come from the higher-priority tag."""
    parsed = parse_company_facts(_load_fixture())
    fy2022_revenue = [
        v for v in parsed.values if v.concept_code == "revenue" and v.period.fiscal_year == 2022 and v.period.fiscal_period == "FY"
    ]
    assert len(fy2022_revenue) == 1
    assert fy2022_revenue[0].value == Decimal("1000000000")
    assert fy2022_revenue[0].sec_tag == "RevenueFromContractWithCustomerExcludingAssessedTax"


def test_unknown_or_missing_tag_produces_warning_not_crash() -> None:
    parsed = parse_company_facts(_load_fixture())
    # gross_profit has no candidate tag in the fixture at all.
    assert any("gross_profit" in w and "no candidate" in w for w in parsed.warnings)
    assert not any(v.concept_code == "gross_profit" for v in parsed.values)


def test_annual_period_extracted_with_correct_dates() -> None:
    parsed = parse_company_facts(_load_fixture())
    annual_2023_revenue = [
        v for v in parsed.values if v.concept_code == "revenue" and v.period.fiscal_year == 2023 and v.period.fiscal_period == "FY"
    ]
    assert len(annual_2023_revenue) == 1
    v = annual_2023_revenue[0]
    assert v.period.period_type == "annual"
    assert v.period.period_start == date(2023, 1, 1)
    assert v.period.period_end == date(2023, 12, 31)
    assert v.value == Decimal("1100000000")


def test_quarterly_period_extracted_with_correct_label() -> None:
    parsed = parse_company_facts(_load_fixture())
    q1_revenue = [v for v in parsed.values if v.concept_code == "revenue" and v.period.fiscal_period == "Q1"]
    assert len(q1_revenue) == 1
    v = q1_revenue[0]
    assert v.period.period_type == "quarterly"
    assert v.period.period_start == date(2023, 1, 1)
    assert v.period.period_end == date(2023, 3, 31)


def test_non_calendar_fiscal_year_period_type_derived_from_duration_not_month() -> None:
    """Fiscal year end doesn't have to be December 31 - classification is by
    duration length, not calendar-quarter alignment."""
    raw = {
        "cik": 42,
        "entityName": "Non-Calendar FY Co.",
        "facts": {
            "us-gaap": {
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2022-07-01",
                                "end": "2023-06-30",
                                "val": 5000000,
                                "accn": "0000000042-23-000001",
                                "fy": 2023,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2023-08-15",
                            }
                        ]
                    }
                }
            }
        },
    }
    parsed = parse_company_facts(raw)
    net_income_values = [v for v in parsed.values if v.concept_code == "net_income"]
    assert len(net_income_values) == 1
    v = net_income_values[0]
    assert v.period.period_type == "annual"
    assert v.period.period_start == date(2022, 7, 1)
    assert v.period.period_end == date(2023, 6, 30)
    # fiscal_year labeled by the year the period ends in - a documented convention.
    assert v.period.fiscal_year == 2023


def test_ytd_cumulative_duration_is_skipped_not_misclassified() -> None:
    """A 181-day 'quarterly' revenue entry (Q1+Q2 YTD, not a discrete quarter)
    must be skipped, not silently treated as a real quarter."""
    parsed = parse_company_facts(_load_fixture())
    revenue_periods = {(v.period.period_start, v.period.period_end) for v in parsed.values if v.concept_code == "revenue"}
    assert (date(2023, 1, 1), date(2023, 6, 30)) not in revenue_periods
    assert any("non-standard period" in w for w in parsed.warnings)


def test_instant_fact_matched_to_existing_duration_period() -> None:
    parsed = parse_company_facts(_load_fixture())
    assets_2023 = [v for v in parsed.values if v.concept_code == "total_assets" and v.period.fiscal_year == 2023 and v.period.period_type == "annual"]
    assert len(assets_2023) == 1
    assert assets_2023[0].value == Decimal("950000000")

    assets_q1_2023 = [v for v in parsed.values if v.concept_code == "total_assets" and v.period.fiscal_period == "Q1"]
    assert len(assets_q1_2023) == 1
    assert assets_q1_2023[0].value == Decimal("910000000")


def test_instant_fact_with_no_matching_period_is_skipped() -> None:
    """Assets has an entry at 2019-01-01 with no corresponding duration-based
    period anywhere in the fixture - must be dropped, not fabricate a period."""
    parsed = parse_company_facts(_load_fixture())
    assert not any(v.concept_code == "total_assets" and v.period.period_end == date(2019, 1, 1) for v in parsed.values)
    assert any("no matching annual/quarterly period" in w for w in parsed.warnings)


def test_duplicate_comparative_fact_deduped_to_earliest_filed() -> None:
    """FY2022 revenue appears twice - once in the original FY2022 10-K, once
    as a comparative figure re-disclosed in the FY2023 10-K. Only one value
    must survive, sourced from the earlier (original) filing."""
    parsed = parse_company_facts(_load_fixture())
    fy2022_revenue = [v for v in parsed.values if v.concept_code == "revenue" and v.period.fiscal_year == 2022]
    assert len(fy2022_revenue) == 1
    assert fy2022_revenue[0].sec_accession == "0000000001-23-000001"
    assert fy2022_revenue[0].sec_filed == date(2023, 2, 1)


def test_malformed_fact_value_skipped_with_warning() -> None:
    parsed = parse_company_facts(_load_fixture())
    assert not any(
        v.concept_code == "net_income" and v.period.period_start == date(2023, 6, 1) for v in parsed.values
    )
    assert any("malformed fact entry" in w for w in parsed.warnings)


def test_statements_grouped_by_statement_type_and_period() -> None:
    parsed = parse_company_facts(_load_fixture())
    income_statements = [s for s in parsed.statements if s.statement_type == "income_statement"]
    balance_sheets = [s for s in parsed.statements if s.statement_type == "balance_sheet"]
    cash_flows = [s for s in parsed.statements if s.statement_type == "cash_flow"]
    assert income_statements
    assert balance_sheets
    assert cash_flows


def test_distinct_periods_sharing_an_end_date_are_not_cross_contaminated() -> None:
    """Regression test for a real bug found against live Apple data: a
    181-day YTD-cumulative span and a genuine 90-day quarter can share the
    exact same end date. The (skipped) YTD observation must never "borrow"
    the quarter's period identity and leak its cumulative value in under
    the quarter's label."""
    raw = {
        "cik": 7,
        "entityName": "Shared End Date Co.",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2017-10-01",
                                "end": "2018-03-31",
                                "val": 149430000000,  # H1 YTD cumulative - must be excluded
                                "accn": "0000000007-19-000066",
                                "fy": 2019,
                                "fp": "Q2",
                                "form": "10-Q",
                                "filed": "2019-05-01",
                            },
                            {
                                "start": "2017-12-31",
                                "end": "2018-03-31",
                                "val": 61137000000,  # the real, discrete Q2 figure
                                "accn": "0000000007-19-000066",
                                "fy": 2019,
                                "fp": "Q2",
                                "form": "10-Q",
                                "filed": "2019-05-01",
                            },
                        ]
                    }
                }
            }
        },
    }
    parsed = parse_company_facts(raw)
    revenue_values = [v for v in parsed.values if v.concept_code == "revenue"]
    assert len(revenue_values) == 1
    assert revenue_values[0].value == Decimal("61137000000")
    assert revenue_values[0].period.period_start == date(2017, 12, 31)


def test_value_reported_in_its_own_filing_produces_no_late_filing_warning() -> None:
    """A period filed ~30 days after it ended (a completely normal 10-K
    turnaround) must not be flagged - it's the period's own original report."""
    raw = {
        "cik": 55,
        "entityName": "Timely Filer Co.",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2022-01-01",
                                "end": "2022-12-31",
                                "val": 500000000,
                                "accn": "0000000055-23-000001",
                                "fy": 2022,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2023-01-30",  # 30 days later - normal
                            }
                        ]
                    }
                }
            }
        },
    }
    parsed = parse_company_facts(raw)
    revenue_values = [v for v in parsed.values if v.concept_code == "revenue"]
    assert len(revenue_values) == 1
    assert not revenue_values[0].is_comparative_or_restated
    assert not any("comparative or restated" in w for w in parsed.warnings)
    assert not any(s.is_comparative_or_restated for s in parsed.statements)


def test_later_comparative_filing_produces_late_filing_warning() -> None:
    """A period whose only disclosure is filed ~500 days after it ended (well
    beyond any normal original-filing deadline) must be flagged as likely a
    comparative/restated figure - without ever calling the value wrong."""
    raw = {
        "cik": 56,
        "entityName": "Late Comparative Co.",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2022-01-01",
                                "end": "2022-12-31",
                                "val": 500000000,
                                "accn": "0000000056-24-000009",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2024-06-01",  # ~517 days after period end
                            }
                        ]
                    }
                }
            }
        },
    }
    parsed = parse_company_facts(raw)
    revenue_values = [v for v in parsed.values if v.concept_code == "revenue"]
    assert len(revenue_values) == 1
    value = revenue_values[0]

    # The value itself is unaffected - still the correctly parsed Decimal,
    # still carries full accession + XBRL tag provenance.
    assert value.value == Decimal("500000000")
    assert value.sec_accession == "0000000056-24-000009"
    assert value.sec_tag == "Revenues"
    assert value.source_reference == "0000000056-24-000009#Revenues"

    assert value.is_comparative_or_restated
    assert value.filing_lag_days > 180

    late_warnings = [w for w in parsed.warnings if "comparative or restated" in w]
    assert late_warnings
    assert "not an indication" in late_warnings[0]
    assert "wrong" not in late_warnings[0].lower()
    assert "fraudulent" not in late_warnings[0].lower()

    # The statement built from this same late-filed observation is flagged too.
    assert any(s.is_comparative_or_restated for s in parsed.statements)


def test_empty_us_gaap_facts_produces_error_not_crash() -> None:
    parsed = parse_company_facts({"cik": 1, "entityName": "Empty Co.", "facts": {}})
    assert parsed.errors
    assert parsed.values == []
    assert parsed.statements == []
