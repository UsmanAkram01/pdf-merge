import os
import subprocess
import unittest

from pdfmrg import cleanup
from pdfmrg.paths import data_dir
from tests.fixtures import make_pdf, tempdir


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.d = data_dir()

    def write(self, rel, data=b"x"):
        p = self.d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def test_preview_pdfs_removed_everything_else_kept(self):
        gone = [self.write("preview/preview-1.pdf"), self.write("preview/preview-27.pdf")]
        kept = [self.write("preview/notes.txt"), self.write("preview/preview-x.pdf"),
                self.write("preview/my preview-2.pdf"), self.write("autosave.pdfmrg.json", b"{}"),
                self.write("backups/a.pdfmrg.json", b"{}"), self.write("thumbs/abc.png"),
                self.write("preview-3.pdf")]
        cleanup.remove_previews()
        for p in gone:
            self.assertFalse(p.exists(), p)
        for p in kept:
            self.assertTrue(p.exists(), p)
            self.assertEqual(p.read_bytes()[:1], b"x" if p.suffix != ".json" else b"{")

    def test_preview_folder_removed_when_empty(self):
        self.write("preview/preview-1.pdf")
        cleanup.remove_previews()
        self.assertFalse((self.d / "preview").exists())

    def test_no_preview_folder_is_fine(self):
        cleanup.remove_previews()

    def test_locked_preview_is_skipped_not_an_error(self):
        p = self.write("preview/preview-5.pdf")
        f = open(p, "rb")  # still being read
        try:
            cleanup.remove_previews()
        finally:
            f.close()

    def test_edge_profile_removed_only_that_folder(self):
        self.write("edge-profile/Default/Preferences")
        self.write("edge-profile/Local State")
        keep = [self.write("edge-profile-notes.txt"), self.write("webview/state"),
                self.write("autosave.pdfmrg.json", b"{}")]
        cleanup.remove_old_edge_profile()
        self.assertFalse((self.d / "edge-profile").exists())
        for p in keep:
            self.assertTrue(p.exists(), p)

    def test_edge_profile_junction_is_not_followed(self):
        outside = self.tmp / "outside"
        precious = make_pdf(outside / "Lab 1.pdf", pages=1)
        before = precious.read_bytes()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.d / "edge-profile"), str(outside)],
                       check=True, capture_output=True)
        cleanup.remove_old_edge_profile()
        self.assertEqual(precious.read_bytes(), before)
        self.assertTrue((self.d / "edge-profile").exists() or os.path.lexists(self.d / "edge-profile"))

    def test_nothing_outside_data_dir_even_if_data_dir_is_odd(self):
        (self.tmp / "edge-profile").mkdir()
        (self.tmp / "edge-profile" / "keep.txt").write_text("k")
        cleanup.remove_old_edge_profile()
        self.assertTrue((self.tmp / "edge-profile" / "keep.txt").exists())


class TidyOnExitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.d = data_dir()
        for rel in ("preview/preview-1.pdf", "edge-profile/Local State"):
            (self.d / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.d / rel).write_bytes(b"x")

    def test_close_removes_previews_and_old_edge_profile(self):
        from pdfmrg.__main__ import tidy_up
        tidy_up()
        self.assertFalse((self.d / "preview").exists())
        self.assertFalse((self.d / "edge-profile").exists())

    def test_tidy_up_never_raises(self):
        from unittest import mock
        from pdfmrg.__main__ import tidy_up
        with mock.patch.object(cleanup, "remove_previews", side_effect=OSError("boom")):
            tidy_up()
        self.assertFalse((self.d / "edge-profile").exists())  # a failed step doesn't skip the next one

if __name__ == "__main__":
    unittest.main()
