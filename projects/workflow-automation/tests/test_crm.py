from workflow_automation.crm import SqliteCRM


def test_write_creates_contact_and_ticket(make_record):
    crm = SqliteCRM(":memory:")
    assert crm.write(make_record("em-008")) is True
    [ticket] = crm.tickets()
    assert ticket["message_id"] == "em-008"
    assert ticket["category"] == "billing"
    assert ticket["priority"] == "high"
    assert ticket["needs_reply"] is True
    assert ticket["fields"]["reference_id"] == "INV-2291"
    assert ticket["contact_company"] == "Becker Dental Group"
    assert ticket["prompt_version"].startswith("triage-")


def test_same_message_is_stored_once(make_record):
    crm = SqliteCRM(":memory:")
    record = make_record("em-001")
    assert crm.write(record) is True
    assert crm.write(record) is False
    assert crm.has_message("em-001")
    assert len(crm.tickets()) == 1


def test_contact_is_upserted_and_keeps_known_fields(make_record):
    crm = SqliteCRM(":memory:")
    first = make_record("em-013")  # has company and phone
    crm.write(first)
    later_msg = first.message.model_copy(update={"id": "em-013b"})
    later_result = first.outcome.result.model_copy(
        update={"fields": first.outcome.result.fields.model_copy(update={"phone": None})}
    )
    later = first.model_copy(
        update={
            "message": later_msg,
            "outcome": first.outcome.model_copy(update={"result": later_result}),
        }
    )
    crm.write(later)
    [contact] = crm.contacts()
    assert contact["phone"] == "360-555-0129"
    assert len(crm.tickets()) == 2


def test_file_database_persists(tmp_path, make_record):
    path = tmp_path / "sub" / "crm.db"
    crm = SqliteCRM(path)
    crm.write(make_record("em-005"))
    crm.close()
    assert SqliteCRM(path).has_message("em-005")
