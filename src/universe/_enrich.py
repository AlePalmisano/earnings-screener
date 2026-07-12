"""
Shared yfinance enrichment for the non-US universe builders.

Index constituent lists (STOXX 600, KOSPI 200, MSCI Taiwan) are not available
through free APIs, so each international builder supplies a seed list of tickers
(curated liquid names + config key_tickers, optionally extended by a seed CSV in
data/universe/seeds/<market>.csv). This module turns a raw ticker list into a
filtered universe DataFrame with the same schema as the US builder.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Iterable, List

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import (  # noqa: E402
    UNIVERSE_DIR,
    ensure_dirs,
    get_logger,
    with_retries,
)

SEEDS_DIR = UNIVERSE_DIR / "seeds"

UNIVERSE_COLUMNS = [
    "ticker", "name", "sector", "industry", "exchange",
    "market_cap", "price", "avg_volume", "market",
]


def load_seed_tickers(market: str, defaults: Iterable[str],
                      key_tickers: Iterable[str]) -> List[str]:
    """
    Combine embedded defaults, config key_tickers, and an optional seed CSV
    (data/universe/seeds/<market>.csv, one ticker per line or a 'ticker' column).
    """
    tickers = set(defaults) | set(key_tickers)
    seed_file = SEEDS_DIR / f"{market.lower()}.csv"
    if seed_file.exists():
        try:
            df = pd.read_csv(seed_file)
            col = "ticker" if "ticker" in df.columns else df.columns[0]
            tickers |= {str(t).strip() for t in df[col] if str(t).strip()}
        except Exception:  # noqa: BLE001
            pass
    return sorted(t for t in tickers if t)


def enrich_and_filter(
    tickers: List[str],
    market: str,
    min_market_cap: float,
    min_avg_volume: float,
    min_price: float,
    exclude_sectors: Iterable[str] = (),
) -> pd.DataFrame:
    """Fetch fundamentals per ticker via yfinance, filter, and return universe rows."""
    import yfinance as yf
    from tqdm import tqdm

    log = get_logger(f"universe.{market.lower()}")
    ensure_dirs()
    exclude = set(exclude_sectors)
    rows = []

    log.info("enriching %d %s tickers via yfinance ...", len(tickers), market)
    for tk in tqdm(tickers, desc=f"{market} enrich", unit="tkr"):
        info = with_retries(lambda t=tk: yf.Ticker(t).info, logger=log)
        if not info or not isinstance(info, dict):
            log.warning("no data for %s, skipping", tk)
            continue

        market_cap = info.get("marketCap")
        price = info.get("currentPrice") or info.get("regularMarketPrice")
        volume = info.get("averageVolume") or info.get("averageDailyVolume10Day")
        sector = info.get("sector") or ""

        if market_cap is None or market_cap < min_market_cap:
            continue
        if price is None or price < min_price:
            continue
        if volume is not None and volume < min_avg_volume:
            continue
        if sector in exclude:
            continue

        rows.append({
            "ticker": tk,
            "name": info.get("longName") or info.get("shortName") or tk,
            "sector": sector,
            "industry": info.get("industry") or "",
            "exchange": info.get("exchange") or "",
            "market_cap": float(market_cap),
            "price": float(price),
            "avg_volume": float(volume) if volume is not None else None,
            "market": market,
        })

    df = pd.DataFrame(rows, columns=UNIVERSE_COLUMNS)
    if not df.empty:
        df = df.sort_values("market_cap", ascending=False).reset_index(drop=True)
    log.info("%s universe: %d stocks (from %d seeds)", market, len(df), len(tickers))
    return df


def write_universe(df: pd.DataFrame, market: str) -> Path:
    out = UNIVERSE_DIR / f"universe_{market.lower()}.csv"
    df.to_csv(out, index=False)
    get_logger(f"universe.{market.lower()}").info("wrote %s (%d rows)", out, len(df))
    return out
