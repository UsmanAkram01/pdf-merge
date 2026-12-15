"""Build the merged manual. Source pages are copied object-for-object (insert_pdf), never redrawn."""
import os
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .model import Project
from .projectfile import SourceStatus, check_sources
from .sources import SourceError, open_pdf, has_form

SAVE_OPTIONS = dict(garbage=3, deflate=False, clean=False, deflate_images=False, deflate_fonts=False)
BLOCKING = ("missing", "pages_changed", "locked")


class ExportBlocked(SourceError):
    def __init__(self, statuses: list[SourceStatus], project: Project):
        names = ", ".join(project.items[s.item_id].bookmark_title for s in statuses)
        super().__init__(f"Some files need attention before export: {names}.")
        self.statuses = statuses


@dataclass
class ExportResult:
    path: str
    page_count: int
    warnings: list[str] = field(default_factory=list)
    stamp_rects: dict = field(default_factory=dict)
    fidelity: object = None


def _norm(p: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(p)))


def _runs(pages):
    """Group consecutive refs of the same item with consecutive indices: (item_id, first, last, [refs])."""
    runs = []
    for ref in pages:
        if runs and runs[-1][0] == ref.item_id and runs[-1][2] + 1 == ref.index:
            runs[-1][2] = ref.index
            runs[-1][3].append(ref)
        else:
            runs.append([ref.item_id, ref.index, ref.index, [ref]])
    return runs


def first_positions(project: Project) -> dict[tuple[str, int], int]:
    """(item id, source page index) -> first output position (0-based) where that page appears."""
    where: dict[tuple[str, int], int] = {}
    for pos, ref in enumerate(project.pages):
        where.setdefault((ref.item_id, ref.index), pos)
    return where


def internal_links(page: pymupdf.Page) -> list[dict]:
    """Links that jump to another page of the same document."""
    return [l for l in page.get_links()
            if l["kind"] in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED) and l.get("page", -1) >= 0
            and not l.get("file")]


def rebuild_internal_links(project: Project, out: pymupdf.Document, srcs: dict) -> None:
    """insert_pdf only keeps a jump link when its target is copied in the same call. Rebuild every
    internal link from its source page, pointing at the target's first output position; links to
    pages left out of the manual are dropped."""
    where = first_positions(project)
    for pos, ref in enumerate(project.pages):
        if project.items[ref.item_id].kind != "pdf":
            continue
        src_page = srcs[ref.item_id][ref.index]
        for l in internal_links(out[pos]):
            out[pos].delete_link(l)
        for l in internal_links(src_page):
            target = where.get((ref.item_id, l["page"]))
            if target is None:
                continue
            page = out[pos]
            # get_links gives visible coordinates; insert_link takes unrotated ones (same page box as the source)
            rect = l["from"] * src_page.derotation_matrix
            new = {"kind": pymupdf.LINK_GOTO, "from": rect, "page": target}
            if l.get("to") is not None:
                new["to"] = l["to"]
            if l.get("zoom"):
                new["zoom"] = l["zoom"]
            page.insert_link(new)


def build_document(project: Project, passwords) -> tuple[pymupdf.Document, dict, list[str]]:
    """Return (merged doc, open source docs by item id, warnings)."""
    srcs: dict[str, pymupdf.Document] = {}
    out = pymupdf.open()
    try:
        for item_id, first, last, refs in _runs(project.pages):
            if item_id not in srcs:
                it = project.items[item_id]
                srcs[item_id] = contents_doc(project, it) if it.kind == "toc" else open_pdf(it, passwords)
            src = srcs[item_id]
            start = out.page_count
            out.insert_pdf(src, from_page=first, to_page=last, links=True, annots=True, widgets=True)
            for k, ref in enumerate(refs):
                src_rot = src[ref.index].rotation
                out[start + k].set_rotation((src_rot + ref.rotation) % 360)
        rebuild_internal_links(project, out, srcs)
    except BaseException:
        out.close()
        for d in srcs.values():
            d.close()
        raise
    warnings = _form_warnings(project, srcs, out)
    return out, srcs, warnings


