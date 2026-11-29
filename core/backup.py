"""
core/backup.py - one ZIP with the store's whole record, for the Quick Setup
"Backup" button.

The ZIP holds readable PDFs: Products list, Udhar Khata, Low Stock Diary
(plain list + every agency's list) and Agencies (bills + payments). It is made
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


def zip_name() -> str:
    from core import pdf_export
    return f"EasyStock_Backup_{pdf_export.now_ist().strftime('%Y-%m-%d')}.zip"


def build_backup_zip(store_id: int, store_name: str) -> bytes:
    """The backup ZIP as bytes. Never raises."""
    from core import pdf_export
    buffer = io.BytesIO()
    problems = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, make in PARTS:
            try:
                archive.writestr(name, make(store_id, store_name))
            except ImportError:
                problems.append((name, "PDF banane ke liye `reportlab` package install hona chahiye."))
            except Exception as error:
                problems.append((name, str(error)))
        for name, text in problems:
            archive.writestr(name.replace(".pdf", "_problem.txt"), f"{name} nahi ban paya: {text}\n")
        stamp = pdf_export.now_ist().strftime("%d %b %Y, %I:%M %p")
        archive.writestr(
            "README.txt",
            f"EasyStock backup\nStore: {pdf_export.clean_text(store_name)}\nBana: {stamp}\n\n"
            "Isme: Products list, Udhar Khata, Low Stock Diary aur Agencies ki PDF hain.\n",
        )
    return buffer.getvalue()