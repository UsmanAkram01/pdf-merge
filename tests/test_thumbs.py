import unittest
from unittest import mock

import pymupdf

from pdfmrg import sources, thumbs
from tests.fixtures import make_pdf, tempdir

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class ThumbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.item = sources.probe(str(make_pdf(self.tmp / "A.pdf", pages=2)))

    def test_png_bytes_and_width(self):
        data = thumbs.thumbnail(self.item, 0, 0, {})
        self.assertTrue(data.startswith(PNG_MAGIC))
        self.assertAlmostEqual(pymupdf.Pixmap(data).width, 180, delta=1)

    def test_cached_second_call(self):
        first = thumbs.thumbnail(self.item, 1, 0, {})
        with mock.patch.object(thumbs, "open_pdf", side_effect=AssertionError("source opened")):
            self.assertEqual(thumbs.thumbnail(self.item, 1, 0, {}), first)

    def test_rotation_swaps_aspect(self):
        pix = pymupdf.Pixmap(thumbs.thumbnail(self.item, 0, 90, {}))
        self.assertGreater(pix.width, pix.height)

    def test_source_rotation_respected(self):
        it = sources.probe(str(make_pdf(self.tmp / "R.pdf", pages=1, rotate=90)))
        pix = pymupdf.Pixmap(thumbs.thumbnail(it, 0, 0, {}))
        self.assertGreater(pix.width, pix.height)

    def test_preview_bigger(self):
        self.assertAlmostEqual(pymupdf.Pixmap(thumbs.preview(self.item, 0, 0, {})).width, 900, delta=1)

    def test_blank_has_no_path(self):
        data = thumbs.thumbnail(sources.blank_item((595, 842)), 0, 0, {})
        self.assertTrue(data.startswith(PNG_MAGIC))

    def test_prune_keeps_newest(self):
        d = thumbs.cache_dir()
        for i in range(5):
            (d / f"x{i}.png").write_bytes(b"x")
        thumbs.prune(keep=2)
        self.assertEqual(len(list(d.glob("*.png"))), 2)


if __name__ == "__main__":
    unittest.main()
