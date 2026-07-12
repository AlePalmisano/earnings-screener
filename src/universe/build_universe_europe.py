"""
Build the European (STOXX 600 focus) universe.

Free APIs do not expose full STOXX 600 constituents, so we seed with a curated
set of large, liquid European names (yfinance suffixes per exchange) plus any
tickers in data/universe/seeds/europe.csv, then enrich/filter via yfinance.

    python src/universe/build_universe_europe.py
Output: data/universe/universe_europe.csv
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _enrich import enrich_and_filter, load_seed_tickers, write_universe  # noqa: E402
from utils import get_logger, load_config  # noqa: E402

log = get_logger("universe.europe")

# Curated large/liquid STOXX-600 members across the main exchanges. Extend via
# data/universe/seeds/europe.csv rather than editing this list.
DEFAULT_TICKERS = [
    # UK (.L)
    "SHEL.L", "AZN.L", "HSBA.L", "ULVR.L", "BP.L", "GSK.L", "RIO.L", "DGE.L",
    "GLEN.L", "BATS.L", "REL.L", "LSEG.L", "NG.L", "VOD.L", "BARC.L", "LLOY.L",
    "PRU.L", "TSCO.L", "NWG.L", "AAL.L",
    # France (.PA)
    "MC.PA", "OR.PA", "TTE.PA", "SAN.PA", "SU.PA", "AIR.PA", "AI.PA", "EL.PA",
    "CS.PA", "BNP.PA", "DG.PA", "KER.PA", "SGO.PA", "RMS.PA", "STLAP.PA",
    # Germany (.DE)
    "SAP.DE", "SIE.DE", "ALV.DE", "DTE.DE", "MRK.DE", "MBG.DE", "BMW.DE",
    "BAS.DE", "IFX.DE", "VOW3.DE", "ADS.DE", "BAYN.DE", "DB1.DE", "MUV2.DE",
    # Netherlands (.AS)
    "ASML.AS", "PRX.AS", "INGA.AS", "AD.AS", "WKL.AS", "PHIA.AS", "HEIA.AS",
    # Switzerland (.SW)
    "NESN.SW", "ROG.SW", "NOVN.SW", "UBSG.SW", "ZURN.SW", "ABBN.SW", "CFR.SW",
    # Italy (.MI)
    "ENEL.MI", "ISP.MI", "ENI.MI", "UCG.MI", "STLAM.MI", "RACE.MI", "G.MI",
    # Spain (.MC)
    "SAN.MC", "IBE.MC", "ITX.MC", "BBVA.MC", "TEF.MC",
    # Nordics
    "NOVO-B.CO", "MAERSK-B.CO", "NDA-FI.HE", "NOKIA.HE", "EQNR.OL", "DNB.OL",
    "VOLV-B.ST", "ATCO-A.ST", "INVE-B.ST", "SEB-A.ST",
    # Belgium
    "ABI.BR", "KBC.BR",
]


def build_europe_universe():
    cfg = load_config()
    mkt = cfg["markets"]["Europe"]
    tickers = load_seed_tickers("europe", DEFAULT_TICKERS, mkt.get("key_tickers", []))
    df = enrich_and_filter(
        tickers,
        market="Europe",
        min_market_cap=mkt["min_market_cap"],
        min_avg_volume=mkt["min_avg_volume"],
        min_price=mkt["min_price"],
    )
    write_universe(df, "europe")
    return df


if __name__ == "__main__":
    build_europe_universe()
