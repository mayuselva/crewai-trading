"""Tests for the plain Python risk rules, the share count, limits and the BaseTool (free)."""

import pytest

from trading_crew.broker import FakeBroker
from trading_crew.models import Account, Action, Decision, OrderPlan, RiskReview
from trading_crew.risk import check_risk_rules, make_order_plan, order_id_for, plan_trade
from trading_crew.risk import shares_to_buy as shares_for
from trading_crew.safety import limits
from trading_crew.settings import get_settings
from trading_crew.tools.risk_tools import RiskRulesTool

APPROVED = RiskReview(approved=True)


def buy_plan(**changes) -> OrderPlan:
    """A valid small BUY order; tests change one thing to break it."""
    values = {
        "ticker": "AAPL",
        "action": Action.BUY,
        "quantity": 10,
        "price": 159.0,
        "confidence": 0.7,
        "client_order_id": order_id_for("AAPL"),
    }
    return OrderPlan(**(values | changes))


def decision(action: Action, confidence: float = 0.7) -> Decision:
    return Decision(action=action, confidence=confidence, reasons=["r"], main_risk="m")


# ---------- Limits ----------


def test_settings_can_only_make_limits_stricter(monkeypatch: pytest.MonkeyPatch) -> None:
    risk = get_settings().risk
    monkeypatch.setattr(risk, "max_order_value", 999_999.0)  # tries to LOOSEN the limit
    monkeypatch.setattr(risk, "max_trades_per_day", 1)  # makes it stricter
    current = limits.current_limits()
    assert current.max_order_value == limits.MAX_ORDER_VALUE  # hard limit wins
    assert current.max_trades_per_day == 1


# ---------- Share count ----------


def test_shares_to_buy_respects_the_order_limit() -> None:
    account = Account(equity=100_000, cash=100_000, last_equity=100_000)
    rules = limits.Limits(max_position_pct=0.10, max_order_value=2_000, max_trades_per_day=3)
    assert shares_for(159.0, account, 0, rules) == 12  # 2000 / 159 = 12.6 -> 12


def test_shares_to_buy_is_zero_when_position_is_full() -> None:
    account = Account(equity=100_000, cash=90_000, last_equity=100_000)
    rules = limits.Limits(max_position_pct=0.10, max_order_value=5_000, max_trades_per_day=3)
    assert shares_for(100.0, account, 100, rules) == 0  # already hold 10% of the account


def test_shares_to_buy_never_spends_more_than_the_cash() -> None:
    account = Account(equity=100_000, cash=300, last_equity=100_000)
    rules = limits.current_limits()
    assert shares_for(100.0, account, 0, rules) == 3


def test_ai_quantity_is_ignored_python_sizes_the_order(broker: FakeBroker) -> None:
    # Whatever the AI wrote ("buy 10,000 shares"), the plan only uses action + confidence.
    plan = make_order_plan("AAPL", Action.BUY, 0.9, 159.0, broker)
    assert plan.quantity == 12


def test_sell_plan_sells_what_we_hold(broker: FakeBroker) -> None:
    broker.shares["AAPL"], broker.prices["AAPL"] = 7, 159.0
    assert make_order_plan("AAPL", Action.SELL, 0.8, 159.0, broker).quantity == 7


# ---------- Risk rules ----------


def test_valid_order_has_no_problems(broker: FakeBroker) -> None:
    assert check_risk_rules(buy_plan(), broker) == []


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"ticker": "TSLA"}, "not on the allowed list"),
        ({"action": Action.HOLD}, "not a trade"),
        ({"quantity": 0}, "share count is 0"),
        ({"confidence": 0.5}, "Confidence is below"),
        ({"price": 2.0}, "Price is below"),
        ({"quantity": 20}, "order limit"),  # 20 x 159 = 3,180 > 2,000
        ({"action": Action.SELL}, "We hold only 0 shares"),
    ],
)
def test_bad_order_is_rejected(broker: FakeBroker, changes: dict, problem: str) -> None:
    assert any(problem in p for p in check_risk_rules(buy_plan(**changes), broker))


