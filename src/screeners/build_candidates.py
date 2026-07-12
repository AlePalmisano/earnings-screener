"""
Union the five signal outputs into data/candidates.csv.

Reads whichever data/signals/<signal>.csv files exist, unions their tickers,
records which signals fired per ticker (and how many), and joins in the full
feature row so checklist/report have everything they need.

    python src/screeners/build_candidates.py
"""
from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import DATA_DIR, SIGNALS_DIR, ensure_dirs, get_logger  # noqa: E402

log = get_logger("candidates")

def build_candidates() -> pd.DataFrame:
    ensure_dirs()
    # All signal hits live in one consolidated file.
    sig_path = SIGNALS_DIR / "signals.csv"
    signals = pd.read_csv(sig_path) if sig_path.exists() else pd.DataFrame()

    hit_map: dict[str, list[str]] = {}
    if not signals.empty:
        for _, r in signals.iterrows():
            tk = str(r["ticker"]) if pd.notna(r.get("ticker")) else None
            if tk:
                hit_map.setdefault(tk, []).append(str(r["signal"]))

    if not hit_map:
        log.warning("no signal hits found; writing empty candidates.csv")
        out = pd.DataFrame(columns=["ticker", "signals", "signal_count"])
        out.to_csv(DATA_DIR / "candidates.csv", index=False)
        return out

    cand = pd.DataFrame({
        "ticker": list(hit_map.keys()),
        "signals": [",".join(sorted(set(v))) for v in hit_map.values()],
        "signal_count": [len(set(v)) for v in hit_map.values()],
    })

    # Join full feature rows for downstream scoring/reporting.
    feat_path = SIGNALS_DIR / "features.csv"
    if feat_path.exists():
        feats = pd.read_csv(feat_path)
        # Industry-relative valuation is computed over the *full* feature
        # universe (best peer stats), then carried onto the candidates.
        try:
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from discriminators import add_relative_value  # noqa: E402
            from utils import load_config  # noqa: E402
            if "forward_pe" in feats.columns:
                feats = add_relative_value(feats, load_config())
        except Exception as exc:  # noqa: BLE001
            log.warning("relative-value step skipped: %s", exc)
        cand = cand.merge(feats, on="ticker", how="left")

    # Insider dollar values live in signals.csv (not the feature cache).
    if not signals.empty and "insider_buy_value" in signals.columns:
        ins = signals[signals["signal"] == "insider_buys"]
        keep = [c for c in ["ticker", "insider_buy_value", "insider_sell_value",
                            "insider_net_value"] if c in ins.columns]
        if len(keep) > 1:
            cand = cand.merge(ins[keep].drop_duplicates("ticker"),
                              on="ticker", how="left")

    cand = cand.sort_values(["signal_count", "market_cap"],
                            ascending=[False, False]).reset_index(drop=True)
    out_path = DATA_DIR / "candidates.csv"
    cand.to_csv(out_path, index=False)
    log.info("candidates: %d unique tickers -> %s", len(cand), out_path)
    return cand


if __name__ == "__main__":
    build_candidates()
