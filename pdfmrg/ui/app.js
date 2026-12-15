"use strict";
// PDF Merge UI: plain vanilla JS. All state lives in Python; this page renders /api/state.
// No server: every call goes through pywebview's bridge (window.pywebview.api.call).

const COLORS = ["#2f6fde", "#e0803a", "#2a9d6f", "#b546c2", "#d1495b", "#3aa6b9", "#8a6d3b", "#5c6bc0"];
const $ = (id) => document.getElementById(id);

let S = null;            // last /api/state
let lastJson = "";
let selected = new Set(); // output page positions
let anchor = null;        // for shift-select
let busy = false;

// ---------------------------------------------------------------- api
// pywebview adds window.pywebview.api once its bridge is ready (event "pywebviewready").
let bridgeReady = null;
function bridge() {
  const ok = () => window.pywebview && window.pywebview.api && window.pywebview.api.call;
  if (ok()) return Promise.resolve(window.pywebview.api);
  if (!bridgeReady) {
    bridgeReady = new Promise((resolve) => {
      const check = () => { if (ok()) { clearInterval(timer); resolve(window.pywebview.api); } };
      const timer = setInterval(check, 50);
      window.addEventListener("pywebviewready", check);
    });
  }
  return bridgeReady;
}

// body undefined = a read (state, images); an object = an action. Errors carry .status and .data.
async function api(path, body) {
  let r;
  try {
    r = await (await bridge()).call(path, body === undefined ? null : body);
  } catch (e) {
    r = null;
  }
  if (!r || typeof r.status !== "number") r = { status: 500, data: { error: "No answer from the app. Details are in the log file." } };
  const data = r.data || {};
  if (r.status >= 400) { const err = new Error(data.error || "Something went wrong."); err.status = r.status; err.data = data; throw err; }
  return data;
}

// ---------------------------------------------------------------- images (thumbnails, viewer, overview)
// Images come through the bridge as data: URLs. Like the browser did before: load only what is near the
// screen, at most 6 at a time, and keep recent ones so a re-render shows them at once.
const IMG_CACHE_MAX = 400;
const imgCache = new Map();          // path -> data URL, oldest first
const imgWaiting = [];               // [path, resolve, reject]
const imgPending = new Map();        // path -> promise (one request per path)
let imgActive = 0;

function fetchImage(path) {
  if (imgCache.has(path)) {
    const v = imgCache.get(path);
    imgCache.delete(path); imgCache.set(path, v); // most recent last
    return Promise.resolve(v);
  }
  if (imgPending.has(path)) return imgPending.get(path);
  const p = new Promise((resolve, reject) => { imgWaiting.push([path, resolve, reject]); pumpImages(); });
  imgPending.set(path, p);
  p.then(() => imgPending.delete(path), () => imgPending.delete(path));
  return p;
}
function pumpImages() {
  while (imgActive < 6 && imgWaiting.length) {
    const [path, resolve, reject] = imgWaiting.shift();
    imgActive++;
    api(path).then((d) => {
      if (!d || typeof d.image !== "string") throw new Error("no image");
      imgCache.set(path, d.image);
      while (imgCache.size > IMG_CACHE_MAX) imgCache.delete(imgCache.keys().next().value);
      resolve(d.image);
    }).catch(reject).finally(() => { imgActive--; pumpImages(); });
  }
}

// Show path in img now (if cached) or when it comes within ~1250 px of view, like loading="lazy" did.
// The pages scroll inside their own panel (.pages / .overview), so each panel gets its own observer:
// a page-level observer can't see ahead inside a scrolling panel and would load only what is on screen.
const lazyObservers = new Map(); // scroll panel -> IntersectionObserver
function lazyObserver(root) {
  if (!lazyObservers.has(root)) {
    lazyObservers.set(root, new IntersectionObserver((entries, obs) => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        obs.unobserve(e.target);
        loadInto(e.target, e.target.dataset.src);
      }
    }, { root, rootMargin: "1250px 0px" }));
  }
  return lazyObservers.get(root);
}
function setLazyImage(img, path, root, onFail) {
  img.dataset.src = path;
  img._onFail = onFail;
  if (imgCache.has(path)) { img.src = imgCache.get(path); return; }
  lazyObserver(root).observe(img);
}
function forgetImages(container) {
  for (const i of container.querySelectorAll("img")) {
    for (const obs of lazyObservers.values()) obs.unobserve(i);
    i.dataset.src = "";
  }
}
function loadInto(img, path) {
  img.dataset.src = path;
  if (imgCache.has(path)) { img.src = imgCache.get(path); return; }
  fetchImage(path).then((src) => { if (img.dataset.src === path) img.src = src; },
                        () => { if (img.dataset.src === path && img._onFail) img._onFail(); });
}

