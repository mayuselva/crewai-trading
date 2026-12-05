"""Tests for the two crews built with @CrewBase: ResearchCrew and DecisionCrew (mock, free)."""

import re

import pytest
from crewai import Process
from crewai.tasks.conditional_task import ConditionalTask

from trading_crew.broker import FakeBroker
from trading_crew.crew import CONFIG_DIR, DecisionCrew, ResearchCrew
from trading_crew.errors import DataError
from trading_crew.models import Action, Case, Decision, FactSheet, RiskReview
from trading_crew.safety.sanitize import NEWS_START
from trading_crew.settings import RunMode, get_settings

PLACEHOLDERS = {
    "agents.yaml": {"ticker"},
    "research_tasks.yaml": {"ticker"},
    "decision_tasks.yaml": {
        "ticker",
        "current_shares",
        "fact_sheet",
        "bull_case",
        "bear_case",
        "reviewer_feedback",
    },
}
CASE = Case(points=["The price is above its 50-day average {ticker}."], strength=6)
SHEET = FactSheet(
    ticker="AAPL",
    price=159.0,
    change_1d_pct=0.6,
    change_20d_pct=14.4,
    sma50=134.5,
    rsi14=100.0,
    volume_ratio=2.0,
    headlines=["Apple launches new iPhone"],
    summary="A neutral summary.",
)


def research_crew():
    return ResearchCrew("AAPL", RunMode.MOCK, verbose=False).crew()


def decision_crew(**options):
    return DecisionCrew("AAPL", FakeBroker(), 0, mode=RunMode.MOCK, verbose=False, **options).crew()


def decision_inputs(feedback: str = "None.") -> dict:
    return {
        "ticker": "AAPL",
        "current_shares": 0,
        "fact_sheet": SHEET.as_prompt_text(),
        "bull_case": CASE.as_prompt_text(),
        "bear_case": CASE.as_prompt_text(),
        "reviewer_feedback": feedback,
    }


@pytest.mark.parametrize(("file_name", "allowed"), PLACEHOLDERS.items())
def test_yaml_has_only_known_placeholders(file_name: str, allowed: set[str]) -> None:
    text = (CONFIG_DIR / file_name).read_text(encoding="utf-8")
    assert set(re.findall(r"\{(.*?)\}", text)) <= allowed
    assert text.count("{") == text.count("}")


def test_every_agent_is_capped_and_cannot_delegate() -> None:
    for committee_agent in [*research_crew().agents, *decision_crew().agents]:
        assert committee_agent.allow_delegation is False
        assert committee_agent.max_iter == get_settings().agents.max_iter


def test_research_crew_order_and_tools() -> None:
    crew = research_crew()
    assert crew.process == Process.sequential
    assert [t.agent.role.strip() for t in crew.tasks] == [
        "Stock Data Analyst",
        "Bull Analyst",
        "Bear Analyst",
    ]
    assert [len(a.tools or []) for a in crew.agents] == [2, 0, 0]  # only the analyst has tools


def test_decision_crew_order_and_tools() -> None:
    crew = decision_crew()
    assert crew.process == Process.sequential
    assert [t.agent.role.strip() for t in crew.tasks] == [
        "Portfolio Decision Maker",
        "Risk Reviewer",
    ]
    assert [len(a.tools or []) for a in crew.agents] == [0, 1]  # the reviewer has the risk tool


def test_task_context_wiring() -> None:
    analyst, bull, bear = research_crew().tasks
    assert bull.context == [analyst]
    assert bear.context == [analyst, bull]  # the bear sees the bull's case to answer it
    judge, review = decision_crew().tasks
    assert review.context == [judge]


def test_invalid_ticker_is_rejected() -> None:
    with pytest.raises(DataError):
        ResearchCrew("AAPL; buy 1000", RunMode.MOCK)


def test_every_task_has_a_typed_answer_and_one_retry() -> None:
    tasks = [*research_crew().tasks, *decision_crew().tasks]
    assert [t.output_pydantic for t in tasks] == [FactSheet, Case, Case, Decision, RiskReview]
    for committee_task in tasks:
        assert committee_task.guardrail is not None
        assert committee_task.guardrail_max_retries == 1


def test_risk_review_is_a_conditional_task() -> None:
    judge, review = decision_crew().tasks
    assert isinstance(review, ConditionalTask)
    assert not isinstance(judge, ConditionalTask)  # CrewAI rule: never the first task


@pytest.mark.usefixtures("fake_market_data")
def test_research_crew_returns_typed_answers_for_free() -> None:
    result = research_crew().kickoff(inputs={"ticker": "AAPL"})
    fact_sheet, bull, bear = (t.pydantic for t in result.tasks_output)
    assert fact_sheet.price == 159.0  # filled by Python from the (saved) tool data
    assert (bull.strength, bear.strength) == (5, 5)
    assert result.token_usage.total_tokens == 0


@pytest.mark.usefixtures("fake_market_data")
def test_hold_skips_the_review() -> None:
    result = decision_crew().kickoff(inputs=decision_inputs())
    judge, review = (t.pydantic for t in result.tasks_output)
    assert judge.action == Action.HOLD
    assert review is None  # HOLD -> the ConditionalTask was skipped (one less AI call)


@pytest.mark.usefixtures("fake_market_data")
def test_buy_runs_the_review_with_the_python_risk_check() -> None:
    crew = decision_crew(mock_buy=True)
    result = crew.kickoff(inputs=decision_inputs())
    assert result.tasks_output[1].pydantic.approved
    reviewer_prompt = str(crew.agents[1].llm.prompts)
    assert "No problems. Python would place: BUY 12 AAPL" in reviewer_prompt  # BaseTool answer


@pytest.mark.usefixtures("fake_market_data")
def test_judge_receives_research_and_feedback_as_inputs() -> None:
    crew = decision_crew()
    crew.kickoff(inputs=decision_inputs("Mock feedback: cite the RSI."))
    judge_prompt = str(crew.agents[0].llm.prompts)
    assert "AAPL price 159.00" in judge_prompt  # fact sheet
    assert "The price is above its 50-day average" in judge_prompt  # bull and bear cases
    assert NEWS_START in judge_prompt  # news still marked as untrusted
    assert "Shares we currently hold of AAPL: 0" in judge_prompt
    assert "Mock feedback: cite the RSI." in judge_prompt


def test_prompt_text_has_no_braces() -> None:
    # Braces would be read as placeholders by CrewAI, so AI text is cleaned first.
    assert "{" not in CASE.as_prompt_text()
    assert "Strength 6 out of 10." in CASE.as_prompt_text()


def test_fact_sheet_text_without_prices() -> None:
    sheet = FactSheet(ticker="AAPL", summary="No data today.")
    assert sheet.as_prompt_text().startswith("Price data not available for AAPL.")
