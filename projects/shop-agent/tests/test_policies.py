import re
from decimal import Decimal

import pytest

from shop_agent.policies import Citation, check_citations, load_policies, policy_prompt
from shop_agent.tools import business_days
from shop_core import load_orders


def check(policy_id, quote):
    return check_citations([Citation(policy_id=policy_id, quote=quote)])


def test_ten_policies_with_titles():
    policies = load_policies()
    assert set(policies) == {
        "care-and-assembly", "contact", "damaged-items", "delivery-problems", "order-changes",
        "payment", "privacy", "returns", "shipping", "warranty",
    }  # fmt: skip
    assert policies["returns"].title == "Returns and refunds"


def test_prompt_holds_every_document_and_stays_the_same():
    prompt = policy_prompt()
    for policy in load_policies().values():
        assert f'<policy id="{policy.id}"' in prompt
        assert policy.body in prompt
    load_policies.cache_clear()
    policy_prompt.cache_clear()
    assert policy_prompt() == prompt


def test_every_sentence_can_be_cited():
    for policy in load_policies().values():
        for sentence in policy.sentences:
            assert check(policy.id, sentence) == [], sentence


@pytest.mark.parametrize(
    "quote",
    [
        "Most items can be returned within 30 calendar days of delivery.",
        "Most items can be returned within 30 calendar days of delivery",
        "Most items can be returned within\n30 calendar days of delivery. "
        "The day after delivery is day 1.",
        "If an order arrives in several shipments, each item\u2019s 30 days start when that item "
        "is delivered.",
    ],
)
def test_accepts_whole_sentences(quote):
    assert check("returns", quote) == []


def test_accepts_list_items_with_or_without_the_marker():
    first = "Orders under USD 100 ship for USD 9."
    second = "Orders from USD 100 to USD 499.99 ship for USD 29."
    assert check("shipping", first) == []
    assert check("shipping", f"- {first}\n- {second}") == []


@pytest.mark.parametrize(
    ("policy_id", "quote"),
    [
        ("returns", "Most items can be returned within 60 calendar days of delivery."),
        # Fragments that turn the rule around.
        ("returns", "The original shipping fee is not refunded"),
        ("payment", "offer financing or payment plans."),
        # Two real sentences with the one between them left out.
        ("returns", "Items marked final sale cannot be returned. Every return needs approval "
         "from our team before it is sent back."),
        ("shipping", "Most items can be returned within 30 calendar days of delivery."),
        ("returns", ""),
        ("returns", "."),
    ],
)  # fmt: skip
def test_rejects_anything_else(policy_id, quote):
    [problem] = check(policy_id, quote)
    assert "whole sentences" in problem


def test_unknown_policy_is_reported():
    assert check("gift-cards", "Gift cards never expire.") == ["there is no policy 'gift-cards'"]


def test_sample_orders_follow_the_shipping_and_tax_policies():
    """The assistant reads both, so they must not contradict each other."""
    shipping = load_policies()["shipping"].body
    small, small_fee = re.search(r"under USD (\d+) ship for USD (\d+)", shipping).groups()
    medium_fee = re.search(r"499\.99 ship for USD (\d+)", shipping).group(1)
    free = re.search(r"USD (\d+) or more ship free", shipping).group(1)
    tax = re.search(r"tax is (\d+)%", load_policies()["payment"].body).group(1)
    for order in load_orders():
        value = order.subtotal_usd - order.discount_usd
        fee = int(small_fee) if value < int(small) else int(medium_fee)
        if value >= int(free):
            fee = 0
        assert order.shipping_usd == fee, order.number
        assert order.tax_usd == (value * int(tax) / 100).quantize(Decimal("0.01")), order.number


def test_sample_shipments_are_in_the_area_we_ship_to():
    states = {order.shipping_address.state for order in load_orders()}
    assert not states & {"AK", "HI"}


def test_sample_shipments_left_as_fast_as_the_policy_says():
    shipping = load_policies()["shipping"].body
    limit = int(re.search(r"under USD (\d+) each", shipping).group(1))
    for order in load_orders():
        prices = {line.sku: line.unit_price_usd for line in order.lines}
        for shipment in order.shipments:
            freight = any(prices[item.sku] >= limit for item in shipment.items)
            assert ("Freight" in shipment.carrier) == freight, order.number
            waited = business_days(order.created_at.date(), shipment.shipped_at.date())
            assert waited <= (10 if freight else 3), order.number