async function refresh(force) {
  let st;
  try { st = await api("/api/state"); } catch (e) { return; }
  const json = JSON.stringify(st);
  if (!force && json === lastJson) return;
  lastJson = json;
  S = st;
  render();
}

async function act(path, body, opts = {}) {
  if (busy) return null;
  busy = true;
  setButtons();
  if (opts.busyMsg) showDialog("dlgBusy", opts.busyMsg);
  try {
    const res = await api(path, body);
    await refresh(true);
    return res;
  } catch (e) {
    if (opts.onError && opts.onError(e)) return null;
    toast(e.message, true);
    await refresh(true);
    return null;
  } finally {
    busy = false;
    if (opts.busyMsg) closeDialog("dlgBusy");
    setButtons();
  }
}

// ---------------------------------------------------------------- render
function itemColor(id) {
  const ids = Object.keys(itemsById());
  return COLORS[ids.indexOf(id) % COLORS.length];
}
function itemsById() {
  const m = {};
  for (const it of S.project.items) m[it.id] = it;
  return m;
}
function statusById() {
  const m = {};
  for (const s of S.sources) m[s.item_id] = s;
  return m;
}
const BADGE = { missing: "Missing", locked: "Locked", pages_changed: "Pages changed", changed: "Updated" };

function render() {
  const items = itemsById();
  const status = statusById();
  if (document.activeElement !== $("projName")) $("projName").value = S.project.name;
  document.title = S.project.name ? `${S.project.name} · PDF Merge` : "PDF Merge";

  // files list, in order of first appearance in the manual, then unused items
  const order = [];
  for (const r of S.project.pages) if (!order.includes(r.item_id)) order.push(r.item_id);
  for (const id of Object.keys(items)) if (!order.includes(id)) order.push(id);
  const ol = $("items");
  ol.replaceChildren();
  for (const id of order) {
    const it = items[id];
    const st = status[id] || { state: "ok" };
    const li = document.createElement("li");
    li.draggable = true;
    li.dataset.item = id;
    const band = el("span", "band"); band.style.background = itemColor(id);
    const cb = el("input"); cb.type = "checkbox"; cb.checked = it.bookmark_on; cb.title = "Show as a bookmark in the PDF";
    cb.onchange = () => act("/api/op", { op: "set_bookmark", item_id: id, on: cb.checked });
    const title = el("input", "title"); title.value = it.bookmark_title; title.maxLength = 200;
    title.title = it.path || "Blank page";
    title.onchange = () => act("/api/op", { op: "rename_bookmark", item_id: id, title: title.value });
    title.onkeydown = (e) => { if (e.key === "Enter") title.blur(); e.stopPropagation(); };
    const x = el("button", "x", "✕"); x.title = "Remove this file and its pages";
    x.onclick = () => act("/api/op", { op: "remove_item", item_id: id });
    const used = S.project.pages.filter((r) => r.item_id === id).length;
    const meta = el("div", "meta", `${KIND_LABEL[it.kind] || "PDF"} · ${used} of ${it.page_count} page${it.page_count === 1 ? "" : "s"} used`);
    if (BADGE[st.state]) {
      const b = el("span", `badge ${st.state}`, BADGE[st.state]);
      if (st.state === "pages_changed") b.title = `Had ${st.old_pages} pages, now ${st.new_pages}. Click Reload to use the new version.`;
      if (st.state === "changed") b.title = "The file changed on disk; the new version will be used.";
      meta.append(b);
      if (st.state === "pages_changed") { const l = el("button", "link", "Reload"); l.title = "Use the new version: all its pages go where this file's pages were"; l.onclick = () => act("/api/reload", { item_id: id }); meta.append(l); }
      if (st.state === "missing") { const l = el("button", "link", "Locate…"); l.onclick = () => act("/api/relocate", { item_id: id }, { busyMsg: "Pick the file in the window that opened…" }); meta.append(l); }
      if (st.state === "locked") { const l = el("button", "link", "Unlock…"); l.onclick = () => askPassword({ path: it.path, message: `${baseName(it.path)} is locked with a password.` }, true); meta.append(l); }
    }
    li.append(band, cb, title, x, meta);
    li.ondragstart = (e) => { e.dataTransfer.setData("text/x-item", id); e.dataTransfer.effectAllowed = "move"; };
    li.ondragover = (e) => { if (e.dataTransfer.types.includes("text/x-item")) e.preventDefault(); };
    li.ondrop = (e) => {
      const src = e.dataTransfer.getData("text/x-item");
      if (!src) return;
      e.preventDefault();
      e.stopPropagation(); // internal move: keep it away from the app window's file-drop hook
      const to = S.project.pages.findIndex((r) => r.item_id === id);
      if (src !== id && to >= 0) act("/api/op", { op: "move_item", item_id: src, to });
    };
    ol.append(li);
  }
  $("itemsEmpty").hidden = order.length > 0;

  // page grid
  const grid = $("grid");
  forgetImages(grid);
  grid.replaceChildren();
  const pages = S.project.pages;
  selected = new Set([...selected].filter((p) => p < pages.length));
  let prevItem = null;
  pages.forEach((r, pos) => {
    const it = items[r.item_id];
    if (r.item_id !== prevItem) {
      // chapter divider: "Report · 8 pages" for each run of one file's pages
      let n = 0;
      for (let k = pos; k < pages.length && pages[k].item_id === r.item_id; k++) n++;
      const sec = el("div", "section");
      const dot = el("span", "dot"); dot.style.background = itemColor(r.item_id);
      sec.append(dot, el("b", "", it.kind === "blank" ? "Blank page" : it.bookmark_title || KIND_LABEL[it.kind] || ""),
                 document.createTextNode(`· ${n} page${n === 1 ? "" : "s"}`));
      grid.append(sec);
      prevItem = r.item_id;
    }
    const d = el("div", "thumb" + (selected.has(pos) ? " sel" : ""));
    d.draggable = true;
    d.dataset.pos = pos;
    const band = el("span", "band"); band.style.background = itemColor(r.item_id);
    const img = el("img");
    img.draggable = false; // drag the whole tile; pywebview cancels drags that start on an <img>
    img.alt = `Page ${pos + 1}`;
    img.onerror = () => d.classList.add("bad");
    setLazyImage(img, thumbUrl(it, r, thumbRenderWidth()), $("arrangeView").querySelector(".pages"), () => d.classList.add("bad"));
    const sheet = el("div", "sheet");
    sheet.append(img, el("span", "num", String(pos + 1)));
    if (it.kind !== "pdf") sheet.append(el("span", "tag", KIND_LABEL[it.kind]));
    if (r.rotation) sheet.append(el("span", "rot", `↻ ${r.rotation}°`));
    // the divider above names the file, so the caption only needs the page within it
    const cap = el("div", "cap", it.kind === "pdf" ? `p${r.index + 1}` : KIND_LABEL[it.kind]);
    cap.title = it.kind === "pdf" ? `${it.bookmark_title} · page ${r.index + 1}` : it.bookmark_title;
    // hover actions for this one page (no need to select first)
    const acts = el("div", "acts");
    const act1 = (icon, title, fn, cls) => {
      const b = el("button", cls || "");
      b.title = title;
      b.innerHTML = `<svg class="ic"><use href="#i-${icon}"/></svg>`;
      b.onclick = (e) => { e.stopPropagation(); fn(); };
      b.ondblclick = (e) => e.stopPropagation();
      return b;
    };
    acts.append(
      act1("rotl", "Rotate left", () => act("/api/op", { op: "rotate_pages", positions: [pos], delta: 270 })),
      act1("rotr", "Rotate right", () => act("/api/op", { op: "rotate_pages", positions: [pos], delta: 90 })),
      act1("del", "Delete this page", () => { selected.delete(pos); act("/api/op", { op: "delete_pages", positions: [pos] }); }, "danger"),
    );
    d.append(band, sheet, cap, acts);
    d.onclick = (e) => select(pos, e);
    d.ondblclick = () => preview(pos);
    d.ondragstart = (e) => {
      if (!selected.has(pos)) { selected = new Set([pos]); markSelection(); }
      e.dataTransfer.setData("text/x-pages", JSON.stringify([...selected]));
      e.dataTransfer.effectAllowed = "move";
    };
    d.ondragover = (e) => {
      const t = e.dataTransfer.types;
      if (!t.includes("text/x-pages") && !t.includes("text/x-item")) return;
      e.preventDefault();
      const box = d.getBoundingClientRect(); // the tile itself, not the img/caption under the cursor
      const after = e.clientX > box.left + box.width / 2;
      d.classList.toggle("drop-after", after);
      d.classList.toggle("drop-before", !after);
    };
    d.ondragleave = () => d.classList.remove("drop-after", "drop-before");
    d.ondrop = (e) => {
      const after = d.classList.contains("drop-after");
      d.classList.remove("drop-after", "drop-before");
      const to = pos + (after ? 1 : 0);
      const ps = e.dataTransfer.getData("text/x-pages");
      const itm = e.dataTransfer.getData("text/x-item");
      if (!ps && !itm) return;
      e.preventDefault();
      e.stopPropagation(); // internal move: keep it away from the app window's file-drop hook
      if (ps) {
        const moving = JSON.parse(ps);
        const newStart = to - moving.filter((p) => p < to).length;
        selected = new Set(moving.map((_, k) => newStart + k));
        act("/api/op", { op: "move_pages", positions: moving, to });
      } else {
        act("/api/op", { op: "move_item", item_id: itm, to });
      }
    };
    grid.append(d);
  });
  $("gridEmpty").hidden = pages.length > 0;
  renderStatus();
  $("pageCount").textContent = pages.length ? `${pages.length} page${pages.length === 1 ? "" : "s"}${selected.size ? ` · ${selected.size} selected` : ""}` : "";
  setButtons();
  if (tab === "overview") buildOverview(false);
}

