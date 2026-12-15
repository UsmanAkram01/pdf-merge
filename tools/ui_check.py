"""Real app window (visible, placed off-screen) check of every UI interaction. Run: py -3.15 tools/ui_check.py
Uses temp files only; never touches your data. Briefly shows a taskbar button."""
import os, subprocess, sys, tempfile, threading, time, json
PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, PROJ)
tmp = tempfile.mkdtemp(prefix="pdfmrg-themeA-"); os.environ["PDFMRG_DATA_DIR"] = os.path.join(tmp, "data")
from tests.fixtures import make_pdf
import webview
from pdfmrg import desktop
from pdfmrg.backend import AppState

state = AppState()
for n in ("Lab 1", "Lab 2"):
    state.add([str(make_pdf(os.path.join(tmp, f"{n}.pdf"), 3, text=n))], None)
state.blank(3)  # L1p1 L1p2 L1p3 blank L2p1 L2p2 L2p3
BIG = str(make_pdf(os.path.join(tmp, "Big.pdf"), 120, text="Big"))

def names():
    out = []
    for r in state.project.pages:
        it = state.project.items[r.item_id]
        out.append("C" if it.kind == "toc" else "B" if it.kind == "blank" else it.bookmark_title[-1] + f"p{r.index + 1}" + (f"@{r.rotation}" if r.rotation else ""))
    return " ".join(out)

calls = {"n": 0}; _orig = desktop.paths_from_drop
def counting(ev): calls["n"] += 1; return _orig(ev)
desktop.paths_from_drop = counting

DRAG = """((from, to, after) => { const t = document.querySelectorAll('.thumb'); const dt = new DataTransfer();
  const ds = new DragEvent('dragstart', {bubbles:true, cancelable:true, dataTransfer: dt}); t[from].dispatchEvent(ds);
  const r = t[to].getBoundingClientRect(); const x = after ? r.right - 5 : r.left + 5;
  t[to].dispatchEvent(new DragEvent('dragover', {bubbles:true, cancelable:true, dataTransfer: dt, clientX: x, clientY: r.top + 20}));
  t[to].dispatchEvent(new DragEvent('drop', {bubbles:true, cancelable:true, dataTransfer: dt, clientX: x, clientY: r.top + 20}));
  return ds.defaultPrevented; })"""

real = webview.create_window; res = []
def check(name, got, want):
    res.append(("PASS" if got == want else "FAIL") + f"  {name}: {got!r}" + ("" if got == want else f"  (wanted {want!r})"))

