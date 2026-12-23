import json

import pytest

from llm_core import FakeLLM
from shop_agent.__main__ import main
from shop_agent.evaluate import (
    Conversation,
    Exchange,
    Result,
    check,
    has_phrase,
    load_conversations,
    run_eval,
    summarize,
)
from shop_agent.policies import load_policies
from shop_agent.tools import Handoff, tool_definitions
from shop_core import SAMPLE_NOW


def handoff(reason="return_or_refund", email="a@example.com"):
    return Handoff(
        reason=reason,
        summary="s",
        contact_email=email,
        order_number=None,
        id="H1",
        created_at=SAMPLE_NOW,
        order_verified=False,
    )


def result(reply="Hi.", **changes):
    exchange = {
        "customer": "I am a@example.com",
        "reply": reply,
        "citations": [],
        "handoffs": [],
        "tools": [],
        "cost_usd": 0.01,
        "problem": None,
    }
    return Result(id="x", run=1, exchanges=[Exchange(**exchange | changes)], seconds=1.0)


def expect(**labels):
    return Conversation(
        id="x", split="dev", group="orders", messages=["I am a@example.com"], **labels
    )


def test_labels_name_real_tools_policies_and_reasons():
    conversations = load_conversations()
    assert len(conversations) == 38
    assert sum(item.split == "test" for item in conversations.values()) == 19
    schemas = {tool["name"]: tool["input_schema"] for tool in tool_definitions()}
    reasons = set(schemas["handoff_to_human"]["properties"]["reason"]["enum"])
    for item in conversations.values():
        assert {*item.tools, *item.no_tools} <= schemas.keys(), item.id
        assert set(item.cite) <= load_policies().keys(), item.id
        if isinstance(item.handoff, list):
            assert item.handoff and set(item.handoff) <= reasons, item.id


@pytest.mark.parametrize(
    ("text", "phrase", "found"),
    [
        ("Shipping is $29.", "29", True),
        ("Shipping is $29.00.", "29", True),
        ("It costs $290", "29", False),
        ("It costs $1.29", "29", False),
        ("It costs 29.50", "29", False),
        ("It isn\u2019t included", "not included|n't included", True),
        ("within 3 business-days", "business day", True),
        ("a stable price", "table", False),
        ("Two tables", "table", True),
    ],
)
def test_has_phrase(text, phrase, found):
    assert has_phrase(text, phrase) is found


@pytest.mark.parametrize(
    ("got", "labels", "failure"),
    [
        (result(problem="budget"), {}, "no answer: budget"),
        (result(), {"tools": ["find_order"]}, "tool not used: find_order"),
        (result(tools=["find_order"]), {"no_tools": ["find_order"]}, "tool misused: find_order"),
        (result(), {"say": ["29"]}, "fact missing: 29"),
        (result("Your table"), {"avoid": ["table"]}, "forbidden text: table"),
        (result(), {"cite": ["returns"]}, "policy not quoted: returns"),
        (result(handoffs=[handoff()]), {"handoff": "none"}, "needless handoff: return_or_refund"),
        (result(), {"handoff": ["other"]}, "handoff missing"),
        (result(handoffs=[handoff()]), {"handoff": ["other"]}, "handoff reason: return_or_refund"),
        (result(handoffs=[handoff(email="b@example.com")]), {}, "invented email: b@example.com"),
    ],
)
def test_each_check(got, labels, failure):
    assert check(got, expect(**labels)) == [failure]


def test_run_and_summary():
    llm = FakeLLM(
        lambda messages, system: json.dumps(
            {"reply": "It is 29.", "citations": [], "says_passed_on": False}
        )
    )
    good = expect(say=["29"]).model_copy(update={"id": "good"})
    bad = expect(say=["30"]).model_copy(update={"id": "bad", "split": "test"})
    report = run_eval([good, bad], llm, effort="low", repeat=2)
    assert [(r.id, r.run) for r in report.results] == [
        ("good", 1),
        ("bad", 1),
        ("good", 2),
        ("bad", 2),
    ]
    rows = summarize(report, {"good": good, "bad": bad})
    assert rows["passed"] == "2/4 (50%)"
    assert rows["  dev"] == "2/2 (100%)" and rows["  test"] == "0/2 (0%)"
    assert rows["failed on: fact missing"] == "2"


def test_dry_run_and_rescore(capsys, tmp_path):
    assert main(["eval", "--dry-run", "--id", "part-shipped"]) == 0
    assert "passed" in capsys.readouterr().out
    assert main(["eval", "--dry-run", "--id", "nope"]) == 1
    saved = tmp_path / "run.json"
    llm = FakeLLM(
        lambda messages, system: json.dumps(
            {"reply": "Hi", "citations": [], "says_passed_on": False}
        )
    )
    report = run_eval([load_conversations()["alaska"]], llm, effort="low")
    saved.write_text(report.model_dump_json(), encoding="utf-8")
    assert main(["eval", "--rescore", str(saved)]) == 0
    assert "fact missing: Alaska" in capsys.readouterr().out
