import json
from urllib.parse import parse_qs, unquote

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import crypt, jwt

from workflow_automation.sheets import (
    HEADER,
    GoogleSheetsSink,
    ServiceAccountToken,
    SheetsError,
    to_row,
)


@pytest.fixture(scope="module")
def service_account():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    info = {
        "type": "service_account",
        "client_email": "triage-bot@demo-project.iam.gserviceaccount.com",
        "private_key": pem,
        "private_key_id": "test-key-1",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    return info, public_pem


def test_token_exchange_signs_a_valid_jwt(service_account):
    info, public_pem = service_account
    calls = []

    def handler(request):
        calls.append(request)
        form = parse_qs(request.content.decode())
        assert form["grant_type"] == ["urn:ietf:params:oauth:grant-type:jwt-bearer"]
        claims = jwt.decode(
            form["assertion"][0],
            certs=public_pem,
            audience="https://oauth2.googleapis.com/token",
        )
        assert claims["iss"] == info["client_email"]
        assert claims["scope"] == "https://www.googleapis.com/auth/spreadsheets"
        return httpx.Response(200, json={"access_token": "ya29.test", "expires_in": 3600})

    token = ServiceAccountToken(info, httpx.Client(transport=httpx.MockTransport(handler)))
    assert token() == "ya29.test"
    assert token() == "ya29.test"
    assert len(calls) == 1  # cached until close to expiry
    assert isinstance(crypt.RSASigner.from_service_account_info(info), crypt.RSASigner)


def make_sink(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return GoogleSheetsSink("SHEET123", worksheet="Triage", token=lambda: "tok", http=http)


def test_first_write_adds_header_then_row(make_record):
    appended = []

    def handler(request):
        assert request.headers["authorization"] == "Bearer tok"
        path = unquote(request.url.path)
        if request.method == "GET":
            assert path.endswith("/values/'Triage'!A1:A1")
            return httpx.Response(200, json={"range": "Triage!A1:A1"})
        assert path.endswith("/values/'Triage'!A1:append")
        assert request.url.params["valueInputOption"] == "RAW"
        appended.append(json.loads(request.content)["values"])
        return httpx.Response(200, json={"updates": {}})

    sink = make_sink(handler)
    sink.write(make_record("em-001"))
    sink.write(make_record("em-008"))
    assert appended[0] == [HEADER]
    assert [rows[0][1] for rows in appended[1:]] == ["em-001", "em-008"]


def test_row_matches_header_and_formats_values(make_record):
    row = to_row(make_record("em-001"))
    assert len(row) == len(HEADER)
    values = dict(zip(HEADER, row, strict=True))
    assert values["needs_reply"] == "yes"
    assert values["amount_usd"] == 40000
    assert values["deadline"] == "2027-02-15"
    assert values["company"] == "Kestrel Analytics"


def test_api_error_raises():
    sink = make_sink(lambda request: httpx.Response(403, json={"error": {"message": "denied"}}))
    with pytest.raises(SheetsError, match="403"):
        sink._ensure_header()
