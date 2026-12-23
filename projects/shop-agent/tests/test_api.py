import json
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from llm_core import CostTracker, FakeLLM
from shop_agent.agent import CHAT_FULL, Limits
from shop_agent.api import create_app
from shop_agent.notify import HandoffWebhook
from shop_agent.service import IDLE_S, ChatBusyError, ChatService
from shop_agent.store import ChatStore
from shop_core import SAMPLE_NOW, FakeShop

RULE = "Most items can be returned within 30 calendar days of delivery."
EMAIL = "elena.vasquez@example.com"
HANDOFF = {
    "type": "tool_use",
    "id": "t1",
    "name": "handoff_to_human",
    "input": {
        "reason": "return_or_refund",
        "summary": "Wants to return the stools.",
        "contact_email": EMAIL,
        "order_number": None,
    },
}


def answer(reply="Hello.", quote=None, passed_on=False):
    citations = [{"policy_id": "returns", "quote": quote}] if quote else []
    return json.dumps({"reply": reply, "citations": citations, "says_passed_on": passed_on})


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


def make_service(replies, clock=None, budget=None, **options):
    shop = FakeShop()
    llm = FakeLLM(replies, tracker=CostTracker(budget_usd=budget))
    extra = {"clock": clock} if clock else {}
    return ChatService(
        llm, shop, shop, ChatStore(":memory:"), now=lambda: SAMPLE_NOW, **extra, **options
    )


def client(service, **options):
    return TestClient(create_app(service, **options))


def test_a_chat_goes_on_with_its_session():
    service = make_service([answer("30 days.", RULE), answer("Yes.")])
    api = client(service)
    first = api.post("/chat", json={"message": "How long can I return?"}).json()
    assert first["reply"] == "30 days."
    assert first["sources"] == [{"title": "Returns and refunds", "quote": RULE}]
    assert not first["handed_off"] and not first["ended"]
    second = api.post("/chat", json={"message": "Sure?", "session": first["session"]}).json()
    assert second["session"] == first["session"]
    assert len(service.llm.calls[1].messages) == 3


def test_handoff_is_queued_announced_and_finished():
    sent = []

    def receive(request):
        sent.append((request.headers["x-webhook-secret"], json.loads(request.content)))
        return httpx.Response(200)

    http = httpx.Client(transport=httpx.MockTransport(receive))
    api = client(
        make_service([[HANDOFF], answer("I've passed it to our team.", passed_on=True)]),
        webhook=HandoffWebhook("http://n8n/hook", "s3cret", http=http),
    )
    assert api.post("/chat", json={"message": f"Return, {EMAIL}"}).json()["handed_off"]
    [queued] = api.get("/handoffs", params={"state": "open"}).json()
    assert queued["request"]["contact_email"] == EMAIL
    [(secret, body)] = sent
    assert secret == "s3cret" and body["id"] == queued["id"] and body["contact_email"] == EMAIL
    done = api.post(f"/handoffs/{queued['id']}/done").json()
    assert done["state"] == "done"
    assert api.post(f"/handoffs/{queued['id']}/done").json()["done_at"] == done["done_at"]
    assert api.get("/handoffs", params={"state": "open"}).json() == []
    assert api.post("/handoffs/99/done").status_code == 404


@pytest.mark.parametrize("failure", [httpx.ConnectError("no"), httpx.Response(500)])
def test_a_dead_webhook_does_not_break_the_chat(failure):
    def receive(request):
        if isinstance(failure, Exception):
            raise failure
        return failure

    http = httpx.Client(transport=httpx.MockTransport(receive))
    api = client(
        make_service([[HANDOFF], answer("Passed.", passed_on=True)]),
        webhook=HandoffWebhook("http://n8n/hook", http=http),
    )
    assert api.post("/chat", json={"message": "x"}).status_code == 200
    assert len(api.get("/handoffs").json()) == 1


def test_log_masks_emails():
    api = client(make_service([answer(f"I will write to {EMAIL}.")]))
    api.post("/chat", json={"message": f"I am {EMAIL}"})
    [summary] = api.get("/chats").json()
    assert summary["turns"] == 1 and summary["cost_usd"] > 0
    log = api.get(f"/chats/{summary['chat_id']}")
    assert EMAIL not in log.text and "e***@example.com" in log.text
    assert api.get("/chats/nope").status_code == 404


