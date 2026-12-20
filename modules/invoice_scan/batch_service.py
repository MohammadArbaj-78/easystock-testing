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
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import streamlit as st

MAX_BILLS = 10
OCR_WORKERS = 4
MAX_SIDE = 3000           # same as the single-bill scan (small batch/expiry digits need it)
TOTAL_TOLERANCE = 0.03    # line amounts may differ 3% from the grand total

READ_TIMEOUT = 180        # seconds; a reading that hangs longer is given up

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
        img.save(out, format="JPEG", quality=92)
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
        "store_id": store_id,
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
        "page_jobs": [],
        "page_error": "",
        "extra_yellow": [],
        "info": None,
        "save_note": "",
    }
    model = _model_for_store(store_id)
    item["future"] = _pool().submit(_read_bill, data, name, model)
    item["t0"] = time.time()
    items().append(item)
    return item


def _log_usage(item: dict, result=None, error=None) -> None:
    """Same API-usage record the single-bill scan writes (admin counts scans)."""
    try:
        from core.usage_log import log_api_request
        sid = item.get("store_id")
        if error is not None:
            log_api_request(sid, "gemini_invoice_scan", "error", error_message=str(error)[:200])
        else:
            log_api_request(sid, "gemini_invoice_scan", "success", model=(result or {}).get("model"),
                            duration_seconds=(result or {}).get("extraction_time_seconds"))
    except Exception:
        pass


def poll() -> None:
    """Main thread: pick up finished readings (bills and extra pages)."""
    for it in items():
        fut = it.get("future")
        if it["status"] == "reading" and fut is not None and not fut.done() \
                and time.time() - it.get("t0", time.time()) > READ_TIMEOUT:
            fut.cancel()
            it["future"] = None
            it["status"] = "failed"
            it["verdict"] = RED
            it["reasons"] = ["Bahut der lag gayi - dobara photo lo"]
            _poll_pages(it)
            continue
        if it["status"] == "reading" and fut is not None and fut.done():
            it["future"] = None
            try:
                result = fut.result()
                _log_usage(it, result=result)
            except Exception as exc:        # GeminiAPIError / OCRError / anything
                _log_usage(it, error=exc)
                it["status"] = "failed"
                it["error"] = str(exc)[:200]
                it["verdict"] = RED
                it["reasons"] = ["Bill padha nahi gaya - dobara photo lo"]
                _poll_pages(it)
                continue
            if not result.get("medicines"):
                it["status"] = "failed"
                it["verdict"] = RED
                it["reasons"] = ["Is photo me koi dawai nahi mili - saaf photo lo"]
                _poll_pages(it)
                continue
            it["session"] = _build_session(it, result)
            it["status"] = "read"
            judge(it)
        _poll_pages(it)


def _poll_pages(it: dict) -> None:
    from modules.invoice_scan import review_service as rs
    jobs = it.get("page_jobs") or []
    if it["status"] == "failed":
        jobs.clear()            # the bill itself could not be read: its pages have nowhere to go
        return
    if jobs and not jobs[0]["future"].done() \
            and time.time() - jobs[0].get("t0", time.time()) > READ_TIMEOUT:
        jobs.pop(0)["future"].cancel()
        it["page_error"] = "Page padhne me bahut der lagi - dobara upload karo"
    while jobs and it["status"] == "read" and jobs[0]["future"].done():
        job = jobs.pop(0)
        try:
            result = job["future"].result()
            if not result.get("medicines"):
                raise ValueError("Is page me koi dawai nahi mili")
            _log_usage(it, result=result)
        except Exception as exc:
            _log_usage(it, error=exc)
            it["page_error"] = f"Page padha nahi gaya: {str(exc)[:120]}"
            continue
        if it["status"] != "read" or it["session"] is None:
            continue
        before = {r.get("_row_id") for r in it["session"].get("medicines") or []}
        with _Swap(it):
            rs.add_page(
                job["hash"], job["name"], result["medicines"],
                ocr_metadata={"extraction_time_seconds": result.get("extraction_time_seconds")},
                invoice_header=result.get("invoice_header"),
                image_bytes=job["bytes"], image_content_type=job["ctype"],
            )
        it["pages"] = it.get("pages", 1) + 1
        page_of = it.setdefault("page_of", {})
        for r in it["session"].get("medicines") or []:
            if r.get("_row_id") not in before:
                page_of[r.get("_row_id")] = it["pages"]
        it["page_error"] = ""
        judge(it)


