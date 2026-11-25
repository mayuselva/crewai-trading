"""Safety Layer 6: the ONLY door to the broker, plus the kill switch.

`submit_if_safe()` is the only code allowed to call `broker.submit_order()`
(a test searches the source code to prove it). It checks everything again with
fresh data, in order, and stops at the first failure. Any failure = no order.
"""

import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime

from trading_crew.broker import Broker
from trading_crew.errors import ConfigError
from trading_crew.models import OrderPlan, OrderResult
from trading_crew.risk import check_risk_rules, is_drawdown_hit
from trading_crew.safety.limits import require_paper_env
from trading_crew.settings import PROJECT_ROOT

logger = logging.getLogger(__name__)

KILL_SWITCH_FILE = PROJECT_ROOT / "KILL_SWITCH"
TRADING_ENABLED_ENV = "TRADING_ENABLED"

Confirm = Callable[[OrderPlan], bool]  # asks the human; True only if they typed YES


# ---------- Kill switch ----------


def is_kill_switch_on() -> bool:
    """True if a KILL_SWITCH file exists or TRADING_ENABLED=false."""
    disabled = os.environ.get(TRADING_ENABLED_ENV, "true").strip().lower() == "false"
    return disabled or KILL_SWITCH_FILE.exists()


def turn_on_kill_switch(reason: str) -> None:
    """Block all orders until a human turns it off."""
    KILL_SWITCH_FILE.write_text(f"{datetime.now(UTC).isoformat()} {reason}\n", encoding="utf-8")
    logger.warning("Kill switch ON: %s", reason)


def turn_off_kill_switch() -> None:
    """Remove the KILL_SWITCH file (TRADING_ENABLED=false in .env still blocks orders)."""
    KILL_SWITCH_FILE.unlink(missing_ok=True)


# ---------- The order gate ----------


def _paper_problem(broker: Broker) -> str | None:
    """Checked again before EVERY order, not only at start-up."""
    try:
        require_paper_env()
    except ConfigError as error:
        return str(error)
    return None if broker.is_paper else "The broker is not a paper account."


def submit_if_safe(plan: OrderPlan, broker: Broker, confirm: Confirm) -> OrderResult:
    """Place the order only if every check passes and a human typed YES."""
    if is_kill_switch_on():
        return OrderResult.blocked("Kill switch is on.")
    paper_problem = _paper_problem(broker)
    if paper_problem:
        return OrderResult.blocked(paper_problem)
    try:
        if is_drawdown_hit(broker.get_account()):
            turn_on_kill_switch("Max drawdown reached.")
            return OrderResult.blocked("Max drawdown reached: kill switch turned on.")
        problems = check_risk_rules(plan, broker)  # fresh account data from the broker
        if problems:
            return OrderResult.blocked(" ".join(problems))
        if not confirm(plan):
            return OrderResult.blocked("Not confirmed (you did not type YES).")
        order_id = broker.submit_order(plan)
    # Any broker or network error means no order (fail safe).
    except Exception as error:
        logger.error("Order for %s not placed: %s", plan.ticker, error)
        return OrderResult.blocked(f"Error, no order placed: {error}")
    return OrderResult(placed=True, reason="Paper order sent.", order_id=order_id)
