import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from modules.sales import bill_service


def _line():
    return {"id": 1, "kind": "unlisted", "name": "Dolo 650", "product_id": None, "mrp": 30.0, "rate": None,
            "pack": None, "stock_units": None, "lots": [], "raw_lots": [], "qty": 2}


def test_bill_rows_are_plain_data():
    rows = bill_service.bill_rows([_line()])
    assert rows[0]["name"] == "Dolo 650" and rows[0]["qty"] == "2" and rows[0]["amount"] == 60.0
    json.dumps(rows)                                # must be JSON-able (cache key)
    assert "₹" not in rows[0]["mrp"]


def test_bill_pdf_is_a_real_pdf():
    from core import pdf_export
    rows = bill_service.bill_rows([_line()])
    data = pdf_export.build_bill_pdf("Damke Medical", rows, 60.0,
                                     {"name": "Ravi", "mobile": "9999999999", "doctor": "", "address": ""}, "DL-123")
    assert data[:5] == b"%PDF-" and len(data) > 1000


def test_share_script_is_valid_and_keyed():
    from core import share_file
    assert "navigator.share" in share_file._LISTENER and "canShare" in share_file._LISTENER
