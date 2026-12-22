import pytest

from shop_core import (
    FakeShop,
    OrderNotFoundError,
    ProductNotFoundError,
    ProductUpdate,
    Seo,
    ShopError,
    load_products,
)


@pytest.fixture
def shop():
    return FakeShop()


def test_lists_and_finds_products(shop):
    first = shop.list_products()[0]
    assert shop.get_product(first.id) == first
    assert shop.get_product_by_handle(first.handle) == first


def test_missing_products_raise(shop):
    with pytest.raises(ProductNotFoundError):
        shop.get_product("nope")
    with pytest.raises(ProductNotFoundError):
        shop.get_product_by_handle("nope")
    with pytest.raises(ProductNotFoundError):
        shop.update_product("nope", ProductUpdate(title="x"))


def test_update_changes_only_the_given_fields(shop):
    before = shop.get_product_by_handle("harbor-dining-table")
    seo = Seo(title="Oak dining table", description="Seats six.")
    after = shop.update_product(before.id, ProductUpdate(seo=seo, tags=[]))
    assert after == before.model_copy(update={"seo": seo, "tags": []})
    assert shop.get_product(before.id) == after
    assert len(shop.updates) == 1


def test_update_sets_alt_text_by_image_id(shop):
    product = shop.get_product_by_handle("harbor-dining-table")
    first, second = product.images
    after = shop.update_product(product.id, ProductUpdate(image_alts={first.id: "New alt"}))
    assert [i.alt for i in after.images] == ["New alt", second.alt]


def test_unknown_image_rejects_the_whole_update(shop):
    before = shop.get_product_by_handle("harbor-dining-table")
    with pytest.raises(ShopError):
        shop.update_product(before.id, ProductUpdate(title="x", image_alts={"nope": "y"}))
    assert shop.get_product(before.id) == before
    assert shop.updates == []


def test_returned_products_are_copies(shop):
    product = shop.list_products()[0]
    product.tags.append("changed")
    product.attributes["material"] = "gold"
    assert shop.get_product(product.id) != product


def test_update_cannot_touch_price_or_attributes():
    with pytest.raises(ValueError):
        ProductUpdate.model_validate({"attributes": {"material": "gold"}})


def test_duplicate_products_are_rejected():
    product = load_products()[0]
    with pytest.raises(ValueError, match="duplicate"):
        FakeShop([product, product])


def test_proposal_does_not_change_the_product(shop):
    before = shop.list_products()[0]
    shop.save_proposal(before.id, {"state": "pending"})
    assert shop.get_product(before.id) == before
    assert shop.proposals == {before.id: {"state": "pending"}}
    with pytest.raises(ProductNotFoundError):
        shop.save_proposal("nope", {})


def test_reads_orders_by_number(shop):
    order = shop.get_order("#3028")
    order.lines.clear()
    assert shop.get_order("#3028").lines
    with pytest.raises(OrderNotFoundError):
        shop.get_order("#9999")
