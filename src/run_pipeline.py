"""
End-to-end pipeline orchestrator.

Runs the full screen: universes -> merge -> features -> five signals ->
candidates -> checklist -> (optional) research -> report. Every stage writes
intermediate CSVs to data/ so the pipeline can resume from any point, and a
failure in one stage is logged without aborting the whole run where sensible.

    python src/run_pipeline.py                 # full run
    python src/run_pipeline.py --skip-universe # reuse existing universes
    python src/run_pipeline.py --limit 150     # cap feature build (testing)
    python src/run_pipeline.py --no-research    # skip the paid Claude step
    python src/run_pipeline.py --no-insider     # skip the slow SEC step
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "universe"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "screeners"))

from utils import ensure_dirs, get_logger, load_config  # noqa: E402

log = get_logger("pipeline")


def _stage(name, fn, *args, **kwargs):
    log.info("=" * 60)
    log.info("STAGE: %s", name)
    log.info("=" * 60)
    t0 = time.time()
    try:
        fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        log.error("stage '%s' failed: %s", name, exc, exc_info=True)
    log.info("stage '%s' done in %.1fs", name, time.time() - t0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-universe", action="store_true")
    ap.add_argument("--force-features", action="store_true",
                    help="re-fetch the feature cache from scratch")
    ap.add_argument("--limit", type=int, default=None, help="cap feature build")
    ap.add_argument("--no-research", action="store_true")
    ap.add_argument("--no-insider", action="store_true")
    ap.add_argument("--top", type=int, default=20, help="research top-N")
    args = ap.parse_args()

    ensure_dirs()
    cfg = load_config()
    t_start = time.time()

    # --- Universes ---
    if not args.skip_universe:
        from build_universe_us import build_us_universe
        _stage("US universe", build_us_universe)
        if cfg["markets"]["Europe"]["enabled"]:
            from build_universe_europe import build_europe_universe
            _stage("Europe universe", build_europe_universe)
        if cfg["markets"]["Korea"]["enabled"]:
            from build_universe_korea import build_korea_universe
            _stage("Korea universe", build_korea_universe)
        if cfg["markets"]["Taiwan"]["enabled"]:
            from build_universe_taiwan import build_taiwan_universe
            _stage("Taiwan universe", build_taiwan_universe)
    from merge_universe import merge_universe
    _stage("Merge universe", merge_universe)

    # --- Features (shared cache for all signals) ---
    from _features import build_features
    _stage("Build features", build_features, limit=args.limit,
           force=args.force_features)

    # --- Signals ---
    from price_dislocation import run as run_price
    from short_interest import run as run_short
    from estimate_momentum import run as run_estmom
    from valuation_extreme import run as run_val
    _stage("Signal A: price dislocation", run_price)
    _stage("Signal B: short interest", run_short)
    _stage("Signal D: estimate momentum", run_estmom)
    _stage("Signal E: valuation extreme", run_val)

    if not args.no_insider:
        # Scan only the US names already flagged by other signals (fast + meaningful).
        from insider_buys import scan_insider
        from build_candidates import build_candidates
        prelim = build_candidates()  # union of A/B/D/E so far
        us_tickers = []
        if not prelim.empty:
            us = prelim[prelim.get("market", "US") == "US"]
            us_tickers = list(us["ticker"].astype(str))
        _stage("Signal C: insider buys", scan_insider, tickers=us_tickers or None)

    # --- Candidate union ---
    from build_candidates import build_candidates
    _stage("Build candidates", build_candidates)

    # --- Checklist ---
    from checklist import run as run_checklist
    _stage("Checklist scoring", run_checklist)

    # --- Research (paid) ---
    if not args.no_research:
        if os.getenv("ANTHROPIC_API_KEY"):
            from research import run as run_research
            _stage("Claude research", run_research, top=args.top)
        else:
            log.warning("ANTHROPIC_API_KEY not set; skipping research stage")

    # --- Report ---
    from report import run as run_report
    _stage("Generate report", run_report)

    log.info("PIPELINE COMPLETE in %.1f min", (time.time() - t_start) / 60.0)


if __name__ == "__main__":
    main()