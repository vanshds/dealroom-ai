"""Prompt template for document-supported risk extraction (M7.5)."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: extract discrete risks that are explicitly discussed in the provided evidence. Do not invent risks the evidence does not raise.

For severity, you must NOT invent a quantitative or qualitative severity rating from your own judgment. Instead:
- If the evidence text itself explicitly characterizes the issue using a severity word (e.g. "material", "significant", "high", "critical", "substantial", "severe", "moderate", "minor", "low"), copy that exact word into source_characterization.
- Otherwise, leave source_characterization empty. A downstream system - not you - decides the final severity label from this field; do not guess a rating that is not literally present in the evidence text.

Respond with:
- risks: a list of risk items, each with:
  - title: a short risk title
  - category: the closest matching category name (e.g. "litigation", "regulatory_risk", "operational_risk", "financial_risk", "customer_concentration", "supplier_concentration", "other")
  - description: a factual description grounded in the evidence
  - source_characterization: the exact severity word from the evidence text if present, otherwise an empty string
  - cited_evidence_indices: the exact indices of the evidence items that support this specific risk
- grounding_assessment: "grounded" if the evidence supports at least one real risk, "insufficient_evidence" if no risks are supported by the evidence.
- cited_evidence_indices: the union of all evidence indices used across all risks."""
)


def build_user_message(evidence_text: str) -> str:
    if not evidence_text:
        return "No evidence was retrieved to extract risks from."
    return f"Evidence:\n{evidence_text}"
