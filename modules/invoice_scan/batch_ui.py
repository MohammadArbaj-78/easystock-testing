"""Kai bill ek saath (batch scan) - screen. Logic is in batch_service.py."""
import streamlit as st

from modules.invoice_scan import batch_service as bs

MODE_KEY = "invoice_scan_mode"
MODE_ONE = "Ek bill"
MODE_MANY = "📚 Kai bill ek saath"

_CSS = """
<style>
.st-key-batch_cam [data-testid="stFileUploaderDropzone"] {
    border: 2px dashed #2563eb; background: #eff6ff; border-radius: 0.9rem;
    padding: 1.4rem 1rem; justify-content: center;
}
.st-key-batch_cam [data-testid="stFileUploaderDropzoneInstructions"] { display: none; }
/* problem rows of a bill: same fixed column widths + sideways scroll as the review table */
[class*="st-key-bt_scroll_"] { overflow-x: auto; -webkit-overflow-scrolling: touch; }
[class*="st-key-bt_scroll_"] [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; width: max-content !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"] { flex: none !important; min-width: 0 !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(1) { width: 200px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(2) { width: 140px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(3) { width: 140px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(4) { width: 70px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(5) { width: 24px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(6) { width: 70px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(7) { width: 70px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(8) { width: 70px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(9) { width: 80px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(10) { width: 70px !important; }
[class*="st-key-bt_scroll_"] [data-testid="stColumn"]:nth-child(11) { width: 55px !important; }
</style>
"""


def render_mode_switch() -> str:
    """The Ek bill / Kai bill switch. Returns the chosen mode."""
    from modules.invoice_scan import review_service as rs
    # While a bill from the batch list is open in the normal screen, stay there.
    if bs.state().get("reviewing"):
        return MODE_ONE
    st.session_state.setdefault(MODE_KEY, MODE_ONE)
    return st.radio(
        "Scan ka tareeka", [MODE_ONE, MODE_MANY], horizontal=True,
        key=MODE_KEY, label_visibility="collapsed",
    )


def render_back_bar() -> None:
    """Shown on the normal review screen when it was opened from the batch list."""
    if not bs.state().get("reviewing"):
        return

    def _back():
        bs.close_review()
        st.session_state[MODE_KEY] = MODE_MANY

    st.button("⬅️ Bill list par wapas", key="batch_back", on_click=_back, type="primary")


def render_batch(store_id) -> None:
    st.markdown(_CSS, unsafe_allow_html=True)
    st.caption("Bill ki photo kheencho - padhai peeche chalti rahegi, aap agli photo lete rahein.")

    if bs.has_room():
        n = bs.state()["n"]
        files = st.file_uploader(
            "➕ Bill ki photo khicho",
            type=["jpg", "jpeg", "png", "pdf"],
            accept_multiple_files=True,
            key=f"batch_cam_{n}",
        )
        if files:
            notes = []
            for f in files:
                if not bs.has_room():
                    notes.append(f"Max {bs.MAX_BILLS} bill - baaki chhod diye")
                    break
                try:
                    from utils.file_utils import validate_upload
                    validate_upload(f)
                except Exception as exc:
                    notes.append(f"{f.name}: {exc}")
                    continue
                res = bs.add_photo(f.getvalue(), f.name, store_id)
                if res.get("status") == "dup":
                    notes.append(f"{f.name}: ye photo pehle se list me hai")
            bs.state()["n"] = n + 1          # fresh uploader -> camera ready again
            bs.state()["notes"] = notes
            st.rerun()
    else:
        st.info(f"Ek baar me max {bs.MAX_BILLS} bill. Pehle ye save/hata do, phir naye lo.")

    for note in bs.state().pop("notes", []) or []:
        st.warning(note)

    _render_list(store_id)


def _render_list(store_id) -> None:
    """The bill list. Polls every 3 seconds only while something is being read."""
    runner = st.fragment(run_every=3 if bs.pending_count() else None)(_list_body)
    runner(store_id)


