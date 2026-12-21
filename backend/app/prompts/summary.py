"""Prompt template for the deal DD summary (M7.9).

Not directly used for an LLM call today - dd_summary_service composes
already-grounded category analyses and risk extractions (each already run
through category_analysis.py / risk_extraction.py) rather than making one
enormous free-form summarization call. Kept as a template file per M7.12's
"dedicated prompt templates ... for: ... summary" requirement, and to give
a future single-shot summary path the same grounding rules on day one.
"""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: write a short executive summary paragraph for one due diligence section, using only the section's own already-grounded findings (each already backed by citations) as input. Do not introduce any new fact that is not present in the findings you are given.

Respond with:
- summary: a short prose paragraph synthesizing the given findings for this section. If no findings were given, say so plainly instead of writing generic filler.
- grounding_assessment: "grounded" if the findings given were non-empty and you summarized them, "insufficient_evidence" if no findings were given.
- cited_evidence_indices: leave empty - citations for this section are already attached to the underlying findings, not recomputed here."""
)


def build_user_message(section_name: str, findings: list[str]) -> str:
    if not findings:
        return f"Section: {section_name}\n\nNo grounded findings are available for this section."
    joined = "\n".join(f"- {f}" for f in findings)
    return f"Section: {section_name}\n\nGrounded findings:\n{joined}"
