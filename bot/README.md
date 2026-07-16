# Vibe-Trading Bot — Real Edition

A **real** LLM ("vibe") trading bot for Alpaca Markets:

- **Real market data** (Alpaca market-data API)
- **Real AI decisions** (an actual LLM analyzes the data and chooses BUY/SELL/HOLD)
- **Real order submission** (orders are genuinely placed on Alpaca)

By default it runs on the Alpaca **paper account**: everything is real *except
the money is simulated*, so you can watch a real AI trade a small balance
without a funded live brokerage account.

> Standalone script: `bot/vibe_trading_bot.py`. Separate from the web app in
> `backend/` and `frontend/`.

## Quick start (paper — recommended)

1. Create a free Alpaca account and get **paper** API keys:
   https://alpaca.markets  → Paper Trading → generate API keys.
2. Get an OpenAI API key: https://platform.openai.com
3. Install and run:

```bash
pip install -r bot/requirements.txt

export ALPACA_API_KEY=your_paper_key
export ALPACA_SECRET_KEY=your_paper_secret
export OPENAI_API_KEY=your_openai_key
# TRADING_MODE defaults to "paper" — no need to set it

python3 bot/vibe_trading_bot.py
```

Your paper account starts with simulated cash (you can reset/adjust it in the
Alpaca dashboard). The AI will place real orders against that simulated balance
and you can watch the results in the Alpaca web UI.

## Safety guardrails (always on)

- **$5 per-trade cap** (`MAX_USD_PER_TRADE`) enforced right before every order.
- **Emergency breaker**: stops after 10 trades or 3 consecutive errors.
- **Rate-limit cooldown**: mandatory 60s sleep every loop.
- **Robust error handling**: any data/LLM/API failure → safe idle, never a crash
  mid-position. If keys are missing it refuses to trade and idles.

## Going LIVE (real money) — read carefully

There is **one switch**: the `TRADING_MODE` environment variable.

```bash
export TRADING_MODE=live   # <-- REAL MONEY. Default is "paper".
```

Before you ever set this:

1. **You must open and fund a real Alpaca account yourself** (identity
   verification + bank transfer). This is a legal brokerage (KYC) process and
   **cannot be done from code** — no script can create a funded live account
   for you.
2. Use your **live** API keys (different from paper keys).
3. Understand the honest reality:
   - This bot can and will **lose real money**.
   - The decision quality is only as good as the LLM's guess on a single latest
     price — it has **not** been backtested and has **no proven edge**.
   - The $5 cap and loop breaker still apply, but they limit *size*, not
     *whether you lose*.

**Recommendation:** run it on paper first, watch it for a while, and only
consider live once you've built and backtested a strategy with a real edge
(that's what the Vibe-Trading web app in this repo is for).

## Disclaimer

This is experimental software for learning. It is **not financial advice** and
**not** a production trading system. You are solely responsible for any real
trading you enable.
