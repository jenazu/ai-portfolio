"""Command line: `uv run python -m shop_agent {chat,eval,serve,orders,policies}`."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import uvicorn

from llm_core import CostTracker, LLMError
from shop_core import (
    SAMPLE_NOW,
    FakeShop,
    Order,
    ShopError,
    ShopifyClient,
    ShopifySettings,
    load_orders,
)

from .agent import DEFAULT_EFFORT, Chat, Limits
from .api import create_app
from .config import DEFAULT_MODEL, ENV_FILES, EVAL_DIR, TRACE_PATH, make_llm
from .dry_run import rule_llm
from .evaluate import WORKERS, Report, format_report, load_conversations, run_eval
from .notify import HandoffWebhook
from .policies import load_policies, policy_prompt
from .service import ChatService
from .settings import ApiSettings
from .store import ChatStore
from .trace import Trace


def cmd_chat(args: argparse.Namespace) -> int:
    """Chat as a customer of the sample store."""
    tracker = CostTracker(budget_usd=args.budget)
    try:
        llm = rule_llm(tracker) if args.dry_run else make_llm(model=args.model, tracker=tracker)
    except LLMError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 2
    shop = FakeShop()
    chat = Chat(
        llm,
        shop,
        shop,
        now=lambda: SAMPLE_NOW,
        effort=args.effort,
        limits=Limits(cost_usd=args.budget),
        trace=Trace(TRACE_PATH),
    )
    failed = False
    for text in args.message or _typed():
        if args.message:
            print(f"\nCustomer: {text}")
        turn = chat.send(text)
        failed = failed or turn.problem is not None
        print(f"\nAssistant: {turn.reply}")
        for citation in turn.citations:
            print(f'  [{citation.policy_id}] "{citation.quote}"')
        for handoff in turn.handoffs:
            print(f"  -> team ({handoff.reason}, {handoff.contact_email}): {handoff.summary}")
        if turn.problem:
            print(f"  problem: {turn.problem}")
        print(f"  tools: {', '.join(turn.tools) or 'none'}; ${turn.cost_usd:.4f}")
    print(
        f"\n{chat.turns} turns, {tracker.calls} model calls, ${chat.cost_usd:.4f}"
        f"{' (dry run: estimated)' if args.dry_run else ''}. Trace: {TRACE_PATH}"
    )
    return 1 if failed else 0


def _typed() -> Iterator[str]:
    print("Chat with the sample store. An empty line ends it.")
    while True:
        try:
            text = input("\nCustomer: ")
        except EOFError:
            return
        if not text.strip():
            return
        yield text


def cmd_eval(args: argparse.Namespace) -> int:
    """Run the labeled conversations, or score a saved run again without calling a model."""
    conversations = load_conversations()
    if args.rescore:
        report = Report.model_validate_json(args.rescore.read_bytes())
        print(format_report(report, conversations, transcripts=args.transcripts))
        return 0
    chosen = [
        item
        for item in conversations.values()
        if args.split in (item.split, "all") and (not args.id or item.id in args.id)
    ]
    if not chosen:
        print("FAILED: no conversation matches --split and --id", file=sys.stderr)
        return 1
    tracker = CostTracker(budget_usd=args.budget)
    try:
        llm = rule_llm(tracker) if args.dry_run else make_llm(model=args.model, tracker=tracker)
    except LLMError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 2
    report = run_eval(chosen, llm, effort=args.effort, repeat=args.repeat, workers=args.workers)
    print(format_report(report, conversations, transcripts=args.transcripts))
    print(f"\n{tracker.calls} model calls, ${tracker.cost_usd:.4f} in total")
    if not args.dry_run:
        path = EVAL_DIR / f"{report.prompt_version}-{args.model}-{args.effort}-{args.split}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        print(f"Saved to {path}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    """Run the API with the widget and its demo page."""
    settings = ApiSettings()
    dry_run = args.dry_run or settings.dry_run
    shop_name = args.shop or settings.shop_agent_shop
    api_key = settings.shop_agent_api_key and settings.shop_agent_api_key.get_secret_value()
    real = shop_name == "shopify"
    if real and not api_key:
        print("FAILED: set SHOP_AGENT_API_KEY to use a real store", file=sys.stderr)
        return 2
    tracker = CostTracker(budget_usd=settings.api_budget_usd)
    model = args.model or settings.shop_agent_model
    try:
        llm = rule_llm(tracker) if dry_run else make_llm(model=model, tracker=tracker)
        shop = ShopifyClient(ShopifySettings(_env_file=ENV_FILES)) if real else FakeShop()
    except (LLMError, ShopError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 2
    service = ChatService(
        llm,
        shop,
        shop,
        ChatStore(settings.shop_agent_db_path),
        now=lambda: datetime.now(UTC) if real else SAMPLE_NOW,
        limits=Limits(cost_usd=settings.chat_budget_usd),
        chats_per_hour=settings.chats_per_hour,
        trace=Trace(TRACE_PATH),
    )
    webhook = None
    if settings.handoff_webhook_url:
        secret = settings.webhook_secret.get_secret_value() if settings.webhook_secret else ""
        webhook = HandoffWebhook(settings.handoff_webhook_url, secret)
    origins = [origin.strip().rstrip("/") for origin in settings.shop_agent_origins.split(",")]
    app = create_app(service, api_key=api_key, origins=[o for o in origins if o], webhook=webhook)
    print(f"Store: {shop_name}. Model: {'fake (dry run)' if dry_run else model}.", flush=True)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def cmd_orders(args: argparse.Namespace) -> int:
    """List the sample orders, or print one in full."""
    orders = load_orders()
    if args.number:
        number = f"#{args.number.lstrip('#')}"
        match = next((order for order in orders if order.number == number), None)
        if match is None:
            print(f"FAILED: no sample order {number}", file=sys.stderr)
            return 1
        print(match.model_dump_json(indent=2))
        return 0
    print(f"{'order':<7}{'placed':<12}{'payment':<20}{'delivery':<38}{'total USD':>10}")
    for order in orders:
        print(
            f"{order.number:<7}{order.created_at:%Y-%m-%d}  {order.financial_status:<20}"
            f"{_delivery(order):<38}{order.total_usd:>10}"
        )
    print(f"\n{len(orders)} sample orders, as of {SAMPLE_NOW:%Y-%m-%d}")
    return 0


def cmd_policies(args: argparse.Namespace) -> int:
    """List the store policies, or print one in full."""
    policies = load_policies()
    if args.id:
        if args.id not in policies:
            print(f"FAILED: no policy {args.id}; try {', '.join(policies)}", file=sys.stderr)
            return 1
        print(f"{policies[args.id].title}\n\n{policies[args.id].body}")
        return 0
    for policy in policies.values():
        print(f"{policy.id:<20}{policy.title}")
    print(f"\n{len(policies)} policies, {len(policy_prompt()):,} characters in the prompt")
    return 0


def _delivery(order: Order) -> str:
    if order.cancelled_at:
        return "cancelled"
    parcels = ", ".join(shipment.status for shipment in order.shipments)
    if order.fulfillment_status == "partially_fulfilled":
        return f"{parcels}, rest not shipped"
    return parcels or "not shipped"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shop_agent")
    sub = parser.add_subparsers(dest="command", required=True)
    chat = sub.add_parser("chat", help="Chat with the assistant as a customer.")
    chat.add_argument("-m", "--message", action="append", help="Send this and stop (repeatable).")
    chat.add_argument("--model", default=DEFAULT_MODEL)
    chat.add_argument(
        "--effort", default=DEFAULT_EFFORT, choices=["low", "medium", "high", "xhigh", "max"]
    )
    chat.add_argument("--budget", type=float, default=0.20, help="Stop above this USD.")
    chat.add_argument("--dry-run", action="store_true", help="Fake model; no API key.")
    chat.set_defaults(run=cmd_chat)
    evaluate = sub.add_parser("eval", help="Score the assistant on labeled conversations.")
    evaluate.add_argument("--model", default=DEFAULT_MODEL)
    evaluate.add_argument(
        "--effort", default=DEFAULT_EFFORT, choices=["low", "medium", "high", "xhigh", "max"]
    )
    evaluate.add_argument("--split", default="all", choices=["dev", "test", "all"])
    evaluate.add_argument("--id", action="append", help="Only this conversation (repeatable).")
    evaluate.add_argument("--repeat", type=int, default=1)
    evaluate.add_argument("--workers", type=int, default=WORKERS, help="Chats at a time.")
    evaluate.add_argument("--budget", type=float, default=0.50, help="Stop above this USD.")
    evaluate.add_argument("--transcripts", action="store_true", help="Print passed ones too.")
    evaluate.add_argument("--rescore", type=Path, help="Score this saved run again, for free.")
    evaluate.add_argument("--dry-run", action="store_true", help="Fake model; no API key.")
    evaluate.set_defaults(run=cmd_eval)
    serve = sub.add_parser("serve", help="Run the API and the chat widget.")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8002)
    serve.add_argument("--shop", choices=["fake", "shopify"])
    serve.add_argument("--model")
    serve.add_argument("--dry-run", action="store_true", help="Fake model; no API key.")
    serve.set_defaults(run=cmd_serve)
    orders = sub.add_parser("orders", help="Show the sample orders the assistant answers about.")
    orders.add_argument("number", nargs="?", help="Print this order in full, for example 3028.")
    orders.set_defaults(run=cmd_orders)
    policies = sub.add_parser("policies", help="Show the store policies the assistant cites.")
    policies.add_argument("id", nargs="?", help="Print this policy in full, for example returns.")
    policies.set_defaults(run=cmd_policies)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
