"""shop-core: one interface to a store: Shopify, or an offline fake for tests and demos."""

from .client import OrderReader, ShopClient
from .errors import OrderNotFoundError, ProductNotFoundError, ShopConfigError, ShopError
from .fake import FakeShop
from .fixtures import SAMPLE_NOW, load_customers, load_orders, load_products
from .settings import ShopifySettings
from .shopify import ShopifyClient
from .types import (
    Address,
    Customer,
    Order,
    OrderLine,
    Product,
    ProductImage,
    ProductUpdate,
    ProductVariant,
    Refund,
    Seo,
    Shipment,
    ShippedItem,
)

__all__ = [
    "SAMPLE_NOW",
    "Address",
    "Customer",
    "FakeShop",
    "Order",
    "OrderLine",
    "OrderNotFoundError",
    "OrderReader",
    "Product",
    "ProductImage",
    "ProductNotFoundError",
    "ProductUpdate",
    "ProductVariant",
    "Refund",
    "Seo",
    "Shipment",
    "ShippedItem",
    "ShopClient",
    "ShopConfigError",
    "ShopError",
    "ShopifyClient",
    "ShopifySettings",
    "load_customers",
    "load_orders",
    "load_products",
]
