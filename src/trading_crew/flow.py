"""TradingFlow: the manager around the two crews (Level 6).

    research (ResearchCrew, AI)
        -> decide (DecisionCrew, AI)  <---------------+
        -> check (@router, plain Python)              |
              "hold"      -> skip_trade               |
              "try_again" -> decide again (max 1 more) +
              "trade"     -> place_trade (order gate + YES)
        -> save_result (audit log)

Learning notes:
- A CREW is a team of agents doing tasks (the AI part).
  A FLOW is the controlled workflow around crews: order of steps, if/else,
  loops, typed state, and plain Python steps. "Crews for autonomy, Flows for control."
- @start() runs first. @listen(x) runs after x. @router(x) runs after x and
  returns a LABEL; the methods that @listen("that label") run next.
- or_(a, b) = run when a OR b finishes. That is how "try_again" loops back to decide.
- self.state is ONE typed object (TradeState) that every step reads and writes.
- Python decides the path, never an AI, and the loop has a hard cap.
"""

import logging
from typing import Any

from crewai.flow.flow import Flow, listen, or_, router, start
from pydantic import BaseModel, Field

from trading_crew.crew import DecisionCrew, ResearchCrew, answer_of
from trading_crew.errors import ConfigError, DataError
from trading_crew.journal import audit
from trading_crew.models import (
    MAX_PROMPT_TEXT_CHARS,
    Action,
    Case,
    Decision,
    FactSheet,
    OrderPlan,
    OrderResult,
    RiskReview,
)
from trading_crew.risk import plan_trade
from trading_crew.safety.order_gate import submit_if_safe
from trading_crew.safety.sanitize import clean_text
from trading_crew.settings import RunMode

logger = logging.getLogger(__name__)

MAX_JUDGE_ATTEMPTS = 2  # first try + at most ONE retry after a reviewer veto (credits)
NO_FEEDBACK = "None."

HOLD = "hold"
TRY_AGAIN = "try_again"
TRADE = "trade"


class TradeState(BaseModel):
    """Everything one run knows. Shared by all steps of the flow."""

    ticker: str = ""
    current_shares: int = 0
    fact_sheet: FactSheet | None = None
    bull: Case | None = None
    bear: Case | None = None
    decision: Decision | None = None
    review: RiskReview | None = None  # None = review skipped (the judge said HOLD)
    judge_attempts: int = 0
    order: OrderPlan | None = None  # what Python planned
    order_result: OrderResult | None = None  # what the order gate did
    no_trade_reasons: list[str] = []
    tokens_used: int = 0
    error: str = ""  # set when a step failed: the run then ends in HOLD


