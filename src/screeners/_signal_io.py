"""
Shared signal I/O — a single consolidated signals file.

Every screener writes into one long-format file, `data/signals/signals.csv`,
with a `signal` column identifying which filter fired. Each screener *upserts*
its own rows (replaces just its `signal`), so screeners stay independently
runnable without a proliferation of one-file-per-signal CSVs. Per-signal metric
columns aren't duplicated here — they already live in `features.csv` and are
joined back in `build_candidates`. The only signal-specific values kept are the
insider dollar amounts (which aren't part of the feature cache).
"""
from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import SIGNALS_DIR, get_logger  # noqa: E402

SIGNALS_CSV = SIGNALS_DIR / "signals.csv"
_BASE = ["ticker", "market", "name", "sector"]


def write_signal(df: pd.DataFrame, name: str, extra_cols=None) -> pd.DataFrame:
    """
    Upsert this signal's hits into the single signals.csv.

    `extra_cols` is accepted for backwards compatibility but not persisted —
    those metrics live in features.csv. Insider `insider_*` columns *are* kept.
    """
    log = get_logger(f"signal.{name}")
    base = [c for c in _BASE if c in df.columns]
    insider = [c for c in df.columns if c.startswith("insider_")]
    cols = base + insider
    out = df[cols].copy() if not df.empty else pd.DataFrame(columns=cols)
    out.insert(0, "signal", name)

    # Upsert: drop any prior rows for this signal, then append the new ones.
    if SIGNALS_CSV.exists():
        existing = pd.read_csv(SIGNALS_CSV)
        existing = existing[existing.get("signal") != name]
        combined = pd.concat([existing, out], ignore_index=True) if not out.empty else existing
    else:
        combined = out
    combined.to_csv(SIGNALS_CSV, index=False)

    if out.empty:
        log.warning("%s produced 0 hits (signals.csv updated)", name)
    else:
        log.info("%s: %d hits -> signals.csv", name, len(out))
    return out
