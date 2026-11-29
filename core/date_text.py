"""
core/date_text.py - read a bill date typed / printed in many styles.

Invoice dates are free text ("12/11/2026", "12-11-26", "12 Nov 2026", "2026-11-12" ...).
parse_loose_date() turns them into a real date so bills can be put in date order;
text it cannot understand gives None (those bills are listed after the dated ones).
Numbers are read day first (Indian bills): 03/04/2026 is 3 April 2026.
"""

import re
from datetime import date

_MONTHS = {name: number for number, name in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _year(text: str) -> int:
    value = int(text)
    return 2000 + value if value < 100 else value


def _make(year: int, month: int, day: int):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_loose_date(value):
    """A datetime.date, or None when the text is not a date we understand."""
    text = str(value or "").strip().lower()
    if not text:
        return None

    match = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)          # 2026-11-12
    if match:
        return _make(int(match.group(1)), int(match.group(2)), int(match.group(3)))

    match = re.search(r"(\d{1,2})[-/. ]+([a-z]{3,9})[-/. ,]+(\d{2,4})", text)   # 12 Nov 2026, 12-Nov-26
    if match and match.group(2)[:3] in _MONTHS:
        return _make(_year(match.group(3)), _MONTHS[match.group(2)[:3]], int(match.group(1)))

    match = re.search(r"([a-z]{3,9})[-/. ]+(\d{1,2})[-/. ,]+(\d{2,4})", text)   # Nov 12, 2026
    if match and match.group(1)[:3] in _MONTHS:
        return _make(_year(match.group(3)), _MONTHS[match.group(1)[:3]], int(match.group(2)))

    match = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", text)         # 12/11/2026 (day first)
    if match:
        day, month, year = int(match.group(1)), int(match.group(2)), _year(match.group(3))
        if month > 12 >= day:                  # clearly month-first: 11/25/2026
            day, month = month, day
        return _make(year, month, day)
    return None


def newest_first(bills: list, date_key: str = "invoice_date", id_key: str = "bill_id") -> list:
    """Bills newest bill-date first. Bills with no readable date come after the
    dated ones (newest saved first); equal dates: the one saved later first."""
    def sort_key(bill):
        parsed = parse_loose_date(bill.get(date_key))
        saved = bill.get(id_key) or 0
        return (parsed is not None, parsed or date.min, saved)

    return sorted(bills, key=sort_key, reverse=True)