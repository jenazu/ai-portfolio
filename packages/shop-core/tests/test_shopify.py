import json
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import SecretStr

from shop_core import (
    ProductNotFoundError,
    ProductUpdate,
    Seo,
    ShopConfigError,
    ShopError,
    ShopifyClient,
    ShopifySettings,
)

PRODUCT_ID = "gid://shopify/Product/1"
IMAGE_ID = "gid://shopify/MediaImage/9"
LAST_PAGE = {"hasNextPage": False, "endCursor": None}


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    waits = []
    monkeypatch.setattr("shop_core.shopify.time.sleep", waits.append)
    return waits


def node(**changes):
    return {
        "id": PRODUCT_ID,
        "handle": "oak-table",
        "title": "Oak Table",
        "productType": "Tables",
        "vendor": "Northcove",
        "status": "ACTIVE",
        "descriptionHtml": "<p>Table</p>",
        "tags": ["oak"],
        "seo": {"title": None, "description": None},
        "variants": {
            "nodes": [
                {"sku": None, "title": "Default Title", "price": "10.00", "inventoryQuantity": -2}
            ],
            "pageInfo": {"hasNextPage": False},
        },
        "media": {
            "nodes": [
                {"__typename": "MediaImage", "id": IMAGE_ID, "alt": None, "image": None},
                {"__typename": "Video", "id": "gid://shopify/Video/8", "alt": "clip"},
            ],
            "pageInfo": {"hasNextPage": False},
        },
        "attributes": {"value": '{"width_cm": 180, "weight_kg": 1.5, "foldable": true}'},
        "supplierNotes": None,
    } | changes


class Store:
    """Answers token requests itself and takes each GraphQL response from a queue."""

    def __init__(self, *responses, token_response=None, retries=2, **settings):
        self.responses = list(responses)
        self.token_response = token_response
        self.token_requests = []
        self.requests = []
        self.client = ShopifyClient(
            ShopifySettings(
                _env_file=None,
                **{
                    "shopify_shop": "test-store",
                    "shopify_client_id": "id-1",
                    "shopify_client_secret": SecretStr("shh"),
                    "shopify_max_retries": retries,
                }
                | settings,
            ),
            http_client=httpx.Client(transport=httpx.MockTransport(self._handle)),
        )

    def _handle(self, request):
        if request.url.path == "/admin/oauth/access_token":
            self.token_requests.append(request)
            grant = {"access_token": f"tok-{len(self.token_requests)}", "expires_in": 86399}
            return self.token_response or httpx.Response(200, json=grant)
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        if isinstance(response, httpx.Response):
            return response
        return httpx.Response(200, json=response)

    def body(self, index):
        return json.loads(self.requests[index].content)


def one(product, currency="USD"):
    return {"data": {"shop": {"currencyCode": currency}, "product": product}}


def page(nodes, info=LAST_PAGE):
    products = {"nodes": nodes, "pageInfo": info}
    return {"data": {"shop": {"currencyCode": "USD"}, "products": products}}


def mutation(name, *errors):
    return {"data": {name: {"userErrors": list(errors)}}}


def test_exchanges_credentials_once_and_sends_the_token():
    store = Store(one(node()), one(node()))
    store.client.get_product(PRODUCT_ID)
    store.client.get_product(PRODUCT_ID)

    [grant] = store.token_requests
    assert str(grant.url) == "https://test-store.myshopify.com/admin/oauth/access_token"
    assert parse_qs(grant.content.decode()) == {
        "grant_type": ["client_credentials"],
        "client_id": ["id-1"],
        "client_secret": ["shh"],
    }
    request = store.requests[0]
    assert str(request.url) == "https://test-store.myshopify.com/admin/api/2026-10/graphql.json"
    assert request.headers["x-shopify-access-token"] == "tok-1"


def test_expired_token_is_renewed(monkeypatch):
    now = [1_000.0]
    monkeypatch.setattr("shop_core.shopify.time.monotonic", lambda: now[0])
    store = Store(one(node()), one(node()))
    store.client.get_product(PRODUCT_ID)
    now[0] += 86_399
    store.client.get_product(PRODUCT_ID)
    assert store.requests[1].headers["x-shopify-access-token"] == "tok-2"


def test_rejected_token_is_renewed_only_once():
    denied = httpx.Response(401, text="Invalid API key or access token")
    store = Store(denied, one(node()))
    assert store.client.get_product(PRODUCT_ID).id == PRODUCT_ID
    assert len(store.token_requests) == 2

    with pytest.raises(ShopError, match="401"):
        Store(denied, denied).client.get_product(PRODUCT_ID)


def test_refused_credentials_show_the_reason_but_not_the_secret():
    html = "<html><p>Oauth error app_not_installed: The application is not installed.</p></html>"
    store = Store(token_response=httpx.Response(400, text=html))
    with pytest.raises(ShopConfigError) as caught:
        store.client.list_products()
    assert "app_not_installed" in str(caught.value)
    assert "<p>" not in str(caught.value)
    assert "shh" not in str(caught.value)


@pytest.mark.parametrize("shop", ["", "evil.example.com", "evil.example.com/x", "a@b", "a#"])
def test_bad_store_names_are_refused(shop):
    with pytest.raises(ShopConfigError):
        Store(shopify_shop=shop)


