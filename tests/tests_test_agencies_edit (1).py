"""Agencies Edit mode (changed totals, merge, delete) and the bill date order."""

import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from core.date_text import newest_first, parse_loose_date
from modules.agencies import repository, service


@pytest.fixture
def db(tmp_path):
    import core.database as database
    with patch.object(database, "DATABASE_PATH", str(tmp_path / "t.db")):
        database.initialize_database()
        with database.get_connection() as connection:
            connection.execute("INSERT INTO stores (store_name, owner_name, mobile_number, password_hash) VALUES ('S','O','1','x')")
        yield


def _agency(name, bills=(), payments=()):
    agency_id = repository.find_or_create_agency(1, name)
    for text, amount in bills:
        repository.add_bill(1, agency_id, text, amount)
    for amount in payments:
        repository.add_payment(1, agency_id, amount, "2026-11-01")
    return agency_id


# ------------------------------------------------------------ date order
def test_dates_in_many_styles():
    assert parse_loose_date("12/11/2026") == date(2026, 11, 12)
    assert parse_loose_date("12-Nov-26") == date(2026, 11, 12)
    assert parse_loose_date("2026-11-12") == date(2026, 11, 12)
    assert parse_loose_date("Nov 12, 2026") == date(2026, 11, 12)
    assert parse_loose_date("") is None and parse_loose_date("abc") is None and parse_loose_date("31/02/2026") is None


def test_bills_newest_date_first_unreadable_last():
    bills = [
        {"bill_id": 1, "invoice_date": "01/11/2026"}, {"bill_id": 2, "invoice_date": ""},
        {"bill_id": 3, "invoice_date": "20/11/2026"}, {"bill_id": 4, "invoice_date": "05/10/2026"},
        {"bill_id": 5, "invoice_date": "20/11/2026"},
    ]
    assert [b["bill_id"] for b in newest_first(bills)] == [5, 3, 1, 4, 2]


def test_agency_details_list_bills_by_bill_date(db):
    agency_id = _agency("A One", bills=[("01/10/2026", 100), ("15/11/2026", 200), ("20/10/2026", 300)])
    details = service.get_all_agency_details(1)[agency_id]
    assert [b["invoice_date"] for b in details["bills"]] == ["15/11/2026", "20/10/2026", "01/10/2026"]
    assert service.get_agency_detail(1, agency_id)["total_billed"] == 600


# ------------------------------------------------------------ totals edit
def test_plan_billed_or_paid_edit():
    assert service.plan_total_edit(1000, 400, 1500, 400, 1100) == {"billed": 500.0, "paid": 0.0}
    assert service.plan_total_edit(1000, 400, 1000, 300, 700) == {"billed": 0.0, "paid": -100.0}
    assert service.plan_total_edit(1000, 400, 1000, 400, 600) == {"billed": 0.0, "paid": 0.0}


def test_plan_balance_only_edit():
    assert service.plan_total_edit(1000, 400, 1000, 400, 800) == {"billed": 200.0, "paid": 0.0}
    assert service.plan_total_edit(1000, 400, 1000, 400, 100) == {"billed": 0.0, "paid": 500.0}


def test_plan_rejects_negative_totals():
    assert "error" in service.plan_total_edit(1000, 400, -5, 400, 0)


def test_apply_total_edit_changes_the_ledger_totals(db):
    agency_id = _agency("A One", bills=[("01/10/2026", 1000)], payments=[400])
    assert service.apply_total_edit(1, agency_id, 1000, 400, 1500, 400, 1100)["status"] == "saved"
    detail = service.get_agency_detail(1, agency_id)
    assert detail["total_billed"] == 1500 and detail["total_paid"] == 400 and detail["balance"] == 1100
    assert service.apply_total_edit(1, agency_id, 1500, 400, 1500, 400, 1100)["status"] == "same"
    assert service.apply_total_edit(1, agency_id, 1500, 400, 1200, 400, 800)["status"] == "saved"      # lower total
    assert service.get_agency_detail(1, agency_id)["total_billed"] == 1200
    assert service.apply_total_edit(1, agency_id, 1200, 400, 1200, 400, 0)["status"] == "saved"        # balance to 0
    assert service.get_agency_detail(1, agency_id)["balance"] == 0


# ------------------------------------------------------------ merge / delete
def test_merge_moves_everything_to_the_bigger_agency(db):
    keep = _agency("Pharmagrowth Solutions", bills=[("01/10/2026", 100), ("02/10/2026", 200)], payments=[50])
    other = _agency("Pharmagrowth Sol", bills=[("03/10/2026", 300)], payments=[10])
    details = service.get_all_agency_details(1)
    result = service.merge_agencies(1, [other, keep], details)
    assert result == {"status": "merged", "target": keep, "count": 1}
    ledger = {a["agency_id"]: a for a in service.get_agency_ledger(1)}
    assert list(ledger) == [keep]
    assert ledger[keep]["total_billed"] == 600 and ledger[keep]["total_paid"] == 60


