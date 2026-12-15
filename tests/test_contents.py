import base64
import unittest

import pymupdf

from pdfmrg import backend, export, projectfile
from pdfmrg.model import PageNumberSettings, Project
from tests.fixtures import make_pdf, tempdir


class ContentsPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.state = backend.AppState()
        self.bridge = backend.Bridge(self.state)
        self.l1 = str(make_pdf(self.tmp / "Lab 1.pdf", pages=3, text="L1"))
        self.l2 = str(make_pdf(self.tmp / "Lab 2.pdf", pages=2, text="L2"))
        self.title = str(make_pdf(self.tmp / "Title page.pdf", pages=1, text="Title"))

    def call(self, path, body=None):
        r = self.bridge.call(path, body)
        return r["status"], r["data"]

    def build(self):
        """Title page, contents, Lab 1 (3 p), Lab 2 (2 p) -> 7 pages."""
        self.call("/api/add", {"paths": [self.title, self.l1, self.l2]})
        st, res = self.call("/api/contents", {"at": 1})
        self.assertEqual(st, 200, res)

    def export(self):
        out = str(self.tmp / "Manual.pdf")
        st, res = self.call("/api/export", {"path": out})
        self.assertEqual(st, 200, res)
        return out, res

    def toc_item(self):
        return [it for it in self.state.project.items.values() if it.kind == "toc"]

    def test_add_contents_page_at_position(self):
        self.build()
        self.assertEqual(len(self.toc_item()), 1)
        it = self.toc_item()[0]
        self.assertEqual((it.page_count, it.bookmark_title, it.path), (1, "Contents", None))
        self.assertEqual(self.state.project.pages[1].item_id, it.id)
        self.assertEqual(len(self.state.project.pages), 7)

    def test_only_one_contents_page(self):
        self.build()
        st, res = self.call("/api/contents", {"at": 0})
        self.assertEqual(st, 409)
        self.assertIn("already has a contents page", res["error"])

    def test_deleted_contents_page_can_be_added_again_without_leftovers(self):
        self.build()
        self.call("/api/op", {"op": "delete_pages", "positions": [1]})
        self.assertEqual(self.call("/api/contents", {"at": 0})[0], 200)
        self.assertEqual(len(self.toc_item()), 1)  # the unused old one is gone
        self.call("/api/op", {"op": "undo"})
        self.assertEqual(len([r for r in self.state.project.pages if self.state.project.items[r.item_id].kind == "toc"]), 0)

    def test_exported_contents_lists_files_with_page_numbers_and_links(self):
        self.build()
        out, res = self.export()
        with pymupdf.open(out) as d:
            text = d[1].get_text()
            self.assertIn("Contents", text)
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            # entries in manual order with the physical page (numbering is off): Title 1, Lab 1 3, Lab 2 6
            self.assertLess(text.index("Title page"), text.index("Lab 1"))
            self.assertLess(text.index("Lab 1"), text.index("Lab 2"))
            # each title is followed by its dot leader line ending in the page number
            pairs = {lines[i]: lines[i + 1].split()[-1] for i in range(len(lines) - 1) if lines[i] in ("Title page", "Lab 1", "Lab 2")}
            self.assertEqual(pairs, {"Title page": "1", "Lab 1": "3", "Lab 2": "6"})
            self.assertNotIn("Contents\n2", text)  # the contents page doesn't list itself
            targets = sorted(l["page"] for l in d[1].get_links() if l["kind"] == pymupdf.LINK_GOTO)
            self.assertEqual(targets, [0, 2, 5])
            self.assertEqual([t[1] for t in d.get_toc() if t[0] == 1][:2], ["Title page", "Contents"])
        self.assertTrue(res["fidelity"]["ok"], res["fidelity"])

    def test_numbers_match_the_printed_page_numbers(self):
        self.build()
        self.call("/api/page-numbers", {"enabled": True, "skip_first": 2, "start": 1})
        out, _ = self.export()
        with pymupdf.open(out) as d:
            lines = [l.strip() for l in d[1].get_text().splitlines() if l.strip()]
            # Lab 1 is page 3 -> printed "1"; Lab 2 is page 6 -> printed "4"; Title page (unnumbered) gets no number
            i1, i2 = lines.index("Lab 1"), lines.index("Lab 2")
            self.assertEqual(lines[i1 + 1].split()[-1], "1")
            self.assertEqual(lines[i2 + 1].split()[-1], "4")
            it = lines.index("Title page")
            self.assertEqual(lines[it + 1], "Lab 1")  # unnumbered page: no number and no dot leader
            self.assertIn("Page 1 of", d[2].get_text())

    def test_files_with_bookmark_off_are_left_out(self):
        self.build()
        lab2 = next(i for i, it in self.state.project.items.items() if it.path == self.l2)
        self.call("/api/op", {"op": "set_bookmark", "item_id": lab2, "on": False})
        out, _ = self.export()
        with pymupdf.open(out) as d:
            self.assertNotIn("Lab 2", d[1].get_text())

    def test_renamed_title_is_the_heading(self):
        self.build()
        self.call("/api/op", {"op": "rename_bookmark", "item_id": self.toc_item()[0].id, "title": "Table of Contents"})
        out, _ = self.export()
        with pymupdf.open(out) as d:
            self.assertIn("Table of Contents", d[1].get_text())

    def test_many_files_still_one_page(self):
        paths = [str(make_pdf(self.tmp / f"Part {i:02d}.pdf", pages=1, text=f"P{i}", image=False, link=False,
                              outline=False)) for i in range(70)]
        self.call("/api/add", {"paths": paths})
        self.call("/api/contents", {"at": 0})
        out, res = self.export()
        self.assertEqual(res["page_count"], 71)
        with pymupdf.open(out) as d:
            text = d[0].get_text()
            self.assertIn("Part 00", text)
            self.assertIn("more", text)  # "... and N more (see the bookmarks)"
            for l in d[0].get_links():
                self.assertTrue(d[0].rect.contains(l["from"]))

    def test_unusual_characters_do_not_break_export(self):
        weird = str(make_pdf(self.tmp / "Lab 3 – Ünïcode ✓ لیب.pdf", pages=1))
        self.call("/api/add", {"paths": [weird]})
        self.call("/api/contents", {"at": 0})
        self.export()

    def test_thumbnail_shows_the_contents(self):
        self.build()
        it = self.toc_item()[0]
        st, d = self.call(f"/api/thumb?item={it.id}&index=0&rot=0&w=200")
        self.assertEqual(st, 200)
        pix = pymupdf.Pixmap(base64.b64decode(d["image"].split(",", 1)[1]))
        dark = sum(1 for i in range(0, len(pix.samples), pix.n) if pix.samples[i] < 128)
        self.assertGreater(dark, 50)  # not a blank page

    def test_saved_project_keeps_contents_page_and_sources_ok(self):
        self.build()
        pf = str(self.tmp / "m.pdfmrg.json")
        self.call("/api/project/save-as", {"path": pf})
        p = projectfile.load(pf)
        self.assertEqual([it.kind for it in p.items.values()].count("toc"), 1)
        self.assertTrue(all(s.state == "ok" for s in projectfile.check_sources(p, {})))
        self.assertEqual(self.call("/api/reload", {"item_id": self.toc_item()[0].id})[0], 200)

    def test_page_label_rules(self):
        p = Project()
        self.assertEqual(export.page_label(p, 0), "1")
        p.page_numbers = PageNumberSettings(enabled=True, skip_first=2, start=5)
        self.assertEqual([export.page_label(p, i) for i in range(4)], ["", "", "5", "6"])


