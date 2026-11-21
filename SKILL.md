# SKILL.md — Senior Engineer Coding Standards for This Project

> Every AI assistant (Claude, Gemini, or any other) must follow these rules when writing or changing code in this project.
> The goal: code that is **clean, reusable, not repeated, efficient, tested and cheap to run**, while staying **easy for a learner to read**.

---

## 1. The golden rules (short version)

1. **Don't repeat yourself (DRY).** If the same logic appears twice, move it into one function or class and reuse it.
2. **One job per function, class and file.** Small, focused pieces.
3. **Typed everything.** Type hints on every function; Pydantic models for data passed between parts.
4. **Config, not hard-coding.** Models, tickers, thresholds and limits live in `config/settings.yaml`. Prompts live in `config/agents.yaml` and `config/tasks.yaml`.
5. **AI only for judgement.** Anything with one correct answer is plain Python.
6. **Testable by design.** Pass dependencies in (broker, settings, crews) so tests can swap in fakes.
7. **Simple beats clever.** The user is learning. Readable code wins over short code.
8. **Fail safe.** Errors → log + HOLD. Never trade on an error.

---

## 2. SOLID, explained for this project

| Principle | Meaning in plain words | Example here |
|---|---|---|
| **S — Single Responsibility** | Each class/module does one thing. | `risk.py` only checks rules and sizes trades. `broker.py` only talks to the broker. `crew.py` only builds crews. |
| **O — Open/Closed** | Add new features by adding code, not by editing working code. | A new news source = a new class implementing `NewsSource`, no change to callers. A new agent = new YAML entry + one `@agent` method. |
| **L — Liskov Substitution** | Any implementation of an interface must work wherever the interface is used. | `FakeBroker` and `AlpacaPaperBroker` both implement `Broker`, so the Flow works with either. |
| **I — Interface Segregation** | Keep interfaces small; don't force classes to have methods they don't need. | Separate `PriceSource` and `NewsSource`, instead of one giant `DataProvider`. |
| **D — Dependency Inversion** | High-level code depends on interfaces, not concrete classes. Pass dependencies in. | `TradingFlow(broker: Broker, settings: Settings, crews: CrewFactory)`; tools receive the broker through their constructor. |

Use `typing.Protocol` or `abc.ABC` for interfaces such as `Broker`, `PriceSource`, `NewsSource`.

Don't over-engineer: create an interface only when there are (or will soon be) two implementations, e.g. real vs fake. One implementation → just a class.

---

## 3. Reuse and no repeated code

- **One place for each thing:**
  - LLM creation → one `llm_factory` function (`make_llm(agent_name)`), reading `settings.yaml`.
  - Settings → one `Settings` Pydantic model, loaded once (`get_settings()`, cached with `functools.lru_cache`).
  - Logging setup → one `get_logger(name)` helper.
  - Data caching → one cache helper/decorator, used by all data functions.
  - Pydantic models → all in `models.py`.
  - Risk rules → all in `risk.py`. Tools call these functions; they never copy the logic.
- **Tools wrap functions, they don't contain logic.** The real work is in a plain function (e.g. `compute_price_summary()`); the `@tool` just calls it. Then the Flow, tests and tools all share the same code.
- **Agents and tasks follow one pattern.** If several `@agent` methods look the same, use a small helper like `_build_agent(name, tools=None)`.
- **Prompts are not duplicated in code.** Text belongs in YAML.
- **Shared test data** lives in `tests/fixtures/` and `conftest.py` fixtures, not copied into each test.
- Before writing a new function, **search the codebase** for an existing one that does the same thing.

---

## 4. Code style

