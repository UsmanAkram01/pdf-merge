import unittest

import pymupdf

from pdfmrg import sources
from pdfmrg.sources import SourceError, NeedsPassword
from tests.fixtures import make_pdf, make_png, tempdir

DOCX_MSG = "Save this as PDF in Word first (File → Save As → PDF)."
OTHER_MSG = "This file type can't be added. Add PDFs or images."


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)

    def test_probe_pdf_unicode_space_path(self):
        p = make_pdf(self.tmp / "with space" / "لیب 1.pdf")
        it = sources.probe(str(p))
        self.assertEqual((it.kind, it.page_count, it.bookmark_title), ("pdf", 3, "لیب 1"))
        self.assertEqual(len(it.sha256), 64)
        self.assertEqual(it.size, p.stat().st_size)

    def test_probe_docx_refused(self):
        p = self.tmp / "Rubric.docx"
        p.write_bytes(b"")
        with self.assertRaises(SourceError) as cm:
            sources.probe(str(p))
        self.assertEqual(cm.exception.user_message, DOCX_MSG)

    def test_probe_doc_refused(self):
        p = self.tmp / "Old.DOC"
        p.write_bytes(b"x")
        with self.assertRaises(SourceError) as cm:
            sources.probe(str(p))
        self.assertEqual(cm.exception.user_message, DOCX_MSG)

    def test_probe_other_refused(self):
        p = self.tmp / "x.txt"
        p.write_text("hi")
        with self.assertRaises(SourceError) as cm:
            sources.probe(str(p))
        self.assertEqual(cm.exception.user_message, OTHER_MSG)

    def test_encrypted_needs_password(self):
        p = make_pdf(self.tmp / "locked.pdf", password="pw1")
        with self.assertRaises(NeedsPassword):
            sources.probe(str(p))
        with self.assertRaises(NeedsPassword):
            sources.probe(str(p), password="wrong")
        it = sources.probe(str(p), password="pw1")
        self.assertEqual(it.page_count, 3)
        doc = sources.open_pdf(it, {str(p): "pw1"})
        self.assertIn("Lab p1", doc[0].get_text())

    def test_damaged_pdf(self):
        p = self.tmp / "bad.pdf"
        p.write_bytes(b"\x00garbage" * 50)
        with self.assertRaises(SourceError) as cm:
            sources.probe(str(p))
        self.assertEqual(cm.exception.user_message, "This PDF is damaged and can't be opened.")

    def test_missing_file(self):
        with self.assertRaises(SourceError):
            sources.probe(str(self.tmp / "nope.pdf"))

    def test_image_page(self):
        p = make_png(self.tmp / "photo.png", 400, 300)
        it = sources.probe(str(p))
        self.assertEqual((it.kind, it.page_count), ("image", 1))
        doc = sources.open_pdf(it, {})
        page = doc[0]
        self.assertAlmostEqual(page.rect.width, pymupdf.paper_rect("a4").height, places=0)
        r = page.get_image_rects(page.get_images()[0][0])[0]
        self.assertLessEqual(r.width, 400 * 0.48 + 0.01)
        self.assertAlmostEqual(r.x0, page.rect.width - r.x1, delta=0.5)

    def test_big_image_fits_margins(self):
        p = make_png(self.tmp / "big.png", 3000, 4000)
        doc = sources.open_pdf(sources.probe(str(p)), {})
        page = doc[0]
        r = page.get_image_rects(page.get_images()[0][0])[0]
        self.assertGreaterEqual(r.x0, 36 - 0.01)
        self.assertGreaterEqual(r.y0, 36 - 0.01)
        self.assertLessEqual(r.y1, page.rect.height - 36 + 0.01)

    def test_blank_size(self):
        it = sources.blank_item((612, 792))
        self.assertFalse(it.bookmark_on)
        self.assertEqual(sources.open_pdf(it, {})[0].rect, pymupdf.Rect(0, 0, 612, 792))

    def test_has_form(self):
        p = make_pdf(self.tmp / "form.pdf", form_field="Name")
        self.assertEqual(sources.has_form(pymupdf.open(p)), ["Name"])
        self.assertEqual(sources.has_form(pymupdf.open(make_pdf(self.tmp / "plain.pdf"))), [])


if __name__ == "__main__":
    unittest.main()
