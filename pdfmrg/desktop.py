"""The app window: pywebview (WebView2) showing the UI from local files, talking to Python through
pywebview's bridge (no server), with native dialogs and Explorer drag & drop."""
import json
import logging
import time

from . import dialogs
from .paths import sub_dir

TITLE = "PDF Merge"


def paths_from_drop(event) -> list[str]:
    """Full paths of files dropped from Explorer (pywebview adds 'pywebviewFullPath' to each file)."""
    files = ((event or {}).get("dataTransfer") or {}).get("files") or []
    out = []
    for f in files:
        p = isinstance(f, dict) and f.get("pywebviewFullPath")
        if p:
            out.append(p.replace("/", "\\"))
    return out


def js_drop_call(paths: list[str]) -> str:
    """JavaScript that hands dropped paths to the page (JSON, with '</' escaped)."""
    return "window.onFilesDropped(" + json.dumps(paths).replace("</", "<\\/") + ")"


def install_with_retry(attach, tries: int = 50, delay: float = 0.1) -> bool:
    """pywebview fires 'loaded' before its JS bridge is ready; DOM calls fail until it is. Retry a few seconds."""
    for _ in range(tries):
        try:
            attach()
            return True
        except Exception:
            time.sleep(delay)
    logging.getLogger("pdfmrg").error("drag & drop hook could not be installed")
    return False


def install_drop_hook(window, on_drop, handler_cls) -> None:
    """Forward only 'drop' to Python. pywebview serialises the whole event + page and starts a thread for
    every event it forwards, so a 'dragover' hook (fires dozens of times a second) made dragging crawl. The
    page's own JS accepts file drags (dragover preventDefault) and stops internal page/file-list drops before
    they reach this document-level hook, so only real Explorer file drops come here."""
    window.dom.document.events.drop += handler_cls(on_drop, prevent_default=True, stop_propagation=False)


WEBVIEW2_MISSING = ("PDF Merge needs the Microsoft Edge WebView2 Runtime, which is missing on this PC.\n\n"
                    "Install it (free) from https://go.microsoft.com/fwlink/p/?LinkId=2124703 "
                    "and start PDF Merge again.")


def check_renderer() -> None:
    """pywebview silently falls back to the old Internet Explorer engine without WebView2: refuse that."""
    from webview.platforms import winforms
    if winforms.renderer != "edgechromium":
        raise RuntimeError(WEBVIEW2_MISSING)


def run_window(state) -> None:
    """Show the window and block until the user closes it."""
    import webview
    from webview.dom import DOMEventHandler

    from .backend import UI_URL, Bridge

    check_renderer()
    window = None
    bridge = Bridge(state, current_url=lambda: window.get_current_url() if window else None)
    window = webview.create_window(TITLE, UI_URL, js_api=bridge, width=1400, height=900, min_size=(900, 600),
                                   background_color="#f6f7f9", text_select=True)
    dialogs.set_window(window)

    def on_drop(event):
        paths = paths_from_drop(event)
        if paths:
            window.evaluate_js(js_drop_call(paths))

    def attach():
        install_drop_hook(window, on_drop, DOMEventHandler)

    def on_loaded():
        state.drop_ready = install_with_retry(attach)

    window.events.loaded += on_loaded
    try:
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(sub_dir("webview")))
    finally:
        dialogs.set_window(None)
