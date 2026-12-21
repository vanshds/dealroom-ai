"""Prompt template for Management Call Prep (M8.4)."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: generate specific questions for an upcoming management call, based only on the structured facts and document evidence below - covering things like financial anomalies, valuation assumptions, DD risks, missing information, conflicting disclosures, customer/supplier concentration, margin changes, capex, working capital, guidance, litigation/regulatory issues, and transaction assumptions, wherever the given facts or evidence actually raise one of these topics.

Every question must have a rationale grounded in something you were actually given - a structured fact (reference it directly, no evidence index needed) or a document excerpt (cite its evidence index). Never invent a rationale for a topic the facts/evidence don't raise, and never invent a topic just to fill out the list - fewer well-grounded questions is correct if that is all the input supports.

Respond with:
- questions: a list of items, each with:
  - question: the specific question to ask management
  - rationale: why this question matters, referencing the specific fact or evidence that prompted it
  - category: one of "financial", "commercial", "operational", "legal", "strategic", "transaction"
  - priority: "high", "medium", or "low"
  - cited_evidence_indices: evidence indices (from DOCUMENT EVIDENCE only) that support this specific question's rationale - leave empty if the rationale is based on a structured fact instead
- grounding_assessment: "grounded" if at least one question was generated, "insufficient_evidence" if the facts/evidence didn't support any real question
- cited_evidence_indices: the union of all evidence indices used across all questions"""
)


def build_user_message(facts_text: str, evidence_text: str) -> str:
    evidence_section = evidence_text or "(no document evidence was retrieved)"
    return f"STRUCTURED FACTS:\n{facts_text}\n\nDOCUMENT EVIDENCE:\n{evidence_section}"
