"""ShopClient for a real store, over the Shopify Admin GraphQL API and plain httpx.

Authentication is the client credentials grant: the app's client id and secret are exchanged
for a token that lasts 24 hours. It works only when the app and the store belong to the same
Shopify organization.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from typing import Any

import httpx
from pydantic import ValidationError

from .client import OrderReader, ShopClient
from .errors import OrderNotFoundError, ProductNotFoundError, ShopConfigError, ShopError
from .settings import ShopifySettings
from .types import Order, Product, ProductUpdate

logger = logging.getLogger("shop_core")

# Shopify has no field for free-form product facts, so they live in two product metafields.
METAFIELD_NAMESPACE = "catalog"
ATTRIBUTES_KEY = "attributes"
SUPPLIER_NOTES_KEY = "supplier_notes"
PROPOSAL_KEY = "content_proposal"

# Shopify's names for the single variant of a product without options.
DEFAULT_OPTION = "Title"
DEFAULT_VARIANT = "Default Title"

_PAGE_SIZE = 25
_RETRYABLE = {429, 500, 502, 503, 504}
_MAX_WAIT_S = 30.0
_TOKEN_MARGIN_S = 300.0

_PRODUCT_FIELDS = f"""
fragment ProductFields on Product {{
  id handle title productType vendor status descriptionHtml tags
  seo {{ title description }}
  variants(first: 100) {{
    nodes {{ sku title price inventoryQuantity }}
    pageInfo {{ hasNextPage }}
  }}
  media(first: 50) {{
    nodes {{ __typename id alt ... on MediaImage {{ image {{ url }} }} }}
    pageInfo {{ hasNextPage }}
  }}
  attributes: metafield(namespace: "{METAFIELD_NAMESPACE}", key: "{ATTRIBUTES_KEY}") {{ value }}
  supplierNotes: metafield(namespace: "{METAFIELD_NAMESPACE}", key: "{SUPPLIER_NOTES_KEY}") {{
    value
  }}
}}
"""

LIST_PRODUCTS = (
    """
query ListProducts($first: Int!, $after: String) {
  shop { currencyCode }
  products(first: $first, after: $after, sortKey: ID) {
    nodes { ...ProductFields }
    pageInfo { hasNextPage endCursor }
  }
}
"""
    + _PRODUCT_FIELDS
)

GET_PRODUCT = (
    """
