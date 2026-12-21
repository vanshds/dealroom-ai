"""Management Meeting Intelligence.

audio -> speech-to-text -> segments (speaker/timestamp/text) -> topic
segmentation -> claim extraction -> verification against Deal Truth and the
document corpus -> open requests -> risks/gaps/follow-ups.

Everything extracted is deterministic and quote-backed: a claim, commitment
or risk always carries the verbatim sentence, the speaker label and the
timestamp it came from. Speaker names are never invented ("Speaker 1",
"Speaker 2", "Unknown"); the user can rename them. The LLM, if available,
only writes the executive summary.
"""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationFailedError
from app.models.deal import Deal
from app.models.deal_intelligence import (
    Claim,
    Investigation,
    InvestigationFinding,
    ManagementMeeting,
    MeetingSegment,
    OpenRequest,
)
from app.prompts.meeting import SUMMARY_SYSTEM_PROMPT, build_summary_message
from app.schemas.deal_truth import ClaimRead
from app.schemas.management_meeting import (
    OPEN_REQUEST_STATUSES,
    LLMMeetingSummary,
    MeetingActionResult,
    MeetingDetail,
    MeetingRead,
    OpenRequestRead,
    SegmentRead,
)
from app.services.claim_extraction_service import (
    METRIC_LABELS,
    METRIC_RULES,
    METRIC_UNITS,
    extract_claims_from_sentence,
)
from app.services.contradiction_service import ClaimView
from app.services.deal_truth_service import evaluate_claims, run_deal_truth
from app.services.document_retrieval_service import search_by_text
from app.services.due_diligence_service import run_grounded_extraction
from app.services.llm_provider import LLMProvider, get_llm_provider
from app.services.number_format import format_amount
from app.services.speech_provider import (
    SUPPORTED_EXTENSIONS,
    SpeechProvider,
    SpeechProviderError,
    TranscriptSegment,
    get_speech_provider,
)

# ---------------------------------------------------------------------------
# Deterministic language patterns
# ---------------------------------------------------------------------------

_TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "customer": ("customer", "client", "retention", "churn", "renewal", "contract"),
    "supplier": ("supplier", "supply chain", "vendor", "procurement"),
    "financial": ("revenue", "ebitda", "margin", "cash flow", "debt", "earnings", "profit", "capex"),
    "legal": ("lawsuit", "litigation", "legal", "settlement", "claim", "dispute"),
    "regulatory": ("regulator", "regulatory", "compliance", "approval", "antitrust", "licen"),
    "tax": ("tax",),
    "technology": ("software", "platform", "it system", "technology", "migration"),
    "cyber": ("cyber", "breach", "security incident", "ransomware", "data privacy"),
    "hr": ("employee", "headcount", "attrition", "union", "hiring", "pension"),
    "management": ("management team", "succession", "board", "leadership", "ceo", "cfo"),
    "synergy": ("synerg", "integration", "cost savings"),
    "valuation": ("valuation", "multiple", "forecast", "guidance", "projection"),
    "transaction_structure": ("closing", "change of control", "financing", "purchase price", "termination fee"),
    "commercial": ("market share", "pricing", "competition", "competitor", "demand", "pipeline"),
    "operational": ("capacity", "plant", "production", "operations", "supply disruption"),
}

