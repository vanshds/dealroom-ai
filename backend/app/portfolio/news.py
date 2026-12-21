"""News retrieval + sentiment for Portfolio AI.

Sources are real feeds only (Google News RSS; Finnhub company news for US tickers when a key exists). Every item keeps
source, date and link. Sentiment describes the TEXT (tone of the headline), never a recommendation. The LLM classifies
tone when available; a transparent word-list fallback is used otherwise and recorded per item as `sentiment_method`."""

from __future__ import annotations

import datetime as dt
import email.utils
import json
import logging
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

import httpx
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.portfolio.models import PfNews, PfSecurity, Portfolio

logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 14
MAX_PER_SECURITY = 8
POSITIVE = {"beat", "beats", "surge", "surges", "soar", "soars", "jump", "jumps", "rally", "rallies", "gain", "gains", "record", "upgrade", "upgrades", "raises", "growth", "strong", "profit", "outperform", "approval", "wins", "boost", "buyback", "expands", "rises"}
NEGATIVE = {"miss", "misses", "plunge", "plunges", "fall", "falls", "slump", "slumps", "drop", "drops", "downgrade", "downgrades", "cuts", "lawsuit", "probe", "investigation", "recall", "weak", "loss", "losses", "layoffs", "fraud", "decline", "declines", "warns", "warning", "fine", "penalty", "tumbles", "sinks"}


class _Item(BaseModel):
    index: int
    sentiment: str  # positive | neutral | negative
    score: float


class _Batch(BaseModel):
    items: list[_Item]


def lexicon_sentiment(text: str) -> tuple[str, float]:
    words = re.findall(r"[a-z]+", text.lower())
    pos, neg = sum(w in POSITIVE for w in words), sum(w in NEGATIVE for w in words)
    if pos == neg:
        return "neutral", 0.0
    score = (pos - neg) / max(pos + neg, 1) * min(1.0, (pos + neg) / 3)
    return ("positive" if score > 0 else "negative"), round(score, 2)


def classify(headlines: list[str], llm=None) -> list[tuple[str, float, str]]:
    """Returns (label, score, method) per headline. LLM output is validated; any gap falls back to the lexicon."""
    results: list[tuple[str, float, str] | None] = [None] * len(headlines)
    if llm is not None and headlines:
        try:
            listing = "\n".join(f"{i}: {h}" for i, h in enumerate(headlines))
            batch = llm.generate_structured(
                system=("Classify the tone of each news headline toward the company it concerns as positive, neutral or negative, "
                        "with a score from -1 to 1. Judge only the text. Do not give investment advice. Return every index exactly once."),
                messages=[{"role": "user", "content": listing}], output_schema=_Batch, temperature=0.0, max_tokens=1500)
            for item in batch.items:
                if 0 <= item.index < len(headlines) and item.sentiment in {"positive", "neutral", "negative"} and -1 <= item.score <= 1 and results[item.index] is None:
                    results[item.index] = (item.sentiment, round(item.score, 2), "llm")
        except Exception as exc:  # provider limits must never block news
            logger.info("LLM sentiment unavailable, using lexicon: %s", exc)
    for i, h in enumerate(headlines):
        if results[i] is None:
            label, score = lexicon_sentiment(h)
            results[i] = (label, score, "lexicon")
    return results  # type: ignore[return-value]


# ───────────────────────────── fetchers ─────────────────────────────


_OTHER_TICKER = re.compile(r"\(([A-Z0-9&-]{1,12})[.:]([A-Z]{1,3})\)")
_QUOTE_PAGE = re.compile(r"(?i)stock price, news, quote|quote and history|^[\w .&-]{1,30} share price$")


def is_relevant(symbol: str, headline: str) -> bool:
    """Drop quote-page listings and headlines about a different company that happens to share the ticker letters,
    e.g. "(TCS.TO)" or "(TCS:CA)" when the stock is TCS.NS."""
    if _QUOTE_PAGE.search(headline.strip()):
        return False
    for code, suffix in _OTHER_TICKER.findall(headline):
        if f"{code}.{suffix}".upper() != symbol.upper():
            return False
    return True


