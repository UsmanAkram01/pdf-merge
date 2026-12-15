import os
import unittest

import pymupdf

from pdfmrg import dialogs
from tests.fixtures import make_pdf
from tests import test_backend as _ts


class PreviewTests(unittest.TestCase):
    # reuse the backend test helpers (temp data dir, two fixture PDFs, calls through the bridge)
    setUp = _ts.BackendTests.setUp
    start = _ts.BackendTests.start
    req = _ts.BackendTests.req

    def test_preview_builds_final_manual_in_data_dir(self):
        self.req("POST", "/api/add", {"paths": [self.a, self.b]})
        self.req("POST", "/api/page-numbers", {"enabled": True, "skip_first": 0})
        self.req("POST", "/api/op", {"op": "rotate_pages", "positions": [2], "delta": 90})
        st, res = self.req("POST", "/api/preview", {})
        self.assertEqual(st, 200, res)
        self.assertEqual(res["page_count"], 3)
        path = self.state.preview_path
        self.assertTrue(path.startswith(os.environ["PDFMRG_DATA_DIR"]))
        with pymupdf.open(path) as d:
            self.assertIn("Page 1 of 3", d[0].get_text())
            self.assertEqual(d[2].rotation, 90)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["Lab 1.pdf", "Lab 2.pdf", "data"])

    def test_preview_page_png(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        _, res = self.req("POST", "/api/preview", {})
        st, body = self.req("GET", f"/api/preview-page?n=1&w=300&v={res['version']}")
        self.assertEqual(st, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))
        self.assertAlmostEqual(pymupdf.Pixmap(body).width, 300, delta=1)
        self.assertEqual(self.req("GET", f"/api/preview-page?n=5&v={res['version']}")[0], 404)

    def test_rebuild_removes_old_preview_files(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        _, r1 = self.req("POST", "/api/preview", {})
        _, r2 = self.req("POST", "/api/preview", {})
        self.assertNotEqual(r1["version"], r2["version"])
        files = os.listdir(os.path.dirname(self.state.preview_path))
        self.assertEqual(len([f for f in files if f.endswith(".pdf")]), 1)

    def test_preview_blocked_when_source_changed(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        make_pdf(self.a, pages=5)
        st, res = self.req("POST", "/api/preview", {})
        self.assertEqual(st, 409)
        self.assertEqual(res["statuses"][0]["state"], "pages_changed")

    def test_preview_empty_project(self):
        st, res = self.req("POST", "/api/preview", {})
        self.assertEqual((st, res.get("page_count")), (200, 0))

    def test_dialogs_use_window_when_set(self):
        calls = []

        class FakeWindow:
            def create_file_dialog(self, kind, directory="", allow_multiple=False, save_filename="", file_types=()):
                calls.append((int(kind), allow_multiple, save_filename))
                return ("C:\\x\\a.pdf", "C:\\x\\b.pdf") if int(kind) == 10 else "C:\\x\\Manual.pdf"
        dialogs.set_window(FakeWindow())
        self.addCleanup(dialogs.set_window, None)
        self.assertEqual(dialogs.open_files(), ["C:\\x\\a.pdf", "C:\\x\\b.pdf"])
        self.assertEqual(dialogs.save_file("Manual", "pdf"), "C:\\x\\Manual.pdf")
        self.assertEqual(calls[0][:2], (10, True))
        self.assertEqual(calls[1][0], 30)


    def test_no_child_python_dialogs_inside_the_exe(self):
        # In the built exe sys.executable is PDF Merge itself: the tkinter fallback would start a second copy.
        from unittest import mock
        with mock.patch.object(dialogs.sys, "frozen", True, create=True), \
             mock.patch.object(dialogs.subprocess, "run") as run:
            self.assertEqual(dialogs.open_files(), [])
            self.assertIsNone(dialogs.open_project())
            self.assertIsNone(dialogs.save_file("Manual", "pdf"))
        run.assert_not_called()

if __name__ == "__main__":
    unittest.main()
