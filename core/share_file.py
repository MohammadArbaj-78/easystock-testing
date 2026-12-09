"""
core/share_file.py - "send this file" button (PDF/photo) for the whole app.

On a phone the browser's own share sheet is opened with the file attached, so
the owner just picks WhatsApp (and the chat). Where the browser cannot share
files (most computers) the file is downloaded instead and a short note says so.

How: the button is an ordinary Streamlit button. A small script is installed
once inside the page itself (a script inside the invisible component would stop
working when that component is redrawn) and answers the click DIRECTLY - the
browser only allows sharing from the tap itself, so the file must already be in
the page: every redraw puts the current file there (window.__esShare).
Nothing is sent or stored anywhere by this code.
"""

import base64
import json

import streamlit as st
import streamlit.components.v1 as components

_LISTENER = """
if (!window.__esShareV1) {
    window.__esShareV1 = true;
    document.addEventListener("click", function (event) {
        var button = event.target && event.target.closest && event.target.closest('[class*="st-key-esshare_"] button');
        var info = window.__esShareFiles || {};
        if (!button) { return; }
        var holder = button.closest('[class*="st-key-esshare_"]');
        var keyClass = Array.prototype.filter.call(holder.classList, function (c) { return c.indexOf("st-key-esshare_") === 0; })[0];
        var data = info[keyClass];
        if (!data) { return; }
        var raw = atob(data.b64), bytes = new Uint8Array(raw.length);
        for (var i = 0; i < raw.length; i++) { bytes[i] = raw.charCodeAt(i); }
        var file = new File([bytes], data.name, { type: data.type });
        var payload = { files: [file], title: data.title };
        function toast(text) {
            var note = document.createElement("div");
            note.textContent = text;
            note.style.cssText = "position:fixed;left:50%;bottom:70px;transform:translateX(-50%);background:#1F2933;color:#fff;" +
                "padding:10px 16px;border-radius:10px;font-size:14px;z-index:99999;max-width:90vw;text-align:center";
            document.body.appendChild(note);
            setTimeout(function () { note.remove(); }, 4500);
        }
        try {
            if (navigator.canShare && navigator.canShare(payload)) {
                navigator.share(payload).catch(function () {});     // closing the menu is not an error
                return;
            }
        } catch (e) {}
        var link = document.createElement("a");
        link.href = URL.createObjectURL(file);
        link.download = data.name;
        document.body.appendChild(link);
        link.click();
        link.remove();
        toast("File download ho gayi - ise WhatsApp me attach karke bhejo.");
    }, true);
}
"""

_CSS = """
<style>
div[class*="st-key-esshare_"] button { background: #25D366 !important; border-color: #25D366 !important; color: #fff !important; font-weight: 700; }
div[class*="st-key-esshare_"] button * { color: #fff !important; }
</style>
"""


def render_share_button(label: str, data: bytes, filename: str, content_type: str, title: str, key: str) -> None:
    """Draw the button and hand the file to the page. `key` must be unique per
    button on a screen."""
    css_key = f"esshare_{key}"
    st.markdown(_CSS, unsafe_allow_html=True)
    st.button(label, key=css_key, use_container_width=True)
    info = {
        f"st-key-{css_key}": {
            "b64": base64.b64encode(data).decode("ascii"),
            "name": filename,
            "type": content_type,
            "title": title,
        }
    }
    components.html(
        "<script>try{var w=window.parent;"
        "w.__esShareFiles=Object.assign(w.__esShareFiles||{}," + json.dumps(info) + ");"
        "if(!w.__esShareV1){var s=w.document.createElement('script');"
        "s.textContent=" + json.dumps(_LISTENER) + ";w.document.head.appendChild(s);}"
        "}catch(e){}</script>",
        height=0,
    )