def _list_body(store_id) -> None:
    _page_css()
    bs.poll()
    for it in bs.items():
        bs.sync_item(it)
    before = bs.state().get("was_pending", 0)
    now = bs.pending_count()
    bs.state()["was_pending"] = now
    if now == 0 and before:
        bs.mark_duplicates(store_id)
        st.rerun()                       # buttons need a full refresh

    its = bs.items()
    if not its:
        st.info("Abhi koi bill nahi. Upar se photo kheencho.")
        return

    c = bs.counts()
    flt = bs.state().get("filter", "all")
    with st.container(key="bt_filters"):
        cols = st.columns(3)
        for col, key, label, n in (
            (cols[0], bs.GREEN, "🟢 Pakka", c[bs.GREEN]),
            (cols[1], bs.YELLOW, "🟡 Dekhna", c[bs.YELLOW]),
            (cols[2], bs.RED, "🔴 Galat", c[bs.RED]),
        ):
            if col.button(f"{label} {n}", key=f"batch_flt_{key}", type="primary" if flt == key else "secondary",
                          use_container_width=True):
                bs.state()["filter"] = "all" if flt == key else key
                _soft()
    extra = []
    if c["reading"]:
        extra.append(f"⏳ padh rahe {c['reading']}")
    if c["saved"]:
        extra.append(f"✅ save {c['saved']}")
    if extra:
        st.caption("  •  ".join(extra))
    if flt != "all":
        st.caption({bs.GREEN: "Sirf pakke bill", bs.YELLOW: "Sirf peele bill - warning wali dawaiyan neeche hain",
                    bs.RED: "Sirf laal bill - jo zaroori hai wo bharo, ya dobara photo lo"}[flt]
                   + "  (wapas sab dekhne ke liye wahi button dobara dabao)")

    summary = st.session_state.get("batch_save_summary")
    if summary:
        st.success(
            f"{summary['saved']} bill save ho gaye"
            + (f", {summary['left']} aapke dekhne ke liye bache" if summary["left"] else "")
            + (f" ({summary['failed']} save nahi ho paye)" if summary["failed"] else "")
        )

    shown = 0
    for idx, it in enumerate(its, start=1):
        if flt != "all" and it["status"] == "read" and it["verdict"] != flt:
            continue
        if flt != "all" and it["status"] in ("saved", "handled"):
            continue
        if flt != "all" and it["status"] == "failed" and flt != bs.RED:
            continue
        if flt != "all" and it["status"] == "reading":
            continue
        _render_item(idx, it, store_id, edit=flt in (bs.YELLOW, bs.RED))
        shown += 1
    if not shown and flt != "all":
        st.info("Is rang ka abhi koi bill nahi hai.")

    _render_save(store_id)

    if c["saved"] and not c[bs.GREEN] and not c[bs.YELLOW] and not c[bs.RED] and not c["reading"]:
        if st.button("🆕 Naya batch shuru karo", key="batch_new"):
            bs.clear_all()
            st.session_state.pop("batch_save_summary", None)
            st.rerun()


def _soft() -> None:
    """Refresh only the bill list (fast). Everything on this list lives in one fragment."""
    st.rerun(scope="fragment")


def _after_upload(was_pending: int) -> None:
    """A page / retake photo started reading. When nothing was being read before, the
    3-second auto-refresh is not running yet - a full refresh starts it."""
    if was_pending:
        _soft()
    else:
        st.rerun()


def _render_save(store_id) -> None:
    ready = bs.ready_items()
    if not ready:
        return
    n_yellow = sum(1 for it in ready if it["verdict"] == bs.YELLOW)
    st.divider()
    if bs.state().get("confirm"):
        st.warning(f"{n_yellow} bill me warning hai. Phir bhi save karna hai?")
        c1, c2 = st.columns(2)
        if c1.button("✅ Haan, save karo", key="batch_save_yes", type="primary"):
            bs.state()["confirm"] = False
            _do_save(store_id)
        if c2.button("Nahi", key="batch_save_no"):
            bs.state()["confirm"] = False
            _soft()
        return
    if st.button(f"✅ Saare bill save karo ({len(ready)})", key="batch_save_all", type="primary"):
        if n_yellow:
            bs.state()["confirm"] = True
            _soft()
        _do_save(store_id)
    red = bs.counts()[bs.RED]
    if red:
        st.caption(f"🔴 {red} bill abhi save nahi honge - pehle theek karo.")


