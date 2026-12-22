"""In-memory store for tests and demos that need no account or network."""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from typing import Any

from .client import OrderReader, ShopClient
from .errors import OrderNotFoundError, ProductNotFoundError, ShopError
from .fixtures import load_orders, load_products
from .types import Order, Product, ProductUpdate


class FakeShop(ShopClient, OrderReader):
    """Holds products and orders in memory; starts from the synthetic fixtures by default.

    Products are copied on the way in and out, so callers can change the store only
    through `update_product`, as with a real one.
    """

    def __init__(
        self, products: Iterable[Product] | None = None, orders: Iterable[Order] | None = None
    ) -> None:
        source = load_products() if products is None else products
        self._products: dict[str, Product] = {}
        handles: set[str] = set()
        for product in source:
            if product.id in self._products or product.handle in handles:
                raise ValueError(f"duplicate product id or handle: {product.handle}")
            self._products[product.id] = product.model_copy(deep=True)
            handles.add(product.handle)
        orders = load_orders() if orders is None else orders
        self._orders = {order.number: order.model_copy(deep=True) for order in orders}
        self.updates: list[tuple[str, ProductUpdate]] = []
        self.proposals: dict[str, dict[str, Any]] = {}

    def list_products(self) -> list[Product]:
        return [product.model_copy(deep=True) for product in self._products.values()]

    def get_product(self, product_id: str) -> Product:
        return self._find(product_id).model_copy(deep=True)

    def get_product_by_handle(self, handle: str) -> Product:
        for product in self._products.values():
            if product.handle == handle:
                return product.model_copy(deep=True)
        raise ProductNotFoundError(f"no product with handle {handle!r}")

    def update_product(self, product_id: str, update: ProductUpdate) -> Product:
        product = self._find(product_id).model_copy(deep=True)
        update = update.model_copy(deep=True)

        alts = update.image_alts or {}
        unknown = alts.keys() - {image.id for image in product.images}
        if unknown:
            raise ShopError(f"{product.handle} has no image {', '.join(sorted(unknown))}")
        for image in product.images:
            image.alt = alts.get(image.id, image.alt)

        for name in ("title", "description_html", "seo", "tags"):
            value = getattr(update, name)
            if value is not None:
                setattr(product, name, value)

        self._products[product_id] = product
        self.updates.append((product_id, update))
        return product.model_copy(deep=True)

    def save_proposal(self, product_id: str, proposal: dict[str, Any]) -> None:
        self._find(product_id)
        self.proposals[product_id] = deepcopy(proposal)

    def get_order(self, number: str) -> Order:
        try:
            return self._orders[number].model_copy(deep=True)
        except KeyError:
            raise OrderNotFoundError(f"no order {number!r}") from None

    def _find(self, product_id: str) -> Product:
        try:
            return self._products[product_id]
        except KeyError:
            raise ProductNotFoundError(f"no product with id {product_id!r}") from None
