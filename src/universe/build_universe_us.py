"""
Build the US stock universe via the Finviz screener.

Applies the coarse liquidity/size/price filters from config.yaml (market cap,
average volume, price, exchange, sector exclusions) to produce ~1,500-2,500
US-listed stocks. This is the *coarse* universe; the per-signal screeners do
the expensive fundamental work later.

Independently runnable:
    python src/universe/build_universe_us.py

Output: data/universe/universe_us.csv
"""
from __future__ import annotations

import os
import sys

import pandas as pd

# Make src/ importable when run as a standalone script.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import (  # noqa: E402
    UNIVERSE_DIR,
    ensure_dirs,
    get_logger,
    load_config,
    parse_market_cap,
)

log = get_logger("universe.us")

# Map config market-cap thresholds to the nearest (lower) Finviz bucket so we
# fetch a superset, then trim precisely in pandas.
_MCAP_BUCKETS = [
    (10e9, "+Large (over $10bln)"),
    (2e9, "+Mid (over $2bln)"),
    (300e6, "+Small (over $300mln)"),
    (50e6, "+Micro (over $50mln)"),
]


def _mcap_filter(min_market_cap: float) -> str:
    for threshold, label in _MCAP_BUCKETS:
        if min_market_cap >= threshold:
            return label
    return "+Micro (over $50mln)"


def _volume_filter(min_avg_volume: float) -> str:
    # Finviz average-volume buckets (over): 50K,100K,200K,300K,400K,500K,750K,1M
    steps = [
        (2_000_000, "Over 2M"),
        (1_000_000, "Over 1M"),
        (750_000, "Over 750K"),
        (500_000, "Over 500K"),
        (400_000, "Over 400K"),
        (300_000, "Over 300K"),
        (200_000, "Over 200K"),
        (100_000, "Over 100K"),
        (50_000, "Over 50K"),
    ]
    for threshold, label in steps:
        if min_avg_volume >= threshold:
            return label
    return "Over 50K"


def _price_filter(min_price: float) -> str:
    steps = [(20, "Over $20"), (15, "Over $15"), (10, "Over $10"),
             (7, "Over $7"), (5, "Over $5"), (3, "Over $3"), (1, "Over $1")]
    for threshold, label in steps:
        if min_price >= threshold:
            return label
    return "Over $1"


def _fetch_exchange(exchange: str, base_filters: dict) -> pd.DataFrame:
    """Run one Finviz screen scoped to a single exchange."""
    from finvizfinance.screener.overview import Overview

    filters = dict(base_filters)
    filters["Exchange"] = exchange
    fov = Overview()
    fov.set_filter(filters_dict=filters)
    log.info("querying Finviz for exchange=%s ...", exchange)
    df = fov.screener_view(limit=100000, verbose=0)
    if df is None or df.empty:
        log.warning("no rows returned for exchange=%s", exchange)
        return pd.DataFrame()
    df["exchange"] = exchange
    log.info("  -> %d raw rows for %s", len(df), exchange)
    return df


def build_us_universe() -> pd.DataFrame:
    ensure_dirs()
    cfg = load_config()
    mkt = cfg["markets"]["US"]

    base_filters = {
        "Market Cap.": _mcap_filter(mkt["min_market_cap"]),
        "Average Volume": _volume_filter(mkt["min_avg_volume"]),
        "Price": _price_filter(mkt["min_price"]),
        "Country": "USA",
    }
    log.info("Finviz base filters: %s", base_filters)

    frames = []
    for exch in mkt.get("exchanges", ["NYSE", "NASDAQ"]):
        try:
            frames.append(_fetch_exchange(exch, base_filters))
        except Exception as exc:  # noqa: BLE001
            log.warning("exchange %s failed: %s", exch, exc)

    if not frames or all(f.empty for f in frames):
        log.error("Finviz returned no data for any exchange; writing empty universe")
        empty = pd.DataFrame(
            columns=["ticker", "name", "sector", "industry", "exchange",
                     "market_cap", "price", "avg_volume", "market"]
        )
        _write(empty)
        return empty

    raw = pd.concat(frames, ignore_index=True)
    raw = raw.drop_duplicates(subset=["Ticker"], keep="first")

    df = pd.DataFrame({
        "ticker": raw["Ticker"].astype(str).str.strip(),
        "name": raw["Company"],
        "sector": raw["Sector"],
        "industry": raw["Industry"],
        "exchange": raw["exchange"],
        "market_cap": raw["Market Cap"].map(parse_market_cap),
        "price": pd.to_numeric(raw["Price"], errors="coerce"),
        "avg_volume": pd.to_numeric(raw["Volume"], errors="coerce"),
    })
    df["market"] = "US"

    before = len(df)

    # Precise market-cap trim (Finviz bucket is a coarse superset).
    df = df[df["market_cap"].fillna(0) >= mkt["min_market_cap"]]

    # Sector exclusions.
    exclude = set(mkt.get("exclude_sectors", []))
    if exclude:
        df = df[~df["sector"].isin(exclude)]

    # Drop obvious non-operating vehicles (SPACs / shell companies) which are
    # not tactical earnings candidates.
    df = df[~df["industry"].fillna("").str.contains("Shell Companies", case=False)]

    df = df.dropna(subset=["ticker"]).drop_duplicates(subset=["ticker"])
    df = df.sort_values("market_cap", ascending=False).reset_index(drop=True)

    log.info("US universe: %d stocks (from %d raw after filters)", len(df), before)
    _write(df)
    return df


def _write(df: pd.DataFrame) -> None:
    out = UNIVERSE_DIR / "universe_us.csv"
    df.to_csv(out, index=False)
    log.info("wrote %s (%d rows)", out, len(df))


if __name__ == "__main__":
    build_us_universe()
