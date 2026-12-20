"""The record handed to every sink and notifier after a message is triaged."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import AwareDatetime, BaseModel, Field

from .schemas import InboundMessage
from .triage import TriageOutcome


class TriageRecord(BaseModel):
    message: InboundMessage
    outcome: TriageOutcome
    processed_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def contact_name(self) -> str | None:
        return self.outcome.result.fields.contact_name or self.message.sender_name
