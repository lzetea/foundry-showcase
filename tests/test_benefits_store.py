from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from agents.benefits.tools.store import DemoStore


@pytest.fixture
def store(tmp_path: Path) -> DemoStore:
    return DemoStore(tmp_path / "demo.sqlite3")


def test_ticket_replays_and_restarts_preserve_number(store: DemoStore):
    draft = store.draft_ticket({"category": "network", "priority": "P3", "summary": "Synthetic VPN issue"})
    ticket = store.create_ticket(draft["draft_id"])
    assert ticket["ticket_number"].startswith("MOCK-INC-")
    assert ticket["status"] == "mock_created"
    assert DemoStore(store.path).create_ticket(draft["draft_id"]) == ticket
    assert store.get_ticket(ticket["ticket_number"]) == ticket


def test_concurrent_ticket_creation_is_idempotent(store: DemoStore):
    draft = store.draft_ticket({"summary": "Synthetic VPN issue"})
    with ThreadPoolExecutor(max_workers=4) as executor:
        tickets = list(executor.map(lambda _: store.create_ticket(draft["draft_id"]), range(8)))
    assert len({ticket["ticket_number"] for ticket in tickets}) == 1


def test_reports_and_delivery_are_persistent_and_never_claim_a_send(store: DemoStore):
    payload = {"country": "ES", "month": "2026-09", "markdown": "# Synthetic review"}
    report = store.save_report(payload)
    assert store.save_report(payload) == report
    recipients = [{"email": "sdm-es@example.invalid", "synthetic": True}]
    receipt = store.distribute_report(report["report_id"], "teams", recipients)
    assert receipt["status"] == "simulated"
    assert receipt["delivered"] is False
    reopened = DemoStore(store.path)
    assert reopened.get_report(report["report_id"]) == report
    assert reopened.distribute_report(report["report_id"], "teams", recipients) == receipt
    assert reopened.distribute_report(report["report_id"], "outlook", recipients)["receipt_id"] != receipt["receipt_id"]


def test_changed_report_facts_get_a_new_id(store: DemoStore):
    first = store.save_report({"country": "ES", "month": "2026-09", "markdown": "Version A"})
    second = store.save_report({"country": "ES", "month": "2026-09", "markdown": "Version B"})
    assert first["report_id"] != second["report_id"]


@pytest.mark.parametrize("identifier", ["", "../../file", "' OR 1=1; --", "not-a-uuid"])
def test_invalid_ids_are_explicit_errors(store: DemoStore, identifier: str):
    with pytest.raises(ValueError):
        store.create_ticket(identifier)
    with pytest.raises(ValueError):
        store.get_report(identifier)


def test_unknown_state_and_bad_channels_are_errors(store: DemoStore):
    with pytest.raises(ValueError, match="not found"):
        store.create_ticket("00000000-0000-0000-0000-000000000000")
    with pytest.raises(ValueError, match="not found"):
        store.get_ticket("MOCK-INC-999999")
    report = store.save_report({"country": "ES", "month": "2026-09", "markdown": "Synthetic"})
    with pytest.raises(ValueError, match="channel"):
        store.distribute_report(report["report_id"], "sms", [{"synthetic": True}])
    with pytest.raises(ValueError, match="recipients"):
        store.distribute_report(report["report_id"], "teams", [])


@pytest.mark.parametrize("number", ["MOCK-INC-" + "9" * 100, "MOCK-INC--1", "INC-000001", None])
def test_invalid_ticket_numbers_do_not_reach_sqlite(store, number):
    with pytest.raises(ValueError, match="MOCK-INC"):
        store.get_ticket(number)
