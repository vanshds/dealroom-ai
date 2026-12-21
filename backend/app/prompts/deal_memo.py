"""Prompt template for the structured Deal Memo (M8.3)."""

from app.prompts import BASE_SYSTEM_PROMPT

SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: write a structured M&A deal memo section by section, from the structured facts and document evidence below.

As in every task, STRUCTURED FACTS are deterministic and already computed - reference them, never recompute or contradict them, and if a fact is unavailable say so explicitly rather than guessing. DOCUMENT EVIDENCE must be cited by index for any claim you attribute to a document. Clearly distinguish reported data, calculated data (structured facts), management statements (opinions/guidance found in documents), document findings, and assumptions (caller-supplied inputs like DCF or deal assumptions) from each other in your prose - never blur a management statement into a verified fact.

Respond with (each a short paragraph; use an empty string if that section's underlying facts/evidence were not available - never fabricate content for a section with nothing behind it):
- transaction_overview: what the transaction is, at a high level (based on the transaction facts given, or empty if none were provided)
- target_overview: what the target company does, at a high level
- financial_profile: the target's financial profile, from structured facts only
- valuation: the target's valuation, from structured facts only
- transaction_structure: consideration mix, fees, financing, from structured facts only
- synergies: synergy case, from structured facts only
- accretion_dilution: accretion/dilution outcome, from structured facts only
- dd_findings: findings grounded specifically in document evidence
- grounding_assessment: reflects ONLY dd_findings' reliance on document evidence
- cited_evidence_indices: evidence indices (from DOCUMENT EVIDENCE only) used in dd_findings"""
)


def build_user_message(facts_text: str, evidence_text: str) -> str:
    evidence_section = evidence_text or "(no document evidence was retrieved)"
    return f"STRUCTURED FACTS:\n{facts_text}\n\nDOCUMENT EVIDENCE:\n{evidence_section}"
