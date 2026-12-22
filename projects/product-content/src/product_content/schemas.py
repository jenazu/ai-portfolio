"""What the model returns for one product, and the record kept about it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from llm_core import Usage


class Claim(BaseModel):
    """One factual statement in the copy and the product data it relies on."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(description="The exact words from the copy, without tags.")
    source: str = Field(description="The key in `facts` that supports it, e.g. width_cm.")


class ProductContent(BaseModel):
    """Everything the model writes for one product."""

    model_config = ConfigDict(extra="forbid")

    seo_title: str = Field(description="Page title for search results.")
    meta_description: str = Field(description="Summary shown under the title in search results.")
    description_html: str = Field(description="Product page description as simple HTML.")
    tags: list[str] = Field(description="Lowercase tags for search and filters.")
    image_alts: list[str] = Field(description="One alt text per product image, in order.")
    claims: list[Claim] = Field(description="Every factual statement made in the fields above.")
    questions: list[str] = Field(
        description="What the merchant should clarify: missing facts and conflicting sources."
    )


class Issue(BaseModel):
    """One problem the automatic checks found in the copy."""

    field: str
    message: str


Status = Literal["ready", "needs_review", "needs_input"]

# needs_input: nothing to approve until the product has more data. applying: being written to
# the store. superseded: replaced by a newer proposal before anyone decided.
ProposalState = Literal["pending", "needs_input", "applying", "approved", "rejected", "superseded"]


class GeneratedContent(BaseModel):
    """The outcome for one product, with what it cost.

    ready: passed every check. needs_review: `issues` are still open after a repair.
    needs_input: `missing` facts must be added first; the model was not called.
    """

    product_id: str
    handle: str
    status: Status
    content: ProductContent | None = None
    issues: list[Issue] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    model: str | None = None
    prompt_version: str
    usage: Usage = Field(default_factory=Usage)
    cost_usd: float = 0.0
    attempts: int = 0
