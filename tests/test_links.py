import unittest

import pymupdf

from pdfmrg import export, fidelity, sources
from pdfmrg.model import Project
from tests.fixtures import make_pdf, tempdir

LINK_RECTS = [pymupdf.Rect(72, 400 + 30 * k, 250, 420 + 30 * k) for k in range(3)]


def make_toc_pdf(path, rotate=0):
    """4 pages; page 1 has internal links to pages 2, 3 and 4 (a clickable contents page)."""
    make_pdf(path, pages=4, text="Toc", link=False, outline=False)
    d = pymupdf.open(path)
    for k in range(3):
        d[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": LINK_RECTS[k], "page": k + 1,
                          "to": pymupdf.Point(72, 72)})
    if rotate:
        for p in d:
            p.set_rotation(rotate)
    d.saveIncr()
    d.close()
    return path


def goto_links(doc, page_no):
    return [l for l in doc[page_no].get_links() if l["kind"] == pymupdf.LINK_GOTO]


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.p = Project(name="M")
        self.it = sources.probe(str(make_toc_pdf(self.tmp / "Lab.pdf")))
        self.p.add_item(self.it)
        self.out = str(self.tmp / "out.pdf")

    def export(self, check=False):
        return export.export(self.p, self.out, {}, check=check)

    def test_unbroken_run_keeps_all_links(self):
        self.export()
        with pymupdf.open(self.out) as d:
            self.assertEqual([l["page"] for l in goto_links(d, 0)], [1, 2, 3])

    def test_deleted_page_keeps_other_links_remapped(self):
        self.p.delete_pages([1])  # source page 2 gone: output is p1, p3, p4
        self.export()
        with pymupdf.open(self.out) as d:
            self.assertEqual(sorted(l["page"] for l in goto_links(d, 0)), [1, 2])

    def test_page_inserted_inside_item(self):
        other = sources.probe(str(make_pdf(self.tmp / "Rubric.pdf", pages=1, link=False)))
        self.p.add_item(other, at=2)  # p1 p2 RUBRIC p3 p4
        self.export()
        with pymupdf.open(self.out) as d:
            self.assertEqual(sorted(l["page"] for l in goto_links(d, 0)), [1, 3, 4])

    def test_moved_page(self):
        self.p.move_pages([3], 1)  # p1 p4 p2 p3
        self.export()
        with pymupdf.open(self.out) as d:
            self.assertEqual(sorted(l["page"] for l in goto_links(d, 0)), [1, 2, 3])
            targets = {round(l["from"].y0): l["page"] for l in goto_links(d, 0)}
            self.assertEqual(targets, {400: 2, 430: 3, 460: 1})

    def test_rotated_source_with_extra_rotation_keeps_link_area(self):
        it = sources.probe(str(make_toc_pdf(self.tmp / "Rot.pdf", rotate=90)))
        self.p = Project(name="M")
        self.p.add_item(it)
        self.p.delete_pages([2])
        self.p.rotate_pages([0], 90)
        self.export()
        with pymupdf.open(self.out) as d, pymupdf.open(it.path) as s:
            out_page = d[0]
            got = sorted((tuple(round(v) for v in (l["from"] * out_page.derotation_matrix)), l["page"])
                         for l in goto_links(d, 0))
            src_page = s[0]
            want_rects = [tuple(round(v) for v in (l["from"] * src_page.derotation_matrix))
                          for l in src_page.get_links() if l["page"] != 2]
            self.assertEqual(sorted(r for r, _ in got), sorted(want_rects))

    def test_uri_links_still_kept(self):
        u = sources.probe(str(make_pdf(self.tmp / "U.pdf", pages=2)))
        self.p.add_item(u)
        self.p.delete_pages([4])
        self.export()
        with pymupdf.open(self.out) as d:
            self.assertEqual(d[4].get_links()[0]["uri"], "https://example.com/")

    def test_fidelity_reports_lost_links(self):
        self.export()
        with pymupdf.open(self.out) as d:
            d[0].delete_link(goto_links(d, 0)[0])
            d.save(self.out + ".2.pdf")
        rep = fidelity.check(self.p, self.out + ".2.pdf", {}, {})
        self.assertEqual([(x.output_page, x.reason) for x in rep.diffs], [(0, "links")])

    def test_fidelity_ok_when_link_target_deleted(self):
        self.p.delete_pages([1])
        res = self.export(check=True)
        self.assertTrue(res.fidelity.ok, res.fidelity.diffs)


if __name__ == "__main__":
    unittest.main()
