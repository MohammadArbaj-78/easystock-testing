"""Kai bill ek saath (batch scan) - logic only, no screen code.

The owner shoots many bills one after another. Each photo is queued at once
and read by Gemini in the background (a few at a time) while he keeps
shooting. Every read bill is checked and gets a colour:

    green  = pakka  (everything found, line amounts add up to the total, ...)
    yellow = dekhna padega (something is missing / does not add up)
    red    = padha nahi gaya (retake)

"Save all pakke" saves the green bills one by one. The saving itself is the
OLD save (review_service.save_invoice_medicines): each bill's review session
is put in place for a moment, the old save runs, and the session is put back.
So ledger / stock / agency-medicine rules stay exactly the same.
"""
import hashlib
import io
import uuid
from concurrent.futures import ThreadPoolExecutor

import streamlit as st

MAX_BILLS = 10
OCR_WORKERS = 3
MAX_SIDE = 1600           # long side of a photo sent for reading (pixels)
TOTAL_TOLERANCE = 0.03    # line amounts may differ 3% from the grand total

STATE_KEY = "batch_scan"

GREEN, YELLOW, RED = "green", "yellow", "red"

_SUSPECT_FLAGS = {"DUPLICATE_BATCH", "MRP_LESS_THAN_RATE", "GST_OUTLIER", "INVALID_EXPIRY_FORMAT"}

_POOL = None


def _pool() -> ThreadPoolExecutor:
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=OCR_WORKERS)
    return _POOL


class MemFile(io.BytesIO):
    """Minimal uploaded-file look-alike (name, size, getvalue) for the OCR code."""

    def __init__(self, data: bytes, name: str):
        super().__init__(data)
        self.name = name
        self.size = len(data)


# ---------------------------------------------------------------------------
# Photos
# ---------------------------------------------------------------------------

def downscale(data: bytes, name: str):
    """Shrink a big phone photo (long side MAX_SIDE) -> (bytes, name).
    PDFs and anything unreadable are returned unchanged."""
    if str(name).lower().endswith(".pdf"):
        return data, name
    try:
        from PIL import Image, ImageOps
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        if max(img.size) <= MAX_SIDE:
            return data, name
        img.thumbnail((MAX_SIDE, MAX_SIDE))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=88)
        base = name.rsplit(".", 1)[0] if "." in name else name
        return out.getvalue(), base + ".jpg"
    except Exception:
        return data, name


def content_type(name: str) -> str:
    n = str(name).lower()
    if n.endswith(".pdf"):
        return "application/pdf"
    if n.endswith(".png"):
        return "image/png"
    return "image/jpeg"


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------

def state() -> dict:
    return st.session_state.setdefault(STATE_KEY, {"items": [], "n": 0, "reviewing": None})


def items() -> list:
    return state()["items"]


def get_item(item_id):
    for it in items():
        if it["id"] == item_id:
            return it
    return None


def has_room() -> bool:
    return len(items()) < MAX_BILLS


def clear_all() -> None:
    st.session_state.pop(STATE_KEY, None)


def _read_bill(data: bytes, name: str, model: str) -> dict:
    """Worker thread: read one bill. Touches NO streamlit state."""
    from modules.invoice_scan import ocr_service
    ocr_service._MODEL_OVERRIDE.model = model
    try:
        return ocr_service.extract_medicines_from_file(MemFile(data, name))
    finally:
        ocr_service._MODEL_OVERRIDE.model = None


def _model_for_store(store_id) -> str:
    try:
        from core import ai_model
        return ai_model.model_for_store(store_id)
    except Exception:
        return ""


def add_photo(data: bytes, name: str, store_id) -> dict:
    """Queue one photo and start reading it. Returns the item
    (status "dup" when this very photo is already in the list)."""
    data, name = downscale(data, name)
    digest = hashlib.sha256(data).hexdigest()
    for it in items():
        if it["hash"] == digest:
            return {"status": "dup"}
    item = {
        "id": uuid.uuid4().hex[:8],
        "name": name,
        "bytes": data,
        "ctype": content_type(name),
        "hash": digest,
        "status": "reading",     # reading -> read / failed -> saved / handled
        "future": None,
        "session": None,
        "error": "",
        "verdict": None,
        "reasons": [],
        "save": None,
        "pages": 1,
    }
    model = _model_for_store(store_id)
    item["future"] = _pool().submit(_read_bill, data, name, model)
    items().append(item)
    return item


def poll() -> None:
    """Main thread: pick up finished readings."""
    for it in items():
        fut = it.get("future")
        if it["status"] != "reading" or fut is None or not fut.done():
            continue
        it["future"] = None
        try:
            result = fut.result()
        except Exception as exc:        # GeminiAPIError / OCRError / anything
            it["status"] = "failed"
            it["error"] = str(exc)[:200]
            it["verdict"] = RED
            it["reasons"] = ["Bill padha nahi gaya - dobara photo lo"]
            continue
        if not result.get("medicines"):
            it["status"] = "failed"
            it["verdict"] = RED
            it["reasons"] = ["Is photo me koi dawai nahi mili - saaf photo lo"]
            continue
        it["session"] = _build_session(it, result)
        it["status"] = "read"
        judge(it)