def test_merge_needs_two(db):
    keep = _agency("A One", bills=[("01/10/2026", 100)])
    assert service.merge_agencies(1, [keep], {})["status"] == "few"


def test_delete_removes_agency_and_its_records(db):
    a = _agency("A One", bills=[("01/10/2026", 100)], payments=[10])
    b = _agency("B Two", bills=[("01/10/2026", 500)])
    assert service.delete_agencies(1, [a]) == {"status": "deleted", "count": 1}
    ledger = service.get_agency_ledger(1)
    assert [x["agency_id"] for x in ledger] == [b] and ledger[0]["total_billed"] == 500
    assert service.delete_agencies(1, [])["status"] == "few"


def test_delete_puts_diary_medicines_back_to_the_plain_diary(db):
    from modules.low_stock_diary import repository as diary
    a = _agency("A One", bills=[("01/10/2026", 100)])
    diary_id = diary.add_entry(1, "Crocin", "crocin")
    diary.set_agency(1, [diary_id], a)
    service.delete_agencies(1, [a])
    assert diary.list_entries(1)[0]["agency_id"] is None


# ------------------------------------------------------------ the screen's save / merge / delete steps
def _ui(monkeypatch, db_ready=True):
    import types
    from modules.agencies import ui
    fake = types.SimpleNamespace(session_state={})
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "get_cache_epoch", lambda _s: 0)
    monkeypatch.setattr(ui, "bump_cache_epoch", lambda _s: None)
    monkeypatch.setattr(ui, "_get_all_agency_details_cached", lambda s, e: service.get_all_agency_details(s))
    return ui, fake


def test_typed_totals_are_saved_when_edit_is_switched_off(db, monkeypatch):
    ui, fake = _ui(monkeypatch)
    agency_id = _agency("A One", bills=[("01/10/2026", 1000)], payments=[400])
    fake.session_state[ui._PENDING] = {agency_id: {"old_billed": 1000.0, "old_paid": 400.0,
                                                  "billed": 1300.0, "paid": 400.0, "balance": 900.0}}
    ui._save_pending(1)
    assert service.get_agency_detail(1, agency_id)["total_billed"] == 1300
    assert fake.session_state[ui._FLASH][0] == "success" and ui._PENDING not in fake.session_state


def test_typed_totals_are_not_applied_over_a_changed_ledger(db, monkeypatch):
    ui, fake = _ui(monkeypatch)
    agency_id = _agency("A One", bills=[("01/10/2026", 1000)], payments=[400])
    fake.session_state[ui._PENDING] = {agency_id: {"old_billed": 900.0, "old_paid": 400.0,       # screen was out of date
                                                  "billed": 1300.0, "paid": 400.0, "balance": 900.0}}
    ui._save_pending(1)
    assert service.get_agency_detail(1, agency_id)["total_billed"] == 1000


def test_merge_button_merges_and_refreshes_other_screens(db, monkeypatch):
    ui, fake = _ui(monkeypatch)
    a = _agency("Pharmagrowth Solutions", bills=[("01/10/2026", 100), ("02/10/2026", 50)])
    b = _agency("Pharmagrowth Sol", bills=[("03/10/2026", 300)])
    fake.session_state.update({ui._SELECTED: [a, b], "lsd_state": object(), "lsa_mobiles": object()})
    ui._merge_clicked(1)
    assert [x["agency_id"] for x in service.get_agency_ledger(1)] == [a]
    assert fake.session_state[ui._FLASH][0] == "success"
    assert "lsd_state" not in fake.session_state and ui._SELECTED not in fake.session_state


def test_delete_button_deletes_the_chosen(db, monkeypatch):
    ui, fake = _ui(monkeypatch)
    a = _agency("A One", bills=[("01/10/2026", 100)])
    b = _agency("B Two", bills=[("01/10/2026", 5)])
    fake.session_state[ui._SELECTED] = [a]
    ui._delete_clicked(1)
    assert [x["agency_id"] for x in service.get_agency_ledger(1)] == [b]
    fake.session_state[ui._SELECTED] = []
    ui._delete_clicked(1)
    assert fake.session_state[ui._FLASH][0] == "warning"


def test_bills_of_a_date_come_first_nothing_removed():
    bills = [
        {"bill_id": 3, "invoice_date": "20/11/2026"}, {"bill_id": 2, "invoice_date": ""},
        {"bill_id": 1, "invoice_date": "05-Oct-26"}, {"bill_id": 4, "invoice_date": "2026-10-05"},
    ]
    ordered, found = service.bills_of_date_first(bills, date(2026, 10, 5))
    assert found == 2 and [b["bill_id"] for b in ordered] == [1, 4, 3, 2]
    ordered, found = service.bills_of_date_first(bills, date(2020, 1, 1))
    assert found == 0 and ordered == bills