const SIZES = { 1: 110, 2: 150, 3: 220 };
function thumbRenderWidth() { return thumbSize() >= 3 ? 320 : 180; }
function thumbSize() {
  let v = 2;
  try { v = parseInt(localStorage.getItem("thumbSize") || "2", 10) || 2; } catch (e) { /* storage off */ }
  return Math.max(1, Math.min(3, v));
}
function applySize(v, rerender) {
  document.documentElement.style.setProperty("--thumb-w", SIZES[v] + "px");
  try { localStorage.setItem("thumbSize", String(v)); } catch (e) { /* storage off */ }
  if (rerender && S) render();
}

function renderStatus() {
  const n = S.project.pages.length;
  const files = S.project.items.filter((i) => i.kind === "pdf").length;
  const changed = S.sources.filter((x) => x.state !== "ok").length;
  $("stPages").textContent = n ? `${n} page${n === 1 ? "" : "s"}` : "";
  $("stFiles").textContent = files ? `${files} PDF file${files === 1 ? "" : "s"}${changed ? ` · ${changed} need attention` : ""}` : "";
  $("stSaved").textContent = S.project_path ? `Project: ${baseName(S.project_path)}` : (n ? "Not saved as a project yet (autosaved)" : "");
}

const KIND_LABEL = { pdf: "PDF", image: "Image", blank: "Blank", toc: "Contents" };

