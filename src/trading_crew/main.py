"""Command line entry point.

    python -m trading_crew run AAPL [--mode mock|dry_run|paper] [--mock-buy] [--quiet]
    python -m trading_crew kill       # block all orders
    python -m trading_crew unkill     # allow orders again (asks YES)

After the committee, PYTHON decides: an order is planned only if the judge said
BUY/SELL, the risk reviewer approved, and every risk rule passes. Then the order
gate checks everything again and asks you to type YES.
"""

import argparse

from trading_crew.broker import Broker, make_broker
from trading_crew.crew import CommitteeResult, safe_committee
from trading_crew.errors import ConfigError, DataError
from trading_crew.models import OrderPlan
from trading_crew.risk import plan_trade
from trading_crew.safety.limits import require_paper_env
from trading_crew.safety.order_gate import (
    is_kill_switch_on,
    submit_if_safe,
    turn_off_kill_switch,
    turn_on_kill_switch,
)
from trading_crew.settings import RunMode, get_settings, load_env
from trading_crew.tools.market_tools import validate_ticker

YES = "YES"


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
        help="mock = fake AI + fake broker, free (default). dry_run = real AI, no orders. "
        "paper = real AI + Alpaca paper account.",
    )
    run.add_argument(
        "--mock-buy",
        action="store_true",
        help="Use the FAKE AI with a judge that says BUY (free, no tokens), to practise the "
        "order steps. Works with --mode mock (fake broker) or --mode paper (Alpaca paper).",
    )
    run.add_argument("--quiet", action="store_true", help="Hide the agents' step-by-step output.")
    commands.add_parser("kill", help="Turn the kill switch ON (blocks all orders).")
    commands.add_parser("unkill", help="Turn the kill switch OFF (asks YES).")
    return parser


def ask_yes(question: str) -> bool:
    """True only if the human types exactly YES."""
    try:
        return input(f"{question} Type {YES} to confirm: ").strip() == YES
    except EOFError:  # no keyboard (e.g. a script): never counts as YES
        return False


def confirm_order(plan: OrderPlan) -> bool:
    """Safety Layer 7: show the order and ask the human."""
    print("\n===== PAPER ORDER CHECK (fake money) =====")
    print(plan.as_text())
    print(f"Judge's confidence: {plan.confidence:.2f}. Risk reviewer: approved.")
    print("Risk rules: all passed (checked again with fresh account data).")
    return ask_yes("Place this PAPER order?")


def show_committee(result: CommitteeResult, mode: RunMode) -> None:
    """Print every agent's answer and the final decision."""
    if result.output is not None:
        for task_output in result.output.tasks_output:
            if task_output.pydantic:
                text = task_output.pydantic.model_dump_json(indent=2)
            else:
                text = task_output.raw or "(skipped: the judge said HOLD, so no review needed)"
            print(f"\n===== {task_output.agent.strip()} =====\n{text}")
        print(f"\nTokens used: {result.output.token_usage.total_tokens} (mode: {mode.value})")

    decision = result.decision
    print("\n===== FINAL DECISION (a suggestion; Python decides what happens) =====")
    print(f"Action: {decision.action.value}   Confidence: {decision.confidence:.2f}")
    for reason in decision.reasons:
        print(f"- {reason}")
    print(f"Main risk: {decision.main_risk}")


def act_on_decision(ticker: str, result: CommitteeResult, broker: Broker, mode: RunMode) -> None:
    """Python's part: plan the order, then send it through the order gate."""
    try:
        plan, reasons = plan_trade(ticker, result.decision, result.review, broker)
    # Missing price or broker error: never trade on an error.
    except Exception as error:
        print(f"\nNo order: the risk check could not run ({error}).")
        return
    if plan is None:
        print("\nNo order: " + " ".join(reasons))
        return
    if mode == RunMode.DRY_RUN:
        print(f"\nWould {plan.as_text()}. (dry_run: no order is placed.)")
        return
    if not broker.is_market_open():  # only possible when require_market_open is false
        print("\nWARNING: the US market is CLOSED. The order will wait at the broker and be")
        print("filled when the market opens. The price may be different by then.")
    outcome = submit_if_safe(plan, broker, confirm_order)
    where = "Alpaca PAPER account" if mode == RunMode.PAPER else "fake in-memory broker"
    if outcome.placed:
        print(f"\nOrder placed on the {where}: {plan.as_text()} (id {outcome.order_id})")
    else:
        print(f"\nNo order: {outcome.reason}")


def run(args: argparse.Namespace) -> int:
    """The `run` command."""
    if args.mock_buy and args.mode == RunMode.DRY_RUN:
        print("Problem: --mock-buy works with --mode mock or --mode paper, not dry_run.")
        return 1
    # --mock-buy: the AI is fake (free), but the broker follows --mode (fake or Alpaca paper).
    ai_mode = RunMode.MOCK if args.mock_buy else args.mode
    try:
        ticker = validate_ticker(args.ticker)
        broker = make_broker(args.mode)
        result = safe_committee(ticker, broker, ai_mode, not args.quiet, args.mock_buy)
    except (ConfigError, DataError) as error:
        print(f"Problem: {error}")
        return 1
    show_committee(result, ai_mode)
    act_on_decision(ticker, result, broker, args.mode)
    return 0


def unkill() -> int:
    """The `unkill` command: remove the kill switch file after a typed YES."""
    if not ask_yes("Turn the kill switch OFF and allow paper orders again?"):
        print("Kill switch left ON.")
        return 1
    turn_off_kill_switch()
    still = " (still blocked: TRADING_ENABLED=false in .env)" if is_kill_switch_on() else ""
    print(f"Kill switch file removed{still}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the command. Returns an exit code (0 = ok)."""
    load_env()
    args = build_parser().parse_args(argv)
    try:
        require_paper_env()  # refuse to start unless ALPACA_PAPER=true
    except ConfigError as error:
        print(f"Problem: {error}")
        return 1
    if args.command == "kill":
        turn_on_kill_switch("Turned on from the command line.")
        print("Kill switch ON: no orders will be placed.")
        return 0
    if args.command == "unkill":
        return unkill()
    return run(args)
