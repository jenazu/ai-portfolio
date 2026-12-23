"""Load the synthetic orders into a development store, after the products.

`uv run python -m shop_core.seed_orders [--dry-run] [--limit N]`

Dates move forward together, so that `SAMPLE_NOW` becomes the day of the run. An order whose
number the store already has is skipped, so a stopped run can be started again. Shopify lets a
development store create five orders a minute: all 40 take about 9 minutes.

Shopify sends no email: receipts and notices are switched off, and the addresses are invented.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from .errors import OrderNotFoundError, ShopError
from .fixtures import SAMPLE_NOW, load_orders
from .seed import STORE_INFO
from .settings import ShopifySettings
from .shopify import ShopifyClient
from .types import Order, Shipment

SECONDS_PER_ORDER = 12.5
CARD = "manual"  # a payment gateway name that moves no money

VARIANTS = """
query Variants($after: String) {
  productVariants(first: 100, after: $after) {
    nodes { id sku }
    pageInfo { hasNextPage endCursor }
  }
}
"""

CREATE_ORDER = """
mutation CreateOrder($order: OrderCreateOrderInput!, $options: OrderCreateOptionsInput) {
  orderCreate(order: $order, options: $options) {
    order {
      id
      transactions(first: 1) { id }
      fulfillmentOrders(first: 10) {
        nodes { id lineItems(first: 50) { nodes { id sku remainingQuantity } } }
      }
    }
    userErrors { field message }
  }
}
"""

CREATE_FULFILLMENT = """
mutation CreateFulfillment($fulfillment: FulfillmentInput!) {
  fulfillmentCreate(fulfillment: $fulfillment) {
    fulfillment { id }
    userErrors { field message }
  }
}
"""

CREATE_EVENT = """
mutation CreateEvent($event: FulfillmentEventInput!) {
  fulfillmentEventCreate(fulfillmentEvent: $event) {
    fulfillmentEvent { id }
    userErrors { field message }
  }
}
"""

CREATE_REFUND = """
mutation CreateRefund($input: RefundInput!, $key: String!) {
  refundCreate(input: $input) @idempotent(key: $key) {
    refund { id }
    userErrors { field message }
  }
}
"""

CANCEL_ORDER = """
mutation CancelOrder($orderId: ID!, $refundMethod: OrderCancelRefundMethodInput,
                     $reason: OrderCancelReason!, $staffNote: String) {
  orderCancel(orderId: $orderId, refundMethod: $refundMethod, reason: $reason,
              staffNote: $staffNote, restock: false, notifyCustomer: false) {
    job { id }
    userErrors: orderCancelUserErrors { field message }
  }
}
"""


def seed_orders(
    client: ShopifyClient,
    orders: list[Order],
    *,
    now: datetime,
    dry_run: bool = False,
) -> list[tuple[str, str]]:
    """Create each order that is missing. Returns (number, "created" | "skipped") pairs."""
    shop = client.graphql(STORE_INFO)["shop"]
    if not shop["plan"]["partnerDevelopment"]:
        raise ShopError(f"{shop['name']} is not a development store; refusing to seed it")
    if shop["currencyCode"] != "USD":
        raise ShopError(f"{shop['name']} uses {shop['currencyCode']}, not USD")
    variants = _variants(client)
    missing = {line.sku for order in orders for line in order.lines} - variants.keys()
    if missing:
        raise ShopError(f"seed the products first; the store lacks {', '.join(sorted(missing))}")

    shift = timedelta(days=(now.date() - SAMPLE_NOW.date()).days)
    done: list[tuple[str, str]] = []
    for order in orders:
        try:
            client.get_order(order.number)
            outcome = "skipped"
        except OrderNotFoundError:
            outcome = "created"
            if not dry_run:
                if any(state == "created" for _, state in done):
                    time.sleep(SECONDS_PER_ORDER)
                _create(client, order, variants, shift)
        done.append((order.number, outcome))
        print(f"{outcome:8}{order.number}", flush=True)
    return done


def _create(
    client: ShopifyClient, order: Order, variants: dict[str, str], shift: timedelta
) -> None:
    created = client.mutate(
        CREATE_ORDER,
        {
            "order": order_input(order, variants, shift),
            # The products keep the stock they were seeded with.
            "options": {"inventoryBehaviour": "BYPASS", "sendReceipt": False},
        },
    )["order"]
    try:
        for shipment in order.shipments:
            _ship(client, created["fulfillmentOrders"]["nodes"], shipment, shift)
        if order.cancelled_at:
            refund = {"originalPaymentMethodsRefund": True} if order.refunds else None
            client.mutate(
                CANCEL_ORDER,
                {
                    "orderId": created["id"],
                    "refundMethod": refund,
                    "reason": "CUSTOMER" if order.refunds else "DECLINED",
                    "staffNote": order.cancel_reason,
                },
            )
        else:
            for refund in order.refunds:
                transaction = {
                    "orderId": created["id"],
                    "parentId": created["transactions"][0]["id"],
                    "amount": str(refund.amount_usd),
                    "gateway": CARD,
                    "kind": "REFUND",
                }
                body = {
                    "orderId": created["id"],
                    "note": refund.reason,
                    "notify": False,
                    "processedAt": _time(refund.created_at, shift),
                    "transactions": [transaction],
                }
                # Shopify requires the key; a retry of the request sends the same one.
                client.mutate(CREATE_REFUND, {"input": body, "key": str(uuid.uuid4())})
    except ShopError as exc:
        # A second run would skip the order, because its number exists.
        raise ShopError(
            f"{order.number} is only half done; delete it in the Shopify admin and run again: {exc}"
        ) from exc


def order_input(order: Order, variants: dict[str, str], shift: timedelta) -> dict[str, Any]:
    first, _, last = order.shipping_address.name.rpartition(" ")
    data: dict[str, Any] = {
        "name": order.number,
        "email": order.email,
        "processedAt": _time(order.created_at, shift),
        "currency": "USD",
        "note": order.note or None,
        "test": True,
        "lineItems": [
            {
                "variantId": variants[line.sku],
                "quantity": line.quantity,
                "priceSet": _money(line.unit_price_usd),
            }
            for line in order.lines
        ],
        "shippingLines": [{"title": "Standard", "priceSet": _money(order.shipping_usd)}],
        "taxLines": [{"title": "Sales tax", "rate": "0.07", "priceSet": _money(order.tax_usd)}],
        "shippingAddress": {
            "firstName": first,
            "lastName": last,
            "address1": order.shipping_address.street,
            "city": order.shipping_address.city,
            "provinceCode": order.shipping_address.state,
            "zip": order.shipping_address.postal_code,
            "countryCode": order.shipping_address.country,
        },
    }
    if order.discount_usd:
        code = {"code": "WELCOME10", "amountSet": _money(order.discount_usd)}
        data["discountCode"] = {"itemFixedDiscountCode": code}
    # A voided order starts as authorized; cancelling it voids the payment.
    kind = {"pending": None, "authorized": "AUTHORIZATION", "voided": "AUTHORIZATION"}.get(
        order.financial_status, "SALE"
    )
    if kind:
        transaction = {
            "kind": kind,
            "status": "SUCCESS",
            "gateway": CARD,
            "test": True,
            "amountSet": _money(order.total_usd),
        }
        data["transactions"] = [transaction]
    else:
        data["financialStatus"] = "PENDING"
    return data


def _ship(
    client: ShopifyClient, waiting: list[dict[str, Any]], shipment: Shipment, shift: timedelta
) -> None:
    items = {item.sku: item.quantity for item in shipment.items}
    groups = []
    for group in waiting:
        lines = [
            {"id": line["id"], "quantity": items[line["sku"]]}
            for line in group["lineItems"]["nodes"]
            if line["sku"] in items
        ]
        if lines:
            groups.append({"fulfillmentOrderId": group["id"], "fulfillmentOrderLineItems": lines})
    created = client.mutate(
        CREATE_FULFILLMENT,
        {
            "fulfillment": {
                "notifyCustomer": False,
                "trackingInfo": {
                    "company": shipment.carrier,
                    "number": shipment.tracking_number,
                },
                "lineItemsByFulfillmentOrder": groups,
            }
        },
    )["fulfillment"]
    due = shipment.estimated_delivery_at
    events = [("IN_TRANSIT", shipment.shipped_at)]
    if shipment.status != "in_transit":
        events.append((shipment.status.upper(), shipment.delivered_at or due or SAMPLE_NOW))
    for status, at in events:
        event = {
            "fulfillmentId": created["id"],
            "status": status,
            # "Out for delivery" is due this evening, and an event cannot be in the future.
            "happenedAt": _time(min(at, SAMPLE_NOW), shift),
            "estimatedDeliveryAt": _time(due, shift) if due else None,
        }
        client.mutate(CREATE_EVENT, {"event": event})


def _variants(client: ShopifyClient) -> dict[str, str]:
    found: dict[str, str] = {}
    after = None
    while True:
        page = client.graphql(VARIANTS, {"after": after})["productVariants"]
        found |= {node["sku"]: node["id"] for node in page["nodes"] if node["sku"]}
        if not page["pageInfo"]["hasNextPage"]:
            return found
        after = page["pageInfo"]["endCursor"]


def _money(amount: Decimal) -> dict[str, Any]:
    return {"shopMoney": {"amount": str(amount), "currencyCode": "USD"}}


def _time(at: datetime, shift: timedelta) -> str:
    return (at + shift).isoformat()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m shop_core.seed_orders", description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="read the store, change nothing")
    parser.add_argument("--limit", type=int, help="only the first N orders")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        # No retries: after a lost answer, a second try could create the same order twice.
        client = ShopifyClient(ShopifySettings(shopify_max_retries=0))
        orders = load_orders()[: args.limit]
        done = seed_orders(client, orders, now=datetime.now(UTC), dry_run=args.dry_run)
    except ShopError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    created = sum(state == "created" for _, state in done)
    print(f"{created} of {len(done)} orders{' would be' if args.dry_run else ''} created")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
