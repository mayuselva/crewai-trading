"""Tests for make_llm: mock is free, real mode needs a key and has limits."""

import pytest

from trading_crew.errors import ConfigError
from trading_crew.llm_factory import make_llm, model_for
from trading_crew.mock_llm import DEFAULT_MOCK_ANSWER, MockLLM, mock_answer
from trading_crew.settings import RunMode, get_settings


def test_mock_mode_returns_fake_model_without_any_key() -> None:
    llm = make_llm(RunMode.MOCK, canned_answer="hello")
    assert isinstance(llm, MockLLM)
    assert llm.call([{"role": "user", "content": "hi"}]) == "hello"


def test_dry_run_without_key_refuses() -> None:
    with pytest.raises(ConfigError):
        make_llm(RunMode.DRY_RUN)


def test_agent_can_have_its_own_model(monkeypatch: pytest.MonkeyPatch) -> None:
    llm_settings = get_settings().llm
    monkeypatch.setattr(llm_settings, "agent_models", {"judge": "openai/strong-model"})
    assert model_for("judge") == "openai/strong-model"
    assert model_for("bull") == llm_settings.model  # no entry: default model


def test_missing_mock_answer_file_gives_default() -> None:
    assert mock_answer("no_such_agent") == DEFAULT_MOCK_ANSWER


def test_dry_run_model_uses_settings_and_max_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")  # only builds the object, no call
    llm = make_llm(RunMode.DRY_RUN)
    settings = get_settings().llm
    assert settings.model.endswith(llm.model)
    assert llm.max_tokens == settings.max_tokens
