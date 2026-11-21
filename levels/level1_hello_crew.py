"""Level 1 - your first Agent, Task and Crew.

One agent (a Stock Data Analyst) gets some facts as plain text and writes a
5-bullet summary. No tools yet.

Run it:
    python levels/level1_hello_crew.py                 # mock mode: fake AI, free
    python levels/level1_hello_crew.py --mode dry_run  # real OpenAI call, costs a tiny bit

Note: in this first level the role, goal and task text sit in Python so you can
see everything in one file. In Level 3 they move to YAML files.
"""

import argparse
import sys

from crewai import Agent, BaseLLM, Crew, CrewOutput, Task

from trading_crew.env import load_env
from trading_crew.errors import ConfigError
from trading_crew.llm_factory import make_llm
from trading_crew.settings import PROJECT_ROOT, RunMode, get_settings

SAMPLE_TICKER = "AAPL"
SAMPLE_FACTS = "price 230, up 3% this week, P/E 34, new iPhone launch"
MOCK_ANSWER_FILE = PROJECT_ROOT / "tests" / "fixtures" / "mock_answers" / "level1_summary.txt"


def build_analyst(llm: BaseLLM, verbose: bool = True) -> Agent:
    """Create the Data Analyst agent.

    Learning note: an Agent is WHO does the work. role + goal + backstory give the
    AI its job title, its aim and its standing personality/context.
    """
    return Agent(
        role="Stock Data Analyst",
        goal="Summarise the key facts about a stock clearly and briefly",
        backstory=(
            "You are a careful analyst. You only use facts you are given and never invent numbers."
        ),
        llm=llm,
        allow_delegation=False,  # do not pass work to other agents (predictable, cheap)
        max_iter=get_settings().agents.max_iter,  # cap on thinking rounds (saves credits)
        verbose=verbose,  # print the agent's work: good for learning
    )


def build_summary_task(analyst: Agent) -> Task:
    """Create the summary task.

    Learning note: a Task is WHAT to do now. {ticker} and {facts} are placeholders,
    filled in later from crew.kickoff(inputs=...).
    """
    return Task(
        description=(
            "Here are facts about {ticker}: {facts}. Write a 5-bullet summary for an investor."
        ),
        expected_output="5 short bullet points.",
        agent=analyst,
    )


def build_crew(llm: BaseLLM, verbose: bool = True) -> Crew:
    """Create a crew with one agent and one task.

    Learning note: a Crew is the TEAM: a list of agents plus the list of tasks they do.
    """
    analyst = build_analyst(llm, verbose)
    return Crew(agents=[analyst], tasks=[build_summary_task(analyst)], verbose=verbose)


def run(mode: RunMode, verbose: bool = True) -> CrewOutput:
    """Build the crew for the chosen mode and run it once on the sample facts."""
    canned = MOCK_ANSWER_FILE.read_text(encoding="utf-8") if mode == RunMode.MOCK else ""
    crew = build_crew(make_llm(mode, canned_answer=canned), verbose)
    # Learning note: kickoff() starts the crew. `inputs` fill the {placeholders}.
    return crew.kickoff(inputs={"ticker": SAMPLE_TICKER, "facts": SAMPLE_FACTS})


def main(argv: list[str] | None = None) -> int:
    """Command line entry point. Returns an exit code (0 = ok)."""
    load_env()
    parser = argparse.ArgumentParser(description="Level 1: first Agent, Task and Crew.")
    parser.add_argument(
        "--mode",
        type=RunMode,
        choices=list(RunMode),
        default=get_settings().default_mode,
        help="mock = fake AI, free (default). dry_run = real OpenAI call, costs credit.",
    )
    args = parser.parse_args(argv)

    try:
        result = run(args.mode)
    except ConfigError as error:
        print(f"Setup problem: {error}")
        return 1

    print("\n===== Final answer =====")
    print(result.raw)
    print(f"\nTokens used: {result.token_usage.total_tokens} (mode: {args.mode.value})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
