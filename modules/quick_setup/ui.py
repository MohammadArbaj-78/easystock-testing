"""
Quick Setup screen UI.

Lets a store owner build up their starting stock FAST - search India's
medicine master list, tap +/- to set quantities like a simple counter
game, and Save All at once. Batch/expiry/MRP/rate get filled in
properly the first time a real invoice for that medicine is scanned.
"""

import streamlit as st

from modules.quick_setup import service as quick_setup_service
from modules.store_settings import service as store_settings_service
from core.session import get_current_store_id
from core.cache_utils import bump_cache_epoch
from core.session import get_current_store_name

SEARCH_RESULT_LIMIT = 20
_CART_KEY = "quick_setup_cart"


BROWSE_PAGE_SIZE = 20


def render_quick_setup_page() -> None:
    """Render the Quick Setup screen."""
    _inject_medicine_row_css()
    st.subheader("⚡ Quick Setup")
    st.caption(
        "Naye store ke liye: medicine search karo, Excel/CSV upload "
        "karo, ya niche list browse karo - +/- se quantity set karo, "
        "aur ek saath Save All karo."
    )

    store_id = get_current_store_id()
    _reset_if_other_store(store_id)
    cart = st.session_state.setdefault(_CART_KEY, {})

    _render_backup_button(store_id)

    # Save bar is OUTSIDE the tabs - it works on the shared cart, so
    # selections made in EITHER tab (database search/browse, or an
    # uploaded file) get saved together with one click.
    _render_sticky_save_bar(store_id, cart)

    flash_message = st.session_state.pop("quick_setup_flash", None)
    if flash_message:
        st.success(flash_message)

    search_tab, upload_tab = st.tabs(["🔍 Database Search", "📤 Upload Excel/CSV"])
    with search_tab:
        _render_database_search_tab(store_id, cart)
    with upload_tab:
        _render_upload_tab(store_id, cart)


def _render_backup_button(store_id: int) -> None:
    """One button: the whole record (products, udhar, diary, agencies) as ONE PDF file.
    Nothing is made until it is pressed; the screen does not reload."""
    store_name = get_current_store_name()              # read here: the file is made in another thread
    try:
        from core import backup
        with st.container(key="qs_backup"):
            st.download_button(
                "💾 Backup download", data=lambda: backup.build_backup(store_id, store_name),
                file_name=backup.file_name(), mime=backup.mime_type(), key="qs_backup_btn", on_click="ignore",
                help="Products, Udhar, Diary aur Agencies - sab ek PDF file me.",
            )
    except Exception:
        pass                                           # an old Streamlit without these options: no button


