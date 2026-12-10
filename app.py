"""
EasyStock - main application entry point.

This file's only responsibility is routing: initialize the database once,
check whether a store is logged in, and show either the login/signup
screen or the main app shell. It deliberately contains no business logic
and no direct database access - if this file starts growing beyond
routing, that's a sign logic is leaking into the wrong layer.
"""

import streamlit as st
import streamlit.components.v1 as components

from config.settings import APP_NAME, LOCALSTORAGE_REFRESH_TOKEN_KEY
from core import ux_helpers
from core.database import initialize_database
from core.session import (
    is_logged_in, get_current_store_name, get_current_owner_name,
    get_current_access_token, get_current_refresh_token, start_session, end_session,
)
from core.supabase_auth import sign_out, restore_session
from core.exceptions import SupabaseAuthError, SupabaseConfigError
from core.login_ui import (
    render_login_signup_screen,
    _persist_refresh_token_to_browser,
)
from modules.dashboard.ui import render_dashboard
from modules.products.ui import render_products_page
from modules.alerts.ui import render_expiry_alerts_page
from modules.alerts.low_stock_ui import render_low_stock_alerts_page
from modules.invoice_scan.upload_ui import render_invoice_scan_page
from modules.invoice_scan import review_service
from modules.sales.ui import render_sales_page
from modules.daily_sales.ui import render_daily_sales_page
from modules.agencies.ui import render_agencies_page
from modules.udhar.ui import render_udhar_page
from modules.quick_setup.ui import render_quick_setup_page, discard_database_quantities

st.set_page_config(
    page_title=APP_NAME,
    page_icon="📦",
    layout="centered",
)

# Schema creation is idempotent (CREATE TABLE IF NOT EXISTS), so calling
# this on every script run is safe and requires no separate setup step -
# important for an MVP that needs to "just work" the first time a store
# opens the app, including on a fresh Streamlit Cloud deployment.
initialize_database()

# Maps a nav label to its module's render function. Adding a new module
# to the app means adding one entry here - app.py itself doesn't grow
# any routing logic per module.
NAV_PAGES = {
    "📊 Dashboard": render_dashboard,
    "💊 Products": render_products_page,
    "🛒 Sales": render_sales_page,
    "📊 Hisaab": render_daily_sales_page,
    "🧾 Invoice Scan": render_invoice_scan_page,
    "⏰ Expiry Alerts": render_expiry_alerts_page,
    "📦 Low Stock": render_low_stock_alerts_page,
    "🏢 Agencies": render_agencies_page,
    "📒 Udhar Khata": render_udhar_page,
    "⚡ Quick Setup": render_quick_setup_page,
}