def _do_save(store_id) -> None:
    bar = st.progress(0.0, text="Save ho raha hai...")

    def _p(done, total):
        bar.progress(done / total if total else 1.0, text=f"Save ho raha hai... {done}/{total}")

    st.session_state["batch_save_summary"] = bs.save_ready(store_id, progress=_p)
    st.rerun()


def _page_css() -> None:
    def rule(prefix, label):
        box = f"[class*='st-key-{prefix}']"
        dz = f"{box} [data-testid='stFileUploaderDropzone']"
        return (
            # the whole uploader is ONE small button-sized block; anything else it wants to
            # show (file chip, spinner, hint) is hidden / clipped, the button covers it
            f"{dz}{{position:relative;height:2.2rem;min-height:2.2rem;overflow:hidden;padding:0;"
            "border:1px solid rgba(49,51,63,0.2);background:transparent;border-radius:0.5rem;}"
            f"{dz} *{{visibility:hidden !important;}}"
            f"{dz} button{{visibility:visible !important;position:absolute;inset:0;width:100%;height:100%;"
            "border:none;background:transparent;font-size:0 !important;color:transparent !important;}"
            f"{dz} button *{{display:none !important;}}"
            f"{dz} button::after"
            f"{{content:'{label}';font-size:0.8rem;font-weight:500;color:#262730;visibility:visible;}}"
        )
    st.markdown(
        "<style>" + "".join(rule(f"bpgbox_p{n}_", f"➕ Page {n}") for n in range(2, 6)) + rule("brtbox_", "📷 Dobara photo")
        + "[class*='st-key-bt_title_'] button{justify-content:flex-start;"
          "min-height:2.2rem;padding:0.2rem 0.6rem;font-size:0.85rem;}"
        + "[class*='st-key-bt_title_'] button > div,[class*='st-key-bt_title_'] button p"
          "{width:100%;text-align:left;justify-content:flex-start;}"
        # title row only (NOT the review inputs/table inside the card): title takes the space,
        # the page button is a small fixed block - side by side on every screen
        + "[class*='st-key-bt_head_'] [data-testid='stHorizontalBlock']"
          "{flex-wrap:nowrap !important;gap:0.4rem !important;}"
        + "[class*='st-key-bt_head_'] [data-testid='stColumn']:nth-child(1)"
          "{flex:1 1 0 !important;min-width:0 !important;width:auto !important;}"
        + "[class*='st-key-bt_head_'] [data-testid='stColumn']:nth-child(2)"
          "{flex:0 0 108px !important;min-width:0 !important;width:108px !important;}"
        # the three filter buttons side by side, small
        + ".st-key-bt_filters [data-testid='stHorizontalBlock']{flex-wrap:nowrap !important;gap:0.35rem !important;}"
        + ".st-key-bt_filters [data-testid='stColumn']{flex:1 1 0 !important;min-width:0 !important;width:auto !important;}"
        + ".st-key-bt_filters button{min-height:2.2rem;padding:0.2rem 0.2rem;font-size:0.8rem;}"
        # problem rows / full review: same fixed column widths + sideways scroll as the review table
        + "[class*='st-key-bt_scroll_']{overflow-x:auto;-webkit-overflow-scrolling:touch;}"
        + "[class*='st-key-bt_scroll_'] [data-testid='stHorizontalBlock']"
          "{flex-wrap:nowrap !important;width:max-content !important;}"
        + "[class*='st-key-bt_scroll_'] [data-testid='stColumn']{flex:none !important;min-width:0 !important;}"
        # the reading look of the page button: same size/border as the button, a light bar sweeps
        + ".bt-scan{position:relative;overflow:hidden;height:2.2rem;border-radius:0.5rem;"
          "border:1px solid rgba(49,51,63,0.2);display:flex;align-items:center;justify-content:center;"
          "font-size:0.8rem;font-weight:500;color:#262730;background:transparent;box-sizing:border-box;}"
        + ".bt-scan::after,[class*='st-key-bpgbox_'] [data-testid='stFileUploaderDropzone']:has(:is("
          "[data-testid^='stFileUploaderFile'],[data-testid='stFileChip'],[role='progressbar'],"
          "[data-testid='stFileUploaderDeleteBtn']))::after"
          "{content:'';position:absolute;top:0;bottom:0;width:35%;left:-35%;pointer-events:none;"
          "background:linear-gradient(90deg,transparent,rgba(26,122,110,0.35),transparent);"
          "animation:bt-sweep 1.2s ease-in-out infinite alternate;}"
        # while the photo is still travelling to the server the button already says "Padh raha hai"
        + "[class*='st-key-bpgbox_'] [data-testid='stFileUploaderDropzone']:has(:is("
          "[data-testid^='stFileUploaderFile'],[data-testid='stFileChip'],[role='progressbar'],"
          "[data-testid='stFileUploaderDeleteBtn'])) button::after{content:'Padh raha hai' !important;}"
        + "@keyframes bt-sweep{from{left:-35%;}to{left:100%;}}"
        + "</style>",
        unsafe_allow_html=True,
    )