def can_take_page(item: dict) -> bool:
    from core.bill_pages import MAX_PAGES
    return item.get("pages", 1) + len(item.get("page_jobs") or []) < MAX_PAGES


def add_page_photo(item: dict, data: bytes, name: str, store_id) -> str:
    """Next page of THIS bill. Returns "" or a short error text."""
    from core.bill_pages import MAX_PAGES
    if item["status"] not in ("read", "reading"):
        return "Is bill ka page nahi jod sakte - dobara photo lo"
    if item.get("pages", 1) + len(item.get("page_jobs") or []) >= MAX_PAGES:
        return f"Ek bill me max {MAX_PAGES} page"
    data, name = downscale(data, name)
    digest = hashlib.sha256(data).hexdigest()
    if any(o["hash"] == digest for o in items()) or any(j["hash"] == digest for o in items() for j in (o.get("page_jobs") or [])):
        return "Ye photo pehle se list me hai"
    sess_pages = [p.get("file_hash") for p in ((item.get("session") or {}).get("extra_pages") or [])]
    if digest in sess_pages:
        return "Ye page pehle se juda hai"
    fut = _pool().submit(_read_bill, data, name, _model_for_store(store_id))
    item.setdefault("page_jobs", []).append(
        {"future": fut, "hash": digest, "name": name, "bytes": data, "ctype": content_type(name),
         "t0": time.time()})
    item["page_error"] = ""
    return ""


def retake(item: dict, data: bytes, name: str, store_id) -> str:
    """Replace this bill's photo with a new one and read it again."""
    data, name = downscale(data, name)
    digest = hashlib.sha256(data).hexdigest()
    if any(o["hash"] == digest and o is not item for o in items()):
        return "Ye photo pehle se list me hai"
    item.update({
        "name": name, "bytes": data, "ctype": content_type(name), "hash": digest,
        "status": "reading", "session": None, "error": "", "verdict": None, "reasons": [],
        "pages": 1, "page_jobs": [], "page_error": "", "extra_yellow": [], "info": None, "page_of": {},
        "future": _pool().submit(_read_bill, data, name, _model_for_store(store_id)),
        "t0": time.time(),
    })
    return ""


def pending_count() -> int:
    return sum(1 for it in items() if it["status"] == "reading" or it.get("page_jobs"))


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
# Checks  (same red / yellow meaning as the single-bill review table)
#   red    = a blocking error: required field blank/invalid, agency or total missing
#   yellow = only advisory warnings (batch repeated, rate > MRP, unusual GST ...)
# ---------------------------------------------------------------------------

