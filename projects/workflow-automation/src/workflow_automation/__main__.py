"""Command line: `uv run python -m workflow_automation {eval,process,serve,demo} [--dry-run]`."""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from llm_core import BudgetExceededError, CostTracker, FakeLLM, LLMError, Message

from .config import DEFAULT_MODEL, make_client
from .evaluate import format_report, run_eval
from .pipeline import Pipeline, build_pipeline
from .prompts import render_message
from .samples import load_samples
from .schemas import LabeledSample, TriageResult
from .settings import AppSettings
from .triage import TriageError
from .webhooks import message_to_payload


def oracle_llm(samples: list[LabeledSample]) -> FakeLLM:
    """A fake model that answers with each sample's own labels, for a key-less dry run.

    A message that is not a sample gets a fixed "other / normal" answer.
    """
    by_prompt = {render_message(s.message): s for s in samples}

    def respond(messages: list[Message], system: str | None) -> str:
        sample = by_prompt.get(str(messages[0].content))
        if sample is None:
            return TriageResult(
                category="other",
                priority="normal",
                needs_reply=True,
                summary="(dry run) not a bundled sample; a fake model cannot read it.",
                confidence=0.0,
            ).model_dump_json()
        e = sample.expected
        return TriageResult(
            category=e.category,
            priority=e.priority,
            needs_reply=e.needs_reply,
            fields=e.fields,
            summary=f"(dry run) {sample.message.subject or sample.message.id}",
            confidence=1.0,
        ).model_dump_json()

    return FakeLLM(respond)


def cmd_eval(args: argparse.Namespace) -> int:
    samples = load_samples()
    if args.limit:
        samples = samples[: args.limit]
    tracker = CostTracker(budget_usd=args.budget)
    if args.dry_run:
        llm = oracle_llm(samples)
        llm.tracker = tracker
    else:
        try:
            llm = make_client(model=args.model, tracker=tracker)
        except LLMError as exc:
            print(f"{exc}\nOr run with --dry-run to see the report format offline.")
            return 2
    try:
        report = run_eval(samples, llm, model=args.model, effort=args.effort)
    except LLMError as exc:
        print(f"Eval stopped: {exc}", file=sys.stderr)
        return 1
    if args.dry_run:
        print("Dry run: a fake model answers with the labels; tokens and cost are estimates.\n")
    print(format_report(report))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report.summary(), indent=2), encoding="utf-8")
    return 0


def dry_run_settings(settings: AppSettings, db_name: str = "crm-dry-run.db") -> AppSettings:
    """Keep fake results out of the real CRM, and send nothing outside this machine."""
    return settings.model_copy(
        update={
            "crm_db_path": settings.crm_db_path.with_name(db_name),
            "google_sheets_spreadsheet_id": None,
            "telegram_bot_token": None,
        }
    )


def make_api_pipeline(
    args: argparse.Namespace, settings: AppSettings, db_name: str | None = None
) -> Pipeline | None:
    """The pipeline behind the web API; None (after printing why) if no client can be made."""
    tracker = CostTracker(budget_usd=settings.api_budget_usd)
    if args.dry_run:
        llm = oracle_llm(load_samples())
        llm.tracker = tracker
        settings = dry_run_settings(settings, db_name or "crm-dry-run.db")
    else:
        try:
            llm = make_client(model=args.model, tracker=tracker)
        except LLMError as exc:
            print(f"{exc}\nOr add --dry-run to use a fake model.")
            return None
        if db_name:
            settings = settings.model_copy(
                update={"crm_db_path": settings.crm_db_path.with_name(db_name)}
            )
    return build_pipeline(llm, settings)


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .api import create_app

    settings = AppSettings()
    pipeline = make_api_pipeline(args, settings)
    if pipeline is None:
        return 2
    secret = settings.webhook_secret.get_secret_value() if settings.webhook_secret else None
    if secret is None and args.host not in ("127.0.0.1", "localhost"):
        print("Warning: WEBHOOK_SECRET is not set, so anyone who can reach this port can post.")
    mode = "dry run (fake model)" if args.dry_run else f"live ({args.model})"
    shown_host = "localhost" if args.host == "0.0.0.0" else args.host
    print(f"Mode: {mode}\nCRM: {pipeline.crm.path}\nDocs: http://{shown_host}:{args.port}/docs\n")
    uvicorn.run(create_app(pipeline, webhook_secret=secret), host=args.host, port=args.port)
    return 0


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def cmd_demo(args: argparse.Namespace) -> int:
    """Start the API on a local port, post samples to its webhooks, then post one again."""
    import httpx
    import uvicorn

    from .api import create_app

    settings = AppSettings()
    db_name = "crm-demo-dry-run.db" if args.dry_run else "crm-demo.db"
    settings.crm_db_path.with_name(db_name).unlink(missing_ok=True)  # each demo starts empty
    pipeline = make_api_pipeline(args, settings, db_name)
    if pipeline is None:
        return 2
    secret = "demo-secret"
    port = args.port or _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(pipeline, webhook_secret=secret),
            host="127.0.0.1",
            port=port,
            log_level="warning",
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            print("The API server did not start.", file=sys.stderr)
            return 1
        time.sleep(0.05)

    samples = load_samples()[: args.limit]
    base = f"http://127.0.0.1:{port}"
    print(f"API at {base} (dry run: {args.dry_run}); CRM: {pipeline.crm.path}\n")
    rows, failures = [], 0
    try:
        with httpx.Client(base_url=base, headers={"X-Webhook-Secret": secret}, timeout=60) as http:
            # The last post repeats the first message, as a webhook retry would.
            for message in [*(s.message for s in samples), samples[0].message]:
                path, body = message_to_payload(message)
                resp = http.post(path, json=body)
                if resp.status_code != 200:
                    failures += 1
                    print(f"POST {path} {message.id}: HTTP {resp.status_code} {resp.text}")
                    if resp.status_code == 503:
                        break
                    continue
                rows.append((path, resp.json()))
            health = http.get("/health").json()
    finally:
        server.should_exit = True
        thread.join(timeout=10)

    print(f"\n{'webhook':<16}{'id':<9}{'status':<11}{'category':<13}{'priority':<9}cost USD")
    for path, r in rows:
        print(
            f"{path:<16}{r['message_id']:<9}{r['status']:<11}{r['category'] or '-':<13}"
            f"{r['priority'] or '-':<9}{r['cost_usd']:.5f}"
        )
    print(
        f"\n{len(rows)} requests answered, {failures} failed. LLM calls: {health['llm_calls']}, "
        f"spent ${health['spent_usd']:.4f}. The repeated id cost nothing."
    )
    return 1 if failures else 0