_COMMITMENT = re.compile(
    r"\b(?:we(?:'ll| will)|i(?:'ll| will)|let me|we can|i can)\b[^.?!]{0,30}?\b(?:get back|follow up|send|provide|share|circle back|come back|look into|check)\b",
    re.I,
)
_NO_ANSWER = re.compile(
    r"\b(?:i|we)\s+(?:don't|do not|doesn't|cannot|can't|won't)\s+(?:have|know|recall|remember)\b[^.?!]{0,30}\b(?:that|the|those|number|figure|data|information|answer)\b|\bnot sure\b|\bi'?d have to check\b|\bneed to check\b",
    re.I,
)
_RISK = re.compile(
    r"\b(?:lawsuit|litigation|investigation|breach|ransomware|lost (?:a |our |the )?(?:major )?customer|losing (?:a |our |the )?customer|"
    r"resign(?:ed|ation)?|key (?:person|employee)s? (?:left|leaving)|delay(?:ed)?|recall|penalt(?:y|ies)|fine[ds]?|covenant|default|"
    r"going concern|material weakness|restatement)\b",
    re.I,
)
_HEDGE = re.compile(r"\b(?:expect|believe|confident|anticipate|should|will|remain|continue|think|plan)\w*\b", re.I)
_DIRECTION = [
    ("down", re.compile(r"\b(?:declin\w+|decreas\w+|fall\w*|deteriorat\w+|drop\w*|shrink\w*|reduc\w+|lower)\b", re.I)),
    ("up", re.compile(r"\b(?:improv\w+|increas\w+|grow\w*|expand\w*|rise|rising|accelerat\w+|higher|strengthen\w*)\b", re.I)),
    ("stable", re.compile(r"\b(?:stable|steady|flat|remain\w*|maintain\w*|consistent|unchanged)\b", re.I)),
]
_HIGHER_IS_WORSE = {"churn", "net_debt", "total_debt", "capex"}

_SPEAKER_LINE = re.compile(
    r"^\s*(?P<speaker>[A-Za-z][\w .'\-()]{0,40}?)\s*(?:\[(?P<ts>\d{1,2}:\d{2}(?::\d{2})?)\])?\s*:\s*(?P<text>.+)$"
)
_PLACEHOLDER = re.compile(r"^\[mock-llm", re.I)


def format_timestamp(seconds: float | None) -> str:
    if seconds is None:
        return "n/a"
    total = int(seconds)
    return f"{total // 3600:d}:{total % 3600 // 60:02d}:{total % 60:02d}" if total >= 3600 else f"{total // 60:d}:{total % 60:02d}"


def _to_seconds(ts: str | None) -> float | None:
    if not ts:
        return None
    parts = [int(p) for p in ts.split(":")]
    return float(parts[0] * 60 + parts[1]) if len(parts) == 2 else float(parts[0] * 3600 + parts[1] * 60 + parts[2])


def parse_text_transcript(text: str) -> list[TranscriptSegment]:
    """'Name [mm:ss]: words' lines (timestamp optional). Lines without a
    speaker prefix continue the previous segment, or become 'Unknown'."""
    segments: list[TranscriptSegment] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        match = _SPEAKER_LINE.match(line)
        if match and len(match.group("speaker").split()) <= 5:
            segments.append(
                TranscriptSegment(
                    speaker=match.group("speaker").strip(), text=match.group("text").strip(),
                    start_seconds=_to_seconds(match.group("ts")),
                )
            )
        elif segments:
            segments[-1].text += " " + line.strip()
        else:
            segments.append(TranscriptSegment(speaker="Unknown", text=line.strip()))
    return segments


def classify_topic(text: str) -> str | None:
    lowered = text.lower()
    scores = {topic: sum(lowered.count(k) for k in keywords) for topic, keywords in _TOPIC_KEYWORDS.items()}
    topic, score = max(scores.items(), key=lambda item: (item[1], item[0]))
    return topic if score > 0 else None


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def _is_question(sentence: str) -> bool:
    return sentence.rstrip().endswith("?")


def detect_qualitative_claims(sentence: str) -> list[dict]:
    """'We expect retention to remain stable' -> {metric, direction}. Only for
    sentences with NO numeric claim (those are captured as figures)."""
    if _is_question(sentence) or not _HEDGE.search(sentence) or extract_claims_from_sentence(sentence):
        return []
    direction = next((name for name, pattern in _DIRECTION if pattern.search(sentence)), None)
    if direction is None:
        return []
    found = []
    for metric, _unit, pattern in METRIC_RULES:
        if metric in ("revenue", "ebitda", "net_income", "synergies", "free_cash_flow") and not re.search(
            r"growth|margin|retention|churn", sentence, re.I
        ):
            continue
        if pattern.search(sentence):
            found.append({"metric": metric, "direction": direction, "quote": sentence})
            break
    return found


