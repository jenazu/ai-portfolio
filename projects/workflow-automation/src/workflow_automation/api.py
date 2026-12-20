"""HTTP API: webhooks that run the triage pipeline, plus read-only views of the CRM.

Run it with `uv run python -m workflow_automation serve` (add `--dry-run` for no API key).
"""

from __future__ import annotations

import hmac
import logging
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from llm_core import BudgetExceededError, LLMError

from . import __version__
from .pipeline import Pipeline, ProcessResult
from .schemas import Category, InboundMessage, Priority
from .triage import TriageError
from .webhooks import EmailWebhook, FormWebhook, email_to_message, form_to_message

logger = logging.getLogger(__name__)


class WebhookResponse(BaseModel):
    message_id: str
    status: str = Field(description="processed, or duplicate when this id was seen before.")
    category: Category | None = None
    priority: Priority | None = None
    needs_reply: bool | None = None
    summary: str | None = None
    delivered: list[str] = Field(default_factory=list)
    failed: dict[str, str] = Field(default_factory=dict)
    cost_usd: float = 0.0

    @classmethod
    def from_result(cls, result: ProcessResult) -> WebhookResponse:
        out = cls(
            message_id=result.message_id,
            status=result.status,
            delivered=result.delivered,
            failed=result.failed,
        )
        if result.record is not None:
            r = result.record.outcome.result
            out.category, out.priority = r.category, r.priority
            out.needs_reply, out.summary = r.needs_reply, r.summary
            out.cost_usd = round(result.record.outcome.cost_usd, 7)
        return out


def create_app(pipeline: Pipeline, *, webhook_secret: str | None = None) -> FastAPI:
    app = FastAPI(
        title="Workflow automation: inbound triage",
        version=__version__,
        description="Classify, summarize and extract emails and web forms, then route them.",
    )
    app.state.pipeline = pipeline

    def check_secret(x_webhook_secret: Annotated[str | None, Header()] = None) -> None:
        if webhook_secret is None:
            return
        given = (x_webhook_secret or "").encode()
        if not hmac.compare_digest(given, webhook_secret.encode()):
            raise HTTPException(401, "Missing or wrong X-Webhook-Secret header")

    def run(message: InboundMessage) -> WebhookResponse:
        try:
            result = pipeline.process(message)
        except BudgetExceededError as exc:
            raise HTTPException(503, f"LLM budget used up: {exc}") from exc
        except (LLMError, TriageError) as exc:
            logger.error("message=%s triage failed: %s", message.id, exc)
            raise HTTPException(502, f"Triage failed: {exc}") from exc
        return WebhookResponse.from_result(result)

    @app.get("/health")
    def health() -> dict[str, Any]:
        tracker = pipeline.llm.tracker
        return {
            "status": "ok",
            "outputs": [pipeline.crm.name, *(s.name for s in pipeline.sinks)]
            + [n.name for n in pipeline.notifiers],
            "llm_calls": tracker.calls if tracker else None,
            "spent_usd": round(tracker.cost_usd, 6) if tracker else None,
            "budget_usd": tracker.budget_usd if tracker else None,
        }

    @app.post("/webhooks/email", dependencies=[Depends(check_secret)])
    def email_webhook(
        payload: EmailWebhook,
        idempotency_key: Annotated[str | None, Header()] = None,
    ) -> WebhookResponse:
        return run(email_to_message(payload, idempotency_key))

    @app.post("/webhooks/form", dependencies=[Depends(check_secret)])
    def form_webhook(
        payload: FormWebhook,
        idempotency_key: Annotated[str | None, Header()] = None,
    ) -> WebhookResponse:
        return run(form_to_message(payload, idempotency_key))

    @app.get("/tickets", dependencies=[Depends(check_secret)])
    def tickets(priority: Priority | None = None) -> list[dict[str, Any]]:
        rows = pipeline.crm.tickets()
        if priority is not None:
            rows = [t for t in rows if t["priority"] == priority.value]
        return rows

    return app
