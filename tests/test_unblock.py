import os
import tempfile
import unittest
from pathlib import Path

from pdfmrg import unblock

MARK = "[ZoneTransfer]\nZoneId=3\n"


def mark(path: Path) -> None:
    with open(str(path) + ":Zone.Identifier", "w") as f:
        f.write(MARK)


def is_marked(path: Path) -> bool:
    return os.path.exists(str(path) + ":Zone.Identifier")


@unittest.skipUnless(os.name == "nt", "Zone.Identifier streams exist only on Windows (NTFS)")
class UnblockDllsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.app = self.tmp / "_internal"
        (self.app / "pythonnet" / "runtime").mkdir(parents=True)
        self.dll = self.app / "pythonnet" / "runtime" / "Python.Runtime.dll"
        self.dll.write_bytes(b"MZ")

    def test_removes_the_download_mark_from_dlls_in_the_app_folder(self):
        # Browser download + Windows "Extract All" marks every file; .NET then refuses to load
        # Python.Runtime.dll ("Failed to resolve Python.Runtime.Loader.Initialize").
        mark(self.dll)
        self.assertEqual(unblock.unblock_dlls(self.app), 1)
        self.assertFalse(is_marked(self.dll))
        self.assertEqual(self.dll.read_bytes(), b"MZ")  # the file itself is unchanged

    def test_leaves_other_files_and_files_outside_the_app_folder_alone(self):
        other = self.app / "notes.txt"
        other.write_text("x")
        outside = self.tmp / "user.dll"
        outside.write_bytes(b"MZ")
        mark(other)
        mark(outside)
        unblock.unblock_dlls(self.app)
        self.assertTrue(is_marked(other))
        self.assertTrue(is_marked(outside))

    def test_unmarked_files_and_missing_folder_never_raise(self):
        self.assertEqual(unblock.unblock_dlls(self.app), 0)
        self.assertEqual(unblock.unblock_dlls(self.tmp / "missing"), 0)



class StartupMessageTests(unittest.TestCase):
    def test_blocked_or_missing_runtime_gets_a_fix_it_hint(self):
        from pdfmrg.__main__ import startup_message
        e = RuntimeError(r"Failed to resolve Python.Runtime.Loader.Initialize from C:\x\Python.Runtime.dll")
        text = startup_message(e, "C:/log.txt")
        self.assertIn("antivirus", text)
        self.assertIn("extract", text.lower())
        self.assertIn("C:/log.txt", text)

    def test_other_errors_keep_the_plain_message(self):
        from pdfmrg.__main__ import startup_message
        text = startup_message(RuntimeError("boom"), "C:/log.txt")
        self.assertIn("boom", text)
        self.assertNotIn("antivirus", text)


if __name__ == "__main__":
    unittest.main()