def _form_warnings(project, srcs, out) -> list[str]:
    seen: dict[str, str] = {}
    clashes = []
    for item_id, doc in srcs.items():
        for name in has_form(doc):
            title = project.items[item_id].bookmark_title
            if name in seen and seen[name] != title:
                clashes.append((name, seen[name], title))
            seen.setdefault(name, title)
    if not clashes:
        return []
    out_names = [w.field_name for p in out for w in (p.widgets() or [])]
    if len(out_names) == len(set(out_names)):
        return []  # PyMuPDF renamed the duplicates: the fields stay independent
    return [f"Form fields with the same name in {a} and {b}: they may show the same value." for _, a, b in clashes]


def export(project: Project, target: str, passwords: dict[str, str], check: bool = True) -> ExportResult:
    if not project.pages:
        raise SourceError("Add some pages first.")
    t = _norm(target)
    if any(it.path and _norm(it.path) == t for it in project.items.values()):
        raise SourceError("Choose a different file name: this would overwrite one of your source files.")
    blocked = [s for s in check_sources(project, passwords) if s.state in BLOCKING
               and any(r.item_id == s.item_id for r in project.pages)]
    if blocked:
        raise ExportBlocked(blocked, project)

    doc, srcs, warnings = build_document(project, passwords)
    tmp = target + ".tmp"
    result = ExportResult(path=target, page_count=doc.page_count, warnings=warnings)
    try:
        _finish(project, doc, srcs, result)
        doc.set_metadata({**doc.metadata, "title": project.name or Path(target).stem, "producer": "ToolDeck PDF Merge"})
        doc.save(tmp, **SAVE_OPTIONS)
        doc.close()
        if check:
            from .fidelity import check as fidelity_check
            result.fidelity = fidelity_check(project, tmp, passwords, result.stamp_rects)
        os.replace(tmp, target)
    except BaseException:
        if not doc.is_closed:
            doc.close()
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    finally:
        for d in srcs.values():
            d.close()
    return result


def _heading_dest(entry, src: pymupdf.Document, out: pymupdf.Document | None, target: int):
    """The exact spot of a source heading on its output page, or None (= top of the page).
    get_toc/set_toc use the page's VISIBLE orientation, and the user may have rotated the page in the app:
    go through unrotated coordinates (the page box is the same in source and output)."""
    dest = entry[3] if len(entry) > 3 and isinstance(entry[3], dict) else {}
    to = dest.get("to")
    if out is None or dest.get("kind") != pymupdf.LINK_GOTO or to is None or (to.x == 0 and to.y == 0):
        return None
    src_page = src[entry[2] - 1]
    pt = pymupdf.Point(to) * src_page.derotation_matrix * out[target].rotation_matrix
    return {"kind": pymupdf.LINK_GOTO, "page": target, "to": pt, "zoom": dest.get("zoom") or 0}


def build_toc(project: Project, sources: dict[str, pymupdf.Document], out: pymupdf.Document | None = None) -> list[list]:
    """Outline in set_toc format: one level-1 entry per item, its source outline nested and remapped
    (pointing at the heading itself when the source says where it is)."""
    first_pos: dict[str, int] = {}
    for pos, ref in enumerate(project.pages):
        first_pos.setdefault(ref.item_id, pos)
    where = first_positions(project)
    toc = []
    for item_id in sorted(first_pos, key=first_pos.get):
        item = project.items[item_id]
        if not item.bookmark_on:
            continue
        toc.append([1, item.bookmark_title or "Untitled", first_pos[item_id] + 1])
        src = sources.get(item_id)
        if item.kind != "pdf" or src is None:
            continue
        stack: list[tuple[int, bool]] = []   # (source level, kept) of open ancestors
        for entry in src.get_toc(simple=False):
            lvl, title, page = entry[0], entry[1], entry[2]
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            target = where.get((item_id, page - 1)) if page >= 1 else None
            kept = target is not None
            if kept:
                depth = 2 + sum(1 for _, k in stack if k)
                dest = _heading_dest(entry, src, out, target)
                toc.append([depth, title, target + 1] + ([dest] if dest else []))
            stack.append((lvl, kept))
    return toc