def _title(idx: int, it: dict) -> str:
    if it["status"] == "reading":
        return f"Bill {idx}  ⏳ padh raha hai..."
    if it["status"] in ("saved", "handled"):
        return f"Bill {idx}  ✅ save ho gaya  {_head(it)}"
    if it["status"] == "failed":
        return f"Bill {idx}  🔴 padha nahi gaya"
    icon = {bs.GREEN: "🟢", bs.YELLOW: "🟡", bs.RED: "🔴"}.get(it["verdict"], "")
    pages = f"  📄{it['pages']}" if it["pages"] > 1 else ""
    return f"Bill {idx}  {icon} {_head(it)}{pages}"


def _render_item(idx: int, it: dict, store_id, edit: bool) -> None:
    box = st.container(border=True)
    with box:
        open_now = bs.state().get("open") == it["id"]
        with st.container(key=f"bt_head_{it['id']}"):
            cols = st.columns([3, 1], vertical_alignment="center")
        title = _title(idx, it)
        if it["status"] == "read":
            if cols[0].button(("▼ " if open_now else "▶ ") + title, key=f"bt_title_{it['id']}",
                              use_container_width=True):
                bs.state()["open"] = None if open_now else it["id"]
                _soft()
        else:
            cols[0].markdown(f"**{title}**")

        seq = it.setdefault("seq", 0)
        if it.get("page_jobs"):
            # the next page is being read: the button itself shows the scanning
            cols[1].markdown("<div class='bt-scan'>Padh raha hai</div>", unsafe_allow_html=True)
        elif it["status"] in ("read", "reading") and bs.can_take_page(it):
            next_no = it.get("pages", 1) + len(it.get("page_jobs") or []) + 1   # button says which page comes next
            with cols[1].container(key=f"bpgbox_p{min(next_no, 5)}_{it['id']}_{seq}"):
                f = st.file_uploader("Agla page", type=["jpg", "jpeg", "png", "pdf"],
                                     key=f"bpg_{it['id']}_{seq}", label_visibility="collapsed")
            if f is not None:
                was = bs.pending_count()
                err = bs.add_page_photo(it, f.getvalue(), f.name, store_id)
                it["seq"] = seq + 1
                it["page_error"] = err
                _after_upload(was)
        if it.get("page_error"):
            st.caption(f":red[{it['page_error']}]")

        if it["status"] == "failed":
            st.caption("• Photo saaf nahi thi - dobara photo lo")
            _render_retake(it, store_id)
            _render_delete(it)
            return
        if it["status"] != "read":
            return

        if open_now:
            _render_full_review(it)
            _render_delete(it)
        elif edit and not it.get("page_jobs"):
            for r in it["reasons"]:
                st.caption(f"• {r}")
            if it.get("save_note"):
                st.caption(f"⚠️ {it['save_note']}")
            info = it.get("info") or {}
            if info.get("many_red"):
                st.info("📷 Is bill me bahut galtiyan hain - dobara saaf photo lena aasan rahega.")
            _render_editor(it, info, red=(it["verdict"] == bs.RED))
            if it["verdict"] == bs.RED:
                _render_retake(it, store_id)
            _render_delete(it)


