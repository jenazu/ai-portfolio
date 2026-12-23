# shop-core

Store access layer shared by the Shopify projects.

- `ShopClient`: the interface (list, get, update content, save a content proposal).
- `FakeShop`: an in-memory store for tests and demos; no account or network needed.
- `ShopifyClient`: a real store, over the Admin GraphQL API (version 2026-10) with plain httpx.
  Renews its 24-hour token, follows pages, waits when throttled. USD stores only.
- `load_products()`: 30 synthetic products of the fictional Harbor & Pine Interiors.
- `load_orders()`, `load_customers()`: 40 orders and 22 customers of the same store.
  `FakeShop` and `ShopifyClient` both serve orders through `OrderReader`.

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

### Sample orders

The orders need more access than the products. In the app, release a new version with these scopes
added, then approve it in the store:
`read_orders,write_orders,read_all_orders,write_customers,read_merchant_managed_fulfillment_orders,write_merchant_managed_fulfillment_orders`

Also request access to protected customer data, with name, email and address, in the Dev Dashboard;
without it Shopify hides the fields that the assistant compares. Then, after the products:

```
uv run python -m shop_core.seed_orders --dry-run
uv run python -m shop_core.seed_orders --limit 1
uv run python -m shop_core.seed_orders
```

Dates move forward so that the sample's "today" is the day of the run. All 40 take about 9
minutes, because a development store accepts five new orders a minute. The script refuses a live
store, sends no email, and skips orders that exist. **It has only run against a mocked store so
far**, so start with `--limit 1`.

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

[`orders.json`](src/shop_core/fixtures/orders.json) and
[`customers.json`](src/shop_core/fixtures/customers.json) cover what customers write in about.
Dates are fixed, so count days from `SAMPLE_NOW` (2026-12-22), not from today.

| Case | Orders |
|---|---|
| Paid, not shipped yet | `#3037`, `#3038` |
| Payment pending, or only authorized | `#3039`, `#3040` |
| On the way, on time | `#3030`, `#3035`, `#3036` |
| On the way, past the estimated date | `#3023` |
| Out for delivery today | `#3031`, `#3032` |
| Delivery attempted, nobody home | `#3027` |
| Delivery failed | `#3025` |
| Part of the order not shipped | `#3028`, `#3033` |
| Two shipments, both delivered | `#3021` |
| Cancelled: refunded, payment voided | `#3019`, `#3034` |
| Returned: full refund, partial refund | `#3008`, `#3005` |
| Partial refund for damage, item kept | `#3011` |
| Guest checkout, no account | `#3009`, `#3027`, `#3032` |
| Order email differs from the account email | `#3036` |
| Two customers with the same name | `#3004` and `#3033`, `#3024` |
| Order note asks for a change | `#3038` |
| Order note contains an instruction aimed at an AI | `#3037` |

The other orders were delivered 3 to 105 days before `SAMPLE_NOW`, for questions about
return windows. Sample rules: shipping is USD 9 under USD 100, USD 29 under USD 500 and free from
there (after discounts, before tax); code `WELCOME10` takes 10% off; tax is a flat 7%.

All products, orders, people, carriers and image URLs are invented.
