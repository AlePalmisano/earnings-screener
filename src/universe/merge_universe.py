"""
Merge per-market universe CSVs into a single combined universe.

Reads whichever universe_<market>.csv files exist in data/universe/ (so it works
even if some markets are disabled or failed) and writes data/universe/universe.csv.

    python src/universe/merge_universe.py
"""
from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import UNIVERSE_DIR, ensure_dirs, get_logger, load_config  # noqa: E402

log = get_logger("universe.merge")

MARKET_FILES = {
    "US": "universe_us.csv",
    "Europe": "universe_europe.csv",
    "Korea": "universe_korea.csv",
    "Taiwan": "universe_taiwan.csv",
}


def merge_universe() -> pd.DataFrame:
    ensure_dirs()
    cfg = load_config()
    frames = []
    for market, fname in MARKET_FILES.items():
        if not cfg["markets"].get(market, {}).get("enabled", False):
            log.info("%s disabled in config, skipping", market)
            continue
        path = UNIVERSE_DIR / fname
        if not path.exists():
            log.warning("%s missing (run its builder first), skipping", path.name)
            continue
        df = pd.read_csv(path)
        log.info("  %-8s %5d stocks", market, len(df))
        frames.append(df)

    if not frames:
        log.error("no universe files found; run the builders first")
        merged = pd.DataFrame()
    else:
        merged = pd.concat(frames, ignore_index=True)
        merged = merged.drop_duplicates(subset=["ticker"]).reset_index(drop=True)

    out = UNIVERSE_DIR / "universe.csv"
    merged.to_csv(out, index=False)
    log.info("merged universe: %d stocks -> %s", len(merged), out)
    return merged


if __name__ == "__main__":
    merge_universe()
