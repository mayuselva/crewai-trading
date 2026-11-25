"""Command line entry point: python -m trading_crew run AAPL [--mode mock|dry_run]."""

import argparse

from trading_crew.crew import safe_decision
from trading_crew.errors import ConfigError, DataError
from trading_crew.settings import RunMode, get_settings, load_env


def build_parser() -> argparse.ArgumentParser:
    """Command line options."""
    parser = argparse.ArgumentParser(prog="trading_crew", description="AI trading committee.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run the committee for one stock.")
    run.add_argument("ticker", help="US stock symbol, e.g. AAPL")
    run.add_argument(
        "--mode",
        type=RunMode,
        choices=list(RunMode),
        default=get_settings().default_mode,
        help="mock = fake AI, free (default). dry_run = real OpenAI calls, costs credit.",
    )
    run.add_argument("--quiet", action="store_true", help="Hide the agents' step-by-step output.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command. Returns an exit code (0 = ok)."""
    load_env()
    args = build_parser().parse_args(argv)
    try:
        decision, output = safe_decision(args.ticker, args.mode, verbose=not args.quiet)
    except (ConfigError, DataError) as error:
        print(f"Problem: {error}")
        return 1

    if output is not None:
        for task_output in output.tasks_output:
            text = (
                task_output.pydantic.model_dump_json(indent=2)
                if task_output.pydantic
                else task_output.raw
            )
            print(f"\n===== {task_output.agent.strip()} =====\n{text}")
        print(f"\nTokens used: {output.token_usage.total_tokens} (mode: {args.mode.value})")

    print("\n===== FINAL DECISION (a suggestion only, nothing is traded) =====")
    print(f"Action: {decision.action.value}   Confidence: {decision.confidence:.2f}")
    for reason in decision.reasons:
        print(f"- {reason}")
    print(f"Main risk: {decision.main_risk}")
    return 0
