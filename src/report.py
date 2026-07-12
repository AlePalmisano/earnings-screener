"""
Generate the ranked quarterly report.

Reads the researched candidates (falls back to scored candidates if the research
phase was skipped), ranks them by conviction / checklist score / signal breadth,
attaches portfolio-rule-derived entry/stop/target levels, and writes
output/Q{N}_{YEAR}_report.csv. Also prints the top names to stdout.

    python src/report.py
"""
from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from earnings_calendar import current_season  # noqa: E402
from utils import DATA_DIR, OUTPUT_DIR, ensure_dirs, get_logger, load_config  # noqa: E402

log = get_logger("report")

_CONVICTION_RANK = {"high": 0, "medium": 1, "low": 2}

REPORT_COLUMNS = [
    "rank", "ticker", "exchange", "name", "sector", "market_cap",
    "checklist_score", "setup_type", "conviction", "current_price",
    "52w_high", "pct_from_high", "short_interest", "insider_buy_amount",
    "fwd_pe", "fwd_pe_5yr_avg", "revenue_growth_qoq", "next_earnings_date",
    "thesis", "risks", "suggested_entry", "suggested_stop", "suggested_target",
]


def _load_candidates() -> pd.DataFrame:
    for name in ("candidates_researched.csv", "candidates_scored.csv"):
        path = DATA_DIR / name
        if path.exists():
            df = pd.read_csv(path)
            if not df.empty:
                log.info("using %s (%d rows)", name, len(df))
                return df
    log.error("no scored/researched candidates found; run the pipeline first")
    return pd.DataFrame()


def run() -> pd.DataFrame:
    ensure_dirs()
    port = load_config()["portfolio"]
    df = _load_candidates()
    season = current_season()

    if df.empty:
        out_path = OUTPUT_DIR / f"{season['label']}_report.csv"
        pd.DataFrame(columns=REPORT_COLUMNS).to_csv(out_path, index=False)
        log.warning("empty report written to %s", out_path)
        return pd.DataFrame()

    # Rank: conviction (if present) -> checklist score -> signal breadth -> mcap.
    df["_conv_rank"] = df.get("conviction", pd.Series(index=df.index)).map(
        lambda c: _CONVICTION_RANK.get(str(c).lower(), 3)
    )
    df = df.sort_values(
        ["_conv_rank", "checklist_score", "signal_count", "market_cap"],
        ascending=[True, False, False, False],
    ).reset_index(drop=True)

    stop_mult = 1 + port["stop_loss_pct"] / 100.0     # e.g. 0.85
    target_mult = 1 + port["take_profit_pct"] / 100.0  # e.g. 1.25

    rep = pd.DataFrame()
    rep["rank"] = range(1, len(df) + 1)
    rep["ticker"] = df["ticker"]
    rep["exchange"] = df.get("exchange")
    rep["name"] = df.get("name")
    rep["sector"] = df.get("sector")
    rep["market_cap"] = df.get("market_cap")
    rep["checklist_score"] = df.get("checklist_score")
    rep["setup_type"] = df.get("setup_type")
    rep["conviction"] = df.get("conviction")
    rep["current_price"] = df.get("price")
    rep["52w_high"] = df.get("fifty_two_week_high")
    rep["pct_from_high"] = df.get("pct_from_high")
    rep["short_interest"] = df.get("short_pct_float")
    rep["insider_buy_amount"] = df.get("insider_buy_value")
    rep["fwd_pe"] = df.get("forward_pe")
    rep["fwd_pe_5yr_avg"] = df.get("pe_5yr_avg")
    rep["revenue_growth_qoq"] = df.get("revenue_growth_qoq")
    rep["next_earnings_date"] = df.get("next_earnings_date")
    rep["thesis"] = df.get("thesis")
    rep["risks"] = df.get("risks")

    entry = pd.to_numeric(df.get("price"), errors="coerce")
    rep["suggested_entry"] = entry.round(2)
    rep["suggested_stop"] = (entry * stop_mult).round(2)
    rep["suggested_target"] = (entry * target_mult).round(2)

    rep = rep[REPORT_COLUMNS]
    out_path = OUTPUT_DIR / f"{season['label']}_report.csv"
    rep.to_csv(out_path, index=False)
    log.info("report: %d candidates -> %s", len(rep), out_path)

    _print_top(rep)
    return rep


def _print_top(rep: pd.DataFrame, n: int = 10) -> None:
    try:
        from tabulate import tabulate
    except ImportError:
        log.info("top candidates:\n%s", rep.head(n).to_string(index=False))
        return
    cols = ["rank", "ticker", "name", "conviction", "checklist_score",
            "setup_type", "pct_from_high", "next_earnings_date"]
    cols = [c for c in cols if c in rep.columns]
    print("\n" + "=" * 70)
    print(f"  TOP {min(n, len(rep))} TACTICAL EARNINGS CANDIDATES")
    print("=" * 70)
    print(tabulate(rep[cols].head(n), headers="keys", tablefmt="simple",
                   showindex=False, floatfmt=".1f"))
    print()


if __name__ == "__main__":
    run()
