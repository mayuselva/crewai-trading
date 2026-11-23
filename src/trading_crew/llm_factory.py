"""The ONE place where AI models are created.

Learning note: in CrewAI, `LLM` says which AI model an agent uses. Each agent can
have its own. We build every model here, reading settings.yaml, so the model name,
temperature and max_tokens are never repeated or hard-coded elsewhere.
"""

import os

from crewai import LLM, BaseLLM

from trading_crew.errors import ConfigError
from trading_crew.mock_llm import MOCK_MODEL_NAME, MockLLM
from trading_crew.settings import RunMode, get_settings

API_KEY_ENV = "OPENAI_API_KEY"


def make_llm(
    mode: RunMode, canned_answer: str = "Mock answer.", tool_steps: list[str] | None = None
) -> BaseLLM:
    """Return a fake model in mock mode, or the real (paid) model in dry_run mode.

    `canned_answer` and `tool_steps` are only used by the fake model.
    Raises ConfigError in dry_run mode when no OpenAI key is set.
    """
    llm_settings = get_settings().llm
    if mode == RunMode.MOCK:
        return MockLLM(
            model=MOCK_MODEL_NAME, canned_answer=canned_answer, tool_steps=tool_steps or []
        )

    if not os.environ.get(API_KEY_ENV):
        raise ConfigError(f"{API_KEY_ENV} is not set. Add it to .env, or use --mode mock (free).")
    return LLM(
        model=llm_settings.model,
        temperature=llm_settings.temperature,
        max_tokens=llm_settings.max_tokens,
    )