def detect_requests(segments: list[TranscriptSegment]) -> list[dict]:
    """Commitments ('we'll send the schedule'), non-answers ('I don't have that
    number'), and - when speakers are distinguishable - questions left unanswered."""
    requests: list[dict] = []
    seen: set[tuple[int, str]] = set()  # one request per (segment, question), however many phrases trigger it
    speakers_known = len({s.speaker for s in segments if s.speaker != "Unknown"}) >= 2
    for i, segment in enumerate(segments):
        for sentence in _sentences(segment.text):
            commitment = _COMMITMENT.search(sentence) or _NO_ANSWER.search(sentence)
            if not commitment:
                continue
            previous_question = None
            if i > 0 and segments[i - 1].speaker != segment.speaker:
                questions = [s for s in _sentences(segments[i - 1].text) if _is_question(s)]
                previous_question = questions[-1] if questions else None
            question = previous_question or f"Follow up on: {sentence.rstrip('.')}"
            if (i, question) in seen:
                continue
            seen.add((i, question))
            requests.append({
                "question": question,
                "owner": segment.speaker, "idx": i, "timestamp": segment.start_seconds, "source_text": sentence,
                "kind": "no_answer" if _NO_ANSWER.search(sentence) and not _COMMITMENT.search(sentence) else "commitment",
            })
        if speakers_known and segment.text.rstrip().endswith("?"):
            nxt = segments[i + 1] if i + 1 < len(segments) else None
            if nxt is None or nxt.speaker == segment.speaker:
                question = [s for s in _sentences(segment.text) if _is_question(s)][-1]
                requests.append({
                    "question": question, "owner": None, "idx": i, "timestamp": segment.start_seconds,
                    "source_text": question, "kind": "unanswered",
                })
    return requests


def detect_risks(segments: list[TranscriptSegment]) -> list[dict]:
    risks = []
    for i, segment in enumerate(segments):
        for sentence in _sentences(segment.text):
            if not _is_question(sentence) and _RISK.search(sentence):
                risks.append({"idx": i, "speaker": segment.speaker, "timestamp": segment.start_seconds,
                              "quote": sentence, "topic": classify_topic(sentence)})
    return risks


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


def _metric_series(db: Session, deal_id: int, metric: str) -> list[Claim]:
    claims = db.scalars(
        select(Claim).where(
            Claim.deal_id == deal_id, Claim.metric == metric, Claim.source_type.in_(("document", "database")),
            Claim.period_end.isnot(None), Claim.value.isnot(None),
        )
    ).all()
    by_period: dict[str, Claim] = {}
    for claim in sorted(claims, key=lambda c: (c.source_type != "database", c.id)):
        by_period.setdefault(claim.period or "", claim)
    return sorted(by_period.values(), key=lambda c: c.period_end)


def verify_qualitative_claim(db: Session, deal_id: int, claim: dict) -> dict:
    """Compares a directional management statement with the historical series
    for that metric. It reports a mismatch; it does not say who is right."""
    series = _metric_series(db, deal_id, claim["metric"])
    result = {**claim, "metric_label": METRIC_LABELS.get(claim["metric"], claim["metric"]), "verdict": "no_reference", "series": []}
    if len(series) < 2:
        return result
    first, last = series[0].value, series[-1].value
    unit = METRIC_UNITS.get(claim["metric"])
    delta = last - first
    tolerance = Decimal("0.01") if unit == "ratio" else abs(first) * Decimal("0.05")
    trend = "stable" if abs(delta) <= tolerance else ("up" if delta > 0 else "down")
    higher_is_worse = claim["metric"] in _HIGHER_IS_WORSE
    adverse = (trend == "up") if higher_is_worse else (trend == "down")
    favorable_claim = claim["direction"] in ("stable", "down" if higher_is_worse else "up")
    result["series"] = [
        {"period": c.period, "value": format(c.value.normalize(), "f"), "display": format_amount(c.value, c.unit), "source": c.source_label, "citation": c.citation} for c in series
    ]
    result["historical_trend"] = trend
    result["verdict"] = "requires_verification" if (adverse and favorable_claim) else "consistent_with_history"
    return result


