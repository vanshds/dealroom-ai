"""Prompt template for due diligence category analysis (M7.4)."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: analyze the provided evidence for the given due diligence category.

Respond with:
- summary: a short prose summary of what the evidence shows for this category. Leave it empty if the evidence is insufficient.
- key_findings: a list of specific, evidence-backed findings (short strings). Do not include a finding you cannot support with a cited evidence item.
- risks: a list of specific, evidence-backed risk statements relevant to this category. Leave empty if none are supported.
- grounding_assessment: "grounded" if the evidence meaningfully covers this category, "partially_grounded" if it covers part of it, or "insufficient_evidence" if the evidence does not address this category at all. Do not force a conclusion when the evidence is insufficient - it is correct and expected to return "insufficient_evidence" with empty findings/risks in that case.
- cited_evidence_indices: the exact indices of every evidence item you relied on for the findings or risks above."""
)


def build_user_message(category: str, category_question: str, evidence_text: str) -> str:
    if not evidence_text:
        return f"Category: {category}\nGuiding question: {category_question}\n\nNo evidence was retrieved for this category."
    return f"Category: {category}\nGuiding question: {category_question}\n\nEvidence:\n{evidence_text}"
