"""Prompt template for evidence-grounded Q&A (M7.2)."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: answer the user's due diligence question using only the numbered evidence items provided.

Respond with:
- answer: a direct answer to the question, written in plain prose, citing evidence by index inline (e.g. "(Evidence 2)") wherever you state a fact.
- grounding_assessment: "grounded" if the evidence fully supports your answer, "partially_grounded" if it supports part of the answer, or "insufficient_evidence" if the evidence does not meaningfully address the question.
- cited_evidence_indices: the exact indices (integers) of every evidence item you relied on. Leave this empty if grounding_assessment is "insufficient_evidence"."""
)


def build_user_message(question: str, evidence_text: str) -> str:
    if not evidence_text:
        return f"Question: {question}\n\nNo evidence was retrieved for this question."
    return f"Question: {question}\n\nEvidence:\n{evidence_text}"