def _suggested_question(check: dict) -> str:
    label = check["metric_label"].lower()
    return f"What operational changes support the expectation that {label} will {'remain stable' if check['direction'] == 'stable' else 'improve' if check['direction'] == 'up' else 'decline'}, given the historical trend?"


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


def _get_deal(db: Session, deal_id: int) -> Deal:
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise NotFoundError(f"Deal {deal_id} not found.")
    return deal


def _segment_transcript_text(segments: list[TranscriptSegment]) -> str:
    return "\n".join(f"{s.speaker} [{format_timestamp(s.start_seconds)}]: {s.text}" for s in segments)


def _citation(meeting: ManagementMeeting, segment: MeetingSegment, quote: str) -> dict:
    return {
        "meeting_id": meeting.id, "segment_idx": segment.idx, "speaker": segment.speaker,
        "start_seconds": segment.start_seconds, "timestamp": format_timestamp(segment.start_seconds), "quote": quote,
    }


def _analyze(
    db: Session, meeting: ManagementMeeting, segments: list[TranscriptSegment], *, use_llm: bool, llm: LLMProvider | None
) -> str | None:
    """Persists segments/claims/requests/summary. Returns an LLM error if the
    optional summary failed (the caller turns it into PARTIAL)."""
    rows: list[MeetingSegment] = []
    for i, seg in enumerate(segments):
        row = MeetingSegment(
            meeting_id=meeting.id, idx=i, speaker=seg.speaker, start_seconds=seg.start_seconds,
            end_seconds=seg.end_seconds, text=seg.text, topic=classify_topic(seg.text),
        )
        db.add(row)
        rows.append(row)
    db.flush()

    # Claims (figures) - statements only, not questions.
    new_claims: list[Claim] = []
    qualitative: list[dict] = []
    label = f"Meeting: {meeting.title}"
    for row in rows:
        for sentence in _sentences(row.text):
            if _is_question(sentence):
                continue
            for extracted in extract_claims_from_sentence(sentence):
                new_claims.append(
                    Claim(
                        deal_id=meeting.deal_id, source_type="meeting", source_id=meeting.id, source_label=label,
                        metric=extracted.metric, value=extracted.value, unit=extracted.unit, period=extracted.period,
                        period_end=extracted.period_end, claim_kind=extracted.claim_kind, qualifier=extracted.qualifier,
                        text=extracted.quote, citation=_citation(meeting, row, extracted.quote),
                        confidence=extracted.confidence, status="unchecked", in_deal_truth=True,
                    )
                )
            for item in detect_qualitative_claims(sentence):
                qualitative.append({**item, "idx": row.idx, "speaker": row.speaker, "timestamp": row.start_seconds})
    db.add_all(new_claims)
    db.flush()

    # Verification: re-evaluate Deal Truth including the meeting's claims.
    run_deal_truth(db, meeting.deal_id)  # refreshes document/database/scenario claims, keeps meeting claims
    evaluate_claims(db, meeting.deal_id)
    refreshed = list(db.scalars(select(Claim).where(Claim.deal_id == meeting.deal_id, Claim.source_type == "meeting", Claim.source_id == meeting.id)).all())

    claim_checks = []
    for claim in refreshed:
        references = db.scalars(
            select(Claim).where(
                Claim.deal_id == meeting.deal_id, Claim.metric == claim.metric, Claim.source_type != "meeting",
                Claim.value.isnot(None),
            )
        ).all()
        document_evidence = []
        try:
            for hit in search_by_text(db, company_id=_get_deal(db, meeting.deal_id).target_company_id, query_text=claim.text, top_k=2,
                                      document_ids=_deal_document_ids(db, meeting.deal_id)):
                document_evidence.append({"document_id": hit.document_id, "document_title": hit.document_title,
                                          "page_start": hit.page_start, "chunk_id": hit.chunk_id, "quote": " ".join(hit.text.split())[:240]})
        except Exception:  # noqa: BLE001 - verification evidence is best-effort; the claim check itself still stands
            document_evidence = []
        claim_checks.append({
            "claim_id": claim.id, "metric": claim.metric, "metric_label": METRIC_LABELS.get(claim.metric, claim.metric),
            "value": str(claim.value), "display": format_amount(claim.value, claim.unit), "quote": claim.text,
            "timestamp": claim.citation.get("timestamp") if claim.citation else None, "speaker": claim.citation.get("speaker") if claim.citation else None, "status": claim.status,
            "reference_values": [
                {"source": r.source_label, "value": str(r.value), "display": format_amount(r.value, r.unit), "period": r.period, "citation": r.citation} for r in references[:4]
            ],
            "document_evidence": document_evidence,
        })

    qualitative_checks = [verify_qualitative_claim(db, meeting.deal_id, q) for q in qualitative]
    for check in qualitative_checks:
        if check["verdict"] == "requires_verification":
            check["suggested_question"] = _suggested_question(check)

    # Open requests
    requests = detect_requests(segments)
    for item in requests:
        row = rows[item["idx"]]
        db.add(
            OpenRequest(
                deal_id=meeting.deal_id, meeting_id=meeting.id, question=item["question"], owner=item["owner"],
                source_timestamp=item["timestamp"], source_text=item["source_text"], category=row.topic, status="OPEN",
            )
        )

    risks = detect_risks(segments)
    contradictions_for_meeting = _meeting_contradictions(db, meeting)

    meeting.summary = {
        "summary_source": "deterministic",
        "executive_summary": (
            f"{len(segments)} transcript segments; {len(refreshed)} figure claims extracted "
            f"({sum(1 for c in refreshed if c.status == 'conflicting')} conflicting with other sources, "
            f"{sum(1 for c in refreshed if c.status == 'verified')} corroborated); "
            f"{len(requests)} open requests; {len(risks)} potential risk statements."
        ),
        "key_topics": sorted({r.topic for r in rows if r.topic}),
        "claim_checks": claim_checks,
        "qualitative_claims": qualitative_checks,
        "claims_requiring_verification": [q for q in qualitative_checks if q["verdict"] == "requires_verification"],
        "contradictions": contradictions_for_meeting,
        "new_risks": risks,
        "new_information_gaps": [r["question"] for r in requests if r["kind"] in ("no_answer", "unanswered")],
        "follow_up_questions": list(dict.fromkeys(
            [r["question"] for r in requests]
            + [q["suggested_question"] for q in qualitative_checks if q.get("suggested_question")]
            + [c["follow_up_question"] for c in contradictions_for_meeting if c.get("follow_up_question")]
        )),
        "financial_metrics_mentioned": [
            {"metric": c.metric, "label": METRIC_LABELS.get(c.metric, c.metric), "value": str(c.value), "display": format_amount(c.value, c.unit),
             "unit": c.unit, "period": c.period, "quote": c.text, "timestamp": c.citation.get("timestamp") if c.citation else None}
            for c in refreshed if c.claim_kind == "historical"
        ],
        "deal_assumptions_mentioned": [
            {"metric": c.metric, "label": METRIC_LABELS.get(c.metric, c.metric), "value": str(c.value), "display": format_amount(c.value, c.unit),
             "unit": c.unit, "kind": c.claim_kind, "quote": c.text, "timestamp": c.citation.get("timestamp") if c.citation else None}
            for c in refreshed if c.claim_kind in ("forecast", "target")
        ],
        "management_commitments": [r for r in requests if r["kind"] == "commitment"],
    }

    llm_error: str | None = None
    if use_llm:
        provider = llm or get_llm_provider()
        summary, error = run_grounded_extraction(
            provider, system_prompt=SUMMARY_SYSTEM_PROMPT,
            user_message=build_summary_message(_segment_transcript_text(segments)[:14000]), output_schema=LLMMeetingSummary,
        )
        if error is not None:
            llm_error = error
        elif summary and summary.executive_summary.strip() and not _PLACEHOLDER.match(summary.executive_summary.strip()):
            meeting.summary = {**meeting.summary, "summary_source": "ai", "executive_summary": summary.executive_summary.strip(),
                               "key_topics": summary.key_topics or meeting.summary["key_topics"]}
    db.flush()
    return llm_error


