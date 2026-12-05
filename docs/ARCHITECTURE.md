# ARCHITECTURE.md — How the Trading Committee Is Built

> This describes the system **as it is now** (end of Level 6). Planned parts are marked *(planned, Level N)*.
> Coding rules: [SKILL.md](SKILL.md) · How to work: [INSTRUCTION.md](INSTRUCTION.md) · Build plan and progress: [../PLAN.md](../PLAN.md)

---

## 1. The system in one paragraph

A **CrewAI Flow** runs one US stock through two **crews** of AI agents:
- The **ResearchCrew** collects facts with tools and argues for and against buying.
- The **DecisionCrew** has a judge choose BUY, SELL or HOLD, and a risk reviewer that can veto it.

Then **plain Python** decides what really happens:
- it checks hard risk rules and sizes the order;
- it sends the order through **one order gate**, which asks a human to type `YES`;
- the order goes to an **Alpaca paper** account (fake money).

Every step is written to an **append-only audit log**. Any error ends in **HOLD**.

**Core principle: the AI suggests, Python acts.**

---

## 2. Big picture

```
            ┌────────────────────────────── main.py (CLI) ──────────────────────────────┐
            │  run TICKER --mode mock|dry_run|paper [--mock-buy] [--quiet] · kill · plot │
            └───────────────────────────────────┬───────────────────────────────────────┘
                                                │ builds broker (make_broker) + confirm (asks YES)
                                                ▼
┌──────────────────────────────── flow.py  TradingFlow(Flow[TradeState]) ───────────────────────────┐
│                                                                                                   │
│  @start research ──▶ @listen decide ──▶ @router check ──┬─ "trade" ──▶ place_trade ──┐            │
│   (ResearchCrew)     (DecisionCrew) ◀── "try_again" ────┤                            ├─▶ save_result│
│                         ▲  max 2 judge attempts         └─ "hold"  ──▶ skip_trade ───┘   (audit)  │
│                                                                                                   │
└───────┬──────────────────────┬───────────────────────────┬──────────────────────┬────────────────┘
        ▼                      ▼                           ▼                      ▼
   crew.py (AI)           risk.py (Python)        safety/order_gate.py      journal.py
   ResearchCrew           plan_trade              submit_if_safe            audit() → logs/audit.jsonl
   DecisionCrew           check_risk_rules        kill switch
        │                 shares_to_buy                 │
        ▼                      │                        ▼
   tools/, guardrails,         └──────────────▶   broker.py: Broker Protocol
   llm_factory / mock_llm                          FakeBroker | AlpacaPaperBroker
```

---

## 3. Layers and responsibilities

| Layer | Module(s) | One job | AI? |
|---|---|---|---|
| **Interface** | `main.py`, `__main__.py` | Parse the command, build dependencies, show results, ask for `YES` | No |
| **Workflow** | `flow.py` | Order of steps, branching, the capped retry loop, typed shared state | No (calls crews) |
| **AI crews** | `crew.py` + `config/agents.yaml`, `config/research_tasks.yaml`, `config/decision_tasks.yaml` | Build the agents and tasks from YAML; run them in order | **Yes** |
| **AI support** | `llm_factory.py`, `mock_llm.py` | Create the model (real OpenAI or the free fake) from settings | — |
| **Tools** | `tools/market_tools.py`, `tools/risk_tools.py` | Give agents exact data (prices, news) and a read-only risk check | No (called by AI) |
| **Output checks** | `guardrails.py`, `safety/fact_check.py` | Check every AI answer: shape, rules, invented numbers; fix low confidence to HOLD | No |
| **Rules** | `risk.py`, `safety/limits.py` | Hard limits, share counts, risk rules, order plans | No |
| **Action** | `safety/order_gate.py` | The only door to the broker; re-checks everything; kill switch | No |
| **Integration** | `broker.py` | Talk to Alpaca paper, or the in-memory fake | No |
| **Record** | `journal.py` | Append-only audit log | No |
| **Foundation** | `models.py`, `settings.py`, `errors.py`, `safety/sanitize.py` | Data types, config, errors, text cleaning | No |

Only **one layer uses AI**. Everything that has one correct answer is deterministic Python, which is cheaper, testable and safe.

---

## 4. Dependency direction (who may import whom)

```
main ──▶ flow ──▶ crew ──▶ tools, guardrails, llm_factory ──▶ mock_llm
           │        └────────────────────────────────────────┐
           ├──▶ risk ──▶ broker ──▶ safety/limits            │
           ├──▶ safety/order_gate ──▶ risk, broker           │
           └──▶ journal                                      ▼
                         (everything) ──▶ models ──▶ safety/sanitize
                         (everything) ──▶ settings, errors
```

