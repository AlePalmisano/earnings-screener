"""
Signal A - Price Dislocation.

Stock down >=25% from its 52-week high while forward revenue is flat/growing.
Reads the shared feature cache (building it if needed) and writes hits to
data/signals/price_dislocation.csv.

    python src/screeners/price_dislocation.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _features import load_features  # noqa: E402
from _signal_io import write_signal  # noqa: E402
from utils import get_logger, load_config  # noqa: E402

log = get_logger("signal.price_dislocation")


def run():
    cfg = load_config()["signals"]["price_dislocation"]
    df = load_features()
    if df.empty:
        return write_signal(df, "price_dislocation", [])

    hits = df[df["pct_from_high"] >= cfg["min_pct_from_high"]].copy()
    if cfg.get("require_positive_revenue", True):
        # Flat or growing: revenue_growth >= 0. Keep rows where unknown too?
        # We require known and non-negative to avoid false positives.
        hits = hits[hits["revenue_growth"].fillna(-1) >= 0]

    hits = hits.sort_values("pct_from_high", ascending=False)
    return write_signal(
        hits, "price_dislocation",
        ["pct_from_high", "price", "fifty_two_week_high", "revenue_growth",
         "market_cap", "next_earnings_date"],
    )


if __name__ == "__main__":
    run()
