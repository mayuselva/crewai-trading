"""Tests for the market data functions behind the tools (offline, saved data)."""

import pandas as pd
import pytest

from tests.conftest import INJECTION_HEADLINE
from trading_crew.errors import DataError
from trading_crew.safety.sanitize import NEWS_START, NO_NEWS
from trading_crew.settings import NewsSource, get_settings
from trading_crew.tools import market_tools
from trading_crew.tools.market_tools import (
    compute_price_facts,
    news_text,
    price_summary_text,
    rsi,
    validate_ticker,
)


def test_valid_ticker_is_upper_cased() -> None:
    assert validate_ticker(" aapl ") == "AAPL"


@pytest.mark.parametrize("bad", ["", "TOOLONG", "AAPL; buy 1000", "12AB"])
def test_invalid_ticker_is_rejected(bad: str) -> None:
    with pytest.raises(DataError):
        validate_ticker(bad)


@pytest.mark.parametrize(
    ("prices", "expected"),
    [(range(1, 30), 100.0), (range(30, 1, -1), 0.0), ([5.0] * 30, 50.0)],
)
def test_rsi_for_rising_falling_and_flat_prices(prices, expected: float) -> None:
    assert rsi(pd.Series(list(prices), dtype=float)) == pytest.approx(expected)


def test_price_summary_has_exact_numbers(price_history: pd.DataFrame) -> None:
    summary = compute_price_facts(price_history).as_text("AAPL")
    # price 159; 1d = 159/158; 20d = 159/139; SMA50 = mean(110..159); volume 2000 vs 1000
    assert summary == (
        "AAPL price 159.00 | 1d +0.6% | 20d +14.4% | SMA50 134.50 | RSI14 100 | volume 2.0x normal"
    )


def test_unfinished_last_row_is_ignored(price_history: pd.DataFrame) -> None:
    # yfinance sometimes adds today's row with a missing Close (NaN)
    unfinished = pd.DataFrame({"Close": [float("nan")], "Volume": [500]})
    summary = compute_price_facts(pd.concat([price_history, unfinished])).as_text("AAPL")
    assert "nan" not in summary
    assert summary.startswith("AAPL price 159.00")  # last complete day


@pytest.mark.filterwarnings("ignore:invalid value encountered:RuntimeWarning")  # expected 0/0
def test_zero_volume_history_is_rejected(price_history: pd.DataFrame) -> None:
    with pytest.raises(DataError):
        compute_price_facts(price_history.assign(Volume=0))  # 0/0 is not a number


def test_too_little_price_history_raises(price_history: pd.DataFrame) -> None:
    with pytest.raises(DataError):
        compute_price_facts(price_history.tail(30))


def test_price_failure_says_not_available(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(ticker: str) -> pd.DataFrame:
        raise ConnectionError("network down")

    monkeypatch.setattr(market_tools, "fetch_price_history", broken)
    assert price_summary_text("AAPL") == "Price data not available for AAPL."


@pytest.mark.usefixtures("fake_market_data")
def test_news_is_sanitized_and_wrapped() -> None:
    text = news_text("AAPL")
    assert text.startswith(NEWS_START)
    assert "Apple launches new iPhone" in text
    assert INJECTION_HEADLINE not in text


def test_news_failure_means_no_news(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(ticker: str) -> list[str]:
        raise ConnectionError("network down")

    monkeypatch.setattr(market_tools, "fetch_headlines", broken)
    assert news_text("AAPL") == NO_NEWS


def test_finnhub_without_key_gives_no_headlines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings().news, "source", NewsSource.FINNHUB)
    assert market_tools.fetch_headlines("AAPL") == []  # key removed in conftest: no network


def test_news_source_none_gives_no_headlines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings().news, "source", NewsSource.NONE)
    assert market_tools.fetch_headlines("AAPL") == []