def _deal_document_ids(db: Session, deal_id: int) -> list[int]:
    from app.models.deal_document import DealDocument

    return list(db.scalars(select(DealDocument.id).where(DealDocument.deal_id == deal_id, DealDocument.status == "processed")).all())


def _meeting_contradictions(db: Session, meeting: ManagementMeeting) -> list[dict]:
    from app.models.deal_intelligence import ClaimContradiction

    meeting_claim_ids = {
        c for (c,) in db.execute(
            select(Claim.id).where(Claim.deal_id == meeting.deal_id, Claim.source_type == "meeting", Claim.source_id == meeting.id)
        )
    }
    out = []
    for row in db.scalars(select(ClaimContradiction).where(ClaimContradiction.deal_id == meeting.deal_id)).all():
        if meeting_claim_ids & set(row.claim_ids):
            out.append({"id": row.id, "metric": row.metric, "period": row.period, "kind": row.kind, "severity": row.severity,
                        "comparison": row.comparison, "implication": row.implication, "follow_up_question": row.follow_up_question})
    return out


def create_meeting_from_transcript(
    db: Session, deal_id: int, *, title: str, transcript_text: str, use_llm: bool = True, llm: LLMProvider | None = None
) -> MeetingDetail:
    _get_deal(db, deal_id)
    segments = parse_text_transcript(transcript_text)
    meeting = ManagementMeeting(
        deal_id=deal_id, title=title, source_kind="transcript", state="RUNNING", provider="text",
        file_hash=hashlib.sha256(transcript_text.encode()).hexdigest(),
    )
    db.add(meeting)
    db.flush()
    if not segments:
        meeting.state, meeting.error = "VALIDATION_ERROR", "The transcript contained no usable text."
        db.commit()
        return get_meeting(db, deal_id, meeting.id)
    return _finish(db, meeting, segments, use_llm=use_llm, llm=llm)