class BookmarkPointTests(unittest.TestCase):
    """The lab's own headings: the bookmark goes to the heading itself, not just the top of its page."""

    def setUp(self):
        self.tmp = tempdir(self)

    def make(self, rot):
        d = pymupdf.open()
        for i in range(2):
            p = d.new_page()
            p.insert_text((72, 500), f"Heading {i}", fontsize=20)
            p.set_rotation(rot)
        d.set_toc([[1, "H0", 1], [1, "H1", 2]])
        for x in range(1, d.xref_length()):
            obj = d.xref_object(x)
            if "/Title (H1)" in obj:
                d.xref_set_key(x, "Dest", "[%d 0 R /XYZ 72 362 0]" % d[1].xref)
        path = str(self.tmp / f"src{rot}.pdf")
        d.save(path)
        d.close()
        return path

    def unrotated_target(self, path, title):
        with pymupdf.open(path) as d:
            t = [e for e in d.get_toc(simple=False) if e[1] == title][0]
            page = d[t[2] - 1]
            return t[3]["to"] * page.derotation_matrix

    def check(self, src_rot, extra):
        from pdfmrg.sources import probe
        src = self.make(src_rot)
        p = Project()
        p.add_item(probe(src))
        if extra:
            p.rotate_pages([1], extra)
        out = str(self.tmp / "out.pdf")
        export.export(p, out, {}, check=False)
        want = self.unrotated_target(src, "H1")
        got = self.unrotated_target(out, "H1")
        self.assertAlmostEqual(got.x, want.x, delta=1)
        self.assertAlmostEqual(got.y, want.y, delta=1)
        self.assertAlmostEqual(want.y, 480, delta=1)  # the heading's spot, not the page top

    def test_same_rotation(self):
        self.check(0, 0)

    def test_rotated_source(self):
        self.check(90, 0)

    def test_page_rotated_in_the_app(self):
        self.check(0, 90)

    def test_both_rotated(self):
        self.check(90, 90)


if __name__ == "__main__":
    unittest.main()
