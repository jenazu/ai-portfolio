"""Command line: `uv run python -m workflow_automation eval [--dry-run]`."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from pathlib import Path

from llm_core import BudgetExceededError, CostTracker, FakeLLM, LLMError, Message

from .config import DEFAULT_MODEL, make_client
from .evaluate import format_report, run_eval
from .pipeline import build_pipeline
from .prompts import render_message
from .samples import load_samples
from .schemas import LabeledSample, TriageResult
from .settings import AppSettings
from .triage import TriageError


def oracle_llm(samples: list[LabeledSample]) -> FakeLLM:
    """A fake model that answers with each sample's own labels, for a key-less dry run."""
    by_prompt = {render_message(s.message): s for s in samples}

    def respond(messages: list[Message], system: str | None) -> str:
        sample = by_prompt[str(messages[0].content)]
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
        # Keep fake results out of the real CRM, and send nothing outside this machine.
        settings = settings.model_copy(
            update={
                "crm_db_path": settings.crm_db_path.with_name("crm-dry-run.db"),
                "google_sheets_spreadsheet_id": None,
                "telegram_bot_token": None,
            }
        )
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

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    # httpx logs full request URLs at INFO, and Telegram URLs contain the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return cmd_eval(args) if args.command == "eval" else cmd_process(args)


if __name__ == "__main__":
    raise SystemExit(main())
