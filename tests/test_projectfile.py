import os
import unittest
from pathlib import Path

from pdfmrg import projectfile, sources
from pdfmrg.model import Project
from pdfmrg.sources import SourceError
from tests.fixtures import make_pdf, tempdir


class ProjectFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.src = make_pdf(self.tmp / "Lab 1.pdf", pages=3)
        self.p = Project(name="Manual")
        self.item = sources.probe(str(self.src))
        self.p.add_item(self.item)

    def test_save_load_roundtrip_unicode_path(self):
        path = self.tmp / "with space" / "پروجیکٹ.pdfmrg.json"
        path.parent.mkdir()
        projectfile.save(self.p, str(path))
        q = projectfile.load(str(path))
        self.assertEqual(q.items, self.p.items)
        self.assertEqual(q.pages, self.p.pages)
        self.assertFalse(os.path.exists(str(path) + ".tmp"))

    def test_save_keeps_bak(self):
        path = str(self.tmp / "m.pdfmrg.json")
        projectfile.save(self.p, path)
        first = Path(path).read_text(encoding="utf-8")
        self.p.name = "Changed"
        projectfile.save(self.p, path)
        self.assertEqual(Path(path + ".bak").read_text(encoding="utf-8"), first)
        self.assertEqual(projectfile.load(path).name, "Changed")

    def test_damaged_project_copied_aside_not_moved(self):
        path = self.tmp / "bad.pdfmrg.json"
        path.write_bytes(b"{not json")
        with self.assertRaises(SourceError) as cm:
            projectfile.load(str(path))
        self.assertIn("damaged", cm.exception.user_message)
        self.assertEqual(path.read_bytes(), b"{not json")
        kept = [f for f in os.listdir(self.tmp) if f.startswith("bad.pdfmrg.json.unreadable-")]
        self.assertEqual(len(kept), 1)
        self.assertEqual((self.tmp / kept[0]).read_bytes(), b"{not json")

    def test_opening_a_pdf_as_project_leaves_it_alone(self):
        before = self.src.read_bytes()
        with self.assertRaises(SourceError) as cm:
            projectfile.load(str(self.src))
        self.assertEqual(cm.exception.user_message, "This isn't a PDF Merge project.")
        self.assertEqual(self.src.read_bytes(), before)
        self.assertEqual(sorted(set(os.listdir(self.tmp)) - {"data"}), ["Lab 1.pdf"])

    def test_other_json_not_a_project(self):
        path = self.tmp / "settings.json"
        path.write_text('{"x": 1}', encoding="utf-8")
        with self.assertRaises(SourceError) as cm:
            projectfile.load(str(path))
        self.assertEqual(cm.exception.user_message, "This isn't a PDF Merge project.")
        self.assertFalse([f for f in os.listdir(self.tmp) if "unreadable" in f])

    def test_newer_format_not_called_damaged(self):
        path = self.tmp / "new.pdfmrg.json"
        path.write_text('{"format": 2, "name": "X"}', encoding="utf-8")
        with self.assertRaises(SourceError) as cm:
            projectfile.load(str(path))
        self.assertIn("newer version", cm.exception.user_message)
        self.assertFalse([f for f in os.listdir(self.tmp) if "unreadable" in f])

    def test_crash_during_save_keeps_project_file(self):
        path = str(self.tmp / "m.pdfmrg.json")
        projectfile.save(self.p, path)
        before = Path(path).read_text(encoding="utf-8")
        real = os.replace

        def failing(a, b):
            if str(a).endswith(".tmp"):
                raise OSError("power cut")
            return real(a, b)
        self.p.name = "Changed"
        from unittest import mock
        with mock.patch.object(projectfile.os, "replace", side_effect=failing):
            with self.assertRaises(OSError):
                projectfile.save(self.p, path)
        self.assertEqual(Path(path).read_text(encoding="utf-8"), before)

    def test_check_ok_after_touch(self):
        os.utime(self.src, (1, 1))
        st = projectfile.check_sources(self.p, {})
        self.assertEqual([s.state for s in st], ["ok"])

    def test_check_changed_same_pages(self):
        old_sha = self.item.sha256
        make_pdf(self.src, pages=3, text="Edited")
        st = projectfile.check_sources(self.p, {})
        self.assertEqual(st[0].state, "changed")
        self.assertNotEqual(self.p.items[self.item.id].sha256, old_sha)

    def test_check_pages_changed(self):
        old_sha = self.item.sha256
        make_pdf(self.src, pages=4)
        st = projectfile.check_sources(self.p, {})
        self.assertEqual((st[0].state, st[0].old_pages, st[0].new_pages), ("pages_changed", 3, 4))
        self.assertEqual(self.p.items[self.item.id].sha256, old_sha)

    def test_check_missing(self):
        os.remove(self.src)
        st = projectfile.check_sources(self.p, {})
        self.assertEqual(st[0].state, "missing")

    def test_relocate(self):
        moved = self.tmp / "moved" / "Lab 1.pdf"
        moved.parent.mkdir()
        os.replace(self.src, moved)
        st = projectfile.relocate(self.p, self.item.id, str(moved), {})
        self.assertEqual(st.state, "ok")
        self.assertEqual(self.p.items[self.item.id].path, str(moved))
        self.assertEqual(projectfile.check_sources(self.p, {})[0].state, "ok")

    def test_relocate_wrong_page_count_refused(self):
        other = make_pdf(self.tmp / "other.pdf", pages=5)
        st = projectfile.relocate(self.p, self.item.id, str(other), {})
        self.assertEqual(st.state, "pages_changed")
        self.assertEqual(self.p.items[self.item.id].path, str(self.src))

    def test_changed_locked_pdf_reports_locked(self):
        lp = make_pdf(self.tmp / "locked.pdf", password="pw")
        it = sources.probe(str(lp), password="pw")
        self.p.add_item(it)
        make_pdf(lp, password="pw", text="Edited")
        st = projectfile.check_sources(self.p, {})[1]
        self.assertEqual(st.state, "locked")
        self.assertEqual(projectfile.check_sources(self.p, {str(lp): "pw"})[1].state, "changed")

    def test_blank_items_always_ok(self):
        self.p.add_item(sources.blank_item((595, 842)))
        self.assertEqual(len(projectfile.check_sources(self.p, {})), 2)


if __name__ == "__main__":
    unittest.main()
