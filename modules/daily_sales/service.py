"""Daily sales service - what was sold, for how much, and the till (galla).

No Streamlit, no SQL.

  Bikri   = the bill amounts of the period
  Galla   = Bikri - the part left on credit (udhar)   [+ udhar money received, later]
  Margin  = amount - buying cost, only for lines whose buying rate is known;
            the lines without a rate are counted and shown as "pata nahi".
"""

import sys
import uuid
from datetime import date, timedelta

from core import timefmt
from modules.daily_sales import repository
from modules.sales import bill_service


def cost_of_line(line: dict):
    """Buying cost of a bill line, or None when the medicine's rate is not known."""
    rate = bill_service.to_number(line.get("rate"))
    if rate <= 0:
        return None
    pack = line.get("pack")
    quantity = bill_service.to_number(line.get("qty"))
    return round(rate * quantity / pack, 2) if pack else round(rate * quantity, 2)


def record_bill(store_id: int, sold_lines: list, customer: dict = None, credit_amount: float = 0.0, bill_ref: str = None) -> int:
    """Remember the money of the lines that were just sold. NEVER raises: a
    problem here must not touch the sale itself - it is only printed to the log.
    credit_amount (the part of the whole bill left on credit) is spread over the
    lines in proportion to their amounts."""
    try:
        if not sold_lines:
            return 0
        amounts = [bill_service.line_amount(line) for line in sold_lines]
        total = sum(amounts)
        customer_name = str((customer or {}).get("name") or "").strip() or None
        ref = bill_ref or uuid.uuid4().hex[:12]
        credit_total = max(0.0, min(float(credit_amount or 0), total))
        rows, given = [], 0.0
        for index, (line, amount) in enumerate(zip(sold_lines, amounts)):
            if index == len(sold_lines) - 1:
                share = round(credit_total - given, 2)
            else:
                share = round(credit_total * amount / total, 2) if total else 0.0
                given += share
            rows.append({
                "medicine_name": line["name"],
                "qty_text": bill_service.quantity_text(line),
                "amount": amount,
                "cost": cost_of_line(line),
                "credit_amount": share,
                "customer_name": customer_name,
                "bill_ref": ref,
            })
        return repository.add_records(store_id, rows)
    except Exception as error:                      # never block a sale
        print(f"[daily_sales] could not record the bill: {error}", file=sys.stderr)
        return 0


# ---------------------------------------------------------------- periods

def period_range(kind: str, anchor: date):
    """(first day, last day, label) of the day / month / quarter / year of `anchor`."""
    if kind == "month":
        first = anchor.replace(day=1)
        last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return first, last, anchor.strftime("%B %Y")
    if kind == "quarter":
        quarter = (anchor.month - 1) // 3
        first = date(anchor.year, quarter * 3 + 1, 1)
        end_month = quarter * 3 + 3
        last = (date(anchor.year, end_month, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return first, last, f"Q{quarter + 1} {anchor.year} ({first.strftime('%b')}-{last.strftime('%b')})"
    if kind == "year":
        return date(anchor.year, 1, 1), date(anchor.year, 12, 31), str(anchor.year)
    return anchor, anchor, anchor.strftime("%d %b %Y")


def build_report(store_id: int, kind: str, anchor: date) -> dict:
    first, last, label = period_range(kind, anchor)
    start_utc, end_utc = timefmt.day_bounds_utc(first, last)
    records = repository.get_records(store_id, start_utc, end_utc)
    report = summarize(records, kind)
    received = _udhar_received(store_id, first, last)
    report["received"] = received                    # old udhar paid back in this period
    report["galla"] = round(report["galla"] + received, 2)
    report.update({"label": label, "first": first, "last": last, "kind": kind})
    if not records:
        report["old_rows"] = _old_rows(store_id, start_utc, end_utc)
    else:
        report["old_rows"] = []
    return report


def _udhar_received(store_id: int, first: date, last: date) -> float:
    """"Paise mile" entries of Udhar Khata dated in the period: the money of
    old udhar coming back. (The part a customer pays AT the bill is never an
    entry - it is already inside the bill's galla.)"""
    try:
        from modules.udhar import repository as udhar_repository
        from modules.udhar import service as udhar_service
        total = 0.0
        for entry in udhar_repository.list_all_entries(store_id):
            if entry.get("kind") != udhar_service.KIND_GOT:
                continue
            try:
                when = date.fromisoformat(str(entry.get("entry_date"))[:10])
            except ValueError:
                continue
            if first <= when <= last:
                total += float(entry.get("amount") or 0)
        return round(total, 2)
    except Exception:
        return 0.0


def _old_rows(store_id: int, start_utc, end_utc) -> list:
    try:
        history = repository.get_old_history(store_id, start_utc, end_utc)
    except Exception:
        return []
    rows = []
    for row in history:
        local = timefmt.to_ist(row.get("sold_at"))
        quantity = row.get("sold_quantity")
        pack = row.get("pack_size")
        try:
            quantity = bill_service.format_tablets(round(float(quantity) * float(pack)), int(pack)) if pack else str(int(float(quantity)))
        except Exception:
            quantity = str(quantity)
        rows.append({"time": local, "name": row.get("medicine_name") or "", "qty": quantity})
    return rows


def summarize(records: list, kind: str = "day") -> dict:
    """Totals and the per-day (or per-month) breakdown of sale_records rows."""
    sales = credit = margin = 0.0
    unknown = 0
    known_cost_rows = 0
    lines, groups = [], {}
    for row in records:
        amount = float(row.get("amount") or 0)
        credit_part = float(row.get("credit_amount") or 0)
        cost = row.get("cost")
        local = timefmt.to_ist(row.get("sold_at"))
        sales += amount
        credit += credit_part
        row_margin = None
        if cost is None:
            unknown += 1
        else:
            known_cost_rows += 1
            row_margin = amount - float(cost)
            margin += row_margin
        lines.append({
            "time": local, "name": row.get("medicine_name") or "", "qty": row.get("qty_text") or "",
            "amount": amount, "credit": credit_part, "customer": row.get("customer_name") or "",
            "margin": row_margin,
        })
        if local:
            key = local.strftime("%Y-%m") if kind in ("quarter", "year") else local.strftime("%Y-%m-%d")
            group = groups.setdefault(key, {"sales": 0.0, "margin": 0.0, "known": 0, "lines": 0, "when": local})
            group["sales"] += amount
            group["lines"] += 1
            if row_margin is not None:
                group["margin"] += row_margin
                group["known"] += 1
    breakdown = [
        {
            "label": g["when"].strftime("%b %Y" if kind in ("quarter", "year") else "%d %b, %a"),
            "sales": round(g["sales"], 2), "lines": g["lines"],
            "margin": round(g["margin"], 2) if g["known"] else None,
        }
        for _key, g in sorted(groups.items(), reverse=True)
    ]
    return {
        "lines": lines,
        "line_count": len(lines),
        "sales": round(sales, 2),
        "credit": round(credit, 2),
        "galla": round(sales - credit, 2),
        "margin": round(margin, 2) if known_cost_rows else None,
        "margin_unknown_lines": unknown,
        "breakdown": breakdown,
    }