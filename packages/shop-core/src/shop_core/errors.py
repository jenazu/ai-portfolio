"""Errors raised by every ShopClient implementation."""


class ShopError(Exception):
    """Base class for store access errors."""


class ShopConfigError(ShopError):
    """The connection settings are missing, or the store refused them."""


class ProductNotFoundError(ShopError):
    """The store has no product with this id or handle."""


class OrderNotFoundError(ShopError):
    """The store has no order with this number."""