def cmd_process(args: argparse.Namespace) -> int:
    samples = load_samples()
    if args.id:
        samples = [s for s in samples if s.message.id in set(args.id)]
    elif args.limit:
        samples = samples[: args.limit]
    tracker = CostTracker(budget_usd=args.budget)
    settings = AppSettings()
    if args.dry_run:
        llm = oracle_llm(samples)
        llm.tracker = tracker
        settings = dry_run_settings(settings)
        print("Dry run: fake model, separate CRM file, Sheets and Telegram off.\n")
    else:
        try:
            llm = make_client(model=args.model, tracker=tracker)
        except LLMError as exc:
            print(f"{exc}\nOr run with --dry-run to try the pipeline offline.")
            return 2
    pipeline = build_pipeline(llm, settings)
    outputs = ["sqlite_crm", *(s.name for s in pipeline.sinks)]
    outputs += [n.name for n in pipeline.notifiers]
    print(f"Outputs: {', '.join(outputs)}\nCRM: {settings.crm_db_path}\n")
    counts: Counter[str] = Counter()
    failures = 0
    for sample in samples:
        try:
            result = pipeline.process(sample.message)
        except (LLMError, TriageError) as exc:
            print(f"{sample.message.id}: stopped: {exc}", file=sys.stderr)
            failures += 1
            if isinstance(exc, BudgetExceededError):
                break
            continue
        counts[result.status] += 1
        for name, error in result.failed.items():
            print(f"{sample.message.id}: {name} failed: {error}", file=sys.stderr)
    tickets = pipeline.crm.tickets()
    by_priority = Counter(t["priority"] for t in tickets)
    print(
        f"Processed {counts['processed']}, skipped {counts['duplicate']} duplicates, "
        f"{failures} failed. Spent ${tracker.cost_usd:.4f}."
    )
    print(f"CRM now holds {len(tickets)} tickets: {dict(sorted(by_priority.items()))}")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="workflow_automation")
    sub = parser.add_subparsers(dest="command", required=True)
    ev = sub.add_parser("eval", help="Triage the labeled samples and score the results.")
    ev.add_argument("--model", default=DEFAULT_MODEL)
    ev.add_argument("--effort", default="low", choices=["low", "medium", "high", "xhigh", "max"])
    ev.add_argument("--limit", type=int, help="Only the first N samples.")
    ev.add_argument("--budget", type=float, default=0.50, help="Stop above this USD spend.")
    ev.add_argument("--dry-run", action="store_true", help="Use a fake model; no API key.")
    ev.add_argument("--json-out", help="Also write the summary to this JSON file.")
    ev.add_argument("-v", "--verbose", action="store_true", help="Log every LLM call.")

    pr = sub.add_parser("process", help="Run samples through triage, the CRM and notifiers.")
    pr.add_argument("--model", default=DEFAULT_MODEL)
    pr.add_argument("--id", action="append", help="Only this sample id (repeatable).")
    pr.add_argument("--limit", type=int, help="Only the first N samples.")
    pr.add_argument("--budget", type=float, default=0.50, help="Stop above this USD spend.")
    pr.add_argument("--dry-run", action="store_true", help="Fake model; nothing leaves the PC.")
    pr.add_argument("-v", "--verbose", action="store_true", help="Log every LLM call.")

    sv = sub.add_parser("serve", help="Run the webhook API (docs at /docs).")
    sv.add_argument("--model", default=DEFAULT_MODEL)
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument(
        "--dry-run",
        action="store_true",
        default=os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes"),
        help="Fake model; nothing leaves the PC. Also on when DRY_RUN=1.",
    )
    sv.add_argument("-v", "--verbose", action="store_true", help="Log every LLM call.")

    dm = sub.add_parser("demo", help="Start the API and post sample messages to its webhooks.")
    dm.add_argument("--model", default=DEFAULT_MODEL)
    dm.add_argument("--port", type=int, help="Default: any free port.")
    dm.add_argument("--limit", type=int, default=6, help="Post the first N samples.")
    dm.add_argument("--dry-run", action="store_true", help="Fake model; nothing leaves the PC.")
    dm.add_argument("-v", "--verbose", action="store_true", help="Log every LLM call.")

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    # httpx logs full request URLs at INFO, and Telegram URLs contain the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    commands = {"eval": cmd_eval, "process": cmd_process, "serve": cmd_serve, "demo": cmd_demo}
    return commands[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
