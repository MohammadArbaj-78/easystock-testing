"""Hisaab: money records of a bill, galla / margin, periods, IST time, address."""

import sys
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from core import timefmt
from modules.daily_sales import repository, service


@pytest.fixture
def db(tmp_path):
    import core.database as database
    with patch.object(database, "DATABASE_PATH", str(tmp_path / "t.db")):
        database.initialize_database()
        with database.get_connection() as connection:
            connection.execute("INSERT INTO stores (store_name, owner_name, mobile_number, password_hash) VALUES ('S','O','1','x')")
        yield


def _line(name="Dolo 650", qty=2, mrp=30.0, rate=20.0, pack=None):
    return {"id": 1, "kind": "unlisted", "name": name, "product_id": None, "mrp": mrp, "rate": rate,
            "pack": pack, "stock_units": None, "lots": [], "raw_lots": [], "qty": qty}


def test_time_is_shown_in_ist_from_both_stored_shapes():
    assert timefmt.format_ist("2026-10-08 10:33:08") == "08 Oct 2026, 04:03 PM"
    assert timefmt.format_ist("2026-10-08T10:33:08.936458+00:00") == "08 Oct 2026, 04:03 PM"
    assert timefmt.format_ist("garbage") == "garbage"


def test_sales_history_uses_it():
    from modules.sales import ui
    assert ui._format_sold_at("2026-10-08T10:33:08.936458+00:00") == "08 Oct 2026, 04:03 PM"


def test_cost_known_and_unknown():
    assert service.cost_of_line(_line(qty=2, rate=20.0)) == 40.0
    assert service.cost_of_line(_line(qty=5, rate=30.0, pack=10)) == 15.0     # 5 tablets of a 10-pack
    assert service.cost_of_line(_line(rate=None)) is None


def test_record_and_report(db):
    n = service.record_bill(1, [_line("A", 2, 30, 20), _line("B", 1, 100, None)], {"name": "Ravi"})
    assert n == 2
    report = service.build_report(1, "day", timefmt.today_ist())
    assert report["line_count"] == 2 and report["sales"] == 160.0
    assert report["galla"] == 160.0 and report["credit"] == 0
    assert report["margin"] == 20.0 and report["margin_unknown_lines"] == 1   # only A has a rate
    assert {l["customer"] for l in report["lines"]} == {"Ravi"}


def test_credit_is_spread_and_leaves_the_galla(db):
    service.record_bill(1, [_line("A", 2, 30, 20), _line("B", 1, 100, 50)], {"name": "Ravi"}, credit_amount=100)
    report = service.build_report(1, "day", timefmt.today_ist())
    assert report["sales"] == 160.0 and report["credit"] == 100.0 and report["galla"] == 60.0


def test_nothing_known_means_margin_pata_nahi(db):
    service.record_bill(1, [_line("A", 1, 30, None)])
    assert service.build_report(1, "day", timefmt.today_ist())["margin"] is None


def test_recording_never_raises():
    with patch.object(repository, "add_records", side_effect=RuntimeError("db down")):
        assert service.record_bill(1, [_line()]) == 0


def test_day_boundary_is_indian_midnight(db):
    # 2026-12-09 19:00 UTC = 10 Dec 00:30 IST -> belongs to the 10th, not the 9th
    from core.database import get_connection
    with get_connection() as c:
        c.execute("INSERT INTO sale_records (store_id, sold_at, medicine_name, amount) VALUES (1, '2026-12-09 19:00:00', 'X', 50)")
    assert service.build_report(1, "day", date(2026, 12, 10))["sales"] == 50.0
    assert service.build_report(1, "day", date(2026, 12, 9))["sales"] == 0


def test_periods_and_breakdown(db):
    from core.database import get_connection
    with get_connection() as c:
        for stamp, amount in (("2026-11-05 06:00:00", 100), ("2026-12-01 06:00:00", 50), ("2026-12-20 06:00:00", 25)):
            c.execute("INSERT INTO sale_records (store_id, sold_at, medicine_name, amount, cost) VALUES (1, ?, 'X', ?, ?)",
                      (stamp, amount, amount / 2))
    assert service.period_range("quarter", date(2026, 11, 15))[:2] == (date(2026, 10, 1), date(2026, 12, 31))
    assert service.period_range("month", date(2026, 2, 10))[:2] == (date(2026, 2, 1), date(2026, 2, 28))
    month = service.build_report(1, "month", date(2026, 12, 3))
    assert month["sales"] == 75.0 and len(month["breakdown"]) == 2 and month["margin"] == 37.5
    year = service.build_report(1, "year", date(2026, 1, 1))
    assert year["sales"] == 175.0 and [b["label"] for b in year["breakdown"]] == ["Dec 2026", "Nov 2026"]


def test_old_sales_without_money_still_listed(db):
    from core.database import get_connection
    with get_connection() as c:
        c.execute("INSERT INTO sales_history (store_id, product_id, medicine_name, batch_number, sold_quantity, sold_at) "
                  "VALUES (1, 1, 'Combiflam', 'B1', 1, '2026-10-08 10:33:08')")
    report = service.build_report(1, "day", date(2026, 10, 8))
    assert report["line_count"] == 0 and report["old_rows"][0]["name"] == "Combiflam"


def test_address_saved_and_printed(db):
    from modules.billing import service as billing
    assert billing.get_store_address(1) == ""
    billing.save_store_address(1, "  Main  Road,   Latur ")
    assert billing.get_store_address(1) == "Main Road, Latur"
    page = billing.build_bill_body_html("Damke Medical", [_line()], None, None, dl_number="DL1", address="Main Road, Latur")
    assert "Main Road, Latur" in page
    assert "Main Road" not in billing.build_bill_body_html("Damke Medical", [_line()])
    from core import pdf_export
    assert pdf_export.build_bill_pdf("S", [{"name": "A", "qty": "1", "mrp": "Rs. 5", "amount": 5}], 5, {}, "DL", "Main Road")[:5] == b"%PDF-"
