"""Tidy-up of the app's own scratch data. Touches nothing but two exact things inside the data dir:
preview/preview-<n>.pdf files, and the old Edge window profile folder (edge-profile).
Links/junctions are never followed or removed; files in use are skipped."""
import logging
import os
import re
import shutil
from pathlib import Path

from .paths import data_dir

PREVIEW_NAME = re.compile(r"preview-\d+\.pdf")
log = logging.getLogger("pdfmrg")


def _is_link(p: Path) -> bool:
    return p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction())


def _inside_data_dir(p: Path) -> bool:
    base = data_dir().resolve()
    try:
        return p.resolve().parent == base
    except OSError:
        return False


def remove_previews() -> None:
    """Delete the Overview's temporary PDFs (preview/preview-<n>.pdf) and the folder if it ends up empty."""
    d = data_dir() / "preview"
    if not d.is_dir() or _is_link(d) or not _inside_data_dir(d):
        return
    for f in d.iterdir():
        if PREVIEW_NAME.fullmatch(f.name) and f.is_file() and not _is_link(f):
            try:
                f.unlink()
            except OSError:
                pass  # still open somewhere; removed next time
    try:
        d.rmdir()  # only succeeds when empty
    except OSError:
        pass


def remove_old_edge_profile() -> None:
    """Delete the profile folder the old Edge window used (not needed by the app window)."""
    p = data_dir() / "edge-profile"
    if not os.path.lexists(p) or _is_link(p) or not p.is_dir() or not _inside_data_dir(p):
        return

    def skip(func, path, exc):
        log.info("cleanup skipped %s (%s)", path, exc)

    shutil.rmtree(p, onexc=skip)