// The contents page is drawn from the current order, titles and page numbers: its picture changes with them.
function contentsKey() {
  const s = JSON.stringify([S.project.pages.map((r) => r.item_id),
    S.project.items.map((i) => [i.id, i.bookmark_title, i.bookmark_on]), S.project.page_numbers]);
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

function thumbUrl(it, r, w) {
  const v = it.kind === "toc" ? contentsKey() : (it.sha256 || it.id).slice(0, 12);
  return `/api/thumb?item=${encodeURIComponent(it.id)}&index=${r.index}&rot=${r.rotation}&w=${w}&v=${v}`;
}

function markSelection() {
  document.querySelectorAll(".thumb").forEach((d) => d.classList.toggle("sel", selected.has(+d.dataset.pos)));
  const n = S.project.pages.length;
  $("pageCount").textContent = n ? `${n} page${n === 1 ? "" : "s"}${selected.size ? ` · ${selected.size} selected` : ""}` : "";
  setButtons();
}

function select(pos, e) {
  if (e.shiftKey && anchor !== null) {
    const [a, b] = [Math.min(anchor, pos), Math.max(anchor, pos)];
    if (!e.ctrlKey) selected.clear();
    for (let i = a; i <= b; i++) selected.add(i);
  } else if (e.ctrlKey) {
    selected.has(pos) ? selected.delete(pos) : selected.add(pos);
    anchor = pos;
  } else {
    selected = new Set([pos]);
    anchor = pos;
  }
  markSelection();
}

function setButtons() {
  const has = S && selected.size > 0;
  for (const b of document.querySelectorAll("[data-act]")) {
    const a = b.dataset.act;
    let off = busy;
    if (["rotl", "rotr", "del"].includes(a)) off = off || !has || tab !== "arrange";
    if (a === "undo") off = off || !(S && S.can_undo);
    if (a === "redo") off = off || !(S && S.can_redo);
    if (a === "export") off = off || !(S && S.project.pages.length);
    b.disabled = off;
  }
}

// ---------------------------------------------------------------- actions
const ACTIONS = {
  new: () => { if (!S.project.pages.length || confirm("Start a new, empty project? Save the current one first if you want to keep it.")) act("/api/project/new", {}); },
  open: () => {
    if (!S.project_path && S.project.pages.length &&
        !confirm("This project hasn't been saved. Open another one anyway? (A backup copy is kept.)")) return;
    act("/api/project/open", {}, { busyMsg: "Pick the project in the window that opened…" });
  },
  save: () => act("/api/project/save", {}, { busyMsg: "Saving…" }).then((r) => r && r.path && toast(`Saved to ${r.path}`)),
  saveas: () => act("/api/project/save-as", {}, { busyMsg: "Choose where to save in the window that opened…" }).then((r) => r && r.path && toast(`Saved to ${r.path}`)),
  add: () => addFiles({}),
  contents: () => {
    const at = selected.size ? Math.max(...selected) + 1 : 0;   // default: before everything; drag it after the title page
    act("/api/contents", { at });
  },
  blank: () => {
    const at = selected.size ? Math.max(...selected) + 1 : S.project.pages.length;
    act("/api/blank", { at });
  },
  rotl: () => act("/api/op", { op: "rotate_pages", positions: [...selected], delta: 270 }),
  rotr: () => act("/api/op", { op: "rotate_pages", positions: [...selected], delta: 90 }),
  del: () => { const ps = [...selected]; selected.clear(); act("/api/op", { op: "delete_pages", positions: ps }); },
  undo: () => act("/api/op", { op: "undo" }),
  redo: () => act("/api/op", { op: "redo" }),
  numbers: openNumbers,
  export: doExport,
};

async function addFiles(body) {
  if (selected.size) body.at = Math.max(...selected) + 1;
  const res = await act("/api/add", body, { busyMsg: body.paths ? "Adding files…" : "Choose files in the window that opened…" });
  if (!res || res.cancelled) return;
  const plain = res.errors.filter((e) => !e.needs_password);
  if (plain.length) toast(plain.map((e) => `${baseName(e.path)}: ${e.message}`).join("  ·  "), true);
  for (const e of res.errors.filter((e) => e.needs_password)) await askPassword({ path: e.path, message: e.message, at: body.at }, false);
}

function askPassword(err, unlockOnly) {
  return new Promise((resolve) => {
    $("pwMsg").textContent = err.message;
    $("pwInput").value = "";
    showDialog("dlgPassword");
    $("pwInput").focus();
    const form = $("dlgPassword");
    form.onsubmit = async (ev) => {
      ev.preventDefault();
      const pw = $("pwInput").value;
      closeDialog("dlgPassword");
      if (unlockOnly) {
        const r = await act("/api/unlock", { path: err.path, password: pw });
        if (!r) { /* message already shown */ }
        resolve();
        return;
      }
      const body = { path: err.path, password: pw };
      if (err.at !== undefined) body.at = err.at;
      const r = await act("/api/password", body);
      if (r && r.errors.length && r.errors[0].needs_password) await askPassword({ ...err, message: r.errors[0].message }, false);
      resolve();
    };
    form.querySelector("[data-close]").onclick = () => { closeDialog("dlgPassword"); resolve(); };
  });
}

function openNumbers() {
  const pn = S.project.page_numbers;
  $("pnEnabled").checked = pn.enabled;
  $("pnPosition").value = pn.position;
  $("pnFmt").value = pn.fmt;
  $("pnSkip").value = pn.skip_first;
  $("pnStart").value = pn.start;
  showDialog("dlgNumbers");
  $("dlgNumbers").onsubmit = async (ev) => {
    ev.preventDefault();
    closeDialog("dlgNumbers");
    await act("/api/page-numbers", {
      enabled: $("pnEnabled").checked, position: $("pnPosition").value, fmt: $("pnFmt").value,
      skip_first: clampInt($("pnSkip").value), start: clampInt($("pnStart").value),
    });
  };
}

async function doExport() {
  const res = await act("/api/export", {}, {
    busyMsg: "Exporting and checking every page…",
    onError: (e) => {
      if (e.status === 409 && e.data && e.data.needs_password) {
        askPassword({ path: e.data.path, message: e.data.error + " Unlock it, then export again." }, true);
        return true;
      }
      if (e.status === 409 && e.data && e.data.statuses) {
        toast(e.message + " See the marked files on the left.", true);
        return false;
      }
      return false;
    },
  });
  if (!res || res.cancelled) return;
  $("exTitle").textContent = `Exported ${res.page_count} pages`;
  $("exPath").textContent = res.path;
  const f = res.fidelity;
  $("exCheck").textContent = f ? (f.ok ? "✓ " : "⚠ ") + f.summary : "";
  $("exCheck").className = f && f.ok ? "ok" : "bad";
  const ul = $("exWarnings");
  ul.replaceChildren(...res.warnings.map((w) => el("li", "", w)));
  $("exOpen").onclick = () => { api("/api/open-output", { path: res.path }).catch((e) => toast(e.message, true)); closeDialog("dlgExport"); };
  showDialog("dlgExport");
}

// ---------------------------------------------------------------- page viewer (◀ ▶, ← →, Esc)
let viewer = null; // { count, src(i), label(i), i }

function openViewer(v) {
  viewer = v;
  showViewerPage();
  showDialog("dlgPreview");
}
function showViewerPage() {
  const v = viewer;
  loadInto($("previewImg"), v.src(v.i));
  $("previewLabel").textContent = `Page ${v.i + 1} of ${v.count} · ${v.label(v.i)}`;
  $("vPrev").disabled = v.i === 0;
  $("vNext").disabled = v.i >= v.count - 1;
}
function stepViewer(d) {
  if (!viewer) return;
  const i = Math.max(0, Math.min(viewer.count - 1, viewer.i + d));
  if (i !== viewer.i) { viewer.i = i; showViewerPage(); }
}

function preview(pos) {
  openViewer({
    count: S.project.pages.length, i: pos,
    src: (i) => { const r = S.project.pages[i]; return thumbUrl(itemsById()[r.item_id], r, 900); },
    label: (i) => { const r = S.project.pages[i]; return `${itemsById()[r.item_id].bookmark_title} p${r.index + 1}`; },
  });
}

// ---------------------------------------------------------------- go to page (numbers of the final manual)
function flash(node) {
  node.classList.add("flash");
  setTimeout(() => node.classList.remove("flash"), 1200);
}

function goToPage(n) {
  const total = tab === "overview" ? ov.pages : S.project.pages.length;
  if (!total) { toast("There are no pages yet."); return false; }
  if (!Number.isInteger(n) || n < 1 || n > total) {
    toast(`Type a page number from 1 to ${total}.`, true);
    return false;
  }
  if (tab === "overview") {
    const node = $("ovPages").children[n - 1];
    if (node) { node.scrollIntoView({ block: "start" }); flash(node); }
  } else {
    selected = new Set([n - 1]);
    anchor = n - 1;
    markSelection();
    const node = document.querySelector(`.thumb[data-pos="${n - 1}"]`);
    if (node) { node.scrollIntoView({ block: "center" }); flash(node); }
  }
  return true;
}

// ---------------------------------------------------------------- overview tab
let tab = "arrange";
let ov = { key: null, version: 0, pages: 0 };
let ovBuilding = false, ovPending = false;

function setTab(name) {
  tab = name;
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $("arrangeView").hidden = name !== "arrange";
  $("overviewView").hidden = name !== "overview";
  if (name === "overview") buildOverview(false);
}

function projectKey() {
  return JSON.stringify([S.project, S.sources.map((x) => x.state)]);
}

async function buildOverview(force) {
  if (!S) return;
  if (ovBuilding) { ovPending = true; return; }
  const key = projectKey();
  if (!force && key === ov.key) return;
  ovBuilding = true;
  $("ovInfo").textContent = "Building the preview…";
  $("ovRefresh").disabled = true;
  try {
    const r = await api("/api/preview", {});
    ov = { key, version: r.version, pages: r.page_count };
    renderOverview();
  } catch (e) {
    ov.key = null;
    forgetImages($("ovPages"));
    $("ovPages").replaceChildren();
    $("ovInfo").textContent = e.message;
  } finally {
    $("ovRefresh").disabled = false;
    ovBuilding = false;
    if (ovPending) { ovPending = false; if (tab === "overview") buildOverview(false); }
  }
}

function ovUrl(n, w) {
  return `/api/preview-page?n=${n}&w=${w}&v=${ov.version}`;
}

function renderOverview() {
  $("ovInfo").textContent = ov.pages
    ? `The finished document, exactly as Export will write it · ${ov.pages} page${ov.pages === 1 ? "" : "s"}`
    : "";
  $("ovEmpty").hidden = ov.pages > 0;
  const box = $("ovPages");
  forgetImages(box);
  box.replaceChildren();
  for (let n = 1; n <= ov.pages; n++) {
    const d = el("div", "ov-page");
    const img = el("img");
    img.alt = `Page ${n}`;
    setLazyImage(img, ovUrl(n, 760), $("overviewView"));
    d.append(img, el("span", "", `Page ${n} of ${ov.pages}`));
    d.ondblclick = d.onclick = () => openViewer({
      count: ov.pages, i: n - 1, src: (i) => ovUrl(i + 1, 1100), label: () => "Overview",
    });
    box.append(d);
  }
}

// ---------------------------------------------------------------- helpers
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function baseName(p) { return (p || "").split(/[\\/]/).pop(); }
function clampInt(v) { const n = parseInt(v, 10); return Number.isFinite(n) ? Math.max(0, Math.min(9999, n)) : 0; }

let toastTimer = null;
function toast(msg, isError) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), isError ? 9000 : 4000);
}

