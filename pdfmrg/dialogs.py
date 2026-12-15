"""Native Windows file dialogs, run in a child Python process (tkinter needs its own main thread)."""
import json
import subprocess
import sys

TIMEOUT = 600
_window = None  # the pywebview window, when the app runs in one


def set_window(window) -> None:
    """Use the app window's own native dialogs (pywebview) instead of the tkinter fallback."""
    global _window
    _window = window

_SCRIPT = r"""
import json, sys, tkinter as tk
from tkinter import filedialog
mode, arg = sys.argv[1], json.loads(sys.argv[2])
root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True)
if mode == "open_files":
    r = filedialog.askopenfilenames(parent=root, title="Add files",
        filetypes=[("PDF and images", "*.pdf *.png *.jpg *.jpeg"), ("All files", "*.*")])
    out = list(r)
elif mode == "open_project":
    out = filedialog.askopenfilename(parent=root, title="Open project",
        filetypes=[("PDF Merge project", "*.pdfmrg.json")]) or None
else:
    out = filedialog.asksaveasfilename(parent=root, title=arg["title"], initialfile=arg["name"],
        defaultextension=arg["ext"], filetypes=[(arg["label"], "*" + arg["ext"])]) or None
sys.stdout.write(json.dumps(out))
"""


def _run(mode: str, arg: dict):
    if getattr(sys, "frozen", False):
        return None  # in the exe, sys.executable is PDF Merge itself; the app window's dialogs are used there
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        exe = exe[:-len("pythonw.exe")] + "python.exe"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run([exe, "-I", "-c", _SCRIPT, mode, json.dumps(arg)], capture_output=True,
                           timeout=TIMEOUT, creationflags=flags, encoding="utf-8")
        return json.loads(r.stdout or "null")
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return None


def _one(r) -> str | None:
    if isinstance(r, (list, tuple)):
        r = r[0] if r else None
    return r.replace("/", "\\") if r else None


def open_files() -> list[str]:
    if _window is not None:
        r = _window.create_file_dialog(10, allow_multiple=True,
                                       file_types=("PDF and images (*.pdf;*.png;*.jpg;*.jpeg)", "All files (*.*)"))
        return [p.replace("/", "\\") for p in (r or [])]
    return [p.replace("/", "\\") for p in (_run("open_files", {}) or [])]


def open_project() -> str | None:
    if _window is not None:
        return _one(_window.create_file_dialog(10, file_types=("PDF Merge project (*.pdfmrg.json)",)))
    return _one(_run("open_project", {}))


def save_file(default_name: str, ext: str) -> str | None:
    label = {"pdf": "PDF", "pdfmrg.json": "PDF Merge project"}.get(ext, ext)
    if _window is not None:
        return _one(_window.create_file_dialog(30, save_filename=f"{default_name}.{ext}" if default_name else "",
                                               file_types=(f"{label} (*.{ext})",)))
    return _one(_run("save", {"title": "Save as", "name": default_name, "ext": "." + ext, "label": label}))
