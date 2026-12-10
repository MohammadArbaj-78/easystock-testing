"""
Agencies screen UI.

Renders the ledger for every agency (distributor/wholesaler) this store
has scanned a bill from: a list of agencies with their running
balance, and - inside each agency's dropdown - its full bill history
(newest first) and a "Pay" form to record a payment..

No business logic, no SQL here - calls modules.agencies.service and
renders results. If a balance looks wrong, the bug is in
modules.agencies.service or modules.agencies.repository, never here.
"""

import streamlit as st

from modules.agencies import service as agencies_service
from core.session import get_current_store_id
from core.cache_utils import get_cache_epoch, bump_cache_epoch
import html

from core.supabase_storage import get_invoice_image_urls
from core import bill_pages
# The medicine rows inside an agency are the Products screen's own rows
# (same summary line, same Edit / Delete) - reused, not copied.
from modules.products.ui import _render_product_row

try:
    from st_keyup import st_keyup
except ImportError:          # package not installed: a normal text box is used instead
    st_keyup = None

MEDICINES_PAGE_SIZE = 10
_KEYUP_DEBOUNCE_MS = 150

_CARD_CSS = """
<style>
/* Same look as the Udhar Khata list: a thin white block per agency, the name on
   the left and what is owed on the right (red = baki, green = advance). */
.ag-tiles { display: flex; gap: 0.5rem; margin: 0.2rem 0 0.7rem 0; }
.ag-tile { flex: 1; min-width: 0; background: #fff; border: 1px solid rgba(49,51,63,0.16);
           border-radius: 0.6rem; padding: 0.5rem 0.75rem; }
.ag-tl { font-size: 0.78rem; color: #777; }
.ag-tv { font-size: 1.4rem; font-weight: 800; line-height: 1.25; }
[class*="st-key-agency_card_"] {
    background: #fff;
    border: 1px solid rgba(49, 51, 63, 0.12);
    border-radius: 0.6rem;
    padding: 0;
    margin-bottom: -0.45rem;
    overflow: hidden;
}
[class*="st-key-agency_card_"] [data-testid="stExpander"],
[class*="st-key-agency_card_"] [data-testid="stExpander"] details {
    border: none !important;
    border-radius: 0 !important;
    background: transparent !important;
}
[class*="st-key-agency_card_"] [data-testid="stExpander"] summary {
    padding: 0.55rem 0.75rem;
}
/* the heading "**Name**  :red[₹x baaki]": name left, amount right */
[class*="st-key-agency_card_"] [data-testid="stExpander"] summary [data-testid="stMarkdownContainer"] { width: 100%; }
[class*="st-key-agency_card_"] [data-testid="stExpander"] summary [data-testid="stMarkdownContainer"] p {
    display: flex; justify-content: space-between; align-items: baseline; gap: 0.75rem; margin: 0;
    font-size: 1rem; line-height: 1.3;
}
[class*="st-key-agency_card_"] [data-testid="stExpander"] summary [data-testid="stMarkdownContainer"] p > :first-child {
    min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
[class*="st-key-agency_card_"] [data-testid="stExpander"] summary [data-testid="stMarkdownContainer"] p > :last-child {
    flex: none; font-weight: 700; font-size: 0.95rem;
}
/* what is inside the opened agency: a thin line above it */
[class*="st-key-agency_card_"] [data-testid="stExpanderDetails"] {
    border-top: 1px solid rgba(49, 51, 63, 0.1);
    padding-top: 0.6rem;
}
</style>
"""


def _label_text(text: str) -> str:
    """An agency name as safe heading text (no accidental bold / colour / maths)."""
    for char in "\\*_[]`$<>":
        text = text.replace(char, "\\" + char)
    return text


def _tiles_html(agencies: list, total_balance: float) -> str:
    owing = sum(1 for agency in agencies if agency["balance"] > 0)
    return (
        "<div class='ag-tiles'>"
        f"<div class='ag-tile'><div class='ag-tl'>Total baki</div><div class='ag-tv' style='color:#D32F2F'>"
        f"₹{max(total_balance, 0):,.2f}</div></div>"
        f"<div class='ag-tile'><div class='ag-tl'>Agencies</div><div class='ag-tv'>{len(agencies)}"
        f"<span style='font-size:0.8rem;font-weight:600;color:#888'> ({owing} baki)</span></div></div>"
        "</div>"
    )


