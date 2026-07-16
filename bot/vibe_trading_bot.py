#!/usr/bin/env python3
# =============================================================================
#  Vibe-Trading Bot  --  REAL EDITION (Paper by default, LIVE optional)
# =============================================================================
#
#  A REAL, end-to-end LLM ("vibe") trading bot for the Alpaca Markets API:
#    * REAL market data  (Alpaca market-data API)
#    * REAL AI decisions (an actual LLM analyzes the data and decides)
#    * REAL order submission (orders are genuinely placed on Alpaca)
#
#  The ONLY thing that is simulated by default is the MONEY: the bot trades on
#  the Alpaca PAPER account (fake cash, real everything-else). This is what you
#  asked for -- a real AI trading a small balance you can watch -- without you
#  needing a funded live brokerage account to try it.
#
#  ---------------------------------------------------------------------------
#  GOING LIVE (real money):
#  ---------------------------------------------------------------------------
#  There is a single switch: the TRADING_MODE env var (default "paper").
#  Set TRADING_MODE=live ONLY after you:
#    (a) opened + funded a real Alpaca account (KYC/bank transfer -- only YOU
#        can do this; it cannot be done from code), and
#    (b) understand this bot can and will LOSE real money.
#  Even in live mode, the $5 / trade cap and the loop breaker still apply.
#
#  Safety guardrails kept from the original design:
#    - MAX_USD_PER_TRADE cap enforced right before every order.
#    - Emergency breaker: quits after N trades or N consecutive errors.
#    - Mandatory cooldown every loop (rate-limit protection).
#    - Every external call wrapped in try/except; safe idle on error.
# =============================================================================

import os
import sys
import time
import json
import logging

# -----------------------------------------------------------------------------
#  CONFIG  (safety constants are hardcoded; only the mode is env-switchable)
# -----------------------------------------------------------------------------
MAX_USD_PER_TRADE = 5.00          # Never spend more than this per order.
MAX_TRADES_PER_SESSION = 10       # Hard stop after this many trades.
MAX_CONSECUTIVE_ERRORS = 3        # Hard stop after this many errors in a row.
LOOP_SLEEP_SECONDS = 60           # Mandatory cooldown each loop (rate-limit).

# The ONLY money switch. "paper" (default) = fake money. "live" = REAL money.
TRADING_MODE = os.environ.get("TRADING_MODE", "paper").strip().lower()
IS_PAPER = TRADING_MODE != "live"  # anything other than an explicit "live" => paper

# Symbols the bot is allowed to trade. Small + liquid on purpose.
ALLOWED_SYMBOLS = ("AAPL", "MSFT", "SPY", "KO", "T")

# LLM model used for decisions.
LLM_MODEL = os.environ.get("VIBE_LLM_MODEL", "gpt-4o-mini")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
)
log = logging.getLogger("vibe-bot")


# =============================================================================
#  STARTUP BANNER
# =============================================================================
def print_startup_banner() -> None:
    if IS_PAPER:
        mode_line = "!!! PAPER MODE -- REAL AI, REAL ORDERS, SIMULATED MONEY !!!"
    else:
        mode_line = "!!! LIVE MODE -- REAL MONEY IS AT RISK. YOU CAN LOSE IT. !!!"
    banner = f"""
********************************************************************************
*                                                                            *
*   {mode_line}
*                                                                            *
*   Max spend per trade : ${MAX_USD_PER_TRADE:.2f}
*   Max trades/session  : {MAX_TRADES_PER_SESSION}
*   Stop after errors   : {MAX_CONSECUTIVE_ERRORS} consecutive
*   Mode                : {"PAPER (fake money)" if IS_PAPER else "LIVE (REAL money)"}
*                                                                            *
********************************************************************************
"""
    print(banner)
    if not IS_PAPER:
        # Extra friction for live mode. This is intentional.
        log.critical("LIVE MODE ENABLED. Real money will be used.")
    log.info("Startup banner displayed. Mode=%s", "paper" if IS_PAPER else "live")


