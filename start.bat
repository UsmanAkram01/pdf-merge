@echo off
rem PDF Merge launcher: checks Python 3.15, PyMuPDF and pywebview, then opens the app window.
cd /d "%~dp0"
py -3.15 -c "import sys" >nul 2>&1
if errorlevel 1 (
  echo Python 3.15 was not found. Install it from python.org, then run this again.
  pause
  exit /b 1
)
py -3.15 -c "import pymupdf" >nul 2>&1
if errorlevel 1 (
  echo PyMuPDF is missing. Install it with:   py -3.15 -m pip install pymupdf
  pause
  exit /b 1
)
py -3.15 -c "import webview" >nul 2>&1
if errorlevel 1 (
  echo pywebview is missing. Install it with:   py -3.15 -m pip install pywebview
  pause
  exit /b 1
)
start "" pyw -3.15 -m pdfmrg
