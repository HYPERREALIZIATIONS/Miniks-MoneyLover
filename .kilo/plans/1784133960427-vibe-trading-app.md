# Vibe-Trading — Implementation Plan

Personal AI trading-agent web app. Describe a trading idea in plain English; a
LangGraph "swarm" researches it, generates a formal strategy, backtests it on
historical data across markets, shows performance metrics, and exports the
strategy to TradingView (Pine Script v5), MetaTrader 5 (MQL5), and JSON — one
click each. UI streams live agent reasoning.

## Locked Decisions

- **LLM / Orchestration:** OpenAI models via LangGraph (async streaming).
- **Market data (free):** `yfinance` (US + international stocks, forex proxies,
  some futures) and `ccxt` (crypto), behind a pluggable provider interface.
- **News/sentiment:** Backtests use price-based proxies (volume spikes,
  momentum, volatility). Live/recent news sentiment shown as UI context only —
  never used in the backtest signal. This limitation is stated clearly in the UI.
- **Strategy representation:** Constrained JSON DSL over a fixed indicator
  library. Single source of truth compiled to backtester + all exporters.
- **Backtest engine:** `backtesting.py` (DSL compiled to a `Strategy` subclass).
- **Swarm:** 5-agent LangGraph pipeline — Interpreter → Researcher →
  Strategy Architect → Backtest Analyst → Optimizer/Critic. All stream events.
- **Backend:** FastAPI + WebSockets for live agent events.
- **Storage:** SQLite via SQLModel/SQLAlchemy.
- **Frontend:** Vite + React + TypeScript + Tailwind + shadcn/ui;
  TradingView lightweight-charts + Recharts.
- **Packaging:** Docker Compose (primary) + documented local venv/npm scripts;
  `.env` for `OPENAI_API_KEY`.
- **Execution scope:** Backtest + export only. No live/paper trading. Single
  user, no auth (localhost).
- **Export targets:** Pine Script v5, MQL5 Expert Advisor, raw JSON DSL.

## Constraints & Risks (read before building)

- **DSL bounds expressiveness.** Only ideas expressible via supported indicators
  and conditions can be backtested/exported. The Strategy Architect must map the
  idea onto the DSL and the UI must surface unsupported requests gracefully.
- **Free data has gaps.** Intraday history is limited (yfinance ~60 days for
  1m/5m), and true international futures history is sparse. Validate symbol +
  timeframe availability before backtest; return actionable errors.
- **Export fidelity.** Pine and MQL5 have different execution/bar-close and
  order semantics. Exporters target parity for the supported DSL subset only;
  document known divergences. Compiled scripts must be syntactically valid.
- **News in backtests is approximated**, not real. Keep the UI honest.
- **Look-ahead / survivorship bias.** Ensure indicators use only past bars;
  apply fees + slippage in backtests; note delisting/survivorship caveats.
- **Determinism.** Persist the exact strategy JSON, data window, and params so a
  run is reproducible and exports match what was tested.

## Repository Layout

```
/                       repo root
  docker-compose.yml
  .env.example          OPENAI_API_KEY, ports, model name
  README.md             setup: Docker + local
  backend/
    pyproject.toml / requirements.txt
    Dockerfile
    app/
      main.py           FastAPI app + WS + REST routes
      config.py         settings (env), model selection
      db.py             SQLModel engine/session
      models.py         Session, Strategy, BacktestRun, Export tables
      ws.py             WebSocket manager + event schema
      dsl/
        schema.py       Pydantic models for the JSON DSL + JSON Schema
        indicators.py   supported indicator registry + params
        validate.py     semantic validation of a DSL doc
      data/
        base.py         DataProvider interface
        yf_provider.py  stocks/forex/futures via yfinance
        ccxt_provider.py crypto via ccxt
        registry.py     asset-class -> provider routing, symbol resolution
        news.py         live/recent sentiment (context only)
      backtest/
        compiler.py     DSL -> backtesting.py Strategy
        engine.py       run backtest, collect metrics/trades/equity
        metrics.py      derived metrics + serialization
      agents/
        graph.py        LangGraph state graph wiring the 5 agents
        state.py        shared graph state (TypedDict/Pydantic)
        interpreter.py
        researcher.py
        architect.py
        analyst.py
        optimizer.py
        events.py       maps agent steps -> WS events
        prompts/        prompt templates per agent
      export/
        pine.py         DSL -> Pine Script v5
        mql5.py         DSL -> MQL5 Expert Advisor
        json_export.py  DSL -> pretty JSON
        base.py         exporter interface + shared helpers
  frontend/
    Dockerfile
    package.json, vite.config.ts, tailwind.config.js, tsconfig.json
    src/
      main.tsx, App.tsx
      lib/api.ts        REST client
      lib/ws.ts         WS client + event types
      components/       shadcn/ui-based components
        IdeaInput.tsx
        AgentTimeline.tsx    live agent thoughts/status
        StrategyView.tsx     rendered DSL + editable params
        MetricsPanel.tsx     Sharpe, drawdown, win rate, etc.
        EquityChart.tsx      lightweight-charts equity/price
        TradesTable.tsx
        NewsContext.tsx      live sentiment (context-only badge)
        ExportBar.tsx        one-click Pine/MQL5/JSON
      pages/Dashboard.tsx
      types/dsl.ts, types/metrics.ts
```

