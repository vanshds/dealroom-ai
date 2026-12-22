"""Add five MOCK portfolios to your own account on a running DealRoom backend.

    python scripts/demo_portfolios.py [backend-address]

You type your email and password into your own terminal; they are sent only to that backend. Running it again skips
portfolios that already exist. Standard library only."""

import datetime as dt
import getpass
import json
import os
import sys
import urllib.error
import urllib.request
from http.cookiejar import CookieJar

DEFAULT = "https://dealroom-api-o6yc.onrender.com"
US = ("US", "USD", 100_000, "SPY")
IN = ("IN", "INR", 1_000_000, "^NSEI")
DEMOS = [
    ("Demo: US tech growth", US, {"AAPL": 25, "MSFT": 25, "NVDA": 20, "GOOGL": 15, "AMZN": 15}),
    ("Demo: US dividend and defensive", US, {"JNJ": 20, "PG": 20, "KO": 20, "PEP": 20, "XOM": 20}),
    ("Demo: US all-weather ETFs", US, {"SPY": 40, "TLT": 30, "GLD": 15, "VEA": 15}),
    ("Demo: India large caps", IN, {"RELIANCE.NS": 25, "TCS.NS": 20, "HDFCBANK.NS": 25, "INFY.NS": 15, "ITC.NS": 15}),
    ("Demo: concentrated bet", US, {"TSLA": 60, "NVDA": 30, "AMD": 10}),
]


def main() -> None:
    base = (sys.argv[1] if len(sys.argv) > 1 else DEFAULT).rstrip("/") + "/api/v1"
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(path: str, body: dict | None = None):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body else None, headers={"Content-Type": "application/json"})
        with opener.open(req, timeout=300) as r:
            return json.load(r)

    email = os.environ.get("DEMO_EMAIL") or input("Your DealRoom email: ").strip()
    password = os.environ.get("DEMO_PASSWORD") or getpass.getpass("Password (hidden while you type): ")
    print("Signing in (up to a minute if the server is asleep)...")
    try:
        call("/auth/login", {"email": email, "password": password})
    except urllib.error.HTTPError as exc:
        sys.exit(f"Sign-in failed ({exc.code}). Register on the website first, then check the email and password.")

    existing = {p["name"] for p in call("/portfolio/portfolios")["portfolios"]}
    start = (dt.date.today() - dt.timedelta(days=365)).isoformat()
    for name, (market, currency, value, benchmark), weights in DEMOS:
        if name in existing:
            print(f"- {name}: already there")
            continue
        body = {"name": name, "market": market, "base_currency": currency, "start_date": start, "initial_value": value, "mode": "mock",
                "benchmark_symbol": benchmark, "holdings": [{"symbol": s, "mode": "percent", "value": w} for s, w in weights.items()]}
        try:
            out = call("/portfolio/portfolios", body)
            print(f"- {name}: created" + (f" ({len(out['warnings'])} warning(s))" if out.get("warnings") else ""))
        except urllib.error.HTTPError as exc:
            print(f"- {name}: failed ({exc.code}) {exc.read().decode(errors='replace')[:200]}")


if __name__ == "__main__":
    main()
