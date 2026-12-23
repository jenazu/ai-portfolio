"""Post each handoff to a webhook, for example the n8n workflow that alerts the team."""

from __future__ import annotations

import logging

import httpx

from .store import QueuedHandoff

logger = logging.getLogger(__name__)


class HandoffWebhook:
    def __init__(self, url: str, secret: str = "", *, http: httpx.Client | None = None) -> None:
        self._url = url
        self._headers = {"X-Webhook-Secret": secret} if secret else {}
        self._http = http or httpx.Client(timeout=15)

    def send(self, handoff: QueuedHandoff) -> None:
        """A failure is logged, never raised: the request is already in the queue."""
        body = {"id": handoff.id, "chat_id": handoff.chat_id}
        body |= handoff.request.model_dump(mode="json", exclude={"id"})
        try:
            resp = self._http.post(self._url, json=body, headers=self._headers)
        except httpx.HTTPError as exc:
            logger.error("handoff %d not announced: %s", handoff.id, type(exc).__name__)
            return
        if not resp.is_success:
            logger.error("handoff %d not announced: HTTP %d", handoff.id, resp.status_code)
