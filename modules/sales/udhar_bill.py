"""Sell a bill on credit (udhar): the Sales bill and the Udhar Khata together.

No Streamlit, no SQL. One call does, in this order:
  1. checks the customer (an existing one, or a new name + mobile) and the
     amount received now - BEFORE anything is sold;
  2. sells the medicines (stock goes down, exactly as Print does);
  3. writes ONE "Udhar diya" entry for the part not paid, with the whole bill
     (what, how much, when) in its note;
  4. remembers the bill's money for the Hisaab screen.
The "udhar written" step is the only one after the sale: if it fails the sale
stays, and the result says so plainly so it can be written by hand.
"""

from datetime import datetime, timezone

from core import timefmt
from modules.daily_sales import service as daily_sales_service
from modules.sales import bill_service
from modules.udhar import repository as udhar_repository
from modules.udhar import service as udhar_service

NEW_CUSTOMER = 0          # "customer_id" of the "new customer" choice


def bill_note(lines: list, total: float, paid: float, when_text: str) -> str:
    """One line for the Udhar history: when, what, how much."""
    items = ", ".join(
        f"{line['name']} x {bill_service.quantity_text(line)} = {bill_service.money(bill_service.line_amount(line))}"
        for line in lines
    )
    tail = f"Bill {bill_service.money(total)}" + (f", mila {bill_service.money(paid)}" if paid else "")
    return f"Bill {when_text}: {items} | {tail}"


def whatsapp_text(store_name: str, customer_name: str, lines: list, total: float, paid: float,
                  credit: float, balance: float, when_text: str) -> str:
    parts = [f"*{(store_name or 'Bill').strip()}*", f"Namaste {customer_name} ji 🙏", f"{when_text} ko aapne ye liya:", ""]
    for number, line in enumerate(lines, start=1):
        parts.append(f"{number}. {line['name']} x {bill_service.quantity_text(line)} = {bill_service.money(bill_service.line_amount(line))}")
    parts += ["", f"Bill total: {bill_service.money(total)}"]
    if paid:
        parts.append(f"Abhi mila: {bill_service.money(paid)}")
    parts.append(f"Is bill ka udhar: {bill_service.money(credit)}")
    parts.append(f"*Aapka kul baaki: {bill_service.money(balance)}*")
    parts.append("Dhanyavaad!")
    return "\n".join(parts)


def check(lines: list, customer: dict, paid_text) -> dict:
    """Everything that can be checked before selling.
    customer: {"customer_id": int (NEW_CUSTOMER for a new one), "name", "mobile"}.
    Returns {"error": text} or {"paid": float, "total": float}."""
    total = bill_service.bill_total(lines)
    paid = 0.0
    if str(paid_text or "").strip() not in ("", "0", "0.0"):
        paid = udhar_service.parse_amount(paid_text)
        if paid is None:
            return {"error": "Abhi mila hua amount sahi nahi hai."}
    if paid >= total:
        return {"error": "Poora paisa mil gaya hai to udhar nahi banta - Print dabao."}
    if int(customer.get("customer_id") or 0) == NEW_CUSTOMER:
        name = " ".join(str(customer.get("name") or "").split())
        if not 2 <= len(name) <= 60:
            return {"error": "Naye customer ka naam likho (2 se 60 akshar)."}
        if udhar_service.normalize_mobile(customer.get("mobile")) is None:
            return {"error": "Mobile number 10 digit ka sahi daalo."}
    return {"paid": paid, "total": total}


def sell_on_udhar(store_id: int, store_name: str, lines: list, details: dict, customer: dict, paid: float) -> dict:
    """See the module text. Returns:
    {"sold": [ids], "failed": {id: msg}, "customer": {...}|None, "total", "paid", "credit",
     "balance", "entry_ok": bool, "whatsapp": url, "sms": url, "error": text|None}"""
    result = {"sold": [], "failed": {}, "customer": None, "entry_ok": False, "error": None}

    # 1. the customer (a new one is created now - harmless if the sale then fails)
    customer_id = int(customer.get("customer_id") or 0)
    if customer_id == NEW_CUSTOMER:
        added = udhar_service.add_customer(store_id, customer.get("name"), customer.get("mobile"))
        if added["status"] not in ("added", "exists") or not added.get("customer_id"):
            result["error"] = "Customer nahi ban saka - naam aur mobile check karo."
            return result
        customer_id = added["customer_id"]
    row = udhar_repository.get_customer(store_id, customer_id)
    if row is None:
        result["error"] = "Customer nahi mila."
        return result
    result["customer"] = {"customer_id": customer_id, "name": row["name"], "mobile": row["mobile"]}

    # 2. sell
    outcome = bill_service.sell_bill(store_id, lines)
    result["sold"], result["failed"] = outcome["sold"], outcome["failed"]
    sold_lines = [line for line in lines if line["id"] in set(outcome["sold"])]
    if not sold_lines:
        result["error"] = "Koi dawai bik nahi saki, isliye udhar nahi likha."
        return result

    total = bill_service.bill_total(sold_lines)
    paid = min(float(paid or 0), max(total - 0.01, 0.0))
    credit = round(total - paid, 2)
    when_text = timefmt.format_ist(datetime.now(timezone.utc), "%d %b, %I:%M %p")
    result.update({"total": total, "paid": paid, "credit": credit, "sold_lines": sold_lines})

    # 3. the udhar entry (the sale is already done: report plainly if this fails)
    try:
        entry = udhar_service.add_entry(
            store_id, customer_id, udhar_service.KIND_GAVE, credit,
            bill_note(sold_lines, total, paid, when_text), udhar_service.today_ist(),
        )
        result["entry_ok"] = entry.get("status") == "added"
    except Exception:
        result["entry_ok"] = False
    after = udhar_repository.get_customer(store_id, customer_id) if result["entry_ok"] else None
    balance = float(after["balance"]) if after else credit
    result["balance"] = balance

    # 4. the Hisaab record (never raises)
    daily_sales_service.record_bill(
        store_id, sold_lines, {**(details or {}), "name": row["name"]}, credit_amount=credit,
    )

    text = whatsapp_text(store_name, row["name"], sold_lines, total, paid, credit, balance, when_text)
    result["whatsapp"] = udhar_service.whatsapp_url(row["mobile"], text)
    result["sms"] = udhar_service.sms_url(row["mobile"], text)
    return result
