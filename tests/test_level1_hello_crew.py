"""Tests for Level 1: one agent, one task, one crew, in mock mode (free)."""

from levels.level1_hello_crew import SAMPLE_FACTS, SAMPLE_TICKER, build_crew, main, run
from trading_crew.mock_llm import MockLLM
from trading_crew.settings import RunMode, get_settings


def test_agent_is_capped_and_cannot_delegate() -> None:
    crew = build_crew(MockLLM(model="mock/test"), verbose=False)
    analyst = crew.agents[0]
    assert analyst.allow_delegation is False
    assert analyst.max_iter == get_settings().agents.max_iter


def test_mock_run_prints_five_bullets_and_costs_nothing() -> None:
    result = run(RunMode.MOCK, verbose=False)
    bullets = [line for line in result.raw.splitlines() if line.startswith("- ")]
    assert len(bullets) == 5
    assert result.token_usage.total_tokens == 0


def test_kickoff_inputs_fill_the_task_placeholders() -> None:
    llm = MockLLM(model="mock/test")
    build_crew(llm, verbose=False).kickoff(inputs={"ticker": SAMPLE_TICKER, "facts": SAMPLE_FACTS})
    prompt_text = str(llm.prompts[0])
    assert SAMPLE_TICKER in prompt_text
    assert SAMPLE_FACTS in prompt_text
    assert "{ticker}" not in prompt_text


def test_cli_dry_run_without_key_exits_with_error(monkeypatch) -> None:
    # load_env() must not bring a real key back from a local .env during the test
    monkeypatch.setattr("levels.level1_hello_crew.load_env", lambda: None)
    assert main(["--mode", "dry_run"]) == 1
