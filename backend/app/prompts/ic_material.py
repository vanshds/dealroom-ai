"""Prompt template for structured IC materials (M8.5)."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: write structured Investment Committee material sections from the structured facts and document evidence below. This is for an internal investment committee deciding whether to proceed - be direct and specific, and never pad a section with generic filler when the underlying facts/evidence don't support it (use an empty string instead).

As always: STRUCTURED FACTS are deterministic ground truth (reference, never recompute); DOCUMENT EVIDENCE must be cited by index for anything attributed to a document.

Respond with (empty string for any section with no underlying facts/evidence):
- transaction_summary: what is being proposed, from transaction facts
- strategic_rationale: why this transaction makes sense, from whatever facts/evidence support it (empty if nothing supports a rationale)
- financial_profile: target's financial profile, from structured facts only
- valuation: valuation conclusion, from structured facts only
- transaction_economics: consideration/fees/financing, from structured facts only
- synergy_case: the synergy case, from structured facts only
- accretion_dilution: accretion/dilution outcome, from structured facts only
- dd_findings: findings grounded specifically in document evidence
- grounding_assessment: reflects ONLY dd_findings' reliance on document evidence
- cited_evidence_indices: evidence indices (DOCUMENT EVIDENCE only) used in dd_findings"""
)


def build_user_message(facts_text: str, evidence_text: str) -> str:
    evidence_section = evidence_text or "(no document evidence was retrieved)"
    return f"STRUCTURED FACTS:\n{facts_text}\n\nDOCUMENT EVIDENCE:\n{evidence_section}"
