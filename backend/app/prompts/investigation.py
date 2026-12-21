"""Prompts for the Autonomous DD Investigator."""

from app.prompts import BASE_SYSTEM_PROMPT

EVALUATION_SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: evaluate ONE due diligence hypothesis about an M&A target against numbered evidence.

Evidence is split into two labeled groups. Indices are global across both groups:
- SUPPORTING SEARCH RESULTS: passages retrieved because they might support the hypothesis.
- CONTRADICTORY SEARCH RESULTS: passages retrieved because they might contradict it.
A passage only counts as support or contradiction if its actual text says so - being retrieved is not enough.

Respond with:
- assessment: "supported", "partially_supported", "not_supported", or "insufficient_evidence"
- title / description: a precise statement of the finding, using only facts present in the evidence (empty if not_supported or insufficient_evidence)
- suggested_severity: your view of seriousness; it will be capped by a deterministic evidence check, so do not inflate it
- affected_metric: the deal or financial metric this could affect (e.g. "revenue", "ebitda_margin", "net_debt", "synergies"), or null
- supporting_evidence_indices / contradicting_evidence_indices: indices whose text actually supports / contradicts the finding
- missing_information: specific information that would be needed to confirm or size the issue and is NOT in the evidence
- follow_up_questions: concrete requests to the target/seller that would close those gaps

Never state a probability or a financial impact unless a number is written in the evidence, and never invent one."""
)

PLAN_SYSTEM_PROMPT = (
    BASE_SYSTEM_PROMPT
    + """

Task: suggest up to 5 additional due diligence hypotheses worth investigating for this deal, beyond the standard checklist
already provided. Base them ONLY on the deal facts and the document titles listed. Each hypothesis needs a category from the
allowed list, a short title, and a retrieval query (keywords likely to appear in a document that would confirm it).
Do not state conclusions - hypotheses are questions to test, not findings."""
)


def build_evaluation_message(
    *, deal_facts: str, hypothesis_title: str, category: str, supporting_block: str, contradictory_block: str
) -> str:
    return (
        f"DEAL FACTS (computed by deterministic systems):\n{deal_facts}\n\n"
        f"HYPOTHESIS ({category}): {hypothesis_title}\n\n"
        f"SUPPORTING SEARCH RESULTS:\n{supporting_block or '(none retrieved)'}\n\n"
        f"CONTRADICTORY SEARCH RESULTS:\n{contradictory_block or '(none retrieved)'}"
    )


def build_plan_message(*, deal_facts: str, document_titles: list[str], categories: list[str], existing_titles: list[str]) -> str:
    docs = "\n".join(f"- {t}" for t in document_titles) or "(no documents)"
    existing = "\n".join(f"- {t}" for t in existing_titles)
    return (
        f"DEAL FACTS:\n{deal_facts}\n\nDOCUMENTS AVAILABLE:\n{docs}\n\n"
        f"ALLOWED CATEGORIES: {', '.join(categories)}\n\nALREADY PLANNED:\n{existing}"
    )
