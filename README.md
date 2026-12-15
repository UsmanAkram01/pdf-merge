# PDF Merge

An offline Windows app that arranges several PDFs, images and blank pages into one document, such as a lab manual,
and exports it without re-rendering the source pages.

## What it does

- Add PDF, PNG and JPG files with a button or by dragging them in from Explorer.
- Reorder, rotate and delete pages, with undo.
- Add blank pages and an optional clickable contents page.
- Bookmark each file, with its own headings nested underneath.
- Add "Page n of N" numbers (optional).
- Preview the whole document before exporting.
- After each export, compare the copied PDF pages with their originals.
- Save a project and continue later. Projects store file paths, not copies, and source files are never changed.

The app works offline and runs no local server.

## Run from source

Needs Windows, Python 3.15 and the Microsoft Edge WebView2 runtime.

```
py -3.15 -m pip install pymupdf pywebview
start.bat
```

## Build the exe

```
py -3.15 -m pip install pyinstaller
py -3.15 tools/build_exe.py
```

The app is written to `dist\PDF Merge\`. Keep the whole folder together: the exe needs the files beside it.
It is unsigned, so Windows SmartScreen may warn the first time it runs.

## Tests

```
py -3.15 -m unittest discover -s tests -t .
py -3.15 tools/ui_check.py
py -3.15 tools/launch_check.py
```

The last two open the real app window, using temporary data only.
