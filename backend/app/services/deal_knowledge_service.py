"""Shared deal-knowledge layer.

Aggregates what the five intelligence systems have produced for a deal
(Autonomous DD Investigator, Deal Truth, Management Intelligence, Deal
Stress, Deal Memory) into one read-only view that the Deal Overview, Deal
Analyst, Deal Memo, Management Call prep and IC Materials consume. Nothing
here computes or generates anything: each section is None when that system
has not been run for the deal (never an invented empty success).
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.deal_intelligence import (
    Investigation,
    InvestigationFinding,
    ManagementMeeting,
    OpenRequest,
)
from app.schemas.deal_analyst import IntelligenceFindingRef
from app.services.ai_investigator_service import latest_findings
from app.services.deal_memory_service import memory_summary_for_deal
from app.services.deal_stress_service import latest_stress_run
from app.services.deal_truth_service import get_deal_truth

def intelligence_findings_for_deal(db: Session, deal_id: int, limit: int = 8) -> list[IntelligenceFindingRef]:
    """Most important findings of the latest investigation (critical/high first, then medium), with their
    citations, for display alongside the Analyst / Memo / IC deliverables."""
    findings = [f for f in latest_findings(db, deal_id) if f.severity != "info" and f.status != "dismissed"]
    findings.sort(key=lambda f: (_SEVERITY_ORDER.get(f.severity, 9), f.id))
    return [
        IntelligenceFindingRef(
            finding_id=f.id, category=f.category, title=f.title, severity=f.severity, evidence_strength=f.evidence_strength,
            origin=f.origin, citations=f.supporting_citations[:3], follow_up_questions=f.follow_up_questions[:3],
        )
        for f in findings[:limit]
    ]


_SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def _investigation_section(db: Session, deal_id: int) -> dict | None:
    latest = db.scalars(
        select(Investigation).where(Investigation.deal_id == deal_id, Investigation.state != "RUNNING",
                                    Investigation.config["kind"].astext.is_distinct_from("meeting_import"))
        .order_by(Investigation.id.desc())
    ).first()
    if latest is None:
        return None
    findings = list(db.scalars(select(InvestigationFinding).where(InvestigationFinding.investigation_id == latest.id)).all())
    findings.sort(key=lambda f: (_SEVERITY_ORDER.get(f.severity, 9), f.id))
    high = [f for f in findings if f.severity in ("critical", "high")]
    return {
        "investigation_id": latest.id, "state": latest.state, "completed_at": latest.completed_at.isoformat() if latest.completed_at else None,
        "error": latest.error, "findings": len(findings), "unresolved": sum(1 for f in findings if f.status in ("open", "unverified")),
        "high_priority": [{"id": f.id, "category": f.category, "title": f.title, "severity": f.severity,
                           "evidence_strength": f.evidence_strength, "origin": f.origin} for f in high[:5]],
        "contradictions": sum(1 for f in findings if f.origin == "deal_truth"),
        "missing_information_items": sum(len(f.missing_information) for f in findings),
        "open_questions": sum(len(f.follow_up_questions) for f in findings),
    }


def _truth_section(db: Session, deal_id: int) -> dict | None:
    truth = get_deal_truth(db, deal_id)
    if truth.total_claims == 0:
        return None
    return {
        "state": truth.state, "message": truth.message, "total_claims": truth.total_claims,
        "verified_claims": truth.verified_claims, "conflicting_claims": truth.conflicting_claims,
        "unsupported_claims": truth.unsupported_claims, "stale_claims": truth.stale_claims,
        "high_impact_inconsistencies": truth.high_impact_inconsistencies,
        "top_contradictions": [
            {"id": c.id, "metric": c.metric, "period": c.period, "kind": c.kind, "severity": c.severity,
             "sources": [f"{row['source']} → {row['display']}" for row in c.comparison]}
            for c in truth.contradictions[:5]
        ],
    }


def _management_section(db: Session, deal_id: int) -> dict | None:
    meetings = list(db.scalars(select(ManagementMeeting).where(ManagementMeeting.deal_id == deal_id).order_by(ManagementMeeting.id.desc())).all())
    if not meetings:
        return None
    open_requests = db.scalar(select(func.count()).select_from(OpenRequest).where(OpenRequest.deal_id == deal_id, OpenRequest.status == "OPEN")) or 0
    return {
        "meetings": len(meetings), "latest_meeting": meetings[0].title, "latest_state": meetings[0].state,
        "open_requests": open_requests,
        "claims_requiring_verification": sum(len(m.summary.get("claims_requiring_verification", [])) for m in meetings),
        "included_in_analyst": sum(1 for m in meetings if m.included_in_analyst),
        "new_risks": sum(len(m.summary.get("new_risks", [])) for m in meetings),
    }


def _stress_section(db: Session, deal_id: int) -> dict | None:
    run = latest_stress_run(db, deal_id)
    if run is None:
        return None
    rows = [r for r in run.result.get("fragility_map", []) if r.get("classification") not in (None, "UNAVAILABLE")]
    rows.sort(key=lambda r: Decimal(r["swing"]), reverse=True)
    return {
        "run_id": run.id, "state": run.state, "base_eps_accretion_pp": (run.result.get("base") or {}).get("outcome_pp"),
        "top_sensitive": [{"variable": r["variable"], "label": r["label"], "classification": r["classification"],
                           "swing_pp": r["swing_pp"]} for r in rows[:3]],
        "breakpoints": [{"variable": b["variable"], "label": b["label"], "value": b["value"]}
                        for b in run.result.get("breakpoints", []) if b.get("found")],
    }


def build_deal_knowledge(db: Session, deal_id: int) -> dict:
    return {
        "investigation": _investigation_section(db, deal_id),
        "deal_truth": _truth_section(db, deal_id),
        "management": _management_section(db, deal_id),
        "stress": _stress_section(db, deal_id),
        "memory": memory_summary_for_deal(db, deal_id),
    }


def render_knowledge_facts(knowledge: dict) -> str | None:
    """Plain-text block for the Deal Analyst / Memo / IC prompts. Only
    sections that were actually run are included; returns None if none were."""
    lines: list[str] = []
    inv = knowledge.get("investigation")
    if inv:
        lines.append(f"AI INVESTIGATION ({inv['state']}): {inv['findings']} findings, {len(inv['high_priority'])} high-priority, "
                     f"{inv['unresolved']} unresolved, {inv['open_questions']} open questions")
        for f in inv["high_priority"]:
            lines.append(f"- [{f['severity']}/{f['evidence_strength']} evidence/{f['category']}] {f['title']}")
    truth = knowledge.get("deal_truth")
    if truth:
        lines.append(f"DEAL TRUTH: {truth['total_claims']} claims; {truth['conflicting_claims']} conflicting, "
                     f"{truth['unsupported_claims']} unsupported, {truth['verified_claims']} verified, {truth['stale_claims']} stale")
        for c in truth["top_contradictions"]:
            lines.append(f"- inconsistency ({c['severity']}) {c['metric']}{' ' + c['period'] if c['period'] else ''}: " + "; ".join(c["sources"]))
    mgmt = knowledge.get("management")
    if mgmt:
        lines.append(f"MANAGEMENT MEETINGS: {mgmt['meetings']} meeting(s); {mgmt['open_requests']} open requests; "
                     f"{mgmt['claims_requiring_verification']} claims requiring verification; {mgmt['new_risks']} new risk statements")
    stress = knowledge.get("stress")
    if stress:
        lines.append(f"DEAL STRESS ({stress['state']}): base EPS accretion/(dilution) {stress['base_eps_accretion_pp']} percentage points")
        for r in stress["top_sensitive"]:
            lines.append(f"- {r['label']}: {r['classification']} (swing {r['swing_pp']} pp)")
        for b in stress["breakpoints"]:
            lines.append(f"- breakpoint: EPS accretion crosses zero at {b['label'].lower()} = {b['value']}")
    memory = knowledge.get("memory")
    if memory and memory.get("similar_deals"):
        lines.append("DEAL MEMORY (descriptive historical evidence only): " + "; ".join(memory["patterns"]) if memory["patterns"]
                     else f"DEAL MEMORY: {len(memory['similar_deals'])} similar deal(s) in the internal deal set")
    if not lines:
        return None
    return ("PRIOR AI ANALYSIS FOR THIS DEAL (evidence-backed findings and deterministic results; leads for the narrative, "
            "not independently verified facts):\n" + "\n".join(lines))
