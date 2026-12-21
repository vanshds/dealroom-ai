"""Rate-limit orchestration for LLM providers.

`ResilientLLMProvider` wraps any `LLMProvider` and adds, for every AI feature
at once:

- a sliding-window request budget (RPM) and token budget (TPM): a call waits
  until it fits instead of provoking a 429;
- one call at a time per provider (a lock): the multi-step investigator never
  fires concurrent requests into a shared token budget;
- retry with exponential backoff on provider errors, honouring the provider's
  own "try again in 6.5s" / Retry-After hint;
- fail-over: a hint longer than the wait cap (e.g. a daily-quota "retry in 6h")
  is not waited out - the call moves to the optional fallback provider, as does
  a call that still fails after its retries. If both fail, the primary error is
  raised with the fallback's error appended, so nothing is silently swallowed.

Parsing errors (`LLMParsingError`) are never retried or failed over: the model
answered, the answer was just invalid, and the caller handles that case.
Nothing here logs prompts or credentials.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable

from app.core.exceptions import LLMParsingError, LLMProviderError
from app.services.llm_provider import LLMProvider, T

logger = logging.getLogger(__name__)

_HINT = re.compile(r"(?:try again|retry) in (?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?", re.I)


def parse_retry_hint_seconds(message: str) -> float | None:
    """Seconds the provider asked us to wait ('Please try again in 6.5s',
    'retry in 1m30s', 'Please retry in 6h36m...'), or None if there is no hint."""
    match = _HINT.search(message)
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds, millis = (float(g) if g else 0.0 for g in match.groups())
    return hours * 3600 + minutes * 60 + seconds + millis / 1000


def estimate_tokens(system: str, messages: list[dict], max_tokens: int) -> int:
    """Conservative request estimate: ~4 characters per prompt token plus the
    response allowance. Over-estimating only makes us wait slightly longer."""
    chars = len(system) + sum(len(str(m.get("content", ""))) for m in messages)
    return chars // 4 + max_tokens


class _SlidingWindow:
    """Tokens/requests spent in the last `window` seconds."""

    def __init__(self, clock: Callable[[], float], window: float = 60.0) -> None:
        self._clock = clock
        self._window = window
        self._events: deque[tuple[float, int]] = deque()

    def _trim(self) -> None:
        cutoff = self._clock() - self._window
        while self._events and self._events[0][0] <= cutoff:
            self._events.popleft()

    def used(self) -> int:
        self._trim()
        return sum(amount for _, amount in self._events)

    def add(self, amount: int) -> None:
        self._events.append((self._clock(), amount))

    def seconds_until_room(self, needed: int, limit: int) -> float:
        """0 if `needed` fits now; else how long until enough old events expire."""
        self._trim()
        if needed > limit:
            return 0.0  # a single request larger than the limit can never fit; let the provider decide
        total = sum(amount for _, amount in self._events)
        if total + needed <= limit:
            return 0.0
        freed = 0
        for stamp, amount in self._events:
            freed += amount
            if total - freed + needed <= limit:
                return max(stamp + self._window - self._clock(), 0.0)
        return self._window


class ResilientLLMProvider(LLMProvider):
    def __init__(
        self,
        primary: LLMProvider,
        *,
        fallback: Callable[[], LLMProvider] | LLMProvider | None = None,
        requests_per_minute: int = 0,
        tokens_per_minute: int = 0,
        max_retries: int = 3,
        max_wait_seconds: float = 45.0,
        base_backoff_seconds: float = 2.0,
        default_max_tokens: int = 4096,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._primary = primary
        self._fallback_source = fallback
        self._fallback: LLMProvider | None = fallback if isinstance(fallback, LLMProvider) else None
        self._rpm = requests_per_minute
        self._tpm = tokens_per_minute
        self._max_retries = max_retries
        self._max_wait = max_wait_seconds
        self._base_backoff = base_backoff_seconds
        self._default_max_tokens = default_max_tokens
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._requests = _SlidingWindow(clock)
        self._tokens = _SlidingWindow(clock)
        self.model_name = primary.model_name
        self.stats = {"calls": 0, "retries": 0, "waited_seconds": 0.0, "fallbacks": 0}

    # -- budget -----------------------------------------------------------------
    def _wait_for_budget(self, estimated: int) -> None:
        waited = 0.0
        while True:
            need = 0.0
            if self._rpm:
                need = max(need, self._requests.seconds_until_room(1, self._rpm))
            if self._tpm:
                need = max(need, self._tokens.seconds_until_room(estimated, self._tpm))
            if need <= 0:
                return
            if waited + need > self._max_wait:
                raise LLMProviderError(
                    f"LLM request budget exhausted: would need to wait {waited + need:.0f}s "
                    f"(cap {self._max_wait:.0f}s) for the per-minute limit."
                )
            self._sleep(need)
            waited += need
            self.stats["waited_seconds"] += need

    def _record(self, estimated: int) -> None:
        self._requests.add(1)
        self._tokens.add(estimated)

    # -- fallback ------------------------------------------------------------------
    def _get_fallback(self) -> LLMProvider | None:
        if self._fallback is None and callable(self._fallback_source):
            try:
                self._fallback = self._fallback_source()
            except Exception as exc:  # noqa: BLE001 - unconfigured fallback just means "no fallback"
                logger.warning("fallback LLM provider unavailable (%s)", type(exc).__name__)
                self._fallback_source = None
        return self._fallback

    # -- core ---------------------------------------------------------------------------
    def _call(self, invoke: Callable[[LLMProvider], object], system: str, messages: list[dict], max_tokens: int | None):
        estimated = estimate_tokens(system, messages, max_tokens or self._default_max_tokens)
        with self._lock:  # one request at a time per provider
            primary_error: LLMProviderError | None = None
            for attempt in range(self._max_retries + 1):
                self._wait_for_budget(estimated)
                self._record(estimated)
                self.stats["calls"] += 1
                try:
                    return invoke(self._primary)
                except LLMParsingError:
                    raise
                except LLMProviderError as exc:
                    primary_error = exc
                    hint = parse_retry_hint_seconds(str(exc))
                    if hint is not None and hint > self._max_wait:
                        break  # e.g. daily quota: waiting is pointless, fail over now
                    if attempt >= self._max_retries:
                        break
                    delay = hint if hint is not None else self._base_backoff * (2**attempt)
                    delay = min(delay + 0.25, self._max_wait)
                    self.stats["retries"] += 1
                    self.stats["waited_seconds"] += delay
                    self._sleep(delay)

            fallback = self._get_fallback()
            if fallback is None:
                raise primary_error  # type: ignore[misc]
            self.stats["fallbacks"] += 1
            try:
                return invoke(fallback)
            except LLMParsingError:
                raise
            except LLMProviderError as exc:
                raise LLMProviderError(f"{primary_error} | fallback provider also failed: {exc}") from exc

    def generate(self, *, system, messages, temperature=None, max_tokens=None):
        return self._call(
            lambda p: p.generate(system=system, messages=messages, temperature=temperature, max_tokens=max_tokens),
            system, messages, max_tokens,
        )

    def generate_structured(self, *, system, messages, output_schema: type[T], temperature=None, max_tokens=None) -> T:
        return self._call(
            lambda p: p.generate_structured(
                system=system, messages=messages, output_schema=output_schema, temperature=temperature, max_tokens=max_tokens
            ),
            system, messages, max_tokens,
        )
