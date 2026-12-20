"""Classify, summarize and extract one inbound message with an LLM."""

from __future__ import annotations

import logging
import re

from pydantic import BaseModel, ValidationError

from llm_core import LLMClient, Message, Usage, strict_json_schema

from .prompts import PROMPT_VERSION, SYSTEM_PROMPT, render_message
from .schemas import Category, InboundMessage, Priority, TriageResult

logger = logging.getLogger(__name__)

TRIAGE_SCHEMA = strict_json_schema(TriageResult)
# Classification and extraction are simple, high-volume work: "low" effort keeps thinking short.
DEFAULT_EFFORT = "low"
# Thinking counts toward max_tokens, so leave room beyond the ~200-token JSON answer.
MAX_TOKENS = 4096
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


class TriageError(Exception):
    """The model did not return a valid TriageResult."""


class TriageOutcome(BaseModel):
    message_id: str
    result: TriageResult
    model: str
    prompt_version: str
    usage: Usage
    cost_usd: float
    attempts: int


def triage(
    message: InboundMessage,
    llm: LLMClient,
    *,
    model: str | None = None,
    effort: str | None = DEFAULT_EFFORT,
    max_attempts: int = 2,
) -> TriageOutcome:
    """Run the triage prompt and validate the answer.

    Structured outputs make invalid JSON unlikely; if validation still fails (or the
    provider ignores the schema), the error is sent back to the model once to fix.
    """
    messages = [Message(role="user", content=render_message(message))]
    usage, cost = Usage(), 0.0
    for attempt in range(1, max_attempts + 1):
        response = llm.complete(
            messages,
            system=SYSTEM_PROMPT,
            model=model,
            max_tokens=MAX_TOKENS,
            output_schema=TRIAGE_SCHEMA,
            effort=effort,
            tag="triage",
        )
        usage, cost = usage + response.usage, cost + response.cost_usd
        try:
            result = TriageResult.model_validate_json(_FENCE.sub("", response.text.strip()))
        except ValidationError as exc:
            logger.warning("triage id=%s attempt=%d invalid output", message.id, attempt)
            messages = [
                *messages,
                Message(role="assistant", content=response.text or "(empty)"),
                Message(
                    role="user",
                    content=f"That JSON is invalid:\n{exc}\nReturn the corrected JSON only.",
                ),
            ]
            continue
        return TriageOutcome(
            message_id=message.id,
            result=apply_business_rules(result),
            model=response.model,
            prompt_version=PROMPT_VERSION,
            usage=usage,
            cost_usd=cost,
            attempts=attempt,
        )
    raise TriageError(f"No valid triage result for {message.id} after {max_attempts} attempts")


def apply_business_rules(result: TriageResult) -> TriageResult:
    """Deterministic rules that hold whatever the model says."""
    if result.category is Category.SPAM:
        return result.model_copy(update={"priority": Priority.LOW, "needs_reply": False})
    return result