def render_main_app() -> None:
    """Render the main app shell for a logged-in store: sidebar
    navigation plus whichever module page is currently selected.
    """
    with st.sidebar:
        st.markdown(f"### {get_current_store_name()}")
        st.caption(f"Owner: {get_current_owner_name()}")
        # Plan picker (display only for now: everyone is on the Free Trial and
        # nothing is locked or charged by this choice).
        st.selectbox(
            "Plan",
            ["🆓 Free Trial", "₹299 • Basic", "₹499 • Standard", "₹699 • Advance"],
            index=0,
            key="store_plan_choice",
            label_visibility="collapsed",
        )
        st.divider()
        selected_page = st.radio("Navigate", list(NAV_PAGES.keys()), label_visibility="collapsed")
        st.divider()
        if st.button("Logout", use_container_width=True):
            # Stabilization fix (P0): logout must destroy ALL review
            # state, not just the auth session - review data belongs
            # only to a logged-in store's Invoice Scan screen, and must
            # never survive into whatever the next login sees. Safe to
            # call unconditionally even if no review session exists
            # (review_service.clear_session() is a no-op in that case).
            # This is safe to run in the SAME script run that also
            # calls end_session(): after end_session(), is_logged_in()
            # becomes False, so app.py routes to the login screen this
            # rerun - the Invoice Scan page (and its file_uploader
            # widget) is never instantiated this run, so clear_session()
            # resetting that widget key here cannot conflict with it.
            review_service.clear_session()
            # Migration: logout must explicitly end the Supabase Auth
            # session too, not just this app's own st.session_state -
            # otherwise a stale Supabase session could still be sitting
            # in the Supabase client's own memory after this app
            # considers the user logged out. Read before end_session()
            # clears it; sign_out() itself never raises (see its own
            # docstring), so this can never block logout from
            # completing.
            sign_out(get_current_access_token(), get_current_refresh_token())
            end_session()
            # Requirement 2: also clear the persisted refresh token from
            # the browser's localStorage - otherwise the startup-
            # restoration block below would silently log the user back
            # in on their very next visit, defeating an explicit logout.
            _clear_persisted_refresh_token()
            st.rerun()

        _render_sidebar_style()
        _remove_old_sidebar_backdrop()
        _render_sidebar_swipe()
        _render_mobile_sidebar_autoclose(selected_page)
        _render_back_button_history(selected_page)
        ux_helpers.render_mobile_ux()
    _render_no_pull_refresh_css()

    # Final stabilization fix: the v2.13.4 "isolation" guard that used to
    # sit here (clearing the review session on every navigation away from
    # Invoice Scan) has been REMOVED. It is explicitly no longer wanted:
    # the review must now survive page navigation and remain available
    # until the user clicks "Clear Review" or uploads a genuinely new
    # (different-hash) invoice - navigation alone must never clear it.
    # Logout above still calls review_service.clear_session() - that is
    # a deliberate, separate teardown (a fresh login must never see a
    # previous session's leftover review) and is unaffected by this
    # change. SHA-256 caching in upload_ui.py is untouched either way.

    st.title(f"📦 {APP_NAME}")
    # Leaving Products / Low Stock puts each back on its first page
    # (20 / 25 rows) the next time it is opened, instead of keeping the
    # "Load more" size from the previous visit.
    page_function = NAV_PAGES[selected_page]
    if page_function is not render_products_page:
        for key in ("products_visible_limit", "products_last_search"):
            st.session_state.pop(key, None)
    if page_function is not render_low_stock_alerts_page:
        for key in ("low_stock_visible_limit", "low_stock_last_signature"):
            st.session_state.pop(key, None)
    
    if page_function is not render_sales_page:
        st.session_state.pop("sales_history_visible_limit", None)

    if page_function is not render_udhar_page:
        # Opened again later, Udhar Khata starts at the customer list and
        # reads the balances fresh.
        for key in ("udhar_state", "udhar_selected", "udhar_mode", "udhar_confirm_delete"):
            st.session_state.pop(key, None)
    
    if page_function is not render_quick_setup_page:
        # Quick Setup now keeps what the owner was doing when another page is
        # opened: typed quantities, an uploaded file's list, the search text
        # and A-Z letter. Only quantities merely READ from the database are
        # dropped here, so they are read fresh on return (a sale made in
        # Sales in between must never be undone by Save All).
        discard_database_quantities()
        st.session_state.pop("quick_setup_browse_page", None)
            
    page_function()


