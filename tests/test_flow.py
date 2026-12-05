"""Tests for the TradingFlow and the command line (mock AI + FakeBroker: free, offline).

The four paths from PLAN.md: HOLD, trade, reject -> retry -> approve, reject twice -> HOLD.
"""

import json

import pytest

from trading_crew.broker import FakeBroker
from trading_crew.errors import ConfigError
from trading_crew.flow import TradingFlow
from trading_crew.journal import read_audit
from trading_crew.llm_factory import make_llm
from trading_crew.main import main
from trading_crew.mock_llm import mock_answer
from trading_crew.models import Action, OrderPlan
from trading_crew.safety.order_gate import is_kill_switch_on
from trading_crew.settings import RunMode

REJECT = json.dumps(
    {
        "approved": False,
        "issues": ["Mock issue: the reasons do not match the facts."],
        "feedback_for_judge": "Mock feedback: cite the RSI.",
    }
)


def yes(plan: OrderPlan) -> bool:
    return True


def run_flow(broker: FakeBroker | None = None, **options) -> TradingFlow:
    """Run the flow for AAPL with the fake AI; options change the flow's settings."""
    settings = {"confirm_order": yes, "place_orders": True, "suppress_flow_events": True}
    flow = TradingFlow(broker=broker or FakeBroker(), **(settings | options))
    flow.kickoff(inputs={"ticker": "AAPL"})
    return flow


def reviewer_answers(monkeypatch: pytest.MonkeyPatch, reviews: list[str]) -> None:
    """The fake reviewer gives these answers, one per judge attempt."""
    remaining = list(reviews)

    def answers(name: str) -> str:
        return remaining.pop(0) if name == "risk_reviewer" else mock_answer(name)

    monkeypatch.setattr("trading_crew.crew.mock_answer", answers)


# ---------- The four paths ----------


@pytest.mark.usefixtures("fake_market_data")
def test_hold_path_places_no_order() -> None:
    state = run_flow().state
    assert state.decision.action == Action.HOLD
    assert state.review is None  # review skipped
    assert state.judge_attempts == 1
    assert state.order is None and state.order_result is None
    assert state.no_trade_reasons == ["The judge said HOLD."]


@pytest.mark.usefixtures("fake_market_data")
def test_trade_path_places_the_order() -> None:
    broker = FakeBroker()
    state = run_flow(broker, mock_buy=True).state
    assert state.order_result.placed
    assert broker.get_shares("AAPL") == 12  # Python sized it: $2,000 / 159
    assert state.judge_attempts == 1


@pytest.mark.usefixtures("fake_market_data")
def test_reject_then_retry_then_approve(monkeypatch: pytest.MonkeyPatch) -> None:
    reviewer_answers(monkeypatch, [REJECT, mock_answer("risk_reviewer")])
    broker = FakeBroker()
    state = run_flow(broker, mock_buy=True).state
    assert state.judge_attempts == 2  # only the DecisionCrew ran again
    assert state.review.approved
    assert state.order_result.placed


@pytest.mark.usefixtures("fake_market_data")
def test_reject_twice_ends_in_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    reviewer_answers(monkeypatch, [REJECT, REJECT])
    broker = FakeBroker()
    state = run_flow(broker, mock_buy=True).state
    assert state.judge_attempts == 2  # the loop is capped
    assert "The risk reviewer rejected twice." in state.no_trade_reasons
    assert broker.order_ids == []


@pytest.mark.usefixtures("fake_market_data")
def test_research_runs_once_even_when_the_judge_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    reviewer_answers(monkeypatch, [REJECT, REJECT])
    run_flow(mock_buy=True)
    steps = [line["step"] for line in read_audit()]
    assert steps.count("research") == 1
    assert steps.count("decide") == 2


@pytest.mark.usefixtures("fake_market_data")
def test_reviewer_feedback_reaches_the_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    reviewer_answers(monkeypatch, [REJECT, REJECT])
    judges = []

    def spy_llm(mode, name, *args):
        llm = make_llm(mode, name, *args)
        if name == "judge":
            judges.append(llm)
        return llm

    monkeypatch.setattr("trading_crew.crew.make_llm", spy_llm)
    run_flow(mock_buy=True)
    first_try, second_try = (str(judge.prompts) for judge in judges)
    assert "Mock feedback: cite the RSI." not in first_try
    assert "Mock feedback: cite the RSI." in second_try


# ---------- Fail safe ----------


