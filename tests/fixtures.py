"""Test-only generators for PDFs and images."""
import tempfile
from pathlib import Path

import pymupdf


def _png_bytes(w=40, h=30, color=(200, 30, 30)):
    pix = pymupdf.Pixmap(pymupdf.csRGB, w, h, bytes(color) * (w * h), False)
    return pix.tobytes("png")


def make_pdf(path, pages=3, size=None, text="Lab", rotate=0, image=True, link=True,
             outline=True, form_field=None, password=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    size = size or pymupdf.paper_rect("a4")
    doc = pymupdf.open()
    png = _png_bytes()
    for i in range(pages):
        page = doc.new_page(width=size.width, height=size.height)
        page.insert_text((72, 100), f"{text} p{i + 1}", fontsize=20)
        page.draw_rect(pymupdf.Rect(72, 150, 300, 250), color=(0, 0, 1), fill=(0.8, 0.9, 1))
        if image:
            page.insert_image(pymupdf.Rect(320, 150, 400, 210), stream=png)
        if link:
            page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 300, 200, 320),
                              "uri": "https://example.com/"})
        if form_field and i == 0:
            w = pymupdf.Widget()
            w.field_name = form_field
            w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            w.rect = pymupdf.Rect(72, 400, 300, 420)
            w.field_value = text
            page.add_widget(w)
        if rotate:
            page.set_rotation(rotate)
    if outline:
        doc.set_toc([[1, f"{text} p{i + 1}", i + 1] for i in range(pages)])
    kw = {}
    if password:
        kw = dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password + "o")
    doc.save(str(path), **kw)
    doc.close()
    return path


def make_png(path, w=400, h=300):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_png_bytes(w, h, (30, 160, 60)))
    return path


def tempdir(testcase):
    """A temp dir removed at test end; also points PDFMRG_DATA_DIR inside it."""
    import os
    td = tempfile.TemporaryDirectory()
    testcase.addCleanup(td.cleanup)
    old = os.environ.get("PDFMRG_DATA_DIR")
    os.environ["PDFMRG_DATA_DIR"] = str(Path(td.name) / "data")

    def restore():
        if old is None:
            os.environ.pop("PDFMRG_DATA_DIR", None)
        else:
            os.environ["PDFMRG_DATA_DIR"] = old
    testcase.addCleanup(restore)
    return Path(td.name)
