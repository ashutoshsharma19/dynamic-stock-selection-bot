import csv
import os
from pathlib import Path
from typing import List

import requests
from dotenv import load_dotenv

load_dotenv()

MASTER_UNIVERSE_FILE = os.getenv("MASTER_UNIVERSE_FILE", "master_universe.txt")

# Default source: official NSE Nifty 200 constituent CSV
DEFAULT_SOURCE_URL = os.getenv(
    "MASTER_UNIVERSE_SOURCE_URL",
    "https://nsearchives.nseindia.com/content/indices/ind_nifty200list.csv"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "text/csv,application/octet-stream,*/*",
    "Referer": "https://www.nseindia.com/",
}


def normalize_symbol(symbol: str) -> str:
    symbol = symbol.strip().upper()
    if not symbol:
        return ""
    if not symbol.endswith(".NS"):
        symbol += ".NS"
    return symbol


def parse_symbols_from_csv(text: str) -> List[str]:
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        raise ValueError("CSV was empty or unreadable.")

    candidate_columns = ["Symbol", "SYMBOL", "symbol"]
    symbol_col = None

    for col in candidate_columns:
        if col in rows[0]:
            symbol_col = col
            break

    if symbol_col is None:
        raise ValueError(f"Could not find symbol column. Columns found: {list(rows[0].keys())}")

    symbols: List[str] = []
    for row in rows:
        sym = normalize_symbol(row.get(symbol_col, ""))
        if sym:
            symbols.append(sym)

    # Deduplicate while preserving order
    seen = set()
    unique_symbols: List[str] = []
    for sym in symbols:
        if sym not in seen:
            seen.add(sym)
            unique_symbols.append(sym)

    return unique_symbols


def download_master_universe(source_url: str) -> List[str]:
    response = requests.get(source_url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    return parse_symbols_from_csv(response.text)


def write_master_universe(symbols: List[str], output_file: str) -> None:
    out = Path(output_file)
    out.write_text("\n".join(symbols) + "\n", encoding="utf-8")


def refresh_master_universe() -> List[str]:
    symbols = download_master_universe(DEFAULT_SOURCE_URL)
    if not symbols:
        raise ValueError("No symbols were downloaded.")

    write_master_universe(symbols, MASTER_UNIVERSE_FILE)
    return symbols


def main() -> None:
    symbols = refresh_master_universe()
    print(f"Updated {MASTER_UNIVERSE_FILE} with {len(symbols)} symbols.")


if __name__ == "__main__":
    main()