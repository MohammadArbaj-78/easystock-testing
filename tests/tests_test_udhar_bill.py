"""A bill sold on credit: stock, Udhar Khata entry, Hisaab record, WhatsApp text."""

import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from core import timefmt
from modules.daily_sales import service as daily
from modules.sales import udhar_bill
from modules.udhar import repository as urepo, service as userv


@pytest.fixture
def db(tmp_path):
    import core.database as database
    with patch.object(database, "DATABASE_PATH", str(tmp_path / "t.db")):
        database.initialize_database()
        with database.get_connection() as connection:
            connection.execute("INSERT INTO stores (store_name, owner_name, mobile_number, password_hash) VALUES ('S','O','1','x')")
        yield


def _line(i=1, name="Dolo 650", qty=2, mrp=30.0, rate=20.0):
    return {"id": i, "kind": "unlisted", "name": name, "product_id": None, "mrp": mrp, "rate": rate,
            "pack": None, "stock_units": None, "lots": [], "raw_lots": [], "qty": qty}


def _fake_sell(store_id, lines):
    return {"sold": [l["id"] for l in lines], "failed": {}}


def test_check_rules():
    lines = [_line(qty=2, mrp=30)]                     # total 60
    new = {"customer_id": 0, "name": "Ravi", "mobile": "9876543210"}
    assert udhar_bill.check(lines, new, "")["paid"] == 0
    assert udhar_bill.check(lines, new, "20")["paid"] == 20
    assert "error" in udhar_bill.check(lines, new, "60")          # fully paid = not udhar
    assert "error" in udhar_bill.check(lines, new, "abc")
    assert "error" in udhar_bill.check(lines, {**new, "mobile": "123"}, "")
    assert "error" in udhar_bill.check(lines, {**new, "name": ""}, "")
    assert "error" in udhar_bill.check(lines, {"customer_id": 0}, "")
    assert "error" not in udhar_bill.check(lines, {"customer_id": 5}, "")   # existing: no name needed


def test_new_customer_full_flow(db):
    lines = [_line(1, "Dolo 650", 2, 30), _line(2, "Crocin", 1, 100)]       # total 160
    with patch("modules.sales.bill_service.sell_bill", side_effect=_fake_sell):
        out = udhar_bill.sell_on_udhar(1, "Damke Medical", lines, {}, {"customer_id": 0, "name": "Ravi", "mobile": "9876543210"}, 60)
    assert out["entry_ok"] and out["credit"] == 100 and out["balance"] == 100
    customer = urepo.list_customers(1)[0]
    assert customer["name"] == "Ravi" and customer["balance"] == 100
    entry = urepo.list_entries(1, customer["customer_id"])[0]
    assert entry["kind"] == "gave" and entry["amount"] == 100
    assert "Dolo 650 x 2" in entry["note"] and "Crocin" in entry["note"] and "mila" in entry["note"]
    assert "whatsapp://send?phone=919876543210" in out["whatsapp"] and "Crocin" in out["whatsapp"].replace("%20", " ")
    report = daily.build_report(1, "day", timefmt.today_ist())
    assert report["sales"] == 160 and report["credit"] == 100 and report["galla"] == 60


def test_existing_customer_balance_adds_up(db):
    cid = userv.add_customer(1, "Sita", "9123456789")["customer_id"]
    userv.add_entry(1, cid, "gave", 50, "purana")
    with patch("modules.sales.bill_service.sell_bill", side_effect=_fake_sell):
        out = udhar_bill.sell_on_udhar(1, "S", [_line(qty=1, mrp=30)], {}, {"customer_id": cid}, 0)
    assert out["balance"] == 80 and len(urepo.list_customers(1)) == 1


def test_same_mobile_reuses_customer(db):
    with patch("modules.sales.bill_service.sell_bill", side_effect=_fake_sell):
        for _ in range(2):
            udhar_bill.sell_on_udhar(1, "S", [_line(qty=1, mrp=30)], {}, {"customer_id": 0, "name": "Ravi", "mobile": "98765 43210"}, 0)
    customers = urepo.list_customers(1)
    assert len(customers) == 1 and customers[0]["balance"] == 60


def test_nothing_sold_nothing_written(db):
    with patch("modules.sales.bill_service.sell_bill", return_value={"sold": [], "failed": {1: "no stock"}}):
        out = udhar_bill.sell_on_udhar(1, "S", [_line()], {}, {"customer_id": 0, "name": "Ravi", "mobile": "9876543210"}, 0)
    assert out["error"] and urepo.list_customers(1)[0]["balance"] == 0
    assert daily.build_report(1, "day", timefmt.today_ist())["line_count"] == 0


def test_entry_failure_is_reported_but_sale_stays(db):
    with patch("modules.sales.bill_service.sell_bill", side_effect=_fake_sell), \
         patch.object(userv, "add_entry", side_effect=RuntimeError("db")):
        out = udhar_bill.sell_on_udhar(1, "S", [_line(qty=1, mrp=30)], {}, {"customer_id": 0, "name": "Ravi", "mobile": "9876543210"}, 0)
    assert out["sold"] == [1] and out["entry_ok"] is False


def test_old_udhar_paid_back_enters_the_galla(db):
    cid = userv.add_customer(1, "Sita", "9123456789")["customer_id"]
    userv.add_entry(1, cid, "got", 40, "wapas")
    report = daily.build_report(1, "day", userv.today_ist())
    assert report["received"] == 40 and report["galla"] == 40
