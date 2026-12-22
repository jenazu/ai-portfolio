"""Turn approved content into a store update, and notice when the product has moved on."""

from __future__ import annotations

from shop_core import Product, ProductUpdate, Seo

from .prompts import product_facts
from .schemas import ProductContent


def build_update(product: Product, content: ProductContent) -> ProductUpdate:
    """The store update for `content`.

    Tags are only added: collections and discounts may depend on the ones already there.
    """
    have = {tag.casefold() for tag in product.tags}
    return ProductUpdate(
        description_html=content.description_html,
        seo=Seo(title=content.seo_title, description=content.meta_description),
        tags=[*product.tags, *(tag for tag in content.tags if tag.casefold() not in have)],
        image_alts={
            image.id: alt for image, alt in zip(product.images, content.image_alts, strict=True)
        },
    )


def changed_fields(before: Product, now: Product, update: ProductUpdate) -> list[str]:
    """What changed in the store since the content was written.

    A field that already holds the proposed value does not count, so an approval that failed
    halfway can be repeated. Price, stock and status do not matter to the copy.
    """
    changed = []
    if product_facts(before) != product_facts(now) or before.supplier_notes != now.supplier_notes:
        changed.append("product data")
    if now.description_html not in (before.description_html, update.description_html):
        changed.append("description")
    if now.seo not in (before.seo, update.seo):
        changed.append("SEO text")
    if set(now.tags) not in (set(before.tags), set(update.tags or [])):
        changed.append("tags")
    alts = update.image_alts or {}
    if [image.id for image in now.images] != [image.id for image in before.images] or any(
        new.alt not in (old.alt, alts.get(new.id))
        for old, new in zip(before.images, now.images, strict=False)
    ):
        changed.append("images")
    return changed
