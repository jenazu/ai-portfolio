"""Triage a message once, store it, and notify: the end-to-end workflow."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

from llm_core import LLMClient

from .crm import SqliteCRM
from .notifiers import ConsoleNotifier, TelegramNotifier
from .records import TriageRecord
from .schemas import InboundMessage
from .settings import AppSettings
from .triage import triage

logger = logging.getLogger(__name__)


class Sink(Protocol):
    name: str

    def write(self, record: TriageRecord) -> bool: ...


class Notifier(Protocol):
    name: str

    def notify(self, record: TriageRecord) -> bool: ...


@dataclass
class ProcessResult:
    message_id: str
    status: str  # "processed" or "duplicate"
    record: TriageRecord | None = None
    delivered: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)


@dataclass
class Pipeline:
    """The CRM is the system of record; other sinks and notifiers are best-effort.

    A message id already in the CRM is skipped without calling the LLM, so replays and
    webhook retries cost nothing and create no duplicates.
    """

    llm: LLMClient
    crm: SqliteCRM
    sinks: list[Sink] = field(default_factory=list)
    notifiers: list[Notifier] = field(default_factory=list)

    def process(self, message: InboundMessage) -> ProcessResult:
        if self.crm.has_message(message.id):
            return ProcessResult(message.id, "duplicate")
        record = TriageRecord(message=message, outcome=triage(message, self.llm))
        if not self.crm.write(record):  # lost a race with a concurrent request
            return ProcessResult(message.id, "duplicate")
        result = ProcessResult(message.id, "processed", record, delivered=[self.crm.name])
        outputs = [(s.name, s.write) for s in self.sinks]
        outputs += [(n.name, n.notify) for n in self.notifiers]
        for name, send in outputs:
            try:
                sent = send(record)
            except Exception as exc:  # a broken integration must not lose the message
                logger.error("output=%s message=%s failed: %s", name, message.id, exc)
                result.failed[name] = str(exc)
            else:
                if sent:
                    result.delivered.append(name)
        return result


def build_pipeline(llm: LLMClient, settings: AppSettings | None = None) -> Pipeline:
    """Wire up the outputs that `.env` enables."""
    settings = settings or AppSettings()
    sinks: list[Sink] = []
    notifiers: list[Notifier] = [ConsoleNotifier(settings.console_min_priority)]
    if settings.sheets_enabled:
        from .sheets import GoogleSheetsSink, ServiceAccountToken

        assert settings.google_service_account_file and settings.google_sheets_spreadsheet_id
        sinks.append(
            GoogleSheetsSink(
                settings.google_sheets_spreadsheet_id,
                worksheet=settings.google_sheets_worksheet,
                token=ServiceAccountToken.from_file(settings.google_service_account_file),
            )
        )
    if settings.telegram_enabled:
        assert settings.telegram_bot_token and settings.telegram_chat_id
        notifiers.append(
            TelegramNotifier(
                settings.telegram_bot_token.get_secret_value(),
                settings.telegram_chat_id,
                min_priority=settings.telegram_min_priority,
            )
        )
    return Pipeline(llm=llm, crm=SqliteCRM(settings.crm_db_path), sinks=sinks, notifiers=notifiers)
