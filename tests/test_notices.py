import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import make_notices


class UncoveredTests(unittest.TestCase):
    def test_a_bundled_package_without_a_notice_is_reported(self):
        self.assertEqual(make_notices.uncovered({"json", "pdfmrg", "pymupdf", "somelib"}), ["somelib"])
