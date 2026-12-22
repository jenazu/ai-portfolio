import json

import pytest

from shop_core import FakeShop, ShopError, load_products
from shop_core.seed import SET_PRODUCT, product_set_input, seed

LOCATION = "gid://shopify/Location/1"


class SeedStore(FakeShop):
    """A store that records mutations instead of applying them."""

    def __init__(self, products=(), *, development=True, currency="USD", location=True):
        super().__init__(products)
        self.info = {
            "shop": {
                "name": "Test",
                "currencyCode": currency,
                "plan": {"partnerDevelopment": development},
            },
            "location": {"id": LOCATION} if location else None,
        }
        self.sent = []

    def graphql(self, query, variables=None):
        return self.info

    def mutate(self, mutation, variables):
        assert mutation == SET_PRODUCT
        self.sent.append(variables)


def by_handle(handle):
    return next(p for p in load_products() if p.handle == handle)


def set_input(product, existing=()):
    return product_set_input(product, location_id=LOCATION, existing_images=list(existing))


def test_creates_new_products_and_resets_known_ones():
    first, second = load_products()[:2]
    store = SeedStore([first])
    assert seed(store, [first, second]) == [(first.handle, "reset"), (second.handle, "created")]
    assert [v["identifier"] for v in store.sent] == [{"id": first.id}, None]


def test_dry_run_changes_nothing():
    store = SeedStore()
    assert len(seed(store, load_products(), dry_run=True)) == 30
    assert store.sent == []


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"development": False}, "not a development store"),
        ({"currency": "VND"}, "USD"),
        ({"location": False}, "location"),
    ],
)
def test_refuses_unsuitable_stores(options, message):
    store = SeedStore(**options)
    with pytest.raises(ShopError, match=message):
        seed(store, load_products())
    assert store.sent == []


def test_single_variant_uses_shopifys_default_option():
    data = set_input(by_handle("harbor-dining-table"))
    assert data["productOptions"] == [{"name": "Title", "values": [{"name": "Default Title"}]}]
    [variant] = data["variants"]
    assert variant["price"] == "1190.00"
    assert variant["inventoryQuantities"] == [
        {"locationId": LOCATION, "name": "available", "quantity": 7}
    ]


@pytest.mark.parametrize(
    ("handle", "option"), [("willow-bed-frame", "Size"), ("cove-linen-sofa", "Color")]
)
def test_variants_become_one_option(handle, option):
    product = by_handle(handle)
    data = set_input(product)
    assert data["productOptions"][0]["name"] == option
    names = [v["optionValues"][0]["name"] for v in data["variants"]]
    assert names == [v.title for v in product.variants]


def test_facts_and_notes_go_to_separate_metafields():
    product = by_handle("harbor-dining-table")
    metafields = {m["key"]: m["value"] for m in set_input(product)["metafields"]}
    assert json.loads(metafields["attributes"]) == product.attributes
    assert metafields["supplier_notes"] == product.supplier_notes

    product.supplier_notes = ""
    assert [m["key"] for m in set_input(product)["metafields"]] == ["attributes"]


def test_blank_seo_is_sent_as_null():
    product = by_handle("harbor-dining-table")
    assert set_input(product)["seo"] == {"title": None, "description": None}
    product.seo.title = "Oak table"
    assert set_input(product)["seo"] == {"title": "Oak table", "description": None}


def test_rerun_reuses_uploaded_images():
    product = by_handle("harbor-dining-table")
    fresh = set_input(product)["files"]
    assert fresh[1]["originalSource"].endswith("?text=Harbor+Dining+Table+2")
    assert fresh[1]["alt"] == "IMG_2002"

    again = set_input(product, product.images)["files"]
    assert again == [{"id": i.id, "alt": i.alt} for i in product.images]
