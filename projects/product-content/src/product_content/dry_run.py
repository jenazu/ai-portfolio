"""A fake model that fills a fixed template, to try the commands without an API key."""

from __future__ import annotations

import html
import json
from typing import Any

from llm_core import CostTracker, FakeLLM, Message

from .schemas import Claim, ProductContent


def _show(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    return ", ".join(value) if isinstance(value, list) else str(value)


def template_llm(tracker: CostTracker | None = None) -> FakeLLM:
    def respond(messages: list[Message], system: str | None) -> str:
        request = json.loads(str(messages[0].content))
        facts = dict(request["facts"])
        title, kind = facts.pop("title"), facts["product_type"]
        lines = {key: f"{key.replace('_', ' ')}: {_show(value)}" for key, value in facts.items()}
        items = "".join(f"<li>{html.escape(line)}</li>" for line in lines.values())
        return ProductContent(
            seo_title=title,
            meta_description=f"(dry run) {title}.",
            description_html=f"<p>(dry run) {html.escape(title)}.</p><ul>{items}</ul>",
            tags=[kind.lower()],
            image_alts=[title] * request["image_count"],
            claims=[Claim(text=html.escape(line), source=key) for key, line in lines.items()],
            questions=[],
        ).model_dump_json()

    return FakeLLM(respond, tracker=tracker)
