"""After export: prove every copied page looks and reads like its source.

The source page is rendered straight from the original file (extra rotation applied with a render
matrix), independently of the insert_pdf copy, so a copying bug can't hide itself.
"""
from dataclasses import dataclass, field
from typing import Literal

import pymupdf

from .model import Project
from .sources import open_pdf

DPI = 72
CHANNEL_TOLERANCE = 32
MAX_BAD_FRACTION = 0.0005
MASK_PAD = 2.0


@dataclass
class PageDiff:
    output_page: int
    reason: Literal["pixels", "text", "links", "missing"]
    detail: str


@dataclass
class FidelityReport:
    checked: int = 0
    skipped: int = 0
    diffs: list[PageDiff] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.diffs

    def summary(self) -> str:
        if self.ok:
            s = f"All {self.checked} pages match their sources."
        elif any(d.reason == "missing" for d in self.diffs):
            s = "The exported file doesn't have the expected pages."
        else:
            pages = sorted({d.output_page + 1 for d in self.diffs})
            s = (f"{len(pages)} of {self.checked} pages differ from their sources: "
                 f"{', '.join(map(str, pages))}.")
        if self.skipped:
            s += f" ({self.skipped} added page{'s' if self.skipped != 1 else ''} not checked)"
        return s

    def to_dict(self) -> dict:
        return {"ok": self.ok, "summary": self.summary(), "checked": self.checked, "skipped": self.skipped,
                "diffs": [d.__dict__ for d in self.diffs]}


def _mask(pix: pymupdf.Pixmap, rect: pymupdf.Rect | None):
    if rect is not None:
        r = pymupdf.Rect(rect)
        r.x0 -= MASK_PAD; r.y0 -= MASK_PAD; r.x1 += MASK_PAD; r.y1 += MASK_PAD
        pix.set_rect((r * (DPI / 72)).irect & pix.irect, (255, 255, 255))


def _pixels_differ(a: pymupdf.Pixmap, b: pymupdf.Pixmap) -> str | None:
    if (a.width, a.height) != (b.width, b.height):
        return f"size {a.width}x{a.height} vs {b.width}x{b.height}"
    sa, sb = a.samples, b.samples
    if sa == sb:
        return None
    bad = 0
    n = a.n
    for i in range(0, len(sa), n):
        for c in range(n):
            if abs(sa[i + c] - sb[i + c]) > CHANNEL_TOLERANCE:
                bad += 1
                break
    if bad > MAX_BAD_FRACTION * a.width * a.height:
        return f"{bad} pixels differ"
    return None


def _words(page: pymupdf.Page, exclude_unrotated: pymupdf.Rect | None) -> list[str]:
    """Words in reading order, minus those touching the stamp area (word boxes are unrotated)."""
    words = page.get_text("words")
    if exclude_unrotated is None:
        return [w[4] for w in words]
    return [w[4] for w in words if not pymupdf.Rect(w[:4]).intersects(exclude_unrotated)]


def check(project: Project, output, passwords, stamp_rects) -> FidelityReport:
    rep = FidelityReport()
    out = output if isinstance(output, pymupdf.Document) else pymupdf.open(output)
    srcs: dict[str, pymupdf.Document] = {}
    from .export import first_positions, internal_links
    where = first_positions(project)
    try:
        if out.page_count != len(project.pages):
            rep.diffs.append(PageDiff(0, "missing", f"{out.page_count} pages, expected {len(project.pages)}"))
            return rep
        for i, ref in enumerate(project.pages):
            item = project.items[ref.item_id]
            if item.kind != "pdf":
                rep.skipped += 1
                continue
            rep.checked += 1
            if ref.item_id not in srcs:
                srcs[ref.item_id] = open_pdf(item, passwords)
            src_page = srcs[ref.item_id][ref.index]
            out_page = out[i]
            stamp = stamp_rects.get(i)
            a = src_page.get_pixmap(matrix=pymupdf.Matrix(DPI / 72, DPI / 72).prerotate(ref.rotation),
                                    alpha=False)
            b = out_page.get_pixmap(dpi=DPI, alpha=False)
            a.set_origin(0, 0)
            b.set_origin(0, 0)
            _mask(a, stamp)
            _mask(b, stamp)
            why = _pixels_differ(a, b)
            if why:
                rep.diffs.append(PageDiff(i, "pixels", why))
                continue
            # source and output share the page box, so one unrotated area excludes the same spot on both
            ex = (pymupdf.Rect(stamp) * out_page.derotation_matrix).normalize() if stamp is not None else None
            if _words(src_page, ex) != _words(out_page, ex):
                rep.diffs.append(PageDiff(i, "text", "text differs"))
                continue
            want = sorted(where[(ref.item_id, l["page"])] for l in internal_links(src_page)
                          if (ref.item_id, l["page"]) in where)
            got = sorted(l["page"] for l in internal_links(out_page))
            if want != got:
                rep.diffs.append(PageDiff(i, "links", f"{len(got)} of {len(want)} page links"))
        return rep
    finally:
        for d in srcs.values():
            d.close()
        if out is not output:
            out.close()
