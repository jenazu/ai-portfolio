import json

from product_content.__main__ import main


def test_dry_run_writes_the_selected_products(tmp_path, capsys):
    out = tmp_path / "new" / "content.json"
    args = ["generate", "--dry-run", "--out", str(out)]
    assert main([*args, "--handle", "cove-side-table", "--handle", "moss-wool-rug"]) == 0
    assert [r["handle"] for r in json.loads(out.read_bytes())] == [
        "cove-side-table",
        "moss-wool-rug",
    ]
    assert "2 written, 0 failed" in capsys.readouterr().out

    assert main([*args, "--limit", "3"]) == 0
    assert len(json.loads(out.read_bytes())) == 3


def test_unknown_product_fails_before_any_call(tmp_path, capsys):
    out = tmp_path / "content.json"
    assert main(["generate", "--dry-run", "--handle", "nope", "--out", str(out)]) == 2
    assert "nope" in capsys.readouterr().err
    assert not out.exists()


def test_budget_stops_the_run(tmp_path, capsys):
    out = tmp_path / "content.json"
    args = ["generate", "--dry-run", "--budget", "0", "--limit", "2", "--out", str(out)]
    assert main(args) == 1
    assert "Budget" in capsys.readouterr().err
