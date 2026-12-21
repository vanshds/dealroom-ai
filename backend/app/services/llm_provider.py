"""LLM provider abstraction (M7.1).

Every due-diligence service depends only on `LLMProvider` /
`get_llm_provider()`, never on a specific vendor SDK. `MockLLMProvider` is
deterministic and requires no network access or credentials - it is the
default (`LLM_PROVIDER=mock`) so tests and local dev never need an API key.
`AnthropicLLMProvider` is a real adapter that can be swapped in via
configuration alone; no due-diligence service changes when it is used.
"""

from __future__ import annotations

import json
import time
import typing
from abc import ABC, abstractmethod
from typing import Literal, TypeVar

import httpx

from pydantic import BaseModel
from pydantic_core import PydanticUndefined

from app.core.config import get_settings
from app.core.exceptions import LLMParsingError, LLMProviderError
from app.schemas.llm import LLMResponse

T = TypeVar("T", bound=BaseModel)


class LLMProvider(ABC):
    model_name: str

    @abstractmethod
    def generate(
        self,
        *,
        system: str,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Free-form text generation."""

    @abstractmethod
    def generate_structured(
        self,
        *,
        system: str,
        messages: list[dict],
        output_schema: type[T],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> T:
        """Generation constrained to `output_schema`. Must raise
        `LLMParsingError` (never return an unvalidated/partial object) when
        the provider's output cannot be validated against the schema, and
        `LLMProviderError` on any provider-side failure."""


def _safe_default_for_annotation(field_name: str, annotation: object) -> object:
    """Builds a conservative placeholder value for one field of a mock
    structured response, so a live call with no queued response still
    returns a validated, obviously-a-stub object instead of erroring.

    Deliberately biased toward the "no grounding claimed" side: a
    `grounding_assessment`-named field defaults to `insufficient_evidence`,
    never `grounded` - a missing/unconfigured mock must never look more
    confident than it is.
    """
    if field_name == "grounding_assessment":
        return "insufficient_evidence"
    if field_name in ("cited_evidence_indices", "cited_chunk_indices"):
        return []

    origin = typing.get_origin(annotation)
    if origin is Literal:
        return typing.get_args(annotation)[0]
    if origin in (list, typing.List):  # noqa: UP006 - runtime check, not annotation
        return []
    if annotation is str:
        return f"[mock-llm: no response configured for '{field_name}']"
    if annotation is int:
        return 0
    if annotation is float:
        return 0.0
    if annotation is bool:
        return False
    return None


def build_default_structured_response(output_schema: type[T]) -> T:
    values: dict[str, object] = {}
    for name, field in output_schema.model_fields.items():
        if field.default is not None and field.default is not PydanticUndefined:
            values[name] = field.default
            continue
        if field.default_factory is not None:
            values[name] = field.default_factory()
            continue
        values[name] = _safe_default_for_annotation(name, field.annotation)
    return output_schema(**values)


class MockLLMProvider(LLMProvider):
    """Deterministic, offline provider for tests and local dev.

    Call `queue_response(...)` before invoking a service to control exactly
    what "the model said" for that call - pass a validated Pydantic
    instance for a structured response, a string for a free-form
    `generate()` response, or an `Exception` instance to simulate a
    provider failure. With no response queued, `generate_structured`
    returns a safe, obviously-a-placeholder default (see
    `build_default_structured_response`) instead of raising, so the app
    works out of the box in `LLM_PROVIDER=mock` mode without any test
    scaffolding.
    """

    def __init__(self, model_name: str = "mock-llm") -> None:
        self.model_name = model_name
        self._queue: list[object] = []
        self.call_log: list[dict] = []

    def queue_response(self, response: object) -> None:
        self._queue.append(response)

    def generate(
        self,
        *,
        system: str,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        self.call_log.append({"system": system, "messages": messages, "structured": False})
        if self._queue:
            item = self._queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return LLMResponse(text=str(item), model=self.model_name, stop_reason="end_turn")

        user_text = " ".join(str(m.get("content", "")) for m in messages if m.get("role") == "user")
        return LLMResponse(
            text=f"[mock-llm response for]: {user_text[:200]}", model=self.model_name, stop_reason="end_turn"
        )

    def generate_structured(
        self,
        *,
        system: str,
        messages: list[dict],
        output_schema: type[T],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> T:
        self.call_log.append({"system": system, "messages": messages, "structured": True, "schema": output_schema})
        if self._queue:
            item = self._queue.pop(0)
            if isinstance(item, Exception):
                raise item
            if not isinstance(item, output_schema):
                raise LLMParsingError(
                    f"Queued mock response of type {type(item).__name__} does not match "
                    f"requested schema {output_schema.__name__}."
                )
            return item

        return build_default_structured_response(output_schema)


class AnthropicLLMProvider(LLMProvider):
    """Real provider adapter using the official Anthropic SDK. Only
    instantiated when `LLM_PROVIDER=anthropic` - the `anthropic` package is
    imported lazily so `MockLLMProvider` never requires it to be installed
    or configured."""

    def __init__(self, model: str, api_key: str | None, temperature: float, max_tokens: int) -> None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - exercised only when the package is missing
            raise LLMProviderError(
                "The 'anthropic' package is required for LLM_PROVIDER=anthropic. Install it with "
                "`pip install anthropic`."
            ) from exc

        self._anthropic = anthropic
        self.model_name = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()

    def generate(
        self,
        *,
        system: str,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        try:
            response = self._client.messages.create(
                model=self.model_name,
                max_tokens=max_tokens or self.max_tokens,
                temperature=temperature if temperature is not None else self.temperature,
                system=system,
                messages=messages,
            )
        except (self._anthropic.APIStatusError, self._anthropic.APIConnectionError) as exc:
            raise LLMProviderError(f"Anthropic API error: {exc}") from exc

        text = next((block.text for block in response.content if block.type == "text"), "")
        return LLMResponse(text=text, model=response.model, stop_reason=response.stop_reason or "end_turn")

    def generate_structured(
        self,
        *,
        system: str,
        messages: list[dict],
        output_schema: type[T],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> T:
        try:
            response = self._client.messages.parse(
                model=self.model_name,
                max_tokens=max_tokens or self.max_tokens,
                temperature=temperature if temperature is not None else self.temperature,
                system=system,
                messages=messages,
                output_format=output_schema,
            )
        except (self._anthropic.APIStatusError, self._anthropic.APIConnectionError) as exc:
            raise LLMProviderError(f"Anthropic API error: {exc}") from exc

        if response.parsed_output is None:
            raise LLMParsingError("Anthropic response did not include valid structured output.")
        return response.parsed_output


class GeminiLLMProvider(LLMProvider):
    """Gemini adapter using the currently supported google-genai SDK.

    The SDK is imported lazily so mock mode remains dependency-free, and the
    provider keeps the same LLM abstraction used by all due-diligence services.
    """

    def __init__(
        self,
        model: str,
        api_key: str | None,
        temperature: float,
        max_tokens: int,
        timeout_seconds: int = 30,
        max_retries: int = 2,
    ) -> None:
        if not api_key:
            raise LLMProviderError("LLM_PROVIDER=gemini requires GEMINI_API_KEY (or legacy LLM_API_KEY) to be configured.")

        try:
            from google import genai
        except ImportError as exc:  # pragma: no cover - exercised when dependency is missing
            raise LLMProviderError(
                "The 'google-genai' package is required for LLM_PROVIDER=gemini. Install it with "
                "`pip install google-genai`."
            ) from exc

        self._genai = genai
        self.model_name = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._client = genai.Client(api_key=api_key, http_options={"timeout": timeout_seconds * 1000})

    def _build_contents(self, system: str, messages: list[dict]) -> str:
        content_lines = [f"System: {system}"]
        for message in messages:
            role = message.get("role", "user")
            body = message.get("content", "")
            if isinstance(body, list):
                body = "\n".join(str(part.get("text", "")) for part in body if isinstance(part, dict))
            content_lines.append(f"{role.title()}: {body}")
        return "\n\n".join(content_lines)

    def generate(
        self,
        *,
        system: str,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        try:
            response = self._client.models.generate_content(
                model=self.model_name,
                contents=self._build_contents(system, messages),
                config={
                    "temperature": temperature if temperature is not None else self.temperature,
                    "max_output_tokens": max_tokens or self.max_tokens,
                    "candidate_count": 1,
                },
            )
        except Exception as exc:  # pragma: no cover - depends on network and SDK behaviour
            raise LLMProviderError(f"Gemini API error: {exc}") from exc

        text = ""
        if hasattr(response, "text") and response.text:
            text = response.text
        elif hasattr(response, "candidates") and response.candidates:
            candidate = response.candidates[0]
            if hasattr(candidate, "content") and candidate.content:
                try:
                    parts = getattr(candidate.content, "parts", [])
                    if parts:
                        text = "".join(getattr(part, "text", "") for part in parts if getattr(part, "text", None))
                except Exception:
                    pass
        return LLMResponse(text=text, model=self.model_name, stop_reason="end_turn")

    def generate_structured(
        self,
        *,
        system: str,
        messages: list[dict],
        output_schema: type[T],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> T:
        forced_messages = [
            {"role": "user", "content": "Return valid JSON matching the requested schema only. Do not include markdown fences."}
        ] + list(messages)
        text = self.generate(system=system, messages=forced_messages, temperature=temperature, max_tokens=max_tokens).text
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMParsingError("Gemini response was not valid JSON for the requested structured schema.") from exc
        try:
            return output_schema.model_validate(payload)
        except Exception as exc:
            raise LLMParsingError(f"Gemini returned JSON that did not validate against {output_schema.__name__}.") from exc


class GroqLLMProvider(LLMProvider):
    """Groq adapter (OpenAI-compatible chat-completions API) over httpx, so
    it needs no extra SDK. Structured output uses JSON mode plus the target
    JSON schema in the prompt, then validates against the Pydantic schema -
    an invalid/partial object is never returned (LLMParsingError)."""

    def __init__(
        self,
        model: str,
        api_key: str | None,
        temperature: float,
        max_tokens: int,
        base_url: str = "https://api.groq.com/openai/v1",
        timeout_seconds: int = 30,
        max_retries: int = 2,
    ) -> None:
        if not api_key:
            raise LLMProviderError("LLM_PROVIDER=groq requires GROQ_API_KEY to be configured.")
        self.model_name = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key

    def _post(self, payload: dict) -> dict:
        last_error = "unknown error"
        for attempt in range(self.max_retries + 1):
            try:
                response = httpx.post(
                    self._url,
                    headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
                    json=payload,
                    timeout=self.timeout_seconds,
                )
            except httpx.HTTPError as exc:
                last_error = f"network error ({type(exc).__name__})"
            else:
                if response.status_code == 200:
                    return response.json()
                # Never echo request headers; an API error body is safe and useful.
                last_error = f"{response.status_code} {response.text[:300]}"
                if response.status_code not in (429, 500, 502, 503, 504):
                    break
                retry_after = response.headers.get("retry-after")
                if attempt < self.max_retries:
                    try:
                        delay = min(float(retry_after), 10.0) if retry_after else 1.0 * (attempt + 1)
                    except ValueError:
                        delay = 1.0 * (attempt + 1)
                    time.sleep(delay)
                    continue
                break
            if attempt < self.max_retries:
                time.sleep(1.0 * (attempt + 1))
        raise LLMProviderError(f"Groq API error: {last_error}")

    def _chat(self, system: str, messages: list[dict], temperature, max_tokens, *, json_mode: bool) -> tuple[str, str]:
        chat_messages = [{"role": "system", "content": system}]
        for message in messages:
            body = message.get("content", "")
            if isinstance(body, list):
                body = "\n".join(str(part.get("text", "")) for part in body if isinstance(part, dict))
            chat_messages.append({"role": message.get("role", "user"), "content": body})
        payload: dict = {
            "model": self.model_name,
            "messages": chat_messages,
            "temperature": temperature if temperature is not None else self.temperature,
            "max_tokens": max_tokens or self.max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        data = self._post(payload)
        try:
            choice = data["choices"][0]
            return choice["message"]["content"] or "", choice.get("finish_reason") or "stop"
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError("Groq API returned an unexpected response shape.") from exc

    def generate(
        self,
        *,
        system: str,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        text, stop = self._chat(system, messages, temperature, max_tokens, json_mode=False)
        return LLMResponse(text=text, model=self.model_name, stop_reason=stop)

    def generate_structured(
        self,
        *,
        system: str,
        messages: list[dict],
        output_schema: type[T],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> T:
        schema_hint = json.dumps(output_schema.model_json_schema())
        structured_system = (
            f"{system}\n\nRespond with a single JSON object that conforms to this JSON schema. "
            f"Output JSON only, no markdown.\nJSON schema: {schema_hint}"
        )
        text, _stop = self._chat(structured_system, messages, temperature, max_tokens, json_mode=True)
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMParsingError("Groq response was not valid JSON for the requested structured schema.") from exc
        try:
            return output_schema.model_validate(payload)
        except Exception as exc:
            raise LLMParsingError(f"Groq returned JSON that did not validate against {output_schema.__name__}.") from exc


def _build_provider(provider_name: str, model: str, *, wrapped: bool) -> LLMProvider:
    """One concrete provider. When it will be wrapped by ResilientLLMProvider the
    wrapper owns retries, so the adapter itself does not retry (no nested waits)."""
    settings = get_settings()
    provider_name = provider_name.lower()
    retries = 0 if wrapped else settings.llm_max_retries

    if provider_name == "mock":
        return MockLLMProvider(model_name=model)

    if provider_name == "anthropic":
        return AnthropicLLMProvider(
            model=model, api_key=settings.llm_api_key, temperature=settings.llm_temperature, max_tokens=settings.llm_max_tokens
        )

    if provider_name == "groq":
        return GroqLLMProvider(
            model=model, api_key=settings.groq_api_key, temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens, base_url=settings.groq_base_url,
            timeout_seconds=settings.llm_timeout_seconds, max_retries=retries,
        )

    if provider_name == "gemini":
        return GeminiLLMProvider(
            model=model, api_key=settings.gemini_api_key or settings.llm_api_key, temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens, timeout_seconds=settings.llm_timeout_seconds, max_retries=retries,
        )

    raise LLMProviderError(
        f"LLM provider '{provider_name}' is not implemented. Only 'mock', 'groq', 'gemini', and 'anthropic' are available."
    )


def get_llm_provider() -> LLMProvider:
    """The configured provider. Real providers are wrapped with rate-limit
    orchestration (budget, backoff, optional fail-over); the mock never is."""
    settings = get_settings()
    primary_name = settings.llm_provider.lower()
    if primary_name == "mock":
        return _build_provider("mock", settings.llm_model, wrapped=False)

    from app.services.llm_resilience import ResilientLLMProvider

    fallback = None
    fallback_name = (settings.llm_fallback_provider or "").lower()
    if fallback_name and fallback_name != primary_name:
        fallback_model = settings.llm_fallback_model or settings.llm_model
        fallback = lambda: _build_provider(fallback_name, fallback_model, wrapped=False)  # noqa: E731 - lazy: only built if needed

    return ResilientLLMProvider(
        _build_provider(primary_name, settings.llm_model, wrapped=True),
        fallback=fallback,
        requests_per_minute=settings.llm_requests_per_minute,
        tokens_per_minute=settings.llm_tokens_per_minute,
        max_retries=settings.llm_retry_attempts,
        max_wait_seconds=settings.llm_max_wait_seconds,
        default_max_tokens=settings.llm_max_tokens,
    )