function showDialog(id, msg) {
  if (id === "dlgBusy" && msg) $("busyMsg").textContent = msg;
  for (const d of document.querySelectorAll(".dialog")) d.hidden = d.id !== id;
  $("overlay").hidden = false;
}
function closeDialog(id) {
  $(id).hidden = true;
  if ([...document.querySelectorAll(".dialog")].every((d) => d.hidden)) $("overlay").hidden = true;
}

// ---------------------------------------------------------------- wiring
document.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => ACTIONS[b.dataset.act]()));
document.querySelectorAll("#dlgPreview [data-close], #dlgNumbers [data-close], #dlgExport [data-close]").forEach(
  (b) => (b.onclick = () => closeDialog(b.closest(".dialog").id)));
$("overlay").onclick = (e) => { if (e.target === $("overlay") && !$("dlgPreview").hidden) closeDialog("dlgPreview"); };
$("projName").onchange = () => act("/api/op", { op: "rename_project", name: $("projName").value });
// Dropping a file in the file list below the last one moves its pages to the end of the manual.
$("items").closest(".files").addEventListener("dragover", (e) => { if (e.dataTransfer.types.includes("text/x-item")) e.preventDefault(); });
$("items").closest(".files").addEventListener("drop", (e) => {
  const src = e.dataTransfer.getData("text/x-item");
  if (!src) return;
  e.preventDefault();
  e.stopPropagation(); // internal move: keep it away from the app window's file-drop hook
  act("/api/op", { op: "move_item", item_id: src, to: S.project.pages.length });
});
$("projName").onkeydown = (e) => { if (e.key === "Enter") e.target.blur(); };
$("grid").onclick = (e) => { if (e.target === $("grid")) { selected.clear(); markSelection(); } };

