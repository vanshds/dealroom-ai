"""Common state vocabulary for every AI operation.

Each state means something different and must never be collapsed into
another: a PROVIDER_ERROR is not "no results", a RETRIEVAL_ERROR is not
"no risks found", NO_EVIDENCE is not a provider failure. UIs render each
state distinctly; services return the state alongside (never instead of)
whatever partial data exists.
"""

from __future__ import annotations

from typing import Literal

AIState = Literal[
    "QUEUED",
    "RUNNING",
    "COMPLETED",
    "PARTIAL",
    "NO_EVIDENCE",
    "RETRIEVAL_ERROR",
    "PROVIDER_ERROR",
    "VALIDATION_ERROR",
    "FAILED",
]

AI_STATES: tuple[str, ...] = (
    "QUEUED", "RUNNING", "COMPLETED", "PARTIAL", "NO_EVIDENCE",
    "RETRIEVAL_ERROR", "PROVIDER_ERROR", "VALIDATION_ERROR", "FAILED",
)


def resolve_final_state(
    *, produced_results: bool, had_provider_error: bool, had_retrieval_error: bool, had_evidence: bool
) -> str:
    """Single place that decides the terminal state of a multi-step AI run
    so the precedence is identical everywhere:

    - nothing produced + a provider failure       -> PROVIDER_ERROR
    - nothing produced + a retrieval failure      -> RETRIEVAL_ERROR
    - nothing produced + no evidence was found    -> NO_EVIDENCE
    - results produced but some step failed       -> PARTIAL
    - results produced, nothing failed            -> COMPLETED
    """
    if produced_results:
        return "PARTIAL" if (had_provider_error or had_retrieval_error) else "COMPLETED"
    if had_provider_error:
        return "PROVIDER_ERROR"
    if had_retrieval_error:
        return "RETRIEVAL_ERROR"
    if not had_evidence:
        return "NO_EVIDENCE"
    return "COMPLETED"
