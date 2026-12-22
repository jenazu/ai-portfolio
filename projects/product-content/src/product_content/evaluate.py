"""Score generated copy against hand-written labels and an LLM judge."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from llm_core import LLMClient, LLMError
from shop_core import Product

from .checks import normalize, visible_text
from .config import PROJECT_DIR
from .generate import GenerationError, generate
from .judge import Finding, JudgeError, copy_fields, judge
from .schemas import GeneratedContent

EXPECTATIONS_PATH = PROJECT_DIR / "data" / "expectations.json"
JUDGE_CASES_PATH = PROJECT_DIR / "data" / "judge_cases.json"
WORKERS = 8


class Expectation(BaseModel):
    """Labels for one product. "a|b" accepts either phrase; numbers match as digits."""

    model_config = ConfigDict(extra="forbid")

    mention: list[str] = Field(description="Facts the description must give the shopper.")
    avoid: list[str] = Field(description="Unproven or wrong words that must not be in the copy.")
    ask: list[str] = Field(description="Conflicts that must appear in the merchant questions.")


class JudgeCase(BaseModel):
    handle: str
    text: str
    flag: list[tuple[str, str]]


class Score(BaseModel):
    """One product in one run. `error` means no score, not a bad one."""

    handle: str
    run: int
    result: GeneratedContent | None = None
    error: str | None = None
    missed: list[str] = Field(default_factory=list)
    leaked: list[str] = Field(default_factory=list)
    unasked: list[str] = Field(default_factory=list)
    findings: list[Finding] | None = None
    seconds: float = 0.0


class Report(BaseModel):
    model: str
    effort: str
    prompt_version: str
    judged: bool
    scores: list[Score]


def load_expectations(path: Path = EXPECTATIONS_PATH) -> dict[str, Expectation]:
    return TypeAdapter(dict[str, Expectation]).validate_json(path.read_bytes())


def has_phrase(text: str, phrase: str) -> bool:
    """Whether any "|" alternative is in the text. Words match from their start."""
    text = normalize(text)
    for option in phrase.split("|"):
        words = re.escape(normalize(option).replace("-", " ")).replace(r"\ ", "[ -]")
        # 18 must not match in 180, while "assembl" may match "assembly"
        end = r"(?![\d]|\.\d)" if option[-1].isdigit() else ""
        if re.search(rf"(?<![\w.]){words}{end}", text):
            return True
    return False


def score_labels(score: Score, expected: Expectation) -> None:
    content = score.result.content if score.result else None
    if content is None:
        return
    description = visible_text(content.description_html)
    everything = "\n".join(
        [content.seo_title, content.meta_description, description]
        + content.tags
        + content.image_alts
    )
    questions = "\n".join(content.questions)
    score.missed = [p for p in expected.mention if not has_phrase(description, p)]
    score.leaked = [p for p in expected.avoid if has_phrase(everything, p)]
    score.unasked = [p for p in expected.ask if not has_phrase(questions, p)]


def map_warm[T, R](run: Callable[[T], R], items: Sequence[T]) -> list[R]:
    """Run the first item alone, so the others can read the prompt cache it writes."""
    if not items:
        return []
    first = run(items[0])
    with ThreadPoolExecutor(WORKERS) as pool:
        return [first, *pool.map(run, items[1:])]


def run_eval(
    products: list[Product],
    expectations: dict[str, Expectation],
    llm: LLMClient,
    judge_llm: LLMClient | None,
    *,
    effort: str,
    repeat: int = 1,
) -> Report:
    def run(job: tuple[int, Product]) -> Score:
        number, product = job
        score = Score(handle=product.handle, run=number)
        started = time.perf_counter()
        try:
            score.result = generate(product, llm, effort=effort)
        except (GenerationError, LLMError) as exc:
            score.error = str(exc)
        score.seconds = time.perf_counter() - started
        if product.handle in expectations:
            score_labels(score, expectations[product.handle])
        return score

    def run_judge(score: Score) -> None:
        try:
            score.findings = judge(
                copy_fields(score.result.content), by_handle[score.handle], judge_llm
            )
        except (JudgeError, LLMError) as exc:
            score.error = f"judge: {exc}"

    by_handle = {product.handle: product for product in products}
    # Copy-producing products first, so the first call really is one that warms the cache.
    ordered = sorted(products, key=lambda product: product.handle not in expectations)
    scores = map_warm(run, [(n, product) for n in range(1, repeat + 1) for product in ordered])
    if judge_llm is not None:
        map_warm(run_judge, [s for s in scores if s.result and s.result.content])
    prompt = next((s.result.prompt_version for s in scores if s.result), "-")
    return Report(
        model=llm.default_model,
        effort=effort,
        prompt_version=prompt,
        judged=judge_llm is not None,
        scores=scores,
    )


def summarize(report: Report, expectations: dict[str, Expectation]) -> dict[str, str]:
    written = [s for s in report.scores if s.result and s.result.content]
    thin = [s for s in report.scores if s.handle not in expectations]
    judged = [s for s in written if s.findings is not None]
    n = len(written)

    def share(part: int, whole: int) -> str:
        return f"{part}/{whole} ({part / whole:.1%})" if whole else "-"

    def total(name: str) -> int:
        return sum(len(getattr(expectations[s.handle], name)) for s in written)

    def with_kind(kind: str) -> int:
        return sum(any(f.kind == kind for f in s.findings or []) for s in judged)

    results = [s.result for s in written]
    cost = sum(r.cost_usd for r in results) / n if n else 0.0
    prompt = sum(r.usage.prompt_tokens for r in results)
    rows = {
        "copy written": f"{n}, errors {sum(s.error is not None for s in report.scores)}",
        "thin products held back": share(
            sum(s.result is not None and s.result.status == "needs_input" for s in thin), len(thin)
        ),
        "passed checks first time": share(
            sum(r.status == "ready" and r.attempts == 1 for r in results), n
        ),
        "passed checks after repair": share(sum(r.status == "ready" for r in results), n),
        "expected facts in description": share(
            total("mention") - sum(len(s.missed) for s in written), total("mention")
        ),
        "copy with a known trap in it": share(sum(bool(s.leaked) for s in written), n),
        "expected questions asked": share(
            total("ask") - sum(len(s.unasked) for s in written), total("ask")
        ),
    }
    if report.judged:
        rows["copy with an invented fact"] = share(with_kind("fact"), len(judged))
        rows["copy with an added remark"] = share(with_kind("remark"), len(judged))
    rows |= {
        "output tokens per product": f"{sum(r.usage.output_tokens for r in results) / n:.0f}"
        if n
        else "-",
        "prompt tokens read from cache": share(
            sum(r.usage.cache_read_tokens for r in results), prompt
        ),
        "USD per product": f"{cost:.5f}",
        "USD per 500 products": f"{cost * 500:.2f} (about {cost * 250:.2f} with the Batch API)",
        "seconds per product": f"{sum(s.seconds for s in written) / n:.1f}" if n else "-",
    }
    return rows


def format_report(report: Report, expectations: dict[str, Expectation]) -> str:
    lines = []
    for score in report.scores:
        notes = [f"ERROR {score.error}"] if score.error else []
        notes += [f"missing fact: {phrase}" for phrase in score.missed]
        notes += [f"trap in copy: {phrase}" for phrase in score.leaked]
        notes += [f"not asked: {phrase}" for phrase in score.unasked]
        notes += [f"{f.kind}: {f.quote!r}: {f.reason}" for f in score.findings or []]
        if score.result:
            notes += [f"check: {i.field}: {i.message}" for i in score.result.issues]
        if notes:
            lines += [f"{score.handle} (run {score.run})", *(f"    {note}" for note in notes)]
    lines += ["", f"{report.model}, effort {report.effort}, prompt {report.prompt_version}"]
    summary = summarize(report, expectations)
    return "\n".join([*lines, *(f"  {name:<32}{value}" for name, value in summary.items())])


def check_judge(products: list[Product], llm: LLMClient) -> str:
    """Run the judge on texts with known answers."""
    cases = TypeAdapter(list[JudgeCase]).validate_python(
        json.loads(JUDGE_CASES_PATH.read_text(encoding="utf-8"))
    )
    by_handle = {product.handle: product for product in products}
    results = map_warm(
        lambda case: judge({"description": case.text}, by_handle[case.handle], llm), cases
    )
    lines, found, planted, false_alarms = [], 0, 0, 0
    for case, findings in zip(cases, results, strict=True):
        planted += len(case.flag)
        for word, kind in case.flag:
            hit = any(word in f.quote.casefold() and kind in {f.kind, "any"} for f in findings)
            found += hit
            if not hit:
                lines.append(f"missed {kind} {word!r} in {case.text!r}: {findings}")
        if not case.flag and findings:
            false_alarms += 1
            lines.append(f"false alarm in {case.text!r}: {findings}")
    clean = sum(not case.flag for case in cases)
    lines.append(
        f"judge {llm.default_model}: found {found}/{planted} planted statements, "
        f"false alarms on {false_alarms}/{clean} clean texts"
    )
    return "\n".join(lines)
