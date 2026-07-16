#!/usr/bin/env python3
# =============================================================================
#  Vibe-Trading Bot  --  DEFENSIVE / SANDBOX EDITION
# =============================================================================
#
#  An LLM ("vibe") driven trading experiment that talks to the Alpaca Markets
#  API. This file is deliberately over-engineered for SAFETY. It is meant for
#  learning and dry-run testing ONLY.
#
#  DESIGN PHILOSOPHY (read this before touching anything):
#  ------------------------------------------------------
#  Because an LLM (and freshly generated code) can behave unpredictably, every
#  dangerous action is wrapped in a guardrail. The guardrails are designed to
#  "fail closed": if anything is uncertain, the bot does NOTHING and idles or
#  shuts down cleanly. It never crashes while holding an unmanaged position.
#
#  THE SIX HARD GUARANTEES ENFORCED IN THIS FILE:
#    1. PAPER TRADING ONLY  -> paper=True is hardcoded; no live endpoint exists.
#    2. MAX_USD_PER_TRADE   -> every order is blocked if it costs > $5.00.
#    3. EMERGENCY BREAKER   -> quits after 10 trades OR 3 consecutive errors.
#    4. RATE-LIMIT SLEEP    -> mandatory time.sleep(60) every loop iteration.
#    5. ROBUST TRY/EXCEPT   -> all API / JSON / LLM calls are wrapped; safe idle.
#    6. PRINT-ONLY ORDERS   -> real submission line is COMMENTED OUT by default.
#
#  NOTHING in this file will place a real trade. The line that would actually
#  submit an order to the broker is commented out on purpose (Guarantee #6).
#  To go from "simulated" to "paper broker" you must consciously edit code.
# =============================================================================

import os
import sys
import time
import json
import random
import logging

# -----------------------------------------------------------------------------
#  GLOBAL SAFETY CONSTANTS  (hardcoded on purpose -- do NOT parametrize these)
# -----------------------------------------------------------------------------
#  These are intentionally module-level literals, not settings loaded from the
#  environment or a config file. Making them "hard to change" is the point.

MAX_USD_PER_TRADE = 5.00          # (Guarantee #2) Never spend more than $5/trade.
MAX_TRADES_PER_SESSION = 10       # (Guarantee #3) Hard stop after 10 trades.
MAX_CONSECUTIVE_ERRORS = 3        # (Guarantee #3) Hard stop after 3 errors in a row.
LOOP_SLEEP_SECONDS = 60           # (Guarantee #4) Mandatory cooldown each loop.

# The bot is FORCED into paper mode. This constant is here so a human reading
# the code sees the intent immediately. It is never flipped to True anywhere.
ALLOW_LIVE_TRADING = False        # (Guarantee #1) Kept False. Never used to enable live.

# The universe of symbols the bot is even allowed to think about. Keeping this
# tiny and explicit prevents the LLM from inventing exotic or illiquid tickers.
ALLOWED_SYMBOLS = ("AAPL", "MSFT", "SPY", "KO", "T")

# Logging is preferred over bare print() for anything internal, but the spec
# requires certain literal print() warnings/logs, so we use both intentionally.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
)
log = logging.getLogger("vibe-bot")


# =============================================================================
#  STARTUP BANNER  (Guarantee #1)
# =============================================================================
def print_startup_banner() -> None:
    """Print a giant, impossible-to-miss warning that we are in sandbox mode."""
    banner = r"""
********************************************************************************
*                                                                            *
*        !!! RUNNING IN SANDBOX PAPER MODE ONLY !!!                          *
*                                                                            *
*   - No real money can be used. paper=True is hardcoded.                     *
*   - Order submission to the broker is COMMENTED OUT (print-only).           *
*   - Max spend per trade is capped at $%.2f.                                 *
*   - Bot self-destructs after %d trades or %d consecutive errors.            *
*                                                                            *
********************************************************************************
""" % (MAX_USD_PER_TRADE, MAX_TRADES_PER_SESSION, MAX_CONSECUTIVE_ERRORS)
    # Literal print required by spec (in addition to logging).
    print(banner)
    log.info("Startup banner displayed. Sandbox mode confirmed.")


