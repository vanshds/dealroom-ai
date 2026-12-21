"""Table-aware claim extraction: parser, DOCX tables, and Deal Truth finding contradictions that live only in tables."""

from __future__ import annotations

import io
from decimal import Decimal

import docx
from sqlalchemy.orm import Session

from app.models.deal_intelligence import Claim
from app.services.deal_truth_service import run_deal_truth
from app.services.document_extraction_service import extract_docx
from app.services.table_claim_extraction_service import extract_table_claims, split_cells
from tests.intel_helpers import add_annual_period, add_processed_document, new_deal_with_companies

TABLE = """Selected financial data ($ in millions)
                      FY2023    FY2024    FY2025E
Revenue                9,000     9,500     10,400
Cost of revenue        5,400     5,700     6,100
Adjusted EBITDA margin (%)   18.0   19.0   21.0
Net debt               2,100     1,900     1,700
"""


def _claims(text: str):
    return {(c.metric, c.period): c for c in extract_table_claims(text).claims}


def test_whitespace_aligned_table_with_scale_caption() -> None:
    claims = _claims(TABLE)
    assert claims[("revenue", "FY2024")].value == Decimal(9_500_000_000)
    assert claims[("net_debt", "FY2023")].value == Decimal(2_100_000_000)
    assert claims[("ebitda_margin", "FY2025")].value == Decimal("0.21")
    assert claims[("ebitda_margin", "FY2025")].qualifier == "adjusted"
    quote = claims[("revenue", "FY2024")].quote
    assert "FY2023" in quote and "Revenue" in quote and "9,500" in quote  # header + row = traceable quote


def test_forecast_columns_become_forecast_claims_and_history_stays_historical() -> None:
    claims = _claims(TABLE)
    assert claims[("revenue", "FY2025")].claim_kind == "forecast"
    assert claims[("revenue", "FY2024")].claim_kind == "historical"


def test_cost_of_revenue_is_not_the_revenue_metric() -> None:
    assert not any(c.value == Decimal(5_400_000_000) for c in extract_table_claims(TABLE).claims)


def test_pipe_delimited_table_and_magnitude_suffix_without_caption() -> None:
    claims = _claims("| Metric | 2024 | 2025 |\n| Revenue | $52.0B | $58.0B |\n| Gross margin | 40% | 41% |\n")
    assert claims[("revenue", "FY2025")].value == Decimal(58) * 10**9
    assert claims[("gross_margin", "FY2024")].value == Decimal("0.40")


def test_tab_delimited_table() -> None:
    claims = _claims("($ in billions)\tFY2024\tFY2025\nRevenue\t44.3\t46.8\n")
    assert claims[("revenue", "FY2025")].value == Decimal("46.8") * 10**9


def test_scale_is_never_guessed() -> None:
    result = extract_table_claims("                 2024      2025\nRevenue           100       110\n")
    assert result.claims == []
    assert result.skipped and "no scale caption" in result.skipped[0]["reason"]


def test_unlabelled_currency_row_is_skipped_not_guessed() -> None:
    result = extract_table_claims("                 2024      2025\nNet debt          91        86\n")
    assert result.claims == [] and result.skipped


def test_parenthesised_negatives_and_dash_cells() -> None:
    claims = _claims("($ in millions)   FY2024    FY2025\nFree cash flow      (120)      -\n")
    assert claims[("free_cash_flow", "FY2024")].value == Decimal(-120_000_000)
    assert ("free_cash_flow", "FY2025") not in claims


def test_prose_lines_and_numbers_in_text_are_not_tables() -> None:
    assert extract_table_claims("Revenue grew in 2024 and 2025 as the company expanded.\nWe had 3 offices.").claims == []


def test_split_cells_handles_pipes_tabs_and_single_spacing() -> None:
    assert split_cells("| a | b | c |") == ["a", "b", "c"]
    assert split_cells("Revenue\t1\t2") == ["Revenue", "1", "2"]
    assert split_cells("Net sales 9,000 9,500 10,400") == ["Net sales", "9,000", "9,500", "10,400"]


def test_docx_tables_are_now_extracted_in_reading_order() -> None:
    document = docx.Document()
    document.add_paragraph("Financial summary ($ in millions)")
    table = document.add_table(rows=3, cols=3)
    for r, row in enumerate([["", "FY2024", "FY2025"], ["Revenue", "9,500", "10,400"], ["Net debt", "1,900", "1,700"]]):
        for c, value in enumerate(row):
            table.rows[r].cells[c].text = value
    document.add_paragraph("End of summary.")
    buffer = io.BytesIO()
    document.save(buffer)

    text = extract_docx(1, buffer.getvalue())[0].text
    lines = [line for line in text.splitlines() if line]
    assert lines[0].startswith("Financial summary") and lines[-1] == "End of summary."
    assert "| Revenue | 9,500 | 10,400 |" in text
    claims = _claims(text)
    assert claims[("revenue", "FY2025")].value == Decimal(10_400_000_000)


