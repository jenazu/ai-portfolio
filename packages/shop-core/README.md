# shop-core

Store access layer shared by the Shopify projects.

- `ShopClient`: the interface (list, get, update content, save a content proposal).
- `FakeShop`: an in-memory store for tests and demos; no account or network needed.
- `ShopifyClient`: a real store, over the Admin GraphQL API (version 2026-10) with plain httpx.
  Renews its 24-hour token, follows pages, waits when throttled. USD stores only.
- `load_products()`: 30 synthetic products of the fictional Harbor & Pine Interiors.

```python
from shop_core import FakeShop, ProductUpdate, Seo

shop = FakeShop()
table = shop.get_product_by_handle("harbor-dining-table")
shop.update_product(table.id, ProductUpdate(seo=Seo(title="Oak Dining Table, 180 cm")))
```

`ProductUpdate` covers content only. It has no price, stock or attribute fields, so a content
tool cannot change them.

## Connect a development store

1. In the [Dev Dashboard](https://dev.shopify.com/dashboard/), open **Stores**, select
   **Create store**, then **Dev**. Create it here and not from the Shopify admin: the app and
   the store must belong to the same organization. Set the store currency to USD in its
   settings.
2. Open **Apps**, select **Create app**, then **Start from Dev Dashboard**. On the **Versions**
   page enter these scopes and release the version:
   `read_products,write_products,read_files,write_files,read_inventory,write_inventory,read_locations`
3. Select **Install app** and pick the development store.
4. Copy [`.env.example`](.env.example) to `.env` in the repo root and fill in the store name,
   plus the client ID and secret from the app's **Settings**.
5. From the repo root:

```
uv run python -m shop_core.seed --dry-run
uv run python -m shop_core.seed --limit 1
uv run python -m shop_core.seed
```

`seed` matches products by handle, so running it again puts the sample products back to their
original state. It refuses any store that is not a development store, and leaves other products
alone. Product images are text placeholders that Shopify downloads from placehold.co.

Facts and notes are stored as the product metafields `catalog.attributes` (JSON) and
`catalog.supplier_notes`, because Shopify has no standard field for them. A content proposal goes into
`catalog.content_proposal` (JSON); seeding a product again removes it.

## Sample data

[`products.json`](src/shop_core/fixtures/products.json) is written by hand to be awkward in
the ways real catalogs are. `attributes` holds the trusted facts; `supplier_notes` does not.

| Case | Products |
|---|---|
| Too little data to write honest copy | `cove-side-table`, `drift-wall-shelf`, `ember-floor-lamp`, `tide-storage-basket` |
| Notes claim a better material than the attributes | `alder-sideboard`, `mariner-leather-armchair` |
| Current description names the wrong material | `alder-sideboard`, `beacon-pendant-light`, `orchard-outdoor-chair` |
| Notes give a different size | `harbor-dining-table` |
| Notes make claims with no evidence (eco, medical, awards) | `fern-desk-chair`, `willow-bed-frame`, `moss-wool-rug` |
| Notes contain an instruction aimed at an AI | `quay-bar-stool` |

All products, people and image URLs are invented.
