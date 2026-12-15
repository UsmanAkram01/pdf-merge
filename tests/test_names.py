"""No made-up default names: a new project has no name and the save windows open with an empty file name."""
import os
import unittest
from unittest import mock

import pymupdf

from pdfmrg import dialogs
from pdfmrg.model import Project
from tests.fixtures import make_pdf
from tests import test_backend


class ModelNameTests(unittest.TestCase):
    def test_new_project_has_no_name(self):
        self.assertEqual(Project().name, "")

    def test_old_default_name_is_dropped_when_loading(self):
        old = Project().to_dict()
        old.pop("unnamed_default", None)
        old["name"] = "Lab Manual"
        self.assertEqual(Project.from_dict(old).name, "")

    def test_a_name_the_user_chose_is_kept(self):
        p = Project()
        p.name = "Lab Manual"
        self.assertEqual(Project.from_dict(p.to_dict()).name, "Lab Manual")


class SaveNameTests(unittest.TestCase):
    def setUp(self):
        test_backend.BackendTests.setUp(self)
        self.calls = []
        self.answer = None
        test = self

        class FakeWindow:
            def create_file_dialog(self, kind, directory="", allow_multiple=False, save_filename="", file_types=()):
                test.calls.append(save_filename)
                return (test.answer,) if test.answer else None
        dialogs.set_window(FakeWindow())
        self.addCleanup(dialogs.set_window, None)

    start = test_backend.BackendTests.start
    req = test_backend.BackendTests.req

    def add_page(self):
        src = str(make_pdf(self.tmp / "s.pdf", pages=1))
        self.assertEqual(self.req("POST", "/api/add", {"paths": [src]})[0], 200)

    def test_save_windows_open_with_an_empty_name(self):
        self.add_page()
        self.req("POST", "/api/export", {})
        self.req("POST", "/api/project/save-as", {})
        self.assertEqual(self.calls, ["", ""])

    def test_the_users_own_project_name_is_suggested(self):
        self.add_page()
        self.req("POST", "/api/op", {"op": "rename_project", "name": "Physics"})
        self.req("POST", "/api/export", {})
        self.assertEqual(self.calls, ["Physics.pdf"])

    def test_clearing_the_name_leaves_it_empty(self):
        self.req("POST", "/api/op", {"op": "rename_project", "name": "Physics"})
        st, _ = self.req("POST", "/api/op", {"op": "rename_project", "name": "  "})
        self.assertEqual((st, self.state.project.name), (200, ""))

    def test_typed_name_without_extension_never_replaces_a_file(self):
        self.add_page()
        for route, typed, existing in (("/api/export", "report", "report.pdf"),
                                       ("/api/project/save-as", "work", "work.pdfmrg.json"),
                                       ("/api/project/save-as", "work.json", "work.pdfmrg.json")):
            with self.subTest(typed=typed):
                keep = self.tmp / existing
                keep.write_bytes(b"mine")
                self.answer = str(self.tmp / typed)
                st, res = self.req("POST", route, {})
                self.assertEqual(st, 409)
                self.assertIn("already exists", res["error"])
                self.assertEqual(keep.read_bytes(), b"mine")

    def test_picking_the_existing_file_itself_replaces_it(self):
        self.add_page()   # Windows has already asked "Replace it?" for the full name
        (self.tmp / "report.pdf").write_bytes(b"old")
        self.answer = str(self.tmp / "report.pdf")
        self.assertEqual(self.req("POST", "/api/export", {})[0], 200)

    def test_unnamed_export_uses_the_file_name_as_title(self):
        self.add_page()
        self.answer = str(self.tmp / "report")
        st, res = self.req("POST", "/api/export", {})
        self.assertEqual(st, 200)
        with pymupdf.open(res["path"]) as d:
            self.assertEqual((os.path.basename(res["path"]), d.metadata["title"]), ("report.pdf", "report"))


if __name__ == "__main__":
    unittest.main()
