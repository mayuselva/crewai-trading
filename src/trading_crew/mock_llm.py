"""A fake AI model for mock mode: zero cost, no OpenAI calls.

Learning note: CrewAI lets you plug in your own model by subclassing `BaseLLM` and
writing one method, `call()`. CrewAI sends the prompt to `call()` and uses whatever
text comes back as the agent's answer. Here we return pre-written text, so Agents,
Tasks, Crews and Tools all run for real, but OpenAI is never called.

How tool use works (CrewAI's text format):
  1. The model replies "Action: get_price_summary" + "Action Input: {...}".
  2. CrewAI runs that tool and adds "Observation: <tool result>" to the chat.
  3. The model is called again and finally replies "Final Answer: ...".
"""

import json
import re
from typing import Any

from crewai import BaseLLM
from pydantic import PrivateAttr

from trading_crew.settings import PROJECT_ROOT

MOCK_MODEL_NAME = "mock/canned-answers"
MOCK_ANSWERS_DIR = PROJECT_ROOT / "tests" / "fixtures" / "mock_answers"
DEFAULT_MOCK_ANSWER = "Mock answer."
_OBSERVATION = re.compile(r"Observation:\s*(.*)", re.DOTALL)


def mock_answer(name: str) -> str:
    """Canned answer saved in tests/fixtures/mock_answers/<name>.txt (or a default)."""
    path = MOCK_ANSWERS_DIR / f"{name}.txt"
    return path.read_text(encoding="utf-8").strip() if path.exists() else DEFAULT_MOCK_ANSWER


def tool_call_step(tool_name: str, arguments: dict[str, Any]) -> str:
    """Text that asks CrewAI to run one tool (the same format a real model uses)."""
    return (
        f"Thought: I need data from {tool_name}.\n"
        f"Action: {tool_name}\n"
        f"Action Input: {json.dumps(arguments)}"
    )


class MockLLM(BaseLLM):
    """Fake model. Plays `tool_steps` in order, then gives `canned_answer`.

    When tools were used, the tool results are added under the canned answer,
    so the final text shows real data even though no AI wrote it.
    """

    canned_answer: str = DEFAULT_MOCK_ANSWER
    tool_steps: list[str] = []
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
        """Record the prompt, then return the next tool step or the final answer."""
        self._prompts.append(messages)
        step = len(self._prompts) - 1
        if step < len(self.tool_steps):
            return self.tool_steps[step]
        if not self.tool_steps:
            return self.canned_answer
        results = "\n\n".join(_tool_results(messages))
        return (
            f"Thought: I now know the final answer\nFinal Answer: {self.canned_answer}\n\n{results}"
        )

    def get_input_tokens_count(
        self, messages: Any, tools: Any = None, response_model: Any = None
    ) -> int:
        """Rough size of a prompt (4 characters per token). Overridden only to skip
        CrewAI's 'approximate count' warning: the fake model costs nothing anyway."""
        return (len(str(messages)) + 3) // 4

    @property
    def prompts(self) -> list[Any]:
        """Every prompt this fake model received, oldest first."""
        return self._prompts


def _tool_results(messages: Any) -> list[str]:
    """Find the 'Observation:' tool results CrewAI added to the chat.

    Only the agent's own (assistant) messages count: CrewAI's instructions also
    contain the word 'Observation:' as an example of the format.
    """
    if not isinstance(messages, list):
        return []
    own_messages = [m for m in messages if m.get("role") == "assistant"]
    found = (_OBSERVATION.search(str(m.get("content", ""))) for m in own_messages)
    return [match.group(1).strip() for match in found if match]
