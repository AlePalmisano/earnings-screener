"""
Score candidates against the checklist and keep those meeting the minimum.

US/Europe use the 5-point checklist (min 3/5); Korea/Taiwan use the 3-point
checklist (min 2/3) -- dropping insider-buying and revenue-acceleration criteria
where Asian data is unreliable/lagged. Thresholds come from config.yaml.

Input:  data/candidates.csv
Output: data/candidates_scored.csv  (only rows meeting their market's min score)

    python src/checklist.py
"""
from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils import DATA_DIR, ensure_dirs, get_logger, load_config  # noqa: E402

log = get_logger("checklist")


def _num(row, key, default=None):
    v = row.get(key)
    try:
        f = float(v)
        return f if f == f else default  # NaN guard
    except (TypeError, ValueError):
        return default


def score_row(row: pd.Series, cfg: dict) -> dict:
    """Return per-criterion booleans + total for a single candidate."""
    checks = load_config()["checklist"]
    market = row.get("market", "US")
    ctype = cfg["markets"].get(market, {}).get("checklist_type", "5-point")
    spec = checks["five_point"] if ctype == "5-point" else checks["three_point"]

    crit = {c["name"]: c for c in spec["criteria"]}
    result = {}

    # 1. Expectation gap: big drawdown with fundamentals not collapsing.
    if "expectation_gap" in crit:
        pct = _num(row, "pct_from_high", 0) or 0
        rev = _num(row, "revenue_growth")
        stable = (rev is None) or (rev >= 0) or bool(row.get("estimate_revised_up"))
        result["expectation_gap"] = bool(
            pct >= crit["expectation_gap"]["min_pct_from_high"] and stable
        )

    # 2. Estimate revisions trending up.
    if "estimate_revisions" in crit:
        result["estimate_revisions"] = bool(row.get("estimate_revised_up") is True
                                            or row.get("estimate_revised_up") == "True")

    # 3. Insider buying (5-point only).
    if "insider_buying" in crit:
        buy = _num(row, "insider_buy_value", 0) or 0
        result["insider_buying"] = bool(buy >= crit["insider_buying"]["min_purchase_value"])

    # 4. Valuation discount to 5yr average.
    if "valuation_discount" in crit:
        disc = _num(row, "pe_discount_pct")
        result["valuation_discount"] = bool(
            disc is not None and disc >= crit["valuation_discount"]["min_discount_pct"]
        )

    # 5. Revenue acceleration (5-point only).
    if "revenue_acceleration" in crit:
        accel = _num(row, "revenue_growth_qoq")
        result["revenue_acceleration"] = bool(accel is not None and accel > 0)

    result["checklist_score"] = int(sum(1 for v in result.values() if v is True))
    result["checklist_type"] = ctype
    result["min_score"] = spec["min_score"]
    return result


def run() -> pd.DataFrame:
    ensure_dirs()
    cfg = load_config()
    path = DATA_DIR / "candidates.csv"
    if not path.exists():
        log.error("%s missing; run the screeners + build_candidates first", path)
        return pd.DataFrame()

    cand = pd.read_csv(path)
    if cand.empty:
        log.warning("no candidates to score")
        out = cand.assign(checklist_score=[], passed=[])
        out.to_csv(DATA_DIR / "candidates_scored.csv", index=False)
        return out

    scored_rows = []
    for _, row in cand.iterrows():
        s = score_row(row, cfg)
        merged = {**row.to_dict(), **s}
        scored_rows.append(merged)

    scored = pd.DataFrame(scored_rows)
    scored["passed"] = scored["checklist_score"] >= scored["min_score"]

    # Trap-vs-spring discriminators (do not change pass/fail, only inform ranking).
    from discriminators import (  # noqa: E402
        SETUP_QUALITY_RANK, guidance_conservative, quality_pass, setup_quality,
    )
    scored["guidance_conservative"] = scored.apply(
        lambda r: guidance_conservative(r, cfg), axis=1)
    scored["quality_pass"] = scored.apply(lambda r: quality_pass(r, cfg), axis=1)
    scored["setup_quality"] = scored.apply(setup_quality, axis=1)
    scored["_sq_rank"] = scored["setup_quality"].map(SETUP_QUALITY_RANK).fillna(2)

    kept = scored[scored["passed"]].sort_values(
        ["checklist_score", "_sq_rank", "signal_count", "market_cap"],
        ascending=[False, True, False, False],
    ).drop(columns=["_sq_rank"]).reset_index(drop=True)

    out_path = DATA_DIR / "candidates_scored.csv"
    kept.to_csv(out_path, index=False)
    log.info("checklist: %d/%d candidates passed -> %s",
             len(kept), len(scored), out_path)
    return kept


if __name__ == "__main__":
    run()