- Python 3.11+, PEP 8, formatted with `ruff format`, linted with `ruff check`.
- Names say what things are: `shares_to_buy`, not `calc2`. Booleans read like questions: `is_market_open`.
- Functions: aim for under ~30 lines and at most ~4 parameters (group more into a Pydantic model).
- No magic numbers: put them in `settings.yaml` or a named constant.
- Docstring on every public function and every tool (for tools, the docstring is the AI's instructions, so write it carefully).
- Comments explain **why**, not what. For new CrewAI ideas, add a short "Learning note:" comment.
- Use `pathlib.Path` for paths, f-strings for text, `logging` (not `print`) except in the CLI and learning scripts.
- Imports: standard library, then third party, then project, in separate groups.
- No unused code, no commented-out blocks, no wildcard imports.

---

## 5. Error handling

- Catch specific exceptions (`requests.RequestException`, `DataError`), not bare `except:`.
- Define a few project exceptions in one place (`errors.py`): `DataError`, `BrokerError`, `BudgetExceeded`.
- At the top of each ticker run: catch, log with context (ticker, step), and return HOLD.
- Never swallow errors silently; always log them.
- Validate inputs at the edges (CLI arguments, API responses, AI outputs via Pydantic).

---

## 6. Efficiency

- **Network:** cache API results (prices daily, company data weekly, news a few hours). Fetch each thing once per run and pass it along.
- **Data:** use pandas vectorised operations, not Python loops over rows.
- **AI calls (credits):** see section 7.
- **Don't optimise early:** make it work, measure, then speed up the slow part.

---

## 7. Credit-aware AI use (budget is about $3 of OpenAI credit)

- Plain Python for: data fetching, indicators, scoring, risk rules, share counts, placing orders, logging, reports.
- AI for: arguing a case, weighing evidence, reviewing reasoning.
- Default model `openai/gpt-4o-mini` (or the cheapest current mini model), from `settings.yaml`.
- Every `LLM` has `max_tokens`; every agent has `max_iter` (2–3) and `allow_delegation=False`; `memory=False` unless a level needs it.
- Keep prompts small: short fact sheets, rounded numbers, max 5 headlines, tools return short text.
- Pass facts in through task inputs/context instead of making agents call tools again.
- Every loop or retry has a hard cap. `guardrail_max_retries=1`.
- Prefer **fixing output in code** (guardrail returns a repaired value) over asking the AI again.
- Skip the AI when there is nothing to decide (pre-filter, Level 7) and cache decisions.
- **Mock mode by default** in development and tests. Real API calls only to demonstrate a level, one ticker at a time.
- Log `token_usage` after each real run.

---

## 8. Testing

- `pytest`. Tests live in `tests/`, named `test_<module>.py`.
- Every plain Python function gets unit tests, including edge cases (zero cash, missing data, empty news).
- Crews and Flows are tested with **fake crews and `FakeBroker`**: no network, no cost.
- Tests that need the internet or real keys are marked `@pytest.mark.live` and skipped by default.
- One behaviour per test; clear names like `test_low_confidence_buy_becomes_hold`.
- A level is not done until its tests pass.

---

## 9. Security

- Keys only in `.env` (git-ignored). Commit `.env.example` with empty values.
- Never log or print keys, full request headers or account numbers.
- Paper trading only; enforce `ALPACA_PAPER=true` in code.

---

## 9a. Money-safety code rules

- **Suggest vs act:** AI output is a suggestion object; only `safety/order_gate.py` turns it into an order.
- **Hard limits as constants** in `safety/limits.py`; config can tighten, never loosen (`effective = min(hard, configured)`).
- **Whitelists over blacklists:** allowed symbols, actions and order types are listed explicitly; everything else is rejected.
- **Validate at every boundary:** API responses, AI outputs (Pydantic + guardrails + fact check), CLI input.
- **Re-check right before acting:** fetch fresh account data inside the order gate; don't trust values from earlier in the run.
- **Idempotent orders:** `client_order_id = f"{ticker}-{yyyymmdd}"`; one order per ticker per day.
- **Fail closed:** any exception or unknown state returns HOLD. Never `except: pass`.
- **Untrusted text** (news, AI output) is never executed, never used as a symbol or quantity, and is sanitized before going into prompts.
- **Every safety rule has a test that tries to break it.** Never skip, weaken or delete a safety test.
- **Audit everything** to the append-only audit log.

---

## 10. CrewAI-specific practices

- Agents = who (role, goal, backstory) in `agents.yaml`. Tasks = what, in 5 parts (CONTEXT, INPUTS, STEPS, OUTPUT, GUARDRAILS) in `tasks.yaml`.
- Every AI task uses `output_pydantic`; keep those models flat and small, with `Field(description=...)`.
- Use `context=[...]` to pass only the results a task needs (fewer tokens).
- `@tool` for simple stateless tools; `BaseTool` when the tool needs state (broker) or a typed input schema.
- Tools never place orders.
- Use Flows for control (branching, loops, Python steps); Crews for agent collaboration.
- No literal `{` `}` in YAML except placeholders.
- Pin the CrewAI version and check the installed version's docs for exact API names.

---

## 11. Before you finish any change (checklist)

- [ ] No duplicated logic; reused existing helpers.
- [ ] Type hints and docstrings present.
- [ ] No hard-coded models, keys, thresholds or prompts in Python.
- [ ] `ruff check` and `ruff format` clean.
- [ ] Tests added/updated and `pytest` passes (offline).
- [ ] No unnecessary AI calls; caps and `max_tokens` set.
- [ ] No safety check weakened; new risky paths go through the order gate; safety tests pass.
- [ ] New CrewAI idea explained to the user in simple words.
- [ ] Progress tracker in PLAN.md updated.
- [ ] Level Review shown and **waiting for the user's approval** before the next level.
- [ ] CLAUDE.md and GEMINI.md still match (if either changed).
