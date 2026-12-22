"""Synthetic catalog of the fictional store Harbor & Pine Interiors."""

from __future__ import annotations

from importlib.resources import files

from pydantic import TypeAdapter

from ..types import Product

_PRODUCTS = TypeAdapter(list[Product])


def load_products() -> list[Product]:
    """Read and validate the 30 sample products."""
    return _PRODUCTS.validate_json(files(__package__).joinpath("products.json").read_bytes())
