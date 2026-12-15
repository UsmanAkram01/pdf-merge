"""Write THIRD-PARTY-LICENSES.txt: the licence of every package and library inside the Windows build.
Python packages: read from the installed versions. Libraries hidden inside them (MuPDF's, lxml's, Python's, WebView2):
the upstream texts kept in tools/notices/ (check them when PyMuPDF, lxml, pywebview or Python is upgraded).
Run: py -3.15 tools/make_notices.py (build_exe.py also runs it, and stops if a bundled package has no notice)."""
import importlib.metadata as md
import os
import sys

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(PROJ, "THIRD-PARTY-LICENSES.txt")
EXTRA = os.path.join(PROJ, "tools", "notices")
# distribution name -> the top-level modules it puts in the build
PACKAGES = {
    "PyMuPDF": ["pymupdf"], "pywebview": ["webview"], "pythonnet": ["pythonnet", "clr"], "clr_loader": ["clr_loader"],
    "bottle": ["bottle"], "proxy_tools": ["proxy_tools"], "typing_extensions": ["typing_extensions"],
    "cffi": ["cffi", "_cffi_backend"], "pycparser": ["pycparser"], "lxml": ["lxml"], "fonttools": ["fontTools"],
    "Jinja2": ["jinja2"], "MarkupSafe": ["markupsafe"], "tornado": ["tornado"], "colorama": ["colorama"],
    "packaging": ["packaging"], "setuptools": ["setuptools", "_distutils_hack"], "PyInstaller": [],
}
# the package ships no licence file; its metadata says MIT
MIT_NO_FILE = {"proxy_tools": "Copyright (c) Jonathan Tushman"}
MIT = """Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE."""
RULE = "=" * 78


def read(path) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read().strip()


def package_notice(name: str) -> str:
    d = md.distribution(name)
    m = d.metadata
    lic = m.get("License-Expression") or (m.get("License") or "").split("\n")[0] or "see the text below"
    url = m.get("Home-page") or next((u.split(",", 1)[1].strip() for u in m.get_all("Project-URL", [])), "")
    files = [f for f in d.files or [] if "dist-info" in str(f)
             and any(k in f.name.lower() for k in ("licen", "copying", "notice"))]
    texts = [f"--- {f.name}\n{read(d.locate_file(f))}" for f in files]
    if not texts and name in MIT_NO_FILE:
        texts = [f"{MIT_NO_FILE[name]}\n\n{MIT}"]
    if not texts:
        raise SystemExit(f"no licence text found for {name}")
    return "\n".join([RULE, f"{name} {d.version}  |  {lic}", url, RULE, "\n\n".join(texts)])


def uncovered(modules) -> list[str]:
    """Bundled top-level modules that are neither Python's own, the app's, nor listed in PACKAGES."""
    known = {m for mods in PACKAGES.values() for m in mods} | set(sys.stdlib_module_names) | {"pdfmrg"}
    return sorted(m for m in set(modules) if m not in known and not m.startswith("_"))


def write(path: str = OUT) -> str:
    parts = ["Third-party software in the PDF Merge Windows build\n\nPDF Merge itself is licensed under AGPL-3.0 (see the "
             "LICENSE file). Its source code is at\nhttps://github.com/UsmanAkram01/pdf-merge\nEach component below keeps "
             "its own licence."]
    parts += [package_notice(n) for n in PACKAGES]
    parts.append("\n".join([RULE, f"Python {sys.version.split()[0]}  |  PSF-2.0", "https://www.python.org", RULE,
                            read(os.path.join(sys.base_prefix, "LICENSE.txt"))]))
    for f in sorted(os.listdir(EXTRA)):
        head, _, body = read(os.path.join(EXTRA, f)).partition("\n\n")
        parts.append("\n".join([RULE, head, RULE, body]))
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n\n".join(parts) + "\n")
    return path


if __name__ == "__main__":
    print("Wrote", write())