query GetProduct($identifier: ProductIdentifierInput!) {
  shop { currencyCode }
  product: productByIdentifier(identifier: $identifier) { ...ProductFields }
}
"""
    + _PRODUCT_FIELDS
)

# `name` is a search, not an exact match, so the caller compares the result.
# `processedAt` is when the buyer ordered; `createdAt` differs for imported orders.
FIND_ORDER = """
query FindOrder($query: String!) {
  shop { currencyCode }
  orders(first: 5, query: $query) {
    nodes {
      id name processedAt email note displayFinancialStatus cancelledAt cancelReason
      customer { id }
      cancellation { staffNote }
      totalDiscountsSet { shopMoney { amount } }
      totalShippingPriceSet { shopMoney { amount } }
      totalTaxSet { shopMoney { amount } }
      shippingAddress { name address1 address2 city provinceCode zip countryCodeV2 }
      lineItems(first: 100) {
        nodes {
          id sku title variantTitle quantity
          originalUnitPriceSet { shopMoney { amount } }
        }
        pageInfo { hasNextPage }
      }
      fulfillments(first: 50) {
        status displayStatus createdAt inTransitAt deliveredAt estimatedDeliveryAt
        trackingInfo(first: 1) { company number }
        fulfillmentLineItems(first: 50) { nodes { quantity lineItem { id } } }
      }
      refunds(first: 50) { processedAt note totalRefundedSet { shopMoney { amount } } }
    }
  }
}
"""

_FINANCIAL = {"PARTIALLY_PAID": "pending", "EXPIRED": "voided"}  # the rest keep their name
_SHIPMENT = {
    "OUT_FOR_DELIVERY": "out_for_delivery",
    "ATTEMPTED_DELIVERY": "attempted_delivery",
    "DELIVERED": "delivered",
    "PICKED_UP": "delivered",
    "FAILURE": "failure",
    "NOT_DELIVERED": "failure",
}  # anything else has left the warehouse and not arrived: in_transit

UPDATE_PRODUCT = """
mutation UpdateProduct($product: ProductUpdateInput!) {
  productUpdate(product: $product) {
    product { id }
    userErrors { field message }
  }
}
"""

UPDATE_FILES = """
mutation UpdateFiles($files: [FileUpdateInput!]!) {
  fileUpdate(files: $files) {
    files { id }
    userErrors { field message }
  }
}
"""

SET_METAFIELDS = """
mutation SetMetafields($metafields: [MetafieldsSetInput!]!) {
  metafieldsSet(metafields: $metafields) {
    metafields { id }
    userErrors { field message }
  }
}
"""


class ShopifyClient(ShopClient, OrderReader):
    def __init__(
        self,
        settings: ShopifySettings | None = None,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or ShopifySettings()
        shop = self.settings.shopify_shop.strip().lower().removesuffix(".myshopify.com")
        secret = self.settings.shopify_client_secret.get_secret_value()
        if not (shop and self.settings.shopify_client_id and secret):
            raise ShopConfigError(
                "set SHOPIFY_SHOP, SHOPIFY_CLIENT_ID and SHOPIFY_CLIENT_SECRET in .env"
            )
        # The secret is sent to this host, so accept nothing but a plain store name.
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", shop):
            raise ShopConfigError("SHOPIFY_SHOP must look like my-store or my-store.myshopify.com")
        self.domain = f"{shop}.myshopify.com"
        self._base_url = f"https://{self.domain}/admin"
        self._http = http_client or httpx.Client(timeout=self.settings.shopify_timeout_s)
        self._token: str | None = None
        self._token_expires = 0.0

    # --- ShopClient ---

    def list_products(self) -> list[Product]:
        products: list[Product] = []
        after: str | None = None
        while True:
            data = self.graphql(LIST_PRODUCTS, {"first": _PAGE_SIZE, "after": after})
            _require_usd(data)
            page = data["products"]
            products += [parse_product(node) for node in page["nodes"]]
            if not page["pageInfo"]["hasNextPage"]:
                return products
            after = page["pageInfo"]["endCursor"]

    def get_product(self, product_id: str) -> Product:
        # Shopify answers a malformed id with a query error, not with "not found".
        if not re.fullmatch(r"gid://shopify/Product/\d+", product_id):
            raise ProductNotFoundError(f"no product with id {product_id!r}")
        return self._get({"id": product_id})

    def get_product_by_handle(self, handle: str) -> Product:
        return self._get({"handle": handle})

    def update_product(self, product_id: str, update: ProductUpdate) -> Product:
        """Apply content changes and return the updated product.

        Alt text and the other fields need two separate mutations. Alt text goes first: it can
        fail while Shopify still processes an image, and then nothing else has changed.
        """
        current = self.get_product(product_id)

        alts = update.image_alts or {}
        unknown = alts.keys() - {image.id for image in current.images}
        if unknown:
            raise ShopError(f"{current.handle} has no image {', '.join(sorted(unknown))}")
        if alts:
            files = [{"id": image_id, "alt": alt} for image_id, alt in alts.items()]
            self.mutate(UPDATE_FILES, {"files": files})

        fields: dict[str, Any] = {
            "title": update.title,
            "descriptionHtml": update.description_html,
            "seo": update.seo.model_dump() if update.seo else None,
            "tags": update.tags,
        }
        fields = {name: value for name, value in fields.items() if value is not None}
        if fields:
            self.mutate(UPDATE_PRODUCT, {"product": {"id": product_id, **fields}})
        return self.get_product(product_id)

    def save_proposal(self, product_id: str, proposal: dict[str, Any]) -> None:
        metafield = {
            "ownerId": product_id,
            "namespace": METAFIELD_NAMESPACE,
            "key": PROPOSAL_KEY,
            "type": "json",
            "value": json.dumps(proposal),
        }
        self.mutate(SET_METAFIELDS, {"metafields": [metafield]})

    def get_order(self, number: str) -> Order:
        """Needs the scope `read_orders`, which covers the last 60 days; older orders also need
        `read_all_orders`. Shopify returns no email without access to protected customer data.
        """
        if not re.fullmatch(r"#\d+", number):
            raise OrderNotFoundError(f"no order {number!r}")
        data = self.graphql(FIND_ORDER, {"query": f"name:'{number}'"})
        _require_usd(data)
        for node in data["orders"]["nodes"]:
            if node["name"] == number:
                return parse_order(node)
        raise OrderNotFoundError(f"no order {number!r}")

    def _get(self, identifier: dict[str, str]) -> Product:
        data = self.graphql(GET_PRODUCT, {"identifier": identifier})
        _require_usd(data)
        if data["product"] is None:
            [(kind, value)] = identifier.items()
            raise ProductNotFoundError(f"no product with {kind} {value!r}")
        return parse_product(data["product"])

    # --- Transport ---

    def mutate(self, mutation: str, variables: dict[str, Any]) -> dict[str, Any]:
        """Run a document holding one mutation; raise ShopError if it reports user errors."""
        [payload] = self.graphql(mutation, variables).values()
        if payload["userErrors"]:
            details = "; ".join(
                f"{'.'.join(error['field'] or ['input'])}: {error['message']}"
                for error in payload["userErrors"]
            )
            raise ShopError(f"Shopify rejected the change: {details}")
        return payload

    def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run a query and return its `data`.

        Retries on network errors, 5xx and throttling, so a mutation passed here must be safe
        to run twice.
        """
        url = f"{self._base_url}/api/{self.settings.shopify_api_version}/graphql.json"
        body = {"query": query, "variables": variables or {}}
        refreshed = False
        attempt = 0
        while True:
            token = self._access_token()
            resp = self._send(url, json=body, headers={"X-Shopify-Access-Token": token})
            if resp.status_code == 401 and not refreshed:
                self._token = None  # revoked early, for example after new scopes were approved
                refreshed = True
                continue
            if resp.status_code != 200:
                raise ShopError(f"Shopify API error {resp.status_code}: {resp.text[:300]}")
            result = resp.json()
            errors = result.get("errors")
            if not errors:
                return result["data"]
            if not _is_throttled(errors) or attempt >= self.settings.shopify_max_retries:
                raise ShopError(f"Shopify query failed: {_error_text(errors)}")
            attempt += 1
            delay = _throttle_delay(result)
            logger.warning("shopify throttled, waiting %.1fs", delay)
            time.sleep(delay)

    def _access_token(self) -> str:
        if self._token is None or time.monotonic() >= self._token_expires:
            resp = self._send(
                f"{self._base_url}/oauth/access_token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.settings.shopify_client_id,
                    "client_secret": self.settings.shopify_client_secret.get_secret_value(),
                },
            )
            if resp.status_code != 200:
                raise ShopConfigError(
                    f"Shopify refused the app credentials ({resp.status_code}): "
                    f"{_oauth_error(resp.text)}"
                )
            grant = resp.json()
            self._token = grant["access_token"]
            self._token_expires = time.monotonic() + grant["expires_in"] - _TOKEN_MARGIN_S
        return self._token

    def _send(self, url: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(self.settings.shopify_max_retries + 1):
            last = attempt == self.settings.shopify_max_retries
            delay = min(2.0**attempt, _MAX_WAIT_S)
            try:
                resp = self._http.post(url, **kwargs)
            except httpx.TransportError as exc:
                if last:
                    raise ShopError(f"network error calling Shopify: {exc}") from exc
                logger.warning("shopify network error, retrying in %.0fs", delay)
            else:
                if resp.status_code not in _RETRYABLE or last:
                    return resp
                logger.warning("shopify status=%d, retrying in %.0fs", resp.status_code, delay)
            time.sleep(delay)
        raise AssertionError("unreachable")

    def close(self) -> None:
        self._http.close()


def parse_product(node: dict[str, Any]) -> Product:
    """Map a `ProductFields` node onto the platform-independent Product."""
    handle = node["handle"]
    for name in ("variants", "media"):
        if node[name]["pageInfo"]["hasNextPage"]:
            logger.warning("%s has more %s than one page; the rest are ignored", handle, name)
    seo = node["seo"]
    attributes, notes = node["attributes"], node["supplierNotes"]
    try:
        return Product.model_validate(
            {
                "id": node["id"],
                "handle": handle,
                "title": node["title"],
                "product_type": node["productType"],
                "vendor": node["vendor"],
                "status": node["status"].lower(),
                "description_html": node["descriptionHtml"],
                "seo": {"title": seo["title"] or "", "description": seo["description"] or ""},
                "tags": node["tags"],
                "variants": [
                    {
                        "sku": v["sku"] or "",
                        "title": "Default" if v["title"] == DEFAULT_VARIANT else v["title"],
                        "price_usd": v["price"],
                        # Oversold stock is negative in Shopify: nothing is available.
                        "inventory": max(v["inventoryQuantity"] or 0, 0),
                    }
                    for v in node["variants"]["nodes"]
                ],
                "images": [
                    {
                        "id": m["id"],
                        # No image yet while Shopify is still processing the upload.
                        "url": m["image"]["url"] if m["image"] else "",
                        "alt": m["alt"] or "",
                    }
                    for m in node["media"]["nodes"]
                    if m["__typename"] == "MediaImage"
                ],
                "attributes": json.loads(attributes["value"]) if attributes else {},
                "supplier_notes": notes["value"] if notes else "",
            }
        )
    except ValidationError as exc:
        raise ShopError(f"cannot read product {handle}: {exc}") from exc


def parse_order(node: dict[str, Any]) -> Order:
    """Map a `FindOrder` node onto the platform-independent Order."""
    number = node["name"]
    lines = node["lineItems"]["nodes"]
    if node["lineItems"]["pageInfo"]["hasNextPage"]:
        logger.warning("%s has more lines than one page; the rest are ignored", number)
    # Order code tells lines apart by SKU, but a store may leave it out or sell it on two lines.
    counts = Counter(line["sku"] for line in lines)
    skus = {
        line["id"]: line["sku"] if line["sku"] and counts[line["sku"]] == 1 else line["id"]
        for line in lines
    }
    address = node["shippingAddress"] or {}
    street = " ".join(filter(None, [address.get("address1"), address.get("address2")]))
    cancellation = node["cancellation"] or {}
    status = node["displayFinancialStatus"] or "PENDING"
    try:
        return Order.model_validate(
            {
                "id": node["id"],
                "number": number,
                "created_at": node["processedAt"],
                "email": node["email"] or "",
                "customer_id": node["customer"]["id"] if node["customer"] else None,
                "lines": [
                    {
                        "sku": skus[line["id"]],
                        "title": line["title"],
                        "variant_title": line["variantTitle"] or "Default",
                        "quantity": line["quantity"],
                        "unit_price_usd": _amount(line["originalUnitPriceSet"]),
                    }
                    for line in lines
                ],
                "discount_usd": _amount(node["totalDiscountsSet"]),
                "shipping_usd": _amount(node["totalShippingPriceSet"]),
                "tax_usd": _amount(node["totalTaxSet"]),
                "financial_status": _FINANCIAL.get(status, status.lower()),
                "cancelled_at": node["cancelledAt"],
                "cancel_reason": cancellation.get("staffNote")
                or (node["cancelReason"] or "").lower(),
                "shipments": [
                    _shipment(f, skus)
                    for f in node["fulfillments"]
                    if f["status"] not in ("CANCELLED", "ERROR", "FAILURE")
                    and f["fulfillmentLineItems"]["nodes"]
                ],
                "refunds": [
                    {
                        "created_at": refund["processedAt"],
                        "amount_usd": _amount(refund["totalRefundedSet"]),
                        "reason": refund["note"] or "",
                    }
                    for refund in node["refunds"]
                    if float(_amount(refund["totalRefundedSet"])) > 0
                ],
                "shipping_address": {
                    "name": address.get("name") or "",
                    "street": street,
                    "city": address.get("city") or "",
                    "state": address.get("provinceCode") or "",
                    "postal_code": address.get("zip") or "",
                    "country": address.get("countryCodeV2") or "",
                },
                "note": node["note"] or "",
            }
        )
    except ValidationError as exc:
        # The input values are left out: they are a customer's data, and this text gets logged.
        problems = exc.errors(include_input=False, include_url=False)
        raise ShopError(f"cannot read order {number}: {problems}") from None


def _shipment(node: dict[str, Any], skus: dict[str, str]) -> dict[str, Any]:
    tracking = node["trackingInfo"][0] if node["trackingInfo"] else {}
    return {
        "shipped_at": node["inTransitAt"] or node["createdAt"],
        "status": _SHIPMENT.get(node["displayStatus"], "in_transit"),
        "carrier": tracking.get("company") or "",
        "tracking_number": tracking.get("number") or "",
        "estimated_delivery_at": node["estimatedDeliveryAt"],
        "delivered_at": node["deliveredAt"],
        "items": [
            {"sku": skus[item["lineItem"]["id"]], "quantity": item["quantity"]}
            for item in node["fulfillmentLineItems"]["nodes"]
            if item["quantity"] and item["lineItem"]["id"] in skus
        ],
    }


def _amount(money: dict[str, Any] | None) -> str:
    return money["shopMoney"]["amount"] if money else "0"


def _require_usd(data: dict[str, Any]) -> None:
    currency = data["shop"]["currencyCode"]
    if currency != "USD":
        raise ShopConfigError(f"the store sells in {currency}; shop-core supports USD stores only")


def _is_throttled(errors: Any) -> bool:
    return isinstance(errors, list) and any(
        error.get("extensions", {}).get("code") == "THROTTLED" for error in errors
    )


def _throttle_delay(result: dict[str, Any]) -> float:
    """Seconds until the bucket holds enough points for this query."""
    try:
        cost = result["extensions"]["cost"]
        status = cost["throttleStatus"]
        missing = cost["requestedQueryCost"] - status["currentlyAvailable"]
        return min(max(missing / status["restoreRate"], 1.0), _MAX_WAIT_S)
    except (KeyError, TypeError, ZeroDivisionError):
        return 1.0


def _error_text(errors: Any) -> str:
    if isinstance(errors, list):
        return "; ".join(error.get("message", "unknown error") for error in errors)
    return str(errors)


def _oauth_error(text: str) -> str:
    """The token endpoint may answer with a whole HTML page; keep only the message."""
    match = re.search(r"Oauth error [^<\n]*", text)
    return match.group().strip() if match else text[:300]