def _render_database_search_tab(store_id: int, cart: dict) -> None:
    """The original Quick Setup tab: search the medicine master list,
    or browse it page-by-page with A-Z jump navigation."""
    _render_real_qty_switch(store_id)

    # Streamlit forgets a widget's value while another page is shown, so the
    # search text and the A-Z letter are also kept under plain keys and put
    # back when the owner returns.
    if "quick_setup_search_term" not in st.session_state:
        st.session_state["quick_setup_search_term"] = st.session_state.get("quick_setup_search_memory", "")
    search_col, button_col = st.columns([5, 1.3])
    with search_col:
        search_term = st.text_input(
            "Medicine search karo",
            key="quick_setup_search_term",
            placeholder="e.g. Dolo, Paracetamol, Augmentin",
            label_visibility="collapsed",
        )
    st.session_state["quick_setup_search_memory"] = search_term
    with button_col:
        st.button("🔎 Search", key="quick_setup_search_button", use_container_width=True)

    if search_term and search_term.strip():
        results = quick_setup_service.search_medicines_ranked(search_term, SEARCH_RESULT_LIMIT)
        if not results:
            st.warning("Koi medicine nahi mili. Spelling check karo ya chhota naam try karo.")
            return
        if len(results) >= SEARCH_RESULT_LIMIT:
            st.caption(f"Top {SEARCH_RESULT_LIMIT} results dikha rahe hain. Zyada specific likho.")
        for index, medicine in enumerate(results):
            _render_medicine_block(store_id, medicine, cart, index)
        return

    if "quick_setup_browse_page" not in st.session_state:
        st.session_state["quick_setup_browse_page"] = quick_setup_service.get_last_page(store_id)

    total_medicines = quick_setup_service.count_medicines()
    total_pages = max(1, -(-total_medicines // BROWSE_PAGE_SIZE))
    current_page = min(max(1, st.session_state["quick_setup_browse_page"]), total_pages)

    if "quick_setup_jump_letter" not in st.session_state and st.session_state.get("quick_setup_letter_memory"):
        st.session_state["quick_setup_jump_letter"] = st.session_state["quick_setup_letter_memory"]
    letter_col, _spacer = st.columns([1, 3])
    with letter_col:
        selected_letter = st.selectbox(
            "Jump to letter", list("ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
            key="quick_setup_jump_letter", index=None,
            placeholder="A-Z",
        )
    st.session_state["quick_setup_letter_memory"] = selected_letter
    if selected_letter:
        # Only medicines that really begin with this letter, with their own
        # Prev/Next. The saved "last page" of the full list is untouched, so
        # clearing the letter returns exactly where the owner was.
        _render_letter_list(store_id, cart, selected_letter)
        return

    with st.container(key="qs_pager"):
        prev_col, label_col, next_col = st.columns([1, 2, 1])
        with prev_col:
            st.button("⬅️ Prev", key="quick_setup_prev_page", use_container_width=True,
                       disabled=current_page <= 1, on_click=_change_page, args=(store_id, -1, total_pages))
        with label_col:
            st.markdown(f"<div style='text-align:center;'>Page {current_page} of {total_pages}</div>", unsafe_allow_html=True)
        with next_col:
            st.button("Next ➡️", key="quick_setup_next_page", use_container_width=True,
                       disabled=current_page >= total_pages, on_click=_change_page, args=(store_id, 1, total_pages))

    visible = quick_setup_service.browse_medicines_page(current_page, BROWSE_PAGE_SIZE)
    for index, medicine in enumerate(visible):
        _render_medicine_block(store_id, medicine, cart, index)

def _save_real_qty_switch(store_id: int, key: str) -> None:
    """Switch callback: remember the choice for this store in the database."""
    error_key = f"{key}_error"
    try:
        store_settings_service.set_invoice_saves_real_quantity(store_id, st.session_state[key])
        st.session_state.pop("ls_real_qty", None)      # the Low Stock page reads the switch again
        st.session_state.pop(error_key, None)
    except Exception as exc:
        # Not saved: put the switch back so it never shows a value the
        # database does not have.
        st.session_state[key] = not st.session_state[key]
        st.session_state[error_key] = str(exc)


def _render_real_qty_switch(store_id: int) -> None:
    """The "Asli qty save karo" switch: ON = invoice scans save the real
    quantity, OFF = they save every medicine with quantity 0. Stored per
    store in the database, so it stays as set until the owner changes it."""
    key = f"quick_setup_real_qty_{store_id}"
    if key not in st.session_state:
        st.session_state[key] = store_settings_service.invoice_saves_real_quantity(store_id)

    st.toggle(
        "Asli qty save karo (Invoice Scan)",
        key=key,
        on_change=_save_real_qty_switch,
        args=(store_id, key),
    )
    if st.session_state.get(f"{key}_error"):
        st.error("Ye setting save nahi ho payi. Supabase me store_app_settings table aur uski policy check karo.")
    elif st.session_state[key]:
        st.caption("ON: invoice scan ki medicine asli qty par save hogi.")
    else:
        st.caption(
            "OFF: invoice scan ki sab medicine qty 0 par save hogi "
            "(naam, batch, expiry, MRP sab save hoga)."
        )


def _render_letter_list(store_id: int, cart: dict, letter: str) -> None:
    """The A-Z view: page through ONLY the medicines starting with `letter`."""
    if st.session_state.get("quick_setup_letter_page_for") != letter:
        st.session_state["quick_setup_letter_page_for"] = letter
        st.session_state["quick_setup_letter_page"] = 1

    total = quick_setup_service.count_medicines_starting_with(letter)
    if total == 0:
        st.warning(f"'{letter}' se shuru hone wali koi medicine nahi mili.")
        return
    total_pages = max(1, -(-total // BROWSE_PAGE_SIZE))
    current_page = min(max(1, st.session_state.get("quick_setup_letter_page", 1)), total_pages)

    with st.container(key="qs_pager"):
        prev_col, label_col, next_col = st.columns([1, 2, 1])
        with prev_col:
            st.button("⬅️ Prev", key="quick_setup_letter_prev", use_container_width=True,
                       disabled=current_page <= 1, on_click=_change_letter_page, args=(-1, total_pages))
        with label_col:
            st.markdown(
                f"<div style='text-align:center;'>{letter}: Page {current_page} of {total_pages}</div>",
                unsafe_allow_html=True,
            )
        with next_col:
            st.button("Next ➡️", key="quick_setup_letter_next", use_container_width=True,
                       disabled=current_page >= total_pages, on_click=_change_letter_page, args=(1, total_pages))

    visible = quick_setup_service.browse_medicines_starting_with_page(letter, current_page, BROWSE_PAGE_SIZE)
    for index, medicine in enumerate(visible):
        _render_medicine_block(store_id, medicine, cart, index)


def _change_letter_page(delta: int, total_pages: int) -> None:
    current = st.session_state.get("quick_setup_letter_page", 1)
    st.session_state["quick_setup_letter_page"] = min(max(1, current + delta), total_pages)


_NAME_COLUMN_CANDIDATES = ["name", "medicine", "medicine name", "product", "product name", "item", "item name"]
_QUANTITY_COLUMN_CANDIDATES = ["quantity", "qty", "stock", "stock qty", "available qty", "current stock", "balance qty"]


def _render_upload_tab(store_id: int, cart: dict) -> None:
    """Upload a distributor/seller's own Excel/CSV stock file - parsed
    rows are previewed below using the SAME medicine-block UI (+/-,
    Load more) as the database-search tab, and feed into the SAME
    shared cart, so one Save All (above the tabs) saves everything."""
    _render_seal_sign_section(store_id)
    st.caption(
        "Distributor/seller ki Excel ya CSV file upload karo. File mein "
        "medicine naam ka column hona chahiye (jaise 'Name'/'Medicine'). "
        "File ki quantity nahi li jaati - quantity aap niche set karoge."
    )
    # The uploader widget forgets its file when another page is shown, so the
    # parsed list lives under plain session keys instead and stays until the
    # owner presses "File hatao" (like the Invoice Scan review). The widget
    # key carries a version number so that "File hatao" can give a fresh,
    # empty uploader.
    uploader_version = st.session_state.get("quick_setup_uploader_version", 0)
    uploaded_file = st.file_uploader(
        "Excel ya CSV file chuno", type=["xlsx", "xls", "csv"],
        key=f"quick_setup_uploaded_file_{uploader_version}",
    )

    if uploaded_file is not None:
        file_id = f"{uploaded_file.name}:{hashlib.sha1(uploaded_file.getvalue()).hexdigest()}"
        if st.session_state.get("quick_setup_uploaded_file_id") != file_id:
            try:
                rows = _parse_uploaded_stock_file(uploaded_file)
            except ValueError as error:
                st.error(str(error))
                return
            _forget_uploaded_file(cart)          # a new file replaces the previous one
            st.session_state["quick_setup_uploaded_rows"] = rows
            st.session_state["quick_setup_uploaded_file_name"] = uploaded_file.name
            st.session_state["quick_setup_uploaded_file_id"] = file_id
            st.session_state["quick_setup_upload_limit"] = BROWSE_PAGE_SIZE
            for row in rows:
                cart[row["name"]] = 0.0      # the file gives names only; quantities are set below
                _touch(row["name"])

    rows = st.session_state.get("quick_setup_uploaded_rows")
    if rows is None:
        return

    file_name = st.session_state.get("quick_setup_uploaded_file_name", "")
    st.button(
        f"🗑️ File hatao ({file_name})", key="quick_setup_remove_file",
        use_container_width=True, on_click=_remove_uploaded_file,
    )
    st.caption("Doosre feature par jaane ke baad bhi ye list yahin rahegi, jab tak aap 'File hatao' na dabao.")
    if not rows:
        st.warning("Is file mein koi usable row nahi mili.")
        return

    st.success(f"✅ {len(rows)} medicine(s) file mein mili. Har ek ki quantity 0 se set karo, phir upar Save All dabao.")

    limit = st.session_state.get("quick_setup_upload_limit", BROWSE_PAGE_SIZE)
    visible = rows[:limit]
    for index, row in enumerate(visible):
        fake_medicine = {"name": row["name"], "manufacturer_name": "", "composition": ""}
        _render_medicine_block(store_id, fake_medicine, cart, f"u{index}")

    if len(rows) > limit:
        st.caption(f"Showing {limit} of {len(rows)}")
        st.button(
            f"⬇️ Load {min(BROWSE_PAGE_SIZE, len(rows) - limit)} more",
            key="quick_setup_upload_load_more", use_container_width=True,
            on_click=_load_more_upload,
        )
    

def _render_seal_sign_section(store_id: int) -> None:
    """Bill settings: the store's DL (Drug Licence) number and seal / sign.
    Both are saved for this store and printed on every bill - the DL number
    under the store name, the seal / sign at the bottom - until changed here."""
    from core.exceptions import ValidationError
    from modules.billing import service as billing_service

    with st.expander("🖋️ Bill: DL number, address, seal / sign"):
        try:
            settings = billing_service.get_bill_settings(store_id)
        except Exception:
            settings = {"seal_sign_image": billing_service.get_seal_sign(store_id), "dl_number": None}

        dl_value = st.text_input(
            "Medical ka DL number (Drug Licence) - optional",
            value=settings.get("dl_number") or "", key=f"bill_dl_input_{store_id}", max_chars=80,
        )
        if st.button("💾 DL number save karo", key="bill_dl_save", use_container_width=True):
            try:
                billing_service.save_dl_number(store_id, dl_value)
            except ValidationError as error:
                st.error(str(error))
            except Exception as error:
                st.error(f"Save nahi ho saka (Supabase me store_bill_settings me dl_number column bana hai?): {error}")
            else:
                bump_cache_epoch(store_id)
                st.success("DL number save ho gaya." if dl_value.strip() else "DL number hata diya.")

        address_value = st.text_input(
            "Medical ka address - optional (bill par naam ke neeche chhapega)",
            value=billing_service.get_store_address(store_id), key=f"bill_address_input_{store_id}", max_chars=200,
        )
        if st.button("💾 Address save karo", key="bill_address_save", use_container_width=True):
            try:
                billing_service.save_store_address(store_id, address_value)
            except ValidationError as error:
                st.error(str(error))
            except Exception as error:
                st.error(f"Save nahi ho saka (Supabase me store_bill_settings me store_address column bana hai? SQL chalao): {error}")
            else:
                bump_cache_epoch(store_id)
                st.success("Address save ho gaya." if address_value.strip() else "Address hata diya.")

        seal_flash = st.session_state.pop("bill_seal_flash", None)
        if seal_flash:
            st.success(seal_flash)

        # A new key after every successful save gives an EMPTY uploader, so the
        # previous file can never be picked up again by the next Save press.
        uploader_key = f"bill_seal_uploader_{st.session_state.get('bill_seal_uploader_n', 0)}"
        image = st.file_uploader(
            "Seal ya sign ki image chuno", type=["png", "jpg", "jpeg"], key=uploader_key,
        )
        if image is not None and st.button(
            "💾 Seal / sign save karo", key="bill_seal_save", use_container_width=True,
        ):
            try:
                before = billing_service.get_seal_sign(store_id)
                billing_service.save_seal_sign(store_id, image.getvalue())
                after = billing_service.get_seal_sign(store_id)
            except ValidationError as error:
                st.error(str(error))
            except Exception as error:
                st.error(f"Save nahi ho saki (Supabase me store_bill_settings table bani hai?): {error}")
            else:
                bump_cache_epoch(store_id)
                if after == before:
                    st.warning(
                        "Save chala par database me seal / sign wahi purani dikh rahi hai. "
                        "Agar wahi image dobara upload ki thi to ye theek hai, warna "
                        "Supabase me store_bill_settings ki policy / permission check karo."
                    )
                else:
                    st.session_state["bill_seal_uploader_n"] = st.session_state.get("bill_seal_uploader_n", 0) + 1
                    st.session_state["bill_seal_flash"] = "Seal / sign save ho gayi. Ab har bill ke neeche chhapegi."
                    st.rerun()
        try:
            current = billing_service.get_seal_sign(store_id)
        except Exception:
            current = None
        if current:
            st.caption("Abhi ki seal / sign (bill ke upar right me chhapegi):")
            st.markdown(
                f"<img src='{current}' style='max-width:220px;max-height:110px;object-fit:contain;' alt='seal and sign'>",
                unsafe_allow_html=True,
            )
            left_col, right_col = st.columns(2)
            with left_col:
                st.button("↺ Ghumao", key="bill_seal_turn_left", use_container_width=True,
                          on_click=_turn_seal_sign, args=(store_id, False))
            with right_col:
                st.button("↻ Ghumao", key="bill_seal_turn_right", use_container_width=True,
                          on_click=_turn_seal_sign, args=(store_id, True))
            st.caption("Picture ulti ya khadi dikhe to ↺ ya ↻ dabao.")
        else:
            st.caption("Abhi koi seal / sign upload nahi hui.")
            
def _turn_seal_sign(store_id: int, clockwise: bool) -> None:
    """Quarter turn of the saved seal / sign (runs before the screen is drawn,
    so the picture shown right after is already turned)."""
    from modules.billing import service as billing_service

    try:
        billing_service.rotate_seal_sign(store_id, clockwise)
        bump_cache_epoch(store_id)
    except Exception:
        pass                         # nothing saved / not readable: the picture simply stays as it was

def _forget_uploaded_file(cart: dict) -> None:
    """Drop the uploaded list and the quantities it put in the cart."""
    touched = st.session_state.get("quick_setup_touched_names", set())
    for row in st.session_state.get("quick_setup_uploaded_rows") or []:
        cart.pop(row["name"], None)
        touched.discard(row["name"])
    for key in ("quick_setup_uploaded_rows", "quick_setup_uploaded_file_name",
                "quick_setup_uploaded_file_id", "quick_setup_upload_limit"):
        st.session_state.pop(key, None)


def _remove_uploaded_file() -> None:
    """on_click for "File hatao": forget the list AND hand back a fresh,
    empty uploader (the old one would otherwise re-load the same file)."""
    _forget_uploaded_file(st.session_state.setdefault(_CART_KEY, {}))
    st.session_state["quick_setup_uploader_version"] = st.session_state.get("quick_setup_uploader_version", 0) + 1


def _load_more_upload() -> None:
    st.session_state["quick_setup_upload_limit"] = (
        st.session_state.get("quick_setup_upload_limit", BROWSE_PAGE_SIZE) + BROWSE_PAGE_SIZE
    )


import hashlib
import re

_NAME_HEADER_KEYWORDS = ["name", "medicine", "product", "item", "drug"]
_QUANTITY_HEADER_KEYWORDS = ["qty", "quantity", "stock", "balance", "available", "count"]


def _normalize_header(value) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def _find_column(dataframe, keywords):
    for col in dataframe.columns:
        normalized = _normalize_header(col)
        if any(keyword in normalized for keyword in keywords):
            return col
    return None


def _parse_uploaded_stock_file(uploaded_file) -> list:
    """Parse an uploaded Excel/CSV into [{"name": str, "quantity": 0.0}].

    Only the medicine NAME is taken from the file - the owner sets every
    quantity on screen - so a quantity column is not needed (and, if the
    file has one, it is ignored). The name column is found by FLEXIBLE
    keyword matching on the header (case/punctuation/spacing-insensitive),
    so "Medicine Name", "Item_Name" etc. all work. A medicine that appears
    more than once (same name apart from case/spaces) is listed once.

    Raises:
        ValueError: If the file can't be read, or no name column was
            found (lists the file's actual headers, so the real cause is
            visible instead of a generic "not found").
    """
    import pandas as pd

    try:
        if uploaded_file.name.lower().endswith(".csv"):
            dataframe = pd.read_csv(uploaded_file)
        else:
            dataframe = pd.read_excel(uploaded_file)
    except Exception as error:
        raise ValueError(f"File padhi nahi ja saki: {error}") from error

    name_column = _find_column(dataframe, _NAME_HEADER_KEYWORDS)

    if name_column is None:
        found = ", ".join(str(c) for c in dataframe.columns)
        raise ValueError(
            "File mein medicine naam wala column nahi mila. "
            f"File mein ye columns hain: {found}. "
            "Column header mein kahin 'name'/'medicine'/'item'/'product' "
            "jaisa shabd hona chahiye."
        )

    rows = []
    seen = set()
    for _, record in dataframe.iterrows():
        name = " ".join(str(record[name_column] or "").split())
        if not name or name.lower() == "nan":
            continue
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        rows.append({"name": name, "quantity": 0.0})
    return rows

def _change_page(store_id: int, delta: int, total_pages: int) -> None:
    new_page = min(max(1, st.session_state["quick_setup_browse_page"] + delta), total_pages)
    st.session_state["quick_setup_browse_page"] = new_page
    quick_setup_service.save_last_page(store_id, new_page)
    
def _inject_medicine_row_css() -> None:
    """Forces each medicine row's -/name/+ (and the Prev/Page/Next bar)
    into ONE line, never stacked. Scoped ONLY to containers created
    with a key starting with "qs_row_" or "qs_pager" (Streamlit adds a
    stable st-key-<key> class to such containers) - this NEVER
    touches the search bar's or Save bar's own columns, since those
    containers don't have this key prefix."""
    st.markdown(
        """
        <style>
        div[class*="st-key-qs_row_"] div[data-testid="stHorizontalBlock"],
        div[class*="st-key-qs_pager"] div[data-testid="stHorizontalBlock"] {
            flex-direction: row !important;
            flex-wrap: nowrap !important;
            gap: 0.4rem !important;
            align-items: center !important;
        }
        div[class*="st-key-qs_row_"] div[data-testid="stColumn"],
        div[class*="st-key-qs_pager"] div[data-testid="stColumn"] {
            width: auto !important;
            min-width: 0 !important;
        }
        div[class*="st-key-qs_row_"] div[data-testid="stColumn"]:first-child,
        div[class*="st-key-qs_row_"] div[data-testid="stColumn"]:last-child {
            flex: 0 0 56px !important;
        }
        div[class*="st-key-qs_row_"] div[data-testid="stColumn"]:not(:first-child):not(:last-child) {
            flex: 1 1 auto !important;
        }
        div[class*="st-key-qs_pager"] div[data-testid="stColumn"] {
            flex: 1 1 0 !important;
        }
        div[class*="st-key-qs_row_"] button[kind="secondary"] {
            aspect-ratio: 1 / 1;
            font-size: 1.4rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

def _render_sticky_save_bar(store_id: int, cart: dict) -> None:
    """A save bar that stays visible while scrolling (CSS position:
    sticky). NOTE: sticky positioning inside Streamlit's iframe can
    behave slightly differently across mobile browsers - verify on a
    real phone after deploying; if it doesn't stick, the bar still
    works as a normal (non-sticky) bar at the top.
    """
    selected = {name: qty for name, qty in cart.items() if qty and qty > 0}
    count = len(selected)
    total_qty = sum(selected.values())

    st.markdown(
        """
        <style>
        div[data-testid="stVerticalBlock"] > div:has(> div.quick-setup-save-anchor) {
            position: sticky;
            top: 0;
            z-index: 999;
            background: var(--background-color, #fff);
            padding: 0.5rem 0;
        }
        </style>
        <div class="quick-setup-save-anchor"></div>
        """,
        unsafe_allow_html=True,
    )

    save_col, count_col = st.columns([1, 2])
    with save_col:
        save_clicked = st.button(
            "💾 Save All",
            key="quick_setup_save_button",
            type="primary",
            use_container_width=True,
            disabled=count == 0,
        )
    with count_col:
        if count:
            st.caption(f"✅ {count} medicine(s) selected • Total qty: {total_qty:g}")
        else:
            st.caption("Koi medicine select nahi hui abhi.")

    if save_clicked and count:
        saved = quick_setup_service.save_quantities(store_id, selected)
        bump_cache_epoch(store_id)
        st.session_state[_CART_KEY] = {}
        st.session_state["quick_setup_touched_names"] = set()
        # After every Save All, EVERY medicine in every list (search, A-Z,
        # uploaded file) starts again from 0, so the owner can carry on with
        # the next ones. (_render_medicine_block would otherwise read the
        # quantity straight back from the database and show the same number.)
        st.session_state[_zero_all_key(store_id)] = True
        # st.rerun() follows at once, so a plain st.success() here would
        # vanish before it could be read - show it on the next run instead.
        st.session_state["quick_setup_flash"] = f"✅ {saved} medicine(s) ki quantity save ho gayi."
        st.rerun()

    st.divider()


def _render_medicine_block(store_id: int, medicine: dict, cart: dict, index) -> None:
    """One big, tap-friendly block per medicine: name centered, square
    -/+ on either side, quantity shown inline next to the name."""
    name = medicine["name"]

    if name not in cart:
        if st.session_state.get(_zero_all_key(store_id)):
            cart[name] = 0.0      # after a Save All: start again from 0
        else:
            cart[name] = quick_setup_service.get_saved_quantity(store_id, name)

    quantity = cart[name]
    row_key = f"qs_row_{index}"

    with st.container(border=True, key=row_key):
        minus_col, name_col, plus_col = st.columns([1, 3, 1], vertical_alignment="center")

        with minus_col:
            st.button(
                "➖", key=f"{row_key}_minus",
                use_container_width=True,
                on_click=_adjust_quantity, args=(cart, name, -1),
            )
        with name_col:
            subtitle = medicine.get("manufacturer_name") or medicine.get("composition") or ""
            st.markdown(
                f"<div style='text-align:center;'>"
                f"<div style='font-size:1.05rem; font-weight:600;'>{name}</div>"
                f"<div style='font-size:0.75rem; color:#888;'>{subtitle}</div>"
                f"<div style='font-size:1.3rem; font-weight:700; margin-top:2px;'>"
                f"Qty: {quantity:g}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
        with plus_col:
            st.button(
                "➕", key=f"{row_key}_plus",
                use_container_width=True,
                on_click=_adjust_quantity, args=(cart, name, 1),
            )


def _zero_all_key(store_id: int) -> str:
    """session_state key that is True once this store has pressed Save All
    in this session: from then on every medicine in every list (search,
    A-Z, uploaded file) starts from 0 instead of its saved quantity."""
    return f"quick_setup_zero_all_{store_id}"


def _touch(name: str) -> None:
    """Remember that the owner (or an uploaded file) set this medicine's
    quantity - a pending edit, as opposed to a number merely READ from the
    database for display. Pending edits survive leaving Quick Setup."""
    st.session_state.setdefault("quick_setup_touched_names", set()).add(name)


def discard_database_quantities() -> None:
    """Called by app.py when the owner leaves Quick Setup. Keeps every
    pending edit (typed +/- quantities, an uploaded file's quantities) and
    drops only the quantities that were merely read from the database, so
    they are read fresh next time. Without this, a stale number (say, a
    medicine sold in Sales in the meantime) could be written back by
    Save All."""
    cart = st.session_state.get(_CART_KEY)
    if not cart:
        return
    touched = st.session_state.get("quick_setup_touched_names", set())
    for name in [name for name in cart if name not in touched]:
        del cart[name]


def _reset_if_other_store(store_id: int) -> None:
    """Logout only removes the login, not other session keys, so a
    different store logging in on the same browser session must never see
    the previous store's pending quantities, uploaded list or search."""
    owner_key = "quick_setup_session_store"
    previous = st.session_state.get(owner_key)
    if previous is not None and previous != store_id:
        for key in [key for key in st.session_state if str(key).startswith("quick_setup_") and key != owner_key]:
            del st.session_state[key]
    st.session_state[owner_key] = store_id


def _adjust_quantity(cart: dict, name: str, delta: int) -> None:
    cart[name] = max(0, cart.get(name, 0) + delta)
    _touch(name)

def _set_quantity_from_input(cart: dict, name: str, qty_input_key: str) -> None:
    cart[name] = max(0, int(st.session_state.get(qty_input_key, 0)))
    _touch(name)