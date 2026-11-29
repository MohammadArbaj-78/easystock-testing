"""PDF records: Udhar Khata, Low Stock Diary, Agencies (+ the small download button)."""
import sqlite3
from unittest.mock import MagicMock

import pytest

reportlab = pytest.importorskip("reportlab")

from core import pdf_export
from modules.low_stock_diary import ui as diary_ui
from modules.udhar import repository as udhar_repository
from modules.udhar import service as udhar_service


def _is_pdf(data) -> bool:
    return isinstance(data, bytes) and data.startswith(b"%PDF") and b"%%EOF" in data[-20:]


CUSTOMERS = [
    {"customer_id": 1, "name": "Ramesh <Kumar> & Sons", "mobile": "9876543210", "balance": 1250.5, "last_entry_date": "2026-11-03"},
    {"customer_id": 2, "name": "Sunita (हिंदी)", "mobile": "9876543211", "balance": 0, "last_entry_date": None},
    {"customer_id": 3, "name": "Advance wala", "mobile": "9876543212", "balance": -200, "last_entry_date": "2026-11-04"},
]
ENTRIES = [
    {"entry_id": 1, "customer_id": 1, "kind": "gave", "amount": 1500.5, "note": "bill <1>", "entry_date": "2026-11-01"},
    {"entry_id": 2, "customer_id": 1, "kind": "got", "amount": 250, "note": None, "entry_date": "2026-11-03"},
    {"entry_id": 3, "customer_id": 3, "kind": "got", "amount": 200, "note": "", "entry_date": "2026-11-04"},
]


def test_udhar_pdf_builds_with_odd_names_and_empty_data():
    assert _is_pdf(pdf_export.build_udhar_pdf("Arbaj <Store>", CUSTOMERS, ENTRIES))
    assert _is_pdf(pdf_export.build_udhar_pdf("S", [], []))
    assert _is_pdf(pdf_export.build_udhar_pdf("S", CUSTOMERS, []))


def test_udhar_pdf_many_customers_runs_over_pages():
    many = [{"customer_id": i, "name": f"C{i}", "mobile": "9876543210", "balance": i, "last_entry_date": "2026-11-01"} for i in range(1, 150)]
    entries = [{"entry_id": i, "customer_id": i, "kind": "gave", "amount": i, "note": "x", "entry_date": "2026-11-01"} for i in range(1, 150)]
    data = pdf_export.build_udhar_pdf("S", many, entries)
    assert _is_pdf(data) and data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") >= 3


def test_diary_pdf():
    plain = [{"name": "Paracetamol 500mg", "qty": None}, {"name": "Pacadon", "qty": 4}]
    groups = [("New Dhar Medicose", [{"name": "Crocin", "qty": 10}]), ("Empty", [])]
    assert _is_pdf(pdf_export.build_diary_pdf("S", plain, groups))
    assert _is_pdf(pdf_export.build_diary_pdf("S", [], []))


def test_agencies_pdf():
    agencies = [{"agency_id": 1, "agency_name": "New Dhar"}, {"agency_id": 2, "agency_name": "No bills"}]
    details = {1: {
        "bills": [{"invoice_date": "12/11/2026", "grand_total": 5200.5, "created_at": "2026-11-12 10:00:00"}],
        "payments": [{"amount": 4000, "paid_on": "2026-11-15", "created_at": "2026-11-15 11:00:00"}],
    }}
    assert _is_pdf(pdf_export.build_agencies_pdf("S", agencies, details))
    assert _is_pdf(pdf_export.build_agencies_pdf("S", [], {}))


def test_clean_text_and_money_and_dates():
    assert pdf_export.clean_text("Sunita (हिंदी)") == "Sunita (?????)"
    assert pdf_export.clean_text(None) == ""
    assert pdf_export.money(1234.5) == "Rs. 1,234.50"
    assert pdf_export._date_text("2026-11-03") == "03 Nov 2026"
    assert pdf_export._date_text("12/11/2026") == "12/11/2026"
    assert pdf_export._date_text(None) == "-"


def test_error_pdf_is_a_valid_pdf():
    assert _is_pdf(pdf_export._error_pdf("PDF nahi ban payi: bad (thing) \\ here"))


def test_button_makes_the_pdf_only_when_pressed_and_never_raises(monkeypatch):
    fake = MagicMock()
    import streamlit
    monkeypatch.setattr(streamlit, "download_button", fake, raising=False)
    calls = []

    def build():
        calls.append(1)
        return b"%PDF-1.4 fake %%EOF"

    pdf_export.pdf_button("Download", build, "Test", "t1")
    assert calls == []                                   # nothing is built while the screen is drawn
    kwargs = fake.call_args.kwargs
    assert kwargs["on_click"] == "ignore" and kwargs["mime"] == "application/pdf"
    assert kwargs["file_name"].startswith("EasyStock_Test_") and kwargs["file_name"].endswith(".pdf")
    assert kwargs["data"]() == b"%PDF-1.4 fake %%EOF" and calls == [1]

    def broken():
        raise RuntimeError("db down")

    pdf_export.pdf_button("Download", broken, "Test", "t2")
    assert _is_pdf(fake.call_args.kwargs["data"]())      # a one-page PDF that says what went wrong


