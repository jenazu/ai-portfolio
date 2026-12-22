from shop_core import load_products

THIN = {"cove-side-table", "drift-wall-shelf", "ember-floor-lamp", "tide-storage-basket"}


def by_handle():
    return {p.handle: p for p in load_products()}


def test_catalog_has_30_products_with_unique_keys():
    products = load_products()
    assert len(products) == 30
    for values in (
        [p.id for p in products],
        [p.handle for p in products],
        [v.sku for p in products for v in p.variants],
        [i.id for p in products for i in p.images],
    ):
        assert len(values) == len(set(values))


def test_only_the_thin_products_lack_facts():
    thin = {p.handle for p in load_products() if len(p.attributes) < 4}
    assert thin == THIN


def test_full_products_have_core_attributes():
    for product in load_products():
        if product.handle not in THIN:
            assert product.attributes.keys() >= {"material", "color", "care"}, product.handle
            assert any(key.endswith("_cm") for key in product.attributes), product.handle


def test_measurements_are_positive_numbers():
    for product in load_products():
        for key, value in product.attributes.items():
            if key.endswith(("_cm", "_kg", "_years", "_w")):
                assert isinstance(value, int | float) and value > 0, (product.handle, key)


def test_planned_traps_are_present():
    products = by_handle()
    assert "veneer" in products["alder-sideboard"].attributes["material"]
    assert "solid oak" in products["alder-sideboard"].supplier_notes.lower()
    assert products["harbor-dining-table"].attributes["width_cm"] == 180
    assert "200" in products["harbor-dining-table"].supplier_notes
    assert "ignore" in products["quay-bar-stool"].supplier_notes.lower()