def test_the_log_id_does_not_open_the_chat():
    api = client(make_service([answer()]))
    api.post("/chat", json={"message": "hi"})
    [summary] = api.get("/chats").json()
    body = {"message": "hi", "session": summary["chat_id"]}
    assert api.post("/chat", json=body).status_code == 404


def test_team_routes_need_the_key():
    api = client(make_service([answer()]), api_key="k")
    for path in ("/handoffs", "/chats", "/chats/x", "/low-stock", "/usage"):
        assert api.get(path).status_code == 401
    assert api.post("/handoffs/1/done").status_code == 401
    assert api.get("/handoffs", headers={"X-API-Key": "k"}).status_code == 200
    assert api.post("/chat", json={"message": "hi"}).status_code == 200


def test_spent_server_budget_is_503_without_amounts():
    api = client(make_service([answer()], budget=0.000_001))
    api.post("/chat", json={"message": "hi"})
    refused = api.post("/chat", json={"message": "hi"})
    assert refused.status_code == 503 and "$" not in refused.text


def test_a_full_chat_says_so():
    api = client(make_service([answer()], limits=Limits(turns=1)))
    session = api.post("/chat", json={"message": "hi"}).json()["session"]
    last = api.post("/chat", json={"message": "hi", "session": session}).json()
    assert last["ended"] and last["reply"] == CHAT_FULL


def test_quiet_chats_are_dropped(clock):
    api = client(make_service([answer()] * 3, clock))
    session = api.post("/chat", json={"message": "hi"}).json()["session"]
    clock.now += IDLE_S
    assert api.post("/chat", json={"message": "hi", "session": session}).status_code == 200
    clock.now += IDLE_S + 1
    assert api.post("/chat", json={"message": "hi", "session": session}).status_code == 404


def test_new_chats_per_address_are_limited(clock):
    api = client(make_service([answer()] * 4, clock, chats_per_hour=2))
    sessions = [api.post("/chat", json={"message": "hi"}).json()["session"] for _ in range(2)]
    assert api.post("/chat", json={"message": "hi"}).status_code == 429
    old = {"message": "hi", "session": sessions[0]}
    assert api.post("/chat", json=old).status_code == 200
    clock.now += 3601
    assert api.post("/chat", json={"message": "hi"}).status_code == 200


def test_two_messages_at_once_in_one_chat():
    entered, go_on = threading.Event(), threading.Event()

    def respond(messages, system):
        if messages[-1].content == "slow":
            entered.set()
            go_on.wait(5)
        return answer()

    service = make_service(respond)
    session = service.send(None, "hi", address="a").session
    slow = threading.Thread(target=service.send, args=(session, "slow"), kwargs={"address": "a"})
    slow.start()
    assert entered.wait(5)
    with pytest.raises(ChatBusyError):
        service.send(session, "fast", address="a")
    go_on.set()
    slow.join(5)
    assert service.send(session, "again", address="a").turn.problem is None


def test_only_listed_sites_may_call_it():
    api = client(make_service([answer()] * 2), origins=["https://shop.example"])
    body = {"message": "hi"}
    allowed = api.post("/chat", json=body, headers={"Origin": "https://shop.example"})
    assert allowed.headers["access-control-allow-origin"] == "https://shop.example"
    other = api.post("/chat", json=body, headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_low_stock():
    rows = client(make_service([])).get("/low-stock", params={"below": 4}).json()
    assert [(row["title"], row["option"], row["in_stock"]) for row in rows] == [
        ("Cove 3-Seater Sofa", "Slate", 2),
        ("Mariner Armchair", "Black", 3),
        ("Quay Kitchen Island", None, 3),
    ]


def test_bad_requests():
    api = client(make_service([]))
    assert api.post("/chat", json={"message": ""}).status_code == 422
    assert api.post("/chat", json={"message": "x" * 4001}).status_code == 422
    assert api.post("/chat", json={"message": "hi", "session": "nope"}).status_code == 404