def pending_count() -> int:
    return sum(1 for it in items() if it["status"] == "reading")


def _build_session(item: dict, result: dict) -> dict:
    """The same review session the single-bill screen would make."""
    from modules.invoice_scan import review_service as rs
    old = st.session_state.pop(rs._SESSION_KEY, None)
    try:
        rs.initialise_review_session(
            file_hash=item["hash"],
            source_filename=item["name"],
            medicines=result["medicines"],
            ocr_metadata={
                "medicine_count": len(result["medicines"]),
                "extraction_time_seconds": result.get("extraction_time_seconds"),
                "model": result.get("model", ""),
            },
            invoice_header=result.get("invoice_header"),
            image_bytes=item["bytes"],
            image_content_type=item["ctype"],
        )
        return st.session_state.pop(rs._SESSION_KEY)
    finally:
        if old is not None:
            st.session_state[rs._SESSION_KEY] = old


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except Exception:
        return None


def line_sum(medicines: list):
    """Rate x paid qty (+GST) over all rows; None when a row can't be counted."""
    total = 0.0
    for row in medicines:
        rate = _num(row.get("rate"))
        qty = _num(row.get("qty"))
        if qty is None:
            qty = _num(row.get("quantity"))
        if rate is None or qty is None:
            return None
        gst = _num(row.get("gst_percent")) or 0.0
        total += rate * qty * (1 + gst / 100.0)
    return total


def check_session(session: dict) -> list:
    """Reasons why this bill needs a look (empty list = pakka). Pure function."""
    from modules.invoice_scan import review_service as rs
    reasons = []
    header = session.get("invoice_header") or {}
    meds = session.get("medicines") or []

    if not str(header.get("agency_name") or "").strip():
        reasons.append("Agency ka naam nahi mila")
    total = rs.parse_amount(header.get("grand_total")) if str(header.get("grand_total") or "").strip() else None
    if not total or total <= 0:
        reasons.append("Bill ka total nahi mila")
    if not meds:
        reasons.append("Koi dawai nahi mili")

    bad_rows = 0
    blank_batch = 0
    suspect = 0
    for row in meds:
        if rs.validate_medicine(row):
            bad_rows += 1
        b = str(row.get("batch_number") or "").strip()
        if not b or rs._is_blank_mark(b):
            blank_batch += 1
        flags = set((row.get("_validation") or {}).get("flags") or [])
        if flags & _SUSPECT_FLAGS:
            suspect += 1
    if bad_rows:
        reasons.append(f"{bad_rows} dawai me kuch adhura/galat hai")
    if blank_batch:
        reasons.append(f"{blank_batch} dawai ka batch khali hai")
    if suspect:
        reasons.append(f"{suspect} dawai me shak hai (batch/rate/GST)")

    if total and meds and not bad_rows:
        s = line_sum(meds)
        if s is None:
            reasons.append("Total match nahi kar paya")
        elif abs(s - total) > max(total * TOTAL_TOLERANCE, 5):
            reasons.append(f"Dawai ka jod ₹{s:,.0f} aur bill total ₹{total:,.0f} alag hai")
    return reasons


def judge(item: dict) -> None:
    item["reasons"] = check_session(item["session"])
    item["verdict"] = YELLOW if item["reasons"] else GREEN


def mark_duplicates(store_id) -> None:
    """Green bills that look like another bill (same agency+date+total, in this
    list or already saved in the agency ledger) turn yellow."""
    from modules.invoice_scan import review_service as rs
    seen = {}
    saved_keys = set()
    try:
        from modules.agencies import repository as arepo
        for b in arepo.get_bills_for_store(store_id):
            saved_keys.add((str(b.get("invoice_date") or "").strip(), round(float(b.get("grand_total") or 0), 2)))
    except Exception:
        saved_keys = set()
    for it in items():
        if it["status"] != "read" or it["verdict"] != GREEN:
            continue
        h = it["session"]["invoice_header"]
        total = rs.parse_amount(h.get("grand_total"))
        key = (str(h.get("agency_name") or "").strip().lower(), str(h.get("invoice_date") or "").strip(),
               round(total or 0, 2))
        if key in seen:
            it["verdict"] = YELLOW
            it["reasons"] = ["Ye bill list ke dusre bill jaisa lag raha hai"]
        elif saved_keys and (key[1], key[2]) in saved_keys and key[1]:
            it["verdict"] = YELLOW
            it["reasons"] = ["Is date/total ka bill pehle se saved lag raha hai"]
        seen.setdefault(key, it["id"])


