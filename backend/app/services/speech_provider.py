"""Speech-to-text provider abstraction for management meetings.

- MockSpeechProvider: deterministic and offline. It NEVER invents a
  transcript - unless a test queues one it raises SpeechProviderError.
- GroqWhisperProvider: Whisper (whisper-large-v3[-turbo]) via Groq's
  OpenAI-compatible /audio/transcriptions endpoint. Whisper does not
  diarize, so every segment is attributed to "Unknown".
- DeepgramProvider: Deepgram /v1/listen with diarization (Speaker 1, 2, ...).

Provider/model/key come from SPEECH_PROVIDER / SPEECH_MODEL / SPEECH_API_KEY
(the Groq adapter falls back to GROQ_API_KEY). Keys stay server-side and are
never logged or put into error messages.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import httpx

from app.core.config import get_settings
from app.core.exceptions import DealRoomError

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = (".mp3", ".wav", ".m4a", ".mp4")


class SpeechProviderError(DealRoomError):
    status_code = 502
    detail = "Speech provider error."


@dataclass
class TranscriptSegment:
    speaker: str
    text: str
    start_seconds: float | None = None
    end_seconds: float | None = None


@dataclass
class TranscriptResult:
    segments: list[TranscriptSegment]
    duration_seconds: float | None = None
    provider: str = "unknown"
    warnings: list[str] = field(default_factory=list)


class SpeechProvider(ABC):
    name: str

    @abstractmethod
    def transcribe(self, audio: bytes, filename: str, mime_type: str | None = None) -> TranscriptResult:
        """Return a diarized (where supported) transcript, or raise
        SpeechProviderError. Must not fabricate content."""


class MockSpeechProvider(SpeechProvider):
    name = "mock"

    def __init__(self) -> None:
        self._queue: list[object] = []
        self.calls: list[dict] = []

    def queue_transcript(self, result: TranscriptResult | Exception) -> None:
        self._queue.append(result)

    def transcribe(self, audio: bytes, filename: str, mime_type: str | None = None) -> TranscriptResult:
        self.calls.append({"filename": filename, "bytes": len(audio), "mime_type": mime_type})
        if not self._queue:
            raise SpeechProviderError(
                "No speech provider is configured (SPEECH_PROVIDER=mock): audio cannot be transcribed. "
                "Configure SPEECH_PROVIDER=groq or deepgram, or submit a text transcript instead."
            )
        item = self._queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item  # type: ignore[return-value]


def _speaker_label(raw: object) -> str:
    try:
        return f"Speaker {int(raw) + 1}"
    except (TypeError, ValueError):
        return "Unknown"


class GroqWhisperProvider(SpeechProvider):
    name = "groq"

    def __init__(self, api_key: str, model: str | None, base_url: str, timeout: int) -> None:
        self._api_key = api_key
        self._model = model or "whisper-large-v3-turbo"
        self._url = base_url.rstrip("/") + "/audio/transcriptions"
        self._timeout = timeout

    def transcribe(self, audio: bytes, filename: str, mime_type: str | None = None) -> TranscriptResult:
        try:
            response = httpx.post(
                self._url,
                headers={"Authorization": f"Bearer {self._api_key}"},
                data={"model": self._model, "response_format": "verbose_json", "temperature": "0"},
                files={"file": (filename, audio, mime_type or "application/octet-stream")},
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise SpeechProviderError(f"Groq transcription network error ({type(exc).__name__}).") from exc
        if response.status_code != 200:
            raise SpeechProviderError(f"Groq transcription failed: {response.status_code} {response.text[:300]}")
        body = response.json()
        segments = [
            TranscriptSegment(
                speaker="Unknown", text=(seg.get("text") or "").strip(),
                start_seconds=seg.get("start"), end_seconds=seg.get("end"),
            )
            for seg in body.get("segments", [])
            if (seg.get("text") or "").strip()
        ]
        if not segments and (body.get("text") or "").strip():
            segments = [TranscriptSegment(speaker="Unknown", text=body["text"].strip())]
        if not segments:
            raise SpeechProviderError("The transcription contained no speech.")
        return TranscriptResult(
            segments=segments, duration_seconds=body.get("duration"), provider=self.name,
            warnings=["Speaker diarization is not available with this provider; all speech is attributed to 'Unknown'."],
        )


class DeepgramProvider(SpeechProvider):
    name = "deepgram"

    def __init__(self, api_key: str, model: str | None, timeout: int) -> None:
        self._api_key = api_key
        self._model = model or "nova-2"
        self._timeout = timeout

    def transcribe(self, audio: bytes, filename: str, mime_type: str | None = None) -> TranscriptResult:
        try:
            response = httpx.post(
                "https://api.deepgram.com/v1/listen",
                params={"model": self._model, "diarize": "true", "punctuate": "true", "utterances": "true", "smart_format": "true"},
                headers={"Authorization": f"Token {self._api_key}", "Content-Type": mime_type or "application/octet-stream"},
                content=audio,
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise SpeechProviderError(f"Deepgram transcription network error ({type(exc).__name__}).") from exc
        if response.status_code != 200:
            raise SpeechProviderError(f"Deepgram transcription failed: {response.status_code} {response.text[:300]}")
        body = response.json()
        utterances = (body.get("results") or {}).get("utterances") or []
        segments = [
            TranscriptSegment(
                speaker=_speaker_label(u.get("speaker")), text=(u.get("transcript") or "").strip(),
                start_seconds=u.get("start"), end_seconds=u.get("end"),
            )
            for u in utterances
            if (u.get("transcript") or "").strip()
        ]
        if not segments:
            raise SpeechProviderError("The transcription contained no speech.")
        return TranscriptResult(
            segments=segments, duration_seconds=(body.get("metadata") or {}).get("duration"), provider=self.name
        )


def get_speech_provider() -> SpeechProvider:
    settings = get_settings()
    provider = (settings.speech_provider or "mock").lower()
    if provider == "groq":
        key = settings.speech_api_key or settings.groq_api_key
        if not key:
            raise SpeechProviderError("SPEECH_PROVIDER=groq requires GROQ_API_KEY (or SPEECH_API_KEY).")
        return GroqWhisperProvider(key, settings.speech_model, settings.groq_base_url, settings.speech_timeout_seconds)
    if provider == "deepgram":
        if not settings.speech_api_key:
            raise SpeechProviderError("SPEECH_PROVIDER=deepgram requires SPEECH_API_KEY.")
        return DeepgramProvider(settings.speech_api_key, settings.speech_model, settings.speech_timeout_seconds)
    if provider == "mock":
        return MockSpeechProvider()
    raise SpeechProviderError(f"Speech provider '{provider}' is not implemented. Use 'mock', 'groq' or 'deepgram'.")
