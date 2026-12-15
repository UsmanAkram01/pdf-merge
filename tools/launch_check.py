"""Check the real launcher (main()) end to end, off-screen, with temp data only. Run: py -3.15 tools/launch_check.py
Optional: --second "<command>" starts the second copy with that command (e.g. the built exe) instead of python.
Checks: one copy per data folder (a second start shows the first window and exits), the window loads the UI
through the bridge, closing removes the Overview's temp PDFs + instance file and frees the lock."""
import argparse, os, subprocess, sys, tempfile, threading, time
PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, PROJ)
tmp = tempfile.mkdtemp(prefix="pdfmrg-launch-"); os.environ["PDFMRG_DATA_DIR"] = os.path.join(tmp, "data")
from tests.fixtures import make_pdf
import webview
from pdfmrg import __main__ as launcher, instance
from pdfmrg.paths import data_dir

ap = argparse.ArgumentParser()
ap.add_argument("--second", help="command line that starts a second copy (default: this Python, -m pdfmrg)")
args = ap.parse_args()
second = args.second.split("|") if args.second else [sys.executable, "-m", "pdfmrg"]

res = []
def check(name, got, want):
    res.append(("PASS" if got == want else "FAIL") + f"  {name}: {got!r}" + ("" if got == want else f"  (wanted {want!r})"))

lab = str(make_pdf(os.path.join(tmp, "Lab 1.pdf"), 2, text="L1"))
real = webview.create_window
def offscreen(*a, **kw):
    kw["x"], kw["y"] = -4000, -4000
    w = real(*a, **kw)
    def checks():
        J = w.evaluate_js
        time.sleep(2.5)
        check("instance file names this process", instance.read_pid(), os.getpid())
        J("addFiles({paths: [" + repr(lab).replace("\\\\", "\\\\\\\\") + "]})")
        time.sleep(1.5)
        check("file added through the bridge", J("document.querySelectorAll('.thumb').length"), 2)
        J("document.querySelector('[data-tab=overview]').click()"); time.sleep(2.5)
        check("overview built a temp preview", len(list((data_dir() / "preview").glob("preview-*.pdf"))), 1)
        t = time.perf_counter()
        p = subprocess.run(second, cwd=PROJ, env=dict(os.environ), capture_output=True, text=True, timeout=60)
        check("second copy exits at once (code 0)", (p.returncode, time.perf_counter() - t < 15), (0, True))
        log = (data_dir() / "pdfmrg.log").read_text(encoding="utf-8")
        check("second copy brought the first window forward", "already running: showed its window" in log, True)
        check("still exactly one window, project intact", J("document.querySelectorAll('.thumb').length"), 2)
        w.destroy()
    w.events.loaded += lambda: threading.Thread(target=checks, daemon=True).start()
    return w

webview.create_window = offscreen
t = time.perf_counter()
code = launcher.main([])
check("main() returned 0 after the window closed", code, 0)
check("preview temp files removed on close", (data_dir() / "preview").exists(), False)
check("instance file removed on close", instance.pid_file().exists(), False)
lock = instance.acquire()
check("lock freed on close", lock is not None, True)
instance.release(lock)
auto = data_dir() / "autosave.pdfmrg.json"
check("autosave kept the project", "Lab 1.pdf" in auto.read_text(encoding="utf-8") if auto.exists() else None, True)
print("\n".join(res))
print(f"{sum(l.startswith('PASS') for l in res)}/{len(res)} passed")
