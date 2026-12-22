"""shop-core: one interface to a store: Shopify, or an offline fake for tests and demos."""

from .client import ShopClient
from .errors import ProductNotFoundError, ShopConfigError, ShopError
from .fake import FakeShop
from .fixtures import load_products
from .settings import ShopifySettings
from .shopify import ShopifyClient
from .types import Product, ProductImage, ProductUpdate, ProductVariant, Seo

__all__ = [
    "FakeShop",
    "Product",
    "ProductImage",
    "ProductNotFoundError",
    "ProductUpdate",
    "ProductVariant",
    "Seo",
    "ShopClient",
    "ShopConfigError",
    "ShopError",
    "ShopifyClient",
    "ShopifySettings",
    "load_products",
]
