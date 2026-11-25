"""Tests for the brokers. Offline tests use FakeBroker; one live test checks your Alpaca keys."""

import pytest

from trading_crew.broker import AlpacaPaperBroker, FakeBroker, make_broker
from trading_crew.errors import BrokerError, ConfigError
from trading_crew.models import Action, OrderPlan
from trading_crew.settings import RunMode, load_env


def order(action: Action, quantity: int, order_id: str) -> OrderPlan:
    return OrderPlan(
        ticker="AAPL",
        action=action,
        quantity=quantity,
        price=100.0,
        confidence=0.7,
        client_order_id=order_id,
    )


def test_fake_broker_buys_and_sells(broker: FakeBroker) -> None:
    broker.submit_order(order(Action.BUY, 10, "a"))
    broker.submit_order(order(Action.SELL, 4, "b"))
    assert broker.get_shares("AAPL") == 6
    assert broker.get_account().cash == 100_000 - 1_000 + 400
    assert broker.get_account().equity == 100_000  # bought and sold at the same price
    assert broker.orders_today() == ["a", "b"]


def test_fake_broker_refuses_duplicate_order_id(broker: FakeBroker) -> None:
    broker.submit_order(order(Action.BUY, 1, "same"))
    with pytest.raises(BrokerError):
        broker.submit_order(order(Action.BUY, 1, "same"))


@pytest.mark.parametrize("mode", [RunMode.MOCK, RunMode.DRY_RUN])
def test_mock_and_dry_run_use_the_fake_broker(mode: RunMode) -> None:
    assert isinstance(make_broker(mode), FakeBroker)


def test_alpaca_refuses_to_start_without_paper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALPACA_PAPER", "false")
    with pytest.raises(ConfigError):
        AlpacaPaperBroker()


def test_alpaca_needs_keys() -> None:
    with pytest.raises(ConfigError):  # keys are removed in conftest
        AlpacaPaperBroker()


def test_alpaca_client_is_paper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALPACA_API_KEY", "fake-key")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "fake-secret")
    assert AlpacaPaperBroker().is_paper  # no network call: only builds the client


@pytest.mark.live
def test_live_alpaca_paper_account_can_be_read() -> None:
    """Manual check of YOUR keys (free, reads only): pytest -m live"""
    load_env()
    broker = AlpacaPaperBroker()
    account = broker.get_account()
    assert broker.is_paper
    assert account.equity > 0
    print(
        f"\nPaper account OK. Equity ${account.equity:,.2f}. Market open: "
        f"{broker.is_market_open()}. Orders today: {len(broker.orders_today())}"
    )
