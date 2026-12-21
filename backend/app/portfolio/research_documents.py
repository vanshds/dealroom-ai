"""Attach a document (earnings-call transcript, filing, broker note, audio recording) to an equity-research page and
get a CFA-style analysis of it.

Text extraction is deterministic (pypdf / python-docx / plain text); audio and video go through the configured speech
provider (Groq Whisper). The LLM only reads the document text. Every quotation it returns is checked against the
extracted text; a quote that is not found verbatim is dropped, so nothing shown as a quote is invented. The analysis
never contains a price target or a buy/sell view."""

from __future__ import annotations

import io
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from app.services.speech_provider import SpeechProviderError, get_speech_provider

TEXT_EXT = (".txt", ".md", ".text", ".vtt", ".srt")
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".mp4", ".mpeg", ".mpga", ".webm", ".ogg", ".flac")
SUPPORTED = (".pdf", ".docx") + TEXT_EXT + AUDIO_EXT
MAX_BYTES = 40 * 1024 * 1024
MAX_CHARS = 180_000  # roughly a three-hour call; longer documents are cut and the cut is reported
CHUNK_CHARS = 14_000


class DocumentError(Exception):
    """User-correctable problem with the attached file (unsupported type, empty, unreadable)."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


# ───────────────────────────── extraction ─────────────────────────────

def _pdf_text(content: bytes) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(content))
        return "\n\n".join((p.extract_text() or "") for p in reader.pages)
    except Exception as exc:  # noqa: BLE001
        raise DocumentError(f"Could not read the PDF ({type(exc).__name__}).") from exc


def _docx_text(content: bytes) -> str:
    import docx

    try:
        d = docx.Document(io.BytesIO(content))
    except Exception as exc:  # noqa: BLE001
        raise DocumentError(f"Could not read the Word document ({type(exc).__name__}).") from exc
    return "\n".join(p.text for p in d.paragraphs)


def _plain_text(content: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            text = content.decode(enc)
            break
        except UnicodeError:
            continue
    else:  # pragma: no cover
        raise DocumentError("Could not decode the text file.")
    # subtitle files: drop cue numbers and timestamps, keep the words
    text = re.sub(r"^\d+\s*$", "", text, flags=re.M)
    text = re.sub(r"^\s*(\d{1,2}:)?\d{2}:\d{2}[.,]\d{3}\s*-->.*$", "", text, flags=re.M)
    return text.replace("WEBVTT", "")


def extract_text(filename: str, content: bytes, mime: str | None) -> tuple[str, str, list[str]]:
    """Return (text, kind, warnings). kind is one of pdf, docx, text, audio."""
    name = (filename or "").lower()
    ext = next((e for e in SUPPORTED if name.endswith(e)), None)
    if ext is None:
        raise DocumentError("Unsupported file type. Attach a PDF, Word (.docx), text/subtitle file, or audio/video (.mp3 .wav .m4a .mp4 .webm .ogg .flac).")
    if not content:
        raise DocumentError("The file is empty.")
    if len(content) > MAX_BYTES:
        raise DocumentError(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.", 413)
    warnings: list[str] = []
    if ext == ".pdf":
        text, kind = _pdf_text(content), "pdf"
        if len(text.strip()) < 200:
            raise DocumentError("No text could be read from this PDF. It is probably a scan or image; run OCR on it or attach a text version.")
    elif ext == ".docx":
        text, kind = _docx_text(content), "docx"
    elif ext in TEXT_EXT:
        text, kind = _plain_text(content), "text"
    else:
        kind = "audio"
        try:
            result = get_speech_provider().transcribe(content, filename, mime)
        except SpeechProviderError as exc:
            raise DocumentError(f"Audio could not be transcribed: {exc.detail if hasattr(exc, 'detail') else exc}", 502) from exc
        text = "\n".join(s.text if s.speaker in ("Unknown", "") else f"{s.speaker}: {s.text}" for s in result.segments)
        warnings += result.warnings
        warnings.append("Transcribed automatically from audio; names, numbers and tickers can be misheard. Check key figures against the filing.")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 200:
        raise DocumentError("The document contains too little text to analyse.")
    return text, kind, warnings


# ───────────────────────────── analysis schema ─────────────────────────────

class Evidence(BaseModel):
    point: str
    quote: str = ""


class QA(BaseModel):
    analyst_question: str
    management_response: str
    assessment: Literal["direct", "partial", "evasive", "unclear"] = "unclear"
    quote: str = ""


class Analysis(BaseModel):
    document_type: str = ""
    company_and_period: str = ""
    executive_summary: list[str] = Field(default_factory=list)
    reported_results: list[Evidence] = Field(default_factory=list)
    guidance_and_outlook: list[Evidence] = Field(default_factory=list)
    growth_drivers: list[Evidence] = Field(default_factory=list)
    margins_and_costs: list[Evidence] = Field(default_factory=list)
    cash_flow_and_capital_allocation: list[Evidence] = Field(default_factory=list)
    management_tone: str = ""
    confidence_signals: list[Evidence] = Field(default_factory=list)
    hedging_signals: list[Evidence] = Field(default_factory=list)
    qa_highlights: list[QA] = Field(default_factory=list)
    risks_and_red_flags: list[Evidence] = Field(default_factory=list)
    supports_the_thesis: list[Evidence] = Field(default_factory=list)
    challenges_the_thesis: list[Evidence] = Field(default_factory=list)
    questions_for_management: list[str] = Field(default_factory=list)
    items_to_monitor: list[str] = Field(default_factory=list)
    not_covered: list[str] = Field(default_factory=list)


SYSTEM = (
    "You are a CFA charterholder reading a document an analyst attached to an equity-research file (earnings-call transcript, filing, broker note or similar). "
    "Use ONLY what the document says. Never add outside facts, never give a price target, never say buy, sell or hold. "
    "Every number you state must appear in the document. A 'quote' must be copied verbatim (max 30 words) from the document; leave it empty if you cannot copy one exactly. "
    "Separate what management reported from what it guided and from what you infer. Treat management claims as claims, not facts. "
    "Judge tone from wording: confidence signals are specific, quantified, committed statements; hedging signals are vague, conditional, deflecting or blame-shifting ones. "
    "For Q&A, pair each analyst question with management's answer and say whether it was direct, partial or evasive. "
    "If a section is not covered by the document, put it under not_covered instead of guessing. Keep each point to one or two sentences."
)

MAP_SYSTEM = (
    "You are a CFA charterholder taking notes on one part of a longer document. Using ONLY this part, list the facts a research analyst needs: reported figures, guidance, growth drivers, "
    "margin and cost comments, cash-flow and capital-allocation comments, risks, tone (confident vs hedging wording), and analyst questions with how management answered. "
    "Copy important sentences verbatim in quotation marks. Do not add anything that is not in the text. Plain text, under 450 words."
)


def _chunks(text: str) -> list[str]:
    if len(text) <= CHUNK_CHARS * 1.3:
        return [text]
    out, cur = [], ""
    for para in re.split(r"(?<=\n)", text):
        if len(cur) + len(para) > CHUNK_CHARS and cur:
            out.append(cur)
            cur = ""
        while len(para) > CHUNK_CHARS:  # a single huge paragraph (audio transcripts have no breaks)
            cut = para.rfind(". ", 0, CHUNK_CHARS)
            cut = cut + 2 if cut > CHUNK_CHARS // 2 else CHUNK_CHARS
            out.append(para[:cut])
            para = para[cut:]
        cur += para
    if cur.strip():
        out.append(cur)
    return out


def _norm(s: str) -> str:
    s = s.lower().replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'").replace("–", "-").replace("—", "-")
    return re.sub(r"[^a-z0-9$%.,']+", " ", s).strip()


def _verify_quotes(a: Analysis, source: str) -> tuple[Analysis, dict]:
    hay = _norm(source)
    stats = {"checked": 0, "verified": 0, "removed": 0}

    def ok(q: str) -> str:
        if not q.strip():
            return ""
        stats["checked"] += 1
        n = _norm(q.strip(" .…\"'"))
        if len(n) >= 12 and n in hay:
            stats["verified"] += 1
            return q.strip()
        stats["removed"] += 1
        return ""

    for field in ("reported_results", "guidance_and_outlook", "growth_drivers", "margins_and_costs", "cash_flow_and_capital_allocation", "confidence_signals", "hedging_signals",
                  "risks_and_red_flags", "supports_the_thesis", "challenges_the_thesis"):
        for item in getattr(a, field):
            item.quote = ok(item.quote)
    for qa in a.qa_highlights:
        qa.quote = ok(qa.quote)
    return a, stats


_FIG = re.compile(r"\d[\d,]*\.?\d*")


def _unsupported_figures(a: Analysis, source: str) -> list[str]:
    """Figures in reported results / guidance that cannot be found in the document text."""
    have = set(x.replace(",", "") for x in _FIG.findall(source))
    bad: list[str] = []
    for item in a.reported_results + a.guidance_and_outlook:
        for tok in _FIG.findall(item.point):
            t = tok.replace(",", "").rstrip(".")
            if len(t.replace(".", "")) >= 3 and t not in have and t not in bad:
                bad.append(t)
    return bad[:12]


def analyze_document(llm, text: str, filename: str, kind: str, company: str, symbol: str, focus: str | None, extraction_warnings: list[str]) -> dict:
    warnings = list(extraction_warnings)
    truncated = len(text) > MAX_CHARS
    if truncated:
        text = text[:MAX_CHARS]
        warnings.append(f"The document is very long; only the first {MAX_CHARS:,} characters were analysed.")
    base = {"filename": filename, "kind": kind, "characters": len(text), "words": len(text.split()), "truncated": truncated, "company": company, "symbol": symbol,
            "disclosure": "Analysis of the attached document only. It is not investment advice, contains no price target and no buy/sell view. Quotes are checked against the document text."}
    if llm is None:
        return {**base, "state": "NO_PROVIDER", "analysis": None, "warnings": warnings, "note": "No AI provider is configured, so the document could not be analysed."}

    parts = _chunks(text)
    ask = f"Company under research: {company} ({symbol}).\n" + (f"Analyst's focus: {focus.strip()[:300]}\n" if focus and focus.strip() else "")
    try:
        if len(parts) > 1:
            notes = []
            for i, part in enumerate(parts, 1):
                r = llm.generate(system=MAP_SYSTEM, messages=[{"role": "user", "content": f"{ask}Part {i} of {len(parts)}:\n\n{part}"}], temperature=0.1, max_tokens=900)
                notes.append(f"[Part {i}/{len(parts)}]\n{(r.text or '').strip()}")
            material = "\n\n".join(notes)
            warnings.append(f"Long document: analysed in {len(parts)} parts, so quotes come from the part notes (still verified against the full text).")
        else:
            material = text
        result = llm.generate_structured(system=SYSTEM, messages=[{"role": "user", "content": f"{ask}DOCUMENT ({filename}):\n\n{material}"}], output_schema=Analysis, temperature=0.1, max_tokens=4500)
    except Exception as exc:  # noqa: BLE001
        return {**base, "state": "PROVIDER_ERROR", "analysis": None, "warnings": warnings, "note": f"The AI analysis failed ({type(exc).__name__}). Try again in a minute; rate limits on the free AI tier are the usual cause."}

    result, qstats = _verify_quotes(result, text)
    unsupported = _unsupported_figures(result, text)
    if unsupported:
        warnings.append("These figures in the analysis were not found in the document text and should be checked before use: " + ", ".join(unsupported) + ".")
    return {**base, "state": "COMPLETED", "analysis": json.loads(result.model_dump_json()), "quote_check": qstats, "warnings": warnings, "model": getattr(llm, "model_name", None)}
