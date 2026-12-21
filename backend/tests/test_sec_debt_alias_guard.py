"""Debt alias tags are only trusted when the filing does not contradict them."""

from __future__ import annotations

from app.integrations.sec.parser import parse_company_facts

END = "2025-12-31"


def _instant(val: float) -> dict:
    return {"units": {"USD": [{"end": END, "val": val, "accn": "0000000001-26-000001", "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2026-02-01"}]}}


def _parse(debt_tags: dict[str, float]):
    gaap = {
        "NetIncomeLoss": {"units": {"USD": [{"start": "2025-01-01", "end": END, "val": 100, "accn": "0000000001-26-000001",
                                              "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2026-02-01"}]}},
        "Assets": _instant(1000),
    }
    gaap.update({tag: _instant(val) for tag, val in debt_tags.items()})
    warnings: list[str] = []
    parsed = parse_company_facts({"cik": 1, "entityName": "Guard Co.", "facts": {"us-gaap": gaap}}, warnings)
    values = {v.concept_code: (v.value, v.sec_tag) for v in parsed.values if v.concept_code in ("total_debt", "long_term_debt", "current_debt")}
    return values, warnings


def test_unambiguous_alias_pair_is_trusted() -> None:
    values, _ = _parse({"LongTermNotesPayable": 1_490, "NotesPayableCurrent": 500})  # Illumina-style split
    assert values["long_term_debt"][0] == 1_490 and values["current_debt"][0] == 500


def test_convertible_alias_alone_is_trusted() -> None:
    values, _ = _parse({"ConvertibleLongTermNotesPayable": 4_110})
    assert values["long_term_debt"][0] == 4_110


def test_explicit_combined_total_consistent_with_its_parts_is_trusted() -> None:
    values, _ = _parse({"DebtLongtermAndShorttermCombinedAmount": 355_960, "UnsecuredLongTermDebt": 285_500, "SecuredLongTermDebt": 10_710})
    assert values["total_debt"] == (355_960, "DebtLongtermAndShorttermCombinedAmount")  # Goldman-style


def test_total_smaller_than_one_of_its_own_parts_is_rejected() -> None:
    values, warnings = _parse({"DebtLongtermAndShorttermCombinedAmount": 700, "SeniorNotes": 3_520, "OtherBorrowings": 700})  # Raymond James-style
    assert "total_debt" not in values
    assert any("smaller than SeniorNotes" in w and "not a reliable total" in w for w in warnings)


def test_combined_total_smaller_than_a_mapped_long_term_component_is_rejected() -> None:
    values, warnings = _parse({"DebtLongtermAndShorttermCombinedAmount": 4_060, "ConvertibleLongTermNotesPayable": 4_660})
    assert "total_debt" not in values
    assert any("total_debt" in w and "ignored" in w for w in warnings)
    assert values["long_term_debt"][0] == 4_660  # the component itself is still a legitimate long-term figure


def test_zero_on_a_single_instrument_does_not_establish_zero_debt() -> None:
    values, warnings = _parse({"ConvertibleDebtNoncurrent": 0})  # Robinhood-style
    assert values == {}
    assert any("does not establish zero debt" in w for w in warnings)


def test_component_alias_next_to_separate_instruments_of_a_different_size_is_rejected() -> None:
    values, warnings = _parse({"SeniorLongTermNotes": 2_000, "SecuredDebt": 1_000})
    assert "long_term_debt" not in values  # alias would be only one of several instruments, understating debt
    assert any("separate borrowing instruments" in w and "SecuredDebt" in w for w in warnings)


def test_same_instrument_reported_under_two_tags_is_not_treated_as_a_conflict() -> None:
    values, _ = _parse({"SeniorLongTermNotes": 1_790, "SeniorNotes": 1_790})  # VeriSign-style duplicate
    assert values["long_term_debt"][0] == 1_790


def test_primary_tags_are_never_guarded_or_changed() -> None:
    values, warnings = _parse({"LongTermDebtNoncurrent": 5_000, "SeniorNotes": 9_000, "DebtCurrent": 0})
    assert values["long_term_debt"] == (5_000, "LongTermDebtNoncurrent")  # existing behaviour untouched
    assert values["current_debt"][0] == 0
    assert not any("ignored" in w for w in warnings)


def test_primary_tag_wins_over_an_alias_for_the_same_period() -> None:
    values, _ = _parse({"LongTermDebtNoncurrent": 5_000, "LongTermNotesPayable": 4_000})
    assert values["long_term_debt"] == (5_000, "LongTermDebtNoncurrent")
