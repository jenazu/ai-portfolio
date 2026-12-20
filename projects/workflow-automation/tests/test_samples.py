import pytest
from pydantic import ValidationError

from workflow_automation.samples import load_samples
from workflow_automation.schemas import Category, InboundMessage, Source, TriageResult

SAMPLES = load_samples()


def message_text(sample) -> str:
    m = sample.message
    return " ".join([m.subject or "", m.body, *m.form_fields.values()]).lower()


def test_sample_set_size_and_unique_ids():
    assert 15 <= len(SAMPLES) <= 20
    ids = [s.message.id for s in SAMPLES]
    assert len(ids) == len(set(ids))


def test_every_category_and_source_is_covered():
    assert {s.expected.category for s in SAMPLES} == set(Category)
    assert {s.message.source for s in SAMPLES} == set(Source)


def test_web_forms_carry_structured_fields():
    for s in SAMPLES:
        if s.message.source is Source.WEB_FORM:
            assert s.message.form_fields, s.message.id


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s.message.id)
def test_labelled_fields_are_stated_in_the_message(sample):
    # Verbatim fields must appear in the text, so labels never ask the model to invent data.
    text = message_text(sample)
    f = sample.expected.fields
    for value in (f.contact_name, f.company, f.phone, f.reference_id):
        if value is not None:
            assert value.lower() in text or value == sample.message.sender_name


def test_spam_needs_no_reply():
    for s in SAMPLES:
        if s.expected.category is Category.SPAM:
            assert s.expected.needs_reply is False


def test_message_rejects_unknown_keys_and_naive_datetimes():
    base = {
        "id": "x-1",
        "source": "email",
        "received_at": "2026-12-20T10:00:00Z",
        "sender_email": "a@b.example",
        "body": "hi",
    }
    InboundMessage.model_validate(base)
    with pytest.raises(ValidationError):
        InboundMessage.model_validate({**base, "unexpected": 1})
    with pytest.raises(ValidationError):
        InboundMessage.model_validate({**base, "received_at": "2026-12-20T10:00:00"})


def test_triage_result_parses_llm_json():
    raw = """{
      "category": "billing", "priority": "high", "needs_reply": true, "confidence": 0.92,
      "summary": "Customer was charged twice for INV-2291 and wants a refund.",
      "fields": {"reference_id": "INV-2291", "amount_usd": 1280}
    }"""
    result = TriageResult.model_validate_json(raw)
    assert result.category is Category.BILLING
    assert result.fields.amount_usd == 1280
    assert result.fields.company is None


def test_triage_result_rejects_out_of_range_confidence():
    with pytest.raises(ValidationError):
        TriageResult(
            category="other", priority="low", summary="x", needs_reply=False, confidence=1.5
        )