## Strategy DSL (v1 shape)

```jsonc
{
  "name": "Tesla RSI dip + EV momentum",
  "market": { "asset_class": "stock", "symbol": "TSLA", "exchange": null },
  "timeframe": "1d",
  "backtest": { "start": "2020-01-01", "end": "2024-12-31",
                "cash": 10000, "commission_pct": 0.001, "slippage_pct": 0.0005 },
  "indicators": [
    { "id": "rsi14", "type": "RSI", "params": { "period": 14, "source": "close" } },
    { "id": "vol_ma", "type": "SMA", "params": { "period": 20, "source": "volume" } }
  ],
  "entry": { "all": [
    { "lhs": "rsi14", "op": "<", "rhs": 35 },
    { "lhs": "volume", "op": ">", "rhs": { "ref": "vol_ma", "mult": 1.5 } }
  ]},
  "exit": { "any": [
    { "lhs": "rsi14", "op": ">", "rhs": 60 }
  ]},
  "risk": { "position_pct": 100, "stop_loss_pct": 8, "take_profit_pct": 15,
            "direction": "long" }
}
```

- Supported indicators (v1): SMA, EMA, RSI, MACD, Bollinger Bands, ATR,
  Stochastic, volume/volume-MA, price/close crossovers. News-proxy conditions map
  to volume-spike / momentum / volatility (ATR) thresholds.
- Condition tree supports `all`/`any` nesting, comparison ops, crossover ops
  (`crosses_above`/`crosses_below`), and indicator-to-indicator/value refs.
- `schema.py` provides Pydantic models; export a JSON Schema for the frontend and
  to constrain the Architect agent output (structured output / tool schema).

## Agent Swarm (LangGraph)

Shared state carries: raw idea, parsed intent, research notes + news context,
draft DSL, validation errors, backtest metrics, critique, iteration count.

1. **Interpreter** — plain English → structured intent (symbol/asset class,
   timeframe, indicators implied, direction, risk hints). Resolves ambiguous
   symbols; flags unsupported asks.
2. **Researcher** — instrument/market context + live news sentiment (context
   only). Confirms data availability via the data layer.
3. **Strategy Architect** — emits DSL JSON (structured output constrained to the
   schema). Runs `dsl/validate.py`; repairs on validation error.
4. **Backtest Analyst** — invokes backtest engine; interprets metrics into
   plain-English findings.
5. **Optimizer/Critic** — proposes parameter/rule refinements; may loop back to
   Architect (bounded iterations, e.g. max 2) or finish.

Every node emits WS events: `agent_started`, `agent_thought` (token/step
stream), `tool_call`, `tool_result`, `strategy_updated`, `backtest_progress`,
`backtest_complete`, `agent_finished`, `error`. Support run cancellation via WS.

## Backtest & Metrics

- Compile DSL → `backtesting.py` Strategy: build indicators, evaluate condition
  tree per bar (past-bar only), apply entries/exits, stop-loss/take-profit, fees
  and slippage.
- Metrics returned: total/annualized return, Sharpe, Sortino, max drawdown, win
  rate, profit factor, # trades, avg trade, exposure, equity curve series, and
  the trade list. Persist all to `BacktestRun`.

## Exporters (from DSL)

- **Pine v5:** `//@version=5` `strategy(...)`, indicator built-ins
  (`ta.rsi`, `ta.sma`, etc.), condition tree → booleans, `strategy.entry/exit`
  with SL/TP. Must be paste-ready valid Pine.
