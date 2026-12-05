"""Command line entry point.

    python -m trading_crew run AAPL [--mode mock|dry_run|paper] [--mock-buy] [--quiet]
    python -m trading_crew kill       # block all orders
    python -m trading_crew unkill     # allow orders again (asks YES)
    python -m trading_crew plot       # draw the Flow as a web page (free)

The TradingFlow (flow.py) runs the crews, and PYTHON decides: an order is planned
only if the judge said BUY/SELL, the risk reviewer approved, and every risk rule
passes. Then the order gate checks everything again and asks you to type YES.
Every run is saved in logs/audit.jsonl.
"""

import argparse

from trading_crew.broker import Broker, make_broker
from trading_crew.errors import ConfigError, DataError
from trading_crew.flow import TradeState, TradingFlow
from trading_crew.journal import AUDIT_FILE
from trading_crew.models import OrderPlan
from trading_crew.safety.limits import require_paper_env
from trading_crew.safety.order_gate import (
    is_kill_switch_on,
    turn_off_kill_switch,
    turn_on_kill_switch,
)
from trading_crew.settings import PROJECT_ROOT, RunMode, get_settings, load_env
from trading_crew.tools.market_tools import validate_ticker

YES = "YES"
PLOT_FILE_NAME = "trading_flow.html"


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
    commands.add_parser("plot", help="Draw the Flow's steps as a web page (free).")
    return parser


def ask_yes(question: str) -> bool:
    """True only if the human types exactly YES."""
    try:
        return input(f"{question} Type {YES} to confirm: ").strip() == YES
    except EOFError:  # no keyboard (e.g. a script): never counts as YES
        return False


def show_committee(state: TradeState, ai_mode: RunMode) -> None:
    """Print every agent's answer and the final decision."""
    answers = {
        "Stock Data Analyst": state.fact_sheet,
        "Bull Analyst": state.bull,
        "Bear Analyst": state.bear,
        "Portfolio Decision Maker": state.decision,
        "Risk Reviewer": state.review,
    }
    for role, answer in answers.items():
        text = answer.model_dump_json(indent=2) if answer else "(skipped)"
        print(f"\n===== {role} =====\n{text}")
    print(
        f"\nJudge attempts: {state.judge_attempts}. Tokens used: {state.tokens_used} "
        f"(AI: {ai_mode.value})"
    )

    decision = state.decision
    if decision:
        print("\n===== FINAL DECISION (a suggestion; Python decides what happens) =====")
        print(f"Action: {decision.action.value}   Confidence: {decision.confidence:.2f}")
        for reason in decision.reasons:
            print(f"- {reason}")
        print(f"Main risk: {decision.main_risk}")


def ask_to_place(plan: OrderPlan, broker: Broker) -> bool:
    """Safety Layer 7: show the order and ask the human."""
    if not broker.is_market_open():  # only possible when require_market_open is false
        print("\nWARNING: the US market is CLOSED. The order will wait at the broker and be")
        print("filled when the market opens. The price may be different by then.")
    print("\n===== PAPER ORDER CHECK (fake money) =====")
    print(plan.as_text())
    print(f"Judge's confidence: {plan.confidence:.2f}. Risk reviewer: approved.")
    print("Risk rules: all passed (checked again with fresh account data).")
    return ask_yes("Place this PAPER order?")


def show_outcome(state: TradeState, mode: RunMode) -> None:
    """Print what Python did in the end."""
    result, plan = state.order_result, state.order
    where = "Alpaca PAPER account" if mode == RunMode.PAPER else "fake in-memory broker"
    if result and result.placed and plan:
        print(f"\nOrder placed on the {where}: {plan.as_text()} (id {result.order_id})")
    elif plan and mode == RunMode.DRY_RUN:
        print(f"\nWould {plan.as_text()}. (dry_run: no order is placed.)")
    elif result:
        print(f"\nNo order: {result.reason}")
    else:
        print("\nNo order: " + " ".join(state.no_trade_reasons))
    print(f"Saved in {AUDIT_FILE.relative_to(PROJECT_ROOT)} (run id {state.id}).")


def run(args: argparse.Namespace) -> int:
    """The `run` command: build the flow, run it, show what happened."""
    if args.mock_buy and args.mode == RunMode.DRY_RUN:
        print("Problem: --mock-buy works with --mode mock or --mode paper, not dry_run.")
        return 1
    # --mock-buy: the AI is fake (free), but the broker follows --mode (fake or Alpaca paper).
    ai_mode = RunMode.MOCK if args.mock_buy else args.mode
    shown = False  # the committee's answers are shown once: before YES, or at the end

    def confirm(plan: OrderPlan) -> bool:
        nonlocal shown
        show_committee(flow.state, ai_mode)
        shown = True
        return ask_to_place(plan, broker)

    try:
        ticker = validate_ticker(args.ticker)
        broker = make_broker(args.mode)
        flow = TradingFlow(
            broker=broker,
            confirm_order=confirm,
            ai_mode=ai_mode,
            place_orders=args.mode != RunMode.DRY_RUN,
            show_agents=not args.quiet,
            mock_buy=args.mock_buy,
            suppress_flow_events=args.quiet,
        )
        flow.kickoff(inputs={"ticker": ticker})
    except (ConfigError, DataError) as error:
        print(f"Problem: {error}")
        return 1
    if not shown:
        show_committee(flow.state, ai_mode)
    show_outcome(flow.state, args.mode)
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


def plot(show: bool = True) -> int:
    """The `plot` command: CrewAI draws the Flow's steps and paths as a web page."""
    path = TradingFlow().plot(PLOT_FILE_NAME, show=show)  # opens your browser
    print(f"Flow diagram saved: {path}")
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
    if args.command == "plot":
        return plot()
    return run(args)
