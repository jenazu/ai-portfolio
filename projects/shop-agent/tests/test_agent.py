import json

import pytest

from llm_core import FakeLLM, LLMError, Usage
from shop_agent.agent import CHAT_FULL, TOO_LONG, UNAVAILABLE, Chat, Limits
from shop_agent.trace import Trace
from shop_core import SAMPLE_NOW, FakeShop

RULE = "Most items can be returned within 30 calendar days of delivery."
FIND = {"order_number": "3028", "email": "elena.vasquez@example.com"}
HANDOFF = {
    "reason": "other",
    "summary": "Wants a person.",
    "contact_email": "elena.vasquez@example.com",
    "order_number": None,
}


def answer(reply="Hello.", *quotes, policy="returns", passed_on=False):
    citations = [{"policy_id": policy, "quote": quote} for quote in quotes]
    return json.dumps({"reply": reply, "citations": citations, "says_passed_on": passed_on})


def use(name, arguments, id="t1"):
    return {"type": "tool_use", "id": id, "name": name, "input": arguments}


def make_chat(replies, **options):
    shop = FakeShop()
    llm = FakeLLM(replies)
    return Chat(llm, shop, shop, now=lambda: SAMPLE_NOW, **options), llm


def test_runs_tools_and_sends_the_model_turn_back_unchanged():
    thinking = {"type": "thinking", "thinking": "", "signature": "s"}
    calls = [thinking, use("find_order", FIND), use("get_product", {"handle": "nope"}, "t2")]
    chat, llm = make_chat([calls, answer("On its way.")])
    turn = chat.send("Where is 3028?")
    assert turn.reply == "On its way." and turn.tools == ["find_order", "get_product"]
    _, assistant, results = llm.calls[1].messages
    assert assistant.content == calls
    # Every call is answered, in one message.
    assert [block["tool_use_id"] for block in results.content] == ["t1", "t2"]
    assert [block.get("is_error", False) for block in results.content] == [False, True]


def test_prompt_is_fixed_and_history_only_grows():
    chat, llm = make_chat([[use("find_order", FIND)], answer(), answer("Again.")])
    chat.send("one")
    chat.send("two")
    first, second, third = llm.calls
    assert first.system == second.system == third.system
    assert first.tools == third.tools
    assert "2026-12-22" in first.system
    assert second.messages[: len(first.messages)] == first.messages
    assert third.messages[: len(second.messages)] == second.messages


def test_a_wrong_quote_goes_back_once():
    wrong = answer("60 days.", "Most items can be returned within 60 calendar days of delivery.")
    chat, llm = make_chat([wrong, answer("30 days.", RULE)])
    turn = chat.send("How long can I return?")
    assert turn.reply == "30 days." and turn.citations[0].quote == RULE
    assert "whole sentences" in llm.calls[1].messages[-1].content


def test_a_second_wrong_quote_never_reaches_the_customer():
    wrong = answer("60 days.", "Returns take 60 days.")
    chat, _ = make_chat([wrong, wrong, answer("Hi.")])
    turn = chat.send("How long can I return?")
    assert turn.reply == UNAVAILABLE and "rejected twice" in turn.problem
    assert chat.send("Hello?").reply == "Hi."


def test_invalid_json_goes_back_once():
    chat, _ = make_chat(["not json", answer("Fine.")])
    assert chat.send("Hi").reply == "Fine."


def test_endless_tool_calls_are_stopped_and_the_chat_can_go_on():
    chat, llm = make_chat(
        [[use("find_order", FIND)]] * 3 + [answer("Better.")], limits=Limits(calls_per_turn=3)
    )
    turn = chat.send("loop")
    assert turn.reply == UNAVAILABLE and "after 3 model calls" in turn.problem
    assert chat.send("again").reply == "Better."
    # The unfinished tool call is gone from what the model sees.
    assert [m.content for m in llm.calls[-1].messages] == ["loop", UNAVAILABLE, "again"]


