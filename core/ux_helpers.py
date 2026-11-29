"""
core/ux_helpers.py - two small phone-browser helpers for the whole app.

1. Keyboard: when a text box is tapped on a phone the keyboard covers the lower
   half of the screen (and the Save button with it). The page is nudged up so the
   tapped box sits near the top of what is still visible, with its block and the
   button below it in view. Extra room is added at the bottom only while a box is
   focused, so there is always something to scroll into.
2. Page change: tapping another page in the sidebar used to show the old page
   faded for a second or two. While the new page loads, the old (stale) elements
   of the main area are kept hidden instead.

Both are best effort: they only touch classes on <html> and scroll positions, run
only on a phone-width screen (keyboard) / after a sidebar tap (page change), and
do nothing - without any error - if the browser or Streamlit looks different.
The script is installed once per browser page, inside the page itself (a script
inside the small invisible component would stop working when that component is
redrawn).
"""

import streamlit.components.v1 as components

_JS = """
<script>
try {
    var run = function () {
        if (window.__easystockUxV1) { return; }
        window.__easystockUxV1 = true;
        var doc = document, root = doc.documentElement;
        var MOBILE_MAX = 768;

        var style = doc.createElement("style");
        style.textContent =
            'html.es-kb [data-testid="stMain"] [data-testid="stMainBlockContainer"],' +
            'html.es-kb [data-testid="stMain"] .block-container { padding-bottom: 60vh !important; }' +
            'html.es-nav [data-testid="stMain"] [data-stale="true"] { visibility: hidden !important; }';
        doc.head.appendChild(style);

        function isMobile() { return window.innerWidth <= MOBILE_MAX; }

        // ---------------------------------------------------- keyboard
        var SKIP_TYPES = ["checkbox", "radio", "button", "submit", "file", "range", "color", "hidden", "image", "reset"];
        function isField(el) {
            if (!el || el.nodeType !== 1) { return false; }
            var tag = el.tagName;
            if (tag === "TEXTAREA") { return true; }
            if (tag === "INPUT") { return SKIP_TYPES.indexOf((el.type || "text").toLowerCase()) < 0; }
            if (tag === "IFRAME") { return el.getBoundingClientRect().height > 20; }   // the live search box
            return false;
        }
        function scrollerOf(el) {
            var node = el.parentElement;
            while (node && node !== doc.body) {
                var overflow = window.getComputedStyle(node).overflowY;
                if (/(auto|scroll)/.test(overflow) && node.scrollHeight > node.clientHeight + 4) { return node; }
                node = node.parentElement;
            }
            return doc.scrollingElement || root;
        }
        function adjust(el) {
            if (!isMobile() || !el || !doc.contains(el)) { return; }
            var vv = window.visualViewport;
            var visibleHeight = vv ? vv.height : window.innerHeight;
            var visibleTop = vv ? vv.offsetTop : 0;
            if (vv && window.innerHeight - vv.height < 120) { return; }      // no keyboard on screen
            var rect = el.getBoundingClientRect();
            var wantTop = visibleTop + Math.max(visibleHeight * 0.18, 78);   // below Streamlit's top bar
            var tooLow = rect.top > visibleTop + visibleHeight * 0.45 || rect.bottom > visibleTop + visibleHeight - 8;
            var tooHigh = rect.top < visibleTop + 70;
            if (tooLow || tooHigh) {
                scrollerOf(el).scrollBy({ top: rect.top - wantTop, behavior: "smooth" });
            }
        }
        var focusTimer = null, resizeTimer = null, blurTimer = null;
        doc.addEventListener("focusin", function (event) {
            var el = event.target;
            if (!isMobile() || !isField(el)) { return; }
            root.classList.add("es-kb");
            clearTimeout(blurTimer);
            clearTimeout(focusTimer);
            focusTimer = setTimeout(function () { adjust(el); }, 350);       // after the keyboard slid up
        }, true);
        doc.addEventListener("focusout", function () {
            clearTimeout(blurTimer);
            blurTimer = setTimeout(function () {
                if (!isField(doc.activeElement)) { root.classList.remove("es-kb"); }
            }, 400);
        }, true);
        if (window.visualViewport) {
            window.visualViewport.addEventListener("resize", function () {
                clearTimeout(resizeTimer);
                resizeTimer = setTimeout(function () {
                    if (isField(doc.activeElement)) { adjust(doc.activeElement); }
                }, 120);
            });
        }

        // ---------------------------------------------------- page change
        var navStart = 0, navTimer = null, quietTimer = null, observer = null, sawStale = false;
        function endNav() {
            root.classList.remove("es-nav");
            clearTimeout(navTimer); clearTimeout(quietTimer);
            if (observer) { observer.disconnect(); observer = null; }
        }
        function check() {
            clearTimeout(quietTimer);
            quietTimer = setTimeout(function () {
                var stale = doc.querySelector('[data-testid="stMain"] [data-stale="true"]');
                if (stale) { sawStale = true; check(); return; }
                if (sawStale || Date.now() - navStart > 1500) { endNav(); } else { check(); }
            }, 250);
        }
        function startNav() {
            navStart = Date.now(); sawStale = false;
            root.classList.add("es-nav");
            clearTimeout(navTimer);
            navTimer = setTimeout(endNav, 6000);                            // never stays hidden longer
            if (observer) { observer.disconnect(); }
            observer = new MutationObserver(check);
            observer.observe(doc.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-stale"] });
            check();
        }
        doc.addEventListener("change", function (event) {                    // another page chosen in the sidebar
            var target = event.target;
            if (target && target.matches && target.matches('[data-testid="stSidebar"] [role="radiogroup"] input')) {
                startNav();
            }
        }, true);
    };
    var bridge = window.parent.document.createElement("script");
    bridge.textContent = "(" + run.toString() + ")();";
    window.parent.document.body.appendChild(bridge);
} catch (e) { /* best effort - the app works the same without it */ }
</script>
"""


def render_mobile_ux() -> None:
    """Install the helpers (once per browser page; a no-op afterwards)."""
    components.html(_JS, height=0)