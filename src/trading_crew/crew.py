"""The trading committee: Data Analyst -> Bull -> Bear -> Judge -> (Risk Reviewer).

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
- ConditionalTask = a task that runs only if a condition on the PREVIOUS task's
  answer is true. The risk review runs only when the judge says BUY or SELL;
  after a HOLD it is skipped, which saves one AI call.
"""

import logging
from dataclasses import dataclass

from crewai import Agent, BaseLLM, Crew, CrewOutput, Process, Task, TaskOutput
from crewai.project import CrewBase, agent, crew, task
from crewai.tasks.conditional_task import ConditionalTask
from pydantic import BaseModel

from trading_crew.broker import Broker
from trading_crew.errors import ConfigError, DataError
from trading_crew.guardrails import (
    MAX_RETRIES,
    Guardrail,
    case_guardrail,
    decision_guardrail,
    fact_sheet_guardrail,
    review_guardrail,
)
from trading_crew.llm_factory import make_llm
from trading_crew.mock_llm import mock_answer
from trading_crew.models import Action, Case, Decision, FactSheet, RiskReview
from trading_crew.settings import PROJECT_ROOT, RunMode, get_settings
from trading_crew.tools.market_tools import (
    get_price_summary,
    get_recent_news,
    market_tool_mock_steps,
    validate_ticker,
)
from trading_crew.tools.risk_tools import RiskRulesTool, risk_tool_mock_steps

logger = logging.getLogger(__name__)

CONFIG_DIR = PROJECT_ROOT / "config"


def judge_wants_to_trade(judge_output: TaskOutput) -> bool:
    """The ConditionalTask's condition: run the risk review only for BUY or SELL."""
    decision = judge_output.pydantic
    return isinstance(decision, Decision) and decision.action != Action.HOLD


@CrewBase
class TradingCrew:
    """Five agents that study one stock and end with a typed Decision (a suggestion only)."""

    agents_config = str(CONFIG_DIR / "agents.yaml")
    tasks_config = str(CONFIG_DIR / "tasks.yaml")

    def __init__(
        self,
        ticker: str,
        broker: Broker,
        mode: RunMode = RunMode.MOCK,
        verbose: bool = True,
        mock_buy: bool = False,
    ) -> None:
        self.ticker = validate_ticker(ticker)
        self.broker = broker  # read-only here: the crew never places orders
        self.mode = mode
        self.verbose = verbose
        self.mock_buy = mock_buy  # mock only: the fake judge says BUY (practise for free)
        self.current_shares = broker.get_shares(self.ticker)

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
        """The model for one agent (fake in mock mode, real otherwise)."""
        answer_file = "judge_buy" if self.mock_buy and name == "judge" else name
        return make_llm(self.mode, name, mock_answer(answer_file), tool_steps)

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

    @agent
    def risk_reviewer(self) -> Agent:
        llm = self._llm("risk_reviewer", risk_tool_mock_steps())
        tool = RiskRulesTool(ticker=self.ticker, broker=self.broker)
        return self._build_agent("risk_reviewer", llm, [tool])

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

    @task
    def risk_review_task(self) -> Task:
        return ConditionalTask(
            config=self.tasks_config["risk_review_task"],
            condition=judge_wants_to_trade,  # skipped after a HOLD
            output_pydantic=RiskReview,
            guardrail=review_guardrail(),
            guardrail_max_retries=MAX_RETRIES,
        )

    @crew
    def crew(self) -> Crew:
        """The team: all agents and tasks above, run in order."""
        return Crew(
            agents=self.agents,
            tasks=self.tasks,
            process=Process.sequential,
            verbose=self.verbose,
        )


@dataclass
class CommitteeResult:
    """What the committee concluded. `review` is None when the review was skipped."""

    decision: Decision
    review: RiskReview | None
    output: CrewOutput | None


def _answer_of(output: CrewOutput, shape: type[BaseModel]) -> BaseModel | None:
    """The first task answer of this type (skipped tasks have no answer)."""
    return next((t.pydantic for t in output.tasks_output if isinstance(t.pydantic, shape)), None)


def run_committee(
    ticker: str, broker: Broker, mode: RunMode, verbose: bool = True, mock_buy: bool = False
) -> CrewOutput:
    """Run the whole committee once for one stock. May raise if a guardrail gives up."""
    committee = TradingCrew(ticker, broker, mode, verbose, mock_buy)
    return committee.crew().kickoff(
        inputs={"ticker": committee.ticker, "current_shares": committee.current_shares}
    )


def safe_committee(
    ticker: str, broker: Broker, mode: RunMode, verbose: bool = True, mock_buy: bool = False
) -> CommitteeResult:
    """Run the committee, but turn ANY failure into HOLD (fail safe).

    Setup problems (no API key, invalid ticker) are still raised so the user can fix them.
    """
    try:
        output = run_committee(ticker, broker, mode, verbose, mock_buy)
    except (ConfigError, DataError):
        raise
    # A failed guardrail, AI error, broker error or timeout must never lead to a trade.
    except Exception as error:
        logger.error("Committee failed for %s, holding: %s", ticker, error)
        hold = Decision.hold(f"The committee failed ({type(error).__name__}), so we hold.")
        return CommitteeResult(hold, None, None)
    decision = _answer_of(output, Decision)
    if not isinstance(decision, Decision):
        decision = Decision.hold("The judge gave no valid decision, so we hold.")
    review = _answer_of(output, RiskReview)
    return CommitteeResult(decision, review if isinstance(review, RiskReview) else None, output)
