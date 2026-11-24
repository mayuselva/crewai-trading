"""The trading committee: Data Analyst -> Bull -> Bear -> Judge.

Learning notes:
- @CrewBase marks this class as a crew blueprint. It loads config/agents.yaml and
  config/tasks.yaml, so prompts live in YAML and code lives here.
- @agent / @task mark the methods that build each agent and task. CrewAI collects
  them automatically into self.agents and self.tasks (in the order they are written).
- In tasks.yaml, `agent: bull` links a task to the @agent method named `bull`, and
  `context: [...]` says which earlier task results the task can read.
- Process.sequential = tasks run one after another, like an assembly line.
"""

from crewai import Agent, BaseLLM, Crew, CrewOutput, Process, Task
from crewai.project import CrewBase, agent, crew, task

from trading_crew.llm_factory import make_llm
from trading_crew.mock_llm import mock_answer
from trading_crew.settings import PROJECT_ROOT, RunMode, get_settings
from trading_crew.tools.market_tools import (
    get_price_summary,
    get_recent_news,
    market_tool_mock_steps,
    validate_ticker,
)

CONFIG_DIR = PROJECT_ROOT / "config"


@CrewBase
class TradingCrew:
    """Four agents that study one stock and end with BUY, SELL or HOLD (text only)."""

    agents_config = str(CONFIG_DIR / "agents.yaml")
    tasks_config = str(CONFIG_DIR / "tasks.yaml")

    def __init__(self, ticker: str, mode: RunMode = RunMode.MOCK, verbose: bool = True) -> None:
        self.ticker = validate_ticker(ticker)  # needed for the mock tool calls
        self.mode = mode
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
        return Task(config=self.tasks_config["analyst_task"])

    @task
    def bull_task(self) -> Task:
        return Task(config=self.tasks_config["bull_task"])

    @task
    def bear_task(self) -> Task:
        return Task(config=self.tasks_config["bear_task"])

    @task
    def judge_task(self) -> Task:
        return Task(config=self.tasks_config["judge_task"])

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
    """Run the whole committee once for one stock.

    `current_shares` is 0 for now; real holdings come from the broker in Level 5.
    """
    committee = TradingCrew(ticker, mode, verbose)
    return committee.crew().kickoff(
        inputs={"ticker": committee.ticker, "current_shares": current_shares}
    )