def create_meeting_from_audio(
    db: Session,
    deal_id: int,
    *,
    title: str,
    filename: str,
    audio: bytes,
    mime_type: str | None,
    speech: SpeechProvider | None = None,
    use_llm: bool = True,
    llm: LLMProvider | None = None,
    max_bytes: int | None = None,
) -> MeetingDetail:
    _get_deal(db, deal_id)
    lowered = filename.lower()
    if not lowered.endswith(SUPPORTED_EXTENSIONS):
        raise ValidationFailedError(f"Unsupported audio type. Supported: {', '.join(SUPPORTED_EXTENSIONS)}.")
    if not audio:
        raise ValidationFailedError("The uploaded audio file is empty.")
    if max_bytes is not None and len(audio) > max_bytes:
        raise ValidationFailedError(f"Audio file exceeds the {max_bytes // 1_048_576} MB limit.")

    meeting = ManagementMeeting(
        deal_id=deal_id, title=title, source_kind="audio", file_name=filename, state="RUNNING",
        file_hash=hashlib.sha256(audio).hexdigest(),
    )
    db.add(meeting)
    db.commit()  # visible while transcribing

    try:
        speech = speech or get_speech_provider()
        meeting.provider = speech.name
        transcript = speech.transcribe(audio, filename, mime_type)
    except SpeechProviderError as exc:
        db.rollback()
        meeting = db.get(ManagementMeeting, meeting.id)
        meeting.state, meeting.error = "PROVIDER_ERROR", str(exc)[:500]
        db.commit()
        return get_meeting(db, deal_id, meeting.id)

    meeting.duration_seconds = transcript.duration_seconds
    segments = [
        TranscriptSegment(
            speaker=s.speaker or "Unknown", text=s.text, start_seconds=s.start_seconds, end_seconds=s.end_seconds
        )
        for s in transcript.segments
        if s.text.strip()
    ]
    if not segments:
        meeting.state, meeting.error = "NO_EVIDENCE", "The recording contained no recognizable speech."
        db.commit()
        return get_meeting(db, deal_id, meeting.id)
    detail = _finish(db, meeting, segments, use_llm=use_llm, llm=llm)
    if transcript.warnings:
        refreshed = db.get(ManagementMeeting, meeting.id)
        refreshed.summary = {**refreshed.summary, "warnings": transcript.warnings}
        db.commit()
        return get_meeting(db, deal_id, meeting.id)
    return detail


