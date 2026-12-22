"""Check generated copy against the product data, with plain code and no LLM.

Two layers. Each entry in `claims` must be quoted from the copy and agree with the attribute
it names. The model can also forget to list a claim, so the whole copy is scanned for numbers,
materials and selling points that the data does not support.

The scan works from word lists: it catches the usual mistakes, not every possible false
sentence. A person still approves the copy.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from html.parser import HTMLParser
from typing import Any

from shop_core import Product

from .config import STORE_NAME
from .prompts import product_facts
from .schemas import Claim, Issue, ProductContent

MAX_SEO_TITLE = 60
MAX_META_DESCRIPTION = 155
MAX_IMAGE_ALT = 125
MAX_TAGS = 8
ALLOWED_TAGS = {"p", "ul", "li", "strong"}

# Never allowed. Keep in step with "Words we avoid" in brand-voice.md.
BANNED = (
    "perfect", "stunning", "luxurious", "luxury", "premium", "must-have", "elevate", "timeless",
    "best", "ultimate", "hurry", "limited time", "sale", "discount", "discounts", "% off",
    "free shipping", "$",
)  # fmt: skip

# Allowed only when the product data uses the same words.
NEEDS_PROOF = (
    # Selling points
    "eco-friendly", "sustainable", "carbon neutral", "non-toxic", "hypoallergenic", "organic",
    "recycled", "award", "award-winning", "certified", "handmade", "handcrafted", "handwoven",
    "hand-tufted", "ergonomic", "doctor", "recommended", "back pain", "health", "healthy",
    "lifetime", "guarantee", "guaranteed", "genuine", "full grain", "soft-close", "waterproof",
    "water-resistant", "stain-resistant", "scratch-resistant", "fade-resistant", "pet-friendly",
    "child-safe", "family-friendly", "machine washable", "outdoor", "warranty", "anti-tip",
    # Materials
    "oak", "pine", "ash", "beech", "walnut", "maple", "teak", "acacia", "alder", "birch",
    "cherry", "mahogany", "bamboo", "rattan", "wicker", "mdf", "plywood", "veneer", "leather",
    "linen", "cotton", "wool", "lambswool", "polyester", "velvet", "silk", "jute", "steel",
    "aluminum", "iron", "brass", "copper", "gold", "chrome", "glass", "ceramic", "marble",
    "granite", "stone", "concrete", "plastic", "foam",
)  # fmt: skip

_NUMBER_WORDS = {
    "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
}  # fmt: skip
_NUMBER = r"(?<![\w.])(\d+(?:\.\d+)?)"
_UNIT_KEYS = {"cm": "_cm", "kg": "_kg", "w": "_w", "watt": "_w", "year": "_years"}
_COUNT_KEYS = {
    "drawer": "drawers", "door": "doors", "shel": "shelves", "hook": "hooks", "seat": "seats",
}  # fmt: skip
_COUNT_NOUN = r"(drawer|door|shel|hook|seat)(?:s|er|f|ves)?\b"
# What a word next to a measurement says about it, as parts of attribute keys.
_MEASURES = {
    "wide": ("width", "diameter"),
    "width": ("width", "diameter"),
    "deep": ("depth",),
    "depth": ("depth",),
    "high": ("height",),
    "tall": ("height",),
    "height": ("height",),
    "long": ("length",),
    "length": ("length",),
    "across": ("diameter", "width"),
    "diameter": ("diameter",),
    "thick": ("thickness",),
    "thickness": ("thickness",),
    "weighs": ("weight",),
    "weight": ("weight",),
    "load": ("load",),
    "holds": ("load",),
}
_NEGATION = re.compile(r"\b(?:no|not|none|never|without|cannot)\b|n't\b")
_STOPWORDS = {
    "a", "an", "and", "at", "by", "for", "from", "in", "is", "it", "its", "of", "on", "or",
    "the", "this", "to", "up", "use", "with", "you", "your",
}  # fmt: skip


def missing_facts(product: Product) -> list[str]:
    """What the store must add before copy is worth writing: a material and a size."""
    attributes = product.attributes
    sized = any(key.endswith("_cm") for key in attributes) or any(
        re.search(r"\d", variant.title) for variant in product.variants
    )
    missing = [] if any(key.endswith("material") for key in attributes) else ["material"]
    return missing if sized else [*missing, "dimensions"]


def check(content: ProductContent, product: Product) -> list[Issue]:
    """Every problem found, in a fixed order. An empty list means the copy passed."""
    facts = product_facts(product)
    html = _Html(content.description_html)
    fields = {
        "seo_title": content.seo_title,
        "meta_description": content.meta_description,
        "description_html": html.text,
        "tags": "\n".join(content.tags),
        "image_alts": "\n".join(content.image_alts),
    }
    issues = [Issue(field="description_html", message=message) for message in html.problems]
    issues += _check_limits(content, html.text)
    for number, claim in enumerate(content.claims, start=1):
        issues += [
            Issue(field="claims", message=f"claim {number} {claim.text!r}: {message}")
            for message in _check_claim(claim, facts, list(fields.values()))
        ]
    for name, text in fields.items():
        messages = dict.fromkeys(_check_copy(text, (product.title, STORE_NAME), facts))
        issues += [Issue(field=name, message=message) for message in messages]
    issues += _check_veneer_tags(content.tags, facts)
    return issues


# --- Form: lengths and HTML ---------------------------------------------------------------


def _check_limits(content: ProductContent, description: str) -> Iterator[Issue]:
    texts = [
        ("seo_title", content.seo_title, MAX_SEO_TITLE),
        ("meta_description", content.meta_description, MAX_META_DESCRIPTION),
        *(("image_alts", alt, MAX_IMAGE_ALT) for alt in content.image_alts),
    ]
    for name, text, limit in texts:
        if len(text) > limit:
            message = f"{text!r} has {len(text)} characters; the limit is {limit}"
            yield Issue(field=name, message=message)
    for name, text, _ in [*texts, ("description_html", description, 0)]:
        if not text.strip():
            yield Issue(field=name, message="is empty")
    if not 1 <= len(content.tags) <= MAX_TAGS:
        yield Issue(field="tags", message=f"has {len(content.tags)} tags; use 1 to {MAX_TAGS}")
    for tag in content.tags:
        if tag != tag.lower() or not tag.strip():
            yield Issue(field="tags", message=f"{tag!r} must be lowercase and not empty")


class _Html(HTMLParser):
    """Collects the visible text, one line per block, and anything outside the allow-list."""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self.problems: list[str] = []
        self._parts: list[str] = []
        self._open: list[str] = []
        self.feed(source)
        self.close()
        if self._open:
            self.problems.append(f"<{self._open[-1]}> is never closed")
        self.text = "\n".join(
            line for raw in "".join(self._parts).split("\n") if (line := " ".join(raw.split()))
        )

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in ALLOWED_TAGS:
            self.problems.append(f"<{tag}> is not allowed; use <p>, <ul>, <li> and <strong>")
        elif attrs:
            self.problems.append(f"<{tag}> must not have attributes")
        self._open.append(tag)
        self._break(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.problems.append(f"<{tag}/> is not allowed; use <p>, <ul>, <li> and <strong>")
        self._break(tag)

    def handle_endtag(self, tag: str) -> None:
        if self._open and self._open[-1] == tag:
            self._open.pop()
        else:
            self.problems.append(f"</{tag}> does not match an open tag")
        self._break(tag)

    def handle_data(self, data: str) -> None:
        self._parts.append(re.sub(r"\s+", " ", data))

    def handle_comment(self, data: str) -> None:
        self.problems.append("comments are not allowed")

    def _break(self, tag: str) -> None:
        if tag != "strong":
            self._parts.append("\n")


# --- Claims -------------------------------------------------------------------------------


def _check_claim(claim: Claim, facts: dict[str, Any], fields: list[str]) -> Iterator[str]:
    quote = _squash(claim.text).rstrip(".")
    before = None
    for field in fields:
        text = _squash(field, keep_lines=True)
        if quote and quote in text:
            before = re.findall(r"[\w'-]+(?= $)", text[: text.index(quote)])
            break
    if before is None:
        yield "these exact words are not in the copy"
    if claim.source not in facts:
        yield f"{claim.source!r} is not a key in facts"
        return
    # The word just before the quote: "assembly required" may be cut out of "no assembly ...".
    phrase = " ".join([*(before or []), quote])
    value = facts[claim.source]
    if not _agrees(phrase, claim.source, value):
        yield f"does not match {claim.source} = {value!r}"


def _agrees(phrase: str, key: str, value: Any) -> bool:
    if isinstance(value, bool):
        return value != bool(_NEGATION.search(phrase))
    if isinstance(value, int | float):
        phrase = re.sub(r"\bone\b", "1", phrase)
        return float(value) in _numbers(phrase)
    words = _words(phrase)
    if key == "care":  # quoted in parts and lightly reworded, so most words must match
        return len(words & _words(value)) >= 0.6 * len(words) > 0
    if key == "options":
        return any(_words(option) <= words for option in value)
    if key == "title":
        return bool(words) and (words <= _words(value) or _words(value) <= words)
    # "tan or black" may be quoted as "black"; "oak veneer over MDF" as "oak veneer".
    # "bonded leather" may not become "leather", so each part must be complete.
    joints = r" or | over | and " if key == "color" else r" or | over "
    return any(_words(part) <= words for part in re.split(joints, value))


# --- The whole copy -----------------------------------------------------------------------


def _check_copy(text: str, names: tuple[str, ...], facts: dict[str, Any]) -> Iterator[str]:
    """Unsupported numbers and words. Product and company names are not statements."""
    copy = _digits(_squash(text, keep_lines=True))
    for name in names:
        copy = copy.replace(_digits(_squash(name)), " ")
    data = _facts_text(facts)

    yield from _check_numbers(copy, facts, data)
    for word in BANNED:
        if _has(copy, word):
            yield f"{word!r} is on the brand's list of words to avoid"
    for word in NEEDS_PROOF:
        if _has(copy, word) and not _has(data, word):
            yield f"{word!r} is not supported by the product data"
    for match in re.finditer(r"\bsolid ([a-z]+)", copy):
        generic = match[1] in {"wood", "hardwood"}
        if not _has(data, "solid" if generic else match[0]):
            yield f"{match[0]!r} is not supported by the product data"
    if _has(data, "bonded leather") and re.search(r"(?<!bonded )\bleather\b", copy):
        yield "say 'bonded leather', not just 'leather'"
    yield from _check_yes_no(copy, facts)

    if "!" in text:
        yield "has an exclamation mark"
    if re.search(r"[\u2600-\u27bf\U0001f000-\U0001faff]", text):
        yield "has an emoji"
    for word in re.findall(r"\b[A-Z]{3,}\b", text):
        if not _has(data, word.casefold()):
            yield f"{word!r} is in capitals"


def _check_veneer_tags(tags: list[str], facts: dict[str, Any]) -> Iterator[Issue]:
    """The tag "oak" oversells oak veneer, unless oak is also a color or a solid part."""
    data = _facts_text(facts)
    colors = _facts_text({"color": facts.get("color", "")}).split(": ")[-1]
    colors = re.split(r" and | or |, ", colors)
    for tag in tags:
        wood = tag.casefold().strip()
        veneer = wood and _has(data, f"{wood} veneer")
        if veneer and wood not in colors and not _has(data, f"solid {wood}"):
            yield Issue(field="tags", message=f"{tag!r} must be '{wood} veneer'")


def _check_numbers(copy: str, facts: dict[str, Any], data: str) -> Iterator[str]:
    numeric = {
        key: float(value)
        for key, value in facts.items()
        if isinstance(value, int | float) and not isinstance(value, bool)
    }
    in_options = _numbers(" ".join(facts.get("options", [])))
    known = _numbers(data)

    for found in re.finditer(_NUMBER, copy):
        if float(found[1]) not in known:
            yield f"the number {found[1]} is not in the product data"
    for code in re.findall(r"\b[a-z]+\d+\b", copy):
        if not _has(data, code):
            yield f"{code!r} is not in the product data"
    if match := re.search(
        _NUMBER + r"[ -]?(inch(?:es)?|ft|feet|lbs?|pounds?|mm|met(?:er|re)s?)\b", copy
    ):
        yield f"{match[0]!r} uses a unit the product data does not"

    def supported(number: str, parts: tuple[str, ...]) -> bool:
        keys = [key for key in numeric if any(part in key for part in parts)]
        return any(numeric[key] == float(number) for key in keys)

    for match in re.finditer(_NUMBER + r"[ -]?(cm|kg|watt|w|year)s?\b", copy):
        keys = [key for key in numeric if key.endswith(_UNIT_KEYS[match[2]])]
        ok = any(numeric[key] == float(match[1]) for key in keys)
        if not ok and not (match[2] == "cm" and float(match[1]) in in_options):
            yield f"{match[0]!r} does not match any attribute in that unit"

    after = _NUMBER + r"[ -]cm[ -](wide|deep|high|tall|long|across|thick)\b"
    before = (
        r"\b(width|depth|height|length|diameter|thickness|weight|weighs|load|holds)"
        r"(?: is| of)?:? (?:up to )?" + _NUMBER
    )
    measures = [(m[1], m[2], m[0]) for m in re.finditer(after, copy)]
    measures += [(m[2], m[1], m[0]) for m in re.finditer(before, copy)]
    for number, word, quote in measures:
        if not supported(number, _MEASURES[word]) and float(number) not in in_options:
            yield f"{quote!r} does not match the product data"

    # "6 drawers", "6 cast iron hooks", "3-seater"; then "drawers: 6", "seats 6".
    copy = re.sub(rf"\bone(?=[ -]{_COUNT_NOUN})", "1", copy)
    gap = r"[ -](?:(?!cm\b|kg\b|w\b|years?\b|and\b)[a-z-]+ ){0,2}?"
    counts = [(m[1], m[2], m[0]) for m in re.finditer(_NUMBER + gap + _COUNT_NOUN, copy)]
    labels = r"\b(drawer|door|shel|hook|seat)(?:s|ves):? " + _NUMBER
    counts += [(m[2], m[1], m[0]) for m in re.finditer(labels, copy)]
    for number, noun, quote in counts:
        if numeric.get(_COUNT_KEYS[noun]) != float(number):
            yield f"{quote!r} does not match the product data"


def _check_yes_no(copy: str, facts: dict[str, Any]) -> Iterator[str]:
    """`bulb_included: false` against "bulb included", wherever the copy says it."""
    for key, value in facts.items():
        name, _, state = key.rpartition("_")
        if not isinstance(value, bool) or state not in {"included", "required"}:
            continue
        subject = name.replace("_", "[ -]")
        pattern = rf"(\bno )?\b{subject}s?(?: is| are)?( not)? {state}\b(: no\b)?"
        for match in re.finditer(pattern, copy):
            if value == bool(match[1] or match[2] or match[3]):
                yield f"{match[0].strip()!r} contradicts {key} = {value}"


# --- Text helpers -------------------------------------------------------------------------


def visible_text(html: str) -> str:
    """What a shopper reads, one line per paragraph or list item."""
    return _Html(html).text


def normalize(text: str) -> str:
    """Lowercase, single spaces, number words as digits."""
    return _digits(_squash(text, keep_lines=True))


def _squash(text: str, *, keep_lines: bool = False) -> str:
    text = text.casefold().replace("\u2019", "'").replace("\u2011", "-")
    return re.sub(r"[^\S\n]+" if keep_lines else r"\s+", " ", text).strip()


def _digits(text: str) -> str:
    """Number words as digits. "one" stays: it is mostly a pronoun."""
    return re.sub(
        rf"\b(?:{'|'.join(_NUMBER_WORDS)})\b", lambda match: _NUMBER_WORDS[match[0]], text
    )


def _numbers(text: str) -> set[float]:
    return {float(number) for number in re.findall(_NUMBER, _digits(text.casefold()))}


def _facts_text(facts: dict[str, Any]) -> str:
    """Attributes as text. The title is left out: "Alder Sideboard" is not made of alder."""
    lines = []
    for key, value in facts.items():
        if key == "title" or value is False:
            continue
        shown = "" if value is True else ", ".join(value) if isinstance(value, list) else value
        lines.append(f"{key.replace('_', ' ')}: {shown}")
    text = _digits("\n".join(lines).casefold())
    return text.replace("lambswool", "lambswool wool")


def _has(text: str, phrase: str) -> bool:
    """Whole-word search that treats "eco friendly" and "eco-friendly" alike."""
    pattern = re.escape(phrase.replace("-", " ")).replace(r"\ ", "[ -]")
    start = r"(?<!\w)" if phrase[0].isalnum() else ""
    end = r"(?!\w)" if phrase[-1].isalnum() else ""
    return re.search(start + pattern + end, text) is not None


def _words(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9.]+", _digits(text.casefold()))
    return {_singular(word.strip(".")) for word in words} - _STOPWORDS - {""}


def _singular(word: str) -> str:
    if word.endswith("ves"):
        return word[:-3] + "f"
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word
