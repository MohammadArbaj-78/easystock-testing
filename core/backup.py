"""
core/backup.py - one ZIP with the store's whole record, for the Quick Setup
"Backup" button.

The backup is ONE PDF (it opens on a phone as it is): a cover page, then Products
list, Udhar Khata, Low Stock Diary (plain list + every agency's list) and Agencies
(bills + payments), each with a bookmark. Only if no PDF-merge library is there it
is a ZIP of the same PDFs. It is made
only when the button is pressed, in another thread, so it never uses
st.session_state: everything it needs is passed in. A part that cannot be made
(for example a missing table) does not stop the others - the ZIP then holds a
small "<name>_problem.txt" saying what went wrong.
"""

import io
import zipfile


def _products_pdf(store_id: int, store_name: str) -> bytes:
    from core import pdf_export
    from modules.products import service as products_service
    return pdf_export.build_products_pdf(store_name, products_service.search_products(store_id))


def _udhar_pdf(store_id: int, store_name: str) -> bytes:
    from modules.udhar import service as udhar_service
    return udhar_service.build_pdf(store_id, store_name)


def _diary_pdf(store_id: int, store_name: str) -> bytes:
    from core import pdf_export
    from modules.agencies import service as agencies_service
    from modules.low_stock_diary import service as diary_service
    rows = diary_service.get_entries(store_id)
    names = {a["agency_id"]: a["agency_name"] for a in agencies_service.get_agency_ledger(store_id)}
    plain, by_agency = diary_service.split_rows(rows)
    groups = [
        (names.get(agency_id) or f"Agency {agency_id}", list(reversed(items)))
        for agency_id, items in sorted(by_agency.items(), key=lambda pair: str(names.get(pair[0], "")).lower())
    ]
    return pdf_export.build_diary_pdf(store_name, list(reversed(plain)), groups)


def _agencies_pdf(store_id: int, store_name: str) -> bytes:
    from core import pdf_export
    from modules.agencies import service as agencies_service
    return pdf_export.build_agencies_pdf(
        store_name, agencies_service.get_agency_ledger(store_id), agencies_service.get_all_agency_details(store_id)
    )


PARTS = (
    ("Products_list.pdf", _products_pdf),
    ("Udhar_Khata.pdf", _udhar_pdf),
    ("Low_Stock_Diary.pdf", _diary_pdf),
    ("Agencies_Ledger.pdf", _agencies_pdf),
)

_TITLES = {
    "Products_list.pdf": "Products list",
    "Udhar_Khata.pdf": "Udhar Khata",
    "Low_Stock_Diary.pdf": "Low Stock Diary",
    "Agencies_Ledger.pdf": "Agencies",
}


def _merge_library():
    """"fitz" (PyMuPDF, already part of the app) or "pypdf", else None."""
    try:
        import fitz  # noqa: F401
        return "fitz"
    except ImportError:
        pass
    try:
        import pypdf  # noqa: F401
        return "pypdf"
    except ImportError:
        return None


def one_file_possible() -> bool:
    """True when everything can be put in ONE PDF (opens on a phone as it is)."""
    return _merge_library() is not None


def file_name() -> str:
    from core import pdf_export
    day = pdf_export.now_ist().strftime("%Y-%m-%d")
    return f"EasyStock_Backup_{day}.pdf" if one_file_possible() else f"EasyStock_Backup_{day}.zip"


def mime_type() -> str:
    return "application/pdf" if one_file_possible() else "application/zip"


def build_backup(store_id: int, store_name: str) -> bytes:
    """What the Backup button downloads: one PDF (cover + every part, with
    bookmarks); a ZIP of the PDFs if no PDF-merge library is there. Never raises."""
    if one_file_possible():
        try:
            return build_backup_pdf(store_id, store_name)
        except Exception:
            pass
    return build_backup_zip(store_id, store_name)


def _make_parts(store_id: int, store_name: str) -> list:
    """[(file name, pdf bytes or None, problem text)] - a part that fails does not stop the rest."""
    from core import pdf_export
    made = []
    for name, make in PARTS:
        try:
            made.append((name, make(store_id, store_name), ""))
        except ImportError:
            made.append((name, None, "PDF banane ke liye `reportlab` package install hona chahiye."))
        except Exception as error:
            made.append((name, None, str(error)))
    return made


def build_backup_pdf(store_id: int, store_name: str) -> bytes:
    """ONE PDF: a cover page (what is inside, from which page), then Products,
    Udhar, Diary, Agencies - each with its own bookmark."""
    from core import pdf_export
    made = _make_parts(store_id, store_name)
    documents = []                                               # (title, pdf bytes)
    for name, data, problem in made:
        title = _TITLES.get(name, name)
        documents.append((title, data if data else pdf_export._error_pdf(f"{title} nahi ban paya: {problem}")))

    library = _merge_library()
    counts = [_page_count(library, data) for _, data in documents]
    sections, page = [], 2                                       # the cover is page 1
    for (title, _), count in zip(documents, counts):
        sections.append((title, page, count))
        page += count
    cover = pdf_export.build_backup_cover_pdf(store_name, sections)
    return _merge(library, cover, documents, sections)


def _page_count(library: str, data: bytes) -> int:
    if library == "fitz":
        import fitz
        with fitz.open(stream=data, filetype="pdf") as document:
            return document.page_count
    import pypdf
    return len(pypdf.PdfReader(io.BytesIO(data)).pages)


def _merge(library: str, cover: bytes, documents: list, sections: list) -> bytes:
    if library == "fitz":
        import fitz
        out = fitz.open()
        for data in [cover] + [pdf for _, pdf in documents]:
            with fitz.open(stream=data, filetype="pdf") as part:
                out.insert_pdf(part)
        out.set_toc([[1, title, first] for title, first, _ in sections])
        result = out.tobytes(garbage=3, deflate=True)
        out.close()
        return result
    import pypdf
    writer = pypdf.PdfWriter()
    for data in [cover] + [pdf for _, pdf in documents]:
        for pdf_page in pypdf.PdfReader(io.BytesIO(data)).pages:
            writer.add_page(pdf_page)
    for title, first, _ in sections:
        writer.add_outline_item(title, first - 1)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def zip_name() -> str:
    from core import pdf_export
    return f"EasyStock_Backup_{pdf_export.now_ist().strftime('%Y-%m-%d')}.zip"


def build_backup_zip(store_id: int, store_name: str) -> bytes:
    """The fallback: the PDFs in one ZIP. Never raises."""
    from core import pdf_export
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data, problem in _make_parts(store_id, store_name):
            if data:
                archive.writestr(name, data)
            else:
                archive.writestr(name.replace(".pdf", "_problem.txt"), f"{name} nahi ban paya: {problem}\n")
        stamp = pdf_export.now_ist().strftime("%d %b %Y, %I:%M %p")
        archive.writestr(
            "README.txt",
            f"EasyStock backup\nStore: {pdf_export.clean_text(store_name)}\nBana: {stamp}\n\n"
            "Isme: Products list, Udhar Khata, Low Stock Diary aur Agencies ki PDF hain.\n",
        )
    return buffer.getvalue()