@st.cache_data(ttl=840, show_spinner=False)
def _get_bill_image_urls_cached(image_paths: tuple) -> dict:
    """Signed urls (valid 15 min) for every bill photo, from one storage
    call - so opening a bill needs no further wait."""
    return get_invoice_image_urls(list(image_paths))


@st.cache_data(show_spinner=False)
def _get_all_agency_details_cached(store_id: int, _epoch: int) -> dict:
    return agencies_service.get_all_agency_details(store_id)


@st.cache_data(show_spinner=False)
def _get_agency_medicines_cached(store_id: int, _epoch: int) -> dict:
    return agencies_service.get_agency_medicines_by_agency(store_id)


@st.cache_data(show_spinner=False)
def _get_agency_ledger_cached(store_id: int, _epoch: int) -> list:
    return agencies_service.get_agency_ledger(store_id)


@st.cache_data(show_spinner=False)
def _get_agency_detail_cached(store_id: int, agency_id: int, _epoch: int) -> dict:
    return agencies_service.get_agency_detail(store_id, agency_id)


_EDIT_MODE = "ag_edit_mode"
_PENDING = "ag_pending"        # what the owner typed in the Edit mode: {agency_id: {...}} (kept in the session)
_FLASH = "ag_flash"
_SELECTED = "ag_selected"


def render_agencies_page() -> None:
    """Render the Agencies (ledger) screen."""
    st.subheader("🏢 Agencies")

    store_id = get_current_store_id()
    edit_on = bool(st.session_state.get(_EDIT_MODE, False))
    if not edit_on and st.session_state.get(_PENDING):
        _save_pending(store_id)                      # Edit was switched off (or the screen left): save now

    agencies = _get_agency_ledger_cached(store_id, get_cache_epoch(store_id))

    flash = st.session_state.pop(_FLASH, None)
    if not agencies:
        if flash:
            getattr(st, flash[0])(flash[1])
        st.info(
            "No agencies yet. Scanning and saving an invoice with an "
            "agency name will add one here automatically."
        )
        return

    st.markdown(_CARD_CSS, unsafe_allow_html=True)
    edit_on = st.toggle("✏️ Edit", key=_EDIT_MODE, help="Total badlo, agency merge ya delete karo. Band karte hi save ho jata hai.")
    if flash:
        getattr(st, flash[0])(flash[1])

    all_details = _get_all_agency_details_cached(store_id, get_cache_epoch(store_id))
    photo_paths = tuple(sorted({
        path
        for detail in all_details.values()
        for path in bill_pages.all_paths(detail["bills"])
    }))
    image_urls = _get_bill_image_urls_cached(photo_paths) if photo_paths else {}

    total_balance = sum(agency["balance"] for agency in agencies)
    st.markdown(_tiles_html(agencies, total_balance), unsafe_allow_html=True)

    if edit_on:
        _render_edit_panel(store_id, agencies)
        pending = {}
    for agency in agencies:
        balance = agency["balance"]
        if balance > 0:
            balance_label = f":red[₹{balance:,.2f} baaki]"
        elif balance < 0:
            balance_label = f":green[₹{-balance:,.2f} advance]"
        else:
            balance_label = ":gray[Fully paid]"

        with st.container(key=f"agency_card_{agency['agency_id']}"):
            with st.expander(f"**{_label_text(str(agency['agency_name']))}**  {balance_label}"):
                _render_agency_detail(
                    store_id, agency, all_details.get(agency["agency_id"]), image_urls,
                    edit_pending=pending if edit_on else None,
                )
    if edit_on:
        st.session_state[_PENDING] = pending


# ----------------------------------------------------------- Edit mode