**Rules:**
- **Imports point downwards only.** `models`, `settings` and `errors` import nothing above them, and there are no import cycles.
- **Only `safety/order_gate.py` calls `broker.submit_order()`.** A test searches the source code to prove it.
- **Crews read the broker, they never write to it.** `RiskRulesTool` only reads.
- **Prompts are not code.** Python never contains prompt text; YAML never contains logic.

---

## 5. One run, step by step (data flow)

| Step | Who | Reads | Writes to `TradeState` | Audit line |
|---|---|---|---|---|
| 0 | `main.run` | CLI args | — (builds broker, confirm, flow) | — |
| 1 `research` | ResearchCrew (AI) | ticker, broker shares | `current_shares`, `fact_sheet`, `bull`, `bear` | `run_started`, `research` |
| 2 `decide` | DecisionCrew (AI) | research as cleaned **text inputs**, reviewer feedback | `decision`, `review`, `judge_attempts` | `decide` |
| 3 `check` | Python router | decision, review, fresh broker data | `order` (an `OrderPlan`), `no_trade_reasons` | `check` |
| 4a `place_trade` | order gate | plan, broker, confirm | `order_result` | — |
| 4b `skip_trade` | — | — | — | — |
| 5 `save_result` | Python | whole state | — | `run_finished` |

On failure, the step writes `research_failed` or `decide_failed` and sets `state.error`, and the router chooses **HOLD**.

### Typed data passed between steps (all in `models.py`)
```
FactSheet ─┐
Case (bull)├─▶ Decision (BUY/SELL/HOLD + confidence + reasons) ─▶ RiskReview (approve/veto)
Case (bear)┘                                                         │
                                  Python: plan_trade ◀───────────────┘
                                          ▼
                                      OrderPlan (quantity, price, client_order_id) ─▶ OrderResult
```
The AI produces `FactSheet`, `Case`, `Decision` and `RiskReview`. **Only Python** produces `OrderPlan` and `OrderResult`. The AI never chooses the quantity, the price or the symbol.

### How the router decides (`TradingFlow._choose_path`)
1. Error or no valid decision → **hold**.
2. Judge said HOLD → **hold** (the risk review was already skipped by the `ConditionalTask`).
3. Reviewer vetoed:
   - first time → **try_again**: only the DecisionCrew runs again, with the reviewer's feedback. The research isn't paid for twice.
   - second time → **hold**.
4. `plan_trade` passes all rules → **trade**; otherwise **hold** with the reasons.

The judge only retries after a reviewer veto. A Python rule failure (market closed, limit reached) wouldn't change by asking the AI again.

---

## 6. Safety architecture (defence in depth)

```
News/data ─▶ [L1 clean inputs] ─▶ Agents ─▶ [L2 typed output] ─▶ [L3 guardrails + fact check]
          ─▶ [L4 AI risk reviewer] ─▶ [L5 hard Python rules] ─▶ [L6 order gate]
          ─▶ [L7 human YES] ─▶ Alpaca PAPER ─▶ [L8 audit log]          (kill switch: anywhere)
```

| Layer | Where in code | What it stops |
|---|---|---|
| L1 Clean inputs | `safety/sanitize.py` (`sanitize_headlines`, `wrap_news`, `clean_text`) | Prompt injection through news; braces in AI text |
| L2 Typed outputs | `models.py` + `output_pydantic` on every task | Answers in the wrong shape; unknown actions |
| L3 Guardrails | `guardrails.py`, `safety/fact_check.py` | Invented numbers, other tickers, quantities, SELL with no shares; low confidence → HOLD |
| L4 AI reviewer | `risk_review_task` (`ConditionalTask`) + `tools/risk_tools.RiskRulesTool` | A second opinion that can only veto |
| L5 Hard limits | `safety/limits.py` constants + `risk.check_risk_rules` | Oversized orders, non-whitelisted symbols, too many trades, daily loss, drawdown |
| L6 Order gate | `safety/order_gate.submit_if_safe` | Any order that fails a re-check with **fresh** data; duplicate orders (`client_order_id`) |
| L7 Human approval | `main.ask_to_place` / `ask_yes` | Any order without a typed `YES` |
| L8 Audit log | `journal.audit` → `logs/audit.jsonl` | Nothing hidden: every step of every run, HOLDs included |
| Kill switch | `order_gate.is_kill_switch_on` (`KILL_SWITCH` file or `TRADING_ENABLED=false`) | All orders; turns on automatically at max drawdown |
| Paper only | `limits.require_paper_env` (at startup and in the gate) + `paper=True` hard-coded | Any real-money trading |

**Order gate check order:** kill switch → paper env and `broker.is_paper` → drawdown → all risk rules (fresh data) → human YES → submit. It stops at the first failure, and any exception means no order.

---

## 7. Run modes

