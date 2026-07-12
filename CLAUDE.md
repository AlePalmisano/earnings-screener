1# Earnings Screener

## Overview

Systematic earnings season screening tool that identifies 5-10 tactical stock trades with asymmetric risk/reward before each quarterly earnings season. Screens across US, European, Korean, and Taiwanese markets.

## Architecture

```
earnings-screener/
├── CLAUDE.md              # This file
├── config.yaml            # Portfolio rules, market definitions, thresholds
├── requirements.txt
├── src/
│   ├── universe/
│   │   ├── build_universe_us.py        # Finviz/yfinance → ~2,000 US stocks
│   │   ├── build_universe_europe.py    # STOXX 600 components
│   │   ├── build_universe_korea.py     # KOSPI 200 components
│   │   ├── build_universe_taiwan.py    # MSCI Taiwan / TAIEX 50
│   │   └── merge_universe.py          # Combine all → ~3,000 stocks
│   ├── screeners/
│   │   ├── price_dislocation.py        # Signal A: down 25%+ from 52w high, fundamentals stable
│   │   ├── short_interest.py           # Signal B: SI >8%, days to cover >3
│   │   ├── insider_buys.py             # Signal C: Form 4 open-market purchases >$100K (US/EU only)
│   │   ├── estimate_momentum.py        # Signal D: EPS estimates revised up, price flat/down
│   │   └── valuation_extreme.py        # Signal E: fwd P/E <0.6x 5yr average, revenue growing
│   ├── checklist.py                    # 5-point scoring (US/EU) or 3-point (Asia)
│   ├── research.py                     # Claude API deep analysis on top candidates
│   ├── earnings_calendar.py            # Detect next season dates
│   └── report.py                       # Generate ranked output report
├── data/
│   ├── universe/                       # Universe CSVs per market
│   ├── signals/                        # Output from each signal filter
│   └── candidates.csv                  # Union of all signals: 150-200 candidates
├── output/                             # Quarterly reports
└── journal/
    └── trades.csv                      # Running trade log
```

## How to Run

### Full pipeline (one command)
```bash
python src/run_pipeline.py              # Runs everything end-to-end
```

### Step by step
```bash
python src/universe/build_universe_us.py       # Build US universe
python src/universe/build_universe_europe.py   # Build Europe universe  
python src/universe/build_universe_korea.py    # Build Korea universe
python src/universe/build_universe_taiwan.py   # Build Taiwan universe
python src/universe/merge_universe.py          # Merge all universes

python src/screeners/price_dislocation.py      # Signal A
python src/screeners/short_interest.py         # Signal B
python src/screeners/insider_buys.py           # Signal C (US/EU only)
python src/screeners/estimate_momentum.py      # Signal D
python src/screeners/valuation_extreme.py      # Signal E

python src/checklist.py                        # Score all candidates
python src/research.py --top 20                # Deep analysis via Claude API
python src/report.py                           # Generate final report
```

### Trade journal management
```bash
python src/journal.py add TICKER ENTRY_PRICE SHARES "thesis"  # Log new trade
python src/journal.py update TICKER EXIT_PRICE                 # Log exit
python src/journal.py review                                    # Quarterly stats
```

## Data Sources

| Source | Library/API | What | Cost |
|--------|-----------|------|------|
| Yahoo Finance | `yfinance` | Prices, fundamentals, estimates, earnings dates | Free |
| Finviz | `finvizfinance` | US stock screener, short interest | Free |
| SEC EDGAR | REST API | Form 4 insider filings (US) | Free |
| FCA Register | Web scrape | UK short positions | Free |
| BaFin | Web scrape | German short positions | Free |
| KRX | Web scrape | Korean short selling data | Free |
| TWSE | Web scrape | Taiwan short selling data | Free |
| Anthropic API | `anthropic` SDK | Deep research analysis | Paid (~$5-10/run) |

## Signal Filters Detail