# --- Deal Truth end to end ------------------------------------------------------------


def _financials(db: Session, company_id: int) -> None:
    add_annual_period(db, company_id, 2025, {"revenue": Decimal("10000000000"), "net_income": Decimal("1100000000"),
                                             "total_assets": Decimal("21000000000"), "stockholders_equity": Decimal("8500000000")})


def test_contradiction_that_exists_only_in_a_table_is_found_with_page_citation(db_session: Session) -> None:
    deal, _buyer, target = new_deal_with_companies(db_session)
    _financials(db_session, target.id)
    add_processed_document(db_session, company_id=target.id, deal_id=deal.id, title="Model", chunks=[
        "Introduction page with no figures.",
        "Summary ($ in millions)\n                 FY2024    FY2025\nRevenue           9,000    14,000\n",
    ])
    dashboard = run_deal_truth(db_session, deal.id)

    revenue = [c for c in dashboard.contradictions if c.metric == "revenue" and c.period == "FY2025"]
    assert len(revenue) == 1
    row = next(r for r in revenue[0].comparison if r["source_type"] == "document")
    assert row["display"] == "$14.00B" and row["citation"]["page_start"] == 2 and row["citation"]["source"] == "table"
    assert "Revenue" in row["citation"]["quote"] and row["citation"]["chunk_id"] is not None
    assert any("table(s) read" in note for note in dashboard.extraction_notes)


def test_matching_table_figure_is_verified_not_flagged(db_session: Session) -> None:
    deal, _buyer, target = new_deal_with_companies(db_session)
    _financials(db_session, target.id)
    add_processed_document(db_session, company_id=target.id, deal_id=deal.id, title="Model", chunks=[
        "Summary ($ in millions)\n                 FY2024    FY2025\nRevenue           9,000    10,100\n"])
    dashboard = run_deal_truth(db_session, deal.id)
    assert [c for c in dashboard.contradictions if c.metric == "revenue"] == []
    claim = db_session.query(Claim).filter(Claim.deal_id == deal.id, Claim.source_type == "document", Claim.period == "FY2025").one()
    assert claim.status == "verified" and claim.citation["source"] == "table"


def test_forecast_table_column_is_not_compared_with_history(db_session: Session) -> None:
    deal, _buyer, target = new_deal_with_companies(db_session)
    _financials(db_session, target.id)
    add_processed_document(db_session, company_id=target.id, deal_id=deal.id, title="Plan", chunks=[
        "Plan ($ in millions)\n                 FY2024    FY2025E\nRevenue           12,000    14,000\n"])
    dashboard = run_deal_truth(db_session, deal.id)
    # The FY2025E column is a forecast; the database FY2025 is historical - never compared.
    assert [c for c in dashboard.contradictions if c.metric == "revenue"] == []


def test_uninterpretable_table_rows_are_reported_in_notes_not_guessed(db_session: Session) -> None:
    deal, _buyer, target = new_deal_with_companies(db_session)
    add_processed_document(db_session, company_id=target.id, deal_id=deal.id, title="Loose", chunks=[
        "                 2024      2025\nRevenue           100       110\n"])
    dashboard = run_deal_truth(db_session, deal.id)
    assert any("no scale caption" in note for note in dashboard.extraction_notes)
    assert db_session.query(Claim).filter(Claim.deal_id == deal.id, Claim.source_type == "document").count() == 0


def test_a_figure_stated_in_both_prose_and_table_is_one_claim(db_session: Session) -> None:
    deal, _buyer, target = new_deal_with_companies(db_session)
    _financials(db_session, target.id)
    add_processed_document(db_session, company_id=target.id, deal_id=deal.id, title="CIM", chunks=[
        "Revenue of $10.1 billion in FY2025.\nSummary ($ in millions)\n                 FY2024    FY2025\nRevenue           9,000    10,100\n"])
    run_deal_truth(db_session, deal.id)
    rows = db_session.query(Claim).filter(
        Claim.deal_id == deal.id, Claim.source_type == "document", Claim.metric == "revenue", Claim.period == "FY2025"
    ).all()
    assert len(rows) == 1
