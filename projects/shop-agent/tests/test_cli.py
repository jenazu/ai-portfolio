import json

from shop_agent.__main__ import main


def test_lists_every_sample_order(capsys):
    assert main(["orders"]) == 0
    out = capsys.readouterr().out
    assert "#3001" in out and "#3040" in out
    assert "40 sample orders, as of 2026-12-22" in out


def test_prints_one_order_with_or_without_the_hash(capsys):
    assert main(["orders", "3028"]) == 0
    plain = capsys.readouterr().out
    assert main(["orders", "#3028"]) == 0
    assert capsys.readouterr().out == plain
    assert json.loads(plain)["number"] == "#3028"


def test_unknown_order_fails(capsys):
    assert main(["orders", "9999"]) == 1
    assert "no sample order #9999" in capsys.readouterr().err


def test_lists_policies_and_prints_one(capsys):
    assert main(["policies"]) == 0
    assert "10 policies" in capsys.readouterr().out
    assert main(["policies", "returns"]) == 0
    assert "30 calendar days" in capsys.readouterr().out
    assert main(["policies", "nope"]) == 1


def test_dry_run_chat(capsys, tmp_path, monkeypatch):
    monkeypatch.setattr("shop_agent.__main__.TRACE_PATH", tmp_path / "chat.jsonl")
    message = "Where is order 3028? elena.vasquez@example.com"
    assert main(["chat", "--dry-run", "-m", message, "-m", "linen sofa"]) == 0
    out = capsys.readouterr().out
    assert "Harbor Dining Table" in out and "cove-linen-sofa" in out
    assert "2 turns, 4 model calls" in out
    assert main(["chat", "--dry-run", "-m", f"Cancel order 3037, {message[-25:]}"]) == 0
    assert "-> team (change_or_cancel_order" in capsys.readouterr().out
