"""The chat loop: the model asks for tools, this code runs them, within hard limits."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from llm_core import LLMClient, LLMError, LLMResponse, Message, strict_json_schema
from shop_core import OrderReader, ShopClient

from .policies import Citation, check_citations
from .prompts import PROMPT_VERSION, system_prompt
from .tools import Handoff, Toolbox, tool_definitions
from .trace import Trace

logger = logging.getLogger(__name__)

DEFAULT_EFFORT = "medium"
# Thinking counts toward max_tokens, so leave room beyond the short answer.
MAX_TOKENS = 8_000

UNAVAILABLE = (
    "Sorry, I can't answer right now. Please try again in a moment, or leave your email address "
    "and our team will get back to you."
)
CHAT_FULL = (
    "This chat has reached its limit. Please start a new one, or contact our team, "
    "Monday to Friday, 9:00 to 17:00 Eastern Time."
)
TOO_LONG = "That message is too long for me. Could you send a shorter version?"

_TOOL_LIMIT = "The tool limit of this chat is reached. Answer with what you have, or hand off."
_NOT_PASSED_ON = (
    "the reply says that the team has the request, but handoff_to_human has not succeeded in this "
    "chat. Call it now, or remove the claim"
)
# Catches a model that makes the claim and reports the opposite. English only.
_CLAIM = re.compile(
    r"\b(?:i have|i've) (?:now |already |just )?(?:passed|sent|forwarded|handed)\b"
    r"[^.?!]*\b(?:team|them)\b",
    re.IGNORECASE,
)
_REPAIR = """\
An automatic check rejected your last answer, and the customer has not seen it:
{problems}
Correct this, calling a tool first if one is needed, and send the full answer again. If no \
policy sentence supports a rule, remove the rule from the reply."""


class Answer(BaseModel):
    """What the model returns at the end of a turn."""

    model_config = ConfigDict(extra="forbid")

    reply: str = Field(min_length=1)
    citations: list[Citation]
    says_passed_on: bool = Field(
        description="The reply says that something was passed to the team, now or earlier."
    )


@dataclass(frozen=True)
class Limits:
    """Per chat, except `calls_per_turn`."""

    turns: int = 30
    message_chars: int = 2_000
    calls_per_turn: int = 6
    tool_calls: int = 20
    cost_usd: float = 0.20


@dataclass
class Turn:
    """The answer to one customer message."""

    reply: str
    citations: list[Citation] = field(default_factory=list)
    handoffs: list[Handoff] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    problem: str | None = None  # why the customer got a fixed reply instead of the model's


ANSWER_SCHEMA = strict_json_schema(Answer)


def claims_handoff(answer: Answer) -> bool:
    """Whether the customer would believe that the team has the request."""
    return answer.says_passed_on or bool(_CLAIM.search(answer.reply.replace("\u2019", "'")))


class _Failed(Exception):
    """The model gave no usable answer in this turn."""


class Chat:
    """One conversation with one customer. Not safe to use from two threads at once."""

    def __init__(
        self,
        llm: LLMClient,
        shop: ShopClient,
        orders: OrderReader,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        model: str | None = None,
        effort: str | None = DEFAULT_EFFORT,
        limits: Limits | None = None,
        trace: Trace | None = None,
        on_handoff: Callable[[Handoff], None] | None = None,
    ) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.toolbox = Toolbox(shop, orders, now=now, on_handoff=on_handoff)
        self.limits = limits or Limits()
        self.cost_usd = 0.0
        self.tool_calls = 0
        self.turns = 0
        self._llm = llm
        self._model = model
        self._effort = effort
        self._trace = trace
        self._system = system_prompt(now().date())
        self._tools = tool_definitions()
        # Only ever appended to within a turn: the API ties the model's reasoning blocks to
        # everything before them, and the prompt cache needs an unchanged beginning.
        self._messages: list[Message] = []

    def send(self, text: str) -> Turn:
        """Answer one customer message. Never raises for a model or store failure."""
        self._log("customer", text=text)
        if self.turns >= self.limits.turns or self.cost_usd >= self.limits.cost_usd:
            return self._finish(Turn(CHAT_FULL, problem="chat limit reached"))
        if not text.strip() or len(text) > self.limits.message_chars:
            return self._finish(Turn(TOO_LONG, problem="message empty or too long"))
        self.turns += 1
        turn = Turn("")
        start, cost, handoffs = len(self._messages), self.cost_usd, len(self.toolbox.handoffs)
        self._messages.append(Message(role="user", content=text))
        try:
            answer = self._answer(turn)
            turn.reply, turn.citations = answer.reply, answer.citations
        except (LLMError, _Failed) as exc:
            logger.warning("chat %s: %s", self.id, exc)
            turn.reply, turn.problem = UNAVAILABLE, str(exc)
            # Drop the half-finished turn, so no tool call is left without its result.
            del self._messages[start:]
            self._messages += [
                Message(role="user", content=text),
                Message(role="assistant", content=UNAVAILABLE),
            ]
        turn.cost_usd = self.cost_usd - cost
        turn.handoffs = self.toolbox.handoffs[handoffs:]
        return self._finish(turn)

    def _answer(self, turn: Turn) -> Answer:
        repaired = False
        for _ in range(self.limits.calls_per_turn):
            response = self._call()
            if response.stop_reason == "schema_enforcement_failed":
                continue  # nothing usable came back, and asking again can succeed
            if response.stop_reason not in ("tool_use", "end_turn"):
                raise _Failed(f"model stopped with {response.stop_reason}")
            self._messages.append(Message(role="assistant", content=response.content))
            if response.tool_calls:
                results = [self._run_tool(turn, call) for call in response.tool_calls]
                self._messages.append(Message(role="user", content=results))
                continue
            try:
                answer = Answer.model_validate_json(response.text)
                problems = check_citations(answer.citations)
                if not self.toolbox.handoffs and claims_handoff(answer):
                    problems.append(_NOT_PASSED_ON)
            except ValueError as exc:
                problems = [str(exc)]
            if not problems:
                return answer
            self._log("rejected", problems=problems)
            if repaired:
                raise _Failed(f"answer rejected twice: {problems[0]}")
            repaired = True
            listed = "\n".join(f"- {problem}" for problem in problems)
            self._messages.append(Message(role="user", content=_REPAIR.format(problems=listed)))
        raise _Failed(f"no answer after {self.limits.calls_per_turn} model calls")

    def _call(self) -> LLMResponse:
        if self.cost_usd >= self.limits.cost_usd:
            raise _Failed("chat budget spent")
        response = self._llm.complete(
            list(self._messages),
            system=self._system,
            model=self._model,
            max_tokens=MAX_TOKENS,
            tools=self._tools,
            output_schema=ANSWER_SCHEMA,
            effort=self._effort,
            tag="chat",
        )
        self.cost_usd += response.cost_usd
        self._log(
            "model",
            model=response.model,
            prompt=PROMPT_VERSION,
            stop=response.stop_reason,
            usage=response.usage.model_dump(),
            cost_usd=round(response.cost_usd, 6),
        )
        return response

    def _run_tool(self, turn: Turn, call: Any) -> dict[str, Any]:
        turn.tools.append(call.name)
        self.tool_calls += 1
        # A handoff is the way out of a stuck chat, so it still works once after the limit.
        over = self.tool_calls > self.limits.tool_calls
        if over and (call.name != "handoff_to_human" or self.toolbox.handoffs):
            result, failed = _TOOL_LIMIT, True
        else:
            result, failed = self.toolbox.run(call.name, call.input)
        self._log("tool", name=call.name, input=call.input, result=result, failed=failed)
        block = {"type": "tool_result", "tool_use_id": call.id, "content": result}
        return block | {"is_error": True} if failed else block

    def _finish(self, turn: Turn) -> Turn:
        self._log(
            "reply",
            text=turn.reply,
            citations=[citation.model_dump() for citation in turn.citations],
            cost_usd=round(turn.cost_usd, 6),
            problem=turn.problem,
        )
        return turn

    def _log(self, event: str, **data: Any) -> None:
        if self._trace:
            self._trace.write(self.id, event, **data)