document.addEventListener("keydown", (e) => {
  if (!$("overlay").hidden) {
    if (!$("dlgPreview").hidden) {
      if (e.target === $("vGotoInput") && e.key !== "Escape") return;
      if (e.key === "Escape") closeDialog("dlgPreview");
      else if (e.key === "ArrowLeft") { e.preventDefault(); stepViewer(-1); }
      else if (e.key === "ArrowRight") { e.preventDefault(); stepViewer(1); }
    }
    return;
  }
  if (e.target.tagName === "INPUT") return;
  const k = e.key.toLowerCase();
  if (e.key === "Delete" && selected.size) ACTIONS.del();
  else if (e.ctrlKey && k === "z") { e.preventDefault(); ACTIONS.undo(); }
  else if (e.ctrlKey && k === "y") { e.preventDefault(); ACTIONS.redo(); }
  else if (e.ctrlKey && k === "s") { e.preventDefault(); ACTIONS.save(); }
  else if (e.ctrlKey && k === "g") { e.preventDefault(); $("gotoInput").focus(); $("gotoInput").select(); }
  else if (e.ctrlKey && k === "a") { e.preventDefault(); selected = new Set(S.project.pages.map((_, i) => i)); markSelection(); }
  else if (e.key === "Escape") { selected.clear(); markSelection(); }
});

