from datetime import date

import pytest

from workflow_automation.__main__ import main, oracle_llm
from workflow_automation.evaluate import field_matches, format_report, run_eval
from workflow_automation.samples import load_samples


@pytest.mark.parametrize(
    ("name", "expected", "actual", "ok"),
    [
        ("phone", "+1 503-555-0142", "(503) 555 0142", True),
        ("phone", "503-555-0142", "503-555-0143", False),
        ("amount_usd", 40000, 40000.0, True),
        ("amount_usd", 40000, 35000, False),
        ("deadline", date(2027, 2, 15), date(2027, 2, 15), True),
        ("company", "Cascade Timber Co.", "cascade timber co", True),
        ("company", "Cascade Timber Co.", "Cascade Timber", False),
        ("product", "stackable dining chairs", "Stackable dining chair", True),
        ("product", "oak desk", "Oak writing desk", True),
        ("product", "custom walnut dining table", "sofa", False),
        ("city", "Portland", None, False),
    ],
)
def test_field_matching(name, expected, actual, ok):
    assert field_matches(name, expected, actual) is ok


def test_oracle_run_scores_perfectly():
    samples = load_samples()
    report = run_eval(samples, oracle_llm(samples))
    summary = report.summary()
    assert summary["samples"] == len(samples)
    assert summary["category_accuracy"] == 1.0
    assert summary["field_accuracy"] == 1.0
    assert summary["errors"] == 0
    assert "Summary:" in format_report(report)


def test_wrong_answers_are_reported():
    from llm_core import FakeLLM
    from workflow_automation.schemas import TriageResult

    sample = load_samples()[0]  # em-001, a high-priority sales lead
    wrong = TriageResult(
        category="support", priority="normal", summary="x", needs_reply=True, confidence=0.5
    ).model_dump_json()
    report = run_eval([sample], FakeLLM([wrong]))
    s = report.scores[0]
    assert not s.category_ok and not s.priority_ok and s.priority_close
    assert report.field_accuracy == 0.0
    assert "(exp sales_lead)" in format_report(report)


def test_cli_dry_run(tmp_path, capsys):
    out = tmp_path / "summary.json"
    assert main(["eval", "--dry-run", "--limit", "3", "--json-out", str(out)]) == 0
    assert "Dry run" in capsys.readouterr().out
    assert '"samples": 3' in out.read_text(encoding="utf-8")
