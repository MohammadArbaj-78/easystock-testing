"""Hisaab screen: what was sold today (or on any date / month / quarter / year),
the till (galla) and the margin.

Read-only. All numbers come from modules.daily_sales.service.
"""

import html
from datetime import date

import streamlit as st

from core import timefmt
from core.cache_utils import get_cache_epoch
from core.session import get_current_store_id
from modules.daily_sales import service
from modules.sales import bill_service

_KINDS = {"Din": "day", "Mahina": "month", "Quarter": "quarter", "Saal": "year"}
_CARD = (
    "background:#fff;border:1px solid rgba(49,51,63,0.15);border-radius:12px;padding:10px 12px;"
)


@st.cache_data(show_spinner=False, ttl=60)
def _report_cached(store_id: int, kind: str, anchor_text: str, _epoch: int) -> dict:
    return service.build_report(store_id, kind, date.fromisoformat(anchor_text))


def _money(amount) -> str:
    return bill_service.money(float(amount or 0))


def _card(title: str, value: str, note: str = "", color: str = "#1F2933") -> str:
    note_html = f"<div style='font-size:11px;color:#6B7280;margin-top:2px;'>{html.escape(note)}</div>" if note else ""
    return (
        f"<div style='{_CARD}'><div style='font-size:12px;color:#6B7280;'>{html.escape(title)}</div>"
        f"<div style='font-size:20px;font-weight:700;color:{color};'>{html.escape(value)}</div>{note_html}</div>"
    )


def render_daily_sales_page() -> None:
    st.subheader("📊 Hisaab")
    store_id = get_current_store_id()
    today = timefmt.today_ist()

    choice = st.radio("Dekho", list(_KINDS), horizontal=True, key="hisaab_kind", label_visibility="collapsed")
    kind = _KINDS[choice]
    picked = st.date_input("Date chuno", value=today, max_value=today, key="hisaab_date", format="DD/MM/YYYY")

    try:
        report = _report_cached(store_id, kind, picked.isoformat(), get_cache_epoch(store_id))
    except Exception:
        st.warning("Hisaab abhi load nahi ho saka. Supabase me daily_sales_setup.sql ek baar chalaya hai? "
                   "Bikri aur bill pehle ki tarah chal rahe hain.")
        return
    title = "Aaj" if kind == "day" and picked == today else report["label"]
    st.markdown(f"**{html.escape(title)}**" + (f"  ·  {report['label']}" if title == "Aaj" else ""))

    if not report["line_count"] and report.get("received"):
        st.success(f"📥 Purane udhar ka paisa mila: {_money(report['received'])}  ·  Galla {_money(report['galla'])}")
    if kind == "day" and not report["line_count"] and report["old_rows"]:
        _render_old_rows(report["old_rows"])
        return
    if not report["line_count"]:
        st.info("Is samay ki koi bikri record nahi hai.")
        return

    if report["margin"] is None:
        margin_value, margin_note = "pata nahi", "kharid rate maloom nahi"
    else:
        margin_value = _money(report["margin"])
        unknown = report["margin_unknown_lines"]
        margin_note = f"{unknown} dawai ka rate pata nahi" if unknown else ""
    cards = [
        _card("💰 Galla (hath me aaya)", _money(report["galla"]), "bikri - udhar + wasooli" if report.get("received") else "bikri - udhar", "#1A7A6E"),
        _card("🧾 Kul bikri", _money(report["sales"])),
        _card("📈 Margin", margin_value, margin_note),
        _card("💊 Dawai (lines)", str(report["line_count"])),
    ]
    if report["credit"]:
        cards.append(_card("📒 Udhar diya", _money(report["credit"]), "", "#C62828"))
    if report.get("received"):
        cards.append(_card("📥 Udhar wasooli", _money(report["received"]), "purana udhar wapas mila", "#1A7A6E"))
    st.markdown(
        "<div style='display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:6px 0 10px 0;'>"
        + "".join(cards) + "</div>",
        unsafe_allow_html=True,
    )

    if kind != "day":
        _render_breakdown(report)
        return
    _render_day_lines(report["lines"])


