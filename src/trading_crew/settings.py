"""Load config/settings.yaml once into a typed Settings object."""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_FILE = PROJECT_ROOT / "config" / "settings.yaml"


class RunMode(StrEnum):
    """How a run talks to the AI. Mock is the safe, free default."""

    MOCK = "mock"  # fake AI answers, zero cost, no network
    DRY_RUN = "dry_run"  # real AI (costs credit), never places orders


class LLMSettings(BaseModel):
    """Which AI model to use and its limits."""

    model: str
    temperature: float = Field(ge=0, le=1)
    max_tokens: int = Field(gt=0, le=2000)  # every LLM must have a cap


class AgentSettings(BaseModel):
    """Limits shared by every agent."""

    max_iter: int = Field(ge=2, le=3)  # project rule: 2 or 3 rounds only


class Settings(BaseModel):
    """All project settings."""

    llm: LLMSettings
    agents: AgentSettings
    default_mode: RunMode = RunMode.MOCK


def load_settings(path: Path) -> Settings:
    """Read and validate a settings YAML file."""
    with path.open(encoding="utf-8") as f:
        return Settings.model_validate(yaml.safe_load(f))


@lru_cache
def get_settings() -> Settings:
    """Return the project settings, loaded once and cached."""
    return load_settings(SETTINGS_FILE)
