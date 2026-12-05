# SKILL.md — Think Like a Senior Architect

> Every AI assistant (Claude, Gemini, Codex, or any other) and every human contributor follows these rules when designing, writing or changing code in this project.
> The goal: code that is **clean, reusable, not repeated, safe, tested and cheap to run**, while staying **easy for a learner to read and explain in an interview**.
>
> Related docs: [ARCHITECTURE.md](ARCHITECTURE.md) (how the system is built) · [INSTRUCTION.md](INSTRUCTION.md) (how to work on it) · [../AGENTS.md](../AGENTS.md) (rules for AI assistants).

---

## 1. The architect's mindset (read this first)

A senior architect thinks **before** typing. Before any change, answer these questions (in your head or in the Level Review):

1. **What problem am I solving?** State it in one sentence. If you can't, don't write code yet.
2. **Where does this belong?** Find the one module whose job this is (see the responsibility map in [ARCHITECTURE.md](ARCHITECTURE.md)). If no module fits, ask whether a new one is really needed.
3. **Does it already exist?** Search the codebase first. Reuse beats rewrite.
4. **What can go wrong?** Missing data, an API error, a bad AI answer, a timeout. Each one must end in a **safe** state (HOLD), never a trade.
5. **How will I test it?** If it's hard to test, the design is wrong. Pass dependencies in.
6. **What does it cost?** Every AI call costs credits. Can plain Python do it?
7. **Is it the simplest thing that works?** Don't build for "maybe later" (YAGNI). Build for **now**, and leave a clean place to extend.
8. **Who will read it?** A learner preparing for interviews. Clear beats clever.

### Architect habits
- **Design the boundaries, not just the code.** Decide what each part may know about the others. Dependencies point **one way**: CLI → Flow → Crews/Risk/Gate → Broker/Tools → Models/Settings (see [ARCHITECTURE.md](ARCHITECTURE.md) section 4).
- **Make the safe path the easy path.** For example, there is only one function that can place an order (`submit_if_safe`), so it's impossible to forget a check.
- **Make wrong states unrepresentable.** Use enums (`Action`), Pydantic fields with limits (`confidence` 0–1, `quantity >= 0`) and typed state (`TradeState`) instead of loose strings and dicts.
- **Separate the decision from the action.** The AI suggests (`Decision`), Python plans (`OrderPlan`), the gate acts (`OrderResult`). Each step has its own type.
- **Prefer deterministic over clever.** If something has one right answer (maths, rules, share counts), it's plain Python, never AI.
- **Record important decisions.** When you choose between two designs, write the choice and the reason in PLAN.md "Open issues / decisions" or in [ARCHITECTURE.md](ARCHITECTURE.md) section 8.
- **Know your trade-offs and say them out loud.** More agents = more insight but more cost. Every design has a cost: name it.
- **Change one thing at a time.** Small steps, tests green after each one. Work level by level.

---

## 2. The golden rules (short version)

1. **Don't repeat yourself (DRY).** If the same logic appears twice, move it into one function or class and reuse it.
2. **One job per function, class and file** (Single Responsibility).
3. **Typed everything.** Type hints on every function; Pydantic models for data passed between parts.
4. **Config, not hard-coding.** Models, thresholds and limits live in `config/settings.yaml`. Prompts live in `config/agents.yaml` and `config/*_tasks.yaml`. Hard safety limits live in `safety/limits.py`.
5. **AI only for judgement.** Anything with one correct answer is plain Python.
6. **Testable by design.** Pass dependencies in (broker, confirm function) so tests can swap in fakes.
7. **Simple beats clever.** Readable code wins over short code.
8. **Fail safe.** Errors → log + HOLD. Never trade on an error.

---

## 3. SOLID, explained for this project

| Principle | Meaning in plain words | Example here |
|---|---|---|
| **S — Single Responsibility** | Each class or module has one reason to change. | `risk.py` only checks rules and sizes orders. `broker.py` only talks to the broker. `crew.py` only builds crews. `journal.py` only writes the audit log. |
| **O — Open/Closed** | Add features by adding code, not by editing working code. | A new agent = a new YAML entry + one `@agent` method, using the shared `_build_agent` helper. A new broker = a new class that fits the `Broker` Protocol; no caller changes. |
| **L — Liskov Substitution** | Any implementation of an interface must work wherever the interface is used, with no surprises. | `FakeBroker` and `AlpacaPaperBroker` both fit `Broker`, so the Flow, risk rules and order gate work with either. `MockLLM` fits CrewAI's `BaseLLM`, so crews run the same in mock mode. |
| **I — Interface Segregation** | Keep interfaces small; don't force classes to have methods they don't need. | `Broker` has only the 5 methods the system needs. Tools get only what they use (`RiskRulesTool` gets a ticker and a broker, nothing else). |
| **D — Dependency Inversion** | High-level code depends on interfaces, not concrete classes. Pass dependencies in. | `TradingFlow` receives `broker` and `confirm_order` from outside; `submit_if_safe(plan, broker, confirm)` never creates its own broker. `make_broker(mode)` is the one factory that picks the concrete class. |

