"""Hand-picked listed Indian peers by Yahoo industry. Free data sources have no peer list for NSE stocks.

This is a fixed choice, not a provider's classification; the research page says so."""

_GROUPS = [
    ("Information Technology Services", "TCS INFY HCLTECH WIPRO TECHM PERSISTENT COFORGE MPHASIS"),
    ("Banks - Regional", "HDFCBANK ICICIBANK SBIN AXISBANK KOTAKBANK INDUSINDBK BANKBARODA PNB IDFCFIRSTB"),
    ("Auto Manufacturers", "MARUTI M&M BAJAJ-AUTO EICHERMOT HEROMOTOCO TVSMOTOR HYUNDAI ASHOKLEY"),
    ("Oil & Gas Refining & Marketing", "RELIANCE IOC BPCL HINDPETRO MRPL"),
    ("Tobacco", "ITC GODFRYPHLP VSTIND HINDUNILVR NESTLEIND"),
    ("Household & Personal Products", "HINDUNILVR DABUR MARICO GODREJCP COLPAL"),
    ("Packaged Foods", "NESTLEIND BRITANNIA TATACONSUM MARICO PATANJALI"),
    ("Engineering & Construction", "LT RVNL NBCC KEC KPIL NCC IRCON"),
    ("Drug Manufacturers - Specialty & Generic", "SUNPHARMA DRREDDY CIPLA DIVISLAB LUPIN AUROPHARMA TORNTPHARM ZYDUSLIFE"),
    ("Telecom Services", "BHARTIARTL IDEA TATACOMM INDUSTOWER"),
    ("Steel", "TATASTEEL JSWSTEEL JINDALSTEL SAIL NMDC"),
    ("Utilities - Regulated Electric", "NTPC POWERGRID TATAPOWER NHPC TORNTPOWER"),
    ("Building Materials", "ULTRACEMCO GRASIM SHREECEM AMBUJACEM ACC DALBHARAT"),
    ("Credit Services", "BAJFINANCE CHOLAFIN SHRIRAMFIN MUTHOOTFIN M&MFIN"),
    ("Insurance - Life", "SBILIFE HDFCLIFE ICICIPRULI LICI"),
]


def peers_of(symbol: str, industry: str | None) -> list[str]:
    base = symbol.upper().rsplit(".", 1)[0]
    wanted = (industry or "").replace("—", " - ")
    for name, members in _GROUPS:
        codes = members.split()
        if wanted == name or (not wanted and base in codes):
            return [f"{c}.NS" for c in codes if c != base]
    return []
