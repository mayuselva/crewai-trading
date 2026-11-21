"""Tests for settings loading and validation."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from trading_crew.settings import RunMode, get_settings, load_settings


def test_project_settings_load_with_budget_limits() -> None:
    settings = get_settings()
    assert settings.llm.model.startswith("openai/")
    assert 0 < settings.llm.max_tokens <= 2000
    assert 2 <= settings.agents.max_iter <= 3


def test_default_mode_is_mock() -> None:
    assert get_settings().default_mode == RunMode.MOCK


def test_too_many_agent_iterations_is_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "settings.yaml"
    bad.write_text(
        "llm: {model: openai/x, temperature: 0.2, max_tokens: 400}\nagents: {max_iter: 10}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_settings(bad)
