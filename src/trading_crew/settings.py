"""Load config/settings.yaml once into a typed Settings object, and load .env."""

import os
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_FILE = PROJECT_ROOT / "config" / "settings.yaml"


class RunMode(StrEnum):
    """How a run talks to the AI. Mock is the safe, free default."""

    MOCK = "mock"  # fake AI answers + fake in-memory broker, zero cost
    DRY_RUN = "dry_run"  # real AI (costs credit), fake broker, never places orders
    PAPER = "paper"  # real AI + Alpaca PAPER account (fake money), asks YES before orders


class NewsSource(StrEnum):
    """Where news headlines come from."""

    FINNHUB = "finnhub"  # needs FINNHUB_API_KEY (free plan)
    YFINANCE = "yfinance"  # no key needed
    NONE = "none"  # no news


class LLMSettings(BaseModel):
    """Which AI model to use and its limits."""

    model: str
    temperature: float = Field(ge=0, le=1)
    max_tokens: int = Field(gt=0, le=2000)  # every LLM must have a cap
    agent_models: dict[str, str] = {}  # optional per-agent model, e.g. judge: a stronger one


class AgentSettings(BaseModel):
    """Limits shared by every agent."""

    max_iter: int = Field(ge=2, le=3)  # project rule: 2 or 3 rounds only


class NewsSettings(BaseModel):
    """How much news to fetch."""

    source: NewsSource = NewsSource.FINNHUB
    max_headlines: int = Field(default=5, ge=0, le=5)  # small prompts save credits
    days: int = Field(default=3, ge=1, le=7)


class RiskSettings(BaseModel):
    """Optional risk limits. They can only make safety/limits.py STRICTER, never looser."""

    max_position_pct: float | None = Field(default=None, gt=0, le=1)
    max_order_value: float | None = Field(default=None, gt=0)
    max_trades_per_day: int | None = Field(default=None, ge=0)
    # The ONE setting that may loosen a rule (user's explicit request, 2026-11-25, for testing):
    # false = allow orders while the US market is closed (Alpaca queues them until it opens).
    require_market_open: bool = True


class Settings(BaseModel):
    """All project settings."""

    llm: LLMSettings
    agents: AgentSettings
    news: NewsSettings = NewsSettings()
    risk: RiskSettings = RiskSettings()
    default_mode: RunMode = RunMode.MOCK


def load_settings(path: Path) -> Settings:
    """Read and validate a settings YAML file."""
    with path.open(encoding="utf-8") as f:
        return Settings.model_validate(yaml.safe_load(f))


@lru_cache
def get_settings() -> Settings:
    """Return the project settings, loaded once and cached."""
    return load_settings(SETTINGS_FILE)


def load_env() -> None:
    """Load keys from .env and turn off CrewAI's anonymous telemetry and tracing.

    Values already set in the real environment (or in .env) win over these defaults.
    """
    load_dotenv(PROJECT_ROOT / ".env")
    os.environ.setdefault("OTEL_SDK_DISABLED", "true")
    os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
