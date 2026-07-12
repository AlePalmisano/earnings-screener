"""
Signal B - Sentiment Dislocation (Short Interest).

Short interest >8% of float, days-to-cover >3, and earnings within 45 days.
For US names short data comes from yfinance (shortPercentOfFloat / shortRatio,
sourced from exchange settlement data). For non-US markets yfinance short data
is sparse; regulatory sources (FCA/BaFin/KRX/TWSE) would be needed for full
coverage -- rows without short data are simply not flagged.

    python src/screeners/short_interest.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _features import load_features  # noqa: E402
from _signal_io import write_signal  # noqa: E402
from utils import get_logger, load_config  # noqa: E402

log = get_logger("signal.short_interest")


def run():
    cfg = load_config()["signals"]["short_interest"]
    df = load_features()
    if df.empty:
        return write_signal(df, "short_interest", [])

    hits = df[
        (df["short_pct_float"].fillna(0) > cfg["min_short_pct"])
        & (df["days_to_cover"].fillna(0) > cfg["min_days_to_cover"])
    ].copy()

    # Earnings within the configured window (and still upcoming).
    max_days = cfg["max_days_to_earnings"]
    d2e = hits["days_to_earnings"]
    hits = hits[(d2e.notna()) & (d2e >= 0) & (d2e <= max_days)]

    hits = hits.sort_values("short_pct_float", ascending=False)
    return write_signal(
        hits, "short_interest",
        ["short_pct_float", "days_to_cover", "shares_short",
         "days_to_earnings", "next_earnings_date", "market_cap"],
    )


if __name__ == "__main__":
    run()
