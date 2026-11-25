"""Task guardrails: Python checks that run on every AI answer (Safety Layers 2-3).

Learning note: a GUARDRAIL is a function CrewAI calls after an agent answers.
It returns (True, value) to accept the answer (the value may be a FIXED version),
or (False, "message") to send the message back so the agent tries again.
We allow only 1 retry (credits). If it still fails, CrewAI raises an error and the
caller turns that into HOLD.

Fixing in code is free; asking the AI again costs credits. So we fix when we can
(low confidence -> HOLD) and retry only when the answer is unusable.

Each guardrail is built for one stock (`ticker`), so it can compare the AI's text
with that stock's real numbers.
"""

import json
import logging
from collections.abc import Callable
from typing import Any, TypeVar

from crewai import TaskOutput
from pydantic import BaseModel, ValidationError

from trading_crew.models import Action, Case, Decision, FactSheet, PriceFacts, RiskReview
from trading_crew.safety.fact_check import banned_content, numbers_in, unknown_numbers
from trading_crew.safety.limits import MIN_CONFIDENCE_TO_TRADE
from trading_crew.tools.market_tools import price_facts, recent_headlines

logger = logging.getLogger(__name__)

MAX_RETRIES = 1  # project rule: at most one paid retry per task

Guardrail = Callable[[TaskOutput], tuple[bool, Any]]
Model = TypeVar("Model", bound=BaseModel)


# ---------- Helpers ----------


def parse_output(output: TaskOutput, model: type[Model]) -> Model | None:
    """The answer as a typed object, or None if it does not fit the shape.

    CrewAI leaves `output.pydantic` empty while guardrails run, so we usually read
    the first JSON object in the raw text (this also skips ```json fences).
    """
    if isinstance(output.pydantic, model):
        return output.pydantic
    start = output.raw.find("{")
    if start == -1:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(output.raw[start:])
        return model.model_validate(data)
    except (json.JSONDecodeError, ValidationError):
        return None


def _facts_or_none(ticker: str) -> PriceFacts | None:
    """Price facts, or None if they are not available."""
    try:
        return price_facts(ticker)
    # Data problems must not crash a guardrail; without facts, fewer numbers pass.
    except Exception:
        logger.warning("No price facts for %s during guardrail check", ticker)
        return None


def _headlines_or_empty(ticker: str) -> list[str]:
    """Clean headlines, or an empty list if news is not available."""
    try:
        return recent_headlines(ticker)
    except Exception:
        logger.warning("No headlines for %s during guardrail check", ticker)
        return []


def known_numbers(ticker: str) -> list[float]:
    """Every number the AI is allowed to use: price facts and numbers in the news."""
    facts = _facts_or_none(ticker)
    numbers = list(facts.model_dump().values()) if facts else []
    for headline in _headlines_or_empty(ticker):
        numbers += numbers_in(headline)
    return numbers


def find_problem(texts: list[str], ticker: str) -> str | None:
    """A message for the AI about the first problem in its texts, or None if all clean."""
    facts = known_numbers(ticker)
    for text in texts:
        banned = banned_content(text, ticker)
        if banned:
            return f"Do not include {banned}. Give only an opinion based on the fact sheet."
        invented = unknown_numbers(text, facts)
        if invented:
            return (
                f"You used {invented[0]:g}, which is not in the fact sheet. "
                "Use only numbers from the fact sheet."
            )
    return None


def _to_hold(decision: Decision, why: str) -> Decision:
    """A copy of the decision changed to HOLD, with the reason added."""
    return decision.model_copy(
        update={"action": Action.HOLD, "reasons": [*decision.reasons[:3], why]}
    )


# ---------- Guardrails (one builder per task type) ----------


def fact_sheet_guardrail(ticker: str) -> Guardrail:
    """Accept the analyst's summary, then fill in the exact numbers from Python."""

    def check(output: TaskOutput) -> tuple[bool, Any]:
        sheet = parse_output(output, FactSheet)
        if sheet is None:
            return False, "Return the fact sheet in the required JSON format with a summary."
        problem = find_problem([sheet.summary], ticker)
        if problem:
            return False, problem
        facts = _facts_or_none(ticker)
        update: dict[str, Any] = {"ticker": ticker, "headlines": _headlines_or_empty(ticker)}
        update |= facts.model_dump() if facts else dict.fromkeys(PriceFacts.model_fields)
        return True, sheet.model_copy(update=update)

    return check


def case_guardrail(ticker: str) -> Guardrail:
    """Check a bull or bear case: right shape, no invented numbers, no banned content."""

    def check(output: TaskOutput) -> tuple[bool, Any]:
        case = parse_output(output, Case)
        if case is None:
            return False, "Return 1 to 5 points and a strength from 1 to 10 in the JSON format."
        problem = find_problem(case.points, ticker)
        return (False, problem) if problem else (True, case)

    return check


def decision_guardrail(ticker: str, current_shares: int) -> Guardrail:
    """Check the judge's decision, and fix unsafe ones to HOLD in code (free)."""

    def check(output: TaskOutput) -> tuple[bool, Any]:
        decision = parse_output(output, Decision)
        if decision is None:
            return False, (
                "Return action (BUY, SELL or HOLD), confidence from 0 to 1, "
                "1 to 4 reasons and the main risk, in the JSON format."
            )
        problem = find_problem([*decision.reasons, decision.main_risk], ticker)
        if problem:
            return False, problem
        if decision.action == Action.SELL and current_shares <= 0:
            decision = _to_hold(decision, "Changed to HOLD: we hold no shares to sell.")
        if decision.action != Action.HOLD and decision.confidence < MIN_CONFIDENCE_TO_TRADE:
            decision = _to_hold(
                decision, f"Changed to HOLD: confidence was below {MIN_CONFIDENCE_TO_TRADE}."
            )
        return True, decision

    return check


def review_guardrail() -> Guardrail:
    """Check the risk reviewer's verdict has the right shape.

    No fact check here: the reviewer can only veto, and Python checks every rule again.
    """

    def check(output: TaskOutput) -> tuple[bool, Any]:
        review = parse_output(output, RiskReview)
        if review is None:
            return False, "Return approved (true or false), issues and feedback in the JSON format."
        return True, review

    return check
