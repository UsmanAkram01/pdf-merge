"""Cached PNG thumbnails/previews of source pages (as the viewer will see them)."""
from pathlib import Path

import pymupdf

from .model import Item
from .paths import sub_dir
from .sources import open_pdf


def cache_dir() -> Path:
    return sub_dir("thumbs")


def _render(item: Item, index: int, rotation: int, passwords, width: int) -> bytes:
    key = f"{item.sha256 or item.id}_{index}_{rotation % 360}_{width}.png"
    path = cache_dir() / key
    if item.sha256 and path.exists():
        return path.read_bytes()
    with open_pdf(item, passwords) as doc:
        data = render_page(doc, index, rotation, width)
    if item.sha256:
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    return data


def render_page(doc: pymupdf.Document, index: int, rotation: int, width: int) -> bytes:
    """PNG of one page as the viewer will see it, with the app's extra rotation, width pixels wide."""
    page = doc[index]
    visible = page.rect if rotation % 180 == 0 else pymupdf.Rect(0, 0, page.rect.height, page.rect.width)
    zoom = width / visible.width
    return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom).prerotate(rotation), alpha=False).tobytes("png")


def thumbnail(item: Item, index: int, rotation: int, passwords, width: int = 180) -> bytes:
    return _render(item, index, rotation, passwords, width)


def preview(item: Item, index: int, rotation: int, passwords, width: int = 900) -> bytes:
    return _render(item, index, rotation, passwords, width)


def prune(keep: int = 2000) -> None:
    files = sorted(cache_dir().glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in files[keep:]:
        try:
            p.unlink()
        except OSError:
            pass
