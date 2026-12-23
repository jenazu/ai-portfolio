import json
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from pydantic import SecretStr

from shop_core import SAMPLE_NOW, OrderNotFoundError, ShopError, ShopifyClient, ShopifySettings
from shop_core import load_orders as load
from shop_core.seed_orders import CREATE_REFUND, SECONDS_PER_ORDER, order_input, seed_orders
from shop_core.shopify import parse_order

ORDERS = {order.number: order for order in load()}


def usd(amount):
    return {"shopMoney": {"amount": str(amount), "currencyCode": "USD"}}


def as_node(order):
    """The sample order as Shopify would return it."""
    ids = {line.sku: f"gid://shopify/LineItem/{line.sku}" for line in order.lines}
    a = order.shipping_address

    def iso(at):
        return at.isoformat() if at else None

    return {
        "id": order.id,
        "name": order.number,
        "processedAt": iso(order.created_at),
        "email": order.email,
        "note": order.note or None,
        "displayFinancialStatus": order.financial_status.upper(),
        "cancelledAt": iso(order.cancelled_at),
        "cancelReason": "CUSTOMER" if order.cancelled_at else None,
        "cancellation": {"staffNote": order.cancel_reason} if order.cancelled_at else None,
        "customer": {"id": order.customer_id} if order.customer_id else None,
        "totalDiscountsSet": usd(order.discount_usd),
        "totalShippingPriceSet": usd(order.shipping_usd),
        "totalTaxSet": usd(order.tax_usd),
        "shippingAddress": {
            "name": a.name,
            "address1": a.street,
            "address2": None,
            "city": a.city,
            "provinceCode": a.state,
            "zip": a.postal_code,
            "countryCodeV2": a.country,
        },
        "lineItems": {
            "nodes": [
                {
                    "id": ids[line.sku],
                    "sku": line.sku,
                    "title": line.title,
                    "variantTitle": None if line.variant_title == "Default" else line.variant_title,
                    "quantity": line.quantity,
                    "originalUnitPriceSet": usd(line.unit_price_usd),
                }
                for line in order.lines
            ],
            "pageInfo": {"hasNextPage": False},
        },
        "fulfillments": [
            {
                "status": "SUCCESS",
                "displayStatus": s.status.upper(),
                "createdAt": iso(SAMPLE_NOW),
                "inTransitAt": iso(s.shipped_at),
                "deliveredAt": iso(s.delivered_at),
                "estimatedDeliveryAt": iso(s.estimated_delivery_at),
                "trackingInfo": [{"company": s.carrier, "number": s.tracking_number}],
                "fulfillmentLineItems": {
                    "nodes": [
                        {"quantity": i.quantity, "lineItem": {"id": ids[i.sku]}} for i in s.items
                    ]
                },
            }
            for s in order.shipments
        ],
        "refunds": [
            {
                "processedAt": iso(r.created_at),
                "note": r.reason,
                "totalRefundedSet": usd(r.amount_usd),
            }
            for r in order.refunds
        ],
    }


