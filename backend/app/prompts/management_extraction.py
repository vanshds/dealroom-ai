"""Prompt template for management guidance / forward-looking statement
extraction (M7.6)."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: extract management guidance, stated expectations, strategic priorities, planned investments, stated risks, and forward-looking statements from the evidence.

Every statement of this kind is management's own claim about the future or its own intentions, never a verified fact - you must mark is_forward_looking=true for guidance, expectations, plans, and projections, and false only for a statement of a decision or fact that has already occurred (e.g. "we completed the acquisition of X").

Respond with:
- statements: a list of items, each with:
  - statement: the extracted statement, in the evidence's own terms (do not add numbers or specifics the evidence did not state)
  - statement_type: one of "guidance", "expectation", "strategic_priority", "planned_investment", "stated_risk", "forward_looking_statement", "other"
  - is_forward_looking: true/false per the rule above
  - period: the period or date the statement refers to, if the evidence states one, otherwise an empty string
  - cited_evidence_indices: the exact indices of the evidence items that support this statement
- grounding_assessment: "grounded" if at least one statement is supported, "insufficient_evidence" if none are.
- cited_evidence_indices: the union of all evidence indices used."""
)


def build_user_message(evidence_text: str) -> str:
    if not evidence_text:
        return "No evidence was retrieved to extract management statements from."
    return f"Evidence:\n{evidence_text}"
