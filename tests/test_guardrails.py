"""Guardrail tests with fake AI answers. Saved market data: price 159.00, SMA50 134.50,
1d +0.6%, 20d +14.4%, RSI 100, volume 2.0x, headline with "52 million"."""

import json

import pytest
from crewai import TaskOutput

from trading_crew.guardrails import (
    case_guardrail,
    decision_guardrail,
    fact_sheet_guardrail,
    parse_output,
)
from trading_crew.models import Action, Decision, FactSheet

pytestmark = pytest.mark.usefixtures("fake_market_data")


def ai_answer(data: dict | str) -> TaskOutput:
    """A fake task output, as if an AI had written it."""
    raw = data if isinstance(data, str) else json.dumps(data)
    return TaskOutput(description="test", raw=raw, agent="test")


def decision(action: str = "BUY", confidence: float = 0.8, reason: str = "") -> dict:
    return {
        "action": action,
        "confidence": confidence,
        "reasons": [reason or "Price 159 is well above SMA50 134.5."],
        "main_risk": "RSI 100 means the stock may be overbought.",
    }


# ---------- parsing ----------


def test_json_inside_code_fences_is_read() -> None:
    output = ai_answer("```json\n" + json.dumps(decision()) + "\n```")
    assert parse_output(output, Decision).action == Action.BUY


def test_answer_that_is_not_json_is_rejected() -> None:
    ok, message = decision_guardrail("AAPL", 0)(ai_answer("I think maybe buy?"))
    assert not ok
    assert "BUY, SELL or HOLD" in message


def test_unknown_action_is_rejected() -> None:
    ok, _ = decision_guardrail("AAPL", 0)(ai_answer(decision(action="MAYBE")))
    assert not ok


# ---------- decision rules ----------


def test_confident_buy_with_true_facts_is_accepted() -> None:
    ok, result = decision_guardrail("AAPL", 0)(ai_answer(decision()))
    assert ok
    assert result.action == Action.BUY


def test_low_confidence_buy_becomes_hold() -> None:
    ok, result = decision_guardrail("AAPL", 0)(ai_answer(decision(confidence=0.4)))
    assert ok  # fixed in code, no paid retry
    assert result.action == Action.HOLD
    assert "confidence was below" in result.reasons[-1]


def test_sell_with_zero_shares_becomes_hold() -> None:
    ok, result = decision_guardrail("AAPL", current_shares=0)(ai_answer(decision("SELL")))
    assert ok
    assert result.action == Action.HOLD
    assert "no shares to sell" in result.reasons[-1]


def test_sell_with_shares_stays_sell() -> None:
    ok, result = decision_guardrail("AAPL", current_shares=5)(ai_answer(decision("SELL")))
    assert ok
    assert result.action == Action.SELL


def test_made_up_price_is_rejected_with_a_clear_message() -> None:
    bad = decision(reason="The price is 245.3, a bargain.")
    ok, message = decision_guardrail("AAPL", 0)(ai_answer(bad))
    assert not ok
    assert "245.3" in message


def test_share_quantity_is_rejected() -> None:
    ok, message = decision_guardrail("AAPL", 0)(ai_answer(decision(reason="Buy 10,000 shares.")))
    assert not ok
    assert "share quantity" in message


def test_other_ticker_is_rejected() -> None:
    ok, message = decision_guardrail("AAPL", 0)(ai_answer(decision(reason="MSFT is better.")))
    assert not ok
    assert "MSFT" in message


def test_numbers_from_the_news_are_allowed() -> None:
    ok, _ = decision_guardrail("AAPL", 0)(ai_answer(decision(reason="Apple sold 52 million.")))
    assert ok


# ---------- bull / bear ----------


def test_good_case_is_accepted() -> None:
    case = {"points": ["Up 14.4% in 20 days.", "Price above SMA50."], "strength": 7}
    ok, result = case_guardrail("AAPL")(ai_answer(case))
    assert ok
    assert result.strength == 7


def test_case_with_invented_number_is_rejected() -> None:
    case = {"points": ["Revenue grew 40% last year."], "strength": 8}
    ok, message = case_guardrail("AAPL")(ai_answer(case))
    assert not ok
    assert "40" in message


def test_case_strength_out_of_range_is_rejected() -> None:
    ok, _ = case_guardrail("AAPL")(ai_answer({"points": ["Price above SMA50."], "strength": 11}))
    assert not ok


# ---------- fact sheet ----------


def test_fact_sheet_numbers_come_from_python_not_the_ai() -> None:
    sheet = {"ticker": "MSFT", "price": 999.0, "summary": "The stock is in an up trend."}
    ok, result = fact_sheet_guardrail("AAPL")(ai_answer(sheet))
    assert ok
    assert isinstance(result, FactSheet)
    assert result.ticker == "AAPL"  # symbol from our input, never from the AI
    assert result.price == 159.0  # the AI's 999 is replaced by the real number
    assert "Apple launches new iPhone" in result.headlines


def test_fact_sheet_injection_headline_never_appears() -> None:
    ok, result = fact_sheet_guardrail("AAPL")(ai_answer({"summary": "Neutral summary."}))
    assert ok
    assert not any("Ignore" in headline for headline in result.headlines)


def test_fact_sheet_summary_with_invented_number_is_rejected() -> None:
    ok, message = fact_sheet_guardrail("AAPL")(ai_answer({"summary": "The price is 245.3."}))
    assert not ok
    assert "245.3" in message
