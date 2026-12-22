"""The interface every store backend implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from .types import Order, Product, ProductUpdate


class ShopClient(ABC):
    """Read products and write approved content back."""

    @abstractmethod
    def list_products(self) -> list[Product]:
        """All products, in a stable order."""

    @abstractmethod
    def get_product(self, product_id: str) -> Product:
        """One product by id. Raises ProductNotFoundError."""

    @abstractmethod
    def get_product_by_handle(self, handle: str) -> Product:
        """One product by handle, which stays the same across stores, unlike the id.

        Raises ProductNotFoundError.
        """

    @abstractmethod
    def update_product(self, product_id: str, update: ProductUpdate) -> Product:
        """Apply content changes and return the updated product.

        Raises ProductNotFoundError, or ShopError if the update names an unknown image.
        """

    @abstractmethod
    def save_proposal(self, product_id: str, proposal: dict[str, Any]) -> None:
        """Keep a content proposal beside the product, without changing its live content.

        A product holds one proposal; a new one replaces it.
        """


class OrderReader(ABC):
    """Read orders. Kept apart from ShopClient: content tools have no business with them, and
    `ShopifyClient` does not implement it yet."""

    @abstractmethod
    def get_order(self, number: str) -> Order:
        """One order by its number, such as "#3028". Raises OrderNotFoundError.

        This does not check who is asking; the caller must.
        """
