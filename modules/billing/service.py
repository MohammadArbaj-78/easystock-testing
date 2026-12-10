"""Billing service - the store's seal/sign image and the printable bill.

No Streamlit, no SQL. The bill is built as plain HTML (inline styles only,
so the same text works inside the page as a preview and inside the print
page). All amounts come from modules/sales/bill_service.py.
"""

import base64
import html
import io
from datetime import datetime

from core.exceptions import ValidationError
from modules.billing import repository as billing_repository
from modules.sales import bill_service

MAX_SEAL_UPLOAD_BYTES = 3 * 1024 * 1024
_SEAL_MAX_SIZE = (500, 250)


# ---------------------------------------------------------------------------
# Seal / sign image
# ---------------------------------------------------------------------------

def get_seal_sign(store_id: int):
    """The store's seal/sign as a data-URI string, or None if not uploaded."""
    return billing_repository.get_seal_sign(store_id)


def get_bill_settings(store_id: int) -> dict:
    """{"seal_sign_image": data-URI or None, "dl_number": text or None}."""
    return billing_repository.get_bill_settings(store_id)


def save_dl_number(store_id: int, dl_number: str) -> None:
    """Save the store's Drug Licence (DL) number. It is the same on every bill,
    so it is typed once and printed under the store name. Empty = not printed."""
    cleaned = " ".join((dl_number or "").split())
    if len(cleaned) > 80:
        raise ValidationError("DL number bahut lamba hai.")
    billing_repository.save_dl_number(store_id, cleaned)


def get_store_address(store_id: int) -> str:
    """The store's address (printed under the store name on every bill)."""
    return billing_repository.get_store_address(store_id)


def save_store_address(store_id: int, address: str) -> None:
    """Save the store's address. Typed once, printed on every bill. Empty = not printed."""
    cleaned = " ".join((address or "").split())
    if len(cleaned) > 200:
        raise ValidationError("Address bahut lamba hai (200 akshar tak).")
    billing_repository.save_store_address(store_id, cleaned)


def save_seal_sign(store_id: int, file_bytes: bytes) -> None:
    """Validate, shrink and save an uploaded seal/sign image. It stays until
    the store uploads another one.

    Raises:
        ValidationError: Empty / too big file, or not a readable image.
    """
    from PIL import Image, ImageOps

    if not file_bytes:
        raise ValidationError("Image file khaali hai.")
    if len(file_bytes) > MAX_SEAL_UPLOAD_BYTES:
        raise ValidationError("Image 3 MB se chhoti honi chahiye.")
    try:
        image = Image.open(io.BytesIO(file_bytes))
        image.load()
        try:
            image = ImageOps.exif_transpose(image)         # a phone photo's own "this side up" note
        except Exception:
            pass
        image = image.convert("RGBA")
    except Exception:
        raise ValidationError("Ye image file padhi nahi ja saki. PNG ya JPG upload karo.")

    if image.height > image.width:                         # standing picture -> lying (landscape)
        image = image.rotate(-90, expand=True)
    _store_seal_image(store_id, image)


def _store_seal_image(store_id: int, image) -> None:
    image.thumbnail(_SEAL_MAX_SIZE)            # small enough to keep in the database
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    billing_repository.save_seal_sign(store_id, f"data:image/png;base64,{encoded}")


def rotate_seal_sign(store_id: int, clockwise: bool = True) -> None:
    """Turn the saved seal / sign a quarter turn (for a picture that came out
    the wrong way round).

    Raises:
        ValidationError: No seal / sign is saved yet.
    """
    from PIL import Image

    uri = billing_repository.get_seal_sign(store_id)
    if not uri or "," not in uri:
        raise ValidationError("Seal / sign abhi upload nahi hui.")
    image = Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1]))).convert("RGBA")
    _store_seal_image(store_id, image.rotate(-90 if clockwise else 90, expand=True))


# ---------------------------------------------------------------------------
# The bill
# ---------------------------------------------------------------------------

def _now_text() -> str:
    """Current date and time for the bill, in Indian time where the system
    knows it (a cloud server often runs in UTC)."""
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("Asia/Kolkata"))
    except Exception:
        now = datetime.now()
    return now.strftime("%d %b %Y, %I:%M %p")


def _mrp_cell(line: dict) -> str:
    text = bill_service.line_mrp_text(line)
    return html.escape(text) if text else "—"


def _amount_cell(line: dict) -> str:
    amount = bill_service.line_amount(line)
    return html.escape(bill_service.money(amount)) if amount > 0 else "—"