STAMP_EDGE = 36.0
STAMP_HEIGHT = 24.0


def stamp_box(visible: pymupdf.Rect, position: str) -> pymupdf.Rect:
    """Stamp area in the coordinates the viewer sees."""
    x0, x1 = STAMP_EDGE, visible.width - STAMP_EDGE
    if position == "top-right":
        return pymupdf.Rect(x0, STAMP_EDGE, x1, STAMP_EDGE + STAMP_HEIGHT)
    return pymupdf.Rect(x0, visible.height - STAMP_EDGE - STAMP_HEIGHT, x1, visible.height - STAMP_EDGE)


def stamp_page_numbers(doc: pymupdf.Document, s) -> dict[int, pymupdf.Rect]:
    """Write page numbers on top of the existing content. Returns visible stamp rects by page."""
    rects: dict[int, pymupdf.Rect] = {}
    if not s.enabled:
        return rects
    total = s.start + (doc.page_count - s.skip_first) - 1
    align = pymupdf.TEXT_ALIGN_CENTER if s.position == "bottom-center" else pymupdf.TEXT_ALIGN_RIGHT
    for i in range(s.skip_first, doc.page_count):
        page = doc[i]
        n = s.start + (i - s.skip_first)
        text = s.fmt.replace("{n}", str(n)).replace("{total}", str(total))
        vis = stamp_box(page.rect, s.position)
        page.wrap_contents()  # isolate the original drawing state from the stamp
        box = (vis * page.derotation_matrix).normalize()
        page.insert_textbox(box, text, fontname="helv", fontsize=s.fontsize, color=(0, 0, 0),
                            align=align, rotate=page.rotation)
        w = pymupdf.get_text_length(text, fontname="helv", fontsize=s.fontsize)
        if align == pymupdf.TEXT_ALIGN_CENTER:
            mid = (vis.x0 + vis.x1) / 2
            rects[i] = pymupdf.Rect(mid - w / 2, vis.y0, mid + w / 2, vis.y1)
        else:
            rects[i] = pymupdf.Rect(vis.x1 - w, vis.y0, vis.x1, vis.y1)
    return rects


def _finish(project, doc, srcs, result) -> None:
    add_contents_links(project, doc)
    toc = build_toc(project, srcs, doc)
    if toc:
        doc.set_toc(toc)
    result.stamp_rects = stamp_page_numbers(doc, project.page_numbers)


# ---------------------------------------------------------------- contents page (optional, added by the user)
CONTENTS_MARGIN = 72.0
GREY = (0.45, 0.45, 0.45)


def page_label(project: Project, pos: int) -> str:
    """The number a reader sees for output page pos: the printed page number when numbering is on
    ("" on the unnumbered first pages), else the PDF page number."""
    s = project.page_numbers
    if not s.enabled:
        return str(pos + 1)
    if pos < s.skip_first:
        return ""
    return str(s.start + pos - s.skip_first)


def contents_entries(project: Project) -> list[tuple[str, str, int]]:
    """(title, page label, output position) for each file in the manual whose bookmark is on, in order."""
    first: dict[str, int] = {}
    for pos, ref in enumerate(project.pages):
        first.setdefault(ref.item_id, pos)
    out = []
    for item_id in sorted(first, key=first.get):
        it = project.items[item_id]
        if it.kind in ("pdf", "image") and it.bookmark_on:
            out.append((it.bookmark_title or "Untitled", page_label(project, first[item_id]), first[item_id]))
    return out


