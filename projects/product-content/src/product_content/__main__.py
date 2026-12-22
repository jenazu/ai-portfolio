"""Command line: `uv run python -m product_content {generate,eval,serve,subscribe}`."""

from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from pathlib import Path
from typing import get_args

from pydantic import TypeAdapter

from llm_core import CostTracker, LLMError
from shop_core import Product, ShopError, ShopifyClient, ShopifySettings

from .config import DEFAULT_MODEL, ENV_FILES, OUTPUT_PATH, make_llm, make_shop
from .dry_run import template_llm
from .evaluate import check_judge, format_report, load_expectations, map_warm, run_eval
from .generate import DEFAULT_EFFORT, GenerationError, generate
from .judge import JUDGE_MODEL
from .schemas import GeneratedContent, Status
from .settings import ApiSettings

SUBSCRIBE = """
mutation Subscribe($topic: WebhookSubscriptionTopic!, $input: WebhookSubscriptionInput!) {
  webhookSubscriptionCreate(topic: $topic, webhookSubscription: $input) {
    webhookSubscription { id }
    userErrors { field message }
  }
}
"""


def cmd_generate(args: argparse.Namespace) -> int:
    """Write content for the selected products to a JSON file. The store is only read."""
    tracker = CostTracker(budget_usd=args.budget)
    try:
        shop = make_shop(args.shop)
        if args.handle:
            products = [shop.get_product_by_handle(handle) for handle in args.handle]
        else:
            products = shop.list_products()[: args.limit]
        llm = template_llm(tracker) if args.dry_run else make_llm(model=args.model, tracker=tracker)
    except (ShopError, LLMError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 2

    def run(product: Product) -> GeneratedContent | str:
        try:
            return generate(product, llm, effort=args.effort)
        except (GenerationError, LLMError) as exc:
            return f"{product.handle}: {exc}"

    results: list[GeneratedContent] = []
    failures = 0
    print(f"{'product':<27}{'status':<14}{'claims':>6}{'questions':>11}{'cost USD':>11}")
    for outcome in map_warm(run, products):
        if isinstance(outcome, str):
            failures += 1
            print(f"FAILED {outcome}", file=sys.stderr)
            continue
        results.append(outcome)
        claims = len(outcome.content.claims) if outcome.content else 0
        questions = len(outcome.content.questions) if outcome.content else 0
        print(
            f"{outcome.handle:<27}{outcome.status:<14}{claims:>6}{questions:>11}"
            f"{outcome.cost_usd:>11.5f}"
        )
        if outcome.missing:
            print(f"    missing: {', '.join(outcome.missing)}")
        for issue in outcome.issues:
            print(f"    {issue.field}: {issue.message}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(TypeAdapter(list[GeneratedContent]).dump_json(results, indent=2))
    counts = Counter(result.status for result in results)
    print("\n" + ", ".join(f"{counts[status]} {status}" for status in get_args(Status)))
    print(
        f"{len(results)} written, {failures} failed. LLM calls: {tracker.calls}, "
        f"spent ${tracker.cost_usd:.4f}{' (dry run: estimated)' if args.dry_run else ''}.\n{out}"
    )
    return 1 if failures else 0


def cmd_eval(args: argparse.Namespace) -> int:
    """Generate copy for the sample catalog and score it."""
    tracker = CostTracker(budget_usd=args.budget)
    products = make_shop("fake").list_products()
    expectations = load_expectations()
    if args.handle:
        products = [product for product in products if product.handle in args.handle]
    try:
        judging = args.check_judge or not (args.dry_run or args.no_judge)
        judge_llm = make_llm(model=JUDGE_MODEL, tracker=tracker) if judging else None
        if args.check_judge:
            print(check_judge(products, judge_llm))
            print(f"spent ${tracker.cost_usd:.4f}")
            return 0
        llm = template_llm(tracker) if args.dry_run else make_llm(model=args.model, tracker=tracker)
    except LLMError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 2
    report = run_eval(
        products, expectations, llm, judge_llm, effort=args.effort, repeat=args.repeat
    )
    name = f"{'dry-run' if args.dry_run else args.model}-{args.effort}.json"
    out = Path(args.out) if args.out else OUTPUT_PATH.parent / "eval" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    print(format_report(report, expectations))
    print(f"\nLLM calls: {tracker.calls}, spent ${tracker.cost_usd:.4f} with the judge.\n{out}")
    return 1 if any(score.error for score in report.scores) else 0


def cmd_serve(args: argparse.Namespace) -> int:
    """Run the proposal API."""
    import uvicorn

    from .api import create_app
    from .notify import ConsoleNotifier, TelegramNotifier
    from .service import ProposalService
    from .store import ProposalStore

    settings = ApiSettings()
    shopify = ShopifySettings(_env_file=ENV_FILES)
    api_key = settings.product_content_api_key
    shop_name = args.shop or settings.product_content_shop
    dry_run = args.dry_run or settings.dry_run
    real_store = shop_name == "shopify"
    if real_store and not api_key:
        print("FAILED: set PRODUCT_CONTENT_API_KEY in .env; this API can change the store.")
        return 2
    tracker = CostTracker(budget_usd=settings.api_budget_usd)
    try:
        shop = make_shop(shop_name)
        llm = template_llm(tracker) if dry_run else make_llm(model=args.model, tracker=tracker)
    except (ShopError, LLMError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 2
    # The fake store forgets everything on exit, so its proposals do too.
    db_path = settings.product_content_db_path if real_store else ":memory:"
    if settings.telegram_bot_token and settings.telegram_chat_id:
        notifier = TelegramNotifier(
            settings.telegram_bot_token.get_secret_value(), settings.telegram_chat_id
        )
    else:
        notifier = ConsoleNotifier()
    app = create_app(
        ProposalService(shop, llm, ProposalStore(db_path), notifier),
        api_key=api_key.get_secret_value() if api_key else None,
        webhook_secret=shopify.shopify_client_secret.get_secret_value() or None,
        shop_domain=shop.domain if isinstance(shop, ShopifyClient) else None,
    )
    mode = "dry run (fake model)" if dry_run else f"live ({args.model})"
    print(f"Mode: {mode}\nStore: {shop_name}\nDocs: http://localhost:{args.port}/docs\n")
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def cmd_subscribe(args: argparse.Namespace) -> int:
    """Ask Shopify to send new products to this API."""
    from .api import WEBHOOK_PATH

    uri = args.url.rstrip("/") + WEBHOOK_PATH
    if not uri.startswith("https://"):
        print("FAILED: Shopify only sends webhooks to an https:// address.", file=sys.stderr)
        return 2
    subscription = {"uri": uri, "includeFields": ["id", "admin_graphql_api_id"]}
    try:
        ShopifyClient(ShopifySettings(_env_file=ENV_FILES)).mutate(
            SUBSCRIBE, {"topic": "PRODUCTS_CREATE", "input": subscription}
        )
    except ShopError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"New products will be sent to {uri}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="product_content")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate", help="Write content for products; the store is only read.")
    gen.add_argument("--shop", choices=["fake", "shopify"], default="fake")
    gen.add_argument("--limit", type=int, help="Only the first N products.")
    gen.add_argument("--out", default=str(OUTPUT_PATH), help="JSON file to write.")
    gen.set_defaults(run=cmd_generate)

    ev = sub.add_parser("eval", help="Score the copy for the sample catalog.")
    ev.add_argument("--repeat", type=int, default=1, help="Runs per product.")
    ev.add_argument("--no-judge", action="store_true", help="Labels only, no LLM judge.")
    ev.add_argument("--check-judge", action="store_true", help="Test the judge, then stop.")
    ev.add_argument("--out", help="JSON file for the full results.")
    ev.set_defaults(run=cmd_eval)

    srv = sub.add_parser("serve", help="Run the proposal API.")
    srv.add_argument(
        "--shop", choices=["fake", "shopify"], help="Default: PRODUCT_CONTENT_SHOP, else fake."
    )
    srv.add_argument("--host", default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8001)
    srv.add_argument("--model", default=DEFAULT_MODEL)
    srv.add_argument(
        "--dry-run",
        action="store_true",
        help="Fake model; no API key. Also on when DRY_RUN=1.",
    )
    srv.set_defaults(run=cmd_serve, verbose=True)

    hook = sub.add_parser("subscribe", help="Register the new-product webhook in Shopify.")
    hook.add_argument("url", help="Public https:// address of this API.")
    hook.set_defaults(run=cmd_subscribe, verbose=False)

    for command, budget in ((gen, 0.50), (ev, 1.00)):
        command.add_argument("--handle", action="append", help="Only this product (repeatable).")
        command.add_argument("--model", default=DEFAULT_MODEL)
        command.add_argument(
            "--effort", default=DEFAULT_EFFORT, choices=["low", "medium", "high", "xhigh", "max"]
        )
        command.add_argument("--budget", type=float, default=budget, help="Stop above this USD.")
        command.add_argument("--dry-run", action="store_true", help="Fake model; no API key.")
        command.add_argument("-v", "--verbose", action="store_true", help="Log every LLM call.")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