def _parse_rss(xml_text: str) -> list[dict]:
    out = []
    root = ET.fromstring(xml_text)
    for item in root.iter("item"):
        title, link, pub = item.findtext("title"), item.findtext("link"), item.findtext("pubDate")
        if not (title and link and pub):
            continue
        try:
            when = email.utils.parsedate_to_datetime(pub)
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        source_el = item.find("source")
        source = (source_el.text if source_el is not None and source_el.text else "Google News").strip()
        headline = title.strip()
        if " - " in headline and headline.rsplit(" - ", 1)[1].strip() == source:
            headline = headline.rsplit(" - ", 1)[0].strip()
        out.append({"headline": headline, "url": link.strip(), "published_at": when, "source": source, "summary": None, "provider": "google_news"})
    return out


def fetch_google_news(security: PfSecurity, client: httpx.Client) -> list[dict]:
    region = ("IN", "en-IN", "IN:en") if security.market == "IN" else ("US", "en-US", "US:en")
    base = security.symbol.split(".")[0]
    query = quote(f'"{security.name}" OR {base} stock when:{LOOKBACK_DAYS}d')
    url = f"https://news.google.com/rss/search?q={query}&hl={region[1]}&gl={region[0]}&ceid={region[2]}"
    resp = client.get(url)
    resp.raise_for_status()
    return [i for i in _parse_rss(resp.text) if is_relevant(security.symbol, i["headline"])]


def fetch_finnhub(security: PfSecurity, client: httpx.Client) -> list[dict]:
    settings = get_settings()
    if not settings.finnhub_api_key or security.market != "US" or security.quote_type == "INDEX":
        return []
    today = dt.date.today()
    resp = client.get(f"{settings.finnhub_base_url}/company-news", params={"symbol": security.symbol, "from": (today - dt.timedelta(days=LOOKBACK_DAYS)).isoformat(), "to": today.isoformat(), "token": settings.finnhub_api_key})
    resp.raise_for_status()
    out = []
    for row in resp.json() or []:
        if not (row.get("headline") and row.get("url") and row.get("datetime")):
            continue
        out.append({"headline": row["headline"].strip(), "url": row["url"], "published_at": dt.datetime.fromtimestamp(row["datetime"], dt.timezone.utc),
                    "source": row.get("source") or "Finnhub", "summary": (row.get("summary") or None), "provider": "finnhub"})
    return out


def refresh_security_news(db: Session, securities, llm=None, client: httpx.Client | None = None, max_age_minutes: int = 60) -> dict:
    """Pull recent news for the given securities; store new items with sentiment. Skips securities refreshed recently."""
    own = client is None
    client = client or httpx.Client(timeout=15, headers={"User-Agent": "Mozilla/5.0 PortfolioAI"}, follow_redirects=True)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=LOOKBACK_DAYS)
    errors: list[dict] = []
    try:
        for security in securities:
            latest = db.scalar(select(PfNews.fetched_at).where(PfNews.security_id == security.id).order_by(PfNews.fetched_at.desc()).limit(1))
            if latest and (dt.datetime.now(dt.timezone.utc) - latest) < dt.timedelta(minutes=max_age_minutes):
                continue
            fetched: list[dict] = []
            for fetcher in (fetch_google_news, fetch_finnhub):
                try:
                    fetched.extend(fetcher(security, client))
                except Exception as exc:
                    errors.append({"symbol": security.symbol, "provider": fetcher.__name__, "reason": str(exc)[:200]})
            known = set(db.scalars(select(PfNews.url).where(PfNews.security_id == security.id)))
            seen_titles: set[str] = set()
            fresh = []
            for item in sorted(fetched, key=lambda i: i["published_at"], reverse=True):
                key = re.sub(r"\W+", "", item["headline"].lower())[:80]
                if item["published_at"] < cutoff or item["url"] in known or key in seen_titles:
                    continue
                seen_titles.add(key)
                fresh.append(item)
                if len(fresh) >= MAX_PER_SECURITY:
                    break
            for item, (label, score, method) in zip(fresh, classify([i["headline"] for i in fresh], llm)):
                db.add(PfNews(security_id=security.id, sentiment=label, sentiment_score=score, sentiment_method=method, **item))
            if not fetched and not any(e["symbol"] == security.symbol for e in errors):
                errors.append({"symbol": security.symbol, "provider": "all", "reason": "no recent articles returned"})
        db.commit()
    finally:
        if own:
            client.close()
    return {"errors": errors}


