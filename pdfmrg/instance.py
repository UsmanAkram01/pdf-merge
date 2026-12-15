"""One copy of PDF Merge per data folder: a named Windows mutex (freed by Windows when the app exits, even
after a crash), plus bringing the already-open window to the front when the app is started again."""
import ctypes
import hashlib
import json
import os
import time
from ctypes import wintypes

from .paths import data_dir

ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9
GW_OWNER = 4
NO_LOCK = -1  # the lock couldn't be created at all: start anyway (opening the app must always work)

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_u32 = ctypes.WinDLL("user32", use_last_error=True)
_k32.CreateMutexW.restype = wintypes.HANDLE
_k32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
_k32.CloseHandle.argtypes = (wintypes.HANDLE,)
_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_u32.EnumWindows.argtypes = (_EnumProc, wintypes.LPARAM)
_u32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_u32.GetWindow.restype = wintypes.HWND
_u32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
for _f in ("IsWindowVisible", "GetWindowTextLengthW", "IsIconic", "SetForegroundWindow"):
    getattr(_u32, _f).argtypes = (wintypes.HWND,)
_u32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)


def lock_name() -> str:
    key = os.path.normcase(str(data_dir().resolve()))
    return "Local\\ToolDeck.PDFMrg." + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def acquire(name: str | None = None):
    """The lock if this is the only copy; None if another copy already holds it."""
    h = _k32.CreateMutexW(None, False, name or lock_name())
    err = ctypes.get_last_error()
    if not h:
        return NO_LOCK
    if err == ERROR_ALREADY_EXISTS:
        _k32.CloseHandle(h)
        return None
    return h


def release(lock) -> None:
    if lock and lock != NO_LOCK:
        _k32.CloseHandle(lock)


def pid_file():
    return data_dir() / "instance.json"


def write_pid() -> None:
    pid_file().write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")


def read_pid() -> int | None:
    try:
        info = json.loads(pid_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    pid = info.get("pid") if isinstance(info, dict) and "port" not in info else None
    return pid if isinstance(pid, int) and not isinstance(pid, bool) else None


def remove_pid(pid: int) -> None:
    """Remove the file only if it still names this process."""
    if read_pid() == pid:
        try:
            pid_file().unlink()
        except OSError:
            pass


def find_window(pid: int):
    """The main window of process pid (visible, titled, not owned by another window), or None."""
    found = []

    def each(hwnd, _):
        owner = wintypes.DWORD()
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if (owner.value == pid and _u32.IsWindowVisible(hwnd) and _u32.GetWindowTextLengthW(hwnd) > 0
                and not _u32.GetWindow(hwnd, GW_OWNER)):
            found.append(hwnd)
            return False
        return True

    _u32.EnumWindows(_EnumProc(each), 0)
    return found[0] if found else None


def bring_forward(pid: int | None = None, wait: float = 5.0) -> bool:
    """Show the running copy's window (it may still be starting, so keep looking for a few seconds)."""
    deadline = time.monotonic() + wait
    while True:
        p = pid or read_pid()
        hwnd = find_window(p) if p else None
        if hwnd:
            if _u32.IsIconic(hwnd):
                _u32.ShowWindow(hwnd, SW_RESTORE)
            _u32.SetForegroundWindow(hwnd)
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)
