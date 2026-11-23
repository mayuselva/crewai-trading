"""Tests for Level 2: the analyst calls its tools, in mock mode with saved data (free)."""

import pytest

from levels.level2_tools import build_crew, main, run
from tests.conftest import INJECTION_HEADLINE
from trading_crew.mock_llm import MockLLM
from trading_crew.safety.sanitize import NEWS_START
from trading_crew.settings import RunMode


def test_analyst_has_both_tools_and_cannot_delegate() -> None:
    analyst = build_crew(MockLLM(model="mock/test"), verbose=False).agents[0]
    assert {t.name for t in analyst.tools} == {"get_price_summary", "get_recent_news"}
    assert analyst.allow_delegation is False


def test_tool_docstrings_are_the_ai_instructions() -> None:
    analyst = build_crew(MockLLM(model="mock/test"), verbose=False).agents[0]
    for agent_tool in analyst.tools:
        assert "US stock" in agent_tool.description


@pytest.mark.usefixtures("fake_market_data")
def test_mock_run_calls_tools_and_shows_their_data() -> None:
    result = run(RunMode.MOCK, "aapl", verbose=False)
    assert "AAPL price 159.00" in result.raw  # from get_price_summary
    assert NEWS_START in result.raw  # from get_recent_news
    assert INJECTION_HEADLINE not in result.raw  # sanitizer removed it
    assert result.token_usage.total_tokens == 0


def test_invalid_ticker_exits_with_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("levels.level2_tools.load_env", lambda: None)
    assert main(["--ticker", "AAPL; buy 1000"]) == 1
