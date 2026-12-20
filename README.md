# PDF Merge

An offline Windows app that arranges several PDFs, images and blank pages into one document
and exports it without re-rendering the source pages. It also works for reordering, rotating or deleting the pages of a
single PDF.

> **Note:** PDF Merge can't edit the content of a PDF yet. You can arrange, rotate, delete and add pages, but you can't
> change the text or images on them. Content editing may come in a later version.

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

## Use cases

- **Merging PDFs:** combine any set of PDFs and images into one file.
- **Tidying one PDF:** reorder, rotate or delete its pages.
- **Reports and manuals:** join separate parts with a title page, contents page, bookmarks and page numbers.
- **Assignments and portfolios:** put PDFs, scans and screenshots into one file.
- **Documents that keep growing:** save the project, add or replace a file later, and export again.
- **Private documents:** merge files without uploading them to a website.

## Limitations in v0.1.2

**What it doesn't do**
- It runs on Windows only.
- It can't edit PDF content (the text or images on a page) as of this version.
- It has no OCR or text search.
- It doesn't open Word files. Save them as PDF in Word first.
- It doesn't reduce file size.
- It has no automatic updates.

**What to know before exporting**
- Exports are not password-protected, even when a source PDF was. The app asks for the password to open a locked PDF.
- Digital signatures in source PDFs won't stay valid in the merged file.
- Links to pages you left out are removed.
- The check after export covers copied PDF pages only, not images, blank pages or the contents page. It compares how
  pages look at 72 dpi, their text and their internal links, so very small visual differences could be missed.
- The contents page supports Western European characters only. Others, such as Urdu, print as "?". Each project
  can have one contents page.
- Projects store file paths, not copies. If you move or rename a source file, you need to locate it again.

**Not tested yet**
- It has been tried on only two PCs so far.
- Real password-protected PDFs (only small generated ones) and documents over 200 pages.

## Download

Get the zip from the [latest release](https://github.com/UsmanAkram01/pdf-merge/releases/latest), extract all of it,
and run `PDF Merge.exe`. Python is not needed. Windows may show a SmartScreen warning because the app is unsigned:
choose **More info**, then **Run anyway**.

If it says one of its files is missing, blocked or damaged, an antivirus may have removed it: check the
antivirus quarantine, then extract a fresh copy of the zip into a new folder.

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

## Licence

PDF Merge is licensed under the [GNU Affero General Public License v3.0](LICENSE). You can use, change and share it. If
you share it or a changed version, include the source code under the same licence. It comes with no warranty.

It uses [PyMuPDF](https://github.com/pymupdf/PyMuPDF), which is also AGPL-3.0. Notices for the other bundled software are
in [THIRD-PARTY-LICENSES.txt](THIRD-PARTY-LICENSES.txt). The Windows download includes both files. PDFs you make with the app are yours: this licence doesn't
apply to them.
