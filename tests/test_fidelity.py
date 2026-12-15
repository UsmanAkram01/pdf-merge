import os
import unittest

import pymupdf

from pdfmrg import export, fidelity, sources
from pdfmrg.model import Project, PageNumberSettings
from tests.fixtures import make_pdf, make_png, tempdir


class FidelityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.p = Project(name="M")
        self.a = sources.probe(str(make_pdf(self.tmp / "A.pdf", pages=3, text="A")))
        self.b = sources.probe(str(make_pdf(self.tmp / "B.pdf", pages=2, text="B", rotate=90)))
        self.p.add_item(self.a)
        self.p.add_item(self.b)
        self.out = str(self.tmp / "out.pdf")

    def test_clean_export_ok(self):
        self.p.move_pages([4], 0)
        self.p.rotate_pages([1, 4], 90)
        self.p.page_numbers = PageNumberSettings(enabled=True)
        res = export.export(self.p, self.out, {})
        self.assertTrue(res.fidelity.ok, res.fidelity.diffs)
        self.assertEqual(res.fidelity.checked, 5)
        self.assertEqual(res.fidelity.summary(), "All 5 pages match their sources.")

    def test_detects_altered_page(self):
        export.export(self.p, self.out, {}, check=False)
        doc = pymupdf.open(self.out)
        doc[1].draw_rect(pymupdf.Rect(100, 500, 300, 700), fill=(0, 0, 0))
        doc.save(self.out + ".2.pdf")
        doc.close()
        rep = fidelity.check(self.p, self.out + ".2.pdf", {}, {})
        self.assertFalse(rep.ok)
        self.assertEqual([(d.output_page, d.reason) for d in rep.diffs], [(1, "pixels")])
        self.assertEqual(rep.summary(), "1 of 5 pages differ from their sources: 2.")

    def test_detects_wrong_order(self):
        export.export(self.p, self.out, {}, check=False)
        doc = pymupdf.open(self.out)
        doc.move_page(0, 2)
        doc.save(self.out + ".2.pdf")
        doc.close()
        rep = fidelity.check(self.p, self.out + ".2.pdf", {}, {})
        self.assertEqual([d.output_page for d in rep.diffs], [0, 1])

    def test_detects_missing_page(self):
        export.export(self.p, self.out, {}, check=False)
        doc = pymupdf.open(self.out)
        doc.delete_page(4)
        doc.save(self.out + ".2.pdf")
        doc.close()
        rep = fidelity.check(self.p, self.out + ".2.pdf", {}, {})
        self.assertEqual(rep.diffs[0].reason, "missing")

    def test_detects_text_only_change(self):
        export.export(self.p, self.out, {}, check=False)
        doc = pymupdf.open(self.out)
        doc[0].insert_text((10, 10), "x", fontsize=0.5)  # invisible at 72 dpi, but new text
        doc.save(self.out + ".2.pdf")
        doc.close()
        rep = fidelity.check(self.p, self.out + ".2.pdf", {}, {})
        self.assertEqual([(d.output_page, d.reason) for d in rep.diffs], [(0, "text")])

    def test_image_and_blank_skipped(self):
        self.p.add_item(sources.probe(str(make_png(self.tmp / "p.png"))))
        self.p.add_item(sources.blank_item((595, 842)))
        res = export.export(self.p, self.out, {})
        self.assertEqual((res.fidelity.checked, res.fidelity.skipped), (5, 2))
        self.assertEqual(res.fidelity.summary(), "All 5 pages match their sources. (2 added pages not checked)")

    def _footer_pdf(self, name, centred):
        path = self.tmp / name
        make_pdf(path, pages=2, text="F")
        d = pymupdf.open(path)
        for i, pg in enumerate(d):
            h, w = pg.rect.height, pg.rect.width
            if centred:
                pg.insert_textbox(pymupdf.Rect(36, h - 52, w - 36, h - 36), f"Footer {i + 1}", fontsize=10,
                                  align=pymupdf.TEXT_ALIGN_CENTER)
            else:
                pg.insert_text((72, h - 40), f"Footer {i + 1}", fontsize=10)
        d.saveIncr()
        d.close()
        return sources.probe(str(path))

    def test_word_footer_in_stamp_strip_no_false_alarm(self):
        for centred in (False, True):
            self.p = Project(name="M")
            self.p.add_item(self._footer_pdf(f"foot{centred}.pdf", centred))
            self.p.page_numbers = PageNumberSettings(enabled=True, skip_first=0)
            res = export.export(self.p, self.out, {})
            self.assertTrue(res.fidelity.ok, (centred, res.fidelity.diffs))

    def test_stamp_rect_is_tight_around_text(self):
        self.p.page_numbers = PageNumberSettings(enabled=True, skip_first=0)
        res = export.export(self.p, self.out, {})
        r = res.stamp_rects[0]
        self.assertLess(r.width, 120)
        self.assertAlmostEqual((r.x0 + r.x1) / 2, pymupdf.paper_rect("a4").width / 2, delta=2)

    def test_one_skipped_page_singular(self):
        self.p.add_item(sources.blank_item((595, 842)))
        res = export.export(self.p, self.out, {})
        self.assertEqual(res.fidelity.summary(), "All 5 pages match their sources. (1 added page not checked)")

    def test_export_attaches_report_and_file_exists(self):
        res = export.export(self.p, self.out, {})
        self.assertTrue(res.fidelity.ok)
        self.assertTrue(os.path.exists(self.out))
        self.assertFalse(os.path.exists(self.out + ".tmp"))


if __name__ == "__main__":
    unittest.main()