def _finish(db: Session, meeting: ManagementMeeting, segments: list[TranscriptSegment], *, use_llm: bool, llm: LLMProvider | None) -> MeetingDetail:
    try:
        llm_error = _analyze(db, meeting, segments, use_llm=use_llm, llm=llm)
        meeting.state = "PARTIAL" if llm_error else "COMPLETED"
        meeting.error = f"AI summary unavailable: {llm_error}"[:500] if llm_error else None
        db.commit()
    except Exception as exc:  # noqa: BLE001 - leave a FAILED meeting (with transcript) rather than a stuck RUNNING one
        db.rollback()
        meeting = db.get(ManagementMeeting, meeting.id)
        meeting.state, meeting.error = "FAILED", f"{type(exc).__name__}: {exc}"[:500]
        db.commit()
    return get_meeting(db, meeting.deal_id, meeting.id)


# ---------------------------------------------------------------------------
# Reads, edits, actions
# ---------------------------------------------------------------------------


def _meeting_or_404(db: Session, deal_id: int, meeting_id: int) -> ManagementMeeting:
    meeting = db.get(ManagementMeeting, meeting_id)
    if meeting is None or meeting.deal_id != deal_id:
        raise NotFoundError(f"Meeting {meeting_id} not found for deal {deal_id}.")
    return meeting


def get_meeting(db: Session, deal_id: int, meeting_id: int) -> MeetingDetail:
    meeting = _meeting_or_404(db, deal_id, meeting_id)
    segments = db.scalars(select(MeetingSegment).where(MeetingSegment.meeting_id == meeting_id).order_by(MeetingSegment.idx)).all()
    claims = db.scalars(select(Claim).where(Claim.deal_id == deal_id, Claim.source_type == "meeting", Claim.source_id == meeting_id).order_by(Claim.id)).all()
    requests = db.scalars(select(OpenRequest).where(OpenRequest.meeting_id == meeting_id).order_by(OpenRequest.id)).all()
    names = meeting.speaker_map or {}
    segment_reads = []
    for segment in segments:
        read = SegmentRead.model_validate(segment)
        read.display_speaker = names.get(segment.speaker, segment.speaker)
        segment_reads.append(read)
    request_reads = []
    for request in requests:
        read = OpenRequestRead.model_validate(request)
        read.owner = names.get(request.owner, request.owner) if request.owner else None
        request_reads.append(read)
    return MeetingDetail(
        meeting=MeetingRead.model_validate(meeting), segments=segment_reads,
        claims=[ClaimRead.model_validate(c) for c in claims], open_requests=request_reads,
    )


def list_meetings(db: Session, deal_id: int) -> list[ManagementMeeting]:
    _get_deal(db, deal_id)
    return list(db.scalars(select(ManagementMeeting).where(ManagementMeeting.deal_id == deal_id).order_by(ManagementMeeting.id.desc())).all())


def list_open_requests(db: Session, deal_id: int) -> list[OpenRequest]:
    _get_deal(db, deal_id)
    return list(db.scalars(select(OpenRequest).where(OpenRequest.deal_id == deal_id).order_by(OpenRequest.id)).all())


def rename_speakers(db: Session, deal_id: int, meeting_id: int, speaker_map: dict[str, str]) -> MeetingDetail:
    meeting = _meeting_or_404(db, deal_id, meeting_id)
    cleaned = {k: v.strip() for k, v in speaker_map.items() if v and v.strip()}
    meeting.speaker_map = {**(meeting.speaker_map or {}), **cleaned}
    db.commit()
    return get_meeting(db, deal_id, meeting_id)


