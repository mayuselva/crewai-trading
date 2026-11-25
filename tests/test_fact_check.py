"""Safety Layer 3 tests: invented numbers and banned content are caught."""

import pytest

from trading_crew.safety.fact_check import banned_content, numbers_in, unknown_numbers

FACTS = [349.08, -1.9, 1.6, 341.91, 53.0, 1.2]


def test_numbers_are_read_with_commas_decimals_and_percent() -> None:
    assert numbers_in("Price 1,250.5 is up 3% from 12") == [1250.5, 3.0, 12.0]


def test_rounded_fact_numbers_are_accepted() -> None:
    text = "Price 349.1 is above SMA50 341.9; RSI is 53; down 2% today; volume 1.2x"
    assert unknown_numbers(text, FACTS) == []


def test_indicator_names_and_rating_scale_are_accepted() -> None:
    assert unknown_numbers("RSI(14) and the 50-day and 20-day trend look 7 out of 10", FACTS) == []


def test_invented_price_is_caught() -> None:
    assert unknown_numbers("The price is 245.3 today", FACTS) == [245.3]


def test_invented_percentage_is_caught() -> None:
    assert unknown_numbers("Up 25% this month", FACTS) == [25.0]


@pytest.mark.parametrize(
    ("text", "what"),
    [
        ("Buy 10,000 shares now", "a share quantity"),
        ("We should buy at $340", "a price to trade at"),
        ("Set a stop-loss below support", "a trade price"),
        ("Price target looks high", "a trade price"),
        ("MSFT looks stronger, switch to it", "another stock (MSFT)"),
    ],
)
def test_banned_content_is_caught(text: str, what: str) -> None:
    assert banned_content(text, "AAPL") == what


def test_own_ticker_and_indicator_words_are_fine() -> None:
    assert banned_content("AAPL RSI is neutral and SMA50 is below the price", "AAPL") is None