**How to use interfaces:** use `typing.Protocol` (as in `broker.Broker`) when there are two implementations, e.g. real and fake.
**Don't over-engineer:** one implementation → just a class. Add the interface when the second implementation arrives.

---

## 4. DRY: reuse, don't repeat

### One home for each thing
| Thing | The one place it lives |
|---|---|
| Creating AI models | `llm_factory.make_llm()` (reads `settings.yaml`) |
| Settings | `settings.get_settings()` (one Pydantic model, cached with `lru_cache`) |
| Hard safety limits | `safety/limits.py` constants + `current_limits()` |
| Data shapes | `models.py` (all Pydantic models) |
| Risk rules and share counts | `risk.py` (the tool, the Flow and the order gate all call these; none copies them) |
| Placing orders | `safety/order_gate.submit_if_safe()` |
| Cleaning untrusted text | `safety/sanitize.py` (`clean_text`, `sanitize_headlines`, `wrap_news`) |
| Audit log | `journal.audit()` |
| Agent and task building | `_CommitteeCrew._build_agent()` and `_build_task()` in `crew.py` |
| Prompts | YAML in `config/`, never in Python strings |
| Shared test data | `tests/conftest.py` fixtures and `tests/fixtures/` |

### DRY rules
- **Tools wrap functions; they don't contain logic.** The real work is a plain function (e.g. the price summary); the `@tool` just calls it. Then the Flow, tests and tools share one implementation.
- **Before writing a new function, search** for an existing one that does the same job.
- **Same pattern → one helper.** If two `@agent` methods look the same, they should both call `_build_agent`.
- **Docs are DRY too.** One fact lives in one doc: rules for AI assistants in `AGENTS.md` (CLAUDE.md and GEMINI.md only point to it), architecture in `docs/ARCHITECTURE.md`, progress in `PLAN.md`. Link; don't copy.
- **DRY is about knowledge, not about lines that look alike.** Two pieces of code that look the same but change for different reasons can stay separate. Don't merge them into one confusing function.

---

## 5. Other design principles we use

- **KISS (Keep It Simple):** the simplest design that is safe and testable wins.
- **YAGNI (You Aren't Gonna Need It):** don't build features for later levels early.
- **Composition over inheritance:** prefer passing objects in. The only inheritance is a small shared base (`_CommitteeCrew`) and framework base classes (`BaseLLM`, `BaseTool`, `Flow`).
- **Fail closed:** any unknown state means "no trade".
- **Least privilege:** agents have no order tools; the risk tool can only read the broker.
- **Defence in depth:** many independent safety layers; each can stop a bad trade by itself.
- **Separation of concerns:** prompts (YAML) / AI work (crews) / workflow (flow) / rules (Python) / side effects (broker, journal).

---

## 6. Code style

- Python 3.11+, PEP 8, formatted with `ruff format`, linted with `ruff check` (line length 100).
- **Names say what things are:** `shares_to_buy`, not `calc2`. Booleans read like questions: `is_market_open`.
- **Size:** aim for functions under ~30 lines with at most ~4 parameters (group more into a Pydantic model).
- **No magic numbers:** use `settings.yaml` or a named constant.
- **Docstrings:**
  - every public function and every tool has one;
  - for tools, the docstring is the AI's instructions, so write it carefully.
- **Comments:**
  - explain **why**, not what;
  - for new CrewAI ideas, add a short "Learning note:".
- **Tools to use:**
  - `pathlib.Path` for paths, f-strings for text;
  - `logging`, not `print`, except in the CLI and learning scripts.
- **Imports:** standard library, then third party, then project, in separate groups.
- **No dead code:** no unused code, no commented-out blocks, no wildcard imports.

---

## 7. Error handling

- Catch **specific** exceptions, not bare `except:`. Project exceptions live in `errors.py`: `ConfigError`, `DataError`, `BrokerError`.
- **Setup problems** (missing key, bad ticker) → tell the user clearly (`ConfigError`, `DataError`).
- **Runtime problems** (AI error, failed guardrail, broker error) → log with context (ticker, step), write `*_failed` to the audit log, end in HOLD.
- Never swallow errors silently; always log them.
- Validate inputs at the edges: CLI arguments, API responses, AI outputs (Pydantic + guardrails).

---

## 8. Efficiency

- **Network:** fetch each thing once per run and pass it along; cache API results (`lru_cache` today, a disk cache in Level 7).
- **Data:** use pandas vectorised operations, not Python loops over rows.
- **AI calls:** see section 9.
- **Don't optimise early:** make it work, measure, then speed up the slow part ("make it work → measure → optimise" is Level 7's interview story).

---

## 9. Credit-aware AI use (budget: about $3 of OpenAI credit)

