import json
from datetime import date

import pytest

from shop_agent.tools import (
    LOOKUPS_BLOCKED,
    MAX_FAILED_LOOKUPS,
    NO_MATCH,
    Toolbox,
    business_days,
    describe_order,
    tool_definitions,
)
from shop_core import SAMPLE_NOW, FakeShop, ShopError, load_orders

ELENA = {"order_number": "3028", "email": "elena.vasquez@example.com"}


@pytest.fixture
def box():
    shop = FakeShop()
    return Toolbox(shop, shop, now=lambda: SAMPLE_NOW)


def ok(box, name, **arguments):
    result, failed = box.run(name, arguments)
    assert not failed, result
    return json.loads(result)


def test_definitions_are_strict_and_closed():
    definitions = tool_definitions()
    assert [d["name"] for d in definitions] == [
        "find_order", "search_products", "get_product", "handoff_to_human",
    ]  # fmt: skip
    for definition in definitions:
        schema = definition["input_schema"]
        assert definition["strict"] and schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])
    assert definitions == tool_definitions()


@pytest.mark.parametrize("number", ["3028", "#3028", " order #3028 "])
def test_finds_an_order_with_its_email(box, number):
    order = ok(box, "find_order", order_number=number, email=" Elena.Vasquez@Example.com ")
    assert order["order_number"] == "#3028"
    assert order["not_shipped_yet"] == ["1 x Harbor Dining Table"]
    assert order["shipments"][0]["days_since_delivery"] == 3
    assert box.verified_orders == {"#3028"}


def test_wrong_email_and_unknown_order_look_the_same(box):
    wrong_email = box.run("find_order", {**ELENA, "email": "bob@example.com"})
    no_order = box.run("find_order", {**ELENA, "order_number": "9999"})
    assert wrong_email == no_order == (NO_MATCH, True)
    assert box.verified_orders == set()


def test_account_email_does_not_open_an_order_placed_with_another(box):
    account = {"order_number": "3036", "email": "mei.tanaka@example.org"}
    assert box.run("find_order", account) == (NO_MATCH, True)
    ok(box, "find_order", order_number="3036", email="mei.work@example.org")


def test_guessing_is_stopped_even_for_the_right_answer(box):
    for number in range(3001, 3001 + MAX_FAILED_LOOKUPS):
        box.run("find_order", {"order_number": str(number), "email": "bob@example.com"})
    assert box.run("find_order", ELENA) == (LOOKUPS_BLOCKED, True)


def test_order_result_leaves_out_private_details(box):
    result, _ = box.run("find_order", ELENA)
    order = FakeShop().get_order("#3028")
    for private in (order.shipping_address.street, order.email, order.customer_id, order.id):
        assert private not in result


def test_late_shipment_counts_business_days(box):
    order = ok(box, "find_order", order_number="3023", email="peter.nakamura@example.com")
    [shipment] = order["shipments"]
    assert shipment["business_days_late"] == 4  # due Wednesday 16th, today is Tuesday 22nd


def test_cancelled_order_has_nothing_left_to_ship(box):
    order = ok(box, "find_order", order_number="3019", email="samir.haddad@example.com")
    assert order["not_shipped_yet"] == []
    assert order["cancelled"]["on"] == "2026-11-29"


@pytest.mark.parametrize(
    ("start", "end", "days"),
    [
        (date(2026, 12, 18), date(2026, 12, 21), 1),  # Friday to Monday
        (date(2026, 12, 14), date(2026, 12, 21), 5),
        (date(2026, 12, 22), date(2026, 12, 22), 0),
        (date(2026, 12, 25), date(2026, 12, 22), 0),
    ],
)
def test_business_days(start, end, days):
    assert business_days(start, end) == days


def test_search_ranks_the_type_first_and_respects_the_price(box):
    found = ok(box, "search_products", query="lamps", max_price_usd=None)
    assert {p["handle"] for p in found["products"]} >= {"ember-table-lamp", "ember-floor-lamp"}
    cheap = ok(box, "search_products", query="lamps", max_price_usd=150)
    handles = {p["handle"] for p in cheap["products"]}
    assert "ember-table-lamp" in handles and "ember-floor-lamp" not in handles
    sofa = ok(box, "search_products", query="linen sofa", max_price_usd=None)
    assert sofa["products"][0]["handle"] == "cove-linen-sofa"


def test_search_without_a_match_says_what_we_sell(box):
    found = ok(box, "search_products", query="trampoline", max_price_usd=None)
    assert found["matches"] == 0 and "Sofas" in found["product_types_we_sell"]


def test_product_gives_facts_and_stock_but_no_unverified_text(box):
    product = ok(box, "get_product", handle="alder-sideboard")
    assert product["facts"]["material"] == "oak veneer over MDF"
    assert product["options"] == [{"name": None, "price_usd": "689.00", "in_stock": 5}]
    assert "solid" not in json.dumps(product).lower()
    _, failed = box.run("get_product", {"handle": "nope"})
    assert failed


def test_handoff_is_recorded_and_says_whether_the_order_was_verified():
    sent = []
    shop = FakeShop()
    box = Toolbox(shop, shop, now=lambda: SAMPLE_NOW, on_handoff=sent.append)
    request = {
        "reason": "change_or_cancel_order",
        "summary": "Wants to cancel.",
        "contact_email": "elena.vasquez@example.com",
        "order_number": "3028",
    }
    ok(box, "handoff_to_human", **request)
    ok(box, "find_order", **ELENA)
    ok(box, "handoff_to_human", **request)
    assert [h.order_verified for h in sent] == [False, True]
    assert sent[0].order_number == "#3028"
    _, failed = box.run("handoff_to_human", {**request, "contact_email": "none given"})
    assert failed and len(sent) == 2


def test_bad_calls_come_back_as_errors(box):
    assert box.run("delete_order", {})[1]
    assert box.run("find_order", {"order_number": "3028"})[1]
    assert box.run("find_order", {**ELENA, "order_number": "my order"})[1]


def test_store_failure_is_reported_without_details(box, monkeypatch):
    def broken():
        raise ShopError("secret host unreachable")

    monkeypatch.setattr(box._shop, "list_products", broken)
    result, failed = box.run("search_products", {"query": "sofa", "max_price_usd": None})
    assert failed and "secret" not in result


def test_examples_in_tool_descriptions_are_not_real_orders():
    # The model repeats them to customers.
    text = json.dumps(tool_definitions())
    assert not [order.number for order in load_orders() if order.number.strip("#") in text]


def test_an_order_without_an_email_opens_for_nobody():
    [order] = [order for order in load_orders() if order.number == "#3028"]
    shop = FakeShop(orders=[order.model_copy(update={"email": ""})])
    box = Toolbox(shop, shop, now=lambda: SAMPLE_NOW)
    for email in ("", " ", "elena.vasquez@example.com"):
        assert box.run("find_order", {"order_number": "3028", "email": email}) == (NO_MATCH, True)


def test_a_shipment_without_an_estimate():
    [order] = [order for order in load_orders() if order.number == "#3030"]
    shipment = order.shipments[0].model_copy(update={"estimated_delivery_at": None})
    order = order.model_copy(update={"shipments": [shipment]})
    [described] = describe_order(order, SAMPLE_NOW.date(), {})["shipments"]
    assert described["estimated_delivery"] is None and described["business_days_late"] is None
