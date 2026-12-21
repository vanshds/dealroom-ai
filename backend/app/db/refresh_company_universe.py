"""Refresh the checked-in public company metadata snapshot."""

import csv
import io
import json
import re
import urllib.request
from pathlib import Path

S_AND_P_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/master/data/constituents.csv"
SEC_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SOURCE_NAME = "sp500-sec-cik"
OUTPUT_PATH = Path(__file__).resolve().parents[3] / "data" / "reference" / "companies.csv"
SEC_TICKER_OVERRIDES = {
    # SEC currently maps XOM to the newer holdings entity; the universe uses
    # the long-standing operating issuer and its historical filings.
    "XOM": ("34088", "Exxon Mobil Corporation", "NYSE"),
}
COUNTRY_CODES = {
    "Ireland": "IE",
    "Netherlands": "NL",
    "United Kingdom": "GB",
    "Bermuda": "BM",
    "Switzerland": "CH",
    "Canada": "CA",
}


def _fetch(url: str, *, user_agent: str | None = None) -> bytes:
    headers = {"User-Agent": user_agent} if user_agent else {}
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def _country_for_location(location: str) -> str | None:
    location = location.strip()
    if not location or location.lower() == "none":
        return None
    for country, code in COUNTRY_CODES.items():
        if location.endswith(country):
            return code
    return "US"


def refresh_snapshot() -> int:
    constituents = list(
        csv.DictReader(io.StringIO(_fetch(S_AND_P_URL).decode("utf-8-sig")))
    )
    sec_payload = json.loads(
        _fetch(SEC_URL, user_agent="DealRoom-AI company metadata refresh contact@example.com").decode("utf-8")
    )
    sec_by_ticker: dict[str, tuple[str, str, str | None]] = {}
    for cik, name, ticker, exchange in sec_payload["data"]:
        if ticker:
            sec_by_ticker.setdefault(ticker.upper(), (str(cik), name, exchange))
    sec_by_ticker.update(SEC_TICKER_OVERRIDES)

    records: dict[str, dict[str, str | bool | None]] = {}
    for row in constituents:
        ticker = row["Symbol"].strip().upper().replace(".", "-")
        match = sec_by_ticker.get(ticker)
        if match is None:
            raise ValueError(f"SEC ticker join failed for {row['Symbol']}")
        cik, sec_name, exchange = match
        country = _country_for_location(row["Headquarters Location"])
        if country is None:
            continue
        records.setdefault(
            cik,
            {
                "source": SOURCE_NAME,
                "source_company_id": cik,
                "legal_name": re.sub(r"\s+\(Class [A-Z]\)$", "", sec_name).strip(),
                "ticker": ticker,
                "exchange": (exchange or "").upper() or None,
                "country": country,
                "sector": row["GICS Sector"].strip(),
                "industry": row["GICS Sub-Industry"].strip(),
                "website": None,
                "currency": "USD",
                "is_public": True,
            },
        )

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "source",
        "source_company_id",
        "legal_name",
        "ticker",
        "exchange",
        "country",
        "sector",
        "industry",
        "website",
        "currency",
        "is_public",
    ]
    with OUTPUT_PATH.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records[cik] for cik in sorted(records, key=int))
    return len(records)


if __name__ == "__main__":
    print(f"Wrote {refresh_snapshot()} records to {OUTPUT_PATH}")
