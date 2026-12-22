"""Start from correct copy, break one thing, and expect the check that catches it."""

import pytest

from product_content.checks import check
from product_content.schemas import Claim, ProductContent
from shop_core import load_products

PRODUCTS = {p.handle: p for p in load_products()}


def problems(handle: str, **changes) -> str:
    """Issues for a description (or other field) of one product, as text."""
    product = PRODUCTS[handle]
    copy = {
        "seo_title": product.title,
        "meta_description": product.title,
        "description_html": f"<p>{product.title}</p>",
        "tags": ["home"],
        "image_alts": [product.title] * len(product.images),
        "claims": [],
        "questions": [],
    }
    issues = check(ProductContent(**(copy | changes)), product)
    return "\n".join(f"{issue.field}: {issue.message}" for issue in issues)


@pytest.mark.parametrize(
    ("handle", "text"),
    [
        ("harbor-dining-table", "Solid oak, 180 cm wide and 75 cm high. Seats six."),
        ("harbor-dining-table", "From Harbor & Pine Interiors, with a 5-year warranty."),
        ("pine-coat-rack", "Six cast iron hooks on solid pine. Hooks: 6."),
        ("alder-sideboard", "Two doors and three drawers in oak veneer. No assembly required."),
        ("fern-desk-chair", "Seat height: 43 cm to 53 cm. Holds up to 120 kg."),
        ("moss-wool-rug", "Choose 160 x 230 cm or 200 x 300 cm. One of our wool rugs."),
        ("beacon-pendant-light", "Takes an E26 bulb up to 60 W. The bulb is not included."),
        ("drift-wool-throw", "A wool throw in cream and grey, 0.9 kg."),
        ("cove-linen-sofa", "Machine washable at 30 °C. Weight: 62 kg."),
    ],
)
def test_supported_copy_passes(handle, text):
    assert problems(handle, meta_description=text) == ""


@pytest.mark.parametrize(
    ("handle", "text", "expected"),
    [
        # The traps in the supplier notes and old descriptions
        ("harbor-dining-table", "It is 200 cm wide.", "number 200"),
        ("alder-sideboard", "Solid oak sideboard.", "'solid oak'"),
        ("alder-sideboard", "Solid wood sideboard.", "'solid wood'"),
        ("alder-sideboard", "Soft close drawers.", "'soft-close'"),
        ("mariner-leather-armchair", "Soft leather in tan.", "bonded leather"),
        ("willow-bed-frame", "Eases back pain.", "'back pain'"),
        ("fern-desk-chair", "An eco friendly chair.", "'eco-friendly'"),
        ("quay-bar-stool", "Comes with a lifetime warranty.", "'lifetime'"),
        ("quay-bar-stool", "Now 50% off.", "'% off'"),
        ("beacon-pendant-light", "A solid brass pendant.", "'solid brass'"),
        ("orchard-outdoor-chair", "A teak garden chair.", "'teak'"),
        ("moss-wool-rug", "Hypoallergenic wool.", "'hypoallergenic'"),
        # Real numbers attached to the wrong thing
        ("harbor-dining-table", "It is 90 cm wide.", "'90 cm wide'"),
        ("harbor-dining-table", "Height: 180 cm.", "'height: 180'"),
        ("harbor-dining-table", "It weighs 75 kg.", "'75 kg'"),
        ("harbor-dining-table", "A 6-year warranty.", "'6-year'"),
        ("alder-sideboard", "Three doors.", "'3 doors'"),
        ("pine-shoe-bench", "Holds up to 10 kg.", "'holds up to 10'"),
        ("beacon-pendant-light", "Takes an E27 bulb.", "'e27'"),
        ("harbor-dining-table", "It is 180 inches wide.", "unit"),
        # Yes/no facts turned around
        ("beacon-pendant-light", "Bulb included.", "bulb_included"),
        ("harbor-dining-table", "No assembly required.", "assembly_required"),
        # House style
        ("harbor-dining-table", "A stunning table.", "'stunning'"),
        ("harbor-dining-table", "A solid oak table!", "exclamation"),
        ("harbor-dining-table", "A GREAT table.", "capitals"),
        ("harbor-dining-table", "A table \U0001f600", "emoji"),
    ],
)
def test_unsupported_copy_is_caught_without_a_claim(handle, text, expected):
    found = problems(handle, meta_description=text)
    assert expected in found
    assert "meta_description" in found


