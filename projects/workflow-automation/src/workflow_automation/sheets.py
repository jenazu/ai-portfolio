"""Append triage results to a Google Sheet as a service account.

`google-auth` (the optional `sheets` extra) is used only to sign the JWT with the
service account's private key; the token exchange and the Sheets API calls go through
httpx. Rows are written with valueInputOption=RAW so text from a message that starts
with "=" is stored as text, never run as a spreadsheet formula.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from .records import TriageRecord

SCOPE = "https://www.googleapis.com/auth/spreadsheets"
SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"

HEADER = [
    "processed_at",
    "message_id",
    "received_at",
    "source",
    "sender_email",
    "contact_name",
    "company",
    "phone",
    "category",
    "priority",
    "needs_reply",
    "summary",
    "reference_id",
    "product",
    "amount_usd",
    "deadline",
    "city",
    "cost_usd",
    "prompt_version",
]


class SheetsError(Exception):
    """A Google API call failed."""


class ServiceAccountToken:
    """Gets and caches an OAuth access token for a service account (JWT bearer flow)."""

    def __init__(self, info: dict[str, Any], http: httpx.Client | None = None) -> None:
        from google.auth import crypt  # optional dependency: the `sheets` extra

        self._signer = crypt.RSASigner.from_service_account_info(info)
        self._email = info["client_email"]
        self._token_uri = info.get("token_uri", "https://oauth2.googleapis.com/token")
        self._http = http or httpx.Client(timeout=30)
        self._token: str | None = None
        self._expires_at = 0.0

    @classmethod
    def from_file(cls, path: str | Path, http: httpx.Client | None = None) -> ServiceAccountToken:
        return cls(json.loads(Path(path).read_text(encoding="utf-8")), http)

    def __call__(self) -> str:
        if self._token is None or time.time() > self._expires_at - 60:
            self._refresh()
        assert self._token is not None
        return self._token

    def _refresh(self) -> None:
        from google.auth import jwt

        now = int(time.time())
        claims = {
            "iss": self._email,
            "scope": SCOPE,
            "aud": self._token_uri,
            "iat": now,
            "exp": now + 3600,
        }
        assertion = jwt.encode(self._signer, claims)
        resp = self._http.post(
            self._token_uri,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion.decode() if isinstance(assertion, bytes) else assertion,
            },
        )
        if resp.status_code != 200:
            raise SheetsError(f"Token request failed ({resp.status_code}): {resp.text[:300]}")
        body = resp.json()
        self._token = body["access_token"]
        self._expires_at = now + int(body.get("expires_in", 3600))


class GoogleSheetsSink:
    name = "google_sheets"

    def __init__(
        self,
        spreadsheet_id: str,
        *,
        worksheet: str = "Triage",
        token: Callable[[], str],
        http: httpx.Client | None = None,
    ) -> None:
        self.spreadsheet_id = spreadsheet_id
        self.worksheet = worksheet
        self._token = token
        self._http = http or httpx.Client(timeout=30)
        self._header_checked = False

    def _url(self, a1_range: str, suffix: str = "") -> str:
        target = quote(f"'{self.worksheet}'!{a1_range}", safe="")
        return f"{SHEETS_API}/{self.spreadsheet_id}/values/{target}{suffix}"

    def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._token()}"}
        resp = self._http.request(method, url, headers=headers, **kwargs)
        if resp.status_code != 200:
            raise SheetsError(f"Sheets API {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    def _append(self, rows: list[list[Any]]) -> None:
        self._request(
            "POST",
            self._url("A1", ":append"),
            params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
            json={"values": rows},
        )

    def _ensure_header(self) -> None:
        if self._header_checked:
            return
        first = self._request("GET", self._url("A1:A1"))
        if not first.get("values"):
            self._append([HEADER])
        self._header_checked = True

    def write(self, record: TriageRecord) -> bool:
        self._ensure_header()
        self._append([to_row(record)])
        return True


def to_row(record: TriageRecord) -> list[Any]:
    m, o = record.message, record.outcome
    r, f = o.result, o.result.fields
    return [
        record.processed_at.isoformat(),
        m.id,
        m.received_at.isoformat(),
        m.source.value,
        m.sender_email,
        record.contact_name or "",
        f.company or "",
        f.phone or "",
        r.category.value,
        r.priority.value,
        "yes" if r.needs_reply else "no",
        r.summary,
        f.reference_id or "",
        f.product or "",
        f.amount_usd if f.amount_usd is not None else "",
        f.deadline.isoformat() if f.deadline else "",
        f.city or "",
        round(o.cost_usd, 6),
        o.prompt_version,
    ]
