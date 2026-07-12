"""
Build the Taiwan (MSCI Taiwan / TAIEX large-cap focus) universe.

Seeds with curated large-cap TWSE names (.TW) plus config key_tickers and any
tickers in data/universe/seeds/taiwan.csv, then enriches/filters via yfinance.

    python src/universe/build_universe_taiwan.py
Output: data/universe/universe_taiwan.csv
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _enrich import enrich_and_filter, load_seed_tickers, write_universe  # noqa: E402
from utils import get_logger, load_config  # noqa: E402

log = get_logger("universe.taiwan")

# Curated large-cap TWSE members. Extend via data/universe/seeds/taiwan.csv.
DEFAULT_TICKERS = [
    "2330.TW",  # TSMC
    "2317.TW",  # Hon Hai (Foxconn)
    "2454.TW",  # MediaTek
    "2308.TW",  # Delta Electronics
    "2881.TW",  # Fubon Financial
    "2882.TW",  # Cathay Financial
    "2303.TW",  # United Microelectronics
    "3711.TW",  # ASE Technology
    "2412.TW",  # Chunghwa Telecom
    "2891.TW",  # CTBC Financial
    "2886.TW",  # Mega Financial
    "1301.TW",  # Formosa Plastics
    "1303.TW",  # Nan Ya Plastics
    "2002.TW",  # China Steel
    "2884.TW",  # E.SUN Financial
    "3008.TW",  # Largan Precision
    "2892.TW",  # First Financial
    "2880.TW",  # Hua Nan Financial
    "2357.TW",  # Asustek
    "2382.TW",  # Quanta Computer
    "2395.TW",  # Advantech
    "3045.TW",  # Taiwan Mobile
    "2207.TW",  # Hotai Motor
    "1216.TW",  # Uni-President
    "2379.TW",  # Realtek
    "3034.TW",  # Novatek
    "6505.TW",  # Formosa Petrochemical
    "2409.TW",  # AU Optronics
    "2603.TW",  # Evergreen Marine
    "3661.TW",  # AlchipTechnologies
]


def build_taiwan_universe():
    cfg = load_config()
    mkt = cfg["markets"]["Taiwan"]
    tickers = load_seed_tickers("taiwan", DEFAULT_TICKERS, mkt.get("key_tickers", []))
    df = enrich_and_filter(
        tickers,
        market="Taiwan",
        min_market_cap=mkt["min_market_cap"],
        min_avg_volume=mkt["min_avg_volume"],
        min_price=mkt.get("min_price", 0) or 0,
    )
    write_universe(df, "taiwan")
    return df


if __name__ == "__main__":
    build_taiwan_universe()
