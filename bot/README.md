# Vibe-Trading Bot — Defensive / Sandbox Edition

A single-file, heavily-guarded LLM ("vibe") trading experiment for the Alpaca
Markets API. It is built for **learning and dry-run testing only**. By default
it **cannot place a real trade** and **cannot spend real money**.

> This is a standalone script (`bot/vibe_trading_bot.py`). It is separate from
> the Vibe-Trading web app in `backend/` and `frontend/`.

## The six hard safety guarantees (enforced in code)

1. **Paper trading only** — `paper=True` is hardcoded in the Alpaca client.
   There is no variable that can point at the live endpoint, and a startup
   banner prints `!!! RUNNING IN SANDBOX PAPER MODE ONLY !!!`.
2. **Max $ per trade** — `MAX_USD_PER_TRADE = 5.00`. A budget check runs
   immediately before any (simulated) submission and blocks anything larger.
3. **Emergency loop breaker** — the bot calls `sys.exit()` after **10 trades**
   in a session **or 3 consecutive errors**, preventing runaway loops.
4. **Rate-limit protection** — a mandatory `time.sleep(60)` runs on **every**
   loop iteration, so the bot can never spam the broker/data provider.
5. **Robust error handling** — every API call, JSON parse, and LLM request is
   wrapped in `try/except`. On any error the bot **idles safely** instead of
   crashing while holding a position.
6. **Print-only orders** — the real broker submission line is **commented out**
   by default and replaced with
   `print(f"[SIMULATED LOG] AI wants to order {qty} of {symbol}")`.

## Run it (safe by default, no dependencies needed)

```bash
python3 bot/vibe_trading_bot.py
```

With no Alpaca SDK/keys it runs fully offline and simulates decisions. It only
ever prints what it *would* do.

## Optional: connect to the Alpaca PAPER endpoint

Even after connecting, orders remain **print-only** until you consciously
uncomment the submission block in `execute_order()` — and it stays `paper=True`.

```bash
pip install -r bot/requirements.txt
export ALPACA_API_KEY=your_paper_key
export ALPACA_SECRET_KEY=your_paper_secret
python3 bot/vibe_trading_bot.py
```

## Important disclaimers

- This is **not financial advice** and is **not** a production trading system.
- LLM-driven trading is inherently risky; these guardrails reduce, but do not
  eliminate, the chance of unwanted behavior. Review the code before enabling
  any real (even paper) submission.
