"""Write content for one product with an LLM."""

from __future__ import annotations

import logging

from llm_core import LLMClient, Message, Usage, strict_json_schema
from shop_core import Product

from .checks import check, missing_facts
from .prompts import PROMPT_VERSION, render_product, system_prompt
from .schemas import GeneratedContent, Issue, ProductContent

logger = logging.getLogger(__name__)

CONTENT_SCHEMA = strict_json_schema(ProductContent)
DEFAULT_EFFORT = "medium"
# Thinking counts toward max_tokens, so leave room beyond the ~900-token JSON answer.
MAX_TOKENS = 12_000

_REPAIR = """\
An automatic check rejected that answer:
{problems}
Correct or remove each of these, keep everything else, and update `claims` to match the new \
copy. Return the full JSON only."""


class GenerationError(Exception):
    """The model did not return usable content for a product."""


def generate(
    product: Product,
    llm: LLMClient,
    *,
    model: str | None = None,
    effort: str | None = DEFAULT_EFFORT,
    max_attempts: int = 2,
) -> GeneratedContent:
    """Write and check content for `product`.

    An invalid answer, or one that fails the checks, goes back to the model once. If problems
    remain, the better version is returned as `needs_review`.
    """
    if missing := missing_facts(product):
        return GeneratedContent(
            product_id=product.id,
            handle=product.handle,
            status="needs_input",
            missing=missing,
            prompt_version=PROMPT_VERSION,
        )

    messages = [Message(role="user", content=render_product(product))]
    usage, cost = Usage(), 0.0
    best: tuple[ProductContent, list[Issue]] | None = None
    for attempt in range(1, max_attempts + 1):
        response = llm.complete(
            messages,
            system=system_prompt(),
            model=model,
            max_tokens=MAX_TOKENS,
            output_schema=CONTENT_SCHEMA,
            effort=effort,
            tag="generate",
        )
        usage, cost = usage + response.usage, cost + response.cost_usd
        if response.stop_reason != "end_turn":  # cut off or refused: a retry would not help
            if best:
                break
            raise GenerationError(f"{product.handle}: model stopped with {response.stop_reason}")
        try:
            content = _parse(response.text, product)
        except ValueError as exc:
            problems = str(exc)
        else:
            issues = check(content, product)
            if best is None or len(issues) < len(best[1]):
                best = content, issues
            if not issues:
                break
            problems = "\n".join(f"- {issue.field}: {issue.message}" for issue in issues)
        logger.warning("generate handle=%s attempt=%d rejected", product.handle, attempt)
        messages = [
            *messages,
            Message(role="assistant", content=response.text or "(empty)"),
            Message(role="user", content=_REPAIR.format(problems=problems)),
        ]
    if best is None:
        raise GenerationError(f"{product.handle}: no valid content after {max_attempts} attempts")
    content, issues = best
    return GeneratedContent(
        product_id=product.id,
        handle=product.handle,
        status="needs_review" if issues else "ready",
        content=content,
        issues=issues,
        model=response.model,
        prompt_version=PROMPT_VERSION,
        usage=usage,
        cost_usd=cost,
        attempts=attempt,
    )


def _parse(text: str, product: Product) -> ProductContent:
    """Validate the answer. Raises ValueError (ValidationError is one)."""
    content = ProductContent.model_validate_json(text)
    if len(content.image_alts) != len(product.images):
        raise ValueError(
            f"image_alts has {len(content.image_alts)} items; image_count is {len(product.images)}"
        )
    return content
