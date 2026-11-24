"""Command line entry point: python -m trading_crew run AAPL [--mode mock|dry_run]."""

import argparse

from trading_crew.crew import run_committee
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
        result = run_committee(args.ticker, args.mode, verbose=not args.quiet)
    except (ConfigError, DataError) as error:
        print(f"Problem: {error}")
        return 1

    for task_output in result.tasks_output:
        print(f"\n===== {task_output.agent.strip()} =====\n{task_output.raw}")
    print(f"\nTokens used: {result.token_usage.total_tokens} (mode: {args.mode.value})")
    return 0
