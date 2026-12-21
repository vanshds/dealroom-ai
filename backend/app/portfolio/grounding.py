"""Grounding guard shared by every AI explanation in Portfolio AI: text is accepted only if every figure in it
already appears (rounded or scaled) in the deterministic facts it was written from."""

from __future__ import annotations

import json
import re
from decimal import Decimal

_FIGURE = re.compile(r"-?\d[\d,]*(?:\.\d+)?%?")


def figures_in(text: str) -> set[str]:
    out = set()
    for token in _FIGURE.findall(text):
        plain = token.rstrip("%").replace(",", "")
        try:
            value = Decimal(plain)
        except Exception:  # noqa: BLE001
            continue
        if token.endswith("%") or "." in plain or abs(value) >= 100:
            out.add(str(abs(value).normalize()))
    return out


def allowed_figures(facts) -> set[str]:
    allowed: set[str] = set()
    for token in re.findall(r"-?\d+(?:\.\d+)?", json.dumps(facts, default=str)):
        try:
            value = Decimal(token)
        except Exception:  # noqa: BLE001
            continue
        # also the Indian units (crore = 10 million, lakh = 100 thousand, lakh crore = 1 trillion) the report shows money in
        for candidate in (value, value * 100, value / 1000, value / 1_000_000, value / 10_000_000, value / 100_000, value / 1_000_000_000_000):
            for places in range(0, 5):
                allowed.add(str(abs(candidate.quantize(Decimal(1).scaleb(-places))).normalize()))
    return allowed


def ungrounded_figures(text: str, facts) -> set[str]:
    return figures_in(text) - allowed_figures(facts)


def explain_with_llm(llm, system: str, facts, question: str, max_tokens: int = 1800) -> dict:
    """Ask the LLM to explain `facts`. Returns {state, text, model, note}. The LLM never supplies numbers: any
    output containing a figure that is not in the facts is rejected (state PARTIAL) and nothing from it is shown."""
    if llm is None:
        return {"state": "NO_PROVIDER", "text": None, "note": "No AI provider is configured."}
    try:
        response = llm.generate(system=system, messages=[{"role": "user", "content": f"FACTS:\n{json.dumps(facts, default=str)}\n\nQUESTION: {question}"}],
                                temperature=0.2, max_tokens=max_tokens)
        text = (response.text or "").replace("**", "").replace("__", "").strip()
        if not text:
            raise ValueError("empty response")
        extra = ungrounded_figures(text, facts)
        if extra:
            return {"state": "PARTIAL", "text": None, "note": "The AI explanation was discarded because it contained figures that are not in the computed results."}
        return {"state": "COMPLETED", "text": text, "model": getattr(response, "model", None), "note": None}
    except Exception as exc:  # noqa: BLE001
        return {"state": "PROVIDER_ERROR", "text": None, "note": f"AI explanation unavailable ({type(exc).__name__}); showing the computed analysis."}