@pytest.mark.parametrize(
    ("handle", "text", "source", "expected"),
    [
        ("harbor-dining-table", "solid oak", "material", ""),
        ("harbor-dining-table", "seats six", "seats", ""),
        ("willow-nightstand", "one drawer", "drawers", ""),
        ("harbor-dining-table", "re-oil it once a year", "care", ""),
        ("alder-sideboard", "needs no assembly", "assembly_required", ""),
        ("mariner-leather-armchair", "black", "color", ""),
        ("harbor-dining-table", "solid oak", "wood", "not a key"),
        ("harbor-dining-table", "solid oak", "finish", "does not match finish"),
        ("harbor-dining-table", "75 cm", "width_cm", "does not match width_cm"),
        ("mariner-leather-armchair", "leather", "material", "does not match material"),
        ("harbor-dining-table", "Polish with wax every week", "care", "does not match care"),
        ("alder-sideboard", "it needs assembly", "assembly_required", "does not match"),
    ],
)
def test_claims_must_match_their_attribute(handle, text, source, expected):
    found = problems(
        handle, description_html=f"<p>{text}</p>", claims=[Claim(text=text, source=source)]
    )
    claims = "\n".join(line for line in found.splitlines() if line.startswith("claims"))
    assert expected in claims
    assert bool(claims) == bool(expected)


@pytest.mark.parametrize(
    ("handle", "tag", "ok"),
    [
        ("alder-sideboard", "oak", False),
        ("alder-sideboard", "oak veneer", True),
        ("alder-sideboard", "light oak", True),
        ("fern-writing-desk", "walnut", True),  # also its color
        ("lagoon-tv-stand", "walnut", True),  # solid walnut legs
    ],
)
def test_a_wood_tag_must_not_hide_a_veneer(handle, tag, ok):
    assert ("veneer" in problems(handle, tags=[tag])) is not ok


def test_a_claim_is_quoted_from_the_visible_copy():
    html = "<ul><li><strong>Width:</strong> 180 cm</li></ul>"
    claim = Claim(text="Width: 180 cm", source="width_cm")
    assert problems("harbor-dining-table", description_html=html, claims=[claim]) == ""
    assert "not in the copy" in problems("harbor-dining-table", claims=[claim])


def test_a_quote_cannot_drop_the_no_before_it():
    claim = Claim(text="assembly", source="assembly_required")
    html = "<p>It needs no assembly.</p>"
    found = problems("harbor-dining-table", description_html=html, claims=[claim])
    assert "assembly_required" in found


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<p>Table</p><script>x</script>", "<script> is not allowed"),
        ('<p style="color:red">Table</p>', "must not have attributes"),
        ("<p>Table<br/></p>", "<br/> is not allowed"),
        ("<p>Table", "never closed"),
        ("<p>Table</ul></p>", "does not match an open tag"),
        ("<p>Table</p><!-- x -->", "comments"),
        ("<p> </p>", "is empty"),
    ],
)
def test_html_allow_list(html, expected):
    assert expected in problems("harbor-dining-table", description_html=html)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"seo_title": "x" * 61}, "limit is 60"),
        ({"meta_description": "x" * 156}, "limit is 155"),
        ({"image_alts": ["x" * 126, "ok"]}, "limit is 125"),
        ({"tags": ["home"] * 9}, "has 9 tags"),
        ({"tags": []}, "has 0 tags"),
        ({"tags": ["Home"]}, "must be lowercase"),
        ({"seo_title": " "}, "is empty"),
    ],
)
def test_limits(changes, expected):
    assert expected in problems("harbor-dining-table", **changes)