// Files dragged in from Explorer: a web page can't see their real location, which the project needs.
document.addEventListener("dragover", (e) => { if (e.dataTransfer.types.includes("Files")) e.preventDefault(); });
document.addEventListener("drop", (e) => {
  if (!e.dataTransfer.types.includes("Files")) return;
  e.preventDefault();
  // In the app window, pywebview reads the real paths and calls window.onFilesDropped.
  if (!window.pywebview) toast("Use + Add files to add PDFs (the app needs to know where each file lives).");
});
window.onFilesDropped = (paths) => { if (!busy && paths && paths.length) addFiles({ paths }); };
document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => setTab(t.dataset.tab)));
$("ovRefresh").onclick = () => buildOverview(true);
$("vPrev").onclick = () => stepViewer(-1);
$("gotoForm").onsubmit = (e) => {
  e.preventDefault();
  if (goToPage(parseInt($("gotoInput").value, 10))) $("gotoInput").blur();
};
$("vGotoForm").onsubmit = (e) => {
  e.preventDefault();
  const n = parseInt($("vGotoInput").value, 10);
  if (!viewer || !Number.isInteger(n) || n < 1 || n > viewer.count) {
    toast(`Type a page number from 1 to ${viewer ? viewer.count : 0}.`, true);
    return;
  }
  viewer.i = n - 1;
  showViewerPage();
  $("vGotoInput").value = "";
  $("vGotoInput").blur();
};
$("vNext").onclick = () => stepViewer(1);

$("sizeSlider").value = String(thumbSize());
applySize(thumbSize(), false);
$("sizeSlider").oninput = () => applySize(parseInt($("sizeSlider").value, 10), true);
$("gridEmpty").onclick = () => ACTIONS.add();
refresh(true);
setInterval(() => { if (!busy && $("overlay").hidden) refresh(false); }, 5000);
