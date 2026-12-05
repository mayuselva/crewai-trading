# AI Stock Trading Committee (CrewAI)

A multi-agent AI system where a "committee" of AI agents studies one US stock and suggests **BUY, SELL or HOLD**. Orders go to an **Alpaca paper trading** account (fake money).

> ⚠️ **Learning project. Paper trading only. Not financial advice.** The code refuses to run unless `ALPACA_PAPER=true`.

---

## How it works

```
ResearchCrew (AI)                      DecisionCrew (AI)                    Python (no AI)
Data Analyst ─▶ Bull ─▶ Bear  ───────▶ Judge ─▶ Risk Reviewer  ───────▶ risk rules ─▶ order gate ─▶ YES? ─▶ Alpaca PAPER
(prices, news   (case    (case          (BUY/SELL/  (can veto;          (sizes the    (re-checks
 via tools)      for)     against)       HOLD)       1 retry)            order)        everything)
                                   ── all wired together by a CrewAI Flow, every step saved to logs/audit.jsonl ──
```

- **The AI suggests, Python acts.** Agents only give an action, a confidence and reasons. Python chooses the quantity and checks hard limits. A human types `YES` before any order.
- **Any error means HOLD.** A failed check, missing data or an AI error never leads to a trade.
- **Cheap by design.** Mock mode (fake AI) costs nothing. Real runs use `gpt-4o-mini` with token caps.

The full design is in **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

---

## CrewAI ideas shown

| Idea | Where |
|---|---|
| Agent, Task, Crew, LLM | `levels/level1_hello_crew.py`, `crew.py` |
| Tools (`@tool`, `BaseTool`) | `tools/market_tools.py`, `tools/risk_tools.py` |
| Sequential process, task context, YAML + `@CrewBase` | `crew.py`, `config/*.yaml` |
| Typed outputs (`output_pydantic`) and guardrails | `models.py`, `guardrails.py` |
| `ConditionalTask` | `crew.py` (risk review runs only for BUY/SELL) |
| Flow: `@start`, `@listen`, `@router`, typed state, capped loop | `flow.py` |
| Custom LLM (`BaseLLM`) for free mock mode | `mock_llm.py` |

---

## Setup (Windows)

```cmd
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
```
Then fill in `.env`:

| Key | Needed for |
|---|---|
| `OPENAI_API_KEY` | `dry_run` and `paper` modes (real AI) |
| `FINNHUB_API_KEY` | News (optional; set `news.source` in `config/settings.yaml`) |
| `ALPACA_API_KEY`, `ALPACA_SECRET_KEY` | `paper` mode |
| `ALPACA_PAPER=true` | Always (the program won't start without it) |
| `TRADING_ENABLED` | `false` blocks all orders |

Never commit `.env`; it's git-ignored.

---

## Commands

```cmd
:: Free (no OpenAI credit)
python -m trading_crew run AAPL                       :: mock: fake AI + fake broker
python -m trading_crew run AAPL --mock-buy            :: fake judge says BUY: practise the order steps
python -m trading_crew run AAPL --quiet               :: hide the agents' step-by-step output
python -m trading_crew plot                           :: draw the Flow as a web page
python levels/level1_hello_crew.py                    :: Level 1 learning script
python levels/level2_tools.py --ticker AAPL           :: Level 2: tools with real market data

:: Uses OpenAI credit (one ticker at a time)
python -m trading_crew run AAPL --mode dry_run        :: real AI, never places an order
python -m trading_crew run AAPL --mode paper          :: real AI + Alpaca paper (asks YES)

:: Alpaca paper demo with the fake AI (free AI, real paper order after YES)
python -m trading_crew run AAPL --mode paper --mock-buy

:: Kill switch
python -m trading_crew kill                           :: block all orders
python -m trading_crew unkill                         :: allow orders again (asks YES)

:: Tests and checks
pytest                                                :: all offline tests (free)
pytest -m live -s                                     :: read-only check of your Alpaca keys
ruff check . && ruff format .
```
Allowed symbols: `AAPL, MSFT, NVDA, AMZN, GOOGL, SPY`. Every run is saved in `logs/audit.jsonl`.

### Run modes
| Mode | AI | Broker | Cost |
|---|---|---|---|
| `mock` (default) | Fake (canned answers) | In-memory fake | Free |
| `dry_run` | Real OpenAI | Fake, no orders | A few cents at most |
| `paper` | Real OpenAI | Alpaca paper (YES required) | A few cents at most |

Market data (prices, news) is real in every mode.

---

## Safety (defence in depth)

1. News is cleaned and marked as untrusted (prompt-injection defence).
2. Every AI answer is a typed Pydantic object.
3. Guardrails reject invented numbers, other tickers and quantities. Low confidence becomes HOLD.
4. An AI risk reviewer can veto.
5. Hard Python limits apply: symbol whitelist, 10% max position, max order value, 3 trades a day, daily-loss and drawdown stops.
6. One order gate is the only code that can place an order, and it re-checks with fresh data.
7. A human types `YES`.
8. An append-only audit log records every run.

A kill switch can stop everything.

---

## Project status

Built level by level (see **[PLAN.md](PLAN.md)** for the plan and progress tracker):
- ✅ Levels 1–6: agents, tools, a multi-agent crew, typed outputs and guardrails, risk review and paper trading, Flows and the audit log.
- ⬜ Level 7: save credits. Level 8: measure results.

---

## Docs

| File | For | What |
|---|---|---|
| [PLAN.md](PLAN.md) | Everyone | Level plan, progress tracker, interview notes |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Everyone | System design, data flow, safety layers, design decisions |
| [docs/SKILL.md](docs/SKILL.md) | Contributors / AI | Senior-architect coding standards: SOLID, DRY, testing, cost |
| [docs/INSTRUCTION.md](docs/INSTRUCTION.md) | Contributors / AI | How to work: level workflow, review, commits |
| [AGENTS.md](AGENTS.md) | AI assistants | Rules every AI assistant follows |
| [CLAUDE.md](CLAUDE.md) · [GEMINI.md](GEMINI.md) | Claude Code · Gemini CLI | Entry points that import AGENTS.md |
