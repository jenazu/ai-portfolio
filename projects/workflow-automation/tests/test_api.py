from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from llm_core import CostTracker, FakeLLM, LLMError
from workflow_automation.__main__ import oracle_llm
from workflow_automation.api import create_app
from workflow_automation.crm import SqliteCRM
from workflow_automation.pipeline import Pipeline
from workflow_automation.samples import load_samples
from workflow_automation.webhooks import message_to_payload

SAMPLES = load_samples()


@pytest.fixture
def make_client(tmp_path):
    def make(llm=None, secret=None, budget=None):
        llm = llm or oracle_llm(SAMPLES)
        llm.tracker = CostTracker(budget_usd=budget)
        crm = SqliteCRM(tmp_path / "crm.db")
        app = create_app(Pipeline(llm=llm, crm=crm), webhook_secret=secret)
        return TestClient(app), llm

    return make


def post_sample(client, message_id, **kwargs):
    message = next(s.message for s in SAMPLES if s.message.id == message_id)
    path, body = message_to_payload(message)
    return client.post(path, json=body, **kwargs)


def test_email_webhook_processes_then_skips_a_retry(make_client):
    client, llm = make_client()
    first = post_sample(client, "em-001")
    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "processed"
    assert (body["category"], body["priority"]) == ("sales_lead", "high")
    assert body["delivered"] == ["sqlite_crm"]
    assert body["cost_usd"] > 0

    retry = post_sample(client, "em-001")
    assert retry.json()["status"] == "duplicate"
    assert retry.json()["cost_usd"] == 0
    assert len(llm.calls) == 1


def test_form_webhook_keeps_form_fields(make_client):
    client, _ = make_client()
    assert post_sample(client, "wf-002").json()["status"] == "processed"
    [ticket] = client.get("/tickets").json()
    assert ticket["message_id"] == "wf-002"
    assert ticket["source"] == "web_form"


def test_every_sample_round_trips_through_its_webhook_payload():
    from workflow_automation.webhooks import (
        EmailWebhook,
        FormWebhook,
        email_to_message,
        form_to_message,
    )

    for sample in SAMPLES:
        path, body = message_to_payload(sample.message)
        if path == "/webhooks/email":
            rebuilt = email_to_message(EmailWebhook.model_validate(body))
        else:
            rebuilt = form_to_message(FormWebhook.model_validate(body))
        assert rebuilt == sample.message


def test_id_comes_from_header_or_content_when_payload_has_none(make_client):
    client, llm = make_client()
    payload = {"from_email": "someone@example.com", "subject": "Hello", "text": "Thanks!"}

    keyed = client.post("/webhooks/email", json=payload, headers={"Idempotency-Key": "ABC_123"})
    assert keyed.json()["message_id"] == "abc-123"

    first = client.post("/webhooks/email", json=payload).json()
    again = client.post("/webhooks/email", json=payload).json()
    assert first["message_id"].startswith("em-")
    assert first["message_id"] == again["message_id"]
    assert again["status"] == "duplicate"
    assert len(llm.calls) == 2


def test_secret_is_required_when_configured(make_client):
    client, llm = make_client(secret="s3cret")
    assert post_sample(client, "em-003").status_code == 401
    assert post_sample(client, "em-003", headers={"X-Webhook-Secret": "wrong"}).status_code == 401
    assert client.get("/tickets").status_code == 401
    ok = post_sample(client, "em-003", headers={"X-Webhook-Secret": "s3cret"})
    assert ok.status_code == 200
    assert len(llm.calls) == 1
    assert client.get("/health").status_code == 200  # health stays open for probes


def test_invalid_payload_is_rejected_without_an_llm_call(make_client):
    client, llm = make_client()
    resp = client.post("/webhooks/email", json={"from_email": "not-an-email", "text": "hi"})
    assert resp.status_code == 422
    assert llm.calls == []


def test_llm_failure_returns_502_and_stores_nothing(make_client):
    def broken(messages, system):
        raise LLMError("provider unavailable")

    client, _ = make_client(llm=FakeLLM(broken))
    assert post_sample(client, "em-005").status_code == 502
    assert client.get("/tickets").json() == []


def test_spent_budget_returns_503(make_client):
    client, llm = make_client(budget=0.0)
    assert post_sample(client, "em-005").status_code == 503
    assert llm.calls == []


def test_tickets_filter_and_health(make_client):
    client, _ = make_client()
    for message_id in ("em-001", "em-003", "em-005"):
        post_sample(client, message_id)
    priorities = [t["priority"] for t in client.get("/tickets").json()]
    high = client.get("/tickets", params={"priority": "high"}).json()
    assert len(high) == priorities.count("high")
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert health["llm_calls"] == 3


def test_concurrent_posts_of_the_same_message_store_one_ticket(make_client):
    client, _ = make_client()
    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(
            pool.map(lambda _: post_sample(client, "em-007").json()["status"], range(8))
        )
    assert statuses.count("processed") == 1
    assert len(client.get("/tickets").json()) == 1
