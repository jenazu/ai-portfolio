"""HTTP API: create, list, approve and reject proposals, and the Shopify webhook.

Run it with `uv run python -m product_content serve` (add `--dry-run` for no API key).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from llm_core import BudgetExceededError, LLMError
from shop_core import ProductNotFoundError, ShopError

from . import __version__
from .generate import GenerationError
from .schemas import ProposalState
from .service import ProposalConflictError, ProposalNotFoundError, ProposalService
from .store import Proposal

WEBHOOK_PATH = "/webhooks/shopify/products-create"
WEBHOOK_TOPIC = "products/create"

# The first match wins, so a subclass comes before its base.
_STATUS: list[tuple[type[Exception], int]] = [
    (ProposalNotFoundError, 404),
    (ProductNotFoundError, 404),
    (ProposalConflictError, 409),
    (BudgetExceededError, 503),
    (ShopError, 502),
    (LLMError, 502),
    (GenerationError, 502),
]


class ProposalSummary(BaseModel):
    id: int
    state: ProposalState
    handle: str
    title: str
    issues: int
    questions: int
    missing: list[str]
    cost_usd: float
    created_at: datetime

    @classmethod
    def of(cls, proposal: Proposal) -> ProposalSummary:
        result = proposal.result
        return cls(
            id=proposal.id,
            state=proposal.state,
            handle=proposal.product.handle,
            title=proposal.product.title,
            issues=len(result.issues),
            questions=len(result.content.questions) if result.content else 0,
            missing=result.missing,
            cost_usd=result.cost_usd,
            created_at=proposal.created_at,
        )


class ProductRow(BaseModel):
    """One product of the store and its newest proposal."""

    id: str
    handle: str
    title: str
    product_type: str
    proposal: ProposalSummary | None


class Approval(BaseModel):
    accept_issues: bool = False


class Rejection(BaseModel):
    reason: str | None = None


def create_app(
    service: ProposalService,
    *,
    api_key: str | None = None,
    webhook_secret: str | None = None,
    shop_domain: str | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Finish what a stop or crash left behind. Read the list before new webhooks arrive.
        service.store.release_interrupted()
        if waiting := service.store.pending_deliveries():
            threading.Thread(target=service.resume, args=(waiting,), daemon=True).start()
        yield

    app = FastAPI(
        title="Product content proposals",
        version=__version__,
        description="AI-written product content that a person approves before it goes live.",
        lifespan=lifespan,
    )

    def on_error(request: Request, exc: Exception) -> JSONResponse:
        status = next(code for kind, code in _STATUS if isinstance(exc, kind))
        return JSONResponse({"detail": str(exc)}, status_code=status)

    for kind, _ in _STATUS:
        app.add_exception_handler(kind, on_error)

    def check_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
        if api_key is None:
            return
        if not hmac.compare_digest((x_api_key or "").encode(), api_key.encode()):
            raise HTTPException(401, "Missing or wrong X-API-Key header")

    async def signed_payload(
        request: Request, x_shopify_hmac_sha256: Annotated[str, Header()] = ""
    ) -> dict[str, Any]:
        """The webhook body, once its signature proves that Shopify sent it."""
        if not webhook_secret:
            raise HTTPException(500, "SHOPIFY_CLIENT_SECRET is not set")
        body = await request.body()
        if not verify_signature(body, x_shopify_hmac_sha256, webhook_secret):
            raise HTTPException(401, "Wrong webhook signature")
        try:
            payload = json.loads(body)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            raise HTTPException(401, "The webhook body is not a JSON object")
        return payload

    @app.get("/health")
    def health() -> dict[str, Any]:
        tracker = service.llm.tracker
        return {
            "status": "ok",
            "llm_calls": tracker.calls if tracker else None,
            "spent_usd": round(tracker.cost_usd, 6) if tracker else None,
            "budget_usd": tracker.budget_usd if tracker else None,
        }

    @app.get("/products", dependencies=[Depends(check_key)])
    def list_products() -> list[ProductRow]:
        newest: dict[str, ProposalSummary] = {}
        for proposal in service.store.proposals():  # newest first
            newest.setdefault(proposal.product.id, ProposalSummary.of(proposal))
        return [
            ProductRow(
                id=product.id,
                handle=product.handle,
                title=product.title,
                product_type=product.product_type,
                proposal=newest.get(product.id),
            )
            for product in service.shop.list_products()
        ]

    @app.post("/products/{handle}/proposals", status_code=201, dependencies=[Depends(check_key)])
    def create_proposal(handle: str) -> Proposal:
        """Write content for one product. Takes as long as the model does, about 15 seconds."""
        return service.propose(handle)

    @app.get("/proposals", dependencies=[Depends(check_key)])
    def list_proposals(state: ProposalState | None = None) -> list[ProposalSummary]:
        return [ProposalSummary.of(proposal) for proposal in service.store.proposals(state)]

    @app.get("/proposals/{proposal_id}", dependencies=[Depends(check_key)])
    def get_proposal(proposal_id: int) -> Proposal:
        """`product` is the content before, `update` is exactly what approval writes."""
        return service.get(proposal_id)

    @app.post("/proposals/{proposal_id}/approve", dependencies=[Depends(check_key)])
    def approve(proposal_id: int, body: Approval) -> Proposal:
        """Write the proposal to the store. 409 if the product changed since it was written."""
        return service.approve(proposal_id, accept_issues=body.accept_issues)

    @app.post("/proposals/{proposal_id}/reject", dependencies=[Depends(check_key)])
    def reject(proposal_id: int, body: Rejection) -> Proposal:
        return service.reject(proposal_id, body.reason)

    @app.post(WEBHOOK_PATH)
    def product_created(
        tasks: BackgroundTasks,
        x_shopify_topic: Annotated[str, Header()],
        x_shopify_webhook_id: Annotated[str, Header(min_length=1)],
        x_shopify_shop_domain: Annotated[str, Header()] = "",
        # Not Annotated: string annotations cannot refer to a function defined in here.
        payload: dict[str, Any] = Depends(signed_payload),  # noqa: B008
    ) -> dict[str, str]:
        """Shopify allows five seconds, less than the model needs: accept now, write later."""
        if x_shopify_topic != WEBHOOK_TOPIC:
            raise HTTPException(400, f"This address only takes {WEBHOOK_TOPIC}")
        if shop_domain and x_shopify_shop_domain.lower() != shop_domain:
            raise HTTPException(401, "The webhook is from another store")
        product_id = payload.get("admin_graphql_api_id")
        if not isinstance(product_id, str):
            raise HTTPException(422, "admin_graphql_api_id is missing")
        if not service.store.add_delivery(x_shopify_webhook_id, product_id):
            return {"status": "duplicate"}
        tasks.add_task(service.handle_delivery, x_shopify_webhook_id, product_id)
        return {"status": "accepted"}

    return app


def sign(body: bytes, secret: str) -> str:
    """Shopify's signature: base64 of the HMAC-SHA256 of the raw body."""
    return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


def verify_signature(body: bytes, signature: str, secret: str) -> bool:
    return hmac.compare_digest(sign(body, secret).encode(), signature.encode())
