"""Saving/loading *.pdfmrg.json and noticing when source files changed."""
import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .model import FORMAT, Project
from .paths import data_dir
from .sources import SourceError, NeedsPassword, probe, file_sha256


NOT_A_PROJECT = "This isn't a PDF Merge project."


def save(project: Project, path: str) -> None:
    """Write tmp, keep a .bak copy of the previous file, then swap. The file at `path` exists throughout."""
    tmp = path + ".tmp"
    data = json.dumps(project.to_dict(), ensure_ascii=False, indent=1)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if os.path.exists(path):
        shutil.copy2(path, path + ".bak")
    os.replace(tmp, path)


def _damaged(path: str):
    """Keep a copy of a damaged project file (the original is never moved or changed)."""
    kept = f"{path}.unreadable-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(path, kept)
    return SourceError(f"This project file is damaged. A copy was kept as {Path(kept).name}.", path)


def load(path: str) -> Project:
    """Load a project. Files that aren't projects are left completely untouched."""
    is_project_name = path.lower().endswith(".pdfmrg.json")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raise SourceError(f"{Path(path).name} can't be found.", path) from None
    try:
        d = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        d = None
    if not isinstance(d, dict) or "format" not in d:
        if is_project_name:
            raise _damaged(path)
        raise SourceError(NOT_A_PROJECT, path)
    fmt = d.get("format")
    if isinstance(fmt, int) and not isinstance(fmt, bool) and fmt > FORMAT:
        raise SourceError("This project was made by a newer version of PDF Merge. Update the app to open it.", path)
    try:
        return Project.from_dict(d)
    except (ValueError, KeyError, TypeError):
        if is_project_name:
            raise _damaged(path) from None
        raise SourceError(NOT_A_PROJECT, path) from None


def autosave_path() -> Path:
    return data_dir() / "autosave.pdfmrg.json"


@dataclass
class SourceStatus:
    item_id: str
    state: Literal["ok", "changed", "missing", "pages_changed", "locked"]
    old_pages: int
    new_pages: int | None


def _status(project: Project, item_id: str, path: str, passwords) -> SourceStatus:
    it = project.items[item_id]
    if it.kind in ("blank", "toc"):
        return SourceStatus(item_id, "ok", it.page_count, it.page_count)
    if not os.path.isfile(path):
        return SourceStatus(item_id, "missing", it.page_count, None)
    st = os.stat(path)
    if path == it.path and st.st_size == it.size and st.st_mtime == it.mtime:
        return SourceStatus(item_id, "ok", it.page_count, it.page_count)
    if path == it.path and st.st_size == it.size and file_sha256(path) == it.sha256:
        it.mtime = st.st_mtime
        return SourceStatus(item_id, "ok", it.page_count, it.page_count)
    fresh = probe(path, passwords.get(path) or passwords.get(it.path))
    if fresh.page_count != it.page_count:
        return SourceStatus(item_id, "pages_changed", it.page_count, fresh.page_count)
    same_content = fresh.sha256 == it.sha256
    it.path, it.size, it.mtime, it.sha256 = fresh.path, fresh.size, fresh.mtime, fresh.sha256
    return SourceStatus(item_id, "ok" if same_content else "changed", it.page_count, it.page_count)


def check_sources(project: Project, passwords) -> list[SourceStatus]:
    """Re-check every item's file. Same page count: item updated in place. Otherwise left alone."""
    out = []
    for item_id, it in project.items.items():
        try:
            out.append(_status(project, item_id, it.path, passwords))
        except NeedsPassword:
            out.append(SourceStatus(item_id, "locked", it.page_count, None))
        except SourceError:
            out.append(SourceStatus(item_id, "missing", it.page_count, None))
    return out


def relocate(project: Project, item_id: str, new_path: str, passwords) -> SourceStatus:
    """Point an item at a moved file. Raises SourceError (e.g. NeedsPassword) if it can't be read."""
    return _status(project, item_id, os.path.abspath(new_path), passwords)
