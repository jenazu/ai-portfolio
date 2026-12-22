"""Load the synthetic products into a development store.

`uv run python -m shop_core.seed [--dry-run] [--limit N]`

Products are matched by handle, so a second run puts the 30 products back to their original
state, including any content or metafield changed since. Other products are not touched.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Any
from urllib.parse import quote_plus

from .errors import ShopError
from .fixtures import load_products
from .shopify import (
    ATTRIBUTES_KEY,
    DEFAULT_OPTION,
    DEFAULT_VARIANT,
    METAFIELD_NAMESPACE,
    SUPPLIER_NOTES_KEY,
    ShopifyClient,
)
from .types import Product, ProductImage

_SIZED_TYPES = {"Beds", "Rugs"}

STORE_INFO = """
query StoreInfo {
  shop { name currencyCode plan { partnerDevelopment } }
  location { id }
}
"""

SET_PRODUCT = """
mutation SetProduct($identifier: ProductSetIdentifiers, $input: ProductSetInput!) {
  productSet(identifier: $identifier, input: $input, synchronous: true) {
    product { id }
    userErrors { field message }
  }
}
"""


def seed(
    client: ShopifyClient, products: list[Product], *, dry_run: bool = False
) -> list[tuple[str, str]]:
    """Create or reset each product. Returns (handle, "created" | "reset") pairs."""
    info = client.graphql(STORE_INFO)
    shop = info["shop"]
    if not shop["plan"]["partnerDevelopment"]:
        raise ShopError(f"{shop['name']} is not a development store; refusing to seed it")
    if shop["currencyCode"] != "USD":
        raise ShopError(
            f"{shop['name']} uses {shop['currencyCode']}; set the store currency to USD first"
        )
    if info["location"] is None:
        raise ShopError(f"{shop['name']} has no primary location to hold stock")

    in_store = {product.handle: product for product in client.list_products()}
    done: list[tuple[str, str]] = []
    for product in products:
        current = in_store.get(product.handle)
        if not dry_run:
            client.mutate(
                SET_PRODUCT,
                {
                    "identifier": {"id": current.id} if current else None,
                    "input": product_set_input(
                        product,
                        location_id=info["location"]["id"],
                        existing_images=current.images if current else [],
                    ),
                },
            )
        done.append((product.handle, "reset" if current else "created"))
        print(f"{done[-1][1]:8}{product.handle}")
    return done


def product_set_input(
    product: Product, *, location_id: str, existing_images: list[ProductImage]
) -> dict[str, Any]:
    """The full state of one product. productSet removes list items that are left out."""
    if len(product.variants) == 1:
        option, names = DEFAULT_OPTION, [DEFAULT_VARIANT]
    else:
        option = "Size" if product.product_type in _SIZED_TYPES else "Color"
        names = [variant.title for variant in product.variants]
    return {
        "handle": product.handle,
        "title": product.title,
        "productType": product.product_type,
        "vendor": product.vendor,
        "status": product.status.upper(),
        "descriptionHtml": product.description_html,
        # productSet clears a field with null; it rejects "" once the product has SEO text.
        "seo": {
            "title": product.seo.title or None,
            "description": product.seo.description or None,
        },
        "tags": product.tags,
        "productOptions": [{"name": option, "values": [{"name": name} for name in names]}],
        "variants": [
            {
                "optionValues": [{"optionName": option, "name": name}],
                "sku": variant.sku,
                "price": str(variant.price_usd),
                "inventoryItem": {"tracked": True},
                "inventoryQuantities": [
                    {
                        "locationId": location_id,
                        "name": "available",
                        "quantity": variant.inventory,
                    }
                ],
            }
            for name, variant in zip(names, product.variants, strict=True)
        ],
        "files": _files(product, existing_images),
        "metafields": [
            {
                "namespace": METAFIELD_NAMESPACE,
                "key": ATTRIBUTES_KEY,
                "type": "json",
                "value": json.dumps(product.attributes),
            },
            # Shopify rejects blank metafield values.
            *(
                [
                    {
                        "namespace": METAFIELD_NAMESPACE,
                        "key": SUPPLIER_NOTES_KEY,
                        "type": "multi_line_text_field",
                        "value": product.supplier_notes,
                    }
                ]
                if product.supplier_notes
                else []
            ),
        ],
    }


def _files(product: Product, existing: list[ProductImage]) -> list[dict[str, str]]:
    """Reuse images already in the store, so that a rerun does not upload them again."""
    if len(existing) == len(product.images):
        return [
            {"id": old.id, "alt": image.alt}
            for old, image in zip(existing, product.images, strict=True)
        ]
    return [
        {
            "originalSource": placeholder_url(f"{product.title} {number}"),
            "contentType": "IMAGE",
            "alt": image.alt,
        }
        for number, image in enumerate(product.images, start=1)
    ]


def placeholder_url(text: str) -> str:
    """The fixtures' image URLs are invented, and Shopify has to download a real file."""
    return f"https://placehold.co/1000x1000.png?text={quote_plus(text)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m shop_core.seed", description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="read the store, change nothing")
    parser.add_argument("--limit", type=int, help="only the first N products")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        client = ShopifyClient()
        done = seed(client, load_products()[: args.limit], dry_run=args.dry_run)
    except ShopError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"{len(done)} products{' (dry run, nothing changed)' if args.dry_run else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
