"""Daily sales repository - one row per medicine line of every printed bill.

Kept in its OWN table (sale_records) so the stock and sales-history code is
not touched at all: this table only remembers the MONEY of each sale (amount,
buying cost, how much of it was left on credit). Dual backend like the others.
"""

from config.settings import ACTIVE_DB_BACKEND
from core.database import get_connection

_COLUMNS = "sale_id, store_id, sold_at, medicine_name, qty_text, amount, cost, credit_amount, customer_name, bill_ref"


def add_records(store_id: int, rows: list) -> int:
    """rows: [{"medicine_name", "qty_text", "amount", "cost" (or None),
    "credit_amount", "customer_name", "bill_ref"}]. Returns how many were saved."""
    if not rows:
        return 0
    if ACTIVE_DB_BACKEND == "supabase":
        payload = [{"store_id": store_id, **row} for row in rows]
        _table("sale_records").insert(payload, returning="minimal").execute()
        return len(rows)
    with get_connection() as connection:
        connection.executemany(
            """
            INSERT INTO sale_records (store_id, medicine_name, qty_text, amount, cost,
                                      credit_amount, customer_name, bill_ref)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (store_id, r["medicine_name"], r["qty_text"], r["amount"], r["cost"],
                 r["credit_amount"], r["customer_name"], r["bill_ref"])
                for r in rows
            ],
        )
    return len(rows)


def get_records(store_id: int, start_utc, end_utc) -> list:
    """Records with start_utc <= sold_at < end_utc (aware UTC datetimes), newest first."""
    if ACTIVE_DB_BACKEND == "supabase":
        response = (
            _table("sale_records").select(_COLUMNS).eq("store_id", store_id)
            .gte("sold_at", start_utc.isoformat()).lt("sold_at", end_utc.isoformat())
            .order("sold_at", desc=True).limit(5000).execute()
        )
        return [dict(row) for row in response.data or []]
    with get_connection() as connection:
        rows = connection.execute(
            f"SELECT {_COLUMNS} FROM sale_records WHERE store_id = ? AND sold_at >= ? AND sold_at < ? "
            "ORDER BY sold_at DESC LIMIT 5000",
            (store_id, _sqlite_text(start_utc), _sqlite_text(end_utc)),
        ).fetchall()
    return [dict(row) for row in rows]


def get_old_history(store_id: int, start_utc, end_utc) -> list:
    """sales_history rows (older sales: name, quantity, time - no money) in the range."""
    if ACTIVE_DB_BACKEND == "supabase":
        response = (
            _table("sales_history").select("*").eq("store_id", store_id)
            .gte("sold_at", start_utc.isoformat()).lt("sold_at", end_utc.isoformat())
            .order("sold_at", desc=True).limit(1000).execute()
        )
        return [dict(row) for row in response.data or []]
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT * FROM sales_history WHERE store_id = ? AND sold_at >= ? AND sold_at < ? "
            "ORDER BY sold_at DESC LIMIT 1000",
            (store_id, _sqlite_text(start_utc), _sqlite_text(end_utc)),
        ).fetchall()
    return [dict(row) for row in rows]


def _sqlite_text(moment) -> str:
    """SQLite stores sold_at as naive UTC text 'YYYY-MM-DD HH:MM:SS'."""
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _table(name: str):
    from core.supabase_client import get_supabase_client
    return get_supabase_client().table(name)
