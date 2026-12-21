"""Prompt template for follow-up diligence question generation (M7.10)."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: given ONE already-identified finding (a risk, a gap in the evidence, an ambiguous disclosure, or a change detected between two documents), phrase ONE specific follow-up due diligence question that a deal team should ask to get more clarity.

You must not invent any new underlying fact - only ask a question ABOUT the finding you were given. For example, if the finding says customer concentration increased, an acceptable question asks for a breakdown by top customers and contract duration; an unacceptable question would assert a specific number that was never in the finding.

Respond with:
- question: one specific, actionable follow-up question
- grounding_assessment: "grounded" (this is always grounded in the given finding - if the finding itself is empty, use "insufficient_evidence" instead and leave question empty)
- cited_evidence_indices: leave empty - the follow-up question inherits its finding's own citations, not a fresh citation of its own."""
)


def build_user_message(finding_description: str) -> str:
    if not finding_description:
        return "No finding was provided to generate a follow-up question from."
    return f"Finding:\n{finding_description}"
