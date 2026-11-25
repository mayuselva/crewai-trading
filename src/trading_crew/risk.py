"""Plain Python risk rules and share count (Safety Layer 5). No AI here.

These questions have exact answers ("is there enough cash?"), so Python answers
them. The AI only suggests BUY/SELL/HOLD; Python decides how many shares, and
whether a trade is allowed at all.
"""

import math

from trading_crew.broker import Broker, market_today
from trading_crew.models import Account, Action, Decision, OrderPlan, RiskReview
from trading_crew.safety.limits import (
    ALLOWED_SYMBOLS,
    MAX_DAILY_LOSS_PCT,
    MAX_DRAWDOWN_PCT,
    MAX_TOTAL_INVESTED_PCT,
    MIN_CONFIDENCE_TO_TRADE,
    MIN_STOCK_PRICE,
    STARTING_EQUITY,
    TRADE_ACTIONS,
    Limits,
    current_limits,
)
from trading_crew.tools.market_tools import price_facts


def shares_to_buy(price: float, account: Account, shares_held: int, limits: Limits) -> int:
    """Whole shares to buy: within the position limit, the order limit and the cash."""
    room_in_position = limits.max_position_pct * account.equity - shares_held * price
    budget = min(room_in_position, limits.max_order_value, account.cash)
    return max(0, math.floor(budget / price))


def order_id_for(ticker: str) -> str:
    """TICKER-YYYYMMDD. The same id twice in a day is refused (one order per stock per day)."""
    return f"{ticker}-{market_today():%Y%m%d}"


def make_order_plan(
    ticker: str, action: Action, confidence: float, price: float, broker: Broker
) -> OrderPlan:
    """Python sizes the order: BUY within the limits, SELL everything we hold."""
    held = broker.get_shares(ticker)
    if action == Action.BUY:
        quantity = shares_to_buy(price, broker.get_account(), held, current_limits())
    else:
        quantity = held
    return OrderPlan(
        ticker=ticker,
        action=action,
        quantity=quantity,
        price=price,
        confidence=confidence,
        client_order_id=order_id_for(ticker),
    )


def is_drawdown_hit(account: Account) -> bool:
    """True if the account fell 10% or more below the starting money."""
    return account.equity <= STARTING_EQUITY * (1 - MAX_DRAWDOWN_PCT)


def _size_problems(plan: OrderPlan, account: Account, held: int, limits: Limits) -> list[str]:
    """Problems with the size of this order."""
    if plan.action == Action.SELL:
        return [] if plan.quantity <= held else [f"We hold only {held} shares to sell."]
    problems = []
    if plan.estimated_value > limits.max_order_value:
        problems.append(f"Order is over the ${limits.max_order_value:,.0f} order limit.")
    if plan.estimated_value > account.cash:
        problems.append("Not enough cash.")
    if (held + plan.quantity) * plan.price > limits.max_position_pct * account.equity:
        problems.append(f"Position would be over {limits.max_position_pct:.0%} of the account.")
    invested_after = account.equity - account.cash + plan.estimated_value
    if invested_after > MAX_TOTAL_INVESTED_PCT * account.equity:
        problems.append(f"Total invested would be over {MAX_TOTAL_INVESTED_PCT:.0%}.")
    return problems


def _account_problems(
    plan: OrderPlan, account: Account, orders_today: list[str], limits: Limits
) -> list[str]:
    """Problems with today's trading or the account as a whole."""
    problems = []
    trades, max_trades = len(orders_today), limits.max_trades_per_day
    if trades >= max_trades:
        problems.append(f"Already {trades} trades today (max {max_trades}).")
    if plan.client_order_id in orders_today:
        problems.append(f"Already placed an order for {plan.ticker} today.")
    if account.equity <= account.last_equity * (1 - MAX_DAILY_LOSS_PCT):
        problems.append(f"Account is down {MAX_DAILY_LOSS_PCT:.0%} or more today.")
    if is_drawdown_hit(account):
        problems.append(f"Account is down {MAX_DRAWDOWN_PCT:.0%} or more from the start.")
    return problems


def check_risk_rules(plan: OrderPlan, broker: Broker) -> list[str]:
    """Every problem with this order, using FRESH broker data. Empty list = allowed."""
    limits = current_limits()
    account = broker.get_account()
    problems = []
    if plan.ticker not in ALLOWED_SYMBOLS:
        problems.append(f"{plan.ticker} is not on the allowed list.")
    if plan.action not in TRADE_ACTIONS:
        problems.append(f"{plan.action.value} is not a trade.")
    if plan.quantity <= 0:
        problems.append("The share count is 0 (no shares to sell, or no room within the limits).")
    if plan.confidence < MIN_CONFIDENCE_TO_TRADE:
        problems.append(f"Confidence is below {MIN_CONFIDENCE_TO_TRADE}.")
    if plan.price < MIN_STOCK_PRICE:
        problems.append(f"Price is below ${MIN_STOCK_PRICE:.0f}.")
    problems += _size_problems(plan, account, broker.get_shares(plan.ticker), limits)
    problems += _account_problems(plan, account, broker.orders_today(), limits)
    if limits.require_market_open and not broker.is_market_open():
        problems.append("The US market is closed (see require_market_open in settings.yaml).")
    return problems


def plan_trade(
    ticker: str, decision: Decision, review: RiskReview | None, broker: Broker
) -> tuple[OrderPlan | None, list[str]]:
    """Python's final call: trade only if the judge wants to, the reviewer approved,
    AND every risk rule passes. Returns (plan, []) or (None, reasons for no trade)."""
    if decision.action not in TRADE_ACTIONS:
        return None, ["The judge said HOLD."]
    if review is None or not review.approved:
        return None, ["The risk reviewer did not approve.", *(review.issues if review else [])]
    price = price_facts(ticker).price
    plan = make_order_plan(ticker, decision.action, decision.confidence, price, broker)
    problems = check_risk_rules(plan, broker)
    return (None, problems) if problems else (plan, [])
