"""A fake AI model for mock mode: zero cost, no network.

Learning note: CrewAI lets you plug in your own model by subclassing `BaseLLM` and
writing one method, `call()`. CrewAI sends the prompt to `call()` and uses whatever
text comes back as the agent's answer. Here we just return a saved (canned) answer,
so Agents, Tasks and Crews run for real, but OpenAI is never called.
"""

from typing import Any

from crewai import BaseLLM
from pydantic import PrivateAttr

MOCK_MODEL_NAME = "mock/canned-answers"


class MockLLM(BaseLLM):
    """Returns the same canned answer for every call and remembers the prompts it got."""

    canned_answer: str = "Mock answer."
    _prompts: list[Any] = PrivateAttr(default_factory=list)

    def call(  # the parameter list is fixed by CrewAI's BaseLLM
        self,
        messages: Any,
        tools: Any = None,
        callbacks: Any = None,
        available_functions: Any = None,
        from_task: Any = None,
        from_agent: Any = None,
        response_model: Any = None,
    ) -> str:
        """Record the prompt (so tests can inspect it) and return the canned answer."""
        self._prompts.append(messages)
        return self.canned_answer

    @property
    def prompts(self) -> list[Any]:
        """Every prompt this fake model received, oldest first."""
        return self._prompts
