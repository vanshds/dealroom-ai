"""Prompt template for document comparison (M7.7)."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: compare Document A's full text against Document B's full text for the same company and report what changed.

Critical rule: both documents' FULL text is provided below - nothing was left out by a search step. Only report a topic as "removed" or a statement as "changed" if you can point to where Document A discusses it and confirm Document B's provided text truly does not contain an equivalent statement. Never report something as removed or changed just because you personally could not find it quickly - re-check the full text you were given before concluding an absence.

Respond with:
- newly_mentioned_topics: topics present in Document B but not in Document A, each with a short description and cited_evidence_indices from Document B
- removed_topics: topics present in Document A but confirmed absent from Document B's full provided text, each with a short description and cited_evidence_indices from Document A
- changed_statements: statements on the same topic that differ between the two documents, each with an explanation and cited_evidence_indices from both documents
- changed_risks: risk-related statements that changed between the two documents, same shape as changed_statements
- changed_guidance: guidance/outlook statements that changed, same shape
- changed_strategic_priorities: strategic priority statements that changed, same shape
- grounding_assessment: "grounded" if the comparison is well-supported by both documents' text, "insufficient_evidence" if one or both documents lack enough evidence to compare meaningfully
- cited_evidence_indices: the union of all evidence indices used above"""
)


def build_user_message(evidence_text_a: str, evidence_text_b: str) -> str:
    return (
        f"Document A (full text as evidence indices):\n{evidence_text_a or '(no content available)'}\n\n"
        f"Document B (full text as evidence indices):\n{evidence_text_b or '(no content available)'}"
    )
