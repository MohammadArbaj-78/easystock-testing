"""
core/timefmt.py - show stored times in Indian time.

The database keeps times in UTC, written in two shapes:
  SQLite   "2026-10-08 10:33:08"                    (no zone = UTC)
  Supabase "2026-10-08T10:33:08.936458+00:00"       (with zone)
Both are read here and shown as "08 Oct 2026, 04:03 PM" in IST - never as the
raw text, and never in the server's own timezone (a cloud server runs in UTC).
"""

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def parse_utc(value):
    """A stored time -> an aware datetime, or None if it cannot be read."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            try:
                parsed = datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def to_ist(value):
    parsed = parse_utc(value)
    return parsed.astimezone(IST) if parsed else None


def format_ist(value, fmt: str = "%d %b %Y, %I:%M %p") -> str:
    """"08 Oct 2026, 04:03 PM" (the original text if it cannot be read)."""
    local = to_ist(value)
    return local.strftime(fmt) if local else str(value or "")


def today_ist() -> date:
    return datetime.now(IST).date()


def day_bounds_utc(start: date, end: date):
    """[start 00:00 IST, end+1 00:00 IST) as aware UTC datetimes."""
    first = datetime(start.year, start.month, start.day, tzinfo=IST).astimezone(timezone.utc)
    after = datetime(end.year, end.month, end.day, tzinfo=IST).astimezone(timezone.utc) + timedelta(days=1)
    return first, after