def counts() -> dict:
    c = {GREEN: 0, YELLOW: 0, RED: 0, "reading": 0, "saved": 0}
    for it in items():
        if it["status"] == "reading":
            c["reading"] += 1
        elif it["status"] in ("saved", "handled"):
            c["saved"] += 1
        elif it["verdict"] in c:
            c[it["verdict"]] += 1
    return c


# ---------------------------------------------------------------------------
# Extra page / save / review
# ---------------------------------------------------------------------------

def remove(item_id) -> None:
    s = state()
    s["items"] = [it for it in s["items"] if it["id"] != item_id]


def merge_into_previous(item_id) -> str:
    """Make this photo the NEXT PAGE of the bill above it. Returns "" or an error text."""
    from modules.invoice_scan import review_service as rs
    its = items()
    idx = next((i for i, it in enumerate(its) if it["id"] == item_id), None)
    if idx is None or idx == 0:
        return "Upar koi bill nahi hai"
    me, prev = its[idx], its[idx - 1]
    if me["status"] != "read" or prev["status"] != "read":
        return "Dono bill padhe hue hone chahiye"
    from core.bill_pages import MAX_PAGES
    if prev["pages"] >= MAX_PAGES:
        return f"Ek bill me max {MAX_PAGES} page"
    # reuse the multi-page merge on the previous bill's session
    old = st.session_state.pop(rs._SESSION_KEY, None)
    try:
        st.session_state[rs._SESSION_KEY] = prev["session"]
        s = me["session"]
        rs.add_page(
            me["hash"], me["name"], s["medicines"],
            ocr_metadata=s.get("ocr_metadata"), invoice_header=s.get("invoice_header"),
            image_bytes=me["bytes"], image_content_type=me["ctype"],
        )
        prev["session"] = st.session_state.pop(rs._SESSION_KEY)
    finally:
        if old is not None:
            st.session_state[rs._SESSION_KEY] = old
    prev["pages"] += 1
    judge(prev)
    its.pop(idx)
    return ""


def save_item(item: dict, store_id) -> dict:
    """Save ONE bill with the old save. Never raises. Returns
    {"ok": bool, "saved": n, "text": "..."}; the bill is marked saved when ok."""
    from modules.invoice_scan import review_service as rs
    old = st.session_state.pop(rs._SESSION_KEY, None)
    try:
        st.session_state[rs._SESSION_KEY] = item["session"]
        result = rs.save_invoice_medicines(store_id)
        item["session"] = st.session_state.get(rs._SESSION_KEY) or item["session"]
    except Exception as exc:
        return {"ok": False, "saved": 0, "text": str(exc)[:150]}
    finally:
        st.session_state.pop(rs._SESSION_KEY, None)
        if old is not None:
            st.session_state[rs._SESSION_KEY] = old
    saved = int(result.get("saved") or 0)
    ok = saved > 0 and not result.get("skipped") and not result.get("pending")
    out = {"ok": ok, "saved": saved, "text": ""}
    if ok:
        item["status"] = "saved"
        item["save"] = result
    else:
        item["verdict"] = YELLOW
        item["reasons"] = ["Save poora nahi hua - ek baar dekh lo"]
        item["save"] = result
    return out


def save_green(store_id) -> dict:
    """Save every green bill, one by one (a failure never stops the others)."""
    done = failed = 0
    for it in list(items()):
        if it["status"] == "read" and it["verdict"] == GREEN:
            r = save_item(it, store_id)
            if r["ok"]:
                done += 1
            else:
                failed += 1
    left = sum(1 for it in items() if it["status"] in ("read", "failed"))
    return {"saved": done, "failed": failed, "left": left}


def open_for_review(item_id) -> bool:
    """Put this bill in the normal review screen. False when a single-bill
    review is already open (it must not be overwritten)."""
    from modules.invoice_scan import review_service as rs
    it = get_item(item_id)
    if it is None or it["session"] is None or rs.has_any_session():
        return False
    rs._clear_review_widget_keys()
    st.session_state[rs._SESSION_KEY] = it["session"]
    state()["reviewing"] = item_id
    return True


def close_review() -> None:
    """Back from the normal review screen: keep the edits, note if it got saved."""
    from modules.invoice_scan import review_service as rs
    s = state()
    it = get_item(s.get("reviewing"))
    session = st.session_state.get(rs._SESSION_KEY)
    if it is not None:
        if session is None:
            it["status"] = "handled"          # cleared / finished in the review screen
        else:
            it["session"] = session
            res = session.get("save_result") or {}
            if res.get("saved") and not res.get("pending"):
                it["status"] = "saved"
            else:
                judge(it)
    s["reviewing"] = None
    st.session_state.pop(rs._SESSION_KEY, None)
    rs._clear_review_widget_keys()
