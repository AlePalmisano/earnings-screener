"""
Build the Korean (KOSPI 200 focus) universe.

Seeds with curated large-cap KOSPI names (.KS) plus config key_tickers and any
tickers in data/universe/seeds/korea.csv, then enriches/filters via yfinance.

    python src/universe/build_universe_korea.py
Output: data/universe/universe_korea.csv
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _enrich import enrich_and_filter, load_seed_tickers, write_universe  # noqa: E402
from utils import get_logger, load_config  # noqa: E402

log = get_logger("universe.korea")

# Curated large-cap KOSPI members. Extend via data/universe/seeds/korea.csv.
DEFAULT_TICKERS = [
    "005930.KS",  # Samsung Electronics
    "000660.KS",  # SK Hynix
    "373220.KS",  # LG Energy Solution
    "207940.KS",  # Samsung Biologics
    "005380.KS",  # Hyundai Motor
    "005490.KS",  # POSCO Holdings
    "000270.KS",  # Kia
    "006400.KS",  # Samsung SDI
    "035420.KS",  # NAVER
    "035720.KS",  # Kakao
    "068270.KS",  # Celltrion
    "051910.KS",  # LG Chem
    "005935.KS",  # Samsung Electronics (pref)
    "012330.KS",  # Hyundai Mobis
    "028260.KS",  # Samsung C&T
    "105560.KS",  # KB Financial
    "055550.KS",  # Shinhan Financial
    "086790.KS",  # Hana Financial
    "066570.KS",  # LG Electronics
    "003670.KS",  # POSCO Future M
    "096770.KS",  # SK Innovation
    "017670.KS",  # SK Telecom
    "015760.KS",  # KEPCO
    "034730.KS",  # SK Inc
    "090430.KS",  # Amorepacific
    "032830.KS",  # Samsung Life
    "018260.KS",  # Samsung SDS
    "009150.KS",  # Samsung Electro-Mechanics
    "011200.KS",  # HMM
    "010130.KS",  # Korea Zinc
]


def build_korea_universe():
    cfg = load_config()
    mkt = cfg["markets"]["Korea"]
    tickers = load_seed_tickers("korea", DEFAULT_TICKERS, mkt.get("key_tickers", []))
    df = enrich_and_filter(
        tickers,
        market="Korea",
        min_market_cap=mkt["min_market_cap"],
        min_avg_volume=mkt["min_avg_volume"],
        min_price=mkt["min_price"],
    )
    write_universe(df, "korea")
    return df


if __name__ == "__main__":
    build_korea_universe()
