import json

import pytest

from llm_core import FakeLLM
from product_content.__main__ import main
from product_content.checks import missing_facts
from product_content.dry_run import template_llm
from product_content.evaluate import (
    Expectation,
    format_report,
    has_phrase,
    load_expectations,
    run_eval,
    summarize,
)
from product_content.judge import JudgeError, judge
from shop_core import load_products

PRODUCTS = {p.handle: p for p in load_products()}
LABELS = load_expectations()
TABLE = PRODUCTS["harbor-dining-table"]

COPY = {
    "seo_title": "Harbor Dining Table",
    "meta_description": "A solid oak dining table.",
    "description_html": "<p>Solid oak, 180 cm wide, 90 cm deep and 75 cm high. Seats six.</p>",
    "tags": ["dining table"],
    "image_alts": ["Harbor Dining Table", "Harbor Dining Table"],
    "claims": [],
    "questions": [],
}


def test_every_product_is_labeled_unless_it_is_thin():
    assert LABELS.keys() == {h for h, p in PRODUCTS.items() if not missing_facts(p)}


def test_expected_facts_are_really_in_the_product_data():
    """The template copy states every attribute, so it must meet every `mention` label."""
    products = [PRODUCTS[handle] for handle in LABELS]
    report = run_eval(products, LABELS, template_llm(), None, effort="low")
    for score in report.scores:
        assert score.leaked == [], score.handle
        description = score.result.content.description_html
        for phrase in score.missed:  # the template words units differently: "load kg: 12"
            if phrase[0].isdigit() and "|" not in phrase:
                assert has_phrase(description, phrase.split()[0]), (score.handle, phrase)


@pytest.mark.parametrize(
    ("text", "phrase", "expected"),
    [
        ("It is 180 cm wide", "180", True),
        ("It is 180 cm wide", "18", False),
        ("Seats six.", "seats 6", True),
        ("Six-drawer dresser", "6 drawers|6-drawer", True),
        ("Assembly is required", "assembl", True),
        ("Eco-friendly", "eco friendly", True),
        ("It weighs 6.5 kg", "6", False),
        ("A landscape", "cap", False),
    ],
)
def test_has_phrase(text, phrase, expected):
    assert has_phrase(text, phrase) is expected


def test_scores_labels_and_judge():
    expected = {TABLE.handle: Expectation(mention=["180", "re-oil"], avoid=["oak"], ask=["200"])}
    finding = {"quote": "Seats six", "reason": "test", "kind": "fact"}
    judge_llm = FakeLLM([json.dumps({"unsupported": [finding]})])
    report = run_eval([TABLE], expected, FakeLLM([json.dumps(COPY)]), judge_llm, effort="low")
    [score] = report.scores
    assert (score.missed, score.leaked, score.unasked) == (["re-oil"], ["oak"], ["200"])
    summary = summarize(report, expected)
    assert summary["expected facts in description"] == "1/2 (50.0%)"
    assert summary["copy with an invented fact"] == "1/1 (100.0%)"
    assert summary["copy with an added remark"] == "0/1 (0.0%)"
    assert "missing fact: re-oil" in format_report(report, expected)


def test_a_broken_judge_is_an_error_not_a_clean_result():
    with pytest.raises(JudgeError):
        judge({"description": "x"}, TABLE, FakeLLM(["not json"]))
    report = run_eval(
        [TABLE], LABELS, FakeLLM([json.dumps(COPY)]), FakeLLM(["not json"]), effort="low"
    )
    assert report.scores[0].error.startswith("judge:")
    assert summarize(report, LABELS)["copy with an invented fact"] == "-"


def test_failed_generation_is_an_error():
    report = run_eval([TABLE], LABELS, FakeLLM(["x", "x"]), None, effort="low")
    assert report.scores[0].error
    assert summarize(report, LABELS)["copy written"] == "0, errors 1"


def test_eval_dry_run(tmp_path, capsys):
    assert main(["eval", "--dry-run", "--out", str(tmp_path / "eval.json")]) == 0
    assert "thin products held back         4/4" in capsys.readouterr().out
