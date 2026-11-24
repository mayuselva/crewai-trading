"""Tests for Level 3: the 4-agent sequential committee built with @CrewBase (mock, free)."""

import re

import pytest
from crewai import Process

from trading_crew.crew import CONFIG_DIR, TradingCrew, run_committee
from trading_crew.errors import DataError
from trading_crew.main import main
from trading_crew.settings import RunMode, get_settings

ALLOWED_PLACEHOLDERS = {"ticker", "current_shares"}


def make_crew():
    return TradingCrew("AAPL", RunMode.MOCK, verbose=False).crew()


@pytest.mark.parametrize("file_name", ["agents.yaml", "tasks.yaml"])
def test_yaml_has_only_known_placeholders(file_name: str) -> None:
    text = (CONFIG_DIR / file_name).read_text(encoding="utf-8")
    assert set(re.findall(r"\{(.*?)\}", text)) <= ALLOWED_PLACEHOLDERS
    assert text.count("{") == text.count("}")


def test_every_agent_is_capped_and_cannot_delegate() -> None:
    for committee_agent in make_crew().agents:
        assert committee_agent.allow_delegation is False
        assert committee_agent.max_iter == get_settings().agents.max_iter


def test_only_the_analyst_has_tools() -> None:
    tool_counts = [len(committee_agent.tools or []) for committee_agent in make_crew().agents]
    assert tool_counts == [2, 0, 0, 0]


def test_tasks_run_in_order_one_after_another() -> None:
    crew = make_crew()
    assert crew.process == Process.sequential
    roles = [t.agent.role.strip() for t in crew.tasks]
    assert roles == [
        "Stock Data Analyst",
        "Bull Analyst",
        "Bear Analyst",
        "Portfolio Decision Maker",
    ]


def test_task_context_wiring() -> None:
    analyst, bull, bear, judge = make_crew().tasks
    assert bull.context == [analyst]
    assert bear.context == [analyst, bull]  # the bear sees the bull's case to answer it
    assert judge.context == [analyst, bull, bear]


def test_invalid_ticker_is_rejected() -> None:
    with pytest.raises(DataError):
        TradingCrew("AAPL; buy 1000", RunMode.MOCK)


@pytest.mark.usefixtures("fake_market_data")
def test_mock_committee_runs_all_four_tasks_for_free() -> None:
    result = run_committee("AAPL", RunMode.MOCK, verbose=False)
    analyst, bull, bear, judge = (t.raw for t in result.tasks_output)
    assert "AAPL price 159.00" in analyst  # real tool result (saved data in tests)
    assert bull.startswith("Bull case")
    assert bear.startswith("Bear case")
    assert "Action: HOLD" in judge
    assert result.token_usage.total_tokens == 0


@pytest.mark.usefixtures("fake_market_data")
def test_judge_receives_earlier_results_and_inputs() -> None:
    crew = make_crew()
    crew.kickoff(inputs={"ticker": "AAPL", "current_shares": 0})
    judge_prompt = str(crew.agents[3].llm.prompts)
    assert "AAPL price 159.00" in judge_prompt  # fact sheet, via context
    assert "Bull case" in judge_prompt
    assert "Bear case" in judge_prompt
    assert "Shares we currently hold: 0" in judge_prompt  # {current_shares} filled in


@pytest.mark.usefixtures("fake_market_data")
def test_cli_run_works_in_mock_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("trading_crew.main.load_env", lambda: None)
    assert main(["run", "AAPL", "--quiet"]) == 0


def test_cli_bad_ticker_exits_with_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("trading_crew.main.load_env", lambda: None)
    assert main(["run", "NOT-A-TICKER", "--quiet"]) == 1
