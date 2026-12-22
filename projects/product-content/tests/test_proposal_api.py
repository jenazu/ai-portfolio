import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from llm_core import CostTracker
from product_content.__main__ import main
from product_content.api import WEBHOOK_PATH, create_app, sign, verify_signature
from product_content.dry_run import template_llm
from product_content.notify import TelegramNotifier
from product_content.service import ProposalService
from product_content.store import ProposalStore
from shop_core import FakeShop

HANDLE = "harbor-dining-table"
PRODUCT_ID = "gid://shopify/Product/1001"
SECRET = "shh"
DOMAIN = "test-store.myshopify.com"


class Notices(list):
    notify = list.append


def make_service(budget=None):
    llm = template_llm(CostTracker(budget_usd=budget))
    return ProposalService(FakeShop(), llm, ProposalStore(":memory:"), Notices())


@pytest.fixture
def service():
    return make_service()


@pytest.fixture
def client(service):
    return TestClient(create_app(service, webhook_secret=SECRET, shop_domain=DOMAIN))


def deliver(client, *, body=None, signature=None, webhook_id="w1", **headers):
    if body is None:
        body = json.dumps({"id": 1001, "admin_graphql_api_id": PRODUCT_ID}).encode()
    return client.post(
        WEBHOOK_PATH,
        content=body,
        headers={
            "X-Shopify-Hmac-Sha256": sign(body, SECRET) if signature is None else signature,
            "X-Shopify-Topic": "products/create",
            "X-Shopify-Webhook-Id": webhook_id,
            "X-Shopify-Shop-Domain": DOMAIN,
        }
        | headers,
    )


def test_create_list_read_and_approve(client, service):
    created = client.post(f"/products/{HANDLE}/proposals")
    assert created.status_code == 201
    proposal = created.json()
    assert proposal["update"]["seo"]["title"] == proposal["result"]["content"]["seo_title"]

    [summary] = client.get("/proposals", params={"state": "pending"}).json()
    assert (summary["id"], summary["handle"]) == (proposal["id"], HANDLE)
    url = f"/proposals/{proposal['id']}"
    assert client.get(url).json() == proposal

    assert client.post(f"{url}/approve", json={}).json()["state"] == "approved"
    assert len(service.shop.updates) == 1
    assert client.post(f"{url}/reject", json={}).status_code == 409


def test_products_come_with_their_newest_proposal(client):
    for _ in range(2):
        newest = client.post(f"/products/{HANDLE}/proposals").json()["id"]
    rows = {row["handle"]: row["proposal"] for row in client.get("/products").json()}
    assert len(rows) == 30
    assert (rows[HANDLE]["id"], rows[HANDLE]["state"]) == (newest, "pending")
    assert [handle for handle, proposal in rows.items() if proposal] == [HANDLE]


def test_unknown_product_and_proposal(client):
    assert client.post("/products/nope/proposals").status_code == 404
    assert client.get("/proposals/99").status_code == 404
    assert client.post("/proposals/99/approve", json={}).status_code == 404


def test_spent_budget_is_503():
    client = TestClient(create_app(make_service(budget=0)))
    assert client.post(f"/products/{HANDLE}/proposals").status_code == 503


def test_api_key_guards_everything_but_health(service):
    client = TestClient(create_app(service, api_key="k"))
    assert client.get("/health").status_code == 200
    for method, path in [
        ("GET", "/products"),
        ("GET", "/proposals"),
        ("GET", "/proposals/1"),
        ("POST", f"/products/{HANDLE}/proposals"),
        ("POST", "/proposals/1/approve"),
        ("POST", "/proposals/1/reject"),
    ]:
        for headers in ({}, {"X-API-Key": "wrong"}):
            assert client.request(method, path, json={}, headers=headers).status_code == 401
    assert client.get("/proposals", headers={"X-API-Key": "k"}).status_code == 200


def test_signature_matches_a_digest_computed_elsewhere():
    # printf '{"id":1}' | openssl dgst -sha256 -hmac shh -binary | base64
    assert verify_signature(b'{"id":1}', "VBsiv0zEF5/SIJgbBFSAQlBfOm7bFetE2JDgXuujPXw=", SECRET)


def test_webhook_creates_one_proposal_even_when_repeated(client, service):
    assert deliver(client).json() == {"status": "accepted"}
    assert deliver(client).json() == {"status": "duplicate"}
    [proposal] = service.store.proposals()
    assert proposal.product.id == PRODUCT_ID
    assert service.shop.updates == []
    [notice] = service.notifier
    assert proposal.product.title in notice


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"signature": ""}, 401),
        ({"signature": sign(b"other", SECRET)}, 401),
        ({"signature": "é".encode()}, 401),
        ({"body": b"[]"}, 401),
        ({"body": b"not json"}, 401),
        ({"body": b"{}"}, 422),
        ({"X-Shopify-Topic": "products/update"}, 400),
        ({"X-Shopify-Shop-Domain": "other.myshopify.com"}, 401),
    ],
)
def test_bad_deliveries_are_refused(client, service, change, status):
    assert deliver(client, **change).status_code == status
    assert service.store.pending_deliveries() == []
    assert not service.llm.calls


def test_webhook_without_a_secret_is_refused(service):
    assert deliver(TestClient(create_app(service))).status_code == 500


def test_startup_finishes_accepted_deliveries(service):
    service.store.add_delivery("w1", PRODUCT_ID)
    with TestClient(create_app(service)):
        deadline = time.monotonic() + 5
        while service.store.pending_deliveries() and time.monotonic() < deadline:
            time.sleep(0.01)
    assert [p.product.id for p in service.store.proposals()] == [PRODUCT_ID]


def test_telegram_failure_never_shows_the_token(caplog):
    def answer(request):
        requests.append(json.loads(request.content))
        if len(requests) == 2:
            raise httpx.ConnectError(f"cannot reach {request.url}")
        return httpx.Response(200 if len(requests) == 1 else 400)

    requests = []
    http = httpx.Client(transport=httpx.MockTransport(answer))
    notifier = TelegramNotifier("bot-token", "42", http=http)
    for _ in range(3):
        notifier.notify("hello")
    assert requests[0] == {"chat_id": "42", "text": "hello"}
    assert caplog.text.count("telegram notice failed") == 2
    assert "bot-token" not in caplog.text


def test_serve_refuses_a_real_store_without_an_api_key(monkeypatch, capsys):
    monkeypatch.setenv("PRODUCT_CONTENT_API_KEY", "")
    assert main(["serve", "--shop", "shopify", "--dry-run"]) == 2
    assert "PRODUCT_CONTENT_API_KEY" in capsys.readouterr().out


def test_serve_takes_its_defaults_from_the_environment(monkeypatch, capsys):
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: None)
    monkeypatch.setenv("DRY_RUN", "1")
    monkeypatch.setenv("PRODUCT_CONTENT_SHOP", "")  # compose passes unset variables as ""
    monkeypatch.setenv("PRODUCT_CONTENT_API_KEY", "")
    assert main(["serve"]) == 0
    out = capsys.readouterr().out
    assert "dry run" in out and "Store: fake" in out

    monkeypatch.setenv("PRODUCT_CONTENT_SHOP", "shopify")
    assert main(["serve"]) == 2


def test_subscribe_needs_https(capsys):
    assert main(["subscribe", "http://example.com"]) == 2
    assert "https" in capsys.readouterr().err