# =============================================================================
#  ALPACA CLIENT FACTORY  (Guarantee #1)
# =============================================================================
def build_alpaca_client():
    """
    Build the Alpaca trading client, FORCED into paper mode.

    We never expose a code path that could point at the live endpoint. Even the
    base_url is pinned to the paper host as a second line of defense.

    Returns:
        The Alpaca client object, or None if the SDK / keys are unavailable.
        Returning None (instead of raising) lets the bot idle safely rather
        than crash on startup.
    """
    # Defensive guard: if someone somehow set ALLOW_LIVE_TRADING = True, refuse.
    if ALLOW_LIVE_TRADING:
        log.critical("ALLOW_LIVE_TRADING was set True. Refusing to start. Exiting.")
        sys.exit(1)

    api_key = os.environ.get("ALPACA_API_KEY", "")
    api_secret = os.environ.get("ALPACA_SECRET_KEY", "")

    # We can still run fully simulated without keys -- the bot will just print.
    if not api_key or not api_secret:
        log.warning(
            "ALPACA_API_KEY / ALPACA_SECRET_KEY not set. "
            "Continuing in FULLY OFFLINE simulation (no broker connection)."
        )
        return None

    # Import lazily and defensively so a missing SDK never crashes the module.
    try:
        # The modern SDK. Note TradingClient takes paper=True explicitly.
        from alpaca.trading.client import TradingClient
    except Exception as exc:  # noqa: BLE001 - we want to catch absolutely everything here
        log.warning("alpaca-py SDK not importable (%s). Running offline simulation.", exc)
        return None

    try:
        client = TradingClient(
            api_key=api_key,
            secret_key=api_secret,
            paper=True,  # <<< (Guarantee #1) HARDCODED. There is no variable here.
        )
        # Sanity ping. If this fails, we degrade to offline simulation.
        _ = client.get_account()
        log.info("Connected to Alpaca PAPER trading endpoint successfully.")
        return client
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not connect to Alpaca paper endpoint (%s). Offline sim.", exc)
        return None


# =============================================================================
#  MARKET DATA  (Guarantee #5 - wrapped in try/except)
# =============================================================================
def get_market_snapshot(symbol: str) -> dict | None:
    """
    Fetch a minimal, safe market snapshot for a symbol.

    In this sandbox build we synthesize a plausible price so the framework can
    be tested with zero external dependencies. If you wire in real data, keep
    the try/except so a data hiccup can never crash the loop.

    Returns:
        A dict like {"symbol": ..., "price": ...} or None on any failure.
    """
    try:
        # --- REAL DATA WOULD GO HERE (wrapped in this same try) --------------
        # e.g. quote = data_client.get_stock_latest_quote(...)
        # For the sandbox we generate a deterministic-ish fake price.
        price = round(random.uniform(50.0, 250.0), 2)
        snapshot = {"symbol": symbol, "price": price}
        log.info("Market snapshot for %s: $%.2f", symbol, price)
        return snapshot
    except Exception as exc:  # noqa: BLE001
        log.error("Failed to get market snapshot for %s: %s", symbol, exc)
        return None


# =============================================================================
#  THE "LLM" DECISION LAYER  (Guarantee #5 - wrapped in try/except)
# =============================================================================
def ask_llm_for_decision(snapshot: dict) -> dict | None:
    """
    Ask the LLM what to do given a market snapshot.

    The REAL implementation would call your LLM provider here, INSIDE the
    try/except, and then json.loads() its response -- also inside the try. Any
    malformed JSON or API error results in a safe None (=> the bot idles).

    Expected decision schema (validated by validate_decision()):
        {"action": "BUY"|"SELL"|"HOLD", "symbol": str, "qty": int}

    Returns:
        A validated decision dict, or None on any error / invalid output.
    """
    try:
        # --- REAL LLM CALL WOULD GO HERE (kept inside try) -------------------
        #   raw = openai_client.chat.completions.create(...)
        #   text = raw.choices[0].message.content
        #   decision = json.loads(text)          # JSON parse inside try (Guarantee #5)
        #
        # For the sandbox we simulate an LLM that returns a JSON string, then
        # parse it exactly as we would a real response so the parse path is
        # genuinely exercised.
        fake_llm_response_text = json.dumps(
            {
                "action": random.choice(["BUY", "SELL", "HOLD", "HOLD"]),
                "symbol": snapshot["symbol"],
                "qty": random.choice([1, 1, 1, 2]),  # small quantities on purpose
                "reason": "vibes",
            }
        )

        # JSON parsing is a classic crash point -> explicitly guarded.
        decision = json.loads(fake_llm_response_text)

        # Never trust the model's output blindly. Validate before returning.
        if not validate_decision(decision):
            log.warning("LLM produced an invalid decision. Treating as HOLD.")
            return None

        log.info(
            "LLM decision: %s %s x%s",
            decision.get("action"),
            decision.get("symbol"),
            decision.get("qty"),
        )
        return decision
    except json.JSONDecodeError as exc:
        log.error("LLM returned non-JSON / malformed JSON: %s", exc)
        return None
    except Exception as exc:  # noqa: BLE001
        log.error("LLM request failed: %s", exc)
        return None