def _render_no_pull_refresh_css() -> None:
    """Stop the phone's "pull down to refresh" (and the sideways over-scroll)
    from reloading the whole app when the page is dragged past its top or
    bottom edge. Only the page's own scrolling is kept; scrolling inside the
    app is unchanged."""
    st.markdown(
        """
        <style>
        html, body,
        [data-testid="stApp"], [data-testid="stAppViewContainer"],
        [data-testid="stMain"], section.main, .main {
            overscroll-behavior: none !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_back_button_history(current_page: str) -> None:
    """Make the phone's Back button go to the page visited before, instead of
    leaving the app.

    Each time the selected page changes, the browser's history gets one more
    entry (marked with the page's name). When Back brings one of those
    entries up, the same sidebar item is pressed for the user, so the app
    shows that page. On the very first page there is no earlier entry, so Back
    leaves the app as usual.

    It is a small best-effort script (like the sidebar auto-close above): if
    the sidebar item cannot be found, nothing happens and normal navigation
    is unchanged.
    """
    components.html(
        f"""
        <script>
        (function() {{
            try {{
                var host = window.parent;
                var page = {current_page!r};
                if (!host.__easystockNav) {{
                    var install = function () {{
                        var nav = window.__easystockNav = {{ current: null, fromBack: false }};
                        nav.sync = function (page) {{
                            try {{
                                var base = (history.state && typeof history.state === "object") ? history.state : {{}};
                                if (nav.current === null) {{
                                    history.replaceState(Object.assign({{}}, base, {{ es_page: page }}), "");
                                }} else if (page !== nav.current && !nav.fromBack) {{
                                    history.pushState({{ es_page: page }}, "");
                                }}
                            }} catch (err) {{ /* history not available: no Back support, nothing else changes */ }}
                            nav.fromBack = false;
                            nav.current = page;
                        }};
                        function findLabel(name) {{
                            var labels = document.querySelectorAll('[data-testid="stSidebar"] [role="radiogroup"] label');
                            for (var i = 0; i < labels.length; i++) {{
                                var text = (labels[i].innerText || "").replace(/\\s+/g, " ").trim();
                                if (text === name) {{ return labels[i]; }}
                            }}
                            return null;
                        }}
                        function goTo(name, retry) {{
                            var label = findLabel(name);
                            if (label) {{
                                nav.fromBack = true;
                                setTimeout(function () {{ nav.fromBack = false; }}, 1500);
                                label.click();
                                return;
                            }}
                            if (retry) {{
                                // the sidebar is folded away on a phone: open it once, then try again
                                var opener = document.querySelector(
                                    '[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] button, [data-testid="collapsedControl"] button'
                                );
                                if (opener) {{ opener.click(); }}
                                setTimeout(function () {{ goTo(name, false); }}, 450);
                            }}
                        }}
                        window.addEventListener("popstate", function (e) {{
                            var s = e.state;
                            if (!s || !s.es_page || s.es_page === nav.current) {{ return; }}
                            goTo(s.es_page, true);
                        }});
                    }};
                    var bridge = host.document.createElement("script");
                    bridge.textContent = "(" + install.toString() + ")();";
                    host.document.body.appendChild(bridge);
                }}
                if (host.__easystockNav) {{ host.__easystockNav.sync(page); }}
            }} catch (e) {{
                // best effort - the app works exactly as before without it
            }}
        }})();
        </script>
        """,
        height=0,
    )


# --- Sidebar look (ChatGPT-style) -----------------------------------------
# One <style> block for the whole sidebar. Only the sidebar and its round
# open button are touched; nothing outside them. Nav rows are the sidebar's
# own st.radio (role="radiogroup"), so page selection logic is unchanged -
# only how the rows LOOK changes (no radio dot, icon + text row, highlight on
# the selected page). On phones the rows are ~48px tall with 20px text; the
# sidebar's own width and open / close behaviour are left to Streamlit.
_SIDEBAR_CSS = """<style>
/* ---- round hamburger button (top-left), like ChatGPT ---- */
[data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapsedControl"] button,
[data-testid="collapsedControl"] button {
    width: 44px !important;
    height: 44px !important;
    min-height: 44px !important;
    padding: 0 !important;
    border-radius: 50% !important;
    background-color: #ffffff !important;
    background-image: url("data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='24' height='24' viewBox='0 0 24 24' fill='none' stroke='%232B2620' stroke-width='2' stroke-linecap='round'%3E%3Cpath d='M4 8h16M4 16h10'/%3E%3C/svg%3E") !important;
    background-repeat: no-repeat !important;
    background-position: center !important;
    background-size: 24px 24px !important;
    border: 1px solid rgba(43, 38, 32, 0.08) !important;
    box-shadow: 0 1px 4px rgba(43, 38, 32, 0.14) !important;
}
[data-testid="stExpandSidebarButton"] > *,
[data-testid="stSidebarCollapsedControl"] button > *,
[data-testid="collapsedControl"] button > * {
    display: none !important;
}
/* ---- close button inside the sidebar: same round look ---- */
[data-testid="stSidebarCollapseButton"] button {
    width: 44px !important;
    height: 44px !important;
    border-radius: 50% !important;
    background-color: #ffffff !important;
    border: 1px solid rgba(43, 38, 32, 0.08) !important;
    box-shadow: 0 1px 4px rgba(43, 38, 32, 0.14) !important;
}
[data-testid="stSidebarResizeHandle"] { display: none !important; }
/* ---- feature rows: icon + text, no radio dot ---- */
[data-testid="stSidebar"] [role="radiogroup"] {
    gap: 4px !important;
}
[data-testid="stSidebar"] [role="radiogroup"] label {
    box-sizing: border-box !important;
    width: 100% !important;
    min-height: 40px !important;
    margin: 0 !important;
    padding: 0 12px !important;
    border-radius: 12px !important;
    display: flex !important;
    align-items: center !important;
    cursor: pointer !important;
    transition: background-color 0.15s ease !important;
}
[data-testid="stSidebar"] [role="radiogroup"] label > div:not([data-testid="stMarkdownContainer"]):not(:has([data-testid="stMarkdownContainer"])) {
    display: none !important;
}
[data-testid="stSidebar"] [role="radiogroup"] label [data-testid="stMarkdownContainer"] p {
    margin: 0 !important;
    font-size: 1rem !important;
    font-weight: 500 !important;
    line-height: 1.3 !important;
}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {
    background-color: rgba(43, 38, 32, 0.06) !important;
}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {
    background-color: rgba(26, 122, 110, 0.14) !important;
}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) [data-testid="stMarkdownContainer"] p {
    font-weight: 700 !important;
}
/* ---- phone: bigger rows (the sidebar's own size / open / close is Streamlit's) ---- */
@media (max-width: 768px) {
    [data-testid="stSidebar"] [role="radiogroup"] label {
        min-height: 48px !important;
        padding: 0 14px !important;
    }
    [data-testid="stSidebar"] [role="radiogroup"] label [data-testid="stMarkdownContainer"] p {
        font-size: 1.1rem !important;
        white-space: nowrap !important;
    }
}
</style>"""


def _render_sidebar_style() -> None:
    """ChatGPT-style sidebar look (see _SIDEBAR_CSS above). CSS only."""
    st.markdown(_SIDEBAR_CSS, unsafe_allow_html=True)


def _remove_old_sidebar_backdrop() -> None:
    """Remove the dim layer left over from the earlier swipe / backdrop script.

    That script put a full-screen dim <div> (id easystock-sidebar-backdrop)
    into the browser page. Streamlit reconnects after an update without
    reloading the page, so the old layer stayed on top of the open sidebar and
    swallowed every tap. This removes it; once every browser has been
    reloaded once, this function and its call can be deleted."""
    components.html(
        """
        <script>
        try {
            var old = window.parent.document.getElementById("easystock-sidebar-backdrop");
            if (old) { old.remove(); }
        } catch (e) { /* best effort */ }
        </script>
        """,
        height=0,
    )


# --- Sidebar swipe (phone) ---------------------------------------------------
# Swipe right anywhere on the page -> open the sidebar; swipe left -> close it.
# It ONLY presses Streamlit's own open / close buttons: it changes no sizes,
# positions or layers and adds no dim layer, so the sidebar behaves exactly as
# Streamlit made it. A swipe that starts on a text box, slider, picture-like
# canvas, data table or a sideways-scrolling area is ignored, so those keep
# working normally. Installs itself once per browser page; fails silently.
_SIDEBAR_SWIPE_JS = """
<script>
(function () {
    try {
        var host = window.parent;
        if (host.__easystockSwipeNav) { return; }
        var install = function () {
            if (window.__easystockSwipeNav) { return; }
            window.__easystockSwipeNav = true;
            var MOBILE_MAX = 768;   // same breakpoint as the sidebar CSS
            var MIN_DX = 70;        // minimum sideways travel (px)
            var RATIO = 2;          // sideways travel must be 2x the up/down travel
            var MAX_MS = 700;       // a swipe is quick; slower drags are ignored
            var COOLDOWN_MS = 500;
            var lastAction = 0;
            var OPEN_SELECTORS = [
                '[data-testid="stExpandSidebarButton"]',
                '[data-testid="stSidebarCollapsedControl"] button',
                '[data-testid="collapsedControl"] button'
            ];
            var CLOSE_SELECTORS = [
                '[data-testid="stSidebarCollapseButton"] button',
                '[data-testid="stSidebarCollapseButton"]',
                '[data-testid="stSidebar"] button[kind="header"]'
            ];
            var NO_SWIPE = 'input, textarea, select, canvas, [contenteditable="true"], ' +
                '[role="slider"], [data-testid="stDataFrame"], [data-testid="stDataEditor"]';
            function clickFirst(selectors) {
                for (var i = 0; i < selectors.length; i++) {
                    var el = document.querySelector(selectors[i]);
                    if (el) { el.click(); return true; }
                }
                return false;
            }
            function isOpen() {
                var sb = document.querySelector('[data-testid="stSidebar"]');
                if (!sb) { return false; }
                var attr = sb.getAttribute('aria-expanded');
                if (attr !== null) { return attr === 'true'; }
                return sb.getBoundingClientRect().right > 40;
            }
            function isMobile() { return window.innerWidth <= MOBILE_MAX; }
            // Pages may mark a block (st.container(key="swipe_ok_...")) whose filter /
            // search boxes must NOT block the sidebar swipe (Expiry Alerts): a swipe
            // that starts on such a box opens the sidebar, a tap still opens the box.
            function inSwipeOk(el) {
                return !!(el && el.closest && el.closest('[class*="st-key-swipe_ok_"]'));
            }
            function startsOnNoSwipe(el, checkScrollers) {
                while (el && el !== document.body) {
                    if (el.nodeType === 1) {
                        if (el.matches && el.matches(NO_SWIPE)) {
                            var freeInput = el.tagName === 'INPUT' && inSwipeOk(el) && document.activeElement !== el;
                            if (!freeInput) { return true; }
                        }
                        if (checkScrollers) {
                            var cs = window.getComputedStyle(el);
                            if (/(auto|scroll)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1) { return true; }
                        }
                    }
                    el = el.parentNode;
                }
                return false;
            }

            var startX = 0, startY = 0, startT = 0, mode = null, fromSwipeOk = false;
            document.addEventListener('touchstart', function (e) {
                mode = null; fromSwipeOk = false;
                if (!isMobile() || !e.touches || e.touches.length !== 1) { return; }
                var t = e.touches[0];
                startX = t.clientX; startY = t.clientY; startT = Date.now();
                fromSwipeOk = inSwipeOk(e.target);
                if (isOpen()) {
                    if (!startsOnNoSwipe(e.target, false)) { mode = 'close'; }
                } else if (!startsOnNoSwipe(e.target, true)) {
                    mode = 'open';
                }
            }, { passive: true });
            // Returns true when this touch end was a swipe that opened / closed the sidebar.
            function onEnd(e) {
                var m = mode; mode = null;
                if (!m || !e.changedTouches || !e.changedTouches.length) { return false; }
                if (Date.now() - startT > MAX_MS || Date.now() - lastAction < COOLDOWN_MS) { return false; }
                var t = e.changedTouches[0];
                var dx = t.clientX - startX, dy = t.clientY - startY;
                if (Math.abs(dx) < MIN_DX || Math.abs(dx) < Math.abs(dy) * RATIO) { return false; }
                if (m === 'open' && dx > 0 && !isOpen()) { lastAction = Date.now(); clickFirst(OPEN_SELECTORS); return true; }
                if (m === 'close' && dx < 0 && isOpen()) { lastAction = Date.now(); clickFirst(CLOSE_SELECTORS); return true; }
                return false;
            }
            document.addEventListener('touchend', onEnd, { passive: true });
            // A swipe that started on a filter / search box: the sidebar opens and the
            // box itself must not react (no dropdown, no keyboard).
            document.addEventListener('touchmove', function (e) {
                if (mode !== 'open' || !fromSwipeOk || !e.touches || !e.touches.length || !e.cancelable) { return; }
                var dx = e.touches[0].clientX - startX, dy = e.touches[0].clientY - startY;
                if (Math.abs(dx) > 12 && Math.abs(dx) > Math.abs(dy)) { e.preventDefault(); }
            }, { passive: false, capture: true });
            document.addEventListener('touchend', function (e) {
                if (mode !== 'open' || !fromSwipeOk) { return; }
                if (!onEnd(e)) { return; }
                e.stopPropagation();
                if (e.cancelable) { e.preventDefault(); }
                var calm = function () {
                    var a = document.activeElement;
                    if (a && a !== document.body) {
                        try { a.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', keyCode: 27, bubbles: true })); } catch (x) {}
                        if (a.blur) { a.blur(); }
                    }
                };
                calm(); setTimeout(calm, 60);
            }, { passive: false, capture: true });
            document.addEventListener('touchcancel', function () { mode = null; }, { passive: true });
        };
        var bridge = host.document.createElement('script');
        bridge.textContent = '(' + install.toString() + ')();';
        host.document.body.appendChild(bridge);
        host.__easystockSwipeNav = true;
    } catch (e) {
        // best effort - the sidebar still opens / closes with its buttons
    }
})();
</script>
"""


def _render_sidebar_swipe() -> None:
    """Swipe right / left to open / close the sidebar (phone only)."""
    components.html(_SIDEBAR_SWIPE_JS, height=0)


def _render_mobile_sidebar_autoclose(current_page: str) -> None:
    """Auto-close the sidebar after tapping a nav item, on mobile only.

    Streamlit has no public Python API to collapse the sidebar, so this
    uses a tiny, invisible (height=0) component to detect - on the
    browser side - that the selected nav item just changed, and if the
    viewport is mobile-width, programmatically click Streamlit's own
    native sidebar-collapse control (the same control a user would tap
    themselves). Desktop is unaffected: the collapse click is only
    attempted when window.innerWidth is at or below the same 768px
    breakpoint used above, and this never touches desktop's own sidebar
    state.

    This relies on Streamlit's current internal DOM structure for the
    collapse button (best-effort selectors, several are tried), which
    is not part of Streamlit's public API and could require updating on
    a future Streamlit version upgrade. It is written to fail silently:
    if the collapse control can't be found, navigation still works
    exactly as before, the sidebar just doesn't auto-close.

    A previously-selected-label is tracked in the browser's own
    sessionStorage (survives Streamlit's rerender, cleared when the tab
    closes) so this only fires right after an actual navigation change -
    never on first page load, before the user has tapped anything.
    """
    components.html(
        f"""
        <script>
        // current page: {current_page}
        (function() {{
            try {{
                var doc = window.parent.document;
                var STORAGE_KEY = "easystock_last_nav_selection";

                function getSelectedLabel() {{
                    var checked = doc.querySelector(
                        '[data-testid="stSidebar"] [role="radiogroup"] input:checked'
                    );
                    if (!checked) return null;
                    var label = checked.closest('label');
                    return label ? label.innerText.trim() : null;
                }}

                function collapseSidebarIfMobile() {{
                    if (window.parent.innerWidth > 768) return;
                    var selectors = [
                        '[data-testid="stSidebarCollapseButton"] button',
                        '[data-testid="stSidebarCollapseButton"]',
                        '[data-testid="stSidebar"] button[kind="header"]'
                    ];
                    for (var i = 0; i < selectors.length; i++) {{
                        var el = doc.querySelector(selectors[i]);
                        if (el) {{ el.click(); break; }}
                    }}
                }}

                var current = {current_page!r};
                var last = window.parent.sessionStorage.getItem(STORAGE_KEY);
                if (last && current !== last) {{
                    collapseSidebarIfMobile();
                }}
                window.parent.sessionStorage.setItem(STORAGE_KEY, current);
            }} catch (e) {{
                // Fail silently - this is a best-effort mobile enhancement
                // and must never break navigation if it can't run.
            }}
        }})();
        </script>
        """,
        height=0,
    )


def _clear_persisted_refresh_token() -> None:
    """Clear the browser's persisted Supabase refresh token
    (Requirement 2), called on explicit Logout so a stale token can
    never silently re-authenticate the user on their next visit.
    """
    components.html(
        f"""
        <script>
        try {{
            localStorage.removeItem({LOCALSTORAGE_REFRESH_TOKEN_KEY!r});
        }} catch (e) {{ /* best-effort - logout already succeeded either way */ }}
        </script>
        """,
        height=0,
    )


def _clear_persisted_refresh_token_if_unchanged(token_param: str) -> None:
    """Clear the browser's persisted refresh token ONLY if it still
    matches the exact token that just failed to restore - so a
    genuinely dead token gets cleaned up (preventing it from
    repeatedly interfering with fresh logins), while a token a
    concurrent, successful restore has since overwritten with
    something newer is left untouched.
    """
    components.html(
        f"""
        <script>
        try {{
            if (localStorage.getItem({LOCALSTORAGE_REFRESH_TOKEN_KEY!r}) === {token_param!r}) {{
                localStorage.removeItem({LOCALSTORAGE_REFRESH_TOKEN_KEY!r});
            }}
        }} catch (e) {{ /* best-effort */ }}
        </script>
        """,
        height=0,
    )

def _is_temporary_network_error(error: Exception) -> bool:
    """True if a restore failure looks like a temporary network/server
    problem (timeout, connection error) rather than a rejected token.
    """
    text = str(error).lower()
    return any(
        word in text
        for word in ("timed out", "timeout", "could not reach", "connection", "network", "temporarily")
    )

def _attempt_session_restoration() -> None:
    """Requirement 2: on a fresh Streamlit connection (a full browser
    close/reopen, not just a rerun/navigation - those already work via
    st.session_state and never reach this function, since is_logged_in()
    is already True for them) with no active session, check whether the
    browser has a previously-saved Supabase refresh token and, if so,
    silently restore the session instead of showing the login screen.

    Mechanism: st.query_params is the only way this Python code can
    receive a value the browser's own localStorage holds (a plain
    components.html() call is one-way, Python -> browser only) - so a
    tiny JS snippet checks localStorage and, if a token is found,
    redirects the browser to the same URL with that token appended as
    a query parameter, triggering one fresh page load Python CAN read.
    That redirect is only attempted when no such query parameter is
    already present, so this cannot loop: either restoration succeeds
    (session starts, query param cleared, normal app renders) or it
    fails (the query param is cleared AND the stale localStorage token
    is cleared below), and either way the next load has nothing left to
    retry.

    The redirect itself cannot be triggered directly from this
    component's own script: components.html() renders inside a
    sandboxed iframe (allow-scripts + allow-same-origin, but no
    allow-top-navigation/-by-user-activation), and browsers explicitly
    block a sandboxed frame from navigating the top-level window - this
    silently broke restoration before (confirmed with real-browser
    testing; the browser logs a console security warning, not a
    catchable JS exception, so the surrounding try/catch below never
    saw it). The fix: instead of navigating window.parent directly,
    the script below injects a small <script> element into
    window.parent.document itself - because allow-same-origin permits
    full DOM access to the parent document, and a script that executes
    as part of the PARENT's own document (rather than originating from
    the sandboxed iframe) is not subject to the top-navigation
    restriction. Verified with a real headless-Chromium reproduction
    against the exact same sandbox attributes before this change.

    The token appears in the URL for exactly one redirect, is read once,
    and is cleared immediately after - it is never logged, never stored
    anywhere else, and this function returns normally (falling through
    to the login screen) on any failure, since an invalid/expired
    stored token must never crash the app.
    """
    token_param = st.query_params.get("rt")

    if token_param:
        # A restoration attempt is already in flight - try it once, then
        # clear the query param either way so this can never loop.
        try:
            store = restore_session(token_param)
            start_session(
                store_id=store["store_id"],
                store_name=store["store_name"],
                owner_name=store["owner_name"],
                access_token=store["access_token"],
                refresh_token=store["refresh_token"],
                low_stock_minimum=store["low_stock_minimum"],
            )
            _persist_refresh_token_to_browser(store["refresh_token"])
            st.query_params.clear()
            st.rerun()
        except (SupabaseAuthError, SupabaseConfigError) as error:
            st.query_params.clear()
            # Only delete the saved token when Supabase actually rejected
            # it. A timeout says nothing about the token, so keep it and
            # the next page refresh simply tries again.
            if not (isinstance(error, SupabaseConfigError) or _is_temporary_network_error(error)):
                _clear_persisted_refresh_token_if_unchanged(token_param)
        return

    # No restoration in flight yet - ask the browser whether it has a
    # saved token at all, only once per fresh page load.
    components.html(
        f"""
        <script>
        try {{
            var token = localStorage.getItem({LOCALSTORAGE_REFRESH_TOKEN_KEY!r});
            var params = new URLSearchParams(window.parent.location.search);
            if (token && !params.has("rt")) {{
                params.set("rt", token);
                var newSearch = params.toString();
                // Cannot navigate window.parent directly from inside this
                // sandboxed iframe (see docstring above) - inject a
                // <script> into the parent document instead, so the
                // navigation runs as the parent's own, unsandboxed script.
                var bridge = window.parent.document.createElement("script");
                bridge.textContent = "window.location.search = " + JSON.stringify(newSearch) + ";";
                window.parent.document.body.appendChild(bridge);
            }}
        }} catch (e) {{
            // localStorage unavailable, or no token saved - fall through
            // to the normal login screen, exactly as before this feature.
        }}
        </script>
        """,
        height=0,
    )


if is_logged_in():
    # Supabase rotates the refresh token every time it is used, so the
    # copy in the browser must always be the CURRENT one. Writing it
    # here (once per new token, after any login/restore rerun has
    # finished) guarantees it lands.
    _current_refresh_token = get_current_refresh_token()
    if _current_refresh_token and st.session_state.get("_persisted_refresh_token") != _current_refresh_token:
        _persist_refresh_token_to_browser(_current_refresh_token)
        st.session_state["_persisted_refresh_token"] = _current_refresh_token
    render_main_app()
else:
    _attempt_session_restoration()
    render_login_signup_screen()