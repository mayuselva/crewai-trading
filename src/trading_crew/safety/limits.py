"""Safety Layer 5: HARD risk limits, written as Python constants.

They are code, not YAML, so no prompt, setting or AI answer can loosen them.
settings.yaml (`risk:`) may only make some of them STRICTER: `current_limits()`
always takes the safer of the two values.
One exception, added at the user's explicit request for testing: `require_market_open`
can be set to false (orders while the market is closed are queued by Alpaca).
Never loosen these unless the user explicitly asks.
"""

import os

from pydantic import BaseModel

from trading_crew.errors import ConfigError
from trading_crew.models import Action
from trading_crew.settings import get_settings

ALLOWED_SYMBOLS = frozenset({"AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "SPY"})  # whitelist
TRADE_ACTIONS = frozenset({Action.BUY, Action.SELL})  # no short selling, options or margin

MAX_POSITION_PCT = 0.10  # max 10% of account equity in one stock
MAX_TOTAL_INVESTED_PCT = 0.50  # max 50% of equity invested in total
MAX_ORDER_VALUE = 5_000.0  # dollars per order
MAX_TRADES_PER_DAY = 3
MAX_DAILY_LOSS_PCT = 0.02  # down 2% today -> no more trades today
MAX_DRAWDOWN_PCT = 0.10  # down 10% from the start -> kill switch turns on
STARTING_EQUITY = 100_000.0  # Alpaca paper accounts start with $100,000
MIN_STOCK_PRICE = 5.0  # no penny stocks
MIN_CONFIDENCE_TO_TRADE = 0.6

PAPER_ENV = "ALPACA_PAPER"


class Limits(BaseModel):
    """The limits in use now: the hard limits, made stricter by settings if asked."""

    max_position_pct: float
    max_order_value: float
    max_trades_per_day: int
    require_market_open: bool = True


def _stricter(hard: float, wanted: float | None) -> float:
    """The smaller (safer) of the hard limit and the setting."""
    return hard if wanted is None else min(hard, wanted)


def current_limits() -> Limits:
    """The limits to use: settings can only lower the hard limits."""
    risk = get_settings().risk
    return Limits(
        max_position_pct=_stricter(MAX_POSITION_PCT, risk.max_position_pct),
        max_order_value=_stricter(MAX_ORDER_VALUE, risk.max_order_value),
        max_trades_per_day=int(_stricter(MAX_TRADES_PER_DAY, risk.max_trades_per_day)),
        require_market_open=risk.require_market_open,
    )


def require_paper_env() -> None:
    """Raise ConfigError unless ALPACA_PAPER=true. This project only does paper trading."""
    if os.environ.get(PAPER_ENV, "").strip().lower() != "true":
        raise ConfigError(
            f"{PAPER_ENV} must be 'true' (add {PAPER_ENV}=true to .env). "
            "This project only does paper trading."
        )
