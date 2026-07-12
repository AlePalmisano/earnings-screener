"""
Shared utilities for the Earnings Screener pipeline.

Every script imports from here for: config loading, logging, path resolution,
robust yfinance access, and small parsing helpers. Keeping these in one place
means each screener/universe script stays independently runnable while sharing
consistent behaviour (retries, logging format, data locations).
"""
from __future__ import annotations

import logging
import os
import sys
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

import yaml


# ------------------------------------------------------------------
# Paths
# ------------------------------------------------------------------
def project_root() -> Path:
    """Locate the project root by walking up until we find config.yaml."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        if (parent / "config.yaml").exists():
            return parent
    # Fallback: two levels up from src/utils.py
    return here.parent.parent


ROOT = project_root()
DATA_DIR = ROOT / "data"
UNIVERSE_DIR = DATA_DIR / "universe"
SIGNALS_DIR = DATA_DIR / "signals"
OUTPUT_DIR = ROOT / "output"
JOURNAL_DIR = ROOT / "journal"


def ensure_dirs() -> None:
    """Create all data/output directories if missing (idempotent)."""
    for d in (DATA_DIR, UNIVERSE_DIR, SIGNALS_DIR, OUTPUT_DIR, JOURNAL_DIR):
        d.mkdir(parents=True, exist_ok=True)


# ------------------------------------------------------------------
# Config
# ------------------------------------------------------------------
@lru_cache(maxsize=1)
def load_config() -> dict:
    """Load and cache config.yaml as a dict."""
    with open(ROOT / "config.yaml", "r") as fh:
        return yaml.safe_load(fh)


# ------------------------------------------------------------------
# Logging
# ------------------------------------------------------------------
_CONFIGURED = False


def get_logger(name: str) -> logging.Logger:
    """Return a logger that writes to stdout with a consistent format."""
    global _CONFIGURED
    if not _CONFIGURED:
        cfg = load_config()
        level = cfg.get("output", {}).get("log_level", "INFO")
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
                datefmt="%H:%M:%S",
            )
        )
        root = logging.getLogger()
        root.handlers.clear()
        root.addHandler(handler)
        root.setLevel(getattr(logging, level, logging.INFO))
        _CONFIGURED = True
    return logging.getLogger(name)


# ------------------------------------------------------------------
# Parsing helpers
# ------------------------------------------------------------------
def parse_market_cap(value: Any) -> Optional[float]:
    """
    Normalise a market cap into raw dollars (float).

    Handles Finviz-style strings ("1.20B", "500.00M", "12.3K"), plain numbers,
    and '-'/NaN for missing values.
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Guard against NaN
        return float(value) if value == value else None
    s = str(value).strip().replace(",", "")
    if s in ("", "-", "nan", "None"):
        return None
    mult = 1.0
    suffix = s[-1].upper()
    multipliers = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}
    if suffix in multipliers:
        mult = multipliers[suffix]
        s = s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        return None


def parse_number(value: Any) -> Optional[float]:
    """Parse a possibly-formatted number ('1,234', '5.6%', '-') to float."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value == value else None
    s = str(value).strip().replace(",", "").replace("%", "").replace("$", "")
    if s in ("", "-", "nan", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


# ------------------------------------------------------------------
# yfinance robustness
# ------------------------------------------------------------------
def with_retries(
    func: Callable,
    *args,
    retries: int = 3,
    base_delay: float = 1.0,
    logger: Optional[logging.Logger] = None,
    **kwargs,
) -> Any:
    """
    Call ``func`` with exponential backoff. Returns None on total failure
    rather than raising, so a single bad ticker never kills a pipeline step.
    """
    for attempt in range(1, retries + 1):
        try:
            return func(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - external APIs raise many types
            if logger:
                logger.debug("attempt %d/%d failed: %s", attempt, retries, exc)
            if attempt == retries:
                if logger:
                    logger.warning("giving up after %d attempts: %s", retries, exc)
                return None
            time.sleep(base_delay * (2 ** (attempt - 1)))
    return None
