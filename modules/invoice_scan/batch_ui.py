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


@st.fragment(run_every=3)
def _render_list(store_id) -> None:
    before = bs.pending_count()
    bs.poll()
    if before and bs.pending_count() == 0:
        bs.mark_duplicates(store_id)
        st.rerun()                       # buttons below need a full refresh

    its = bs.items()
    if not its:
        st.info("Abhi koi bill nahi. Upar se photo kheencho.")
        return

    c = bs.counts()
    st.markdown(
        f"🟢 pakka **{c[bs.GREEN]}**  •  🟡 dekhna **{c[bs.YELLOW]}**  •  🔴 dobara photo **{c[bs.RED]}**"
        f"  •  ⏳ padh rahe **{c['reading']}**  •  ✅ save **{c['saved']}**"
    )

    summary = st.session_state.get("batch_save_summary")
    if summary:
        st.success(
            f"{summary['saved']} bill save ho gaye"
            + (f", {summary['left']} aapke dekhne ke liye bache" if summary["left"] else "")
            + (f" ({summary['failed']} save nahi ho paye)" if summary["failed"] else "")
        )

    for idx, it in enumerate(its, start=1):
        _render_item(idx, it)

    if c[bs.GREEN]:
        if st.button(f"✅ Saare pakke bill save karo ({c[bs.GREEN]})", key="batch_save_all", type="primary"):
            with st.spinner("Save ho raha hai..."):
                st.session_state["batch_save_summary"] = bs.save_green(store_id)
            st.rerun()

    if c["saved"] and not c[bs.GREEN] and not c[bs.YELLOW] and not c[bs.RED] and not c["reading"]:
        if st.button("🆕 Naya batch shuru karo", key="batch_new"):
            bs.clear_all()
            st.session_state.pop("batch_save_summary", None)
            st.rerun()


def _render_item(idx: int, it: dict) -> None:
    box = st.container(border=True)
    with box:
        if it["status"] == "reading":
            st.markdown(f"**Bill {idx}** ⏳ padh raha hai...")
            return
        if it["status"] in ("saved", "handled"):
            head = _head(it)
            st.markdown(f"**Bill {idx}** ✅ save ho gaya  {head}")
            return
        icon = {bs.GREEN: "🟢 pakka", bs.YELLOW: "🟡 dekhna padega", bs.RED: "🔴 padha nahi gaya"}.get(it["verdict"], "")
        pages = f"  📄 {it['pages']} page" if it["pages"] > 1 else ""
        st.markdown(f"**Bill {idx}** {icon}{pages}  {_head(it)}")
        for r in it["reasons"]:
            st.caption(f"• {r}")
        if it["status"] == "failed":
            if st.button("🗑 Hatao", key=f"batch_rm_{it['id']}"):
                bs.remove(it["id"])
                st.rerun()
            return
        cols = st.columns(3)
        if cols[0].button("✏️ Dekho / theek karo", key=f"batch_open_{it['id']}"):
            if bs.open_for_review(it["id"]):
                st.rerun(scope="app")
            else:
                st.warning("Pehle abhi khula hua review save/clear karo.")
        if idx > 1 and cols[1].button("↳ Pichle bill ka agla page", key=f"batch_pg_{it['id']}"):
            err = bs.merge_into_previous(it["id"])
            if err:
                st.warning(err)
            else:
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