def _render_delete(it: dict) -> None:
    if st.button("🗑 Ye bill hatao", key=f"batch_rm_{it['id']}"):
        bs.remove(it["id"])
        if bs.state().get("open") == it["id"]:
            bs.state()["open"] = None
        _soft()


def _render_retake(it: dict, store_id) -> None:
    seq = it.setdefault("seq", 0)
    c = st.columns([2, 5])
    with c[0].container(key=f"brtbox_{it['id']}_{seq}"):
        f = st.file_uploader("Dobara photo", type=["jpg", "jpeg", "png", "pdf"],
                             key=f"brt_{it['id']}_{seq}", label_visibility="collapsed")
    if f is not None:
        was = bs.pending_count()
        err = bs.retake(it, f.getvalue(), f.name, store_id)
        it["seq"] = seq + 1
        it["page_error"] = err
        _after_upload(was)


def _render_header_inputs(it: dict, fields) -> None:
    ver = int(it["session"].get("header_version") or 0)
    h = it["session"].get("invoice_header") or {}
    labels = {"agency_name": "Agency name", "grand_total": "Grand total (₹)", "invoice_date": "Bill date"}
    cols = st.columns(len(fields))
    for col, f in zip(cols, fields):
        col.text_input(labels[f], value=h.get(f, ""), key=f"bh_{it['id']}_{f}_v{ver}")


def _render_table_rows(it: dict, rows, mark_pages: bool = False) -> None:
    from modules.invoice_scan import review_service as rs, review_ui
    with bs._Swap(it):
        meds = rs.get_medicines_with_live_warnings()
        errors = rs.validate_all_medicines()
        with st.container(key=f"bt_scroll_{it['id']}"):
            review_ui._render_table_header()
            last_page = None
            page_of = it.get("page_of") or {}
            for i in rows:
                if i >= len(meds):
                    continue
                if mark_pages and it.get("pages", 1) > 1:
                    pg = page_of.get(meds[i].get("_row_id"), 1)
                    if pg != last_page:
                        st.markdown(f"**📄 Page {pg}**")
                        last_page = pg
                review_ui._render_medicine_row(i, meds[i], errors.get(i, []))


def _render_editor(it: dict, info: dict, red: bool) -> None:
    if info.get("header_bad"):
        _render_header_inputs(it, ("agency_name", "grand_total"))
    rows = info.get("bad_rows", []) if red else info.get("warn_rows", [])
    if rows:
        _render_table_rows(it, rows)


def _render_full_review(it: dict) -> None:
    """The whole review of this bill (header + every medicine row), same rows as the single-bill review."""
    for r in it["reasons"]:
        st.caption(f"• {r}")
    _render_header_inputs(it, ("agency_name", "grand_total", "invoice_date"))
    n = len((it["session"] or {}).get("medicines") or [])
    _render_table_rows(it, list(range(n)), mark_pages=True)


def _head(it: dict) -> str:
    s = it.get("session") or {}
    h = s.get("invoice_header") or {}
    bits = [str(h.get("agency_name") or "").strip(), str(h.get("grand_total") or "").strip()]
    bits = [b for b in bits if b]
    n = len(s.get("medicines") or [])
    out = " • ".join(bits)
    if n:
        out += f"  ({n} dawai)" if out else f"({n} dawai)"
    return out