def _two(value) -> float:
    try:
        return round(float(value or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _render_totals_editor(agency_id: int, detail: dict, pending: dict) -> None:
    """Total billed / Total paid / Balance as boxes. What is typed is only
    remembered here (in `pending`); it is saved when Edit is switched off."""
    old_billed, old_paid = _two(detail["total_billed"]), _two(detail["total_paid"])
    base = f"{agency_id}_{old_billed:.2f}_{old_paid:.2f}"      # new keys whenever the real totals change
    billed_key, paid_key = f"ag_eb_{base}", f"ag_ep_{base}"
    columns = st.columns(3)
    billed = columns[0].number_input("Total billed (₹)", min_value=0.0, value=old_billed, step=100.0,
                                     format="%.2f", key=billed_key)
    paid = columns[1].number_input("Total paid (₹)", min_value=0.0, value=old_paid, step=100.0,
                                   format="%.2f", key=paid_key)
    # the balance box starts again from billed - paid whenever one of them is changed
    balance = columns[2].number_input("Balance (₹)", value=round(billed - paid, 2), step=100.0, format="%.2f",
                                      key=f"ag_ebal_{base}_{billed:.2f}_{paid:.2f}")
    pending[agency_id] = {"old_billed": old_billed, "old_paid": old_paid,
                          "billed": _two(billed), "paid": _two(paid), "balance": _two(balance)}


def _save_pending(store_id: int) -> None:
    """Save everything typed in the Edit mode (only what really changed)."""
    pending = st.session_state.pop(_PENDING, None) or {}
    if not pending:
        return
    details = _get_all_agency_details_cached(store_id, get_cache_epoch(store_id))
    saved, problem = 0, None
    for agency_id, values in pending.items():
        detail = details.get(agency_id) or {"total_billed": 0, "total_paid": 0}
        if (_two(detail["total_billed"]), _two(detail["total_paid"])) != (values["old_billed"], values["old_paid"]):
            continue                                  # the ledger changed meanwhile: do not overwrite it
        result = agencies_service.apply_total_edit(
            store_id, agency_id, values["old_billed"], values["old_paid"],
            values["billed"], values["paid"], values["balance"],
        )
        if result["status"] == "saved":
            saved += 1
        elif result["status"] == "error":
            problem = result["error"]
    if saved:
        bump_cache_epoch(store_id)
        st.session_state[_FLASH] = ("success", f"✅ {saved} agency ka hisab save ho gaya.")
    if problem:
        st.session_state[_FLASH] = ("error", f"Hisab save nahi ho paya: {problem}")


def _after_agency_change(store_id: int) -> None:
    """Merge / delete changed which agency owns what: every screen that keeps a
    copy (the diary lists, the saved numbers) reads again."""
    bump_cache_epoch(store_id)
    for key in ("lsd_state", "lsa_mobiles", _SELECTED):
        st.session_state.pop(key, None)


def _merge_clicked(store_id: int) -> None:
    chosen = list(st.session_state.get(_SELECTED) or [])
    _save_pending(store_id)                           # typed totals are saved first
    details = agencies_service.get_all_agency_details(store_id)
    names = {a["agency_id"]: a["agency_name"] for a in agencies_service.get_agency_ledger(store_id)}
    result = agencies_service.merge_agencies(store_id, chosen, details)
    if result["status"] == "merged":
        _after_agency_change(store_id)
        st.session_state[_FLASH] = (
            "success", f"✅ {result['count'] + 1} agency merge ho gayi - ab sab '{names.get(result['target'], '')}' me hai.",
        )
    elif result["status"] == "few":
        st.session_state[_FLASH] = ("warning", "Merge ke liye kam se kam 2 agency chuno.")
    else:
        st.session_state[_FLASH] = ("error", f"Merge nahi ho paya: {result['error']}")


def _delete_clicked(store_id: int) -> None:
    chosen = list(st.session_state.get(_SELECTED) or [])
    st.session_state.pop(_PENDING, None)              # the deleted agencies' typed totals are not needed
    result = agencies_service.delete_agencies(store_id, chosen)
    if result["status"] == "deleted":
        _after_agency_change(store_id)
        st.session_state[_FLASH] = ("success", f"🗑️ {result['count']} agency delete ho gayi.")
    elif result["status"] == "few":
        st.session_state[_FLASH] = ("warning", "Pehle agency chuno.")
    else:
        st.session_state[_FLASH] = ("error", f"Delete nahi ho paya: {result['error']}")


def _render_edit_panel(store_id: int, agencies: list) -> None:
    """Edit mode, at the top: choose agencies, then Merge or Delete."""
    st.caption("Agency kholkar uska total badlo. Edit band karte hi sab save ho jayega.")
    labels = {agency["agency_id"]: str(agency["agency_name"]) for agency in agencies}
    chosen = st.multiselect(
        "Agency chuno", options=list(labels), format_func=lambda agency_id: labels.get(agency_id, str(agency_id)),
        key=_SELECTED, placeholder="Merge / delete ke liye agency chuno", label_visibility="collapsed",
    )
    merge_col, delete_col = st.columns(2)
    merge_col.button("🔗 Merge", key="ag_merge_btn", use_container_width=True, disabled=len(chosen) < 2,
                     on_click=_merge_clicked, args=(store_id,))
    with delete_col.popover("🗑️ Delete", use_container_width=True, disabled=not chosen):
        st.caption(f"{len(chosen)} agency, unke bills aur payments sab delete ho jayenge. Wapas nahi aayenge.")
        st.button("Haan, delete karo", key="ag_delete_btn", type="primary",
                  on_click=_delete_clicked, args=(store_id,))


def _render_agency_detail(store_id: int, agency: dict, detail: dict = None, image_urls: dict = None,
                          edit_pending: dict = None) -> None:
    """Render one agency's dropdown: summary, Pay form, its medicines,
    then its bills. `detail` comes from ONE query for all agencies."""
    agency_id = agency["agency_id"]
    if detail is None:
        detail = {"bills": [], "payments": [], "total_billed": 0, "total_paid": 0, "balance": 0}

    if edit_pending is not None:
        _render_totals_editor(agency_id, detail, edit_pending)
    else:
        summary_columns = st.columns(3)
        summary_columns[0].metric("Total billed", f"₹{detail['total_billed']:,.2f}")
        summary_columns[1].metric("Total paid", f"₹{detail['total_paid']:,.2f}")
        summary_columns[2].metric("Balance", f"₹{detail['balance']:,.2f}")

    _render_pay_form(store_id, agency_id)

    _render_medicines_section(store_id, agency_id)

    st.markdown("**Bills**")
    if not detail["bills"]:
        st.caption("No bills recorded yet.")
        return

    bills = detail["bills"]
    if len(bills) > 1:
        # Optional: pick a date and that date's bills come to the top (the rest
        # stay below, nothing is hidden) - no scrolling through a long list.
        picked = st.date_input(
            "📅 Is date ke bill upar lao (zaroori nahi)", value=None, format="DD/MM/YYYY",
            key=f"agency_bill_date_{agency_id}",
        )
        if picked:
            bills, found = agencies_service.bills_of_date_first(bills, picked)
            if found:
                st.caption(f"📅 {picked.strftime('%d %b %Y')} ke {found} bill sabse upar hain.")
            else:
                st.caption(f"{picked.strftime('%d %b %Y')} ka koi bill nahi mila - baaki bills neeche hain.")

    for bill in bills:
        _render_bill_row(bill, image_urls or {})


def _render_medicines_section(store_id: int, agency_id: int) -> None:
    """The agency's medicines. Nothing is read or drawn until the switch
    is turned on, so opening the Agencies screen stays fast."""
    if not st.toggle("💊 Medicines", key=f"agency_meds_open_{agency_id}"):
        return
    _render_agency_medicines(store_id, agency_id)


def _load_more_medicines(limit_key: str) -> None:
    st.session_state[limit_key] = st.session_state.get(limit_key, MEDICINES_PAGE_SIZE) + MEDICINES_PAGE_SIZE


@st.fragment
def _render_agency_medicines(store_id: int, agency_id: int) -> None:
    """Live-search box + the agency's medicines, 10 at a time. A fragment,
    so typing in the search box redraws only this list."""
    search_key = f"agency_meds_search_{agency_id}"
    limit_key = f"agency_meds_limit_{agency_id}"
    last_key = f"agency_meds_last_{agency_id}"

    hint = "Dawai ka naam ya batch likho"
    if st_keyup is not None:
        try:
            term = st_keyup("Search medicine", placeholder=hint, debounce=_KEYUP_DEBOUNCE_MS,
                            key=search_key, label_visibility="collapsed")
        except TypeError:        # an older version without placeholder / label options
            term = st_keyup("Search medicine", debounce=_KEYUP_DEBOUNCE_MS, key=search_key)
    else:
        term = st.text_input("Search medicine", placeholder=hint, key=search_key,
                             label_visibility="collapsed")
    term = term or ""

    # A new search starts again from the first page.
    if st.session_state.get(last_key) != term:
        st.session_state[last_key] = term
        st.session_state[limit_key] = MEDICINES_PAGE_SIZE

    products = _get_agency_medicines_cached(store_id, get_cache_epoch(store_id)).get(agency_id, [])
    if not products:
        st.caption("Is agency ki koi medicine abhi stock me nahi hai.")
        return

    limit = st.session_state.get(limit_key, MEDICINES_PAGE_SIZE)
    page = agencies_service.search_agency_medicines(products, term, limit)
    if not page["items"]:
        st.info("No medicines match your search.")
        return

    st.caption(f"Showing {len(page['items'])} of {page['total']} medicine(s)")
    for product in page["items"]:
        _render_product_row(store_id, product)

    if page["total"] > len(page["items"]):
        st.button(
            f"⬇️ Load {min(MEDICINES_PAGE_SIZE, page['total'] - len(page['items']))} more",
            key=f"agency_meds_more_{agency_id}",
            use_container_width=True,
            on_click=_load_more_medicines,
            args=(limit_key,),
        )


def _render_bill_row(bill: dict, image_urls: dict = None) -> None:
    """Render one bill as a single expandable row - the date + total is
    the collapsed summary (same per-row-expander pattern as Products),
    and opening it reveals the photo, if this bill has one stored.
    Bills saved before the photo-storage feature existed simply have no
    image_path, so the expander just shows "No photo saved"."""
    label = bill["invoice_date"] or "(no date on bill)"
    pages = bill_pages.split_pages(bill.get("image_path"), bill.get("image_content_type"))
    summary = f"🧾 {label}  •  ₹{bill['grand_total']:,.2f}"
    if len(pages) > 1:
        summary += f"  •  📄 {len(pages)} page"      # ONE bill, printed on several pages

    with st.expander(summary):
        if not pages:
            st.caption("No photo saved for this bill.")
            return

        if len(pages) == 1:
            _render_bill_page(pages[0][0], pages[0][1], image_urls)
            return
        # 2-3 pages of ONE bill: side by side, left to right (on a narrow phone
        # screen Streamlit puts them one below the other automatically)
        for column, (number, (image_path, content_type)) in zip(
            st.columns(len(pages)), enumerate(pages, start=1)
        ):
            with column:
                st.markdown(f"**📄 Page {number} / {len(pages)}**")
                _render_bill_page(image_path, content_type, image_urls)


def _render_bill_page(image_path: str, content_type: str, image_urls: dict = None) -> None:
    """One photo (page) of a bill, inside its expander."""
    if True:
        image_url = (image_urls or {}).get(image_path)
        if not image_url:
            st.caption("Could not load the photo right now. Please try again later.")
            return

        if (content_type or "") == "application/pdf":
            st.markdown(f"[Open bill PDF]({image_url})")
        else:
            # st.image()'s own fullscreen viewer doesn't support
            # pinch-zoom inside this app's embedded iframe on mobile -
            # a plain link opens the photo in the browser's OWN image
            # viewer (a new tab), where native pinch-zoom works fully.
            # loading="lazy": the browser downloads the photo only when this
            # bill is opened, not for every bill of every agency on load.
            st.markdown(
                f'<img src="{html.escape(image_url, quote=True)}" loading="lazy" '
                f'style="width:100%;border-radius:6px">',
                unsafe_allow_html=True,
            )
            st.markdown(f"[🔍 Open full-size photo (pinch-to-zoom)]({image_url})")

def _render_pay_form(store_id: int, agency_id: int) -> None:
    """Render the amount/date inputs and "Pay" button for one agency."""
    amount_key = f"agency_pay_amount_{agency_id}"
    date_key = f"agency_pay_date_{agency_id}"
    clear_flag_key = f"_clear_{amount_key}"

    # A widget's own session_state value cannot be changed by code AFTER
    # that widget has already been rendered in this run (Streamlit
    # raises StreamlitWidgetAlreadyInstantiatedError). So clearing the
    # amount box after a successful payment happens here, BEFORE the
    # text_input below is created - a flag set on the previous run
    # (right after recording the payment) is checked and acted on now.
    if st.session_state.pop(clear_flag_key, False):
        st.session_state[amount_key] = ""

    amount_col, date_col, button_col = st.columns([2, 2, 1])
    with amount_col:
        amount_text = st.text_input("Amount paid (₹)", key=amount_key, placeholder="e.g. 4000")
    with date_col:
        paid_on = st.date_input("Paid on", key=date_key)
    with button_col:
        st.write("")
        pay_clicked = st.button("💰 Pay", key=f"agency_pay_button_{agency_id}", use_container_width=True)

    if pay_clicked:
        outcome = agencies_service.record_payment(
            store_id, agency_id, amount_text, str(paid_on)
        )
        if outcome["recorded"]:
            bump_cache_epoch(store_id)
            st.session_state[clear_flag_key] = True
            st.success(f"₹{outcome['amount']:,.2f} payment recorded.")
            st.rerun()
        else:
            st.error(outcome["reason"])