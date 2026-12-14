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
    cols = st.columns(3)
    for col, key, label, n in (
        (cols[0], bs.GREEN, "🟢 Pakka", c[bs.GREEN]),
        (cols[1], bs.YELLOW, "🟡 Dekhna", c[bs.YELLOW]),
        (cols[2], bs.RED, "🔴 Theek karo", c[bs.RED]),
    ):
        if col.button(f"{label} {n}", key=f"batch_flt_{key}", type="primary" if flt == key else "secondary",
                      use_container_width=True):
            bs.state()["filter"] = "all" if flt == key else key
            st.rerun()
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

    _render_save(store_id)

    if c["saved"] and not c[bs.GREEN] and not c[bs.YELLOW] and not c[bs.RED] and not c["reading"]:
        if st.button("🆕 Naya batch shuru karo", key="batch_new"):
            bs.clear_all()
            st.session_state.pop("batch_save_summary", None)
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
            st.rerun()
        return
    if st.button(f"✅ Saare bill save karo ({len(ready)})", key="batch_save_all", type="primary"):
        if n_yellow:
            bs.state()["confirm"] = True
            st.rerun()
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


def _render_item(idx: int, it: dict, store_id, edit: bool) -> None:
    box = st.container(border=True)
    with box:
        if it["status"] == "reading":
            st.markdown(f"**Bill {idx}** ⏳ padh raha hai...")
            return
        if it["status"] in ("saved", "handled"):
            st.markdown(f"**Bill {idx}** ✅ save ho gaya  {_head(it)}")
            return

        if it["status"] == "failed":
            st.markdown(f"**Bill {idx}** 🔴 padha nahi gaya")
            st.caption("• Photo saaf nahi thi - dobara photo lo")
            _render_buttons(idx, it, store_id, retake_on=True, page_on=False)
            return

        icon = {bs.GREEN: "🟢 pakka", bs.YELLOW: "🟡 dekhna", bs.RED: "🔴 theek karo"}.get(it["verdict"], "")
        pages = f"  📄 {it['pages']} page" if it["pages"] > 1 else ""
        st.markdown(f"**Bill {idx}** {icon}{pages}  {_head(it)}")
        for r in it["reasons"]:
            st.caption(f"• {r}")
        if it.get("save_note"):
            st.caption(f"⚠️ {it['save_note']}")
        if it.get("page_jobs"):
            st.caption(f"⏳ {len(it['page_jobs'])} page padh raha hai...")
        if it.get("page_error"):
            st.caption(f":red[{it['page_error']}]")

        info = it.get("info") or {}
        if edit and not it.get("page_jobs"):
            if info.get("many_red"):
                st.info("📷 Is bill me bahut galtiyan hain - dobara saaf photo lena aasan rahega.")
            _render_editor(it, info, red=(it["verdict"] == bs.RED))
        _render_buttons(idx, it, store_id, retake_on=it["verdict"] == bs.RED, page_on=True)


def _render_editor(it: dict, info: dict, red: bool) -> None:
    from modules.invoice_scan import review_service as rs, review_ui
    if info.get("header_bad"):
        ver = int(it["session"].get("header_version") or 0)
        h = it["session"].get("invoice_header") or {}
        c1, c2 = st.columns(2)
        c1.text_input("Agency name", value=h.get("agency_name", ""), key=f"bh_{it['id']}_agency_name_v{ver}")
        c2.text_input("Grand total (₹)", value=h.get("grand_total", ""), key=f"bh_{it['id']}_grand_total_v{ver}")
    rows = info.get("bad_rows", []) if red else info.get("warn_rows", [])
    if not rows:
        return
    with bs._Swap(it):
        meds = rs.get_medicines_with_live_warnings()
        errors = rs.validate_all_medicines()
        with st.container(key=f"bt_scroll_{it['id']}"):
            review_ui._render_table_header()
            for i in rows:
                if i < len(meds):
                    review_ui._render_medicine_row(i, meds[i], errors.get(i, []))


def _render_buttons(idx: int, it: dict, store_id, retake_on: bool, page_on: bool) -> None:
    cols = st.columns(3)
    seq = it.setdefault("seq", 0)
    if page_on and it["status"] == "read":
        with cols[0].popover("➕ Agla page"):
            f = st.file_uploader("Is bill ka agla page", type=["jpg", "jpeg", "png", "pdf"],
                                 key=f"bpg_{it['id']}_{seq}")
            if f is not None:
                err = bs.add_page_photo(it, f.getvalue(), f.name, store_id)
                it["seq"] = seq + 1
                if err:
                    it["page_error"] = err
                st.rerun()
    if retake_on:
        with cols[1].popover("📷 Dobara photo"):
            f = st.file_uploader("Bill ki nayi photo", type=["jpg", "jpeg", "png", "pdf"],
                                 key=f"brt_{it['id']}_{seq}")
            if f is not None:
                err = bs.retake(it, f.getvalue(), f.name, store_id)
                it["seq"] = seq + 1
                if err:
                    it["page_error"] = err
                st.rerun()
    if cols[2].button("🗑 Hatao", key=f"batch_rm_{it['id']}"):
        bs.remove(it["id"])
        st.rerun()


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