- **Plain Python does:** data fetching, indicators, risk rules, share counts, orders, logging, reports.
- **AI does:** arguing a case, weighing evidence, reviewing reasoning.
- **Model:** `openai/gpt-4o-mini` (or the cheapest current mini model), set **only** in `settings.yaml`.
- **Caps everywhere:**
  - every `LLM` has `max_tokens`;
  - every agent has `max_iter` 2–3 and `allow_delegation=False`; `memory` stays off unless a level needs it;
  - every loop or retry has a hard cap (`guardrail_max_retries=1`, `MAX_JUDGE_ATTEMPTS=2`).
- **Small prompts:** short fact sheets, rounded numbers, max 5 headlines, tools return short text.
- **Don't make agents re-fetch data:** pass facts in through task inputs or context.
- **Fix in code, don't pay to retry:** a guardrail that turns a low-confidence BUY into HOLD costs nothing.
- **Skip the AI** when there's nothing to decide (pre-filter in Level 7).
- **Mock mode by default** for development and tests. Real API calls only to demonstrate a level, one ticker, and only when the user asks.
- **Log token usage** after each real run.

---

## 10. Testing

- Use `pytest`. Tests live in `tests/`, named `test_<module>.py`.
- **Unit tests:** every plain Python function gets them, including edge cases (zero cash, missing data, empty news).
- **No network, no cost:** crews and flows are tested with `MockLLM` and `FakeBroker`.
- **Live tests:** tests that need the internet or real keys are marked `@pytest.mark.live` and skipped by default.
- **Clear tests:** one behaviour per test, with names like `test_low_confidence_buy_becomes_hold`.
- **Safety tests try to break the system:** a giant quantity, a wrong ticker, an invented number, a prompt injection, the kill switch.
- **Definition of done:** a level isn't done until all its tests pass and `ruff` is clean.

---

## 11. Security and money safety

- Keys live only in `.env` (git-ignored). Commit `.env.example` with empty values. Never log or print keys, headers or account numbers.
- **Paper trading only.** The code refuses to run unless `ALPACA_PAPER=true`, and the order gate checks it again before every order.
- **Suggest vs act:** AI output is a suggestion object; only `safety/order_gate.py` turns it into an order.
- **Hard limits are constants** in `safety/limits.py`. Config can only tighten them, never loosen them (`effective = min(hard, configured)`). The one documented exception is `require_market_open`, added at the user's explicit request for testing.
- **Whitelists over blacklists:** allowed symbols and actions are listed explicitly; everything else is rejected.
- **Re-check right before acting:** the order gate fetches fresh account data and doesn't trust earlier values.
- **Idempotent orders:** `client_order_id = TICKER-YYYYMMDD`, so there's one order per ticker per day.
- **Untrusted text** (news, AI output) is never executed, never used as a symbol or quantity, and is sanitized before going into prompts.
- **Never weaken, skip or delete a safety check or its test.** If a check blocks progress, stop and ask the user.
- **Audit everything** to the append-only `logs/audit.jsonl`.

---

## 12. CrewAI-specific practices

- **Agents = who** (role, goal, backstory) in `agents.yaml`. **Tasks = what**, in 5 parts (CONTEXT → INPUTS → STEPS → OUTPUT → GUARDRAILS), in one tasks file **per crew**: `@CrewBase` links every task in its file to an agent of that crew.
- **Typed answers:** every AI task uses `output_pydantic`; keep those models flat and small, with `Field(description=...)`.
- **Context:** use `context=[...]` to pass only the results a task needs (fewer tokens). Context only works inside one crew; between crews, the Flow passes text inputs.
- **Which tool type:** use `@tool` for simple stateless tools and `BaseTool` when the tool needs state (a broker) or a typed input schema. **Tools never place orders.**
- **Crews vs Flows:** use **Flows for control** (branching, loops, Python steps, typed state) and **Crews for agent collaboration**. Python chooses the path, never an AI.
- **YAML braces:** no literal `{` `}` in YAML except real placeholders. Clean AI text with `clean_text` before passing it as an input.
- **Version:** pin the CrewAI version (now `1.15.44`) and check **that** version's docs for exact API names.

---

## 13. Before you finish any change (checklist)

- [ ] I can say in one sentence what this change does and why it belongs in this module.
- [ ] No duplicated logic; existing helpers reused.
- [ ] Dependencies still point one way (see [ARCHITECTURE.md](ARCHITECTURE.md)); no new import cycles.
- [ ] Type hints and docstrings present.
- [ ] No hard-coded models, keys, thresholds or prompts in Python.
- [ ] `ruff check` and `ruff format` clean.
- [ ] Tests added or updated, and `pytest` passes offline.
- [ ] No unnecessary AI calls; caps and `max_tokens` set.
- [ ] No safety check weakened; any risky path goes through the order gate; safety tests pass.
- [ ] Docs updated where facts changed (one place only: see section 4).
- [ ] New CrewAI idea explained to the user in simple words.
- [ ] Progress tracker in PLAN.md updated; Level Review shown; **waiting for the user's approval**.
