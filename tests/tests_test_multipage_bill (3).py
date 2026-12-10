"""A bill printed on 2-5 pages: one review, one save, one bill with all photos."""
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st

from core import bill_pages
from modules.invoice_scan import review_service as rs


@pytest.fixture(autouse=True)
def clean():
    st.session_state.pop(rs._SESSION_KEY, None)
    for key in [k for k in list(st.session_state.keys()) if str(k).startswith(("review_header_", rs.PAGE_UPLOADER_PREFIX))]:
        del st.session_state[key]
    yield
    st.session_state.pop(rs._SESSION_KEY, None)


def _start():
    rs.initialise_review_session(
        "h1", "p1.jpg", [{"name": "Dolo", "quantity": "10"}],
        ocr_metadata={"medicine_count": 1, "extraction_time_seconds": 2.0},
        invoice_header={"agency_name": "Sharma", "invoice_date": "01-12-2026", "grand_total": ""},
        image_bytes=b"one", image_content_type="image/jpeg",
    )


def test_split_and_join_roundtrip():
    assert bill_pages.split_pages(None, None) == []
    assert bill_pages.split_pages("a.jpg", "image/jpeg") == [("a.jpg", "image/jpeg")]
    assert bill_pages.split_pages("a.jpg|b.pdf", "image/jpeg|application/pdf") == [
        ("a.jpg", "image/jpeg"), ("b.pdf", "application/pdf")]
    assert bill_pages.split_pages("a.jpg|b.jpg", "image/jpeg") == [
        ("a.jpg", "image/jpeg"), ("b.jpg", "image/jpeg")]
    assert bill_pages.join_values(["a", "b"]) == "a|b"
    assert bill_pages.all_paths([{"image_path": "a|b"}, {"image_path": None}, {"image_path": "c"}]) == ["a", "b", "c"]


def test_add_page_merges_medicines_total_and_photo():
    _start()
    assert rs.page_count() == 1 and rs.can_add_page()
    rs.add_page("h2", "p2.jpg", [{"name": "Zinc"}, {"name": "Crocin"}],
                ocr_metadata={"extraction_time_seconds": 3.0},
                invoice_header={"agency_name": "Other", "grand_total": "1515.00"},
                image_bytes=b"two", image_content_type="image/png")
    assert [m["name"] for m in rs.get_medicines()] == ["Dolo", "Zinc", "Crocin"]
    header = rs.get_invoice_header()
    assert header["grand_total"] == "1515.00"          # empty total filled from this page
    assert header["agency_name"] == "Sharma"           # page 1's name is kept
    assert rs.page_count() == 2
    assert rs.get_extra_images() == [(b"two", "image/png")]
    assert rs.get_ocr_metadata()["extraction_time_seconds"] == 5.0
    assert rs.has_page("h1") and rs.has_page("h2") and not rs.has_page("h3")


def test_same_page_twice_is_ignored_and_limit_is_five():
    _start()
    rs.add_page("h2", "p2", [{"name": "A"}])
    rs.add_page("h2", "p2", [{"name": "A"}])
    assert rs.page_count() == 2 and len(rs.get_medicines()) == 2
    rs.add_page("h3", "p3", [])                        # a last page with only the total
    assert rs.page_count() == 3 and rs.can_add_page()
    rs.add_page("h4", "p4", [])
    rs.add_page("h5", "p5", [])
    assert rs.page_count() == 5 and not rs.can_add_page()


def test_no_more_pages_after_save():
    _start()
    st.session_state[rs._SESSION_KEY]["save_result"] = {"saved": 1}
    assert not rs.can_add_page()


def test_clear_session_forgets_pages_and_uploaders():
    _start()
    rs.add_page("h2", "p2", [])
    st.session_state[rs.PAGE_UPLOADER_PREFIX + "3"] = object()
    rs.clear_session()
    assert rs.page_count() == 0
    assert rs.PAGE_UPLOADER_PREFIX + "3" not in st.session_state


def test_bill_keeps_all_photos_on_one_row():
    from modules.agencies import service
    calls = []
    with patch("core.supabase_storage.upload_invoice_image",
               side_effect=lambda s, d, c: f"{s}/{d.decode()}") as up, \
         patch.object(service.agencies_repository, "find_or_create_agency", return_value=7), \
         patch.object(service.agencies_repository, "add_bill",
                      side_effect=lambda *a, **k: calls.append((a, k)) or 99):
        result = service.record_bill_from_invoice_header(
            5, {"agency_name": "Sharma", "grand_total": "100", "invoice_date": "x"},
            image_bytes=b"one", image_content_type="image/jpeg",
            extra_images=[(b"two", "application/pdf"), (b"three", "image/png")])
    assert result["recorded"] and up.call_count == 3
    args, kwargs = calls[0]
    assert kwargs["image_path"] == "5/one|5/two|5/three"
    assert kwargs["image_content_type"] == "image/jpeg|application/pdf|image/png"


def test_one_page_bill_is_stored_exactly_as_before():
    from modules.agencies import service
    calls = []
    with patch("core.supabase_storage.upload_invoice_image", return_value="5/a.jpg"), \
         patch.object(service.agencies_repository, "find_or_create_agency", return_value=7), \
         patch.object(service.agencies_repository, "add_bill",
                      side_effect=lambda *a, **k: calls.append(k) or 1):
        service.record_bill_from_invoice_header(
            5, {"agency_name": "S", "grand_total": "100"}, image_bytes=b"x", image_content_type="image/jpeg")
    assert calls[0]["image_path"] == "5/a.jpg" and calls[0]["image_content_type"] == "image/jpeg"


def test_last_page_total_replaces_earlier_ones():
    rs.initialise_review_session("h1", "p1", [], {}, {"grand_total": "900"}, b"a", "image/jpeg")   # a page total
    v0 = rs.get_header_version()
    rs.add_page("h2", "p2", [], invoice_header={"grand_total": "Rs. 1,516.00"})
    assert rs.get_invoice_header()["grand_total"] == "1516.00"        # replaced, NOT 2416
    assert rs.get_header_version() == v0 + 1
    rs.add_page("h3", "p3", [], invoice_header={"grand_total": "2200"})
    assert rs.get_invoice_header()["grand_total"] == "2200.00"        # the last page wins again
    rs.add_page("h4", "p4", [], invoice_header={"grand_total": ""})
    assert rs.get_invoice_header()["grand_total"] == "2200.00"        # an empty last page never erases it


def test_empty_block_is_filled_by_a_later_page():
    rs.initialise_review_session("h1", "p1", [], {}, {"grand_total": ""}, b"a", "image/jpeg")
    rs.add_page("h2", "p2", [], invoice_header={"grand_total": "500"})
    assert rs.get_invoice_header()["grand_total"] == "500.00"


def test_apply_header_value_refreshes_the_box():
    rs.initialise_review_session("h1", "p1", [], {}, {"agency_name": "Sharma"}, b"a", "image/jpeg")
    v0 = rs.get_header_version()
    rs.apply_header_value("agency_name", "Sharma Medical Agency")
    assert rs.get_invoice_header()["agency_name"] == "Sharma Medical Agency" and rs.get_header_version() == v0 + 1


def test_page_without_total_changes_nothing():
    rs.initialise_review_session("h1", "p1", [], {}, {"grand_total": "900"}, b"a", "image/jpeg")
    v0 = rs.get_header_version()
    rs.add_page("h2", "p2", [], invoice_header={"grand_total": ""})
    assert rs.get_invoice_header()["grand_total"] == "900" and rs.get_header_version() == v0
    assert rs.last_page_name() == "p2"
