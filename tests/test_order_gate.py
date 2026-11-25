"""Tests for the order gate (the only door to the broker) and the kill switch (free)."""

from pathlib import Path

import pytest

from trading_crew.broker import FakeBroker
from trading_crew.errors import BrokerError
from trading_crew.models import Action, OrderPlan
from trading_crew.risk import order_id_for
from trading_crew.safety import order_gate
from trading_crew.safety.order_gate import (
    is_kill_switch_on,
    submit_if_safe,
    turn_off_kill_switch,
    turn_on_kill_switch,
)

SOURCE_DIR = Path(__file__).resolve().parents[1] / "src" / "trading_crew"


def yes(plan: OrderPlan) -> bool:
    return True


def no(plan: OrderPlan) -> bool:
    return False


@pytest.fixture
def plan() -> OrderPlan:
    return OrderPlan(
        ticker="AAPL",
        action=Action.BUY,
        quantity=10,
        price=159.0,
        confidence=0.7,
        client_order_id=order_id_for("AAPL"),
    )


def test_safe_order_with_yes_is_placed(plan: OrderPlan, broker: FakeBroker) -> None:
    result = submit_if_safe(plan, broker, yes)
    assert result.placed
    assert broker.get_shares("AAPL") == 10


def test_no_yes_means_no_order(plan: OrderPlan, broker: FakeBroker) -> None:
    result = submit_if_safe(plan, broker, no)
    assert not result.placed
    assert broker.order_ids == []


def test_kill_switch_file_blocks_orders(plan: OrderPlan, broker: FakeBroker) -> None:
    turn_on_kill_switch("test")
    assert not submit_if_safe(plan, broker, yes).placed
    assert broker.order_ids == []


def test_trading_enabled_false_blocks_orders(
    monkeypatch: pytest.MonkeyPatch, plan: OrderPlan, broker: FakeBroker
) -> None:
    monkeypatch.setenv("TRADING_ENABLED", "false")
    assert submit_if_safe(plan, broker, yes).reason == "Kill switch is on."


def test_kill_switch_can_be_turned_off() -> None:
    turn_on_kill_switch("test")
    turn_off_kill_switch()
    assert not is_kill_switch_on()


def test_paper_env_is_checked_again_before_every_order(
    monkeypatch: pytest.MonkeyPatch, plan: OrderPlan, broker: FakeBroker
) -> None:
    monkeypatch.setenv("ALPACA_PAPER", "false")
    assert "ALPACA_PAPER must be 'true'" in submit_if_safe(plan, broker, yes).reason


def test_non_paper_broker_is_refused(plan: OrderPlan, broker: FakeBroker) -> None:
    broker.is_paper = False
    assert submit_if_safe(plan, broker, yes).reason == "The broker is not a paper account."


def test_rules_are_checked_again_with_fresh_data(plan: OrderPlan, broker: FakeBroker) -> None:
    broker.cash = 100.0  # the account changed after the plan was made
    assert not submit_if_safe(plan, broker, yes).placed


def test_same_ticker_twice_in_one_day_second_is_blocked(
    plan: OrderPlan, broker: FakeBroker
) -> None:
    assert submit_if_safe(plan, broker, yes).placed
    second = submit_if_safe(plan, broker, yes)
    assert not second.placed
    assert "Already placed an order for AAPL today" in second.reason


def test_max_drawdown_turns_on_the_kill_switch(plan: OrderPlan) -> None:
    poor = FakeBroker(cash=85_000.0)  # 15% below the 100,000 start
    result = submit_if_safe(plan, poor, yes)
    assert not result.placed
    assert is_kill_switch_on()


def test_broker_error_means_no_order(
    monkeypatch: pytest.MonkeyPatch, plan: OrderPlan, broker: FakeBroker
) -> None:
    def refuse(order: OrderPlan) -> str:
        raise BrokerError("rejected")

    monkeypatch.setattr(broker, "submit_order", refuse)
    result = submit_if_safe(plan, broker, yes)
    assert not result.placed and "rejected" in result.reason


def test_only_the_order_gate_calls_submit_order() -> None:
    """Code search: no other module may send orders to the broker."""
    callers = {
        path.name
        for path in SOURCE_DIR.rglob("*.py")
        if ".submit_order(" in path.read_text(encoding="utf-8")
    }
    # broker.py only passes the call on to Alpaca's own client inside its submit_order.
    assert callers == {"order_gate.py", "broker.py"}
    assert order_gate.__file__.endswith("order_gate.py")