class Store:
    """A store that remembers mutations. `have` lists the order numbers it already holds."""

    def __init__(self, have=(), development=True, fail=None):
        self.have, self.development, self.fail = list(have), development, fail
        self.calls = []
        self.client = ShopifyClient(
            ShopifySettings(
                _env_file=None,
                shopify_shop="test-store",
                shopify_client_id="id",
                shopify_client_secret=SecretStr("shh"),
                shopify_max_retries=0,
            ),
            http_client=httpx.Client(transport=httpx.MockTransport(self._handle)),
        )

    def _handle(self, request):
        if request.url.path == "/admin/oauth/access_token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 86399})
        body = json.loads(request.content)
        query, variables = body["query"], body["variables"]
        name = query.split("(")[0].split("{")[0].split()[-1]
        return httpx.Response(200, json={"data": getattr(self, f"_{name}")(variables)})

    def _StoreInfo(self, variables):
        plan = {"partnerDevelopment": self.development}
        return {"shop": {"name": "T", "currencyCode": "USD", "plan": plan}, "location": None}

    def _Variants(self, variables):
        skus = sorted({line.sku for order in ORDERS.values() for line in order.lines})
        nodes = [{"id": f"gid://shopify/ProductVariant/{sku}", "sku": sku} for sku in skus]
        return {
            "productVariants": {
                "nodes": nodes,
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            }
        }

    def _FindOrder(self, variables):
        # The search also returns near matches.
        nodes = [as_node(ORDERS[number]) for number in self.have]
        return {"shop": {"currencyCode": "USD"}, "orders": {"nodes": nodes}}

    def _change(self, name, variables, result):
        self.calls.append((name, variables))
        errors = [{"field": None, "message": "no"}] if name == self.fail else []
        return {name: result | {"userErrors": errors}}

    def _CreateOrder(self, variables):
        lines = [
            {"id": f"fl-{line['variantId']}", "sku": line["variantId"].split("/")[-1]}
            for line in variables["order"]["lineItems"]
        ]
        order = {
            "id": "gid://shopify/Order/1",
            "transactions": [{"id": "tx-1"}],
            "fulfillmentOrders": {"nodes": [{"id": "fo-1", "lineItems": {"nodes": lines}}]},
        }
        return self._change("orderCreate", variables, {"order": order})

    def _CreateFulfillment(self, variables):
        return self._change("fulfillmentCreate", variables, {"fulfillment": {"id": "f-1"}})

    def _CreateEvent(self, variables):
        return self._change("fulfillmentEventCreate", variables, {})

    def _CreateRefund(self, variables):
        return self._change("refundCreate", variables, {})

    def _CancelOrder(self, variables):
        return self._change("orderCancel", variables, {})


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    waits = []
    monkeypatch.setattr("shop_core.seed_orders.time.sleep", waits.append)
    return waits


@pytest.mark.parametrize("number", ORDERS)
def test_every_sample_order_survives_the_mapping(number):
    assert parse_order(as_node(ORDERS[number])) == ORDERS[number]


def test_get_order_takes_only_the_exact_number():
    client = Store(have=["#3028", "#3029"]).client
    assert client.get_order("#3029").number == "#3029"
    for number in ("#302", "3028", "#3028' OR name:*"):
        with pytest.raises(OrderNotFoundError):
            client.get_order(number)


def test_sparse_orders_from_a_real_store():
    node = as_node(ORDERS["#3028"]) | {
        "email": None,
        "customer": None,
        "shippingAddress": None,
        "displayFinancialStatus": "PARTIALLY_PAID",
        "refunds": [
            {"processedAt": "2026-12-20T00:00:00Z", "note": None, "totalRefundedSet": usd(0)}
        ],
    }
    for line in node["lineItems"]["nodes"]:
        line["sku"] = ""
    shipped = node["fulfillments"][0]
    shipped |= {
        "displayStatus": "LABEL_PRINTED",
        "inTransitAt": None,
        "deliveredAt": None,
        "estimatedDeliveryAt": None,
        "trackingInfo": [],
    }
    node["fulfillments"].append(shipped | {"status": "CANCELLED"})
    order = parse_order(node)
    assert order.email == "" and order.refunds == [] and order.financial_status == "pending"
    assert len({line.sku for line in order.lines}) == 2
    assert order.fulfillment_status == "partially_fulfilled"
    [shipment] = order.shipments
    assert shipment.status == "in_transit" and shipment.estimated_delivery_at is None


def test_an_unreadable_order_does_not_leak_customer_data():
    node = as_node(ORDERS["#3028"]) | {"processedAt": "bad"}
    with pytest.raises(ShopError) as caught:
        parse_order(node)
    assert "elena" not in str(caught.value)


