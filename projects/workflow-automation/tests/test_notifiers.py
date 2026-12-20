import json

import httpx
import pytest

from workflow_automation.notifiers import (
    ConsoleNotifier,
    NotifyError,
    TelegramNotifier,
    format_alert,
)
from workflow_automation.schemas import Priority


def test_alert_text(make_record):
    text = format_alert(make_record("em-010"))
    assert text.startswith("[URGENT] complaint | urgent priority")
    assert "Greg Lawson" in text
    assert "Ref: HP-10455" in text and "Phone: 971-555-0187" in text
    assert text.endswith("Reply needed")


def test_console_respects_min_priority(make_record, capsys):
    notifier = ConsoleNotifier(Priority.HIGH)
    assert notifier.notify(make_record("wf-006")) is False  # normal
    assert notifier.notify(make_record("em-005")) is True  # high
    assert "em-005" in capsys.readouterr().out


def telegram(handler, **kwargs):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return TelegramNotifier("123:SECRET", "-100777", http=http, **kwargs)


def test_telegram_sends_plain_text(make_record):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": {}})

    assert telegram(handler).notify(make_record("em-010")) is True
    assert seen["url"] == "https://api.telegram.org/bot123:SECRET/sendMessage"
    assert seen["body"]["chat_id"] == "-100777"
    assert "parse_mode" not in seen["body"]
    assert seen["body"]["text"].startswith("[URGENT]")


def test_telegram_skips_low_priority(make_record):
    def handler(request):
        raise AssertionError("should not be called")

    assert telegram(handler).notify(make_record("em-016")) is False


def test_telegram_error_does_not_leak_token(make_record):
    def handler(request):
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    with pytest.raises(NotifyError) as info:
        telegram(handler).notify(make_record("em-010"))
    assert "SECRET" not in str(info.value)
