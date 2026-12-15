import os
import unittest
from unittest import mock

import pymupdf

from pdfmrg import export, sources
from pdfmrg.export import ExportBlocked
from pdfmrg.model import Project
from pdfmrg.sources import SourceError
from tests.fixtures import make_pdf, tempdir


def content_bytes(page):
    doc = page.parent
    return b"".join(doc.xref_stream(x) for x in page.get_contents())


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.a = make_pdf(self.tmp / "src" / "لیب A.pdf", pages=3, text="A")
        self.b = make_pdf(self.tmp / "src" / "Lab B.pdf", pages=2, text="B")
        self.p = Project(name="Manual")
        self.ia = sources.probe(str(self.a))
        self.ib = sources.probe(str(self.b))
        self.p.add_item(self.ia)
        self.p.add_item(self.ib)
        self.out = str(self.tmp / "out dir" / "Manual.pdf")
        os.makedirs(os.path.dirname(self.out))

    def run_export(self, **kw):
        return export.export(self.p, self.out, {}, check=False, **kw)

    def test_order_and_count(self):
        self.p.move_pages([3], 0)   # B0 A0 A1 A2 B1
        self.p.delete_pages([4, 2])  # B0 A0 A2
        self.p.move_pages([2], 1)   # B0 A2 A0
        res = self.run_export()
        doc = pymupdf.open(self.out)
        self.assertEqual(res.page_count, 3)
        texts = [doc[i].get_text() for i in range(3)]
        self.assertIn("B p1", texts[0])
        self.assertIn("A p3", texts[1])
        self.assertIn("A p1", texts[2])
        self.assertEqual(doc.metadata["title"], "Manual")

    def test_same_page_twice(self):
        self.p.pages = self.p.pages[:1] * 2
        self.run_export()
        doc = pymupdf.open(self.out)
        self.assertEqual(doc.page_count, 2)
        self.assertIn("A p1", doc[1].get_text())

    def test_content_streams_byte_identical(self):
        self.run_export()
        out, src = pymupdf.open(self.out), pymupdf.open(self.a)
        for i in range(3):
            self.assertEqual(content_bytes(out[i]), content_bytes(src[i]))

    def test_images_not_reencoded(self):
        self.run_export()
        out, src = pymupdf.open(self.out), pymupdf.open(self.a)
        xo, xs = out[0].get_images()[0][0], src[0].get_images()[0][0]
        self.assertEqual(out.xref_stream_raw(xo), src.xref_stream_raw(xs))

    def test_links_kept(self):
        self.run_export()
        links = pymupdf.open(self.out)[0].get_links()
        self.assertEqual(links[0]["uri"], "https://example.com/")

    def test_rotation_applied(self):
        r = make_pdf(self.tmp / "src" / "rot.pdf", pages=1, rotate=90)
        it = sources.probe(str(r))
        self.p.add_item(it, at=0)
        self.p.rotate_pages([0], 90)
        self.run_export()
        page = pymupdf.open(self.out)[0]
        self.assertEqual(page.rotation, 180)
        self.assertEqual(page.mediabox, pymupdf.open(r)[0].mediabox)

    def test_mixed_sizes_kept(self):
        letter = make_pdf(self.tmp / "src" / "letter.pdf", pages=1, size=pymupdf.paper_rect("letter"))
        land = make_pdf(self.tmp / "src" / "land.pdf", pages=1, size=pymupdf.paper_rect("a4-l"))
        self.p.add_item(sources.probe(str(letter)))
        self.p.add_item(sources.probe(str(land)))
        self.run_export()
        doc = pymupdf.open(self.out)
        self.assertEqual(doc[0].mediabox, pymupdf.paper_rect("a4"))
        self.assertEqual(doc[5].mediabox, pymupdf.paper_rect("letter"))
        self.assertEqual(doc[6].mediabox, pymupdf.paper_rect("a4-l"))

    def test_image_and_blank_pages(self):
        from tests.fixtures import make_png
        self.p.add_item(sources.probe(str(make_png(self.tmp / "src" / "pic.png"))))
        self.p.add_item(sources.blank_item((612, 792)))
        self.run_export()
        doc = pymupdf.open(self.out)
        self.assertEqual(doc.page_count, 7)
        self.assertEqual(len(doc[5].get_images()), 1)
        self.assertEqual(doc[6].rect, pymupdf.Rect(0, 0, 612, 792))

    def test_refuse_target_is_source(self):
        with self.assertRaises(SourceError) as cm:
            export.export(self.p, str(self.a).upper(), {}, check=False)
        self.assertIn("overwrite one of your source files", cm.exception.user_message)
        self.assertEqual(pymupdf.open(self.a).page_count, 3)

    def test_refuse_empty(self):
        self.p.pages = []
        with self.assertRaises(SourceError) as cm:
            self.run_export()
        self.assertEqual(cm.exception.user_message, "Add some pages first.")

    def test_blocked_on_pages_changed(self):
        make_pdf(self.a, pages=4, text="A")
        with self.assertRaises(ExportBlocked) as cm:
            self.run_export()
        self.assertEqual(cm.exception.statuses[0].state, "pages_changed")
        self.assertFalse(os.path.exists(self.out))
        self.assertFalse(os.path.exists(self.out + ".tmp"))

    def test_changed_same_pages_uses_new_version(self):
        make_pdf(self.a, pages=3, text="NewA")
        self.run_export()
        self.assertIn("NewA p1", pymupdf.open(self.out)[0].get_text())

    def test_failure_keeps_old_target(self):
        with open(self.out, "wb") as f:
            f.write(b"old manual")
        with mock.patch.object(pymupdf.Document, "save", side_effect=RuntimeError("disk full")):
            with self.assertRaises(RuntimeError):
                self.run_export()
        with open(self.out, "rb") as f:
            self.assertEqual(f.read(), b"old manual")
        self.assertFalse(os.path.exists(self.out + ".tmp"))

    def test_duplicate_form_names(self):
        f1 = make_pdf(self.tmp / "src" / "f1.pdf", pages=1, form_field="Name", text="One")
        f2 = make_pdf(self.tmp / "src" / "f2.pdf", pages=1, form_field="Name", text="Two")
        self.p.add_item(sources.probe(str(f1)))
        self.p.add_item(sources.probe(str(f2)))
        res = self.run_export()
        doc = pymupdf.open(self.out)
        names = [w.field_name for p in doc for w in (p.widgets() or [])]
        values = [w.field_value for p in doc for w in (p.widgets() or [])]
        self.assertEqual(sorted(values), ["One", "Two"])
        if len(set(names)) < 2:
            self.assertTrue(any("same name" in w for w in res.warnings))

    def test_encrypted_source_with_password(self):
        lp = make_pdf(self.tmp / "src" / "locked.pdf", pages=1, password="pw", text="Secret")
        self.p.add_item(sources.probe(str(lp), password="pw"))
        export.export(self.p, self.out, {str(lp): "pw"}, check=False)
        doc = pymupdf.open(self.out)
        self.assertFalse(doc.needs_pass)
        self.assertIn("Secret p1", doc[5].get_text())


if __name__ == "__main__":
    unittest.main()
