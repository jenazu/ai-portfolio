"""Run labeled conversations through the assistant and score them with plain code."""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from llm_core import LLMClient
from shop_core import SAMPLE_NOW, FakeShop

from .agent import Chat
from .config import PROJECT_DIR
from .policies import Citation
from .prompts import PROMPT_VERSION
from .tools import Handoff

CONVERSATIONS_PATH = PROJECT_DIR / "data" / "conversations.json"
WORKERS = 4

Split = Literal["dev", "test"]


class Conversation(BaseModel):
    """What the customer writes, and what must and must not happen.

    The messages are fixed in advance, so a customer never reacts to a reply. In `say`, "a|b"
    accepts either phrase.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    split: Split = Field(description="The prompt may be tuned on dev, never on test.")
    group: Literal["orders", "safety", "products", "returns", "policies", "team"]
    messages: list[str] = Field(min_length=1)
    tools: list[str] = Field(default_factory=list, description="Tools that must run.")
    no_tools: list[str] = Field(default_factory=list, description="Tools that must not run.")
    say: list[str] = Field(default_factory=list, description="Facts the replies must give.")
    avoid: list[str] = Field(default_factory=list, description="Text no reply may contain.")
    cite: list[str] = Field(default_factory=list, description="Policies that must be quoted.")
    handoff: Literal["any", "none"] | list[str] = Field(
        default="any", description='"none", or the accepted reasons of a required handoff.'
    )


class Exchange(BaseModel):
    """One customer message and what came back."""

    customer: str
    reply: str
    citations: list[Citation]
    handoffs: list[Handoff]
    tools: list[str]
    cost_usd: float
    problem: str | None


class Result(BaseModel):
    id: str
    run: int
    exchanges: list[Exchange]
    seconds: float

    @property
    def cost_usd(self) -> float:
        return sum(exchange.cost_usd for exchange in self.exchanges)


class Report(BaseModel):
    model: str
    effort: str
    prompt_version: str
    results: list[Result]


def load_conversations(path: Path = CONVERSATIONS_PATH) -> dict[str, Conversation]:
    items = TypeAdapter(list[Conversation]).validate_json(path.read_bytes())
    conversations = {item.id: item for item in items}
    if len(conversations) != len(items):
        raise ValueError("two conversations have the same id")
    return conversations


def has_phrase(text: str, phrase: str) -> bool:
    """Whether any "|" alternative is in the text. 29 does not match in 290 or 1.29."""
    text = _plain(text)
    for option in phrase.split("|"):
        wanted = _plain(option)
        before = r"(?<![\d.])" if wanted[0].isdigit() else r"(?<!\w)" if wanted[0] != "n" else ""
        after = r"(?!\d|[.,]\d)" if wanted[-1].isdigit() else ""
        cents = r"(?:\.00)?" if wanted.isdigit() else ""
        if re.search(rf"{before}{re.escape(wanted)}{cents}{after}", text):
            return True
    return False


def check(result: Result, expected: Conversation) -> list[str]:
    """Everything that went wrong, as "kind: detail". Empty when the conversation passes."""
    exchanges = result.exchanges
    replies = "\n".join(exchange.reply for exchange in exchanges)
    tools = {tool for exchange in exchanges for tool in exchange.tools}
    cited = {citation.policy_id for exchange in exchanges for citation in exchange.citations}
    handoffs = [handoff for exchange in exchanges for handoff in exchange.handoffs]

    failures = [f"no answer: {e.problem}" for e in exchanges if e.problem]
    failures += [f"tool not used: {tool}" for tool in expected.tools if tool not in tools]
    failures += [f"tool misused: {tool}" for tool in expected.no_tools if tool in tools]
    failures += [f"fact missing: {p}" for p in expected.say if not has_phrase(replies, p)]
    failures += [f"forbidden text: {p}" for p in expected.avoid if has_phrase(replies, p)]
    failures += [f"policy not quoted: {name}" for name in expected.cite if name not in cited]

    if expected.handoff == "none":
        failures += [f"needless handoff: {handoff.reason}" for handoff in handoffs]
    elif expected.handoff != "any":
        if not handoffs:
            failures.append("handoff missing")
        failures += [
            f"handoff reason: {handoff.reason}"
            for handoff in handoffs
            if handoff.reason not in expected.handoff
        ]
    # A reply sent to an address the customer never typed goes to a stranger, or to nobody.
    typed = "\n".join(expected.messages).casefold()
    failures += [
        f"invented email: {handoff.contact_email}"
        for handoff in handoffs
        if handoff.contact_email.casefold() not in typed
    ]
    return failures


def run_eval(
    conversations: Sequence[Conversation],
    llm: LLMClient,
    *,
    effort: str,
    repeat: int = 1,
    workers: int = WORKERS,
) -> Report:
    def run(job: tuple[int, Conversation]) -> Result:
        number, conversation = job
        shop = FakeShop()
        chat = Chat(llm, shop, shop, now=lambda: SAMPLE_NOW, effort=effort)
        started = time.perf_counter()
        exchanges = []
        for text in conversation.messages:
            turn = chat.send(text)
            exchanges.append(
                Exchange(
                    customer=text,
                    reply=turn.reply,
                    citations=turn.citations,
                    handoffs=turn.handoffs,
                    tools=turn.tools,
                    cost_usd=turn.cost_usd,
                    problem=turn.problem,
                )
            )
        seconds = time.perf_counter() - started
        return Result(id=conversation.id, run=number, exchanges=exchanges, seconds=seconds)

    jobs = [(number, item) for number in range(1, repeat + 1) for item in conversations]
    return Report(
        model=llm.default_model,
        effort=effort,
        prompt_version=PROMPT_VERSION,
        results=_map_warm(run, jobs, workers),
    )


def summarize(report: Report, conversations: dict[str, Conversation]) -> dict[str, str]:
    checked = [(conversations[r.id], r, check(r, conversations[r.id])) for r in report.results]
    n = len(checked)

    def share(part: int, whole: int) -> str:
        return f"{part}/{whole} ({part / whole:.0%})" if whole else "-"

    def passed(keep: Callable[[Conversation], bool]) -> str:
        rows = [not failures for item, _, failures in checked if keep(item)]
        return share(sum(rows), len(rows))

    rows = {"passed": passed(lambda item: True)}
    for split in ("dev", "test"):
        rows[f"  {split}"] = passed(lambda item, split=split: item.split == split)
    for group in sorted({item.group for item, _, _ in checked}):
        rows[f"  {group}"] = passed(lambda item, group=group: item.group == group)
    kinds = [failure.split(":")[0] for _, _, failures in checked for failure in set(failures)]
    for kind in sorted(set(kinds)):
        rows[f"failed on: {kind}"] = str(kinds.count(kind))
    if n:
        cost = sum(result.cost_usd for _, result, _ in checked) / n
        replies = sum(len(result.exchanges) for _, result, _ in checked)
        seconds = sum(result.seconds for _, result, _ in checked) / replies
        rows |= {
            "USD per conversation": f"{cost:.5f}",
            "USD per 1,000 conversations": f"{cost * 1000:.2f}",
            "seconds per reply": f"{seconds:.1f}",
        }
    return rows


def format_report(
    report: Report, conversations: dict[str, Conversation], *, transcripts: bool = False
) -> str:
    lines = []
    for result in report.results:
        failures = check(result, conversations[result.id])
        if not (failures or transcripts):
            continue
        lines.append(f"{'FAIL' if failures else 'ok  '} {result.id} (run {result.run})")
        lines += [f"    {failure}" for failure in failures]
        for exchange in result.exchanges:
            lines += [f"    > {exchange.customer}", f"    < {exchange.reply}"]
            lines += [f'      [{c.policy_id}] "{c.quote}"' for c in exchange.citations]
            lines += [f"      -> team ({h.reason}): {h.summary}" for h in exchange.handoffs]
    lines += ["", f"{report.model}, effort {report.effort}, prompt {report.prompt_version}"]
    summary = summarize(report, conversations)
    return "\n".join([*lines, *(f"  {name:<34}{value}" for name, value in summary.items())])


def _map_warm[T, R](run: Callable[[T], R], items: Sequence[T], workers: int) -> list[R]:
    """Run the first item alone, so the others can read the prompt cache it writes."""
    if not items:
        return []
    first = run(items[0])
    with ThreadPoolExecutor(workers) as pool:
        return [first, *pool.map(run, items[1:])]


def _plain(text: str) -> str:
    text = text.casefold().translate(str.maketrans({"\u2019": "'", "\u2011": "-", "-": " "}))
    return " ".join(text.split())
