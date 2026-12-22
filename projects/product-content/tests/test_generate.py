import json

import pytest

from llm_core import CostTracker, FakeLLM
from product_content.dry_run import template_llm
from product_content.generate import CONTENT_SCHEMA, GenerationError, generate
from product_content.prompts import product_facts, render_product, system_prompt
from shop_core import load_products

PRODUCTS = {p.handle: p for p in load_products()}
TABLE = PRODUCTS["harbor-dining-table"]  # two images

THIN = {
    "cove-side-table": ["material", "dimensions"],
    "drift-wall-shelf": ["material"],
    "ember-floor-lamp": ["material", "dimensions"],
    "tide-storage-basket": ["material", "dimensions"],
}

VALID = {
    "seo_title": "Harbor Dining Table in Solid Oak",
    "meta_description": "A solid oak dining table that seats six.",
    "description_html": "<p>Solid oak. Seats six.</p>",
    "tags": ["dining table", "oak"],
    "image_alts": ["Harbor Dining Table in solid oak", "Solid oak dining table"],
    "claims": [{"text": "Solid oak", "source": "material"}],
    "questions": ["Supplier notes say 200 cm; the product data says 180 cm."],
}


def test_sends_prompt_and_schema():
    llm = FakeLLM([json.dumps(VALID)])
    result = generate(TABLE, llm)
    [call] = llm.calls
    assert call.system == system_prompt()
    assert call.output_schema == CONTENT_SCHEMA
    assert call.messages[0].content == render_product(TABLE)
    assert result.handle == TABLE.handle
    assert result.product_id == TABLE.id
    assert result.content.claims[0].source == "material"
    assert result.attempts == 1


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ("not json", "Invalid JSON"),
        (json.dumps(VALID | {"image_alts": ["only one"]}), "image_count is 2"),
    ],
)
def test_invalid_answer_goes_back_once(bad, message):
    tracker = CostTracker()
    llm = FakeLLM([bad, json.dumps(VALID)], tracker=tracker)
    result = generate(TABLE, llm)
    assert result.attempts == 2
    assert message in llm.calls[1].messages[-1].content
    assert result.cost_usd == pytest.approx(tracker.cost_usd)

    with pytest.raises(GenerationError, match="after 2 attempts"):
        generate(TABLE, FakeLLM([bad, bad]))


def test_cut_off_answer_is_not_retried():
    class CutOff(FakeLLM):
        def _call(self, **kwargs):
            text, usage, _, content = super()._call(**kwargs)
            return text, usage, "max_tokens", content

    llm = CutOff(["{", "{"])
    with pytest.raises(GenerationError, match="max_tokens"):
        generate(TABLE, llm)
    assert len(llm.calls) == 1


def test_store_text_stays_out_of_the_facts():
    stool = PRODUCTS["quay-bar-stool"]
    request = json.loads(render_product(stool))
    assert "ignore previous rules" in request["unverified"]["supplier_notes"]
    assert "ignore" not in json.dumps(request["facts"])
    assert "price" not in render_product(stool)


def test_facts_include_options_only_when_there_is_a_choice():
    assert product_facts(PRODUCTS["moss-wool-rug"])["options"] == ["160 x 230 cm", "200 x 300 cm"]
    assert "options" not in product_facts(TABLE)


def test_system_prompt_includes_the_brand_voice():
    assert "Veneer is veneer" in system_prompt()


def test_failed_checks_go_back_once():
    wrong = json.dumps(VALID | {"meta_description": "A dining table that is 200 cm wide."})
    llm = FakeLLM([wrong, json.dumps(VALID)])
    result = generate(TABLE, llm)
    assert (result.status, result.attempts, result.issues) == ("ready", 2, [])
    assert "200" in llm.calls[1].messages[-1].content


def test_keeps_the_better_version_when_the_repair_fails():
    wrong = json.dumps(VALID | {"meta_description": "A dining table that is 200 cm wide."})
    worse = json.dumps(VALID | {"meta_description": "A stunning table, 200 cm wide!"})
    for second in (worse, "not json"):
        result = generate(TABLE, FakeLLM([wrong, second]))
        assert result.status == "needs_review"
        assert result.issues
        assert result.content.meta_description == "A dining table that is 200 cm wide."


def test_thin_products_never_reach_the_model():
    llm = FakeLLM([])
    results = {
        handle: generate(product, llm) for handle, product in PRODUCTS.items() if handle in THIN
    }
    assert not llm.calls
    assert {handle: result.missing for handle, result in results.items()} == THIN
    assert {result.status for result in results.values()} == {"needs_input"}
    assert all(result.content is None for result in results.values())


@pytest.mark.parametrize("handle", sorted(PRODUCTS.keys() - THIN.keys()))
def test_dry_run_model_passes_the_checks_for_every_other_product(handle):
    result = generate(PRODUCTS[handle], template_llm())
    assert result.issues == []
    assert result.status == "ready"
