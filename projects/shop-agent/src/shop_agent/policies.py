"""Store policies: loading them, putting them in the prompt, and checking quotes from them."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache

from pydantic import BaseModel, ConfigDict, Field

from .config import POLICIES_DIR

_SENTENCE_END = re.compile(r"(?<=[.:?!])\s+(?=[A-Z])")
_TYPOGRAPHY = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})

_CITING = """\
## Store policies
These documents are the only source for the store's rules. If they do not answer a question, \
say so and offer to pass it to the team; never fill the gap from what other stores do.

Cite every rule you state: `policy_id` is the id of the document, and `quote` is one or more \
whole sentences copied from it word for word. Quote the sentence with the rule, together with \
any sentence that limits it. Sentences that do not follow each other in the document need \
separate citations."""


class Citation(BaseModel):
    """A rule the assistant relied on, in the document's own words."""

    model_config = ConfigDict(extra="forbid")

    policy_id: str = Field(description="Id of the policy document.")
    quote: str = Field(description="Whole sentences from it, word for word.")


@dataclass(frozen=True)
class Policy:
    id: str
    title: str
    body: str

    @property
    def sentences(self) -> list[str]:
        """The body as whole sentences. A list item counts as one or more sentences."""
        blocks = re.split(r"\n\s*\n|\n(?=- )", self.body)
        return [
            _normalize(sentence)
            for block in blocks
            for sentence in _SENTENCE_END.split(block.strip().removeprefix("- "))
        ]


@cache
def load_policies() -> dict[str, Policy]:
    """Every document in `policies/`, by id (the file name)."""
    policies = {}
    for path in sorted(POLICIES_DIR.glob("*.md")):
        heading, _, body = path.read_text(encoding="utf-8").partition("\n")
        if not heading.startswith("# ") or not body.strip():
            raise ValueError(f"{path.name} must start with a '# Title' line, then text")
        policies[path.stem] = Policy(path.stem, heading[2:].strip(), body.strip())
    if not policies:
        raise ValueError(f"no policy documents in {POLICIES_DIR}")
    return policies


@cache
def policy_prompt() -> str:
    """The policy part of the system prompt: the same on every call, so it can be cached."""
    documents = "\n\n".join(
        f'<policy id="{policy.id}" title="{policy.title}">\n{policy.body}\n</policy>'
        for policy in load_policies().values()
    )
    return f"{_CITING}\n\n{documents}"


def check_citations(citations: Iterable[Citation]) -> list[str]:
    """What is wrong with the citations, in words the model can act on. Empty when all hold.

    A quote must be whole sentences. A fragment could drop the "not" or the "unless" that
    changes the rule and still match the text word for word.

    This proves that the store wrote the sentence, not that it supports the answer.
    """
    policies = load_policies()
    problems = []
    for citation in citations:
        policy = policies.get(citation.policy_id)
        if policy is None:
            problems.append(f"there is no policy {citation.policy_id!r}")
        elif not _is_whole_sentences(_normalize(citation.quote), policy.sentences):
            problems.append(
                f"the quote {citation.quote!r} is not one or more whole sentences "
                f"of policy {policy.id!r}, word for word"
            )
    return problems


def _is_whole_sentences(quote: str, sentences: list[str]) -> bool:
    for start in range(len(sentences)):
        run = ""
        for sentence in sentences[start:]:
            run = f"{run} {sentence}".strip()
            # A missing final period changes nothing.
            if quote and quote in (run, run.removesuffix(".")):
                return True
            if len(run) > len(quote):
                break
    return False


def _normalize(text: str) -> str:
    """Ignore line breaks, list markers and curly quotes, which carry no meaning."""
    text = re.sub(r"(?m)^\s*- ", "", text.translate(_TYPOGRAPHY))
    return " ".join(text.split())