@pytest.fixture()
def udhar_db(tmp_path, monkeypatch):
    path = str(tmp_path / "udhar.db")

    def connect():
        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        return connection

    import core.database as database
    monkeypatch.setattr(database, "get_connection", connect)
    monkeypatch.setattr(udhar_repository, "ACTIVE_DB_BACKEND", "sqlite")


def test_udhar_service_builds_the_record_from_the_database(udhar_db):
    added = udhar_service.add_customer(1, "Ramesh", "9876543210")
    udhar_service.add_entry(1, added["customer_id"], "gave", 500)
    udhar_service.add_entry(1, added["customer_id"], "got", 200)
    other = udhar_service.add_customer(2, "Other store", "9876543211")
    udhar_service.add_entry(2, other["customer_id"], "gave", 999)
    entries = udhar_repository.list_all_entries(1)
    assert [e["amount"] for e in entries] == [500, 200]          # only this store's entries
    assert _is_pdf(udhar_service.build_pdf(1, "My Store"))


def test_diary_part_of_the_backup_is_a_pdf(monkeypatch):
    from core import backup
    from modules.agencies import service as agencies_service
    from modules.low_stock_diary import service as diary_service
    rows = [{"diary_id": 1, "name": "Dolo", "agency_id": None, "qty": 2}, {"diary_id": 2, "name": "Crocin", "agency_id": 7, "qty": None}]
    monkeypatch.setattr(diary_service, "get_entries", lambda _s: rows)
    monkeypatch.setattr(agencies_service, "get_agency_ledger", lambda _s: [{"agency_id": 7, "agency_name": "Ram Agency"}])
    assert _is_pdf(backup._diary_pdf(1, "S"))


def test_products_pdf_builds_and_handles_empty():
    products = [{"name": f"Medicine {i}", "batch_number": f"B{i}", "expiry_date": "11/27", "quantity": i % 3,
                 "mrp": 10.5, "rate": None} for i in range(120)]
    assert _is_pdf(pdf_export.build_products_pdf("S", products))
    assert _is_pdf(pdf_export.build_products_pdf("S", []))


def test_backup_zip_has_every_part_even_when_one_fails(monkeypatch):
    import io
    import zipfile
    from core import backup

    def fail(store_id, store_name):
        raise RuntimeError("table missing")

    monkeypatch.setattr(backup, "PARTS", (("A.pdf", lambda i, n: b"%PDF-1.4 a"), ("B.pdf", fail)))
    archive = zipfile.ZipFile(io.BytesIO(backup.build_backup_zip(1, "Store")))
    names = set(archive.namelist())
    assert {"A.pdf", "B_problem.txt", "README.txt"} <= names and "B.pdf" not in names
    assert b"table missing" in archive.read("B_problem.txt")


def test_backup_is_one_pdf_with_cover_and_bookmarks(monkeypatch):
    import io
    import pypdf
    from core import backup

    def fail(store_id, store_name):
        raise RuntimeError("table missing")

    products = [{"name": f"Medicine {i}", "batch_number": "B", "expiry_date": "11/27", "quantity": 1, "mrp": 5, "rate": 4}
                for i in range(150)]
    monkeypatch.setattr(backup, "PARTS", (
        ("Products_list.pdf", lambda i, n: pdf_export.build_products_pdf(n, products)),
        ("Udhar_Khata.pdf", lambda i, n: pdf_export.build_udhar_pdf(n, [], [])),
        ("Low_Stock_Diary.pdf", fail),
        ("Agencies_Ledger.pdf", lambda i, n: pdf_export.build_agencies_pdf(n, [], {})),
    ))
    monkeypatch.setattr(backup, "_merge_library", lambda: "pypdf")     # (PyMuPDF itself is not in the test box)
    data = backup.build_backup(1, "My Store")
    assert data.startswith(b"%PDF")
    reader = pypdf.PdfReader(io.BytesIO(data))
    titles = [item.title for item in reader.outline]
    assert titles == ["Products list", "Udhar Khata", "Low Stock Diary", "Agencies"]
    assert len(reader.pages) >= 5
    assert "Products list" in reader.pages[0].extract_text()          # the cover lists the parts
    assert "table missing" in "".join(page.extract_text() for page in reader.pages)


def test_backup_file_name_and_type_follow_the_format():
    from core import backup
    assert backup.file_name().endswith(".pdf") == (backup.mime_type() == "application/pdf")