def _render_breakdown(report: dict) -> None:
    unit = "Mahina" if report["kind"] in ("quarter", "year") else "Din"
    st.markdown(f"**{unit} ke hisaab se**")
    head = "padding:5px 4px;border-bottom:2px solid #999;"
    cell = "padding:5px 4px;border-bottom:1px solid #ddd;"
    rows = "".join(
        "<tr>"
        f"<td style='{cell}'>{html.escape(item['label'])}</td>"
        f"<td style='{cell}text-align:right;'>{html.escape(_money(item['sales']))}</td>"
        f"<td style='{cell}text-align:right;'>{html.escape(_money(item['margin']) if item['margin'] is not None else 'pata nahi')}</td>"
        "</tr>"
        for item in report["breakdown"]
    )
    st.markdown(
        "<table style='width:100%;border-collapse:collapse;font-size:14px;'><thead><tr>"
        f"<th style='{head}text-align:left;'>{unit}</th><th style='{head}text-align:right;'>Bikri</th>"
        f"<th style='{head}text-align:right;'>Margin</th></tr></thead><tbody>{rows}</tbody></table>",
        unsafe_allow_html=True,
    )


def _render_day_lines(lines: list) -> None:
    st.markdown("**Aaj kya bika**" if lines else "")
    cell = "padding:6px 4px;border-bottom:1px solid #ddd;vertical-align:top;"
    head = "padding:5px 4px;border-bottom:2px solid #999;"
    rows = []
    for line in lines:
        when = line["time"].strftime("%I:%M %p") if line["time"] else ""
        who = f"<div style='font-size:11px;color:#6B7280;'>{html.escape(line['customer'])}</div>" if line["customer"] else ""
        credit = (
            f"<div style='font-size:11px;color:#C62828;'>udhar {html.escape(_money(line['credit']))}</div>"
            if line["credit"] else ""
        )
        rows.append(
            "<tr>"
            f"<td style='{cell}white-space:nowrap;color:#6B7280;'>{html.escape(when)}</td>"
            f"<td style='{cell}'>{html.escape(line['name'])}{who}</td>"
            f"<td style='{cell}text-align:center;'>{html.escape(line['qty'])}</td>"
            f"<td style='{cell}text-align:right;'>{html.escape(_money(line['amount']))}{credit}</td>"
            "</tr>"
        )
    st.markdown(
        "<table style='width:100%;border-collapse:collapse;font-size:14px;'><thead><tr>"
        f"<th style='{head}text-align:left;'>Time</th><th style='{head}text-align:left;'>Dawai</th>"
        f"<th style='{head}text-align:center;'>Qty</th><th style='{head}text-align:right;'>Amount</th>"
        f"</tr></thead><tbody>{''.join(rows)}</tbody></table>",
        unsafe_allow_html=True,
    )


def _render_old_rows(rows: list) -> None:
    st.caption("Ye purani bikri hai - tab paisa save nahi hota tha, isliye galla / margin nahi dikh sakta.")
    cell = "padding:6px 4px;border-bottom:1px solid #ddd;"
    body = "".join(
        "<tr>"
        f"<td style='{cell}color:#6B7280;white-space:nowrap;'>{html.escape(r['time'].strftime('%I:%M %p') if r['time'] else '')}</td>"
        f"<td style='{cell}'>{html.escape(r['name'])}</td>"
        f"<td style='{cell}text-align:center;'>{html.escape(r['qty'])}</td>"
        f"<td style='{cell}text-align:right;'>—</td></tr>"
        for r in rows
    )
    st.markdown(f"<table style='width:100%;border-collapse:collapse;font-size:14px;'>{body}</table>", unsafe_allow_html=True)