- **MQL5 EA:** `OnInit`/`OnTick`, indicator handles (`iRSI`, `iMA`, ...),
  condition evaluation, `CTrade` for orders + SL/TP. Must compile-clean in
  MetaEditor for the supported subset.
- **JSON:** pretty-printed DSL document.
- Each exporter has golden-file tests; document semantic divergences vs the
  Python backtest.

## API Surface (FastAPI)

- `POST /api/sessions` — create session from an idea; returns session id.
- `WS /ws/sessions/{id}` — stream agent events; accepts cancel messages.
- `GET /api/sessions/{id}` — session + latest strategy + latest run.
- `POST /api/sessions/{id}/backtest` — re-run with edited params.
- `GET /api/sessions/{id}/export/{format}` — `pine|mql5|json` download.
- `GET /api/symbols/resolve?q=` — symbol/asset-class resolution + availability.
- `GET /api/news?symbol=` — live sentiment (context only).

## Frontend UX

- Single dashboard: idea input → live **AgentTimeline** (streamed thoughts per
  agent with status chips) → **StrategyView** (rendered DSL, editable params,
  re-run) → **MetricsPanel** + **EquityChart** + **TradesTable** →
  **NewsContext** (clearly badged "context only, not in backtest") →
  **ExportBar** (Pine / MQL5 / JSON one-click download).
- Loading/streaming states, cancel button, and clear error surfaces for
  unsupported ideas or unavailable data.

## Build Order (ordered tasks)

1. **Scaffold repo:** backend + frontend skeletons, `docker-compose.yml`,
   `.env.example`, README (Docker + local), health-check endpoint, WS echo, and a
   React page that connects to the WS. Verify `docker compose up` and local
   scripts both serve UI + API.
2. **DSL:** Pydantic schema, indicator registry, JSON Schema export, semantic
   validator. Unit tests with valid/invalid docs.
3. **Data layer:** provider interface + yfinance + ccxt + registry/symbol
   resolution + availability checks + news (context). Tests with mocked/live
   smoke fetches for one symbol per asset class.
4. **Backtest engine:** DSL→Strategy compiler, engine, metrics serialization.
   Tests on a hand-written DSL with a known dataset; assert metric fields and
   no look-ahead.
5. **Exporters:** Pine, MQL5, JSON from the same DSL; golden-file tests; validate
   Pine/MQL5 syntax for the sample strategy.
6. **Agent graph:** 5 nodes, shared state, structured Architect output bound to
   the schema, bounded optimizer loop, event emission. Test end-to-end on a
   sample idea (mock LLM where possible).
7. **API + WS wiring:** sessions, streaming, re-run, export, symbols, news;
   persist sessions/strategies/runs/exports to SQLite; cancellation.
8. **Frontend:** IdeaInput, AgentTimeline (WS), StrategyView (edit+rerun),
   MetricsPanel, EquityChart, TradesTable, NewsContext, ExportBar; wire to API.
9. **Polish & docs:** error states, empty/loading states, README setup + example
   ideas + documented limitations (news proxy, data gaps, export divergences).

## Validation Plan

- **Backend unit tests:** DSL validation, indicator computation, compiler
  correctness (no look-ahead), metrics, each exporter (golden files).
- **Data smoke tests:** fetch one symbol per asset class (stock/crypto/forex/
  future) at a valid timeframe; assert non-empty OHLCV.
- **Export syntax checks:** Pine sample reviewed against v5 rules; MQL5 sample
  structured for clean MetaEditor compile; JSON round-trips through the schema.
- **End-to-end manual script:** run the sample idea ("buy Tesla when RSI is low
  and there's good news about EVs") from idea → streamed agents → strategy →
  backtest metrics → all three exports download and open.
- **Reproducibility check:** same session id re-exports identical files matching
  the tested strategy JSON.

## Explicit Non-Goals (v1)

- No live/paper trading, broker connections, or order execution.
- No real historical-news-driven backtest signal (proxies only).
- No authentication / multi-user (localhost, single user).
- No guaranteed indicator coverage beyond the v1 registry.

## Open Items (safe defaults chosen; revisit if desired)

- Default OpenAI model name (set via `.env`; pick a current cost/quality
  balance at implementation time).
- Max optimizer iterations (default 2) and per-run cost guardrails.
- Exact v1 indicator list may expand during build if trivially supported.