| Mode | AI | Broker | Orders | Cost |
|---|---|---|---|---|
| `mock` (default) | `MockLLM` (canned answers from `tests/fixtures/mock_answers/`) | `FakeBroker` (in memory) | Fake, after YES | Free |
| `mock --mock-buy` | Fake judge says BUY | `FakeBroker` | Fake, after YES | Free |
| `dry_run` | Real OpenAI | `FakeBroker` | Never (plan only) | Small |
| `paper` | Real OpenAI | `AlpacaPaperBroker` | Paper, after YES | Small |
| `paper --mock-buy` | Fake judge says BUY | `AlpacaPaperBroker` | Paper, after YES (demo) | Free (AI) |

Market data (yfinance prices, Finnhub or yfinance news) is **real** in every mode. Only the AI is faked.

---

## 8. Key design decisions (and why)

| Decision | Why | Trade-off |
|---|---|---|
| **Two crews + a Flow**, not one big crew | Retry only the decision part after a veto (saves credits); Python controls branching | More moving parts than one crew |
| **Sequential process**, not hierarchical | Steps have a fixed order; cheaper and predictable (no manager model) | Less flexible if agents grow |
| **One tasks YAML per crew** | `@CrewBase` links every task in its file to an agent of that crew | Two files instead of one |
| **Research passed as text inputs** between crews | Task `context` only works inside one crew | Text must be cleaned (`clean_text`) |
| **Hard limits as Python constants** | No prompt or setting can loosen them | Changing them needs a code change, on purpose |
| **`Broker` Protocol + `FakeBroker`** | Tests and mock mode need no network or keys (Liskov, Dependency Inversion) | Must keep both in sync with the Protocol |
| **`MockLLM` (a `BaseLLM` subclass)** | Real CrewAI runs, zero cost | Canned answers don't test prompt quality |
| **Append-only JSONL audit log**, no database | Simple, readable, one file | No queries; Level 8 reads the file |
| **Retry only after a reviewer veto**, max 2 judge attempts | A rule failure won't change by asking again; caps cost | — |
| **Kill switch inside `order_gate.py`** | Fewer files; it guards the only door | — |
| **`require_market_open` setting** | User's explicit request, for testing outside US hours | The one setting that can loosen a rule; keep it `true` by default |

---

## 9. Extension points (Open/Closed in practice)

| To add… | Do this | Don't touch |
|---|---|---|
| A new agent | YAML entry in `agents.yaml` + task in the right `*_tasks.yaml` + one `@agent`/`@task` method using `_build_agent`/`_build_task` + a mock answer file | The Flow |
| A new broker | A class that fits the `Broker` Protocol + one branch in `make_broker` | Risk rules, gate, Flow |
| A new data source | A plain function + a thin `@tool` wrapper in `tools/` | Crews (only the tool list) |
| A new risk rule | A check in `risk.py` (+ a constant in `limits.py`) + a test that tries to break it | The gate (it already calls `check_risk_rules`) |
| A new Flow path | A label in `@router(emit=[...])` + a `@listen(label)` step | The crews |
| A different model per agent | `llm.agent_models` in `settings.yaml` | Python |

---

## 10. Known design debt (honest list; fix only in a planned level)

- **Test helpers in production modules:** `market_tools` and `risk_tools` import `mock_llm` helpers (`tool_call_step`) to build mock tool steps. That's fine for a learning project, but ideally the mock wiring would live next to the tests.
- **The Flow creates the crews itself:** `TradingFlow` builds `ResearchCrew` and `DecisionCrew` directly. Tests swap the AI with `MockLLM` instead of injecting fake crews. A crew factory would be the next step if testing gets harder.
- **Guardrails re-read market data** for the fact check, which is cached in memory by `lru_cache` for the run.
- **"3 errors in one run → kill switch"** isn't built: runs are one ticker at a time so far.

---

## 11. Planned parts

- *(planned, Level 7)*: Python pre-filter (skip the AI when nothing changed), Python stop-loss / take-profit, an analyst as plain Python (`analyst_mode`), disk caching, a daily token budget guard.
- *(planned, Level 8)*: `evaluate.py`, a P&L report vs SPY, a decision-accuracy check, a rules-only baseline.

---

## 12. Folder map

```
crewai-trading/
├── README.md · AGENTS.md · CLAUDE.md · GEMINI.md · PLAN.md · pyproject.toml · .env.example
├── docs/            SKILL.md · ARCHITECTURE.md · INSTRUCTION.md
├── config/          agents.yaml · research_tasks.yaml · decision_tasks.yaml · settings.yaml
├── src/trading_crew/
│   ├── main.py  flow.py  crew.py  models.py  settings.py  errors.py
│   ├── llm_factory.py  mock_llm.py  guardrails.py  risk.py  broker.py  journal.py
│   ├── tools/       market_tools.py · risk_tools.py
│   └── safety/      limits.py · sanitize.py · fact_check.py · order_gate.py
├── levels/          level1_hello_crew.py · level2_tools.py   (learning scripts)
├── tests/           test_*.py · conftest.py · fixtures/mock_answers/*.txt
└── logs/            audit.jsonl   (git-ignored, created at run time)
```
