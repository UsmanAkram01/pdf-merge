import unittest

import pymupdf

from pdfmrg import export, sources
from pdfmrg.model import Project, PageNumberSettings
from tests.fixtures import make_pdf, tempdir


def stamp_words(page, marker="Page"):
    words = page.get_text("words")
    for i, w in enumerate(words):
        if w[4] == marker:
            return words[i:i + 4]
    return []


class PageNumberTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.p = Project(name="M")
        self.out = str(self.tmp / "out.pdf")

    def add(self, name, pages=1, rotate=0, **kw):
        it = sources.probe(str(make_pdf(self.tmp / f"{name}.pdf", pages=pages, text=name, rotate=rotate, **kw)))
        self.p.add_item(it)
        return it

    def build(self):
        return export.export(self.p, self.out, {}, check=False)

    def test_disabled_by_default_no_change(self):
        self.add("A", 2)
        self.build()
        with pymupdf.open(self.out) as d, pymupdf.open(self.tmp / "A.pdf") as s:
            for i in range(2):
                self.assertEqual(d[i].read_contents(), s[i].read_contents())
                self.assertNotIn("Page", d[i].get_text())

    def test_skip_first_and_text(self):
        self.add("A", 4)
        self.p.page_numbers = PageNumberSettings(enabled=True)
        res = self.build()
        with pymupdf.open(self.out) as d:
            self.assertNotIn("Page", d[0].get_text())
            self.assertIn("Page 1 of 3", d[1].get_text())
            self.assertIn("Page 3 of 3", d[3].get_text())
        self.assertEqual(sorted(res.stamp_rects), [1, 2, 3])

    def test_start_number_and_plain_format(self):
        self.add("A", 3)
        self.p.page_numbers = PageNumberSettings(enabled=True, fmt="{n}", skip_first=0, start=5)
        self.build()
        with pymupdf.open(self.out) as d:
            self.assertEqual(d[2].get_text("words")[-1][4], "7")

    def test_position_visible_bottom_on_rotated(self):
        for rot in (0, 90, 270):
            self.add(f"R{rot}", 1, rotate=rot)
        self.add("X", 1)
        self.p.rotate_pages([3], 90)
        self.p.page_numbers = PageNumberSettings(enabled=True, skip_first=0)
        self.build()
        with pymupdf.open(self.out) as d:
            for i in range(4):
                page = d[i]
                vis = page.rect
                ws = stamp_words(page)
                self.assertTrue(ws, f"no stamp on page {i}")
                box = pymupdf.Rect(ws[0][:4]) | pymupdf.Rect(ws[-1][:4])
                # words come back in unrotated coordinates; map to what the viewer sees
                box = box * page.rotation_matrix
                self.assertGreater(box.y0, 0.85 * vis.height, f"page {i} rot {page.rotation}")
                self.assertAlmostEqual((box.x0 + box.x1) / 2, vis.width / 2, delta=10)
                # text reads left-to-right for the viewer
                self.assertEqual(ws[0][4], "Page")

    def test_original_text_unchanged(self):
        self.add("A", 2)
        self.p.page_numbers = PageNumberSettings(enabled=True, skip_first=0)
        self.build()
        with pymupdf.open(self.out) as d, pymupdf.open(self.tmp / "A.pdf") as s:
            out_words = [w[4] for w in d[0].get_text("words") if w[4] not in ("Page", "1", "of", "2")]
            src_words = [w[4] for w in s[0].get_text("words")]
            self.assertEqual(out_words, src_words)

    def test_bottom_right_alignment(self):
        self.add("A", 1)
        self.p.page_numbers = PageNumberSettings(enabled=True, skip_first=0, position="bottom-right")
        self.build()
        with pymupdf.open(self.out) as d:
            ws = stamp_words(d[0])
            self.assertAlmostEqual(ws[-1][2], d[0].rect.width - 36, delta=4)

    def test_top_right(self):
        self.add("A", 1)
        self.p.page_numbers = PageNumberSettings(enabled=True, skip_first=0, position="top-right")
        self.build()
        with pymupdf.open(self.out) as d:
            self.assertLess(stamp_words(d[0])[0][1], 0.15 * d[0].rect.height)


if __name__ == "__main__":
    unittest.main()
