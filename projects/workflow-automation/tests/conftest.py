import pytest

from workflow_automation.__main__ import oracle_llm
from workflow_automation.records import TriageRecord
from workflow_automation.samples import load_samples
from workflow_automation.triage import triage


@pytest.fixture(scope="session")
def samples():
    return {s.message.id: s for s in load_samples()}


@pytest.fixture
def make_record(samples):
    """A TriageRecord whose result equals the sample's labels."""

    def make(message_id: str) -> TriageRecord:
        sample = samples[message_id]
        outcome = triage(sample.message, oracle_llm([sample]))
        return TriageRecord(message=sample.message, outcome=outcome)

    return make