def analyze(session: dict) -> dict:
    """Look at one bill. Pure function (no screen).

    Returns {"red": [text], "yellow": [text], "bad_rows": [idx], "warn_rows": [idx],
             "header_bad": bool, "many_red": bool}"""
    from modules.invoice_scan import review_service as rs
    from modules.invoice_scan.review_ui import _effective_warning_flags

    meds = rs.validate_medicines(list(session.get("medicines") or []))
    header = session.get("invoice_header") or {}
    red, yellow = [], []

    problems = rs.validate_invoice_header(
        {f: str(header.get(f) or "") for f in rs.INVOICE_HEADER_FIELDS})
    if "agency_name" in problems:
        red.append("Agency ka naam nahi mila")
    if "grand_total" in problems:
        red.append("Bill ka total nahi mila / galat hai")

    bad_rows, warn_rows = [], []
    for i, row in enumerate(meds):
        errs = rs.validate_medicine(row)
        if errs:
            bad_rows.append(i)
        elif _effective_warning_flags(row, errs):
            warn_rows.append(i)
    if not meds:
        red.append("Koi dawai nahi mili")
    if bad_rows:
        red.append(f"{len(bad_rows)} dawai me zaroori cheez khali/galat hai")
    if warn_rows:
        yellow.append(f"{len(warn_rows)} dawai me warning hai")
    many = bool(meds) and len(bad_rows) >= max(3, (len(meds) + 1) // 2)
    return {"red": red, "yellow": yellow, "bad_rows": bad_rows, "warn_rows": warn_rows,
            "header_bad": bool(problems), "many_red": many}


def judge(item: dict) -> None:
    a = analyze(item["session"])
    item["info"] = a
    item["reasons"] = a["red"] + a["yellow"] + [r for r in item.get("extra_yellow", [])]
    if a["red"]:
        item["verdict"] = RED
    elif a["yellow"] or item.get("extra_yellow"):
        item["verdict"] = YELLOW
    else:
        item["verdict"] = GREEN


class _Swap:
    """Put an item's review session in place for a moment (old code reads it
    from st.session_state), and always put the user's own back."""

    def __init__(self, item):
        self.item = item

    def __enter__(self):
        from modules.invoice_scan import review_service as rs
        self.old = st.session_state.pop(rs._SESSION_KEY, None)
        st.session_state[rs._SESSION_KEY] = self.item["session"]
        return self

    def __exit__(self, *exc):
        from modules.invoice_scan import review_service as rs
        sess = st.session_state.pop(rs._SESSION_KEY, None)
        if sess is not None:
            self.item["session"] = sess
        if self.old is not None:
            st.session_state[rs._SESSION_KEY] = self.old
        return False


def sync_item(item: dict) -> None:
    """Take what the owner typed in this bill's boxes, then judge again."""
    from modules.invoice_scan import review_ui
    if item["status"] != "read" or item["session"] is None:
        return
    with _Swap(item):
        review_ui._sync_pending_widget_edits()
    hdr = item["session"].setdefault("invoice_header", {})
    ver = int(item["session"].get("header_version") or 0)
    for f in ("agency_name", "grand_total", "invoice_date"):
        v = st.session_state.get(f"bh_{item['id']}_{f}_v{ver}")
        if v is not None and v != hdr.get(f):
            hdr[f] = v
    judge(item)


def mark_duplicates(store_id) -> None:
    """A bill that looks like another one (same agency+date+total, in this list or
    already saved in the agency ledger) gets a yellow note."""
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
        if it["status"] != "read" or it["session"] is None:
            continue
        it["extra_yellow"] = []
        h = it["session"]["invoice_header"]
        total = rs.parse_amount(h.get("grand_total")) if str(h.get("grand_total") or "").strip() else None
        key = (str(h.get("agency_name") or "").strip().lower(), str(h.get("invoice_date") or "").strip(),
               round(total or 0, 2))
        if total and key in seen:
            it["extra_yellow"] = ["Ye bill list ke dusre bill jaisa lag raha hai"]
        elif total and key[1] and (key[1], key[2]) in saved_keys:
            it["extra_yellow"] = ["Is date/total ka bill pehle se saved lag raha hai"]
        if total:
            seen.setdefault(key, it["id"])
        judge(it)


def counts() -> dict:
    c = {GREEN: 0, YELLOW: 0, RED: 0, "reading": 0, "saved": 0}
    for it in items():
        if it["status"] == "reading" or it.get("page_jobs"):
            c["reading"] += 1
            if it["status"] == "reading":
                continue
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
        item["save_note"] = "Save nahi ho paya - dobara try karo"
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
        item["save_note"] = "Save poora nahi hua - dawaiyan check karo"
        item["save"] = result
    return out


def ready_items() -> list:
    """Bills that go on "Save all": green and yellow (never red, never one still reading a page)."""
    return [it for it in items()
            if it["status"] == "read" and it["verdict"] in (GREEN, YELLOW) and not it.get("page_jobs")]


def save_ready(store_id, progress=None) -> dict:
    """Save every ready bill, one by one (a failure never stops the others)."""
    todo = ready_items()
    done = failed = 0
    for n, it in enumerate(todo, start=1):
        if progress:
            progress(n - 1, len(todo))
        r = save_item(it, store_id)
        if r["ok"]:
            done += 1
        else:
            failed += 1
    if progress:
        progress(len(todo), len(todo))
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