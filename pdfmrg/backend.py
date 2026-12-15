"""The app's API, called by the window through pywebview's bridge (window.pywebview.api.call).
No network server: the page is a local file and talks to Python in-process."""
import base64
import json
import logging
import os
import re
import threading
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pymupdf

from . import APP_VERSION, dialogs, projectfile, thumbs
from .export import ExportBlocked, export
from .model import POSITIONS, PageNumberSettings, Project
from .paths import data_dir
from .sources import NeedsPassword, SourceError, blank_item, contents_item, open_pdf, probe

UI_DIR = Path(__file__).parent / "ui"
UI_URL = (UI_DIR / "index.html").resolve().as_uri()
log = logging.getLogger("pdfmrg")


class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


def _int(v, lo=0, hi=10 ** 6) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ApiError(400, "Invalid number.")
    return v


def _ints(v) -> list[int]:
    if not isinstance(v, list) or not v:
        raise ApiError(400, "Invalid page selection.")
    return [_int(x) for x in v]


def _str(v, maxlen=500) -> str:
    if not isinstance(v, str) or len(v) > maxlen:
        raise ApiError(400, "Invalid text.")
    return v


class AppState:
    def __init__(self):
        self.lock = threading.RLock()
        self.passwords: dict[str, str] = {}
        self.project_path: str | None = None
        self.last_export: str | None = None
        self.preview_path: str | None = None
        self.preview_version = 0
        self.preview_pages = 0
        self.preview_lock = threading.Lock()
        self.project = Project()
        ap = projectfile.autosave_path()
        if ap.exists():
            try:
                saved = json.loads(ap.read_text(encoding="utf-8"))
                self.project = Project.from_dict(saved["project"])
                self.project_path = saved.get("project_path")
            except Exception:
                log.exception("autosave unreadable; starting empty")
                os.replace(ap, str(ap) + ".unreadable")

    # -- persistence -------------------------------------------------------
    def autosave(self):
        ap = projectfile.autosave_path()
        tmp = str(ap) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"project": self.project.to_dict(), "project_path": self.project_path}, f, ensure_ascii=False)
        os.replace(tmp, ap)
        if self.project_path:
            try:
                projectfile.save(self.project, self.project_path)
            except OSError:
                log.exception("project save failed")

    def recent(self) -> list[str]:
        try:
            r = json.loads((data_dir() / "recent.json").read_text(encoding="utf-8"))
            return [p for p in r if isinstance(p, str)][:10]
        except (OSError, ValueError):
            return []

    def _remember(self, path: str):
        r = [path] + [p for p in self.recent() if os.path.normcase(p) != os.path.normcase(path)]
        (data_dir() / "recent.json").write_text(json.dumps(r[:10], ensure_ascii=False), encoding="utf-8")

    # -- views -------------------------------------------------------------
    def snapshot(self) -> dict:
        statuses = projectfile.check_sources(self.project, self.passwords)
        return {"version": APP_VERSION, "project": self.project.to_dict(), "project_path": self.project_path,
                "sources": [asdict(s) for s in statuses], "recent": self.recent(),
                "can_undo": bool(self.project._undo), "can_redo": bool(self.project._redo),
                "last_export": self.last_export}

    # -- actions -----------------------------------------------------------
    def add(self, paths: list[str], at: int | None) -> dict:
        added, errors = [], []
        for p in paths:
            try:
                it = probe(p, self.passwords.get(os.path.abspath(p)))
                self.project.add_item(it, at)
                if at is not None:
                    at += it.page_count
                added.append(it.id)
            except NeedsPassword as e:
                errors.append({"path": p, "message": e.user_message, "needs_password": True, "wrong": e.wrong})
            except SourceError as e:
                errors.append({"path": p, "message": e.user_message, "needs_password": False})
        if added:
            self.autosave()
        return {"added": added, "errors": errors}

    def password(self, path: str, password: str, at) -> dict:
        key = os.path.abspath(path)
        self.passwords[key] = password
        res = self.add([path], at)
        if res["errors"]:
            self.passwords.pop(key, None)
        return res

    def unlock(self, path: str, password: str) -> dict:
        """Remember the password of a file already in the project (passwords are never saved)."""
        key = os.path.abspath(path)
        if not any(it.path and os.path.normcase(it.path) == os.path.normcase(key) for it in self.project.items.values()):
            raise ApiError(404, "That file is no longer in the project.")
        try:
            probe(key, password)
        except SourceError as e:
            raise ApiError(400, e.user_message) from None
        self.passwords[key] = password
        return {"ok": True}

    def blank(self, at: int) -> dict:
        at = max(0, min(at, len(self.project.pages)))
        self.project.add_item(blank_item(self._neighbour_size(at)), at)
        self.autosave()
        return {"ok": True}

    def contents(self, at: int) -> dict:
        """Add the optional contents page (one per manual). An unused old one (its page deleted) is dropped."""
        p = self.project
        at = max(0, min(at, len(p.pages)))
        used = {r.item_id for r in p.pages}
        if any(it.kind == "toc" and it.id in used for it in p.items.values()):
            raise ApiError(409, "This project already has a contents page. Drag it to move it.")
        leftovers = [i for i, it in p.items.items() if it.kind == "toc"]
        p.add_item(contents_item(self._neighbour_size(at)), at)   # one undo step for both
        for i in leftovers:
            p.items.pop(i, None)
        self.autosave()
        return {"ok": True}

    def _neighbour_size(self, at: int) -> tuple[float, float]:
        """Size of the page next to position at (so an added page matches the files around it), else A4."""
        size = (pymupdf.paper_rect("a4").width, pymupdf.paper_rect("a4").height)
        neighbour = at - 1 if at > 0 else (0 if self.project.pages else None)
        if neighbour is not None:
            ref = self.project.pages[neighbour]
            try:
                with open_pdf(self.project.items[ref.item_id], self.passwords) as d:
                    r = d[ref.index].rect
                    size = (r.width, r.height)
            except SourceError:
                pass
        return size

    def op(self, b: dict) -> dict:
        p, name = self.project, b.get("op")
        item = lambda: self._item_id(b.get("item_id"))
        try:
            if name == "move_pages":
                p.move_pages(_ints(b.get("positions")), _int(b.get("to")))
            elif name == "move_item":
                p.move_item(item(), _int(b.get("to")))
            elif name == "delete_pages":
                p.delete_pages(_ints(b.get("positions")))
            elif name == "rotate_pages":
                p.rotate_pages(_ints(b.get("positions")), _int(b.get("delta"), -270, 270))
            elif name == "remove_item":
                p.remove_item(item())
            elif name == "rename_bookmark":
                p.rename_bookmark(item(), _str(b.get("title"), 200).strip())
            elif name == "set_bookmark":
                if not isinstance(b.get("on"), bool):
                    raise ApiError(400, "Invalid value.")
                p.set_bookmark(item(), b["on"])
            elif name == "rename_project":
                p._edit()
                p.name = _str(b.get("name"), 200).strip()
            elif name == "undo":
                p.undo()
            elif name == "redo":
                p.redo()
            else:
                raise ApiError(400, "Unknown action.")
        except ValueError as e:
            raise ApiError(400, str(e)) from None
        self.autosave()
        return {"ok": True}

    def _item_id(self, v) -> str:
        if not isinstance(v, str) or v not in self.project.items:
            raise ApiError(404, "That file is no longer in the project.")
        return v

    def page_numbers(self, b: dict) -> dict:
        cur = asdict(self.project.page_numbers)
        for k, v in b.items():
            if k not in cur:
                raise ApiError(400, f"Unknown setting {k}.")
            cur[k] = v
        if not isinstance(cur["enabled"], bool) or cur["position"] not in POSITIONS:
            raise ApiError(400, "Invalid page number setting.")
        if not isinstance(cur["fmt"], str) or "{n}" not in cur["fmt"] or len(cur["fmt"]) > 60:
            raise ApiError(400, "The format must contain {n}.")
        _int(cur["skip_first"], 0, 9999), _int(cur["start"], 0, 9999), _int(cur["fontsize"], 6, 24)
        self.project.set_page_numbers(PageNumberSettings(**cur))
        self.autosave()
        return {"ok": True}

    def relocate(self, item_id: str, path: str | None) -> dict:
        item_id = self._item_id(item_id)
        if not path:
            picked = dialogs.open_files()
            if not picked:
                return {"cancelled": True}
            path = picked[0]
        try:
            st = projectfile.relocate(self.project, item_id, path, self.passwords)
        except SourceError as e:
            raise ApiError(400, e.user_message) from None
        if st.state == "pages_changed":
            raise ApiError(409, f"That file has {st.new_pages} pages, but this one had {st.old_pages}. "
                                "Remove it and add the new file instead.")
        self.autosave()
        return {"ok": True}

    def _backup_current(self) -> None:
        """Keep a copy of the current project before New/Open replaces it (last 30 kept)."""
        if not self.project.items:
            return
        d = data_dir() / "backups"
        d.mkdir(exist_ok=True)
        safe = re.sub(r"[^\w -]+", "_", self.project.name)[:60].strip() or "project"
        projectfile.save(self.project, str(d / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6:06d} {safe}.pdfmrg.json"))
        for old in sorted(d.glob("*.pdfmrg.json"))[:-30]:
            old.unlink(missing_ok=True)

    def reload(self, item_id) -> dict:
        item_id = self._item_id(item_id)
        it = self.project.items[item_id]
        if it.kind in ("blank", "toc"):
            return {"ok": True}
        try:
            fresh = probe(it.path, self.passwords.get(it.path))
        except SourceError as e:
            raise ApiError(400, e.user_message) from None
        self.project.reload_item(item_id, fresh)
        self.autosave()
        return {"ok": True}

    def project_new(self) -> dict:
        self._backup_current()
        self.project, self.project_path = Project(), None
        self.autosave()
        return {"ok": True}

    def project_open(self, path: str | None) -> dict:
        path = path or dialogs.open_project()
        if not path:
            return {"cancelled": True}
        try:
            loaded = projectfile.load(path)
        except SourceError as e:
            raise ApiError(400, e.user_message) from None
        self._backup_current()
        self.project = loaded
        self.project_path = path
        self._remember(path)
        self.autosave()
        return {"ok": True}

    @staticmethod
    def _unused(path: str) -> str:
        """For a name the app completed itself: Windows only asked about replacing the name as it was typed."""
        if os.path.exists(path):
            raise ApiError(409, f"{os.path.basename(path)} already exists. Choose another name, "
                                "or pick that file in the list to replace it.")
        return path

    def project_save(self, path: str | None, ask: bool) -> dict:
        if ask or not self.project_path:
            path = path or dialogs.save_file(self.project.name, "pdfmrg.json")
            if not path:
                return {"cancelled": True}
            if not path.lower().endswith(".pdfmrg.json"):
                path = self._unused(re.sub(r"\.json$", "", path, flags=re.I) + ".pdfmrg.json")
            self.project_path = path
        projectfile.save(self.project, self.project_path)
        self._remember(self.project_path)
        self.autosave()
        return {"ok": True, "path": self.project_path}

    def do_export(self, path: str | None) -> dict:
        path = path or dialogs.save_file(self.project.name, "pdf")
        if not path:
            return {"cancelled": True}
        if not path.lower().endswith(".pdf"):
            path = self._unused(path + ".pdf")
        try:
            res = export(self.project, path, self.passwords)
        except ExportBlocked as e:
            self.autosave()
            raise ApiError(409, e.user_message, statuses=[asdict(s) for s in e.statuses]) from None
        except NeedsPassword as e:
            raise ApiError(409, e.user_message, needs_password=True, path=e.path) from None
        except SourceError as e:
            raise ApiError(400, e.user_message) from None
        except PermissionError:
            raise ApiError(409, "Can't write that file. Is it open in another program?") from None
        self.last_export = path
        self.autosave()
        return {"path": path, "page_count": res.page_count, "warnings": res.warnings,
                "fidelity": res.fidelity.to_dict() if res.fidelity else None}

    def build_preview(self) -> dict:
        """The manual exactly as Export would write it, into the data dir (never the user's folders)."""
        if not self.project.pages:
            self.preview_pages = 0
            return {"page_count": 0, "version": self.preview_version}
        d = data_dir() / "preview"
        d.mkdir(exist_ok=True)
        version = self.preview_version + 1
        path = str(d / f"preview-{version}.pdf")
        try:
            res = export(self.project, path, self.passwords, check=False)
        except ExportBlocked as e:
            raise ApiError(409, e.user_message, statuses=[asdict(s) for s in e.statuses]) from None
        except NeedsPassword as e:
            raise ApiError(409, e.user_message, needs_password=True, path=e.path) from None
        except SourceError as e:
            raise ApiError(400, e.user_message) from None
        with self.preview_lock:
            self.preview_path, self.preview_version, self.preview_pages = path, version, res.page_count
        for old in d.glob("preview-*.pdf"):
            if str(old) != path:
                try:
                    old.unlink()
                except OSError:
                    pass  # still being read; removed next time
        return {"page_count": res.page_count, "version": version}

    def preview_png(self, n: int, width: int) -> bytes:
        with self.preview_lock:
            path, pages = self.preview_path, self.preview_pages
        if not path or not 1 <= n <= pages:
            raise ApiError(404, "Unknown page.")
        with pymupdf.open(path) as doc:
            page = doc[n - 1]
            zoom = width / page.rect.width
            return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")

    def open_output(self, path: str) -> dict:
        if not self.last_export or os.path.normcase(path) != os.path.normcase(self.last_export):
            raise ApiError(403, "Only the last exported file can be opened.")
        os.startfile(path)
        return {"ok": True}


def _png(data: bytes) -> dict:
    return {"image": "data:image/png;base64," + base64.b64encode(data).decode("ascii")}


def _get(state: AppState, path: str, q: dict):
    if path == "/api/state":
        with state.lock:
            return state.snapshot()
    if path == "/api/preview-page":
        try:
            n = int((q.get("n") or ["0"])[0])
            width = max(60, min(1600, int((q.get("w") or ["900"])[0])))
        except ValueError:
            raise ApiError(400, "Invalid request.") from None
        return _png(state.preview_png(n, width))
    if path == "/api/thumb":
        with state.lock:
            it = state.project.items.get((q.get("item") or [""])[0])
            if it is None:
                raise ApiError(404, "Unknown page.")
            try:
                index = int((q.get("index") or ["0"])[0])
                rot = int((q.get("rot") or ["0"])[0]) % 360
                width = max(60, min(1600, int((q.get("w") or ["180"])[0])))
            except ValueError:
                raise ApiError(400, "Invalid request.") from None
            if not 0 <= index < it.page_count:
                raise ApiError(404, "Unknown page.")
            pw = dict(state.passwords)
            if it.kind == "toc":  # drawn from the current order, never cached
                from .export import contents_doc
                with contents_doc(state.project, it) as d:
                    return _png(thumbs.render_page(d, index, rot, width))
        try:
            return _png(thumbs.thumbnail(it, index, rot, pw, width))
        except SourceError as e:
            raise ApiError(404, e.user_message) from None
    raise ApiError(404, "Not found.")


def _post(state: AppState, path: str, b: dict):
    at = b.get("at")
    if at is not None:
        at = _int(at)
    if path == "/api/add":
        paths = b.get("paths")
        if paths is None:
            paths = dialogs.open_files()
            if not paths:
                return {"cancelled": True}
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise ApiError(400, "Invalid file list.")
        return state.add(paths, at)
    if path == "/api/password":
        return state.password(_str(b.get("path")), _str(b.get("password")), at)
    if path == "/api/unlock":
        return state.unlock(_str(b.get("path")), _str(b.get("password")))
    if path == "/api/blank":
        return state.blank(at if at is not None else len(state.project.pages))
    if path == "/api/contents":
        return state.contents(at if at is not None else len(state.project.pages))
    if path == "/api/op":
        return state.op(b)
    if path == "/api/page-numbers":
        return state.page_numbers(b)
    if path == "/api/relocate":
        return state.relocate(b.get("item_id"), b.get("path") and _str(b.get("path")))
    if path == "/api/reload":
        return state.reload(b.get("item_id"))
    if path == "/api/project/new":
        return state.project_new()
    if path == "/api/project/open":
        return state.project_open(b.get("path") and _str(b.get("path")))
    if path == "/api/project/save":
        return state.project_save(None, ask=False)
    if path == "/api/project/save-as":
        return state.project_save(b.get("path") and _str(b.get("path")), ask=True)
    if path == "/api/export":
        return state.do_export(b.get("path") and _str(b.get("path")))
    if path == "/api/preview":
        return state.build_preview()
    if path == "/api/open-output":
        return state.open_output(_str(b.get("path")))
    raise ApiError(404, "Not found.")


def dispatch(state: AppState, path, body) -> tuple[int, object]:
    """One API call. body None = a read (state, thumbnails); a dict = an action (runs under the state lock)."""
    try:
        if not isinstance(path, str) or len(path) > 2000:
            raise ApiError(400, "Invalid request.")
        url = urlsplit(path)
        if body is None:
            return 200, _get(state, url.path, parse_qs(url.query))
        if not isinstance(body, dict):
            raise ApiError(400, "Invalid request.")
        with state.lock:
            return 200, _post(state, url.path, body)
    except ApiError as e:
        return e.status, {"error": e.message, **e.extra}
    except Exception:
        log.exception("request failed: %s", path)
        return 500, {"error": "Something went wrong. Details are in the log file."}


def is_ui_page(url) -> bool:
    """True only for the app's own index.html (as file:///..., escaped or not, any letter case)."""
    if not isinstance(url, str):
        return False
    u = urlsplit(url)
    if u.scheme.lower() != "file" or u.netloc:
        return False
    norm = lambda p: os.path.normcase(os.path.normpath(unquote(p).lstrip("/")))
    return norm(u.path) == norm(urlsplit(UI_URL).path)


class Bridge:
    """Given to pywebview as js_api: the page sees exactly one function, window.pywebview.api.call.
    (pywebview exposes every public attribute, so everything else here starts with an underscore.)"""

    def __init__(self, state: AppState, current_url=None):
        self._state = state
        self._current_url = current_url  # the window's address; only the app's own page may call

    def call(self, path, body=None):
        if self._current_url is not None:
            url = self._current_url()
            if not is_ui_page(str(url) if url is not None else None):
                return {"status": 403, "data": {"error": "Not allowed."}}
        status, data = dispatch(self._state, path, body)
        return {"status": status, "data": data}
