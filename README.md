1# Earnings Screener

Systematic pre-earnings screener that surfaces 5–10 tactical stock trades with
asymmetric risk/reward before each quarterly earnings season, across US, European,
Korean, and Taiwanese markets. It combines five quantitative signals, a checklist
score, and an optional Claude-powered research pass into a single ranked report.

> **Not investment advice.** This is a personal research tool. It pulls free,
> best-effort data (yfinance/Finviz/SEC) that can be delayed or wrong — verify
> anything before acting on it.

---

## Quick start

```bash
# 1. Create/activate the virtualenv and install deps
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. (Optional) enable the paid research stage
export ANTHROPIC_API_KEY=sk-ant-...

# 3. Run the whole pipeline
python src/run_pipeline.py
```

The final report lands in `output/Q{N}_{YEAR}_report.csv` and the top names print
to the terminal.

### Faster / cheaper runs

```bash
python src/run_pipeline.py --skip-universe     # reuse existing universe CSVs
python src/run_pipeline.py --limit 300         # only build features for top 300 (testing)
python src/run_pipeline.py --no-research        # skip the paid Claude stage
python src/run_pipeline.py --no-insider         # skip the slow SEC EDGAR stage
```

---

## How it works

```
universes ─▶ merge ─▶ features (shared yfinance cache) ─▶ 5 signals ─▶ candidates
                                                                          │
                                                        + discriminators  │
                                                                          ▼
              report ◀─ research (Claude) ◀─ checklist ◀──────────────────┘
```

1. **Universe** — Finviz screen for US (~1,500 names); curated seed lists enriched
   via yfinance for Europe / Korea / Taiwan. Merged into `data/universe/universe.csv`.
2. **Features** — one yfinance pull per ticker into `data/signals/features.csv`,
   shared by every signal so nothing is downloaded five times. Resumable.
3. **Signals** — all five write into a single `data/signals/signals.csv` (long
   format, one `signal` column; each screener upserts its own rows):
   - **A · Price dislocation** — down ≥25% from 52-week high, revenue not declining
   - **B · Short interest** — SI >8% of float, days-to-cover >3, earnings ≤45 days out
   - **C · Insider buying** — SEC EDGAR Form 4 open-market purchases >$100K (US only)
   - **D · Estimate momentum** — EPS revised up, price flat/down, beats ≥3 of last 4
   - **E · Valuation extreme** — forward P/E cheap vs its own 5-yr average, revenue growing >5%
4. **Candidates** — union of all signal hits → `data/candidates.csv`.
5. **Discriminators** — separate coiled springs from value traps and re-rank
   (see below). These never add candidates; they only inform quality/ranking.
6. **Checklist** — 5-point score for US/EU (min 3), 3-point for Korea/Taiwan (min 2).
7. **Research** *(optional, paid)* — Claude reads the current narrative, judges what
   would break it at the next print, classifies the setup, and gives a conviction level.
8. **Report** — ranked by conviction → setup quality → score, with portfolio-rule-derived
   entry/stop/target levels.

Every stage writes CSVs to `data/`, so the pipeline resumes from any point and each
script is independently runnable (see `CLAUDE.md` for the step-by-step commands).

### Discriminators — coiled spring vs value trap

The raw signals mostly find stocks that *fell and stayed cheap*. That's a weak base
rate on its own (it fights the momentum anomaly), so a set of discriminators
(`src/discriminators.py`, thresholds under `discriminators:` in `config.yaml`) try to
tell genuine mispricing apart from deterioration. They add columns to the report and
drive its ranking, but never change which names pass the checklist:

- **Industry-relative valuation** (`rel_val_z`, `rel_val_pctile`) — how cheap a name is
  vs its **industry peers**, as a robust z-score (median + MAD) computed *within the
  universe* — no extra data source. Falls back industry → sector → market for thin
  groups. A sturdier read than "cheap vs its own history" (which is a crude proxy and
  can break on names without a real 5-year trading history).
- **Quality gate** (`quality_pass`) — FCF positive, margins healthy, leverage and
  liquidity sane. The coiled-spring-vs-trap test: *cheap vs peers **and** quality
  intact* is the interesting quadrant; *cheap but quality failing* is a trap.
- **Guidance conservatism** (`guidance_conservative`) — serial sandbaggers that guide
  low and beat: high beat-rate and positive average surprise over the last 8 quarters.
- **Momentum-confirmation gate** on Signal A — optional falling-knife guard requiring the
  drawdown to have *stopped falling*. Off by default (`price_dislocation.require_stabilizing`
  in `config.yaml`); turn it on to demand price stabilisation before a dislocation counts.

These roll up into a **`setup_quality`** label — `coiled_spring` / `neutral` /
`unknown` / `trap_risk` — that the report ranks on (springs first, traps last).

