"""
Value-trap vs coiled-spring discriminators.

These do NOT add candidates. They take names the signals already flagged and try
to separate genuine mispricing from stuff that fell and stayed cheap for a reason:

  * guidance_conservative -- serial sandbagger (guides low, beats consistently)
  * quality_pass          -- FCF / margins / leverage intact (not a value trap)
  * relative_value        -- cheap vs industry peers (z-score computed within the
                             universe, so no extra data source), which is a much
                             sturdier value read than "cheap vs its own history"

setup_quality combines them into a single label used to re-rank the report.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _num(row, key):
    v = row.get(key)
    try:
        f = float(v)
        return f if f == f else None  # NaN guard
    except (TypeError, ValueError):
        return None


def guidance_conservative(row, cfg) -> "bool|None":
    g = cfg["discriminators"]["guidance_conservatism"]
    br = _num(row, "beat_rate")
    avs = _num(row, "avg_surprise")
    if br is None and avs is None:
        return None  # no earnings history
    return bool((br or 0) >= g["min_beat_rate"] and (avs if avs is not None else -1e9) >= g["min_avg_surprise"])


def quality_pass(row, cfg) -> "bool|None":
    """
    True  = no red flags in the available quality data (coiled-spring eligible)
    False = a red flag present (value-trap risk)
    None  = no quality data at all (common for non-US names)
    """
    q = cfg["discriminators"]["quality_gate"]
    fcf = _num(row, "free_cash_flow")
    om = _num(row, "operating_margin")
    de = _num(row, "debt_to_equity")
    cr = _num(row, "current_ratio")
    if all(v is None for v in (fcf, om, de, cr)):
        return None
    ok = True
    if q.get("require_positive_fcf") and fcf is not None:
        ok = ok and fcf > 0
    if om is not None:
        ok = ok and om >= q["min_operating_margin"]
    if de is not None:
        ok = ok and de <= q["max_debt_to_equity"]
    if cr is not None:
        ok = ok and cr >= q["min_current_ratio"]
    return bool(ok)


def add_relative_value(df: pd.DataFrame, cfg) -> pd.DataFrame:
    """
    Add industry-relative valuation columns to `df`:
      rel_val_z      -- MADs below the peer-group median multiple (higher = cheaper)
      rel_val_pctile -- percentile of the stock's multiple within its group (low = cheap)
      rel_val_group  -- which group level was used (industry / sector / market)
      rel_val_cheap  -- z >= configured threshold

    Groups fall back industry -> sector -> market when a group is too small, so
    thin industries still get a sensible comparison. Uses median + MAD (robust to
    the P/E outliers that broke the own-history proxy).
    """
    rv = cfg["discriminators"]["relative_value"]
    metric, min_n, cheap_z = rv["metric"], rv["min_group_size"], rv["cheap_z"]
    df = df.copy()

    m = pd.to_numeric(df.get(metric), errors="coerce")
    m = m.where(m > 0)  # drop negative / zero multiples
    df["_m"] = m

    z = pd.Series(np.nan, index=df.index)
    pct = pd.Series(np.nan, index=df.index)
    grp = pd.Series("", index=df.index, dtype=object)

    for level in ("industry", "sector", "market"):
        if level not in df.columns:
            continue
        for key, g in df.groupby(level):
            need = z.loc[g.index].isna()
            if not need.any():
                continue
            vals = g["_m"].dropna()
            if len(vals) < min_n and level != "market":
                continue  # too small -- let a broader level fill these
            med = vals.median()
            mad = (vals - med).abs().median() * 1.4826  # robust sigma
            if not mad or np.isnan(mad):
                mad = vals.std(ddof=0)
            if not mad or np.isnan(mad):
                continue
            gz = (med - g["_m"]) / mad
            gp = g["_m"].rank(pct=True) * 100.0
            fill = g.index[need]
            z.loc[fill] = gz.loc[fill]
            pct.loc[fill] = gp.loc[fill]
            grp.loc[fill] = f"{level}:{key}"

    df["rel_val_z"] = z.round(2)
    df["rel_val_pctile"] = pct.round(0)
    df["rel_val_group"] = grp
    df["rel_val_cheap"] = z >= cheap_z
    return df.drop(columns=["_m"])


def setup_quality(row) -> str:
    """Single label combining the discriminators, for ranking/reading."""
    q = row.get("quality_pass")
    cheap = bool(row.get("rel_val_cheap"))
    guid = row.get("guidance_conservative") is True
    if q is False:
        return "trap_risk"
    if q is None and not (cheap or guid):
        return "unknown"
    if cheap or guid:
        return "coiled_spring"
    return "neutral"


# Rank order for the report (lower sorts first / better).
SETUP_QUALITY_RANK = {"coiled_spring": 0, "neutral": 1, "unknown": 2, "trap_risk": 3}