def hidden(*a, **kw):
    kw["x"], kw["y"] = -4000, -4000; w = real(*a, **kw)
    def checks():
        J = w.evaluate_js
        time.sleep(3)
        J("window.cspErrors = []; document.addEventListener('securitypolicyviolation', e => window.cspErrors.push(e.violatedDirective + ' ' + e.blockedURI))")
        check("page is the local file", w.get_current_url().startswith("file:///"), True)
        check("start order", names(), "1p1 1p2 1p3 B 2p1 2p2 2p3")
        check("captions", J("[...document.querySelectorAll('.thumb .cap')].map(c => c.textContent).join(' ')"), "p1 p2 p3 Blank p1 p2 p3")
        check("dividers", J("[...document.querySelectorAll('.section b')].map(b => b.textContent).join('|')"), "Lab 1|Blank page|Lab 2")
        check("all thumbnails loaded", J("[...document.querySelectorAll('.thumb img')].every(i => i.naturalWidth > 0)"), True)
        t = time.perf_counter()
        J("""(() => { const t = document.querySelectorAll('.thumb'); const dt = new DataTransfer();
          t[0].dispatchEvent(new DragEvent('dragstart', {bubbles:true, cancelable:true, dataTransfer: dt}));
          for (let i = 0; i < 150; i++) { const r = t[i % t.length].getBoundingClientRect();
            t[i % t.length].dispatchEvent(new DragEvent('dragover', {bubbles:true, cancelable:true, dataTransfer: dt, clientX: r.left+5, clientY: r.top+5})); }
          t[0].dispatchEvent(new DragEvent('dragend', {bubbles:true, dataTransfer: dt})); return 1; })()""")
        check("150 drag moves fast (<1 s)", time.perf_counter() - t < 1, True)
        check("drag not cancelled", J(DRAG + "(0, 2, true)"), False); time.sleep(1.2)
        check("p1 dropped after p3", names(), "1p2 1p3 1p1 B 2p1 2p2 2p3")
        J(DRAG + "(3, 0, false)"); time.sleep(1.2)
        check("blank dragged to front", names(), "B 1p2 1p3 1p1 2p1 2p2 2p3")
        J("(() => { const t = document.querySelectorAll('.thumb'); t[4].click(); t[5].dispatchEvent(new MouseEvent('click', {bubbles:true, ctrlKey:true})); })()")
        time.sleep(0.3)
        J(DRAG + "(4, 6, true)"); time.sleep(1.2)
        check("2 selected pages dragged to end", names(), "B 1p2 1p3 1p1 2p3 2p1 2p2")
        J("document.querySelectorAll('.thumb')[2].querySelectorAll('.acts button')[1].click()"); time.sleep(1.2)
        check("hover rotate-right on page 3 only", names(), "B 1p2 1p3@90 1p1 2p3 2p1 2p2")
        J("document.querySelectorAll('.thumb')[2].querySelectorAll('.acts button')[0].click()"); time.sleep(1.2)
        check("hover rotate-left undoes it", names(), "B 1p2 1p3 1p1 2p3 2p1 2p2")
        J("document.querySelectorAll('.thumb')[4].querySelectorAll('.acts button')[2].click()"); time.sleep(1.2)
        check("hover delete removes page 5 only", names(), "B 1p2 1p3 1p1 2p1 2p2")
        J("document.querySelector('[data-act=undo]').click()"); time.sleep(1.2)
        check("undo brings it back", names(), "B 1p2 1p3 1p1 2p3 2p1 2p2")
        check("hover click didn't open the viewer", J("document.getElementById('overlay').hidden"), True)
        J("document.getElementById('gotoInput').value='5'; document.getElementById('gotoForm').requestSubmit()"); time.sleep(0.4)
        check("go to page 5 selects it", J("[...document.querySelectorAll('.thumb.sel')].map(t => +t.dataset.pos + 1)"), [5])
        J("document.getElementById('sizeSlider').value='3'; document.getElementById('sizeSlider').dispatchEvent(new Event('input'))"); time.sleep(1.5)
        check("large size: wider tiles, sharper thumbs", J("[getComputedStyle(document.documentElement).getPropertyValue('--thumb-w').trim(), document.querySelector('.thumb img').dataset.src.includes('w=320')]"), ["220px", True])
        J("document.getElementById('sizeSlider').value='1'; document.getElementById('sizeSlider').dispatchEvent(new Event('input'))"); time.sleep(1)
        check("small size", J("getComputedStyle(document.documentElement).getPropertyValue('--thumb-w').trim()"), "110px")
        check("status bar", J("document.getElementById('stPages').textContent + ' | ' + document.getElementById('stFiles').textContent"), "7 pages | 2 PDF files")
        J("document.querySelectorAll('.thumb')[1].dispatchEvent(new MouseEvent('dblclick', {bubbles:true}))"); time.sleep(0.6)
        J("document.dispatchEvent(new KeyboardEvent('keydown', {key:'ArrowRight', bubbles:true}))"); time.sleep(0.4)
        check("viewer + arrow key", J("document.getElementById('previewLabel').textContent"), "Page 3 of 7 · Lab 1 p3")
        J("document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}))"); time.sleep(0.3)
        J("document.querySelector('[data-tab=overview]').click()"); time.sleep(3)
        check("overview pages", J("document.querySelectorAll('#ovPages .ov-page').length"), 7)
        check("overview images load", J("[...document.querySelectorAll('#ovPages img')].slice(0,2).every(i => i.naturalWidth > 0)"), True)
        J("document.querySelector('[data-tab=arrange]').click()"); time.sleep(0.5)
        check("internal drops never sent to Python", calls["n"], 0)
        check("Explorer drop hook installed", getattr(state, "drop_ready", None), True)
        out = os.path.join(tmp, "Manual.pdf")
        r = state.do_export(out)
        check("export + fidelity", (r["page_count"], r["fidelity"]["ok"]), (7, True))
        J("document.querySelectorAll('.thumb')[0].click()"); time.sleep(0.3)
        J("document.querySelector('[data-act=contents]').click()"); time.sleep(1.5)
        check("Contents page added after the selected page", names(), "B C 1p2 1p3 1p1 2p3 2p1 2p2")
        check("its tile says Contents", J("document.querySelectorAll('.thumb')[1].querySelector('.tag').textContent"), "Contents")
        time.sleep(1)
        check("its thumbnail shows", J("document.querySelectorAll('.thumb img')[1].naturalWidth > 0"), True)
        J("document.querySelector('[data-act=contents]').click()"); time.sleep(1.2)
        check("a second one is refused with a message", ("already has a contents page" in J("document.getElementById('toast').textContent"), names()), (True, "B C 1p2 1p3 1p1 2p3 2p1 2p2"))
        r = state.do_export(os.path.join(tmp, "Manual2.pdf"))
        check("export with contents page", (r["page_count"], r["fidelity"]["ok"]), (8, True))
        J("""(() => { const li = document.querySelectorAll('#items li'); const lab1 = [...li].find(l => l.querySelector('input.title').value === 'Lab 1');
          const dt = new DataTransfer(); lab1.dispatchEvent(new DragEvent('dragstart', {bubbles:true, cancelable:true, dataTransfer: dt}));
          const panel = document.querySelector('.files'); const r = panel.getBoundingClientRect();
          panel.dispatchEvent(new DragEvent('dragover', {bubbles:true, cancelable:true, dataTransfer: dt, clientX: r.left + 20, clientY: r.bottom - 20}));
          panel.dispatchEvent(new DragEvent('drop', {bubbles:true, cancelable:true, dataTransfer: dt, clientX: r.left + 20, clientY: r.bottom - 20})); })()""")
        time.sleep(1.2)
        check("file dropped below the last one goes to the end", names(), "B C 2p3 2p1 2p2 1p2 1p3 1p1")
        check("that drop never reached Python", calls["n"], 0)
        state.project_new(); time.sleep(6)
        check("empty drop zone shows", J("!document.getElementById('gridEmpty').hidden"), True)
        state.add([BIG], None); t = time.perf_counter(); J("refresh(true)")
        while time.perf_counter() - t < 20 and not J("(() => { const i = [...document.querySelectorAll('.thumb img')]; return i.length === 120 && i.slice(0, 30).every(x => x.naturalWidth > 0); })()"):
            time.sleep(0.1)
        took = time.perf_counter() - t
        check(f"120-page file: first screens of thumbnails in {took:.1f} s (<6 s)", took < 6, True)
        J("document.querySelector('#grid').lastElementChild.scrollIntoView()"); t = time.perf_counter()
        while time.perf_counter() - t < 15 and not J("[...document.querySelectorAll('.thumb img')].slice(-10).every(x => x.naturalWidth > 0)"):
            time.sleep(0.1)
        check(f"scrolled to the end: last thumbnails in {time.perf_counter() - t:.1f} s (<4 s)", time.perf_counter() - t < 4, True)
        check("no page-security (CSP) errors", J("window.cspErrors"), [])
        net = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
        check("no network port opened by the app", [l for l in net.splitlines() if l.split()[-1:] == [str(os.getpid())]], [])
        w.destroy()
    w.events.loaded += lambda: threading.Thread(target=checks, daemon=True).start()
    return w

webview.create_window = hidden
desktop.run_window(state)
print("\n".join(res))
print(f"{sum(l.startswith('PASS') for l in res)}/{len(res)} passed")