def update_open_request(db: Session, deal_id: int, request_id: int, status: str) -> OpenRequest:
    if status not in OPEN_REQUEST_STATUSES:
        raise ValidationFailedError(f"Invalid status '{status}'.")
    request = db.get(OpenRequest, request_id)
    if request is None or request.deal_id != deal_id:
        raise NotFoundError(f"Open request {request_id} not found for deal {deal_id}.")
    request.status = status
    db.commit()
    db.refresh(request)
    return request


def _meeting_import_investigation(db: Session, deal_id: int) -> Investigation:
    investigation = db.scalars(
        select(Investigation).where(Investigation.deal_id == deal_id, Investigation.config["kind"].astext == "meeting_import")
    ).first()
    if investigation is None:
        investigation = Investigation(
            deal_id=deal_id, state="COMPLETED", max_iterations=1, iterations_run=0, config={"kind": "meeting_import"},
            summary={"note": "Container for items sent to DD from management meetings."},
        )
        db.add(investigation)
        db.flush()
    return investigation


def apply_action(db: Session, deal_id: int, meeting_id: int, action: str, target_id: int | None) -> MeetingActionResult:
    meeting = _meeting_or_404(db, deal_id, meeting_id)

    if action == "update_deal_analyst":
        meeting.included_in_analyst = True
        db.commit()
        return MeetingActionResult(action=action, persisted="management_meetings.included_in_analyst", record_id=meeting.id,
                                   detail="The Deal Analyst will include this meeting's claims, requests and risks.")

    if action in ("send_to_dd", "add_management_question"):
        request = db.get(OpenRequest, target_id) if target_id else None
        if request is None or request.meeting_id != meeting_id:
            raise NotFoundError("Open request not found for this meeting.")
        if action == "add_management_question":
            request.is_management_question = True
            db.commit()
            return MeetingActionResult(action=action, persisted="open_requests.is_management_question", record_id=request.id)
        if request.sent_to_dd:
            return MeetingActionResult(action=action, persisted="investigation_findings", detail="Already sent to DD.")
        investigation = _meeting_import_investigation(db, deal_id)
        finding = InvestigationFinding(
            investigation_id=investigation.id, deal_id=deal_id, category=request.category or "management",
            title=f"Open item from management meeting: {request.question[:200]}",
            description=request.source_text or request.question, severity="info", evidence_strength="weak",
            affected_metric=None,
            supporting_citations=[{"meeting_id": meeting_id, "timestamp": format_timestamp(request.source_timestamp),
                                   "speaker": request.owner, "quote": request.source_text}],
            missing_information=[request.question], follow_up_questions=[request.question], status="open", origin="meeting",
        )
        db.add(finding)
        request.sent_to_dd = True
        db.commit()
        return MeetingActionResult(action=action, persisted="investigation_findings", record_id=finding.id)

    if action == "add_to_deal_truth":
        claim = db.get(Claim, target_id) if target_id else None
        if claim is None or claim.deal_id != deal_id or claim.source_id != meeting_id or claim.source_type != "meeting":
            raise NotFoundError("Claim not found for this meeting.")
        claim.in_deal_truth = True
        evaluate_claims(db, deal_id)
        db.commit()
        return MeetingActionResult(action=action, persisted="claims.in_deal_truth", record_id=claim.id,
                                   detail="Claim included in Deal Truth and contradictions re-evaluated.")
    raise ValidationFailedError(f"Unknown action '{action}'.")


def meetings_for_analyst(db: Session, deal_id: int) -> dict:
    """Aggregate for the Deal Analyst / IC materials: only meetings the user
    explicitly marked as included."""
    meetings = db.scalars(
        select(ManagementMeeting).where(ManagementMeeting.deal_id == deal_id, ManagementMeeting.included_in_analyst.is_(True))
    ).all()
    return {
        "meetings": [{"id": m.id, "title": m.title, "summary": m.summary.get("executive_summary"),
                      "claims_requiring_verification": m.summary.get("claims_requiring_verification", []),
                      "new_risks": m.summary.get("new_risks", [])} for m in meetings],
        "open_requests": [r.question for r in db.scalars(select(OpenRequest).where(OpenRequest.deal_id == deal_id, OpenRequest.status == "OPEN")).all()],
    }