@pytest.mark.parametrize("order", ORDERS.values(), ids=ORDERS)
def test_order_input_adds_up(order):
    data = order_input(order, {line.sku: line.sku for line in order.lines}, timedelta(0))
    total = sum(
        Decimal(line["priceSet"]["shopMoney"]["amount"]) * line["quantity"]
        for line in data["lineItems"]
    )
    for extra in (*data["shippingLines"], *data["taxLines"]):
        total += Decimal(extra["priceSet"]["shopMoney"]["amount"])
    if "discountCode" in data:
        code = data["discountCode"]["itemFixedDiscountCode"]
        total -= Decimal(code["amountSet"]["shopMoney"]["amount"])
    assert total == order.total_usd
    if order.financial_status != "pending":
        [transaction] = data["transactions"]
        assert Decimal(transaction["amountSet"]["shopMoney"]["amount"]) == total


def test_seed_ships_in_parts_and_moves_the_dates():
    store = Store()
    seed_orders(store.client, [ORDERS["#3028"]], now=SAMPLE_NOW + timedelta(days=10))
    names = [name for name, _ in store.calls]
    assert names == ["orderCreate", "fulfillmentCreate"] + ["fulfillmentEventCreate"] * 2
    order, fulfillment, sent, delivered = [variables for _, variables in store.calls]
    assert order["options"]["sendReceipt"] is False
    assert order["order"]["processedAt"].startswith("2026-12-21")
    [group] = fulfillment["fulfillment"]["lineItemsByFulfillmentOrder"]
    assert [line["quantity"] for line in group["fulfillmentOrderLineItems"]] == [2]
    assert fulfillment["fulfillment"]["notifyCustomer"] is False
    assert sent["event"]["status"] == "IN_TRANSIT"
    assert delivered["event"]["status"] == "DELIVERED"
    assert delivered["event"]["happenedAt"].startswith("2026-12-29")


def test_no_event_is_in_the_future():
    store = Store()
    seed_orders(store.client, [ORDERS["#3031"]], now=SAMPLE_NOW)
    times = [v["event"]["happenedAt"] for name, v in store.calls if name.endswith("EventCreate")]
    assert max(times) <= SAMPLE_NOW.isoformat()


def test_seed_refunds_and_cancels():
    store = Store()
    orders = [ORDERS[number] for number in ("#3005", "#3019", "#3034")]
    seed_orders(store.client, orders, now=SAMPLE_NOW)
    [call] = [v for name, v in store.calls if name == "refundCreate"]
    refund = call["input"]
    assert call["key"] and "@idempotent(key: $key)" in CREATE_REFUND
    assert refund["transactions"][0]["amount"] == "159.43" and refund["notify"] is False
    paid, voided = [v for name, v in store.calls if name == "orderCancel"]
    assert paid["refundMethod"] and paid["reason"] == "CUSTOMER"
    assert voided["refundMethod"] is None and voided["reason"] == "DECLINED"


def test_seed_skips_waits_and_dry_runs(sleeps):
    orders = [ORDERS[number] for number in ("#3037", "#3038", "#3039")]
    store = Store(have=["#3037"])
    assert [state for _, state in seed_orders(store.client, orders, now=SAMPLE_NOW)] == [
        "skipped",
        "created",
        "created",
    ]
    assert sleeps == [SECONDS_PER_ORDER]
    dry = Store()
    seed_orders(dry.client, orders, now=SAMPLE_NOW, dry_run=True)
    assert dry.calls == []


def test_seed_refuses_a_live_store_and_names_a_half_done_order():
    live = Store(development=False)
    with pytest.raises(ShopError, match="not a development store"):
        seed_orders(live.client, [ORDERS["#3037"]], now=SAMPLE_NOW)
    broken = Store(fail="fulfillmentCreate")
    with pytest.raises(ShopError, match="#3028 is only half done"):
        seed_orders(broken.client, [ORDERS["#3028"]], now=SAMPLE_NOW)
