"""The tools the assistant can call. All of them only read the store; the one that acts,
`handoff_to_human`, leaves a note for the team."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from llm_core import strict_json_schema
from shop_core import (
    Order,
    OrderNotFoundError,
    OrderReader,
    Product,
    ProductNotFoundError,
    ShopClient,
    ShopError,
)

MAX_RESULTS = 5
# Order numbers are easy to guess, so a chat gets only a few wrong tries.
MAX_FAILED_LOOKUPS = 3

NO_MATCH = (
    "No order matches this number and email together. Do not say which of the two is wrong. "
    "Ask the customer to check both."
)
LOOKUPS_BLOCKED = "Too many failed lookups. Order lookup is off for this chat; offer a handoff."


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FindOrder(_Input):
    """Look up one order: items, payment, shipments, refunds. Needs the order number and the
    email used for the order, both given by the customer in this chat. Never guess either."""

    order_number: str = Field(description='The order number, such as "#1234".')
    email: str = Field(description="The email address the customer gave.")


class SearchProducts(_Input):
    """Search the store's products by words such as type, material, color or name. Returns up
    to 5 with prices and stock."""

    query: str = Field(description='A few English words, such as "oak dining table".')
    max_price_usd: float | None = Field(description="Only products up to this price, or null.")


class GetProduct(_Input):
    """Get everything the store knows about one product: price and stock of each option,
    measurements, material, care, assembly and warranty. Use it before stating a detail."""

    handle: str = Field(description="The product's handle, from search_products or find_order.")


class HandoffToHuman(_Input):
    """Pass the conversation to the store's team. Use it for anything you cannot do yourself.
    Nothing reaches the team unless you call this."""

    reason: Literal[
        "change_or_cancel_order",
        "return_or_refund",
        "damaged_or_missing",
        "delivery_problem",
        "business_quote",
        "privacy_request",
        "unanswered_question",
        "other",
    ]
    summary: str = Field(description="What the customer wants and the facts so far, in English.")
    contact_email: str = Field(description="Where the team should reply. Ask for it first.")
    order_number: str | None = Field(description="The order this is about, or null.")


class Handoff(HandoffToHuman):
    """A request waiting for the team."""

    id: str
    created_at: datetime
    order_verified: bool = Field(description="The customer proved the order is theirs.")


class ToolError(Exception):
    """A tool could not do what was asked; the message is written for the model."""


_TOOLS: dict[str, type[_Input]] = {
    "find_order": FindOrder,
    "search_products": SearchProducts,
    "get_product": GetProduct,
    "handoff_to_human": HandoffToHuman,
}


def tool_definitions() -> list[dict[str, Any]]:
    """The `tools` parameter. Always the same, so the prompt cache holds."""
    definitions = []
    for name, model in _TOOLS.items():
        schema = strict_json_schema(model)
        description = " ".join(schema.pop("description").split())
        definitions.append(
            {"name": name, "description": description, "input_schema": schema, "strict": True}
        )
    return definitions


class Toolbox:
    """Runs the tools for one chat and remembers what that chat is allowed to see."""

    def __init__(
        self,
        shop: ShopClient,
        orders: OrderReader,
        *,
        now: Callable[[], datetime],
        on_handoff: Callable[[Handoff], None] | None = None,
    ) -> None:
        self._shop = shop
        self._orders = orders
        self._now = now
        self._on_handoff = on_handoff
        self.handoffs: list[Handoff] = []
        self.verified_orders: set[str] = set()
        self.failed_lookups = 0

    def run(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Run one tool. Returns (result for the model, whether it is an error)."""
        if name not in _TOOLS:
            return f"There is no tool {name!r}.", True
        try:
            request = _TOOLS[name].model_validate(arguments)
            result = getattr(self, f"_{name}")(request)
        except ValidationError as exc:
            errors = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            return f"Invalid arguments: {errors}", True
        except ToolError as exc:
            return str(exc), True
        except ShopError:
            return "The store did not answer. Do not guess; offer a handoff.", True
        return json.dumps(result, ensure_ascii=False, default=str), False

    # --- Tools ---

    def _find_order(self, request: FindOrder) -> dict[str, Any]:
        if self.failed_lookups >= MAX_FAILED_LOOKUPS:
            raise ToolError(LOOKUPS_BLOCKED)
        number = _order_number(request.order_number)
        try:
            order = self._orders.get_order(number)
        except OrderNotFoundError:
            order = None
        # One answer for all cases: a different one would confirm that the order exists. An order
        # can lack an email in a real store, and then nobody can prove that it is theirs.
        email = request.email.strip().casefold()
        if order is None or not email or order.email.casefold() != email:
            self.failed_lookups += 1
            raise ToolError(NO_MATCH)
        self.verified_orders.add(number)
        return describe_order(order, self._now().date(), self._handles())

    def _search_products(self, request: SearchProducts) -> dict[str, Any]:
        words = _words(request.query)
        products = [p for p in self._shop.list_products() if p.status == "active"]
        scored = []
        for product in products:
            cheapest = min(variant.price_usd for variant in product.variants)
            score = _score(product, words)
            if score and (request.max_price_usd is None or cheapest <= request.max_price_usd):
                scored.append((score, product))
        scored.sort(key=lambda pair: -pair[0])  # stable: catalog order breaks ties
        result: dict[str, Any] = {
            "matches": len(scored),
            "products": [_summary(product) for _, product in scored[:MAX_RESULTS]],
        }
        if not scored:
            result["product_types_we_sell"] = sorted({p.product_type for p in products})
        return result

    def _get_product(self, request: GetProduct) -> dict[str, Any]:
        try:
            product = self._shop.get_product_by_handle(request.handle.strip())
        except ProductNotFoundError:
            product = None
        if product is None or product.status != "active":
            raise ToolError("We sell no product with this handle. Use search_products.")
        # The supplier notes and the old description are left out: they are often wrong.
        return _summary(product) | {"facts": product.attributes}

    def _handoff_to_human(self, request: HandoffToHuman) -> dict[str, Any]:
        email = request.contact_email.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ToolError("contact_email is not an email address. Ask the customer for one.")
        number = _order_number(request.order_number) if request.order_number else None
        handoff = Handoff(
            **request.model_dump() | {"contact_email": email, "order_number": number},
            id=f"H{len(self.handoffs) + 1}",
            created_at=self._now(),
            order_verified=number in self.verified_orders,
        )
        self.handoffs.append(handoff)
        if self._on_handoff:
            self._on_handoff(handoff)
        return {"status": "passed to the team", "reply_goes_to": email}

    def _handles(self) -> dict[str, str]:
        return {v.sku: p.handle for p in self._shop.list_products() for v in p.variants}