def refresh_news(db: Session, portfolio: Portfolio, llm=None, client: httpx.Client | None = None, max_age_minutes: int = 60) -> dict:
    """Pull recent news for every holding of a portfolio."""
    return refresh_security_news(db, [h.security for h in portfolio.holdings], llm, client, max_age_minutes)


def recent_news(db: Session, security, days: int = LOOKBACK_DAYS, limit: int = 20) -> list[dict]:
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    rows = db.scalars(select(PfNews).where(PfNews.security_id == security.id, PfNews.published_at >= cutoff).order_by(PfNews.published_at.desc()).limit(limit))
    return [{"headline": n.headline, "source": n.source, "url": n.url, "published_at": n.published_at.isoformat(), "sentiment": n.sentiment, "score": n.sentiment_score, "method": n.sentiment_method, "provider": n.provider}
            for n in rows if is_relevant(security.symbol, n.headline)]


def portfolio_news(db: Session, portfolio: Portfolio, weights: dict[str, float] | None = None) -> dict:
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=LOOKBACK_DAYS)
    per_holding, all_items = [], []
    for holding in portfolio.holdings:
        sec = holding.security
        rows = list(db.scalars(select(PfNews).where(PfNews.security_id == sec.id, PfNews.published_at >= cutoff).order_by(PfNews.published_at.desc()).limit(MAX_PER_SECURITY)))
        items = [{"headline": n.headline, "source": n.source, "url": n.url, "published_at": n.published_at.isoformat(), "sentiment": n.sentiment,
                  "score": n.sentiment_score, "method": n.sentiment_method, "provider": n.provider} for n in rows]
        counts = {k: sum(i["sentiment"] == k for i in items) for k in ("positive", "neutral", "negative")}
        mean = sum(i["score"] for i in items) / len(items) if items else None
        label = None if mean is None else ("positive" if mean > 0.15 else "negative" if mean < -0.15 else "neutral")
        per_holding.append({"symbol": sec.symbol, "name": sec.name, "weight": (weights or {}).get(sec.symbol), "count": len(items), "counts": counts,
                            "mean_score": None if mean is None else round(mean, 3), "sentiment": label, "items": items,
                            "reason": None if items else f"No articles in the last {LOOKBACK_DAYS} days were returned by the news sources."})
        all_items += [{**i, "symbol": sec.symbol} for i in items]
    covered = [h for h in per_holding if h["mean_score"] is not None]
    weight_total = sum((h["weight"] or 0) for h in covered)
    for h in per_holding:  # each holding's share of the weight-adjusted aggregate tone (sums to the portfolio score)
        h["contribution"] = (round(h["mean_score"] * (h["weight"] or 0) / weight_total, 3) if h["mean_score"] is not None and weight_total > 0 else None)
    if covered and weight_total > 0:
        port_score = sum(h["mean_score"] * (h["weight"] or 0) for h in covered) / weight_total
    elif covered:
        port_score = sum(h["mean_score"] for h in covered) / len(covered)
    else:
        port_score = None
    label = None if port_score is None else ("positive" if port_score > 0.15 else "negative" if port_score < -0.15 else "neutral")
    drivers = sorted(covered, key=lambda h: abs(h["mean_score"] * (h["weight"] or 1 / max(len(covered), 1))), reverse=True)[:3]
    explanation = None
    if label:
        parts = []
        for d in drivers:
            share = f", {d['weight']:.0%} of the portfolio" if d["weight"] else ""
            parts.append(f"{d['symbol']} ({d['sentiment']}, {d['count']} articles{share})")
        explanation = f"Portfolio news tone is {label} (weight-adjusted mean {port_score:+.2f}). Largest contributors: {', '.join(parts)}."
    all_items.sort(key=lambda i: i["published_at"], reverse=True)
    return {"portfolio_id": portfolio.id, "lookback_days": LOOKBACK_DAYS, "portfolio_sentiment": label, "portfolio_score": None if port_score is None else round(port_score, 3),
            "coverage": f"{len(covered)} of {len(per_holding)} holdings have recent articles", "explanation": explanation, "holdings": per_holding, "latest": all_items[:15],
            "disclaimer": "Sentiment reflects the tone of published headlines, not the merit of the company, and is not a recommendation to buy, sell or hold."}
