"""
Signal E - Valuation Extreme.

Forward P/E below 0.6x its own 5-year average (>=40% discount) while revenue is
still growing >5% YoY -- a cheap-but-not-broken setup. The 5-year average P/E is
a price-based proxy (see _features.py); pe_discount_pct captures the gap.

    python src/screeners/valuation_extreme.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _features import load_features  # noqa: E402
from _signal_io import write_signal  # noqa: E402
from utils import get_logger, load_config  # noqa: E402

log = get_logger("signal.valuation_extreme")


def run():
    cfg = load_config()["signals"]["valuation_extreme"]
    df = load_features()
    if df.empty:
        return write_signal(df, "valuation_extreme", [])

    # forward_pe < max_ratio * pe_5yr_avg  <=>  discount >= (1-max_ratio)*100
    min_discount = (1 - cfg["max_pe_ratio_vs_avg"]) * 100.0

    hits = df[
        (df["forward_pe"].fillna(-1) > 0)          # positive forward earnings
        & (df["pe_5yr_avg"].fillna(0) > 0)
        & (df["pe_discount_pct"].fillna(-999) >= min_discount)
        & (df["revenue_growth"].fillna(-999) >= cfg["min_revenue_growth"])
    ].copy()

    hits = hits.sort_values("pe_discount_pct", ascending=False)
    return write_signal(
        hits, "valuation_extreme",
        ["forward_pe", "pe_5yr_avg", "pe_discount_pct", "revenue_growth",
         "next_earnings_date", "market_cap"],
    )


if __name__ == "__main__":
    run()
