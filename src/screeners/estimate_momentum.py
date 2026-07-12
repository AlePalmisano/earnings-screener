"""
Signal D - Estimate Momentum.

EPS estimates revised up in last 30 days, price flat/down over the same window,
and a track record of beating (>=3 of last 4 quarters). A coiled-spring setup.

    python src/screeners/estimate_momentum.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _features import load_features  # noqa: E402
from _signal_io import write_signal  # noqa: E402
from utils import get_logger, load_config  # noqa: E402

log = get_logger("signal.estimate_momentum")


def run():
    cfg = load_config()["signals"]["estimate_momentum"]
    df = load_features()
    if df.empty:
        return write_signal(df, "estimate_momentum", [])

    hits = df[df["estimate_revised_up"] == True].copy()  # noqa: E712

    if cfg.get("require_price_flat_or_down", True):
        hits = hits[hits["price_change_30d"].fillna(999) <= 0]

    hits = hits[hits["beats_last_4"].fillna(0) >= cfg["min_beat_history"]]

    hits = hits.sort_values("eps_up_30d", ascending=False)
    return write_signal(
        hits, "estimate_momentum",
        ["eps_up_30d", "eps_down_30d", "beats_last_4", "price_change_30d",
         "next_earnings_date", "market_cap"],
    )


if __name__ == "__main__":
    run()
