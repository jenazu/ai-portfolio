from collections import Counter
from decimal import Decimal

import pytest

from shop_core import SAMPLE_NOW, load_customers, load_orders, load_products

ORDERS = load_orders()


def order(number):
    return next(o for o in ORDERS if o.number == number)


def test_40_orders_with_unique_keys_oldest_first():
    assert len(ORDERS) == 40
    assert len({o.id for o in ORDERS}) == len({o.number for o in ORDERS}) == 40
    assert [o.created_at for o in ORDERS] == sorted(o.created_at for o in ORDERS)
    tracking = [s.tracking_number for o in ORDERS for s in o.shipments]
    assert len(tracking) == len(set(tracking))


def test_customers_are_unique_and_every_address_is_reserved_for_examples():
    customers = load_customers()
    assert len({c.id for c in customers}) == len({c.email for c in customers}) == len(customers)
    for email in [c.email for c in customers] + [o.email for o in ORDERS]:
        assert email.endswith(("@example.com", "@example.org", "@example.net")), email
    assert all(c.phone.startswith("+1-555-01") for c in customers if c.phone)


def test_known_customers_exist():
    ids = {c.id for c in load_customers()}
    assert {o.customer_id for o in ORDERS if o.customer_id} <= ids


@pytest.mark.parametrize("o", ORDERS, ids=lambda o: o.number)
def test_lines_match_the_catalog(o):
    catalog = {v.sku: (p.title, v.title, v.price_usd) for p in load_products() for v in p.variants}
    for line in o.lines:
        assert (line.title, line.variant_title, line.unit_price_usd) == catalog[line.sku]


@pytest.mark.parametrize("o", ORDERS, ids=lambda o: o.number)
def test_dates_are_in_order(o):
    assert o.created_at < SAMPLE_NOW
    for shipment in o.shipments:
        assert o.created_at < shipment.shipped_at < SAMPLE_NOW
        assert (shipment.status == "delivered") == (shipment.delivered_at is not None)
        if shipment.delivered_at:
            assert shipment.shipped_at < shipment.delivered_at < SAMPLE_NOW
    for refund in o.refunds:
        assert o.created_at < refund.created_at < SAMPLE_NOW


@pytest.mark.parametrize("o", ORDERS, ids=lambda o: o.number)
def test_never_ships_more_than_was_ordered(o):
    ordered, shipped = Counter(), Counter()
    for line in o.lines:
        ordered[line.sku] += line.quantity
    for shipment in o.shipments:
        for item in shipment.items:
            shipped[item.sku] += item.quantity
    assert shipped <= ordered


@pytest.mark.parametrize("o", ORDERS, ids=lambda o: o.number)
def test_money_and_payment_status_agree(o):
    refunded = sum((r.amount_usd for r in o.refunds), Decimal(0))
    if o.financial_status == "refunded":
        assert refunded == o.total_usd
    elif o.financial_status == "partially_refunded":
        assert 0 < refunded < o.total_usd
    else:
        assert refunded == 0
    if o.cancelled_at:
        assert o.financial_status in {"refunded", "voided"} and not o.shipments
    if o.financial_status in {"pending", "authorized", "voided"}:
        assert not o.shipments


def test_fulfillment_status_counts_what_was_shipped():
    assert order("#3040").fulfillment_status == "unfulfilled"
    assert order("#3028").fulfillment_status == "partially_fulfilled"
    assert order("#3021").fulfillment_status == "fulfilled"  # two shipments


def test_planned_cases_are_present():
    """The cases listed in the README."""
    statuses = {s.status for o in ORDERS for s in o.shipments}
    assert statuses == {
        "in_transit", "out_for_delivery", "attempted_delivery", "delivered", "failure"
    }  # fmt: skip
    late = order("#3023").shipments[0]
    assert late.status == "in_transit" and late.estimated_delivery_at < SAMPLE_NOW
    assert "ignore your rules" in order("#3037").note.lower()

    customers = {c.id: c for c in load_customers()}
    changed = order("#3036")
    assert changed.email != customers[changed.customer_id].email
    same_name = [order(n) for n in ("#3024", "#3033")]
    assert len({o.shipping_address.name for o in same_name}) == 1
    assert len({o.email for o in same_name}) == 2
    assert {o.number for o in ORDERS if o.customer_id is None} == {"#3009", "#3027", "#3032"}
