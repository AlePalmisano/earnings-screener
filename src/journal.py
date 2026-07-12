"""
Trade journal management.

    python src/journal.py add TICKER ENTRY_PRICE SHARES "thesis" [--setup TYPE] [--stop P] [--target P] [--earnings YYYY-MM-DD]
    python src/journal.py update TICKER EXIT_PRICE
    python src/journal.py review

Stores trades in journal/trades.csv (path from config). Enforces the portfolio
constraints from config.yaml at entry time (position size, max simultaneous,
max tactical exposure) and warns rather than silently accepting a bad trade.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils import ROOT, ensure_dirs, get_logger, load_config  # noqa: E402

log = get_logger("journal")

COLUMNS = [
    "ticker", "entry_date", "entry_price", "shares", "position_size",
    "pct_of_portfolio", "setup_type", "checklist_score", "thesis",
    "invalidation", "earnings_date", "target_price", "stop_price",
    "exit_date", "exit_price", "pnl_dollars", "pnl_pct", "hold_days", "postmortem",
]


def _journal_path():
    cfg = load_config()
    return ROOT / cfg["output"]["journal_file"]


def _load() -> pd.DataFrame:
    path = _journal_path()
    if path.exists() and path.stat().st_size > 0:
        df = pd.read_csv(path)
        for c in COLUMNS:
            if c not in df.columns:
                df[c] = pd.NA
        # Use object dtype so mixed text/number cells (e.g. writing an exit_date
        # into a previously all-NA column) don't trip pandas dtype warnings.
        return df[COLUMNS].astype(object)
    return pd.DataFrame(columns=COLUMNS, dtype=object)


def _save(df: pd.DataFrame) -> None:
    ensure_dirs()
    path = _journal_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)


def add(args) -> None:
    cfg = load_config()["portfolio"]
    df = _load()

    position_size = args.entry_price * args.shares
    pct = position_size / cfg["total_value"] * 100.0

    # Constraint checks (warn, don't block — the user decides).
    open_trades = df[df["exit_date"].isna()]
    if len(open_trades) >= cfg["max_simultaneous"]:
        log.warning("already %d open positions (max %d)",
                    len(open_trades), cfg["max_simultaneous"])
    if position_size > cfg["max_position_size"]:
        log.warning("position $%.0f exceeds max $%.0f",
                    position_size, cfg["max_position_size"])
    if position_size < cfg["min_position_size"]:
        log.warning("position $%.0f below min $%.0f",
                    position_size, cfg["min_position_size"])
    open_exposure = open_trades["position_size"].fillna(0).sum() + position_size
    max_exposure = cfg["total_value"] * cfg["max_tactical_pct"] / 100.0
    if open_exposure > max_exposure:
        log.warning("total tactical exposure $%.0f would exceed cap $%.0f",
                    open_exposure, max_exposure)

    stop = args.stop if args.stop else round(
        args.entry_price * (1 + cfg["stop_loss_pct"] / 100.0), 2)
    target = args.target if args.target else round(
        args.entry_price * (1 + cfg["take_profit_pct"] / 100.0), 2)

    row = {
        "ticker": args.ticker.upper(),
        "entry_date": date.today().isoformat(),
        "entry_price": args.entry_price,
        "shares": args.shares,
        "position_size": round(position_size, 2),
        "pct_of_portfolio": round(pct, 2),
        "setup_type": args.setup,
        "checklist_score": args.score,
        "thesis": args.thesis,
        "invalidation": args.invalidation,
        "earnings_date": args.earnings,
        "target_price": target,
        "stop_price": stop,
        "exit_date": pd.NA, "exit_price": pd.NA, "pnl_dollars": pd.NA,
        "pnl_pct": pd.NA, "hold_days": pd.NA, "postmortem": pd.NA,
    }
    new = pd.DataFrame([row], columns=COLUMNS).astype(object)
    df = new if df.empty else pd.concat([df, new], ignore_index=True)
    _save(df)
    log.info("logged entry %s: %d sh @ %.2f ($%.0f, %.1f%% of portfolio)",
             row["ticker"], args.shares, args.entry_price, position_size, pct)


def update(args) -> None:
    df = _load()
    mask = (df["ticker"] == args.ticker.upper()) & (df["exit_date"].isna())
    if not mask.any():
        log.error("no open position for %s", args.ticker.upper())
        return
    idx = df[mask].index[-1]  # most recent open trade
    entry_price = float(df.at[idx, "entry_price"])
    shares = float(df.at[idx, "shares"])
    pnl_dollars = (args.exit_price - entry_price) * shares
    pnl_pct = (args.exit_price / entry_price - 1) * 100.0
    entry_date = datetime.fromisoformat(str(df.at[idx, "entry_date"]))
    hold_days = (datetime.now() - entry_date).days

    df.at[idx, "exit_date"] = date.today().isoformat()
    df.at[idx, "exit_price"] = args.exit_price
    df.at[idx, "pnl_dollars"] = round(pnl_dollars, 2)
    df.at[idx, "pnl_pct"] = round(pnl_pct, 2)
    df.at[idx, "hold_days"] = hold_days
    if args.postmortem:
        df.at[idx, "postmortem"] = args.postmortem
    _save(df)
    log.info("closed %s @ %.2f: P&L $%.0f (%.1f%%) over %d days",
             args.ticker.upper(), args.exit_price, pnl_dollars, pnl_pct, hold_days)


def review(_args) -> None:
    df = _load()
    if df.empty:
        log.info("journal is empty")
        return
    closed = df[df["exit_date"].notna()]
    open_pos = df[df["exit_date"].isna()]

    print("\n" + "=" * 60)
    print("  TRADE JOURNAL REVIEW")
    print("=" * 60)
    print(f"Open positions : {len(open_pos)}")
    print(f"Closed trades  : {len(closed)}")
    if not closed.empty:
        pnl = pd.to_numeric(closed["pnl_dollars"], errors="coerce")
        pct = pd.to_numeric(closed["pnl_pct"], errors="coerce")
        wins = (pnl > 0).sum()
        print(f"Win rate       : {wins}/{len(closed)} ({wins/len(closed)*100:.0f}%)")
        print(f"Total P&L      : ${pnl.sum():,.0f}")
        print(f"Avg return     : {pct.mean():.1f}%")
        print(f"Best / worst   : {pct.max():.1f}% / {pct.min():.1f}%")
        print(f"Avg hold days  : {pd.to_numeric(closed['hold_days'], errors='coerce').mean():.0f}")
    if not open_pos.empty:
        print("\nOpen positions:")
        print(open_pos[["ticker", "entry_date", "entry_price", "position_size",
                        "target_price", "stop_price"]].to_string(index=False))
    print()


def main() -> None:
    ap = argparse.ArgumentParser(description="Trade journal")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add")
    a.add_argument("ticker")
    a.add_argument("entry_price", type=float)
    a.add_argument("shares", type=float)
    a.add_argument("thesis")
    a.add_argument("--setup", default="")
    a.add_argument("--score", type=int, default=None)
    a.add_argument("--stop", type=float, default=None)
    a.add_argument("--target", type=float, default=None)
    a.add_argument("--earnings", default="")
    a.add_argument("--invalidation", default="")
    a.set_defaults(func=add)

    u = sub.add_parser("update")
    u.add_argument("ticker")
    u.add_argument("exit_price", type=float)
    u.add_argument("--postmortem", default="")
    u.set_defaults(func=update)

    r = sub.add_parser("review")
    r.set_defaults(func=review)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