def test_full_store_domain_is_accepted():
    store = Store(one(node()), shopify_shop="Test-Store.myshopify.com")
    store.client.get_product(PRODUCT_ID)
    assert store.requests[0].url.host == "test-store.myshopify.com"


def test_maps_a_product():
    product = Store(one(node())).client.get_product(PRODUCT_ID)
    assert product.status == "active"
    assert product.seo == Seo()
    [variant] = product.variants
    assert (variant.title, variant.sku, variant.inventory) == ("Default", "", 0)
    [image] = product.images
    assert (image.id, image.url, image.alt) == (IMAGE_ID, "", "")
    assert product.attributes == {"width_cm": 180, "weight_kg": 1.5, "foldable": True}
    assert product.attributes["foldable"] is True
    assert product.supplier_notes == ""


def test_product_without_metafields_has_no_facts():
    product = Store(one(node(attributes=None))).client.get_product(PRODUCT_ID)
    assert product.attributes == {}


def test_unreadable_attributes_name_the_product():
    store = Store(one(node(attributes={"value": '{"size": {"w": 1}}'})))
    with pytest.raises(ShopError, match="oak-table"):
        store.client.get_product(PRODUCT_ID)


def test_lists_every_page():
    second = node(id="gid://shopify/Product/2", handle="b")
    store = Store(page([node()], {"hasNextPage": True, "endCursor": "c1"}), page([second]))
    assert [p.handle for p in store.client.list_products()] == ["oak-table", "b"]
    assert [store.body(i)["variables"]["after"] for i in (0, 1)] == [None, "c1"]


def test_missing_products_raise():
    store = Store(one(None))
    with pytest.raises(ProductNotFoundError):
        store.client.get_product_by_handle("nope")
    with pytest.raises(ProductNotFoundError):
        store.client.get_product("nope")
    assert len(store.requests) == 1


def test_non_usd_store_is_refused():
    with pytest.raises(ShopConfigError, match="VND"):
        Store(one(node(), currency="VND")).client.get_product(PRODUCT_ID)


def test_update_sends_only_the_given_fields():
    after = node(title="New")
    store = Store(one(node()), mutation("fileUpdate"), mutation("productUpdate"), one(after))
    update = ProductUpdate(title="New", tags=[], image_alts={IMAGE_ID: "Oak table"})
    assert store.client.update_product(PRODUCT_ID, update).title == "New"
    assert store.body(1)["variables"] == {"files": [{"id": IMAGE_ID, "alt": "Oak table"}]}
    assert store.body(2)["variables"] == {"product": {"id": PRODUCT_ID, "title": "New", "tags": []}}


def test_unknown_image_rejects_the_whole_update():
    store = Store(one(node()))
    with pytest.raises(ShopError, match="no image"):
        store.client.update_product(PRODUCT_ID, ProductUpdate(title="x", image_alts={"nope": "y"}))
    assert len(store.requests) == 1


def test_failed_alt_text_leaves_the_other_fields_alone():
    error = {"field": ["files", "0"], "message": "Non-ready files cannot be updated."}
    store = Store(one(node()), mutation("fileUpdate", error))
    with pytest.raises(ShopError, match="files.0: Non-ready"):
        store.client.update_product(
            PRODUCT_ID, ProductUpdate(title="x", image_alts={IMAGE_ID: "y"})
        )
    assert len(store.requests) == 2


def test_waits_for_the_throttle_to_refill(sleeps):
    throttled = {
        "errors": [{"message": "Throttled", "extensions": {"code": "THROTTLED"}}],
        "extensions": {
            "cost": {
                "requestedQueryCost": 500,
                "throttleStatus": {"currentlyAvailable": 200, "restoreRate": 100},
            }
        },
    }
    store = Store(throttled, one(node()))
    store.client.get_product(PRODUCT_ID)
    assert sleeps == [3.0]

    with pytest.raises(ShopError, match="Throttled"):
        Store(throttled, throttled, retries=1).client.get_product(PRODUCT_ID)


def test_retries_server_and_network_errors():
    store = Store(httpx.Response(502), httpx.ConnectError("down"), one(node()))
    assert store.client.get_product(PRODUCT_ID).id == PRODUCT_ID

    with pytest.raises(ShopError, match="network error"):
        Store(httpx.ConnectError("down"), retries=0).client.get_product(PRODUCT_ID)


def test_query_errors_are_not_retried():
    denied = {"errors": [{"message": "Access denied", "extensions": {"code": "ACCESS_DENIED"}}]}
    store = Store(denied)
    with pytest.raises(ShopError, match="Access denied"):
        store.client.get_product(PRODUCT_ID)
    assert len(store.requests) == 1


def test_proposal_goes_into_one_metafield():
    store = Store(mutation("metafieldsSet"))
    store.client.save_proposal(PRODUCT_ID, {"state": "pending"})
    [metafield] = store.body(0)["variables"]["metafields"]
    assert metafield == {
        "ownerId": PRODUCT_ID,
        "namespace": "catalog",
        "key": "content_proposal",
        "type": "json",
        "value": '{"state": "pending"}',
    }
