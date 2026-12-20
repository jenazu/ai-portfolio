"""Score triage results against the hand-written labels in the samples file."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from llm_core import LLMClient

from .schemas import ExpectedTriage, LabeledSample, Priority, TriageResult
from .triage import TriageError, triage

PRIORITY_ORDER = [Priority.LOW, Priority.NORMAL, Priority.HIGH, Priority.URGENT]
_STOPWORDS = {"the", "and", "for", "with", "of", "a", "an"}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)[-10:]


def _fuzzy(expected: str, actual: str) -> bool:
    """Free-text match: high similarity, or most of the expected key words present."""
    e, a = _norm(expected), _norm(actual)
    if SequenceMatcher(None, e, a).ratio() >= 0.6:
        return True
    words = {w.rstrip("s") for w in e.split() if w not in _STOPWORDS}
    found = {w for w in words if w in {x.rstrip("s") for x in a.split()}}
    return len(found) >= max(1, round(len(words) * 0.5))


def field_matches(name: str, expected: Any, actual: Any) -> bool:
    if actual is None:
        return False
    if name == "phone":
        return _digits(str(expected)) == _digits(str(actual))
    if name == "amount_usd":
        return abs(float(actual) - float(expected)) <= 0.01 * float(expected)
    if name == "deadline":
        return expected == actual
    if name in {"product", "city"}:
        return _fuzzy(str(expected), str(actual))
    return _norm(str(expected)) == _norm(str(actual))


@dataclass
class SampleScore:
    message_id: str
    expected: ExpectedTriage
    result: TriageResult | None = None
    error: str | None = None
    field_hits: dict[str, bool] = field(default_factory=dict)
    cost_usd: float = 0.0
    latency_s: float = 0.0

    @property
    def category_ok(self) -> bool:
        return self.result is not None and self.result.category is self.expected.category

    @property
    def priority_ok(self) -> bool:
        return self.result is not None and self.result.priority is self.expected.priority

    @property
    def priority_close(self) -> bool:
        if self.result is None:
            return False
        gap = PRIORITY_ORDER.index(self.result.priority) - PRIORITY_ORDER.index(
            self.expected.priority
        )
        return abs(gap) <= 1

    @property
    def reply_ok(self) -> bool:
        return self.result is not None and self.result.needs_reply == self.expected.needs_reply


def score(sample: LabeledSample, result: TriageResult) -> dict[str, bool]:
    """Per-field hits for every field the label sets."""
    labelled = sample.expected.fields.model_dump(exclude_none=True)
    return {
        name: field_matches(name, value, getattr(result.fields, name))
        for name, value in labelled.items()
    }


@dataclass
class EvalReport:
    model: str
    effort: str | None
    scores: list[SampleScore]

    def rate(self, pick: Callable[[SampleScore], bool]) -> float:
        return sum(pick(s) for s in self.scores) / len(self.scores) if self.scores else 0.0

    @property
    def field_accuracy(self) -> float:
        hits = [hit for s in self.scores for hit in s.field_hits.values()]
        return sum(hits) / len(hits) if hits else 0.0

    @property
    def total_cost_usd(self) -> float:
        return sum(s.cost_usd for s in self.scores)

    def summary(self) -> dict[str, Any]:
        n = len(self.scores)
        return {
            "model": self.model,
            "effort": self.effort,
            "samples": n,
            "errors": sum(s.error is not None for s in self.scores),
            "category_accuracy": round(self.rate(lambda s: s.category_ok), 3),
            "priority_exact": round(self.rate(lambda s: s.priority_ok), 3),
            "priority_within_one": round(self.rate(lambda s: s.priority_close), 3),
            "needs_reply_accuracy": round(self.rate(lambda s: s.reply_ok), 3),
            "field_accuracy": round(self.field_accuracy, 3),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "avg_cost_usd": round(self.total_cost_usd / n, 6) if n else 0.0,
            "avg_latency_s": round(sum(s.latency_s for s in self.scores) / n, 2) if n else 0.0,
        }


def run_eval(
    samples: list[LabeledSample],
    llm: LLMClient,
    *,
    model: str | None = None,
    effort: str | None = None,
) -> EvalReport:
    scores = []
    for sample in samples:
        entry = SampleScore(message_id=sample.message.id, expected=sample.expected)
        started = time.perf_counter()
        try:
            outcome = triage(sample.message, llm, model=model, effort=effort)
        except TriageError as exc:
            entry.error = str(exc)
        else:
            entry.result = outcome.result
            entry.cost_usd = outcome.cost_usd
            entry.field_hits = score(sample, outcome.result)
        entry.latency_s = time.perf_counter() - started
        scores.append(entry)
    return EvalReport(model=model or llm.default_model, effort=effort, scores=scores)


def format_report(report: EvalReport) -> str:
    """Plain-text table: one row per sample, then the totals."""

    def mark(ok: bool) -> str:
        return "ok" if ok else "X"

    rows = [
        f"{'id':<8} {'category':<24} {'priority':<18} {'reply':<6} {'fields':<7} cost_usd",
    ]
    for s in report.scores:
        if s.result is None:
            rows.append(f"{s.message_id:<8} ERROR {s.error}")
            continue
        cat = f"{mark(s.category_ok)} {s.result.category.value}"
        if not s.category_ok:
            cat += f" (exp {s.expected.category.value})"
        pri = f"{mark(s.priority_ok)} {s.result.priority.value}"
        if not s.priority_ok:
            pri += f" (exp {s.expected.priority.value})"
        hits = s.field_hits
        fields = f"{sum(hits.values())}/{len(hits)}" if hits else "-"
        rows.append(
            f"{s.message_id:<8} {cat:<24} {pri:<18} {mark(s.reply_ok):<6} {fields:<7} "
            f"{s.cost_usd:.6f}"
        )
    missed = [
        f"  {s.message_id}.{name}: expected {getattr(s.expected.fields, name)!r}, "
        f"got {getattr(s.result.fields, name)!r}"
        for s in report.scores
        if s.result is not None
        for name, ok in s.field_hits.items()
        if not ok
    ]
    if missed:
        rows += ["", "Field misses:", *missed]
    rows += ["", "Summary:"]
    rows += [f"  {key:<22} {value}" for key, value in report.summary().items()]
    return "\n".join(rows)
