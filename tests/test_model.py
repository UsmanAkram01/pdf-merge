import unittest

from pdfmrg.model import Item, PageRef, PageNumberSettings, Project


def item(id_, pages, path=None):
    return Item(id=id_, kind="pdf", path=path or f"C:/x/{id_}.pdf", page_count=pages, size=1, mtime=1.0,
                sha256="0" * 64, bookmark_title=id_)


def refs(p):
    return [(r.item_id, r.index) for r in p.pages]


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.p = Project(name="Manual")

    def test_add_item_appends_pages_in_order(self):
        self.p.add_item(item("A", 3))
        self.p.add_item(item("B", 2))
        self.assertEqual(refs(self.p), [("A", 0), ("A", 1), ("A", 2), ("B", 0), ("B", 1)])

    def test_add_item_at_position(self):
        self.p.add_item(item("A", 3))
        self.p.add_item(item("B", 2), at=1)
        self.assertEqual(refs(self.p), [("A", 0), ("B", 0), ("B", 1), ("A", 1), ("A", 2)])

    def test_move_pages_multi(self):
        self.p.add_item(item("A", 3))
        self.p.add_item(item("B", 2))
        self.p.move_pages([0, 2], 5)
        self.assertEqual(refs(self.p), [("A", 1), ("B", 0), ("B", 1), ("A", 0), ("A", 2)])

    def test_move_pages_to_front(self):
        self.p.add_item(item("A", 3))
        self.p.move_pages([2], 0)
        self.assertEqual(refs(self.p), [("A", 2), ("A", 0), ("A", 1)])

    def test_move_item_block(self):
        self.p.add_item(item("A", 2))
        self.p.add_item(item("B", 2))
        self.p.move_pages([2], 1)  # A0 B0 A1 B1
        self.p.move_item("B", 0)
        self.assertEqual(refs(self.p), [("B", 0), ("B", 1), ("A", 0), ("A", 1)])

    def test_rotate_wraps(self):
        self.p.add_item(item("A", 1))
        self.p.rotate_pages([0], 270)
        self.p.rotate_pages([0], 180)
        self.assertEqual(self.p.pages[0].rotation, 90)
        with self.assertRaises(ValueError):
            self.p.rotate_pages([0], 45)

    def test_delete_and_undo_redo(self):
        self.p.add_item(item("A", 3))
        self.p.delete_pages([1])
        self.assertEqual(refs(self.p), [("A", 0), ("A", 2)])
        self.assertTrue(self.p.undo())
        self.assertEqual(refs(self.p), [("A", 0), ("A", 1), ("A", 2)])
        self.assertTrue(self.p.redo())
        self.assertEqual(refs(self.p), [("A", 0), ("A", 2)])
        self.p.undo()
        self.p.rotate_pages([0], 90)
        self.assertFalse(self.p.redo())

    def test_remove_item(self):
        self.p.add_item(item("A", 2))
        self.p.add_item(item("B", 1))
        self.p.remove_item("A")
        self.assertEqual(refs(self.p), [("B", 0)])
        self.assertNotIn("A", self.p.items)

    def test_same_item_twice_allowed(self):
        a1, a2 = Item.new("pdf", "C:/x/a.pdf", 2), Item.new("pdf", "C:/x/a.pdf", 2)
        self.assertNotEqual(a1.id, a2.id)
        self.p.add_item(a1)
        self.p.add_item(a2)
        self.assertEqual(len(self.p.pages), 4)

    def test_bookmark_rename_toggle(self):
        self.p.add_item(item("A", 1))
        self.p.rename_bookmark("A", "Lab 1: Intro")
        self.p.set_bookmark("A", False)
        self.assertEqual(self.p.items["A"].bookmark_title, "Lab 1: Intro")
        self.assertFalse(self.p.items["A"].bookmark_on)

    def test_reload_item_new_page_count_keeps_place_and_bookmark(self):
        self.p.add_item(item("T", 1))
        self.p.add_item(item("R", 2))
        self.p.add_item(item("L", 2))
        self.p.rename_bookmark("R", "Rubric (marks)")
        self.p.delete_pages([2])  # T R0 L0 L1
        fresh = item("R", 3)
        fresh.sha256 = "1" * 64
        self.p.reload_item("R", fresh)
        self.assertEqual(refs(self.p), [("T", 0), ("R", 0), ("R", 1), ("R", 2), ("L", 0), ("L", 1)])
        self.assertEqual(self.p.items["R"].page_count, 3)
        self.assertEqual(self.p.items["R"].bookmark_title, "Rubric (marks)")
        self.assertEqual(self.p.items["R"].sha256, "1" * 64)
        self.assertTrue(self.p.undo())
        self.assertEqual(self.p.items["R"].page_count, 2)
        self.assertEqual(refs(self.p), [("T", 0), ("R", 0), ("L", 0), ("L", 1)])

    def test_roundtrip_dict(self):
        self.p.add_item(item("A", 2))
        self.p.rotate_pages([1], 90)
        self.p.page_numbers = PageNumberSettings(enabled=True, position="bottom-right")
        d = self.p.to_dict()
        self.assertEqual(d["format"], 1)
        d["unknown_future_key"] = 5
        q = Project.from_dict(d)
        self.assertEqual(q.name, "Manual")
        self.assertEqual(q.items, self.p.items)
        self.assertEqual(q.pages, self.p.pages)
        self.assertEqual(q.page_numbers, self.p.page_numbers)

    def test_from_dict_missing_keys_defaults(self):
        q = Project.from_dict({"format": 1, "name": "X"})
        self.assertEqual(q.pages, [])
        self.assertEqual(q.page_numbers, PageNumberSettings())


if __name__ == "__main__":
    unittest.main()