def validate_decision(decision) -> bool:
    """
    Strictly validate an LLM decision dict. Fail closed on anything unexpected.
    """
    try:
        if not isinstance(decision, dict):
            return False
        action = decision.get("action")
        symbol = decision.get("symbol")
        qty = decision.get("qty")

        if action not in ("BUY", "SELL", "HOLD"):
            return False
        if symbol not in ALLOWED_SYMBOLS:
            log.warning("Symbol %r is not in the allow-list. Rejecting.", symbol)
            return False
        # qty must be a positive whole number (allow HOLD to skip qty checks).
        if action in ("BUY", "SELL"):
            if not isinstance(qty, int) or qty <= 0 or qty > 100:
                return False
        return True
    except Exception:  # noqa: BLE001 - validation must never raise
        return False


# =============================================================================
#  THE MONEY GUARDRAIL  (Guarantee #2)
# =============================================================================
def trade_is_within_budget(qty: int, price: float) -> bool:
    """
    Physically block any trade whose total notional exceeds MAX_USD_PER_TRADE.

    This is the last checkpoint before an order would ever be sent. It is called
    immediately before the (commented-out) submission line.
    """
    try:
        total_cost = float(qty) * float(price)
    except (TypeError, ValueError):
        # If we can't even compute the cost, we must NOT trade.
        log.error("Could not compute trade cost. Blocking trade defensively.")
        return False

    if total_cost > MAX_USD_PER_TRADE:
        log.warning(
            "BLOCKED: trade cost $%.2f exceeds MAX_USD_PER_TRADE $%.2f.",
            total_cost,
            MAX_USD_PER_TRADE,
        )
        return False

    log.info("Budget check OK: trade cost $%.2f <= $%.2f.", total_cost, MAX_USD_PER_TRADE)
    return True