def test_tool_limit_still_allows_one_handoff():
    replies = [
        [use("find_order", FIND)],
        [use("find_order", FIND)],
        [use("handoff_to_human", HANDOFF)],
        [use("handoff_to_human", HANDOFF)],
        answer("Passed on."),
    ]
    chat, llm = make_chat(replies, limits=Limits(tool_calls=1))
    turn = chat.send("help")
    assert len(turn.handoffs) == 1
    errors = [m.content[0].get("is_error", False) for m in llm.calls[-1].messages[2::2]]
    assert errors == [False, True, False, True]


def test_spent_budget_ends_the_chat_without_a_call():
    chat, llm = make_chat([answer()], limits=Limits(cost_usd=0.000_001))
    chat.send("one")
    turn = chat.send("two")
    assert turn.reply == CHAT_FULL and len(llm.calls) == 1


def test_turn_and_length_limits():
    chat, llm = make_chat([answer()], limits=Limits(turns=1, message_chars=10))
    assert chat.send("x" * 11).reply == TOO_LONG
    assert chat.send("  ").reply == TOO_LONG
    assert chat.send("hi").reply == "Hello."
    assert chat.send("hi").reply == CHAT_FULL
    assert len(llm.calls) == 1


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_unusable_stops_do_not_run_tools(stop, monkeypatch):
    chat, llm = make_chat([])
    monkeypatch.setattr(
        llm,
        "_call",
        lambda **kwargs: ("", Usage(), stop, [use("handoff_to_human", HANDOFF)]),
    )
    turn = chat.send("hi")
    assert turn.reply == UNAVAILABLE and stop in turn.problem and turn.handoffs == []


def test_schema_failure_is_asked_again(monkeypatch):
    chat, llm = make_chat([])
    replies = iter(
        [
            ("", Usage(), "schema_enforcement_failed", []),
            (answer("Ok."), Usage(), "end_turn", [{"type": "text", "text": answer("Ok.")}]),
        ]
    )
    monkeypatch.setattr(llm, "_call", lambda **kwargs: next(replies))
    assert chat.send("hi").reply == "Ok."


def test_provider_failure_gives_a_fixed_reply(monkeypatch):
    def fail(**kwargs):
        raise LLMError("529 overloaded")

    chat, llm = make_chat([])
    monkeypatch.setattr(llm, "_call", fail)
    turn = chat.send("hi")
    assert turn.reply == UNAVAILABLE and "529" in turn.problem


def test_trace_has_every_step_and_masks_emails(tmp_path):
    path = tmp_path / "logs" / "chat.jsonl"
    chat, _ = make_chat([[use("find_order", FIND)], answer()], trace=Trace(path))
    chat.send("I am elena.vasquez@example.com, order 3028")
    text = path.read_text(encoding="utf-8")
    events = [json.loads(line) for line in text.splitlines()]
    assert [e["event"] for e in events] == ["customer", "model", "tool", "model", "reply"]
    assert {e["session"] for e in events} == {chat.id}
    assert "elena.vasquez@" not in text and "e***@example.com" in text


@pytest.mark.parametrize(
    "claim",
    [
        answer("Listo, el equipo ya lo tiene.", passed_on=True),
        answer("I\u2019ve passed your request to our team."),  # reported as False
    ],
)
def test_a_handoff_that_did_not_happen_is_not_claimed(claim):
    chat, llm = make_chat([claim, [use("handoff_to_human", HANDOFF)], claim])
    turn = chat.send("I want to return it")
    assert len(turn.handoffs) == 1 and turn.problem is None
    assert "handoff_to_human has not succeeded" in llm.calls[1].messages[-1].content


def test_offering_a_handoff_is_not_a_claim():
    chat, llm = make_chat([answer("I can pass this to our team. Shall I?")])
    assert chat.send("hm").problem is None and len(llm.calls) == 1
