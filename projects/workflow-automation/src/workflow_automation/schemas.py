"""Data contracts for the triage pipeline.

The sample business is Harbor & Pine Interiors, a fictional furniture and office fit-out
studio. Inbound messages arrive by email or through the website contact form; the LLM turns
each one into a `TriageResult` that downstream sinks (CRM, Google Sheets) and notifiers
(Telegram) consume.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Source(StrEnum):
    EMAIL = "email"
    WEB_FORM = "web_form"


class Category(StrEnum):
    SALES_LEAD = "sales_lead"  # a prospect asking about products, quotes or projects
    SUPPORT = "support"  # an existing customer needing help with an order
    BILLING = "billing"  # invoices, payments, refunds, tax documents
    COMPLAINT = "complaint"  # an unhappy customer reporting a failure on our side
    PARTNERSHIP = "partnership"  # suppliers, collaborators, press, affiliates
    RECRUITING = "recruiting"  # job applications and hiring questions
    SPAM = "spam"  # unsolicited marketing, scams, phishing
    OTHER = "other"  # anything else, e.g. a thank-you note


class Priority(StrEnum):
    """How fast the team should act.

    - urgent: harm or escalation today (damage, legal or chargeback threats, safety).
    - high: a paying customer is blocked, money was taken in error, a deadline is under
      two weeks away, or a lead with a budget of USD 10,000 or more.
    - normal: needs a reply within a couple of working days.
    - low: no action needed soon, or none at all (spam, courtesy notes).
    """

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


PRIORITY_ORDER = [Priority.LOW, Priority.NORMAL, Priority.HIGH, Priority.URGENT]


class InboundMessage(BaseModel):
    """One email or web-form submission, as received."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9-]+$", description="Stable id, used for idempotency.")
    source: Source
    received_at: AwareDatetime
    sender_name: str | None = None
    sender_email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    subject: str | None = None
    body: str = Field(min_length=1)
    form_fields: dict[str, str] = Field(
        default_factory=dict, description="Structured fields of a web form, if any."
    )


class ExtractedFields(BaseModel):
    """Key facts pulled from the message. A field is null when the message does not state it."""

    model_config = ConfigDict(extra="forbid")

    contact_name: str | None = None
    company: str | None = None
    phone: str | None = None
    reference_id: str | None = Field(None, description="Order or invoice number, e.g. HP-10482.")
    product: str | None = Field(None, description="Product or service the message is about.")
    amount_usd: float | None = Field(
        None, ge=0, description="Budget, or the amount in dispute; the upper bound of a range."
    )
    deadline: date | None = Field(None, description="Date the sender needs something by.")
    city: str | None = None


class TriageResult(BaseModel):
    """What the LLM returns for one message."""

    model_config = ConfigDict(extra="forbid")

    category: Category
    priority: Priority
    summary: str = Field(max_length=400, description="One or two sentences for the team.")
    needs_reply: bool = Field(description="Whether someone should answer the sender.")
    fields: ExtractedFields = Field(default_factory=ExtractedFields)
    confidence: float = Field(ge=0, le=1, description="The model's confidence in the category.")


class ExpectedTriage(BaseModel):
    """Hand-written labels for a sample, used by the eval command.

    Only the fields set here are checked; the summary is free text and is not labelled.
    """

    model_config = ConfigDict(extra="forbid")

    category: Category
    priority: Priority
    needs_reply: bool
    fields: ExtractedFields = Field(default_factory=ExtractedFields)


class LabeledSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: InboundMessage
    expected: ExpectedTriage