@pytest.mark.usefixtures("fake_market_data")
def test_research_failure_ends_in_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError("AI is down")

    monkeypatch.setattr("trading_crew.flow.ResearchCrew", broken)
    state = run_flow(mock_buy=True).state
    assert state.decision.action == Action.HOLD
    assert state.judge_attempts == 0  # the judge never ran
    assert "research_failed" in [line["step"] for line in read_audit()]


@pytest.mark.usefixtures("fake_market_data")
def test_judge_that_keeps_inventing_numbers_ends_in_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    bad_judge = (
        '{"action": "BUY", "confidence": 0.9, "reasons": ["Price is 245.3."], "main_risk": "None."}'
    )

    def answers(name: str) -> str:
        return bad_judge if name == "judge" else mock_answer(name)

    monkeypatch.setattr("trading_crew.crew.mock_answer", answers)
    broker = FakeBroker()
    state = run_flow(broker).state
    assert state.decision.action == Action.HOLD  # the guardrail gave up after 1 retry
    assert broker.order_ids == []


@pytest.mark.usefixtures("fake_market_data")
def test_dry_run_plans_but_never_orders() -> None:
    broker = FakeBroker()
    state = run_flow(broker, mock_buy=True, place_orders=False).state
    assert state.order is not None and not state.order_result.placed
    assert broker.order_ids == []


def test_missing_api_key_is_reported_not_hidden() -> None:
    with pytest.raises(ConfigError):  # setup problems reach the user
        run_flow(ai_mode=RunMode.DRY_RUN)


# ---------- Audit log ----------


@pytest.mark.usefixtures("fake_market_data")
def test_every_run_is_in_the_audit_log_even_hold() -> None:
    flow = run_flow()
    lines = read_audit()
    assert [line["step"] for line in lines] == [
        "run_started",
        "research",
        "decide",
        "check",
        "run_finished",
    ]
    assert {line["run_id"] for line in lines} == {flow.state.id}
    assert all(line["time"].endswith("+00:00") for line in lines)  # UTC
    assert lines[-1]["action"] == "HOLD"


@pytest.mark.usefixtures("fake_market_data")
def test_audit_log_only_grows() -> None:
    run_flow()
    first = read_audit()
    run_flow(mock_buy=True)
    assert read_audit()[: len(first)] == first  # old lines unchanged


# ---------- Command line ----------


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the CLI without reading the real .env file."""
    monkeypatch.setattr("trading_crew.main.load_env", lambda: None)


@pytest.mark.usefixtures("fake_market_data", "cli")
def test_cli_run_works_in_mock_mode(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "AAPL", "--quiet"]) == 0
    out = capsys.readouterr().out
    assert "No order: The judge said HOLD." in out
    assert "Saved in logs" in out


@pytest.mark.usefixtures("cli")
def test_cli_bad_ticker_exits_with_error() -> None:
    assert main(["run", "NOT-A-TICKER", "--quiet"]) == 1


@pytest.mark.usefixtures("fake_market_data", "cli")
def test_cli_mock_buy_places_fake_order_after_yes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: "YES")
    assert main(["run", "AAPL", "--quiet", "--mock-buy"]) == 0
    out = capsys.readouterr().out
    assert out.index("FINAL DECISION") < out.index("PAPER ORDER CHECK")  # answers before YES
    assert "Order placed on the fake in-memory broker: BUY 12 AAPL" in out


@pytest.mark.usefixtures("fake_market_data", "cli")
def test_cli_anything_but_yes_places_no_order(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")  # lower case is not YES
    assert main(["run", "AAPL", "--quiet", "--mock-buy"]) == 0
    assert "No order: Not confirmed" in capsys.readouterr().out


@pytest.mark.usefixtures("fake_market_data", "cli")
def test_cli_kill_switch_blocks_and_still_shows_answers(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["kill"]) == 0
    assert main(["run", "AAPL", "--quiet", "--mock-buy"]) == 0
    out = capsys.readouterr().out
    assert "FINAL DECISION" in out
    assert "No order: Kill switch is on." in out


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
    assert "Tokens used: 0 (AI: mock)" in out  # the AI was fake: free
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


def test_flow_diagram_can_be_drawn(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathlib import Path

    from trading_crew.main import plot

    saved = []
    monkeypatch.setattr("builtins.print", lambda text: saved.append(text))
    assert plot(show=False) == 0
    assert Path(saved[0].split(": ", 1)[1]).exists()