def _clean_details(customer) -> dict:
    """The optional customer fields as clean text. `customer` is a dict with
    name / mobile / doctor / address (or just a name as text)."""
    if isinstance(customer, str) or customer is None:
        customer = {"name": customer or ""}
    return {key: " ".join(str(customer.get(key) or "").split()) for key in ("name", "mobile", "doctor", "address")}


def _details_html(customer) -> str:
    """One line per filled field, in this order; an empty field is not printed
    at all."""
    details = _clean_details(customer)
    labels = (("name", "Customer"), ("mobile", "Mobile"), ("doctor", "Doctor"), ("address", "Address"))
    return "".join(
        f"<div style='margin:2px 0;'>{label}: <b>{html.escape(details[key])}</b></div>"
        for key, label in labels if details[key]
    )


def build_bill_body_html(store_name: str, lines: list, customer=None, seal_uri=None, when: str = None, dl_number: str = "", address: str = "") -> str:
    """The bill itself (no <html>/<body>), on ONE line of text with inline
    styles only - safe to show in the page with st.markdown and to print.
    Every optional part (DL number, customer name / mobile / doctor /
    address, seal and sign) is printed only when it is filled."""
    cell = "padding:6px 4px;border-bottom:1px solid #ccc;"
    rows = []
    for number, line in enumerate(lines, start=1):
        rows.append(
            "<tr>"
            f"<td style='{cell}'>{number}</td>"
            f"<td style='{cell}'>{html.escape(line['name'])}</td>"
            f"<td style='{cell}text-align:center;'>{html.escape(bill_service.quantity_text(line))}</td>"
            f"<td style='{cell}text-align:right;'>{_mrp_cell(line)}</td>"
            f"<td style='{cell}text-align:right;'>{_amount_cell(line)}</td>"
            "</tr>"
        )
    total = bill_service.bill_total(lines)
    dl = " ".join(str(dl_number or "").split())
    dl_html = f"<div style='text-align:center;font-size:12px;'>DL No: {html.escape(dl)}</div>" if dl else ""
    addr = " ".join(str(address or "").split())
    addr_html = f"<div style='text-align:center;font-size:12px;'>{html.escape(addr)}</div>" if addr else ""
    seal_html = (
        f"<img src='{seal_uri}' style='max-width:150px;max-height:75px;object-fit:contain;' alt='seal and sign'>"
        if seal_uri else ""
    )
    details_html = _details_html(customer)
    top_html = (
        "<div style='display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:4px;'>"
        f"<div style='flex:1;min-width:0;'>{details_html}</div>"
        f"<div style='flex:0 0 auto;'>{seal_html}</div>"
        "</div>"
        if (details_html or seal_html) else ""
    )
    head = "padding:6px 4px;border-bottom:2px solid #000;"
    return (
        "<div style='background:#fff;color:#000;padding:14px;border:1px solid #bbb;"
        "font-family:Arial,Helvetica,sans-serif;font-size:14px;'>"
        f"<div style='text-align:center;font-size:20px;font-weight:700;'>{html.escape(store_name or '')}</div>"
        f"{addr_html}"
        f"{dl_html}"
        f"<div style='text-align:center;font-size:12px;margin-bottom:8px;'>{html.escape(when or _now_text())}</div>"
        f"{top_html}"
        "<table style='width:100%;border-collapse:collapse;margin-top:6px;'>"
        "<thead><tr>"
        f"<th style='{head}text-align:left;'>#</th>"
        f"<th style='{head}text-align:left;'>Medicine</th>"
        f"<th style='{head}text-align:center;'>Qty</th>"
        f"<th style='{head}text-align:right;'>MRP</th>"
        f"<th style='{head}text-align:right;'>Amount</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody>"
        "</table>"
        f"<div style='text-align:right;font-size:18px;font-weight:700;margin-top:10px;'>"
        f"Total: {html.escape(bill_service.money(total))}</div>"
        "</div>"
    )


def build_print_document(store_name: str, lines: list, customer=None, seal_uri=None, dl_number: str = "", address: str = "") -> str:
    """A complete page that opens the browser's print window by itself."""
    body = build_bill_body_html(store_name, lines, customer, seal_uri, dl_number=dl_number, address=address)
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Bill</title>"
        "<style>@page{margin:8mm;}body{margin:0;background:#fff;}</style></head><body>"
        f"{body}"
        "<script>window.onload=function(){setTimeout(function(){"
        "try{window.focus();window.print();}catch(e){}},300);};</script>"
        "</body></html>"
    )