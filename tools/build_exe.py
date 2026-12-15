"""Build the Windows app: dist/PDF Merge/PDF Merge.exe (one folder, no console). Run: py -3.15 tools/build_exe.py
Runs the unit tests first, then PyInstaller. Only ever deletes this project's own build/ and dist/ folders.
One-folder (not one-file) on purpose: a one-file exe unpacks itself to %TEMP% on every start (slower, and
leaves files behind after a crash). The app's data stays in %LOCALAPPDATA%\\ToolDeck\\PDFMrg, never next to the exe."""
import os
import shutil
import subprocess
import sys

import make_notices

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "PDF Merge"
# Not used by the app; some get pulled in by optional imports and would only make the folder bigger.
# tkinter: the dialogs' fallback can't run inside the exe (dialogs._run returns None when frozen).
EXCLUDE = ["tkinter", "numpy", "PIL", "matplotlib", "scipy", "pandas", "unittest", "pydoc", "test",
           "PyQt5", "PyQt6", "PySide2", "PySide6", "gi", "cefpython3"]


def inside_project(path: str) -> str:
    full = os.path.realpath(path)
    if os.path.dirname(full) != os.path.realpath(PROJ):
        raise SystemExit(f"refusing to delete {full}: not a folder directly inside the project")
    return full


def bundled_modules(app_dir: str) -> set[str]:
    """Top-level modules inside the built app: packed in the exe, plus the folders beside it."""
    from PyInstaller.archive.readers import CArchiveReader
    arc = CArchiveReader(os.path.join(app_dir, NAME + ".exe"))
    found = {m.split(".")[0] for n in arc.toc if n.endswith(".pyz") for m in arc.open_embedded_archive(n).toc}
    inner = os.path.join(app_dir, "_internal")
    return found | {d for d in os.listdir(inner) if os.path.isdir(os.path.join(inner, d)) and "." not in d}


def add_licences(app_dir: str) -> None:
    missing = make_notices.uncovered(bundled_modules(app_dir))
    if missing:
        raise SystemExit(f"no licence notice for: {', '.join(missing)} (add them to tools/make_notices.py)")
    shutil.copyfile(os.path.join(PROJ, "LICENSE"), os.path.join(app_dir, "LICENSE.txt"))
    make_notices.write(os.path.join(app_dir, "THIRD-PARTY-LICENSES.txt"))


def main() -> int:
    os.chdir(PROJ)
    print("1/3 unit tests ...", flush=True)
    t = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                       capture_output=True, text=True)
    print((t.stdout + t.stderr).strip().splitlines()[-1])
    if t.returncode != 0:
        print(t.stdout + t.stderr)
        return 1
    print("2/3 cleaning build/ and dist/ ...", flush=True)
    for d in ("build", "dist"):
        if os.path.isdir(d):
            shutil.rmtree(inside_project(d))
    print("3/3 PyInstaller ...", flush=True)
    entry = os.path.join("build", "entry.py")
    os.makedirs("build", exist_ok=True)
    with open(entry, "w", encoding="utf-8") as f:
        f.write("from pdfmrg.__main__ import run\nrun()\n")
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed", "--name", NAME,
           "--icon", os.path.join("assets", "app.ico"), "--paths", PROJ,
           "--add-data", f"{os.path.join('pdfmrg', 'ui')}{os.pathsep}{'pdfmrg/ui'}",
           "--workpath", os.path.join("build", "work"), "--specpath", "build", "--distpath", "dist"]
    for m in EXCLUDE:
        cmd += ["--exclude-module", m]
    cmd.append(entry)
    # --add-data and --icon are resolved relative to the spec file (build/), so pass absolute paths
    cmd = [os.path.abspath(c) if c in (os.path.join("assets", "app.ico"),) else c for c in cmd]
    cmd = [c.replace(f"pdfmrg{os.sep}ui{os.pathsep}", os.path.abspath(os.path.join("pdfmrg", "ui")) + os.pathsep)
           for c in cmd]
    r = subprocess.run(cmd)
    if r.returncode != 0:
        return r.returncode
    exe = os.path.join(PROJ, "dist", NAME, NAME + ".exe")
    add_licences(os.path.dirname(exe))
    size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(os.path.dirname(exe)) for f in fs)
    print(f"\nBuilt {exe}\nFolder size: {size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