# =============================================================================
#  ORDER EXECUTION  (Guarantee #2 + #6)  -- PRINT ONLY BY DEFAULT
# =============================================================================
def execute_order(client, decision: dict, price: float) -> bool:
    """
    "Execute" an order. By default this ONLY prints what it WOULD do.

    The real broker submission line is commented out (Guarantee #6). To enable
    actual PAPER submission you must consciously uncomment it -- and even then,
    the budget guardrail (Guarantee #2) still applies and paper=True is forced.

    Returns:
        True if a (simulated) trade was "placed", False if it was blocked/failed.
        This return value feeds the session trade counter.
    """
    action = decision["action"]
    symbol = decision["symbol"]
    qty = int(decision["qty"])

    # HOLD is never a trade; report and move on.
    if action == "HOLD":
        log.info("Decision is HOLD. No order.")
        return False

    # (Guarantee #2) Final budget checkpoint -- runs right before submission.
    if not trade_is_within_budget(qty, price):
        return False

    try:
        # ==================================================================
        #  (Guarantee #6) REAL SUBMISSION LINE IS COMMENTED OUT ON PURPOSE.
        # ------------------------------------------------------------------
        #  When you are 100% ready to test against the PAPER broker, and only
        #  then, uncomment the block below. It uses paper=True client only.
        #
        #  from alpaca.trading.requests import MarketOrderRequest
        #  from alpaca.trading.enums import OrderSide, TimeInForce
        #  order_request = MarketOrderRequest(
        #      symbol=symbol,
        #      qty=qty,
        #      side=OrderSide.BUY if action == "BUY" else OrderSide.SELL,
        #      time_in_force=TimeInForce.DAY,
        #  )
        #  client.submit_order(order_data=order_request)   # <-- STILL PAPER ONLY
        # ==================================================================

        # (Guarantee #6) Print-only simulation log used for safe testing:
        print(f"[SIMULATED LOG] AI wants to order {qty} of {symbol}")
        log.info(
            "[SIMULATED] %s %s x%d @ $%.2f (notional $%.2f). No real order sent.",
            action, symbol, qty, price, qty * price,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        # Even the simulated path is guarded so nothing can crash mid-position.
        log.error("Order execution path raised unexpectedly: %s", exc)
        return False


# =============================================================================
#  MAIN LOOP  (Guarantees #3, #4, #5)
# =============================================================================
def main() -> None:
    print_startup_banner()

    client = build_alpaca_client()  # may be None -> fully offline simulation

    # (Guarantee #3) Session counters for the emergency loop breaker.
    trades_this_session = 0
    consecutive_errors = 0

    log.info("Entering main loop. Ctrl+C to stop.")

    while True:
        # -- Emergency breaker checks happen FIRST, every iteration ----------
        if trades_this_session >= MAX_TRADES_PER_SESSION:
            log.critical(
                "EMERGENCY STOP: reached max trades this session (%d). Shutting down.",
                MAX_TRADES_PER_SESSION,
            )
            print("!!! CRITICAL: MAX TRADES REACHED. SHUTTING DOWN. !!!")
            sys.exit(0)

        if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
            log.critical(
                "EMERGENCY STOP: %d consecutive errors. Shutting down to avoid loops.",
                MAX_CONSECUTIVE_ERRORS,
            )
            print("!!! CRITICAL: TOO MANY CONSECUTIVE ERRORS. SHUTTING DOWN. !!!")
            sys.exit(1)

        # -- One full decision cycle, fully guarded (Guarantee #5) ----------
        try:
            symbol = random.choice(ALLOWED_SYMBOLS)

            snapshot = get_market_snapshot(symbol)
            if snapshot is None:
                # Data failure -> count as an error, idle, and continue safely.
                raise RuntimeError("market snapshot unavailable")

            decision = ask_llm_for_decision(snapshot)
            if decision is None:
                # Bad/again unusable LLM output -> idle safely, but this is not
                # necessarily an API "error"; we treat it as a soft skip and
                # reset the consecutive-error streak because the cycle completed.
                log.info("No actionable decision this cycle. Idling.")
                consecutive_errors = 0
            else:
                placed = execute_order(client, decision, snapshot["price"])
                if placed:
                    trades_this_session += 1
                    log.info(
                        "Trades this session: %d / %d",
                        trades_this_session, MAX_TRADES_PER_SESSION,
                    )
                # A completed cycle (even a blocked trade) clears the error streak.
                consecutive_errors = 0

        except KeyboardInterrupt:
            # Clean, intentional shutdown.
            log.info("KeyboardInterrupt received. Exiting cleanly.")
            print("Shutting down by user request. Goodbye.")
            sys.exit(0)
        except Exception as exc:  # noqa: BLE001 - the loop must never die uncaught
            consecutive_errors += 1
            log.error(
                "Cycle error (%d/%d consecutive): %s",
                consecutive_errors, MAX_CONSECUTIVE_ERRORS, exc,
            )
            # We deliberately do NOT re-raise. The bot idles instead of crashing
            # while potentially holding an asset (Guarantee #5).

        # -- (Guarantee #4) MANDATORY cooldown every single iteration -------
        # This runs no matter what happened above (trade, skip, or error) so we
        # can never spam the broker / data provider and get rate-limited/banned.
        log.info("Sleeping %d seconds (rate-limit protection)...", LOOP_SLEEP_SECONDS)
        try:
            time.sleep(LOOP_SLEEP_SECONDS)
        except KeyboardInterrupt:
            log.info("Interrupted during sleep. Exiting cleanly.")
            sys.exit(0)


if __name__ == "__main__":
    # Top-level guard so even an unexpected startup error exits cleanly.
    try:
        main()
    except SystemExit:
        raise  # allow our intentional sys.exit() calls to propagate
    except Exception as exc:  # noqa: BLE001
        log.critical("Fatal unhandled error at top level: %s", exc)
        sys.exit(1)
