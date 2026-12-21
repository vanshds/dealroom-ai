"""Deterministic evidence strength and severity classification.

The LLM may *suggest* a severity, but evidence strength is computed here
from the actual citations, and the final severity is capped by that
strength and raised by legitimately-computed exposure - so a finding can
never be "critical" on the model's say-so alone, and a finding with no
evidence can never look strong.
"""

from __future__ import annotations

from decimal import Decimal

SEVERITIES = ("critical", "high", "medium", "low", "info")
EVIDENCE_STRENGTHS = ("strong", "moderate", "weak", "none")

_SEVERITY_RANK = {name: i for i, name in enumerate(SEVERITIES)}  # 0 = most severe

# Default priority by category when no model suggestion exists (data-driven findings).
CATEGORY_BASE_SEVERITY = {
    "financial": "medium", "commercial": "medium", "customer": "medium", "supplier": "medium",
    "operational": "medium", "regulatory": "high", "legal": "high", "tax": "medium", "technology": "low",
    "cyber": "high", "hr": "low", "management": "medium", "synergy": "medium", "valuation": "medium",
    "transaction_structure": "medium",
}


def score_evidence(
    supporting: list[dict],
    contradictory: list[dict],
    *,
    corroborated_by_data: bool = False,
    explicit_figure: bool = False,
) -> str:
    """strong   - >=2 supporting citations from >=2 documents (or 1 plus
                  deterministic-data corroboration) and nothing contradicting
       moderate - some support but contradicted, or 2+ citations from one document
       weak     - a single supporting citation (moderate if it states an explicit figure)
       none     - no supporting citation"""
    if not supporting and not corroborated_by_data:
        return "none"
    documents = {c.get("document_id") for c in supporting if c.get("document_id") is not None}
    strong_support = (len(supporting) >= 2 and len(documents) >= 2) or (supporting and corroborated_by_data)
    if corroborated_by_data and not supporting:
        return "moderate" if not contradictory else "weak"
    if strong_support and not contradictory:
        return "strong"
    if contradictory and supporting:
        return "moderate" if (strong_support or len(supporting) >= 2) else "weak"
    if len(supporting) >= 2:
        return "moderate"
    # One citation that literally states the figure (deterministic extraction)
    # is moderate evidence for that figure; free-text support from one passage is weak.
    return "moderate" if explicit_figure else "weak"


def classify_severity(
    *,
    suggested: str | None,
    category: str,
    evidence_strength: str,
    exposure_ratio: Decimal | None,
) -> str:
    """suggested (model/rule) -> clamp to a known value; raise by computed
    exposure (share of revenue or EV); cap by evidence strength."""
    severity = suggested if suggested in _SEVERITY_RANK else CATEGORY_BASE_SEVERITY.get(category, "medium")

    if exposure_ratio is not None:
        if exposure_ratio >= Decimal("0.40"):
            severity = _more_severe(severity, "critical")
        elif exposure_ratio >= Decimal("0.20"):
            severity = _more_severe(severity, "high")
        elif exposure_ratio >= Decimal("0.10"):
            severity = _more_severe(severity, "medium")

    if evidence_strength == "none":
        return "info"
    if evidence_strength == "weak":
        severity = _less_severe(severity, "medium")  # weak evidence can never exceed medium
    return severity


def _more_severe(a: str, b: str) -> str:
    return a if _SEVERITY_RANK[a] <= _SEVERITY_RANK[b] else b


def _less_severe(a: str, cap: str) -> str:
    return a if _SEVERITY_RANK[a] >= _SEVERITY_RANK[cap] else cap
