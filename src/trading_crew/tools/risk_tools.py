"""The risk reviewer's tool, built as a class with BaseTool.

Learning note: `@tool` (Level 2) turns a simple function into a tool. `BaseTool`
is a class, so the tool can HOLD things (here: the broker and the stock) and has
a typed input schema (`args_schema`). The AI only fills in the inputs; the stock
symbol is fixed when the tool is created, so the AI cannot switch to another stock.
The tool only CHECKS rules (risk.py). It cannot place orders.
"""

import logging
from typing import Any

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from trading_crew.mock_llm import tool_call_step
from trading_crew.models import Action
from trading_crew.risk import check_risk_rules, make_order_plan
from trading_crew.tools.market_tools import price_facts

logger = logging.getLogger(__name__)

TOOL_NAME = "check_risk_rules"


class RiskCheckInput(BaseModel):
    """What the AI must give the tool."""

    action: str = Field(description="The judge's action: BUY, SELL or HOLD")
    confidence: float = Field(description="The judge's confidence from 0 to 1")


class RiskRulesTool(BaseTool):
    """Checks a proposed trade against the fund's hard risk rules."""

    name: str = TOOL_NAME
    description: str = (
        "Checks the judge's proposed trade for this stock against the fund's risk rules "
        "(cash, position size, trades today, losses, market open). "
        "Returns 'No problems' or a list of problems."
    )
    args_schema: type[BaseModel] = RiskCheckInput
    ticker: str
    broker: Any = Field(exclude=True)  # a Broker (broker.py); passed in, never chosen by AI

    def _run(self, action: str, confidence: float) -> str:
        try:
            trade = Action(action.strip().upper())
        except ValueError:
            return "Unknown action. Use BUY, SELL or HOLD."
        if trade == Action.HOLD:
            return "HOLD is not a trade, so there is nothing to check."
        try:
            price = price_facts(self.ticker).price
            plan = make_order_plan(self.ticker, trade, confidence, price, self.broker)
            problems = check_risk_rules(plan, self.broker)
        # Any data or broker error: tell the reviewer to reject (fail safe).
        except Exception as error:
            logger.warning("Risk check failed for %s: %s", self.ticker, error)
            return "The risk check could not run. Reject this trade."
        if problems:
            return "Problems: " + " ".join(problems)
        return f"No problems. Python would place: {plan.as_text()}."


def risk_tool_mock_steps() -> list[str]:
    """The tool call the fake AI makes in mock mode."""
    return [tool_call_step(TOOL_NAME, {"action": "BUY", "confidence": 0.7})]
