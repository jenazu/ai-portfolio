from pydantic import SecretStr

from workflow_automation.__main__ import oracle_llm
from workflow_automation.crm import SqliteCRM
from workflow_automation.pipeline import Pipeline, build_pipeline
from workflow_automation.settings import AppSettings


class RecordingSink:
    name = "recording"

    def __init__(self):
        self.ids = []

    def write(self, record):
        self.ids.append(record.message.id)
        return True


class BrokenNotifier:
    name = "broken"

    def notify(self, record):
        raise RuntimeError("service down")


def test_process_stores_routes_and_is_idempotent(samples):
    sample = samples["em-008"]
    llm = oracle_llm([sample])
    sink = RecordingSink()
    pipeline = Pipeline(llm=llm, crm=SqliteCRM(":memory:"), sinks=[sink])

    first = pipeline.process(sample.message)
    assert first.status == "processed"
    assert first.delivered == ["sqlite_crm", "recording"]

    second = pipeline.process(sample.message)
    assert second.status == "duplicate"
    assert len(llm.calls) == 1  # no LLM call for a duplicate
    assert sink.ids == ["em-008"]


def test_failing_output_does_not_lose_the_message(samples):
    sample = samples["em-010"]
    pipeline = Pipeline(
        llm=oracle_llm([sample]),
        crm=SqliteCRM(":memory:"),
        sinks=[RecordingSink()],
        notifiers=[BrokenNotifier()],
    )
    result = pipeline.process(sample.message)
    assert result.status == "processed"
    assert result.failed == {"broken": "service down"}
    assert pipeline.crm.has_message("em-010")


def test_build_pipeline_enables_outputs_from_settings(tmp_path, samples):
    base = AppSettings(_env_file=None, crm_db_path=tmp_path / "crm.db")
    plain = build_pipeline(oracle_llm([]), base)
    assert plain.sinks == []
    assert [n.name for n in plain.notifiers] == ["console"]

    with_telegram = build_pipeline(
        oracle_llm([]),
        base.model_copy(update={"telegram_bot_token": SecretStr("1:x"), "telegram_chat_id": "42"}),
    )
    assert [n.name for n in with_telegram.notifiers] == ["console", "telegram"]
