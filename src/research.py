"""
Deep research on top candidates via the Anthropic API (Claude).

For the top-N scored candidates, ask Claude to (1) identify the current bear-case
narrative, (2) assess what would break it at the next earnings report, (3)
classify the setup type, (4) give a conviction level, and (5) flag risks the
quantitative screens miss. Web search is enabled so Claude can ground itself in
recent commentary / the last earnings call when available.

Model is read from config (claude-sonnet-4-6) — an explicit, cost-conscious
choice for this batch step. The system prompt instructs Claude to be concise,
direct, and skeptical.

    python src/research.py --top 20

Requires ANTHROPIC_API_KEY in the environment. Results cache to data/research.json
so a failed/partial run can resume; final merged output is data/candidates_researched.csv.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils import DATA_DIR, ensure_dirs, get_logger, load_config  # noqa: E402

log = get_logger("research")

RESEARCH_JSON = DATA_DIR / "research.json"

SYSTEM_PROMPT = (
    "You are a skeptical, experienced equity analyst helping screen tactical "
    "pre-earnings trades. Be concise and direct. Your job is to find reasons a "
    "setup is WEAK, not to cheerlead. A depressed price with rising estimates is "
    "only interesting if the bear narrative is beatable at the next print. "
    "Flag value traps, structural decline, and crowded trades. When you are "
    "unsure, say so and lower conviction. Prefer 'low' conviction unless the "
    "asymmetry is genuinely compelling."
)

# The analyst returns this JSON object as the final part of its reply.
OUTPUT_INSTRUCTIONS = """
After your analysis, output a single JSON object (and nothing after it) with EXACTLY these keys:
{
  "narrative": "<1-2 sentences: the current bear case / why the stock is depressed>",
  "break_narrative": "<1-2 sentences: what in the next earnings report would break the bear case>",
  "setup_type": "<one of: trough_earnings | short_squeeze | guidance_rerate | estimate_momentum>",
  "conviction": "<one of: high | medium | low>",
  "thesis": "<1 sentence tactical thesis>",
  "risks": "<key risks not captured by the quantitative screens>"
}
"""


def _build_user_prompt(row: pd.Series) -> str:
    def g(k, default="n/a"):
        v = row.get(k)
        if v is None or (isinstance(v, float) and v != v):
            return default
        return v

    return f"""Analyze this pre-earnings candidate for a tactical trade.

Ticker: {g('ticker')} ({g('market')})  Name: {g('name')}
Sector: {g('sector')} / {g('industry')}
Signals fired: {g('signals')}  (checklist score {g('checklist_score')}/{g('min_score', 5)})

Quantitative snapshot:
- Price {g('price')} vs 52w high {g('fifty_two_week_high')}  (down {g('pct_from_high')}% from high)
- Forward P/E {g('forward_pe')} vs ~5yr avg {g('pe_5yr_avg')}  (discount {g('pe_discount_pct')}%)
- Revenue growth YoY: {g('revenue_growth')}%   Rev accel (QoQ): {g('revenue_growth_qoq')}
- Short interest: {g('short_pct_float')}% of float, {g('days_to_cover')} days to cover
- EPS estimate revised up: {g('estimate_revised_up')}  (beats {g('beats_last_4')}/4 last quarters)
- Insider net buying (USD): {g('insider_net_value')}
- Next earnings: {g('next_earnings_date')} (in {g('days_to_earnings')} days)

Use web search if it helps you understand the current narrative and the last
earnings call. Then follow the output instructions exactly.
{OUTPUT_INSTRUCTIONS}"""


def _extract_json(text: str) -> "dict|None":
    """Pull the last JSON object out of the model's reply."""
    matches = re.findall(r"\{[^{}]*\}", text, re.DOTALL)
    for candidate in reversed(matches):
        try:
            obj = json.loads(candidate)
            if "setup_type" in obj or "conviction" in obj:
                return obj
        except json.JSONDecodeError:
            continue
    # Try a greedier match for nested braces.
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return None


def _analyze_one(client, model: str, max_tokens: int, row: pd.Series,
                 use_web: bool) -> "dict|None":
    import anthropic

    user_prompt = _build_user_prompt(row)
    messages = [{"role": "user", "content": user_prompt}]
    tools = [{"type": "web_search_20260209", "name": "web_search"}] if use_web else []

    kwargs = dict(
        model=model,
        max_tokens=max(max_tokens, 2000),
        system=SYSTEM_PROMPT,
        thinking={"type": "adaptive"},
        messages=messages,
    )
    if tools:
        kwargs["tools"] = tools

    try:
        for _ in range(6):  # bound the server-tool continuation loop
            resp = client.messages.create(**kwargs)
            if resp.stop_reason == "pause_turn":
                # Server-side tool loop paused; resend to continue.
                kwargs["messages"] = messages + [
                    {"role": "assistant", "content": resp.content}
                ]
                continue
            break
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        parsed = _extract_json(text) or {}
        parsed.setdefault("raw", text[:2000])
        return parsed
    except anthropic.BadRequestError as exc:
        if use_web:
            log.warning("web search rejected (%s); retrying without tools", exc)
            return _analyze_one(client, model, max_tokens, row, use_web=False)
        log.warning("bad request for %s: %s", row.get("ticker"), exc)
        return None
    except Exception as exc:  # noqa: BLE001
        log.warning("API error for %s: %s", row.get("ticker"), exc)
        return None


def run(top: int = 20, use_web: bool = True) -> pd.DataFrame:
    ensure_dirs()
    cfg = load_config()["api"]["anthropic"]
    model = cfg.get("model", "claude-sonnet-4-6")
    max_tokens = cfg.get("max_tokens", 2000)

    scored_path = DATA_DIR / "candidates_scored.csv"
    if not scored_path.exists():
        log.error("%s missing; run checklist first", scored_path)
        return pd.DataFrame()
    scored = pd.read_csv(scored_path)
    if scored.empty:
        log.warning("no scored candidates to research")
        return scored

    if not os.getenv("ANTHROPIC_API_KEY"):
        log.error("ANTHROPIC_API_KEY not set; skipping research phase")
        return scored

    import anthropic

    client = anthropic.Anthropic()
    targets = scored.head(top)

    # Resume support.
    results: dict = {}
    if RESEARCH_JSON.exists():
        try:
            results = json.loads(RESEARCH_JSON.read_text())
        except Exception:  # noqa: BLE001
            results = {}

    from tqdm import tqdm

    log.info("researching %d candidates via %s", len(targets), model)
    for _, row in tqdm(targets.iterrows(), total=len(targets), desc="research"):
        tk = str(row["ticker"])
        if tk in results:
            continue
        res = _analyze_one(client, model, max_tokens, row, use_web=use_web)
        if res is not None:
            results[tk] = res
            RESEARCH_JSON.write_text(json.dumps(results, indent=2))  # incremental save

    # Merge research fields into the scored frame.
    def field(tk, key):
        return results.get(str(tk), {}).get(key)

    for col in ["setup_type", "conviction", "thesis", "risks", "narrative",
                "break_narrative"]:
        scored[col] = scored["ticker"].map(lambda t, c=col: field(t, c))

    out = DATA_DIR / "candidates_researched.csv"
    scored.to_csv(out, index=False)
    log.info("research complete: %d analyzed -> %s", len(results), out)
    return scored


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--no-web", action="store_true", help="disable web search")
    args = ap.parse_args()
    run(top=args.top, use_web=not args.no_web)
