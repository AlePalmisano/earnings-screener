"""
Signal C - Information Asymmetry (Insider Buying).

Scans SEC EDGAR Form 4 filings for open-market *purchases* (transaction code P,
acquired) in the last 90 days, aggregating purchase value per issuer and
rejecting names where insider selling exceeds 2x the buying. Options exercises
are excluded. US only -- EU MAR disclosures are not machine-readable in a
uniform way and Asia insider data is unreliable (per project design).

    python src/screeners/insider_buys.py                 # scan whole US universe
    python src/screeners/insider_buys.py --limit 100     # first 100 US tickers

When called from run_pipeline it is passed the union of the other US signal hits,
so it acts as a fast confirming filter rather than scanning ~1,500 names.

Output: data/signals/insider_buys.csv
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _signal_io import write_signal  # noqa: E402
from utils import (  # noqa: E402
    SIGNALS_DIR,
    UNIVERSE_DIR,
    ensure_dirs,
    get_logger,
    load_config,
)

log = get_logger("signal.insider_buys")

CIK_MAP_CACHE = SIGNALS_DIR / "_cik_map.json"
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"


def _session() -> requests.Session:
    cfg = load_config()["api"]["sec_edgar"]
    s = requests.Session()
    s.headers.update({"User-Agent": cfg["user_agent"],
                      "Accept-Encoding": "gzip, deflate"})
    return s


class RateLimiter:
    """Simple <=N requests/sec limiter with exponential backoff on 429/403."""

    def __init__(self, per_second: int):
        self.min_interval = 1.0 / max(per_second, 1)
        self._last = 0.0

    def wait(self):
        dt = time.time() - self._last
        if dt < self.min_interval:
            time.sleep(self.min_interval - dt)
        self._last = time.time()


def _get(sess, limiter, url, backoff=1.0, retries=4):
    for attempt in range(retries):
        limiter.wait()
        try:
            r = sess.get(url, timeout=30)
            if r.status_code in (429, 403):
                time.sleep(backoff * (2 ** attempt))
                continue
            r.raise_for_status()
            return r
        except requests.RequestException as exc:
            log.debug("GET %s failed (%s)", url, exc)
            time.sleep(backoff * (2 ** attempt))
    return None


def get_cik_map(sess, limiter) -> dict:
    """ticker (upper) -> zero-padded 10-digit CIK. Cached to disk."""
    if CIK_MAP_CACHE.exists():
        try:
            return json.loads(CIK_MAP_CACHE.read_text())
        except Exception:  # noqa: BLE001
            pass
    r = _get(sess, limiter, SEC_TICKERS_URL)
    if r is None:
        log.error("could not fetch SEC ticker->CIK map")
        return {}
    data = r.json()
    mapping = {}
    for row in data.values():
        mapping[str(row["ticker"]).upper()] = str(row["cik_str"]).zfill(10)
    CIK_MAP_CACHE.write_text(json.dumps(mapping))
    return mapping


def _recent_form4(sess, limiter, cik: str, since: datetime) -> list:
    """Return [(accession, primaryDocument)] for Form 4 filings since `since`."""
    url = f"https://data.sec.gov/submissions/CIK{cik}.json"
    r = _get(sess, limiter, url)
    if r is None:
        return []
    recent = r.json().get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    dates = recent.get("filingDate", [])
    accns = recent.get("accessionNumber", [])
    docs = recent.get("primaryDocument", [])
    out = []
    for form, date, accn, doc in zip(forms, dates, accns, docs):
        if form != "4":
            continue
        try:
            d = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if d >= since:
            out.append((accn, doc))
    return out


def _parse_form4_xml(text: str) -> "tuple[float, float]":
    """
    Return (purchase_value, sale_value) from non-derivative open-market
    transactions. Purchase = code 'P' & acquired 'A'; sale = code 'S' & disposed.
    """
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return 0.0, 0.0
    buy = sell = 0.0
    for txn in root.iter("nonDerivativeTransaction"):
        code = _find(txn, "transactionCoding/transactionCode")
        shares = _find_num(txn, "transactionAmounts/transactionShares/value")
        price = _find_num(txn, "transactionAmounts/transactionPricePerShare/value")
        ad = _find(txn, "transactionAmounts/transactionAcquiredDisposedCode/value")
        if shares is None or price is None:
            continue
        value = shares * price
        if code == "P" and ad == "A":
            buy += value
        elif code == "S" and ad == "D":
            sell += value
    return buy, sell


def _find(node, path):
    el = node.find(path)
    return el.text.strip() if el is not None and el.text else None


def _find_num(node, path):
    t = _find(node, path)
    try:
        return float(t) if t is not None else None
    except ValueError:
        return None


def _xml_url(sess, limiter, cik: str, accn: str, primary_doc: str) -> "str|None":
    """Resolve the Form 4 XML document URL for a filing."""
    accn_nodash = accn.replace("-", "")
    cik_int = str(int(cik))
    base = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}"
    # primaryDocument for Form 4 is usually the XSL-rendered HTML *view* of the
    # filing (e.g. "xslF345X06/ownership.xml") -- despite the .xml extension it is
    # HTML and won't parse. The raw XML lives at the filing root under the same
    # basename, so strip any leading "xsl.../" directory component.
    if primary_doc and primary_doc.lower().endswith(".xml"):
        raw_name = primary_doc.split("/")[-1]
        return f"{base}/{raw_name}"
    # Otherwise inspect the directory index for an .xml document.
    r = _get(sess, limiter, f"{base}/index.json")
    if r is None:
        return None
    for item in r.json().get("directory", {}).get("item", []):
        n = item.get("name", "")
        if n.lower().endswith(".xml") and not n.lower().startswith("xsl"):
            return f"{base}/{n}"
    return None


def scan_insider(tickers=None, limit=None) -> pd.DataFrame:
    ensure_dirs()
    cfg = load_config()["signals"]["insider_buys"]
    sec_cfg = load_config()["api"]["sec_edgar"]
    limiter = RateLimiter(sec_cfg["rate_limit_per_second"])
    sess = _session()

    # Determine the US ticker set to scan.
    uni_path = UNIVERSE_DIR / "universe.csv"
    universe = pd.read_csv(uni_path) if uni_path.exists() else pd.DataFrame()
    us = universe[universe.get("market", "US") == "US"] if not universe.empty else universe
    meta = {str(r["ticker"]): r for _, r in us.iterrows()} if not us.empty else {}

    if tickers is None:
        tickers = list(meta.keys())
    if limit:
        tickers = tickers[:limit]

    if not tickers:
        log.warning("no US tickers to scan for insider buys")
        return write_signal(pd.DataFrame(), "insider_buys", [])

    cik_map = get_cik_map(sess, limiter)
    since = datetime.now(timezone.utc) - timedelta(days=cfg["lookback_days"])

    from tqdm import tqdm

    rows = []
    log.info("scanning %d US tickers for Form 4 purchases (since %s)",
             len(tickers), since.date())
    for tk in tqdm(tickers, desc="insider", unit="tkr"):
        cik = cik_map.get(tk.upper())
        if not cik:
            continue
        filings = _recent_form4(sess, limiter, cik, since)
        if not filings:
            continue
        buy_total = sell_total = 0.0
        for accn, doc in filings:
            url = _xml_url(sess, limiter, cik, accn, doc)
            if not url:
                continue
            r = _get(sess, limiter, url)
            if r is None:
                continue
            b, s = _parse_form4_xml(r.text)
            buy_total += b
            sell_total += s

        if buy_total < cfg["min_total_value"]:
            continue
        if sell_total > cfg["max_sell_ratio"] * buy_total:
            continue

        m = meta.get(tk, {})
        rows.append({
            "ticker": tk,
            "market": "US",
            "name": m.get("name", tk) if isinstance(m, (dict, pd.Series)) else tk,
            "sector": m.get("sector", "") if isinstance(m, (dict, pd.Series)) else "",
            "insider_buy_value": round(buy_total, 2),
            "insider_sell_value": round(sell_total, 2),
            "insider_net_value": round(buy_total - sell_total, 2),
        })

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("insider_buy_value", ascending=False)
    return write_signal(
        df, "insider_buys",
        ["insider_buy_value", "insider_sell_value", "insider_net_value"],
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    scan_insider(limit=args.limit)