# =============================================================================
#  ALPACA CLIENTS (trading + market data)
# =============================================================================
def build_clients():
    """
    Build the Alpaca trading + data clients.

    Returns (trading_client, data_client). Either may be None if the SDK or
    credentials are missing, in which case the bot refuses to trade and idles
    (it will NOT fabricate fake data or fake fills anymore).
    """
    api_key = os.environ.get("ALPACA_API_KEY", "")
    api_secret = os.environ.get("ALPACA_SECRET_KEY", "")

    if not api_key or not api_secret:
        log.error(
            "ALPACA_API_KEY / ALPACA_SECRET_KEY are not set. "
            "Cannot connect to a real account. The bot will idle (no trading)."
        )
        return None, None

    try:
        from alpaca.trading.client import TradingClient
        from alpaca.data.historical import StockHistoricalDataClient
    except Exception as exc:  # noqa: BLE001
        log.error("alpaca-py SDK not installed (%s). Run: pip install alpaca-py", exc)
        return None, None

    try:
        trading_client = TradingClient(
            api_key=api_key,
            secret_key=api_secret,
            paper=IS_PAPER,  # <-- the single money switch, wired to TRADING_MODE
        )
        data_client = StockHistoricalDataClient(api_key=api_key, secret_key=api_secret)

        acct = trading_client.get_account()
        log.info(
            "Connected to Alpaca (%s). Account status=%s, buying_power=%s",
            "PAPER" if IS_PAPER else "LIVE",
            getattr(acct, "status", "?"),
            getattr(acct, "buying_power", "?"),
        )
        return trading_client, data_client
    except Exception as exc:  # noqa: BLE001
        log.error("Failed to connect to Alpaca (%s). The bot will idle.", exc)
        return None, None


# =============================================================================
#  REAL MARKET DATA
# =============================================================================
def get_market_snapshot(data_client, symbol: str) -> dict | None:
    """
    Fetch a REAL latest-trade snapshot for a symbol from Alpaca.

    Returns {"symbol", "price"} or None on any failure (bot idles on None).
    """
    if data_client is None:
        return None
    try:
        from alpaca.data.requests import StockLatestTradeRequest

        req = StockLatestTradeRequest(symbol_or_symbols=symbol)
        latest = data_client.get_stock_latest_trade(req)
        price = float(latest[symbol].price)
        if price <= 0:
            log.error("Got non-positive price for %s. Skipping.", symbol)
            return None
        log.info("Real market snapshot %s: $%.2f", symbol, price)
        return {"symbol": symbol, "price": price}
    except Exception as exc:  # noqa: BLE001
        log.error("Failed to fetch real market data for %s: %s", symbol, exc)
        return None


# =============================================================================
#  REAL LLM DECISION LAYER
# =============================================================================
def ask_llm_for_decision(snapshot: dict) -> dict | None:
    """
    Ask a REAL LLM to decide BUY / SELL / HOLD for the given snapshot.

    Uses OpenAI (OPENAI_API_KEY). Returns a validated decision dict or None.
    All network + JSON parsing is guarded so a failure -> safe idle.
    """
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        log.error("OPENAI_API_KEY not set. Cannot ask the AI. Idling this cycle.")
        return None

    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)

        # Force the model to return strict JSON we can validate.
        system = (
            "You are a cautious short-term trading assistant. "
            "Given a stock symbol and its latest price, respond with ONLY a JSON "
            "object of the form {\"action\": \"BUY\"|\"SELL\"|\"HOLD\", "
            "\"symbol\": string, \"qty\": integer, \"reason\": string}. "
            f"qty must keep total cost (qty*price) at or under ${MAX_USD_PER_TRADE:.2f}. "
            "Prefer HOLD when uncertain."
        )
        user = json.dumps({"symbol": snapshot["symbol"], "price": snapshot["price"]})

        resp = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
        )
        text = resp.choices[0].message.content
        decision = json.loads(text)  # JSON parse guarded by outer try

        if not validate_decision(decision):
            log.warning("LLM produced an invalid decision. Treating as HOLD.")
            return None

        log.info(
            "AI decision: %s %s x%s (%s)",
            decision.get("action"), decision.get("symbol"),
            decision.get("qty"), decision.get("reason", ""),
        )
        return decision
    except json.JSONDecodeError as exc:
        log.error("LLM returned malformed JSON: %s", exc)
        return None
    except Exception as exc:  # noqa: BLE001
        log.error("LLM request failed: %s", exc)
        return None


def validate_decision(decision) -> bool:
    """Strictly validate an LLM decision. Fail closed on anything unexpected."""
    try:
        if not isinstance(decision, dict):
            return False
        action = decision.get("action")
        symbol = decision.get("symbol")
        qty = decision.get("qty")
        if action not in ("BUY", "SELL", "HOLD"):
            return False
        if symbol not in ALLOWED_SYMBOLS:
            log.warning("Symbol %r not in allow-list. Rejecting.", symbol)
            return False
        if action in ("BUY", "SELL"):
            if not isinstance(qty, int) or qty <= 0 or qty > 100:
                return False
        return True
    except Exception:  # noqa: BLE001
        return False


