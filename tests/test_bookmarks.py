import unittest

import pymupdf

from pdfmrg import export, sources
from pdfmrg.model import Project
from tests.fixtures import make_pdf, make_png, tempdir


class BookmarkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.p = Project(name="Manual")
        self.title = self.add("Title", 1)
        self.lab1 = self.add("Lab1", 3)
        self.lab2 = self.add("Lab2", 2)
        self.out = str(self.tmp / "out.pdf")

    def add(self, name, pages, at=None):
        it = sources.probe(str(make_pdf(self.tmp / f"{name}.pdf", pages=pages, text=name)))
        self.p.add_item(it, at=at)
        return it

    def toc(self):
        export.export(self.p, self.out, {}, check=False)
        with pymupdf.open(self.out) as d:
            return d.get_toc()

    def test_one_entry_per_item(self):
        self.assertEqual(self.toc(), [
            [1, "Title", 1], [2, "Title p1", 1],
            [1, "Lab1", 2], [2, "Lab1 p1", 2], [2, "Lab1 p2", 3], [2, "Lab1 p3", 4],
            [1, "Lab2", 5], [2, "Lab2 p1", 5], [2, "Lab2 p2", 6]])

    def test_nested_targets_remapped(self):
        # Lab1 pages are output positions 1,2,3 -> reorder to [p2, p0, p1]
        self.p.move_pages([3], 1)
        toc = self.toc()
        self.assertIn([1, "Lab1", 2], toc)
        self.assertIn([2, "Lab1 p1", 3], toc)
        self.assertIn([2, "Lab1 p3", 2], toc)

    def test_deleted_page_entry_dropped(self):
        self.p.delete_pages([2])  # Lab1 p2
        toc = self.toc()
        self.assertNotIn("Lab1 p2", [e[1] for e in toc])
        self.assertIn([2, "Lab1 p3", 3], toc)

    def test_bookmark_off_and_renamed(self):
        self.p.set_bookmark(self.title.id, False)
        self.p.rename_bookmark(self.lab1.id, "Lab 1: Ohm's law")
        toc = self.toc()
        self.assertNotIn("Title", [e[1] for e in toc])
        self.assertNotIn("Title p1", [e[1] for e in toc])
        self.assertEqual(toc[0], [1, "Lab 1: Ohm's law", 2])

    def test_same_file_twice_two_bookmarks(self):
        again = sources.probe(self.lab1.path)
        again.bookmark_title = "Lab1 again"
        self.p.add_item(again)
        toc = self.toc()
        self.assertIn([1, "Lab1", 2], toc)
        self.assertIn([1, "Lab1 again", 7], toc)
        self.assertIn([2, "Lab1 p1", 7], toc)

    def test_dropped_parent_children_move_up(self):
        src = self.tmp / "nested.pdf"
        make_pdf(src, pages=3, text="N", outline=False)
        d = pymupdf.open(src)
        d.set_toc([[1, "Part", 1], [2, "Sub A", 2], [2, "Sub B", 3]])
        d.saveIncr()
        d.close()
        it = sources.probe(str(src))
        self.p = Project(name="M")
        self.p.add_item(it)
        self.p.delete_pages([0])
        self.assertEqual(self.toc(), [[1, "nested", 1], [2, "Sub A", 1], [2, "Sub B", 2]])

    def test_blank_and_image_entries(self):
        self.p.add_item(sources.blank_item((595, 842)))
        img = sources.probe(str(make_png(self.tmp / "Photo.png")))
        self.p.add_item(img)
        toc = self.toc()
        self.assertNotIn("Blank page", [e[1] for e in toc])
        self.assertEqual(toc[-1], [1, "Photo", 8])

    def test_item_order_follows_first_page(self):
        self.p.move_item(self.lab2.id, 0)
        self.assertEqual([e[1] for e in self.toc() if e[0] == 1], ["Lab2", "Title", "Lab1"])


if __name__ == "__main__":
    unittest.main()
