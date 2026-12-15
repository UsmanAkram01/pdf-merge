"""Reading source files: probing, opening (with passwords), image and blank pages."""
import hashlib
import os
from pathlib import Path

import pymupdf

from .model import Item

PDF_EXT = {".pdf"}
IMAGE_EXT = {".png", ".jpg", ".jpeg"}
WORD_EXT = {".docx", ".doc", ".docm", ".dotx", ".rtf", ".odt"}
MSG_WORD = "Save this as PDF in Word first (File → Save As → PDF)."
MSG_OTHER = "This file type can't be added. Add PDFs or images."
MSG_DAMAGED = "This PDF is damaged and can't be opened."
MARGIN = 36.0
PT_PER_PX = 0.48  # 150 dpi: never enlarge an image beyond this


class SourceError(Exception):
    def __init__(self, user_message: str, path: str | None = None):
        super().__init__(user_message)
        self.user_message = user_message
        self.path = path


class NeedsPassword(SourceError):
    def __init__(self, path: str, wrong: bool = False):
        name = Path(path).name
        msg = f"Wrong password for {name}." if wrong else f"{name} is locked with a password."
        super().__init__(msg, path)
        self.wrong = wrong


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def kind_of(path: str) -> str:
    ext = Path(path).suffix.lower()
    if ext in PDF_EXT:
        return "pdf"
    if ext in IMAGE_EXT:
        return "image"
    if ext in WORD_EXT:
        raise SourceError(MSG_WORD, path)
    raise SourceError(MSG_OTHER, path)


def _open_raw_pdf(path: str, password: str | None) -> pymupdf.Document:
    # Raise outside the except block: a chained PyMuPDF exception keeps the file handle open
    # (Windows then can't move or delete the user's file while the error object lives).
    doc, problem = None, None
    try:
        doc = pymupdf.open(path, filetype="pdf")
    except FileNotFoundError:
        problem = f"{Path(path).name} can't be found."
    except Exception:
        problem = MSG_DAMAGED
    if problem:
        import gc
        gc.collect()
        raise SourceError(problem, path)
    if doc.needs_pass:
        if not password:
            doc.close()
            raise NeedsPassword(path)
        if not doc.authenticate(password):
            doc.close()
            raise NeedsPassword(path, wrong=True)
    if doc.page_count == 0:
        doc.close()
        raise SourceError(MSG_DAMAGED, path) from None
    return doc


def probe(path: str, password: str | None = None) -> Item:
    kind = kind_of(path)
    if not os.path.isfile(path):
        raise SourceError(f"{Path(path).name} can't be found.", path) from None
    if kind == "pdf":
        doc = _open_raw_pdf(path, password)
        pages = doc.page_count
        doc.close()
    else:
        try:
            pymupdf.Pixmap(path)
        except Exception:
            raise SourceError("This image is damaged and can't be opened.", path) from None
        pages = 1
    st = os.stat(path)
    return Item.new(kind, os.path.abspath(path), pages, size=st.st_size, mtime=st.st_mtime,
                    sha256=file_sha256(path), bookmark_title=Path(path).stem)


def blank_item(size: tuple[float, float]) -> Item:
    return Item.new("blank", None, 1, bookmark_title="Blank page", bookmark_on=False,
                    blank_size=(float(size[0]), float(size[1])))


def contents_item(size: tuple[float, float]) -> Item:
    """A contents page: listed and bookmarked like a file; its text is drawn at export from the final order."""
    return Item.new("toc", None, 1, bookmark_title="Contents", bookmark_on=True,
                    blank_size=(float(size[0]), float(size[1])))


def image_page_layout(img_w: int, img_h: int) -> tuple[pymupdf.Rect, pymupdf.Rect]:
    """Return (page rect, image rect) for an image placed on its own page."""
    a4 = pymupdf.paper_rect("a4")
    page = pymupdf.Rect(0, 0, a4.height, a4.width) if img_w > img_h else a4
    avail_w, avail_h = page.width - 2 * MARGIN, page.height - 2 * MARGIN
    scale = min(avail_w / img_w, avail_h / img_h, PT_PER_PX)
    w, h = img_w * scale, img_h * scale
    x0, y0 = (page.width - w) / 2, (page.height - h) / 2
    return page, pymupdf.Rect(x0, y0, x0 + w, y0 + h)


def open_pdf(item: Item, passwords: dict[str, str]) -> pymupdf.Document:
    if item.kind == "pdf":
        return _open_raw_pdf(item.path, passwords.get(item.path))
    doc = pymupdf.open()
    if item.kind in ("blank", "toc"):  # a contents page is an empty page until export draws on it
        w, h = item.blank_size or (pymupdf.paper_rect("a4").width, pymupdf.paper_rect("a4").height)
        doc.new_page(width=w, height=h)
        return doc
    if not os.path.isfile(item.path):
        raise SourceError(f"{Path(item.path).name} can't be found.", item.path)
    pix = pymupdf.Pixmap(item.path)
    page_rect, img_rect = image_page_layout(pix.width, pix.height)
    page = doc.new_page(width=page_rect.width, height=page_rect.height)
    page.insert_image(img_rect, filename=item.path)
    return doc


def has_form(doc: pymupdf.Document) -> list[str]:
    names = []
    for page in doc:
        for w in page.widgets() or []:
            if w.field_name and w.field_name not in names:
                names.append(w.field_name)
    return names