class TradingFlow(Flow[TradeState]):
    """One stock, start to end: research, decide, check, act, record."""

    broker: Any = Field(default=None, exclude=True)  # a Broker (broker.py)
    confirm_order: Any = Field(default=None, exclude=True)  # asks the human for YES
    ai_mode: RunMode = RunMode.MOCK
    place_orders: bool = False  # False in dry_run: plan only, never order
    show_agents: bool = False
    mock_buy: bool = False

    # ---------- helpers ----------

    def _crew_options(self) -> dict[str, Any]:
        return {"mode": self.ai_mode, "verbose": self.show_agents, "mock_buy": self.mock_buy}

    def _fail(self, step: str, error: Exception) -> None:
        """Remember the failure: the router will choose HOLD (fail safe)."""
        logger.error("%s failed for %s: %s", step, self.state.ticker, error)
        self.state.error = f"{step} failed ({type(error).__name__}), so we hold."
        audit(self.state.id, f"{step}_failed", error=str(error))

    def _feedback(self) -> str:
        """The reviewer's feedback for the judge's next try (AI text, so cleaned first)."""
        review = self.state.review
        if review is None or not review.feedback_for_judge:
            return NO_FEEDBACK
        return clean_text(review.feedback_for_judge, MAX_PROMPT_TEXT_CHARS)

    # ---------- steps ----------

    @start()
    def research(self) -> None:
        """Step 1 (AI): the ResearchCrew collects facts and argues both sides. Runs once."""
        audit(self.state.id, "run_started", ticker=self.state.ticker, mode=self.ai_mode)
        try:
            self.state.current_shares = self.broker.get_shares(self.state.ticker)
            output = (
                ResearchCrew(self.state.ticker, **self._crew_options())
                .crew()
                .kickoff(inputs={"ticker": self.state.ticker})
            )
        except (ConfigError, DataError):
            raise  # setup problems: tell the user
        # AI error, failed guardrail, broker error: never trade on an error.
        except Exception as error:
            self._fail("research", error)
            return
        fact_sheet, bull, bear = (t.pydantic for t in output.tasks_output)
        if not (
            isinstance(fact_sheet, FactSheet) and isinstance(bull, Case) and isinstance(bear, Case)
        ):
            self._fail("research", ValueError("missing research answers"))
            return
        self.state.fact_sheet, self.state.bull, self.state.bear = fact_sheet, bull, bear
        self.state.tokens_used += output.token_usage.total_tokens
        audit(self.state.id, "research", fact_sheet=fact_sheet, bull=bull, bear=bear)

    @listen(or_(research, TRY_AGAIN))
    def decide(self) -> None:
        """Step 2 (AI): the DecisionCrew. Runs again (with feedback) after a veto."""
        if self.state.error:
            return
        self.state.judge_attempts += 1
        crew = DecisionCrew(
            self.state.ticker, self.broker, self.state.current_shares, **self._crew_options()
        )
        inputs = {
            "ticker": self.state.ticker,
            "current_shares": self.state.current_shares,
            "fact_sheet": self.state.fact_sheet.as_prompt_text(),
            "bull_case": self.state.bull.as_prompt_text(),
            "bear_case": self.state.bear.as_prompt_text(),
            "reviewer_feedback": self._feedback(),
        }
        try:
            output = crew.crew().kickoff(inputs=inputs)
        except Exception as error:
            self._fail("decide", error)
            return
        self.state.decision = answer_of(output, Decision)
        self.state.review = answer_of(output, RiskReview)
        self.state.tokens_used += output.token_usage.total_tokens
        audit(
            self.state.id,
            "decide",
            attempt=self.state.judge_attempts,
            decision=self.state.decision,
            review=self.state.review,
        )

    @router(decide, emit=[HOLD, TRY_AGAIN, TRADE])  # emit = the labels it can return
    def check(self) -> str:
        """Step 3 (plain Python, no AI): choose the path."""
        label, reasons = self._choose_path()
        self.state.no_trade_reasons = reasons
        audit(self.state.id, "check", route=label, reasons=reasons, order=self.state.order)
        return label

    def _choose_path(self) -> tuple[str, list[str]]:
        state = self.state
        if state.error or state.decision is None:
            state.decision = Decision.hold(state.error or "The judge gave no valid decision.")
            return HOLD, [state.decision.reasons[0]]
        if state.decision.action == Action.HOLD:
            return HOLD, ["The judge said HOLD."]
        if state.review is not None and not state.review.approved:
            if state.judge_attempts < MAX_JUDGE_ATTEMPTS:
                return TRY_AGAIN, ["The risk reviewer rejected: the judge tries once more."]
            return HOLD, ["The risk reviewer rejected twice.", *state.review.issues]
        try:
            plan, reasons = plan_trade(state.ticker, state.decision, state.review, self.broker)
        except Exception as error:  # missing price or broker error: never trade on an error
            return HOLD, [f"The risk check could not run ({error})."]
        state.order = plan
        return (TRADE, []) if plan else (HOLD, reasons)

    @listen(TRADE)
    def place_trade(self) -> None:
        """Step 4a (plain Python): the order gate checks everything again and asks YES."""
        if not self.place_orders:
            self.state.order_result = OrderResult.blocked("dry_run: no order is placed.")
            return
        self.state.order_result = submit_if_safe(self.state.order, self.broker, self.confirm_order)

    @listen(HOLD)
    def skip_trade(self) -> None:
        """Step 4b: nothing to do. The reasons are already in the state."""

    @listen(or_(place_trade, skip_trade))
    def save_result(self) -> TradeState:
        """Step 5 (plain Python): one summary line in the audit log, for HOLDs too."""
        state = self.state
        audit(
            state.id,
            "run_finished",
            ticker=state.ticker,
            action=state.decision.action if state.decision else Action.HOLD,
            judge_attempts=state.judge_attempts,
            order=state.order,
            order_result=state.order_result,
            no_trade_reasons=state.no_trade_reasons,
            tokens_used=state.tokens_used,
        )
        return state