def contents_layout(rect: pymupdf.Rect, entries):
    """(font size, rows [(title, label, target, baseline y, link rect)], entries left over) for one page."""
    m = CONTENTS_MARGIN
    top = m + 50
    avail = rect.height - m - top
    n = len(entries)
    fs = 12.0
    if n and n * fs * 1.9 > avail:
        fs = max(8.0, avail / (n * 1.9))
    line = fs * 1.9
    fit = max(1, int(avail // line))
    rows, more = list(entries), 0
    if n > fit:
        rows, more = list(entries[:fit - 1]), n - (fit - 1)
    out, y = [], top
    for title, label, target in rows:
        y += line
        out.append((title, label, target, y, pymupdf.Rect(m, y - fs, rect.width - m, y + fs * 0.4)))
    return fs, out, more


def _safe(text: str) -> str:
    """Base-14 Helvetica covers Latin-1 (+ a few signs); other characters become '?' instead of breaking."""
    return "".join(c if ord(c) < 256 or c in "–—‘’“”•…" else "?" for c in text)


def _fit(text: str, width: float, fs: float) -> str:
    if pymupdf.get_text_length(text, fontname="helv", fontsize=fs) <= width:
        return text
    while text and pymupdf.get_text_length(text + "...", fontname="helv", fontsize=fs) > width:
        text = text[:-1]
    return text.rstrip() + "..."


def contents_doc(project: Project, item) -> pymupdf.Document:
    """A one-page PDF with the contents for the project as it is now (title = the item's bookmark name)."""
    doc = open_pdf(item, {})
    page = doc[0]
    w, m = page.rect.width, CONTENTS_MARGIN
    page.insert_text((m, m + 24), _safe(item.bookmark_title or "Contents"), fontname="hebo", fontsize=22)
    page.draw_line((m, m + 34), (w - m, m + 34), color=(0.75, 0.75, 0.75), width=0.8)
    entries = contents_entries(project)
    if not entries:
        page.insert_text((m, m + 70), "Nothing to list yet: add files (with their bookmark ticked).",
                         fontname="helv", fontsize=11, color=GREY)
        return doc
    fs, rows, more = contents_layout(page.rect, entries)
    dot = ". "
    dw = pymupdf.get_text_length(dot, fontname="helv", fontsize=fs)
    # numbers are right-aligned; every dot leader ends at the same column, so the dots line up row to row
    widest = max(pymupdf.get_text_length(_safe(lab), fontname="helv", fontsize=fs) for _, lab, *_ in rows)
    dots_end = w - m - widest - 8
    y = m + 50
    for title, label, _, y, _ in rows:
        label = _safe(label)
        lw = pymupdf.get_text_length(label, fontname="helv", fontsize=fs)
        num_x = w - m - lw
        text = _fit(_safe(title), dots_end - m - 16, fs)
        page.insert_text((m, y), text, fontname="helv", fontsize=fs)
        start = m + pymupdf.get_text_length(text, fontname="helv", fontsize=fs) + 8
        count = int((dots_end - start) / dw)
        if label and count > 0:
            page.insert_text((dots_end - count * dw, y), dot * count, fontname="helv", fontsize=fs, color=GREY)
        if label:
            page.insert_text((num_x, y), label, fontname="helv", fontsize=fs)
    if more:
        page.insert_text((m, y + fs * 1.9), f"... and {more} more (see the bookmarks)", fontname="heit",
                         fontsize=fs, color=GREY)
    return doc


def add_contents_links(project: Project, doc: pymupdf.Document) -> None:
    """Make each row of the contents page jump to its page (rows are laid out exactly as drawn)."""
    for pos, ref in enumerate(project.pages):
        it = project.items[ref.item_id]
        if it.kind != "toc":
            continue
        w, h = it.blank_size or (pymupdf.paper_rect("a4").width, pymupdf.paper_rect("a4").height)
        _, rows, _ = contents_layout(pymupdf.Rect(0, 0, w, h), contents_entries(project))
        for _, _, target, _, rect in rows:
            doc[pos].insert_link({"kind": pymupdf.LINK_GOTO, "from": rect, "page": target})  # unrotated coords
