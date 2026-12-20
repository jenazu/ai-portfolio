import json

import pytest

from llm_core import CostTracker, FakeLLM
from workflow_automation.prompts import SYSTEM_PROMPT, render_message
from workflow_automation.samples import load_samples
from workflow_automation.schemas import Category, Priority
from workflow_automation.triage import (
    TRIAGE_SCHEMA,
    TriageError,
    apply_business_rules,
    triage,
)

SAMPLES = {s.message.id: s for s in load_samples()}

VALID = {
    "category": "billing",
    "priority": "high",
    "summary": "Charged twice for INV-2291; wants the duplicate refunded.",
    "needs_reply": True,
    "fields": {
        "contact_name": "Tom Becker",
        "company": "Becker Dental Group",
        "phone": None,
        "reference_id": "INV-2291",
        "product": None,
        "amount_usd": 1280,
        "deadline": None,
        "city": None,
    },
    "confidence": 0.95,
}


def test_triage_sends_schema_prompt_and_low_effort():
    llm = FakeLLM([json.dumps(VALID)])
    outcome = triage(SAMPLES["em-008"].message, llm)
    call = llm.calls[0]
    assert call.system == SYSTEM_PROMPT
    assert call.output_schema == TRIAGE_SCHEMA
    assert call.messages[0].content == render_message(SAMPLES["em-008"].message)
    assert outcome.result.fields.reference_id == "INV-2291"
    assert outcome.attempts == 1
    assert outcome.cost_usd > 0


def test_invalid_output_is_retried_with_the_error():
    tracker = CostTracker()
    llm = FakeLLM(["not json", "```json\n" + json.dumps(VALID) + "\n```"], tracker=tracker)
    outcome = triage(SAMPLES["em-008"].message, llm)
    assert outcome.attempts == 2
    assert [m.role for m in llm.calls[0].messages] == ["user"]
    retry = llm.calls[1].messages
    assert [m.role for m in retry] == ["user", "assistant", "user"]
    assert "invalid" in retry[-1].content
    # Both attempts are paid for.
    assert tracker.calls == 2
    assert outcome.cost_usd == pytest.approx(tracker.cost_usd)


def test_gives_up_after_max_attempts():
    with pytest.raises(TriageError):
        triage(SAMPLES["em-008"].message, FakeLLM(["{}", "{}"]))


def test_spam_rule_overrides_model():
    from workflow_automation.schemas import TriageResult

    result = TriageResult(
        category="spam", priority="high", summary="x", needs_reply=True, confidence=0.9
    )
    fixed = apply_business_rules(result)
    assert fixed.priority is Priority.LOW
    assert fixed.needs_reply is False
    assert apply_business_rules(result.model_copy(update={"category": Category.BILLING})) == (
        result.model_copy(update={"category": Category.BILLING})
    )


def test_render_message_includes_form_fields_and_date():
    text = render_message(SAMPLES["wf-002"].message)
    assert "<form_fields>" in text and "budget: $2,500-3,500" in text
    assert "<received_at>2026-12-14T13:40:00-08:00</received_at>" in text


def test_schema_is_strict():
    assert TRIAGE_SCHEMA["additionalProperties"] is False
    assert set(TRIAGE_SCHEMA["required"]) == set(TRIAGE_SCHEMA["properties"])
