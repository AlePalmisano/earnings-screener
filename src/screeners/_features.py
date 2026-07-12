"""
Shared per-ticker feature builder for all five signal screeners.

Fetching yfinance data separately inside each of the five screeners would mean
re-downloading the same fundamentals ~5x for ~1,600 tickers. Instead we fetch
everything once here and cache to data/signals/features.csv. Each screener then
reads this cache (building it on demand if missing) and applies only its own
threshold logic, so every screener remains independently runnable.

    python src/screeners/_features.py            # build full feature cache
    python src/screeners/_features.py --limit 50 # quick sample

Notes on approximations (free-data limits):
  * pe_5yr_avg is a *proxy*: trailing_pe scaled by (5y avg price / current price).
    With EPS roughly constant this recovers the historical P/E band and, more
    importantly, whether today's valuation is depressed vs its own history.
  * revenue_growth_qoq is the change in YoY revenue growth between the two most
    recent quarters (acceleration), when >=5 quarters of data are available.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import SIGNALS_DIR, ensure_dirs, get_logger, with_retries  # noqa: E402

log = get_logger("features")

FEATURES_CSV = SIGNALS_DIR / "features.csv"

FEATURE_COLUMNS = [
    "ticker", "name", "sector", "industry", "exchange", "market",
    "market_cap", "price", "fifty_two_week_high", "pct_from_high",
    "forward_pe", "trailing_pe", "trailing_eps", "pe_5yr_avg", "pe_discount_pct",
    "revenue_growth", "revenue_growth_qoq", "earnings_growth",
    "short_pct_float", "days_to_cover", "shares_short",
    "eps_up_30d", "eps_down_30d", "estimate_revised_up",
    "beats_last_4", "beat_rate", "avg_surprise", "price_change_30d",
    "free_cash_flow", "operating_margin", "profit_margin",
    "debt_to_equity", "current_ratio",
    "fwd_eps_estimate", "next_earnings_date", "days_to_earnings",
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _next_earnings(cal) -> "tuple[str|None, float|None]":
    """Return (ISO date string, fwd EPS estimate) from a yfinance calendar dict."""
    if not isinstance(cal, dict):
        return None, None
    dates = cal.get("Earnings Date") or []
    if isinstance(dates, (list, tuple)):
        future = [d for d in dates if d is not None]
    else:
        future = [dates]
    date_str = None
    if future:
        try:
            date_str = min(future).isoformat()
        except Exception:  # noqa: BLE001
            date_str = str(future[0])
    return date_str, cal.get("Earnings Average")


def _surprise_stats(t, lookback: int = 8) -> "dict":
    """
    EPS-surprise statistics used for beat history and guidance conservatism.

    Returns beats in the last 4 quarters, plus the beat *rate* and average
    surprise magnitude over the last ``lookback`` quarters. A serial sandbagger
    (guides low, beats consistently) shows a high beat_rate and positive
    avg_surprise -- the tradeable pattern.
    """
    out = {"beats_last_4": None, "beat_rate": None, "avg_surprise": None}
    eh = with_retries(lambda: t.earnings_history, logger=log)
    if eh is None or not isinstance(eh, pd.DataFrame) or eh.empty:
        return out
    if "surprisePercent" not in eh.columns:
        return out
    vals = eh["surprisePercent"].dropna()
    if vals.empty:
        return out
    last4 = vals.tail(4)
    window = vals.tail(lookback)
    out["beats_last_4"] = float((last4 > 0).sum())
    out["beat_rate"] = float((window > 0).mean())
    # surprisePercent from yfinance is a fraction (0.10 = 10%); report as %.
    out["avg_surprise"] = float(window.mean() * 100.0)
    return out


def _revisions(t) -> "tuple[float|None, float|None]":
    """Up/down EPS revisions in last 30 days for the current quarter."""
    rev = with_retries(lambda: t.eps_revisions, logger=log)
    if rev is None or not isinstance(rev, pd.DataFrame) or rev.empty:
        return None, None
    # Prefer current quarter '0q', fall back to next quarter '+1q'.
    for key in ("0q", "+1q", "0y"):
        if key in rev.index:
            row = rev.loc[key]
            up = row.get("upLast30days")
            down = row.get("downLast30days")
            if up is not None or down is not None:
                return (
                    float(up) if up is not None and up == up else None,
                    float(down) if down is not None and down == down else None,
                )
    return None, None


def _revenue_accel(t) -> "float|None":
    """
    Change in YoY revenue growth between the two most recent quarters.
    Positive => revenue growth accelerating. Needs >=5 quarters.
    """
    fin = with_retries(lambda: t.quarterly_income_stmt, logger=log)
    if fin is None or not isinstance(fin, pd.DataFrame) or "Total Revenue" not in fin.index:
        return None
    rev = fin.loc["Total Revenue"].dropna()
    # Columns are dates in descending order (most recent first).
    rev = rev.sort_index(ascending=True)
    if len(rev) < 5:
        return None
    vals = rev.values.astype(float)
    # YoY growth assuming 4 quarters/year.
    latest_yoy = (vals[-1] - vals[-5]) / abs(vals[-5]) if vals[-5] else None
    prev_yoy = (vals[-2] - vals[-6]) / abs(vals[-6]) if len(vals) >= 6 and vals[-6] else None
    if latest_yoy is None or prev_yoy is None:
        return None
    return float(latest_yoy - prev_yoy)


def _price_features(t) -> "tuple[float|None, float|None]":
    """(5y average close, 30-day price change pct) from one history pull."""
    hist = with_retries(lambda: t.history(period="5y", interval="1d",
                                          auto_adjust=True), logger=log)
    if hist is None or not isinstance(hist, pd.DataFrame) or hist.empty:
        return None, None
    close = hist["Close"].dropna()
    if close.empty:
        return None, None
    avg_5y = float(close.mean())
    change_30d = None
    if len(close) > 21:
        recent = close.iloc[-1]
        prior = close.iloc[-22]  # ~30 calendar days ~ 21 trading days
        if prior:
            change_30d = float((recent - prior) / prior * 100.0)
    return avg_5y, change_30d


def _build_row(tk: str, uni_row: pd.Series) -> "dict|None":
    import yfinance as yf

    t = yf.Ticker(tk)
    info = with_retries(lambda: t.info, logger=log)
    if not info or not isinstance(info, dict):
        log.warning("no info for %s, skipping", tk)
        return None

    price = info.get("currentPrice") or info.get("regularMarketPrice") or uni_row.get("price")
    high = info.get("fiftyTwoWeekHigh")
    pct_from_high = None
    if price and high:
        pct_from_high = (high - price) / high * 100.0

    trailing_pe = info.get("trailingPE")
    forward_pe = info.get("forwardPE")
    trailing_eps = info.get("trailingEps")

    avg_5y, change_30d = _price_features(t)
    pe_5yr_avg = None
    pe_discount_pct = None
    if trailing_pe and avg_5y and price:
        pe_5yr_avg = trailing_pe * (avg_5y / price)
        if pe_5yr_avg and forward_pe:
            pe_discount_pct = (1 - forward_pe / pe_5yr_avg) * 100.0

    cal = with_retries(lambda: t.calendar, logger=log)
    next_date, fwd_eps = _next_earnings(cal)
    days_to_earnings = None
    if next_date:
        try:
            d = datetime.fromisoformat(next_date)
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
            days_to_earnings = (d - _now()).days
        except Exception:  # noqa: BLE001
            pass

    up30, down30 = _revisions(t)
    revised_up = None
    if up30 is not None or down30 is not None:
        revised_up = bool((up30 or 0) > (down30 or 0))

    short_pct = info.get("shortPercentOfFloat")
    if short_pct is not None:
        short_pct = short_pct * 100.0  # yfinance gives a fraction

    surprise = _surprise_stats(t)

    def _pct(key):
        v = info.get(key)
        return v * 100.0 if v is not None else None

    return {
        "ticker": tk,
        "name": uni_row.get("name") or info.get("longName") or tk,
        "sector": uni_row.get("sector") or info.get("sector") or "",
        "industry": uni_row.get("industry") or info.get("industry") or "",
        "exchange": uni_row.get("exchange") or info.get("exchange") or "",
        "market": uni_row.get("market") or "US",
        "market_cap": info.get("marketCap") or uni_row.get("market_cap"),
        "price": price,
        "fifty_two_week_high": high,
        "pct_from_high": pct_from_high,
        "forward_pe": forward_pe,
        "trailing_pe": trailing_pe,
        "trailing_eps": trailing_eps,
        "pe_5yr_avg": pe_5yr_avg,
        "pe_discount_pct": pe_discount_pct,
        "revenue_growth": (info.get("revenueGrowth") or np.nan) * 100.0
        if info.get("revenueGrowth") is not None else None,
        "revenue_growth_qoq": _revenue_accel(t),
        "earnings_growth": (info.get("earningsQuarterlyGrowth") or np.nan) * 100.0
        if info.get("earningsQuarterlyGrowth") is not None else None,
        "short_pct_float": short_pct,
        "days_to_cover": info.get("shortRatio"),
        "shares_short": info.get("sharesShort"),
        "eps_up_30d": up30,
        "eps_down_30d": down30,
        "estimate_revised_up": revised_up,
        "beats_last_4": surprise["beats_last_4"],
        "beat_rate": surprise["beat_rate"],
        "avg_surprise": surprise["avg_surprise"],
        "price_change_30d": change_30d,
        "free_cash_flow": info.get("freeCashflow"),
        "operating_margin": _pct("operatingMargins"),
        "profit_margin": _pct("profitMargins"),
        "debt_to_equity": info.get("debtToEquity"),
        "current_ratio": info.get("currentRatio"),
        "fwd_eps_estimate": fwd_eps,
        "next_earnings_date": next_date,
        "days_to_earnings": days_to_earnings,
    }


def build_features(limit: "int|None" = None, force: bool = False) -> pd.DataFrame:
    from tqdm import tqdm

    from utils import UNIVERSE_DIR

    ensure_dirs()
    uni_path = UNIVERSE_DIR / "universe.csv"
    if not uni_path.exists():
        log.error("%s missing; run the universe builders + merge first", uni_path)
        return pd.DataFrame(columns=FEATURE_COLUMNS)

    universe = pd.read_csv(uni_path)
    if limit:
        universe = universe.head(limit)

    # Resume support: skip tickers already cached unless force. On force, drop
    # the old cache first so we rebuild from scratch (not append duplicates).
    done = set()
    if force and FEATURES_CSV.exists():
        FEATURES_CSV.unlink()
    elif FEATURES_CSV.exists():
        try:
            done = set(pd.read_csv(FEATURES_CSV)["ticker"])
        except Exception:  # noqa: BLE001
            done = set()

    todo = universe[~universe["ticker"].isin(done)]
    log.info("building features for %d tickers (%d already cached)",
             len(todo), len(done))

    rows = []
    for _, uni_row in tqdm(todo.iterrows(), total=len(todo),
                           desc="features", unit="tkr"):
        row = _build_row(str(uni_row["ticker"]), uni_row)
        if row:
            rows.append(row)
        # Periodic flush so long runs are resumable.
        if len(rows) >= 50:
            _append(rows)
            rows = []
    if rows:
        _append(rows)

    df = pd.read_csv(FEATURES_CSV) if FEATURES_CSV.exists() else pd.DataFrame(columns=FEATURE_COLUMNS)
    log.info("feature cache: %d tickers -> %s", len(df), FEATURES_CSV)
    return df


def _append(rows: list) -> None:
    df = pd.DataFrame(rows, columns=FEATURE_COLUMNS)
    header = not FEATURES_CSV.exists()
    df.to_csv(FEATURES_CSV, mode="a", header=header, index=False)


def load_features(limit: "int|None" = None) -> pd.DataFrame:
    """Load the feature cache, building it if absent."""
    if not FEATURES_CSV.exists():
        log.info("feature cache missing; building it now")
        return build_features(limit=limit)
    return pd.read_csv(FEATURES_CSV)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    build_features(limit=args.limit, force=args.force)