---

## Research step without an API key (Claude chat)

The research stage (`src/research.py`) is the only paid part, and it only earns its
keep if you want the report **auto-ranked by conviction** every quarter without you in
the loop. For a one-off, you can get the same analysis for free: paste your candidates
into [claude.ai](https://claude.ai) with the prompt below.

1. Run the pipeline (or just the screens) to produce `output/Q{N}_{YEAR}_report.csv`.
2. Open the CSV, copy the top ~20 rows (with the header).
3. Paste the prompt below into Claude chat, then paste the rows where indicated.
4. Do it in batches of ~5 names for the sharpest per-name analysis (a 20-name dump
   spreads attention thin). Turn on web search in the chat so Claude can ground itself
   in recent commentary and the last earnings call.

````text
You are a skeptical, experienced equity analyst helping me screen tactical
pre-earnings trades. Be concise and direct. Your job is to find reasons a setup is
WEAK, not to cheerlead. A depressed price with rising estimates is only interesting if
the bear narrative is beatable at the next print. Flag value traps, structural
decline, and crowded trades. When unsure, say so and lower conviction. Prefer "low"
conviction unless the asymmetry is genuinely compelling.

Use web search to understand each name's current narrative and last earnings call.

For EACH ticker in the table below, give me:
- narrative: the current bear case / why it's depressed (1-2 sentences)
- break_narrative: what in the NEXT earnings report would break that bear case
- setup_type: one of trough_earnings | short_squeeze | guidance_rerate | estimate_momentum
- conviction: one of high | medium | low
- thesis: a one-sentence tactical thesis
- risks: key risks the quantitative screens miss

Then output a summary table ranked by conviction (high first).

Candidates (pasted from the screener report):
<PASTE THE CSV ROWS HERE — include the header row>
````

The output maps to the same fields the automated stage writes (`setup_type`,
`conviction`, `thesis`, `risks`, `narrative`, `break_narrative`); use the conviction
ranking to prioritise which names to size into. Treat it as a structured second opinion
to pressure-test the quant signal — not ground truth.

---

## Trade journal

```bash
python src/journal.py add CRM 240.50 20 "Trough earnings, estimates rising" \
    --setup estimate_momentum --score 3 --earnings 2026-09-03
python src/journal.py update CRM 300.00 --postmortem "Beat and guided up"
python src/journal.py review
```

`add` enforces the portfolio constraints from `config.yaml` (position size, max
simultaneous positions, max tactical exposure) and warns on violations. Stored in
`journal/trades.csv`.

---

## Configuration

All thresholds live in `config.yaml`: portfolio rules, per-market filters, signal
cut-offs, checklist criteria, the `discriminators:` block (guidance / quality gate /
relative-value / momentum toggle), and the research model. Edit there — the code reads
it at runtime, nothing is hard-coded.

---

## Notable design choices & limitations

- **Shared feature cache.** The one intentional break from "each screener fetches its
  own data" — it avoids re-downloading ~1,600 tickers five times. Screeners still run
  standalone (they build the cache on demand).
- **`pe_5yr_avg` is a proxy.** A true 5-year *forward* P/E history isn't available from
  free sources, so it's approximated as `trailing_pe × (5yr avg price / current price)`
  (see `src/screeners/_features.py`). It's crude and can break on names without a real
  5-year trading history — the **industry-relative** `rel_val_z` discriminator is the
  sturdier valuation read, and the report leans on it.
- **Signals are a sourcing funnel, not proven edge.** Price-dislocation / short-interest
  / cheap-vs-history mostly select negative-momentum names (a weak base rate on its own).
  The confirming signals (insider buying, estimate revisions) and the discriminators are
  what try to separate mispricing from deterioration. There is **no backtest** in here —
  treat output as a researched watchlist, not a buy list.
- **International universes use curated seeds.** Index constituents (STOXX 600, KOSPI
  200, MSCI Taiwan) aren't exposed by free APIs. Extend coverage by dropping tickers
  into `data/universe/seeds/<market>.csv` (one per line).
- **Insider buying is US-only.** EU MAR disclosures aren't uniformly machine-readable;
  Asian insider data is unreliable. In the full pipeline this stage is scoped to the
  candidate union (not the whole universe) to keep it fast.
- **Runtime.** A full US feature build over ~1,500 names takes roughly an hour on
  yfinance the first time (cached/resumable afterwards). The research stage costs a few
  dollars per run and is skipped automatically if `ANTHROPIC_API_KEY` is unset.

---

## Requirements

Python 3.9+, dependencies in `requirements.txt` (yfinance, finvizfinance, pandas,
numpy, anthropic, requests, tqdm, tabulate, pyyaml). Data sources are free except the
Anthropic API used in the research stage.