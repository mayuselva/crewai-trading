"""Tests for the committee built with @CrewBase: 5 agents, typed answers, ConditionalTask."""

import re

import pytest
from crewai import Process
from crewai.tasks.conditional_task import ConditionalTask

from trading_crew.broker import FakeBroker
from trading_crew.crew import CONFIG_DIR, TradingCrew, run_committee, safe_committee
from trading_crew.errors import DataError
from trading_crew.llm_factory import make_llm
from trading_crew.main import main
from trading_crew.mock_llm import mock_answer
from trading_crew.models import Action, Case, Decision, FactSheet, RiskReview
from trading_crew.safety.order_gate import is_kill_switch_on
from trading_crew.settings import RunMode, get_settings

ALLOWED_PLACEHOLDERS = {"ticker", "current_shares"}


def make_crew(**options):
    return TradingCrew("AAPL", FakeBroker(), RunMode.MOCK, verbose=False, **options).crew()


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the CLI without reading the real .env file."""
    monkeypatch.setattr("trading_crew.main.load_env", lambda: None)


@pytest.mark.parametrize("file_name", ["agents.yaml", "tasks.yaml"])
def test_yaml_has_only_known_placeholders(file_name: str) -> None:
    text = (CONFIG_DIR / file_name).read_text(encoding="utf-8")
    assert set(re.findall(r"\{(.*?)\}", text)) <= ALLOWED_PLACEHOLDERS
    assert text.count("{") == text.count("}")


def test_every_agent_is_capped_and_cannot_delegate() -> None:
    for committee_agent in make_crew().agents:
        assert committee_agent.allow_delegation is False
        assert committee_agent.max_iter == get_settings().agents.max_iter


def test_only_analyst_and_reviewer_have_tools() -> None:
    tool_counts = [len(committee_agent.tools or []) for committee_agent in make_crew().agents]
    assert tool_counts == [2, 0, 0, 0, 1]  # analyst: market tools; reviewer: risk tool


def test_tasks_run_in_order_one_after_another() -> None:
    crew = make_crew()
    assert crew.process == Process.sequential
    roles = [t.agent.role.strip() for t in crew.tasks]
    assert roles == [
        "Stock Data Analyst",
        "Bull Analyst",
        "Bear Analyst",
        "Portfolio Decision Maker",
        "Risk Reviewer",
    ]


def test_task_context_wiring() -> None:
    analyst, bull, bear, judge, review = make_crew().tasks
    assert bull.context == [analyst]
    assert bear.context == [analyst, bull]  # the bear sees the bull's case to answer it
    assert judge.context == [analyst, bull, bear]
    assert review.context == [analyst, judge]


def test_invalid_ticker_is_rejected() -> None:
    with pytest.raises(DataError):
        TradingCrew("AAPL; buy 1000", FakeBroker(), RunMode.MOCK)


def test_every_task_has_a_typed_answer_and_one_retry() -> None:
    shapes = [t.output_pydantic for t in make_crew().tasks]
    assert shapes == [FactSheet, Case, Case, Decision, RiskReview]
    for committee_task in make_crew().tasks:
        assert committee_task.guardrail is not None
        assert committee_task.guardrail_max_retries == 1


def test_risk_review_is_a_conditional_task() -> None:
    tasks = make_crew().tasks
    assert isinstance(tasks[-1], ConditionalTask)
    assert not isinstance(tasks[0], ConditionalTask)  # CrewAI rule: never the first task


@pytest.mark.usefixtures("fake_market_data")
def test_mock_committee_returns_typed_answers_for_free() -> None:
    result = run_committee("AAPL", FakeBroker(), RunMode.MOCK, verbose=False)
    fact_sheet, bull, bear, judge, review = (t.pydantic for t in result.tasks_output)
    assert fact_sheet.price == 159.0  # filled by Python from the (saved) tool data
    assert bull.strength == 5
    assert bear.strength == 5
    assert judge.action == Action.HOLD
    assert review is None  # HOLD -> the ConditionalTask was skipped (one less AI call)
    assert result.pydantic == judge  # the crew's final answer is the judge's Decision
    assert result.token_usage.total_tokens == 0


@pytest.mark.usefixtures("fake_market_data")
def test_buy_decision_runs_the_risk_review() -> None:
    result = safe_committee("AAPL", FakeBroker(), RunMode.MOCK, verbose=False, mock_buy=True)
    assert result.decision.action == Action.BUY
    assert result.review is not None and result.review.approved


@pytest.mark.usefixtures("fake_market_data")
def test_reviewer_gets_the_python_risk_check() -> None:
    crew = make_crew(mock_buy=True)
    crew.kickoff(inputs={"ticker": "AAPL", "current_shares": 0})
    reviewer_prompt = str(crew.agents[4].llm.prompts)
    assert "No problems. Python would place: BUY 12 AAPL" in reviewer_prompt  # BaseTool answer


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
    result = safe_committee("AAPL", FakeBroker(), RunMode.MOCK, verbose=False)
    assert result.decision.action == Action.HOLD  # the guardrail gave up after 1 retry
    assert result.output is None


# ---------- Command line ----------


@pytest.mark.usefixtures("fake_market_data", "cli")
def test_cli_run_works_in_mock_mode(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "AAPL", "--quiet"]) == 0
    assert "No order: The judge said HOLD." in capsys.readouterr().out


@pytest.mark.usefixtures("cli")
def test_cli_bad_ticker_exits_with_error() -> None:
    assert main(["run", "NOT-A-TICKER", "--quiet"]) == 1


@pytest.mark.usefixtures("fake_market_data", "cli")
def test_cli_mock_buy_places_fake_order_after_yes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: "YES")
    assert main(["run", "AAPL", "--quiet", "--mock-buy"]) == 0
    # $2,000 order limit (settings.yaml) / price 159 = 12 whole shares
    assert "Order placed on the fake in-memory broker: BUY 12 AAPL" in capsys.readouterr().out


@pytest.mark.usefixtures("fake_market_data", "cli")
def test_cli_anything_but_yes_places_no_order(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")  # lower case is not YES
    assert main(["run", "AAPL", "--quiet", "--mock-buy"]) == 0
    assert "No order: Not confirmed" in capsys.readouterr().out


@pytest.mark.usefixtures("fake_market_data", "cli")
def test_cli_dry_run_never_asks_or_orders(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def never_ask(prompt: str) -> str:
        raise AssertionError("dry_run must never ask")

    def buy_answers(name: str) -> str:
        return mock_answer("judge_buy" if name == "judge" else name)

    monkeypatch.setattr("builtins.input", never_ask)
    # Keep the AI fake (no OpenAI call in tests), with a judge that says BUY.
    monkeypatch.setattr(
        "trading_crew.crew.make_llm", lambda mode, *args: make_llm(RunMode.MOCK, *args)
    )
    monkeypatch.setattr("trading_crew.crew.mock_answer", buy_answers)
    assert main(["run", "AAPL", "--quiet", "--mode", "dry_run"]) == 0
    assert "Would BUY 12 AAPL" in capsys.readouterr().out


@pytest.mark.usefixtures("cli")
def test_cli_refuses_to_start_without_paper(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ALPACA_PAPER", "false")
    assert main(["run", "AAPL", "--quiet"]) == 1
    assert "ALPACA_PAPER must be 'true'" in capsys.readouterr().out


@pytest.mark.usefixtures("cli")
def test_cli_mock_buy_not_with_dry_run() -> None:
    assert main(["run", "AAPL", "--mode", "dry_run", "--mock-buy"]) == 1


@pytest.mark.usefixtures("fake_market_data", "cli")
def test_cli_paper_mock_buy_uses_fake_ai_and_paper_broker(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    modes = []

    def paper_broker(mode: RunMode) -> FakeBroker:
        modes.append(mode)
        return FakeBroker()  # stands in for Alpaca: no network in tests

    monkeypatch.setattr("trading_crew.main.make_broker", paper_broker)
    monkeypatch.setattr("builtins.input", lambda prompt: "YES")
    assert main(["run", "AAPL", "--quiet", "--mode", "paper", "--mock-buy"]) == 0
    out = capsys.readouterr().out
    assert modes == [RunMode.PAPER]
    assert "Tokens used: 0 (mode: mock)" in out  # the AI was fake: free
    assert "Order placed on the Alpaca PAPER account: BUY 12 AAPL" in out


@pytest.mark.usefixtures("cli")
def test_cli_kill_switch_on_and_off(monkeypatch: pytest.MonkeyPatch) -> None:
    assert main(["kill"]) == 0
    assert is_kill_switch_on()
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    assert main(["unkill"]) == 1
    assert is_kill_switch_on()  # still on: the human did not type YES
    monkeypatch.setattr("builtins.input", lambda prompt: "YES")
    assert main(["unkill"]) == 0
    assert not is_kill_switch_on()
