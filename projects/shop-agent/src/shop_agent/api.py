"""HTTP API: the chat for the widget, and the handoff queue, chat log and stock for the team.

Run it with `uv run python -m shop_agent serve` (add `--dry-run` for no API key).
"""

from __future__ import annotations

import hmac
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from llm_core import BudgetExceededError
from shop_core import ShopError

from . import __version__
from .config import PROJECT_DIR
from .notify import HandoffWebhook
from .policies import load_policies
from .service import ChatBusyError, ChatService, TooManyChatsError, UnknownChatError
from .store import ChatSummary, HandoffState, LoggedTurn, QueuedHandoff

WIDGET_PATH = PROJECT_DIR / "widget" / "dist" / "widget.js"
DEMO_PATH = PROJECT_DIR / "widget" / "demo.html"

_ERRORS: list[tuple[type[Exception], int, str | None]] = [
    (UnknownChatError, 404, None),
    (ChatBusyError, 409, None),
    (TooManyChatsError, 429, None),
    # The text of these two names amounts and systems that are no business of a visitor.
    (BudgetExceededError, 503, "The assistant is not available right now."),
    (ShopError, 502, "The store did not answer."),
]


class ChatRequest(BaseModel):
    session: str | None = Field(default=None, description="From the last answer; null at first.")
    message: str = Field(min_length=1, max_length=4_000)


class Source(BaseModel):
    title: str
    quote: str


class ChatReply(BaseModel):
    session: str
    reply: str
    sources: list[Source]
    handed_off: bool = Field(description="This message put a request in the team's queue.")
    ended: bool = Field(description="The chat has reached its limit; start a new one.")


class LowStock(BaseModel):
    handle: str
    title: str
    option: str | None
    sku: str
    in_stock: int


def create_app(
    service: ChatService,
    *,
    api_key: str | None = None,
    origins: Sequence[str] = (),
    webhook: HandoffWebhook | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Store assistant",
        version=__version__,
        description="A support assistant for a Shopify store. It reads; people act.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(origins),
        allow_methods=["POST"],
        allow_headers=["Content-Type"],
    )

    def handler(status: int, detail: str | None) -> Any:
        return lambda request, exc: JSONResponse({"detail": detail or str(exc)}, status)

    for kind, status, detail in _ERRORS:
        app.add_exception_handler(kind, handler(status, detail))

    def check_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
        if api_key is None:
            return
        if not hmac.compare_digest((x_api_key or "").encode(), api_key.encode()):
            raise HTTPException(401, "Missing or wrong X-API-Key header")

    team = [Depends(check_key)]

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # --- For the storefront ---

    @app.post("/chat")
    def chat(body: ChatRequest, request: Request, tasks: BackgroundTasks) -> ChatReply:
        """Send one customer message. Takes as long as the model does, about 4 seconds."""
        address = request.client.host if request.client else "unknown"
        outcome = service.send(body.session, body.message, address=address)
        if webhook:
            for handoff in outcome.handoffs:
                tasks.add_task(webhook.send, handoff)
        policies = load_policies()
        return ChatReply(
            session=outcome.session,
            reply=outcome.turn.reply,
            sources=[
                Source(title=policies[citation.policy_id].title, quote=citation.quote)
                for citation in outcome.turn.citations
            ],
            handed_off=bool(outcome.handoffs),
            ended=outcome.ended,
        )

    @app.get("/widget.js", include_in_schema=False)
    def widget() -> FileResponse:
        if not WIDGET_PATH.is_file():
            raise HTTPException(404, "The widget is not built: run `npm run build` in widget/")
        return FileResponse(WIDGET_PATH, media_type="text/javascript")

    @app.get("/", include_in_schema=False)
    def demo() -> FileResponse:
        return FileResponse(DEMO_PATH, media_type="text/html")

    # --- For the team ---

    @app.get("/handoffs", dependencies=team)
    def list_handoffs(state: HandoffState | None = None) -> list[QueuedHandoff]:
        return service.store.handoffs(state)

    @app.post("/handoffs/{handoff_id}/done", dependencies=team)
    def finish_handoff(handoff_id: int) -> QueuedHandoff:
        handoff = service.store.finish_handoff(handoff_id)
        if handoff is None:
            raise HTTPException(404, f"No handoff {handoff_id}")
        return handoff

    @app.get("/chats", dependencies=team)
    def list_chats(limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[ChatSummary]:
        return service.store.chats(limit)

    @app.get("/chats/{chat_id}", dependencies=team)
    def get_chat(chat_id: str) -> list[LoggedTurn]:
        turns = service.store.turns(chat_id)
        if not turns:
            raise HTTPException(404, f"No chat {chat_id}")
        return turns

    @app.get("/low-stock", dependencies=team)
    def low_stock(below: Annotated[int, Query(ge=1)] = 5) -> list[LowStock]:
        """Options on sale with fewer items than `below`, lowest first."""
        rows = [
            LowStock(
                handle=product.handle,
                title=product.title,
                option=None if variant.title == "Default" else variant.title,
                sku=variant.sku,
                in_stock=variant.inventory,
            )
            for product in service.shop.list_products()
            if product.status == "active"
            for variant in product.variants
            if variant.inventory < below
        ]
        return sorted(rows, key=lambda row: row.in_stock)

    @app.get("/usage", dependencies=team)
    def usage() -> dict[str, Any]:
        tracker = service.llm.tracker
        return {
            "llm_calls": tracker.calls if tracker else None,
            "spent_usd": round(tracker.cost_usd, 6) if tracker else None,
            "budget_usd": tracker.budget_usd if tracker else None,
        }

    return app
