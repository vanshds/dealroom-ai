"""Fincrux company financials, used only when the user asks: the free plan allows very few requests a day.

Answers are kept on disk for a week so the same stock is not paid for twice. Every attempt is counted, even a failed one,
so the daily allowance is never overrun from here."""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading
from pathlib import Path
from urllib.parse import quote

import httpx

from app.core.config import get_settings
from app.portfolio import service

DAILY_LIMIT = 5
KEEP_DAYS = 7
URL = "https://api.fincrux.org/api/financials/{symbol}"
FILE = Path(__file__).resolve().parents[2] / ".cache" / "fincrux.json"
_lock = threading.Lock()
logging.getLogger("httpx").setLevel(logging.WARNING)  # the key travels in the query string; do not log request URLs


def _load() -> dict:
    try:
        state = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    today = dt.date.today().isoformat()
    if state.get("day") != today:
        state["day"], state["used"] = today, 0
    state.setdefault("data", {})
    return state


def _save(state: dict) -> None:
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(json.dumps(state), encoding="utf-8")


def _saved(state: dict, symbol: str) -> dict | None:
    hit = state["data"].get(symbol)
    if hit and (dt.date.today() - dt.date.fromisoformat(hit["on"])).days < KEEP_DAYS:
        return hit
    return None


def _check(symbol: str) -> str:
    symbol = symbol.upper()
    if not symbol.endswith((".NS", ".BO")):
        raise service.PortfolioValidationError("Fincrux covers Indian stocks only.")
    return symbol


def _view(state: dict, symbol: str) -> dict:
    return {"configured": bool(get_settings().fincrux_api_key), "limit": DAILY_LIMIT, "left": max(0, DAILY_LIMIT - state["used"]), "result": _saved(state, symbol)}


def status(symbol: str) -> dict:
    """Never calls Fincrux."""
    return _view(_load(), _check(symbol))


def fetch(symbol: str) -> dict:
    symbol = _check(symbol)
    key = (get_settings().fincrux_api_key or "").strip()
    if not key:
        raise service.PortfolioValidationError("Add FINCRUX_API_KEY to backend/.env and restart the API.")
    with _lock:
        state = _load()
        if _saved(state, symbol):
            return _view(state, symbol)
        if state["used"] >= DAILY_LIMIT:
            raise service.PortfolioValidationError("Today's Fincrux requests are used up. Try again tomorrow.")
        state["used"] += 1
        _save(state)
        try:
            response = httpx.get(URL.format(symbol=quote(symbol.rsplit(".", 1)[0], safe="")), params={"api_key": key, "statement_type": "consolidated"}, timeout=40)
            status_code = response.status_code
            body = response.json() if status_code == 200 else None
        except (httpx.HTTPError, ValueError) as exc:
            # The exception text can contain the URL with the key, so only its type is reported.
            raise service.PortfolioValidationError(f"Fincrux could not be reached ({type(exc).__name__}).") from None
        if not body or str(body.get("success")).lower() != "true" or not isinstance(body.get("data"), dict):
            why = {401: "the API key was rejected", 403: "the API key was rejected", 404: "no data for this company", 429: "the daily limit is reached"}.get(status_code, f"error {status_code}")
            raise service.PortfolioValidationError(f"Fincrux did not return data: {why}.")
        state["data"][symbol] = {"on": dt.date.today().isoformat(), "data": body["data"]}
        _save(state)
        return _view(state, symbol)
