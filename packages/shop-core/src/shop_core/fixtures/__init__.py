"""Synthetic data of the fictional store Harbor & Pine Interiors."""

from __future__ import annotations

from datetime import UTC, datetime
from importlib.resources import files

from pydantic import TypeAdapter

from ..types import Customer, Order, Product

# The moment the sample orders describe. Their dates are fixed, so anything that counts days
# (return windows, late parcels) must use this as "now" to give the same answer every time.
SAMPLE_NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)

_PRODUCTS = TypeAdapter(list[Product])
_CUSTOMERS = TypeAdapter(list[Customer])
_ORDERS = TypeAdapter(list[Order])


def load_products() -> list[Product]:
    """Read and validate the 30 sample products."""
    return _PRODUCTS.validate_json(_read("products.json"))


def load_customers() -> list[Customer]:
    """Read and validate the sample customers."""
    return _CUSTOMERS.validate_json(_read("customers.json"))


def load_orders() -> list[Order]:
    """Read and validate the 40 sample orders, oldest first."""
    return _ORDERS.validate_json(_read("orders.json"))


def _read(name: str) -> bytes:
    return files(__package__).joinpath(name).read_bytes()
