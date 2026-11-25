"""Brokers: where orders go. FakeBroker (in memory) and AlpacaPaperBroker (fake money online).

Both have the same methods (the `Broker` interface), so the rest of the code works
with either one. Tests and mock mode use FakeBroker: no network, no keys.

Safety: only safety/order_gate.py may call `submit_order` (a test checks this).
"""

import os
from datetime import date, datetime, time
from typing import Protocol
from zoneinfo import ZoneInfo

from alpaca.common.exceptions import APIError
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, QueryOrderStatus, TimeInForce
from alpaca.trading.requests import GetOrdersRequest, MarketOrderRequest

from trading_crew.errors import BrokerError, ConfigError
from trading_crew.models import Account, Action, OrderPlan
from trading_crew.safety.limits import STARTING_EQUITY, require_paper_env
from trading_crew.settings import RunMode

MARKET_TIMEZONE = ZoneInfo("America/New_York")  # US market days, not Sydney days
MAX_ORDERS_TO_READ = 100
NOT_FOUND = 404


def market_today() -> date:
    """Today's date on the US stock market."""
    return datetime.now(MARKET_TIMEZONE).date()


class Broker(Protocol):
    """What every broker can do."""

    is_paper: bool

    def get_account(self) -> Account: ...

    def get_shares(self, ticker: str) -> int: ...

    def orders_today(self) -> list[str]: ...  # client_order_id of every order today

    def is_market_open(self) -> bool: ...

    def submit_order(self, plan: OrderPlan) -> str: ...  # returns the order id


class FakeBroker:
    """An in-memory practice account. Orders 'fill' at the planned price straight away."""

    is_paper = True

    def __init__(self, cash: float = STARTING_EQUITY, market_open: bool = True) -> None:
        self.cash = cash
        self.last_equity = cash
        self.market_open = market_open
        self.shares: dict[str, int] = {}
        self.prices: dict[str, float] = {}
        self.order_ids: list[str] = []

    def get_account(self) -> Account:
        invested = sum(qty * self.prices[ticker] for ticker, qty in self.shares.items())
        return Account(equity=self.cash + invested, cash=self.cash, last_equity=self.last_equity)

    def get_shares(self, ticker: str) -> int:
        return self.shares.get(ticker, 0)

    def orders_today(self) -> list[str]:
        return list(self.order_ids)

    def is_market_open(self) -> bool:
        return self.market_open

    def submit_order(self, plan: OrderPlan) -> str:
        if plan.client_order_id in self.order_ids:  # like Alpaca: ids must be unique
            raise BrokerError(f"Duplicate order id {plan.client_order_id}")
        sign = 1 if plan.action == Action.BUY else -1
        self.shares[plan.ticker] = self.get_shares(plan.ticker) + sign * plan.quantity
        self.prices[plan.ticker] = plan.price
        self.cash -= sign * plan.estimated_value
        self.order_ids.append(plan.client_order_id)
        return f"fake-{len(self.order_ids)}"


class AlpacaPaperBroker:
    """Alpaca PAPER trading (fake money). Refuses to start unless ALPACA_PAPER=true."""

    def __init__(self) -> None:
        require_paper_env()
        key, secret = os.environ.get("ALPACA_API_KEY"), os.environ.get("ALPACA_SECRET_KEY")
        if not key or not secret:
            raise ConfigError("ALPACA_API_KEY and ALPACA_SECRET_KEY must be set in .env.")
        self._client = TradingClient(key, secret, paper=True)  # paper=True is hard-coded

    @property
    def is_paper(self) -> bool:
        """True only if the client really talks to the paper (sandbox) server."""
        return bool(getattr(self._client, "_sandbox", False))

    def get_account(self) -> Account:
        account = self._client.get_account()
        return Account(
            equity=float(account.equity),
            cash=float(account.cash),
            last_equity=float(account.last_equity),
        )

    def get_shares(self, ticker: str) -> int:
        try:
            return int(float(self._client.get_open_position(ticker).qty))
        except APIError as error:
            if error.status_code == NOT_FOUND:  # Alpaca says 404 when we own none
                return 0
            raise

    def orders_today(self) -> list[str]:
        start = datetime.combine(market_today(), time(0), MARKET_TIMEZONE)
        request = GetOrdersRequest(
            status=QueryOrderStatus.ALL, after=start, limit=MAX_ORDERS_TO_READ
        )
        return [order.client_order_id for order in self._client.get_orders(request)]

    def is_market_open(self) -> bool:
        return bool(self._client.get_clock().is_open)  # Alpaca's clock, not local time

    def submit_order(self, plan: OrderPlan) -> str:
        request = MarketOrderRequest(
            symbol=plan.ticker,
            qty=plan.quantity,
            side=OrderSide.BUY if plan.action == Action.BUY else OrderSide.SELL,
            time_in_force=TimeInForce.DAY,
            client_order_id=plan.client_order_id,  # Alpaca rejects a duplicate id
        )
        try:
            return str(self._client.submit_order(request).id)
        except APIError as error:
            raise BrokerError(str(error)) from error


def make_broker(mode: RunMode) -> Broker:
    """FakeBroker for mock and dry_run (nothing leaves the computer), Alpaca for paper."""
    return AlpacaPaperBroker() if mode == RunMode.PAPER else FakeBroker()
