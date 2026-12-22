import logging

import pytest

from llm_core import BudgetExceededError, CostTracker, FakeLLM, Message


def test_scripted_responses_in_order():
    llm = FakeLLM(["one", "two"])
    assert llm.complete("a").text == "one"
    assert llm.complete("b").text == "two"
    with pytest.raises(IndexError):
        llm.complete("c")


def test_records_calls_and_wraps_string_prompt():
    llm = FakeLLM(["ok"])
    llm.complete("hello", system="be brief", model="claude-sonnet-5-5")
    call = llm.calls[0]
    assert call.messages == [Message(role="user", content="hello")]
    assert call.system == "be brief"
    assert call.model == "claude-sonnet-5-5"


def test_callable_responder():
    llm = FakeLLM(lambda messages, system: f"echo:{messages[-1].content}")
    assert llm.complete("x").text == "echo:x"


def test_cost_is_priced_from_table():
    resp = FakeLLM(["a" * 400]).complete("b" * 4_000)
    assert resp.usage.input_tokens == 1_000
    assert resp.usage.output_tokens == 100
    assert resp.cost_usd == pytest.approx((1_000 * 0.10 + 100 * 0.50) / 1_000_000)


def test_tracker_accumulates_and_enforces_budget():
    tracker = CostTracker(budget_usd=0.000_15)
    llm = FakeLLM(lambda m, s: "a" * 400, tracker=tracker)
    llm.complete("b" * 4_000)  # costs 0.00015 -> budget now used up
    assert tracker.calls == 1
    assert tracker.usage.input_tokens == 1_000
    assert tracker.remaining_usd == 0
    with pytest.raises(BudgetExceededError):
        llm.complete("again")
    assert tracker.calls == 1


def test_every_call_is_logged(caplog):
    with caplog.at_level(logging.INFO, logger="llm_core"):
        FakeLLM(["ok"]).complete("hi", tag="classify")
    record = caplog.records[-1]
    assert "tag=classify" in record.getMessage()
    assert "cost_usd=" in record.getMessage()
    assert record.cost_usd >= 0


def test_scripted_tool_call():
    block = {"type": "tool_use", "id": "1", "name": "look", "input": {"q": "x"}}
    llm = FakeLLM([[block], "done"])
    first, second = llm.complete("a"), llm.complete("b")
    assert first.stop_reason == "tool_use"
    assert [(c.name, c.input) for c in first.tool_calls] == [("look", {"q": "x"})]
    assert second.stop_reason == "end_turn" and second.tool_calls == []
