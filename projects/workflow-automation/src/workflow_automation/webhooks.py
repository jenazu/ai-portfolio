"""Webhook payloads for emails and web forms, and how they become an `InboundMessage`.

The shapes are deliberately generic: an email parser (Mailgun, Postmark, an n8n IMAP node)
or a form tool (Typeform, Tally, a site's own form) maps its fields onto them.

Every message needs a stable id so that webhook retries are not processed twice. It is,
in order: the payload's own id, the `Idempotency-Key` header, or a hash of the content.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .schemas import InboundMessage, Source

_NOT_ID = re.compile(r"[^a-z0-9]+")
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class EmailWebhook(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message_id: str | None = Field(None, max_length=200, description="Provider's message id.")
    received_at: AwareDatetime | None = None
    from_name: str | None = Field(None, max_length=200)
    from_email: str = Field(pattern=EMAIL_PATTERN, max_length=320)
    subject: str | None = Field(None, max_length=500)
    text: str = Field(min_length=1, max_length=20_000, description="Plain-text body.")


class FormWebhook(BaseModel):
    model_config = ConfigDict(extra="ignore")

    submission_id: str | None = Field(None, max_length=200)
    submitted_at: AwareDatetime | None = None
    name: str | None = Field(None, max_length=200)
    email: str = Field(pattern=EMAIL_PATTERN, max_length=320)
    subject: str | None = Field(None, max_length=500)
    message: str = Field(min_length=1, max_length=20_000)
    fields: dict[str, str] = Field(default_factory=dict, max_length=50)


def normalize_id(raw: str) -> str | None:
    """Lowercase, and turn anything outside [a-z0-9] into single dashes."""
    slug = _NOT_ID.sub("-", raw.lower()).strip("-")
    return slug[:120] or None


def content_id(prefix: str, *parts: object) -> str:
    digest = hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()
    return f"{prefix}-{digest[:16]}"


def _pick_id(prefix: str, own: str | None, header: str | None, *content: object) -> str:
    for candidate in (own, header):
        if candidate and (slug := normalize_id(candidate)):
            return slug
    return content_id(prefix, *content)


def email_to_message(payload: EmailWebhook, idempotency_key: str | None = None) -> InboundMessage:
    sender = payload.from_email.lower()
    return InboundMessage(
        id=_pick_id(
            "em", payload.message_id, idempotency_key, sender, payload.subject, payload.text
        ),
        source=Source.EMAIL,
        received_at=payload.received_at or datetime.now(UTC),
        sender_name=payload.from_name,
        sender_email=payload.from_email,
        subject=payload.subject,
        body=payload.text,
    )


def form_to_message(payload: FormWebhook, idempotency_key: str | None = None) -> InboundMessage:
    sender = payload.email.lower()
    return InboundMessage(
        id=_pick_id(
            "wf",
            payload.submission_id,
            idempotency_key,
            sender,
            payload.subject,
            payload.message,
            payload.fields,
        ),
        source=Source.WEB_FORM,
        received_at=payload.submitted_at or datetime.now(UTC),
        sender_name=payload.name,
        sender_email=payload.email,
        subject=payload.subject,
        body=payload.message,
        form_fields=payload.fields,
    )


def message_to_payload(message: InboundMessage) -> tuple[str, dict]:
    """The webhook path and JSON body that reproduce a message (used by the demo)."""
    if message.source is Source.EMAIL:
        body = EmailWebhook(
            message_id=message.id,
            received_at=message.received_at,
            from_name=message.sender_name,
            from_email=message.sender_email,
            subject=message.subject,
            text=message.body,
        )
        return "/webhooks/email", body.model_dump(mode="json", exclude_none=True)
    body = FormWebhook(
        submission_id=message.id,
        submitted_at=message.received_at,
        name=message.sender_name,
        email=message.sender_email,
        subject=message.subject,
        message=message.body,
        fields=message.form_fields,
    )
    return "/webhooks/form", body.model_dump(mode="json", exclude_none=True)
