"""Start PDF Merge: one app window (pywebview + WebView2) that talks to Python directly. No server, no ports."""
import logging
import os
import sys
from pathlib import Path

from . import APP_VERSION, instance, thumbs
from .paths import data_dir


def tidy_up() -> None:
    """On close: remove the Overview's temp PDFs and the Edge profile older versions used.
    Never raises (closing the app must always work)."""
    from . import cleanup
    for step in (cleanup.remove_previews, cleanup.remove_old_edge_profile):
        try:
            step()
        except Exception:
            logging.exception("cleanup step failed")


def message_box(text: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "PDF Merge", 0x10)
    except Exception:
        pass


def main(argv=None) -> int:
    logging.basicConfig(filename=str(data_dir() / "pdfmrg.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", encoding="utf-8")
    if sys.stdout is None or sys.stderr is None:  # pythonw / windowed exe: no console
        sys.stdout = sys.stderr = open(data_dir() / "pdfmrg.log", "a", encoding="utf-8", buffering=1)

    lock = instance.acquire()
    if lock is None:  # already open: show that window instead of starting a second copy
        shown = instance.bring_forward()
        logging.info("already running: %s", "showed its window" if shown else "its window wasn't found")
        return 0
    try:
        if getattr(sys, "frozen", False):  # exe: undo Windows' download mark before .NET loads our DLLs
            from .unblock import unblock_dlls
            n = unblock_dlls(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)))
            if n:
                logging.info("removed the download mark from %d app files", n)
        from . import desktop
        from .backend import AppState
        thumbs.prune()
        state = AppState()
        instance.write_pid()
        logging.info("PDF Merge %s started", APP_VERSION)
        desktop.run_window(state)   # returns when the window is closed
        with state.lock:            # let a running export/save finish first
            pass
    finally:
        tidy_up()
        instance.remove_pid(os.getpid())
        instance.release(lock)
    return 0


def startup_message(e: Exception, log_path) -> str:
    """Text for the startup error box. A missing/blocked/damaged Python.Runtime.dll gets steps to fix it."""
    if "Python.Runtime" in str(e):
        return ("PDF Merge couldn't start: one of its files is missing, blocked or damaged.\n\n"
                "Usually an antivirus removed it, or Windows blocked the download. To fix it:\n"
                "1. Check your antivirus quarantine / Windows Security > Protection history.\n"
                "2. Download the zip again, right-click it > Properties > tick Unblock > OK.\n"
                "3. Extract it again into a new folder and start PDF Merge from there.\n\n"
                f"Details are in {log_path}")
    return f"PDF Merge couldn't start:\n\n{e}\n\nDetails are in {log_path}"


def run() -> None:
    """Entry point for `python -m pdfmrg` and the exe: any startup error becomes a message box."""
    try:
        sys.exit(main())
    except Exception as e:
        logging.exception("startup failed")
        message_box(startup_message(e, data_dir() / "pdfmrg.log"))
        sys.exit(1)


if __name__ == "__main__":
    run()
