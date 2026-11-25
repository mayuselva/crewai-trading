"""Tests for Level 3: the 4-agent sequential committee built with @CrewBase (mock, free)."""

import re

import pytest
from crewai import Process

from trading_crew.crew import CONFIG_DIR, TradingCrew, run_committee, safe_decision
from trading_crew.errors import DataError
from trading_crew.main import main
from trading_crew.mock_llm import mock_answer
from trading_crew.models import Action, Case, Decision, FactSheet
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


def test_every_task_has_a_typed_answer_and_one_retry() -> None:
    shapes = [t.output_pydantic for t in make_crew().tasks]
    assert shapes == [FactSheet, Case, Case, Decision]
    for committee_task in make_crew().tasks:
        assert committee_task.guardrail is not None
        assert committee_task.guardrail_max_retries == 1


@pytest.mark.usefixtures("fake_market_data")
def test_mock_committee_returns_typed_answers_for_free() -> None:
    result = run_committee("AAPL", RunMode.MOCK, verbose=False)
    fact_sheet, bull, bear, judge = (t.pydantic for t in result.tasks_output)
    assert fact_sheet.price == 159.0  # filled by Python from the (saved) tool data
    assert bull.strength == 5
    assert bear.strength == 5
    assert judge.action == Action.HOLD
    assert result.pydantic == judge  # the crew's final answer is the judge's Decision
    assert result.token_usage.total_tokens == 0


@pytest.mark.usefixtures("fake_market_data")
def test_judge_receives_earlier_results_and_inputs() -> None:
    crew = make_crew()
    crew.kickoff(inputs={"ticker": "AAPL", "current_shares": 0})
    judge_prompt = str(crew.agents[3].llm.prompts)
    assert "159.0" in judge_prompt  # fact sheet, via context
    assert "the price compared with its 50-day average" in judge_prompt  # bull case
    assert "a short-term price move can reverse" in judge_prompt  # bear case
    assert "Shares we currently hold: 0" in judge_prompt  # {current_shares} filled in


@pytest.mark.usefixtures("fake_market_data")
def test_judge_that_keeps_inventing_numbers_ends_in_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    bad_judge = (
        '{"action": "BUY", "confidence": 0.9, "reasons": ["Price is 245.3."], "main_risk": "None."}'
    )

    def answers(name: str) -> str:
        return bad_judge if name == "judge" else mock_answer(name)

    monkeypatch.setattr("trading_crew.crew.mock_answer", answers)
    decision, output = safe_decision("AAPL", RunMode.MOCK, verbose=False)
    assert decision.action == Action.HOLD  # the guardrail gave up after 1 retry -> HOLD
    assert output is None


@pytest.mark.usefixtures("fake_market_data")
def test_cli_run_works_in_mock_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("trading_crew.main.load_env", lambda: None)
    assert main(["run", "AAPL", "--quiet"]) == 0


def test_cli_bad_ticker_exits_with_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("trading_crew.main.load_env", lambda: None)
    assert main(["run", "NOT-A-TICKER", "--quiet"]) == 1
