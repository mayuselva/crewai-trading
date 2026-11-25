"""The trading committee: Data Analyst -> Bull -> Bear -> Judge.

Learning notes:
- @CrewBase marks this class as a crew blueprint. It loads config/agents.yaml and
  config/tasks.yaml, so prompts live in YAML and code lives here.
- @agent / @task mark the methods that build each agent and task. CrewAI collects
  them automatically into self.agents and self.tasks (in the order they are written).
- In tasks.yaml, `agent: bull` links a task to the @agent method named `bull`, and
  `context: [...]` says which earlier task results the task can read.
- Process.sequential = tasks run one after another, like an assembly line.
- output_pydantic = the answer must fit a typed shape (models.py).
- guardrail = a Python check on the answer (guardrails.py).
"""

import logging

from crewai import Agent, BaseLLM, Crew, CrewOutput, Process, Task
from crewai.project import CrewBase, agent, crew, task
from pydantic import BaseModel

from trading_crew.errors import ConfigError, DataError
from trading_crew.guardrails import (
    MAX_RETRIES,
    Guardrail,
    case_guardrail,
    decision_guardrail,
    fact_sheet_guardrail,
)
from trading_crew.llm_factory import make_llm
from trading_crew.mock_llm import mock_answer
from trading_crew.models import Case, Decision, FactSheet
from trading_crew.settings import PROJECT_ROOT, RunMode, get_settings
from trading_crew.tools.market_tools import (
    get_price_summary,
    get_recent_news,
    market_tool_mock_steps,
    validate_ticker,
)

logger = logging.getLogger(__name__)

CONFIG_DIR = PROJECT_ROOT / "config"


@CrewBase
class TradingCrew:
    """Four agents that study one stock and end with a typed Decision (a suggestion only)."""

    agents_config = str(CONFIG_DIR / "agents.yaml")
    tasks_config = str(CONFIG_DIR / "tasks.yaml")

    def __init__(
        self,
        ticker: str,
        mode: RunMode = RunMode.MOCK,
        current_shares: int = 0,
        verbose: bool = True,
    ) -> None:
        self.ticker = validate_ticker(ticker)
        self.mode = mode
        self.current_shares = current_shares
        self.verbose = verbose

    def _build_agent(self, name: str, llm: BaseLLM, tools: list | None = None) -> Agent:
        """One pattern for every agent: prompts from YAML, same safety limits."""
        return Agent(
            config=self.agents_config[name],
            llm=llm,
            tools=tools or [],
            allow_delegation=False,
            max_iter=get_settings().agents.max_iter,
            verbose=self.verbose,
        )

    def _llm(self, name: str, tool_steps: list[str] | None = None) -> BaseLLM:
        """The model for one agent (fake in mock mode, real in dry_run mode)."""
        return make_llm(self.mode, name, mock_answer(name), tool_steps)

    def _build_task(self, name: str, shape: type[BaseModel], guardrail: Guardrail) -> Task:
        """One pattern for every task: instructions from YAML, typed answer, one guardrail."""
        return Task(
            config=self.tasks_config[name],
            output_pydantic=shape,
            guardrail=guardrail,
            guardrail_max_retries=MAX_RETRIES,
        )

    @agent
    def data_analyst(self) -> Agent:
        llm = self._llm("data_analyst", market_tool_mock_steps(self.ticker))
        return self._build_agent("data_analyst", llm, [get_price_summary, get_recent_news])

    @agent
    def bull(self) -> Agent:
        return self._build_agent("bull", self._llm("bull"))

    @agent
    def bear(self) -> Agent:
        return self._build_agent("bear", self._llm("bear"))

    @agent
    def judge(self) -> Agent:
        return self._build_agent("judge", self._llm("judge"))

    @task
    def analyst_task(self) -> Task:
        return self._build_task("analyst_task", FactSheet, fact_sheet_guardrail(self.ticker))

    @task
    def bull_task(self) -> Task:
        return self._build_task("bull_task", Case, case_guardrail(self.ticker))

    @task
    def bear_task(self) -> Task:
        return self._build_task("bear_task", Case, case_guardrail(self.ticker))

    @task
    def judge_task(self) -> Task:
        guardrail = decision_guardrail(self.ticker, self.current_shares)
        return self._build_task("judge_task", Decision, guardrail)

    @crew
    def crew(self) -> Crew:
        """The team: all agents and tasks above, run in order."""
        return Crew(
            agents=self.agents,
            tasks=self.tasks,
            process=Process.sequential,
            verbose=self.verbose,
        )


def run_committee(
    ticker: str, mode: RunMode, current_shares: int = 0, verbose: bool = True
) -> CrewOutput:
    """Run the whole committee once for one stock. May raise if a guardrail gives up.

    `current_shares` is 0 for now; real holdings come from the broker in Level 5.
    """
    committee = TradingCrew(ticker, mode, current_shares, verbose)
    return committee.crew().kickoff(
        inputs={"ticker": committee.ticker, "current_shares": current_shares}
    )


def safe_decision(
    ticker: str, mode: RunMode, current_shares: int = 0, verbose: bool = True
) -> tuple[Decision, CrewOutput | None]:
    """Run the committee, but turn ANY failure into HOLD (fail safe).

    Setup problems (no API key, invalid ticker) are still raised so the user can fix them.
    """
    try:
        output = run_committee(ticker, mode, current_shares, verbose)
    except (ConfigError, DataError):
        raise
    # A failed guardrail, AI error or timeout must never lead to a trade.
    except Exception as error:
        logger.error("Committee failed for %s, holding: %s", ticker, error)
        return Decision.hold(f"The committee failed ({type(error).__name__}), so we hold."), None
    if not isinstance(output.pydantic, Decision):
        return Decision.hold("The judge gave no valid decision, so we hold."), output
    return output.pydantic, output