def describe_order(order: Order, today: date, handles: dict[str, str]) -> dict[str, Any]:
    """What the assistant may know about a verified order.

    Days are counted here because models are unreliable at date arithmetic. The street, phone
    and customer id are left out: no answer needs them.
    """
    titles = {line.sku: _line_title(line.title, line.variant_title) for line in order.lines}
    waiting = {line.sku: line.quantity for line in order.lines}
    shipments = []
    for shipment in order.shipments:
        for item in shipment.items:
            waiting[item.sku] -= item.quantity
        delivered = shipment.delivered_at.date() if shipment.delivered_at else None
        due = shipment.estimated_delivery_at
        estimated = due.date() if due else None
        entry: dict[str, Any] = {
            "items": [f"{item.quantity} x {titles[item.sku]}" for item in shipment.items],
            "status": shipment.status,
            "carrier": shipment.carrier,
            "tracking_number": shipment.tracking_number,
            "shipped_on": shipment.shipped_at.date(),
        }
        if delivered:
            entry |= {"delivered_on": delivered, "days_since_delivery": (today - delivered).days}
        else:
            entry |= {
                "estimated_delivery": estimated,
                "business_days_late": business_days(estimated, today) if estimated else None,
            }
        shipments.append(entry)
    not_shipped = [f"{n} x {titles[sku]}" for sku, n in waiting.items() if n > 0]
    return {
        "order_number": order.number,
        "today": today,
        "placed_on": order.created_at.date(),
        "business_days_since_placed": business_days(order.created_at.date(), today),
        "payment": order.financial_status,
        "cancelled": {"on": order.cancelled_at.date(), "reason": order.cancel_reason}
        if order.cancelled_at
        else None,
        "items": [
            {
                "title": titles[line.sku],
                "handle": handles.get(line.sku),
                "quantity": line.quantity,
                "unit_price_usd": line.unit_price_usd,
            }
            for line in order.lines
        ],
        "discount_usd": order.discount_usd,
        "shipping_usd": order.shipping_usd,
        "tax_usd": order.tax_usd,
        "total_usd": order.total_usd,
        "shipments": shipments,
        "not_shipped_yet": [] if order.cancelled_at else not_shipped,
        "refunds": [
            {"on": r.created_at.date(), "amount_usd": r.amount_usd, "reason": r.reason}
            for r in order.refunds
        ],
        "ships_to": f"{order.shipping_address.city}, {order.shipping_address.state}",
        "note_typed_by_buyer": order.note or None,
    }


def business_days(start: date, end: date) -> int:
    """Mondays to Fridays after `start`, up to and including `end`. Holidays are not known."""
    days = (start + timedelta(days=n) for n in range(1, (end - start).days + 1))
    return sum(day.weekday() < 5 for day in days)


def _order_number(text: str) -> str:
    """ "3028", "#3028" and "order 3028" all mean "#3028"."""
    digits = re.sub(r"\D", "", text)
    if not digits:
        raise ToolError("order_number has no digits. Order numbers look like #1234.")
    return f"#{digits}"


def _line_title(title: str, variant: str) -> str:
    return title if variant == "Default" else f"{title} ({variant})"


def _summary(product: Product) -> dict[str, Any]:
    return {
        "handle": product.handle,
        "title": product.title,
        "type": product.product_type,
        "options": [
            {
                "name": None if variant.title == "Default" else variant.title,
                "price_usd": variant.price_usd,
                "in_stock": variant.inventory,
            }
            for variant in product.variants
        ],
    }


def _score(product: Product, words: set[str]) -> int:
    facts = [
        str(value)
        for key, value in product.attributes.items()
        if key in {"color", "finish"} or key.endswith("material")
    ]
    if product.attributes.get("outdoor_use"):
        facts.append("outdoor")
    fields = (
        (3, f"{product.title} {product.product_type}"),
        (2, " ".join(product.tags)),
        (1, " ".join([*facts, *(variant.title for variant in product.variants)])),
    )
    return sum(weight * len(words & _words(text)) for weight, text in fields)


def _words(text: str) -> set[str]:
    """Lowercase words, with a plural "s" removed so "lamps" finds a lamp."""
    return {
        word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word
        for word in re.findall(r"[a-z0-9]+", text.lower())
    }
