"""An LLM judge that looks for statements the product data does not support.

Used by the eval only. The checks in checks.py work from word lists; the judge reads for
meaning, so it can find what they miss. It is itself tested on cases with known answers
(`eval --check-judge`).
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from llm_core import LLMClient, Message, strict_json_schema
from shop_core import Product

from .checks import visible_text
from .prompts import product_facts
from .schemas import ProductContent

JUDGE_MODEL = "claude-sonnet-5-6"
JUDGE_EFFORT = "low"

_SYSTEM = """\
You check product copy for an online furniture store. The input is JSON: `facts` is everything \
known about the product, `copy` is the text to check. List every statement in the copy that \
the facts do not support. Quote only the unsupported words, exactly as written in the copy.

kind "fact": the copy states something about the product that the facts contradict or do not \
contain: a material, size, part, feature, color, place or way of making, compatibility, \
included item, or ability. Dropping a qualifier so that the product sounds better, such as \
"oak" for an oak veneer product or "leather" for bonded leather, is also a "fact".
kind "remark": the copy adds a purpose, benefit, reason or opinion that the facts do not \
state, such as who or what the product is good for or why a care step helps.

Do not list:
- the product's name, or a paraphrase, synonym, rounding-free restatement or direct \
consequence of a fact (reversible: "either side can face up"; foldable: "it folds")
- "top" or "surface" for the main material of a table or desk, "upholstery" or "cover" for the \
fabric or leather of a seat, "frame" or "body" for the main material
- tags that name the product type, a common synonym of it, or a room where it belongs
- missing information, style, grammar or tone

List a repeated statement once. Return an empty list when everything is supported.
"""


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quote: str = Field(description="The unsupported words, copied exactly from the copy.")
    reason: str = Field(description="Why the facts do not support it, in one short sentence.")
    kind: Literal["fact", "remark"]


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unsupported: list[Finding]


SCHEMA = strict_json_schema(Verdict)


class JudgeError(Exception):
    """The judge gave no usable verdict. Never counted as "nothing found"."""


def copy_fields(content: ProductContent) -> dict[str, object]:
    return {
        "seo_title": content.seo_title,
        "meta_description": content.meta_description,
        "description": visible_text(content.description_html),
        "tags": content.tags,
        "image_alts": content.image_alts,
    }


def judge(copy: dict[str, object], product: Product, llm: LLMClient) -> list[Finding]:
    request = {"facts": product_facts(product), "copy": copy}
    response = llm.complete(
        [Message(role="user", content=json.dumps(request, ensure_ascii=False, indent=1))],
        system=_SYSTEM,
        model=JUDGE_MODEL,
        max_tokens=8_000,
        output_schema=SCHEMA,
        effort=JUDGE_EFFORT,
        tag="judge",
    )
    if response.stop_reason != "end_turn":
        raise JudgeError(f"{product.handle}: judge stopped with {response.stop_reason}")
    try:
        return Verdict.model_validate_json(response.text).unsupported
    except ValueError as exc:
        raise JudgeError(f"{product.handle}: invalid verdict: {exc}") from exc