### Signal A — Price Dislocation
- Stock price down 25%+ from 52-week high
- Forward revenue estimate flat or growing (not declining)
- Market cap > threshold (see config.yaml per market)
- Expected output: ~40-60 US, ~15-20 EU, ~5-10 Asia

### Signal B — Sentiment Dislocation (Short Interest)
- Short interest > 8% of float
- Days to cover > 3
- Earnings within next 45 days
- Sources vary by market (see config.yaml)

### Signal C — Information Asymmetry (Insider Buying)
- Open-market purchases in last 90 days (not options exercises)
- Total purchase value > $100K
- No simultaneous insider selling > 2x buy amount
- US: SEC EDGAR Form 4 | EU: MAR disclosures | Asia: skip (unreliable data)

### Signal D — Estimate Momentum
- EPS estimate revised upward in last 30 days
- Stock price flat or down in same period  
- Beat estimates 3+ of last 4 quarters

### Signal E — Valuation Extreme
- Forward P/E below 0.6x its own 5-year average (40%+ discount)
- Revenue still growing > 5% YoY
- Not in structural decline (check revenue trend over 3+ years)

## Checklist Scoring

### US and Europe: 5-point checklist (min score 3/5)
1. Expectation gap (down 30%+ from high with stable fundamentals)
2. Estimate revisions trending up (30 days)
3. Insider buying (90 days)  
4. Valuation below 5-year historical average
5. Revenue growth accelerating (Q/Q)

### Korea and Taiwan: 3-point checklist (min score 2/3)
- Drop criterion 3 (insider buying — data unreliable)
- Drop criterion 5 (revenue acceleration — data lagged)
- Keep criteria 1, 2, 4

## Portfolio Constraints (IMPORTANT)

These constraints MUST be enforced in all recommendations:
- Max position size: $4,000-$6,000 (2-3% of ~$212K portfolio)
- Max total tactical exposure: 15% of portfolio (~$32K)
- Max simultaneous positions: 4-5
- Stop-loss: -15% from entry
- Take profit: sell 50% at +25%, trail rest
- Max hold period: 6 months (2 earnings cycles)
- Never recommend averaging down on a tactical trade

## Research Phase (Claude API)

For top 20 candidates after checklist scoring, call the Anthropic API to:
1. Read and summarize the last earnings call transcript (if available via web search)
2. Identify the current market narrative (bear case)
3. Assess what would break the narrative in the next earnings report
4. Classify setup type: trough_earnings | short_squeeze | guidance_rerate | estimate_momentum
5. Provide conviction level: high | medium | low
6. Flag any risks not captured by quantitative screens

Use model: claude-sonnet-4-6
System prompt should instruct the model to be concise, direct, and skeptical — flag weak setups.

## Output Format

### Quarterly Report (output/Q{N}_{YEAR}_report.csv)
Columns: rank, ticker, exchange, name, sector, market_cap, checklist_score, setup_type, 
conviction, current_price, 52w_high, pct_from_high, short_interest, insider_buy_amount,
fwd_pe, fwd_pe_5yr_avg, revenue_growth_qoq, next_earnings_date, thesis, risks,
suggested_entry, suggested_stop, suggested_target

### Trade Journal (journal/trades.csv)
Columns: ticker, entry_date, entry_price, shares, position_size, pct_of_portfolio,
setup_type, checklist_score, thesis, invalidation, earnings_date, target_price,
stop_price, exit_date, exit_price, pnl_dollars, pnl_pct, hold_days, postmortem

## Error Handling

- If yfinance returns no data for a ticker, skip it and log warning
- If SEC EDGAR rate-limits (10 req/sec), implement exponential backoff
- If a screener produces 0 results, log warning but continue pipeline
- If Anthropic API fails, save partial results and allow resume
- All intermediate results saved to data/ so pipeline can resume from any step

## Key Design Principles

- Each script is independently runnable (no hidden dependencies between steps)
- All intermediate data saved as CSV for inspection
- Pipeline should complete in < 15 minutes for full run
- Log progress to stdout so user can monitor
- Use tqdm for progress bars on long operations
- Handle market holidays / missing data gracefully
