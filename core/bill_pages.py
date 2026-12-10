"""
Multi-page bills.

One bill can be printed on 2-5 sheets. The bill stays ONE row in the
agency ledger; its photos are kept in the same two columns as before
(image_path / image_content_type), joined with "|":

    "12/a.jpg"                -> a one-page bill (exactly as saved before)
    "12/a.jpg|12/b.jpg"       -> a two-page bill (up to MAX_PAGES)

So no database change is needed and every old bill keeps working.
"""

MAX_PAGES = 5
_SEP = "|"


def join_values(values: list) -> str:
    """List of paths (or content types) -> the one text stored in the column."""
    return _SEP.join(str(v) for v in values if v) or None


def join_types(values: list) -> str:
    """Content types, one per page, keeping blanks so they line up with the paths."""
    return _SEP.join(str(v or "") for v in values) or None


def split_pages(image_path, image_content_type=None) -> list:
    """Stored columns -> [(path, content_type), ...] in page order.
    No photo -> []. If fewer content types than paths were stored, the
    last known type is used for the remaining pages."""
    paths = [p for p in str(image_path or "").split(_SEP) if p]
    types = str(image_content_type or "").split(_SEP)
    pages = []
    for index, path in enumerate(paths):
        if index < len(types) and types[index]:
            content_type = types[index]
        else:
            content_type = types[-1] if types and types[-1] else ""
        pages.append((path, content_type))
    return pages


def all_paths(bills: list) -> list:
    """Every single photo path used by these bills (for one signed-url call)."""
    found = []
    for bill in bills or []:
        for path, _ in split_pages(bill.get("image_path"), bill.get("image_content_type")):
            found.append(path)
    return found