def test_not_enough_cash(broker: FakeBroker) -> None:
    broker.cash = 500.0
    assert "Not enough cash." in check_risk_rules(buy_plan(), broker)


def test_daily_loss_limit_blocks_trading(broker: FakeBroker) -> None:
    broker.cash = 97_000.0  # down 3% since yesterday's 100,000
    assert any("down 2%" in p for p in check_risk_rules(buy_plan(quantity=1), broker))


def test_max_trades_per_day(broker: FakeBroker) -> None:
    broker.order_ids = ["MSFT-1", "NVDA-1", "SPY-1"]
    assert any("Already 3 trades today" in p for p in check_risk_rules(buy_plan(), broker))


def test_same_ticker_twice_in_one_day_is_blocked(broker: FakeBroker) -> None:
    broker.order_ids = [order_id_for("AAPL")]
    problems = check_risk_rules(buy_plan(), broker)
    assert any("Already placed an order for AAPL" in p for p in problems)


def test_market_closed_blocks_trading(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings().risk, "require_market_open", True)  # the safe default
    problems = check_risk_rules(buy_plan(), FakeBroker(market_open=False))
    assert any("The US market is closed" in p for p in problems)


def test_market_closed_allowed_only_when_setting_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings().risk, "require_market_open", False)
    assert check_risk_rules(buy_plan(), FakeBroker(market_open=False)) == []


# ---------- Python's final call ----------


@pytest.mark.usefixtures("fake_market_data")
def test_hold_never_plans_an_order(broker: FakeBroker) -> None:
    plan, reasons = plan_trade("AAPL", decision(Action.HOLD), APPROVED, broker)
    assert plan is None and reasons == ["The judge said HOLD."]


@pytest.mark.usefixtures("fake_market_data")
def test_reviewer_veto_stops_the_trade(broker: FakeBroker) -> None:
    veto = RiskReview(approved=False, issues=["Reasons do not match the facts."])
    plan, reasons = plan_trade("AAPL", decision(Action.BUY), veto, broker)
    assert plan is None and "Reasons do not match the facts." in reasons


@pytest.mark.usefixtures("fake_market_data")
def test_skipped_review_never_trades(broker: FakeBroker) -> None:
    plan, _ = plan_trade("AAPL", decision(Action.BUY), None, broker)
    assert plan is None


@pytest.mark.usefixtures("fake_market_data")
def test_buy_with_approval_and_clean_rules_is_planned(broker: FakeBroker) -> None:
    plan, reasons = plan_trade("AAPL", decision(Action.BUY), APPROVED, broker)
    assert reasons == [] and plan is not None
    assert (plan.action, plan.quantity, plan.price) == (Action.BUY, 12, 159.0)


# ---------- The BaseTool ----------


@pytest.mark.usefixtures("fake_market_data")
def test_risk_tool_reports_no_problems(broker: FakeBroker) -> None:
    tool = RiskRulesTool(ticker="AAPL", broker=broker)
    assert tool.run(action="BUY", confidence=0.7).startswith("No problems.")


@pytest.mark.usefixtures("fake_market_data")
def test_risk_tool_reports_problems(broker: FakeBroker) -> None:
    tool = RiskRulesTool(ticker="AAPL", broker=broker)
    assert "no shares to sell" in tool.run(action="SELL", confidence=0.9)  # we hold none


def test_risk_tool_rejects_unknown_action(broker: FakeBroker) -> None:
    tool = RiskRulesTool(ticker="AAPL", broker=broker)
    assert tool.run(action="SHORT", confidence=0.9).startswith("Unknown action")


def test_risk_tool_error_means_reject(monkeypatch: pytest.MonkeyPatch, broker: FakeBroker) -> None:
    def broken(ticker: str):
        raise ConnectionError("network down")

    monkeypatch.setattr("trading_crew.tools.risk_tools.price_facts", broken)
    tool = RiskRulesTool(ticker="AAPL", broker=broker)
    assert "Reject this trade" in tool.run(action="BUY", confidence=0.9)