# =============================================================================
#  MONEY GUARDRAIL
# =============================================================================
def trade_is_within_budget(qty: int, price: float) -> bool:
    """Block any trade whose total notional exceeds MAX_USD_PER_TRADE."""
    try:
        total_cost = float(qty) * float(price)
    except (TypeError, ValueError):
        log.error("Could not compute trade cost. Blocking defensively.")
        return False
    if total_cost > MAX_USD_PER_TRADE:
        log.warning(
            "BLOCKED: trade cost $%.2f exceeds MAX_USD_PER_TRADE $%.2f.",
            total_cost, MAX_USD_PER_TRADE,
        )
        return False
    log.info("Budget OK: $%.2f <= $%.2f.", total_cost, MAX_USD_PER_TRADE)
    return True


# =============================================================================
#  REAL ORDER EXECUTION  (now actually submits to Alpaca)
# =============================================================================
def execute_order(trading_client, decision: dict, price: float) -> bool:
    """
    Submit a REAL order to Alpaca (paper or live per TRADING_MODE).

    Returns True if an order was submitted, False if blocked/failed/HOLD.
    """
    action = decision["action"]
    symbol = decision["symbol"]
    qty = int(decision["qty"])

    if action == "HOLD":
        log.info("Decision is HOLD. No order.")
        return False

    if trading_client is None:
        log.error("No trading client (not connected). Cannot place order. Idling.")
        return False

    # Final budget checkpoint -- runs right before submission.
    if not trade_is_within_budget(qty, price):
        return False

    try:
        from alpaca.trading.requests import MarketOrderRequest
        from alpaca.trading.enums import OrderSide, TimeInForce

        order_request = MarketOrderRequest(
            symbol=symbol,
            qty=qty,
            side=OrderSide.BUY if action == "BUY" else OrderSide.SELL,
            time_in_force=TimeInForce.DAY,
        )
        # REAL submission. On paper account => fake money; on live => REAL money.
        order = trading_client.submit_order(order_data=order_request)
        log.info(
            "ORDER SUBMITTED (%s): %s %s x%d @~$%.2f | id=%s status=%s",
            "PAPER" if IS_PAPER else "LIVE",
            action, symbol, qty, price,
            getattr(order, "id", "?"), getattr(order, "status", "?"),
        )
        print(f"[ORDER] {action} {qty} {symbol} (~${qty*price:.2f}) submitted to "
              f"{'PAPER' if IS_PAPER else 'LIVE'} account.")
        return True
    except Exception as exc:  # noqa: BLE001
        log.error("Order submission failed: %s", exc)
        return False


# =============================================================================
#  MAIN LOOP
# =============================================================================
def main() -> None:
    print_startup_banner()

    trading_client, data_client = build_clients()

    trades_this_session = 0
    consecutive_errors = 0

    log.info("Entering main loop. Ctrl+C to stop.")

    while True:
        if trades_this_session >= MAX_TRADES_PER_SESSION:
            log.critical("EMERGENCY STOP: max trades (%d) reached.", MAX_TRADES_PER_SESSION)
            print("!!! CRITICAL: MAX TRADES REACHED. SHUTTING DOWN. !!!")
            sys.exit(0)
        if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
            log.critical("EMERGENCY STOP: %d consecutive errors.", MAX_CONSECUTIVE_ERRORS)
            print("!!! CRITICAL: TOO MANY CONSECUTIVE ERRORS. SHUTTING DOWN. !!!")
            sys.exit(1)

        try:
            import random  # only for choosing which symbol to look at this cycle
            symbol = random.choice(ALLOWED_SYMBOLS)

            snapshot = get_market_snapshot(data_client, symbol)
            if snapshot is None:
                raise RuntimeError("market snapshot unavailable")

            decision = ask_llm_for_decision(snapshot)
            if decision is None:
                log.info("No actionable decision this cycle. Idling.")
                consecutive_errors = 0
            else:
                placed = execute_order(trading_client, decision, snapshot["price"])
                if placed:
                    trades_this_session += 1
                    log.info("Trades this session: %d / %d",
                             trades_this_session, MAX_TRADES_PER_SESSION)
                consecutive_errors = 0

        except KeyboardInterrupt:
            log.info("KeyboardInterrupt. Exiting cleanly.")
            print("Shutting down by user request. Goodbye.")
            sys.exit(0)
        except Exception as exc:  # noqa: BLE001
            consecutive_errors += 1
            log.error("Cycle error (%d/%d): %s",
                      consecutive_errors, MAX_CONSECUTIVE_ERRORS, exc)

        log.info("Sleeping %d seconds (rate-limit protection)...", LOOP_SLEEP_SECONDS)
        try:
            time.sleep(LOOP_SLEEP_SECONDS)
        except KeyboardInterrupt:
            log.info("Interrupted during sleep. Exiting cleanly.")
            sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        log.critical("Fatal unhandled error at top level: %s", exc)
        sys.exit(1)
