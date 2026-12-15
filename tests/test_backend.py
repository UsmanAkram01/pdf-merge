import base64
import json
import os
import unittest
from unittest import mock

import pymupdf

from pdfmrg import backend
from tests.fixtures import make_pdf, tempdir


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.a = str(make_pdf(self.tmp / "Lab 1.pdf", pages=2, text="A"))
        self.b = str(make_pdf(self.tmp / "Lab 2.pdf", pages=1, text="B"))
        self.start()

    def start(self):
        self.state = backend.AppState()
        self.bridge = backend.Bridge(self.state)

    def req(self, method, path, body=None):
        """Call the API exactly as the page does (window.pywebview.api.call), JSON round trip included."""
        if method == "POST" and body is None:
            body = {}
        r = json.loads(json.dumps(self.bridge.call(path, json.loads(json.dumps(body)) if method == "POST" else None)))
        data = r["data"]
        if isinstance(data, dict) and isinstance(data.get("image"), str):
            prefix = "data:image/png;base64,"
            self.assertTrue(data["image"].startswith(prefix))
            data = base64.b64decode(data["image"][len(prefix):])
        return r["status"], data

    def test_add_and_state(self):
        st, res = self.req("POST", "/api/add", {"paths": [self.a, self.b]})
        self.assertEqual((st, len(res["added"]), res["errors"]), (200, 2, []))
        st, s = self.req("GET", "/api/state")
        self.assertEqual(len(s["project"]["pages"]), 3)
        self.assertEqual([x["state"] for x in s["sources"]], ["ok", "ok"])

    def test_add_uses_dialog_when_no_paths(self):
        with mock.patch.object(backend.dialogs, "open_files", return_value=[self.a]):
            st, res = self.req("POST", "/api/add", {})
        self.assertEqual(len(res["added"]), 1)
        with mock.patch.object(backend.dialogs, "open_files", return_value=[]):
            st, res = self.req("POST", "/api/add", {})
        self.assertTrue(res["cancelled"])

    def test_add_docx_error_message(self):
        d = self.tmp / "Rubric.docx"
        d.write_bytes(b"")
        st, res = self.req("POST", "/api/add", {"paths": [str(d)]})
        self.assertEqual(res["errors"][0]["message"], "Save this as PDF in Word first (File → Save As → PDF).")

    def test_password_flow(self):
        lp = str(make_pdf(self.tmp / "locked.pdf", pages=1, password="pw"))
        st, res = self.req("POST", "/api/add", {"paths": [lp]})
        self.assertTrue(res["errors"][0]["needs_password"])
        st, res = self.req("POST", "/api/password", {"path": lp, "password": "bad"})
        self.assertTrue(res["errors"][0]["needs_password"])
        st, res = self.req("POST", "/api/password", {"path": lp, "password": "pw"})
        self.assertEqual(len(res["added"]), 1)
        saved = json.dumps(self.state.project.to_dict())
        self.assertNotIn('"pw"', saved)

    def test_unlock_existing_item_after_restart(self):
        lp = str(make_pdf(self.tmp / "locked.pdf", pages=1, password="pw"))
        self.req("POST", "/api/password", {"path": lp, "password": "pw"})
        self.state.passwords.clear()  # as after an app restart
        out = str(self.tmp / "o.pdf")
        st, res = self.req("POST", "/api/export", {"path": out})
        self.assertEqual((st, res.get("needs_password")), (409, True))
        self.assertEqual(self.req("POST", "/api/unlock", {"path": lp, "password": "nope"})[0], 400)
        st, _ = self.req("POST", "/api/unlock", {"path": lp, "password": "pw"})
        self.assertEqual(st, 200)
        self.assertEqual(len(self.state.project.pages), 1)
        self.assertEqual(self.req("POST", "/api/export", {"path": out})[0], 200)

    def test_ops_and_undo(self):
        self.req("POST", "/api/add", {"paths": [self.a, self.b]})
        self.req("POST", "/api/op", {"op": "move_pages", "positions": [2], "to": 0})
        self.req("POST", "/api/op", {"op": "rotate_pages", "positions": [0], "delta": 90})
        _, s = self.req("GET", "/api/state")
        self.assertEqual(s["project"]["pages"][0]["rotation"], 90)
        self.req("POST", "/api/op", {"op": "undo"})
        self.req("POST", "/api/op", {"op": "undo"})
        _, s = self.req("GET", "/api/state")
        self.assertEqual(s["project"]["pages"][0]["index"], 0)
        self.assertTrue(s["can_redo"])

    def test_bad_op_args_400(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        self.assertEqual(self.req("POST", "/api/op", {"op": "delete_pages", "positions": "x"})[0], 400)
        self.assertEqual(self.req("POST", "/api/op", {"op": "delete_pages", "positions": [99]})[0], 400)
        self.assertEqual(self.req("POST", "/api/op", {"op": "explode"})[0], 400)

    def test_blank_page_matches_neighbour(self):
        letter = str(make_pdf(self.tmp / "L.pdf", pages=1, size=pymupdf.paper_rect("letter")))
        self.req("POST", "/api/add", {"paths": [letter]})
        self.req("POST", "/api/blank", {"at": 1})
        it = [i for i in self.state.project.items.values() if i.kind == "blank"][0]
        self.assertEqual(it.blank_size, (612.0, 792.0))

    def test_page_numbers_validation(self):
        st, _ = self.req("POST", "/api/page-numbers", {"enabled": True, "position": "bottom-right"})
        self.assertEqual(st, 200)
        self.assertEqual(self.req("POST", "/api/page-numbers", {"position": "middle"})[0], 400)
        self.assertEqual(self.req("POST", "/api/page-numbers", {"fmt": "no number"})[0], 400)
        self.assertEqual(self.req("POST", "/api/page-numbers", {"start": 10 ** 9})[0], 400)

    def test_export_roundtrip(self):
        self.req("POST", "/api/add", {"paths": [self.a, self.b]})
        out = str(self.tmp / "out" / "Manual.pdf")
        os.makedirs(os.path.dirname(out))
        st, res = self.req("POST", "/api/export", {"path": out})
        self.assertEqual(st, 200, res)
        self.assertTrue(res["fidelity"]["ok"])
        self.assertEqual(res["page_count"], 3)
        self.assertTrue(os.path.exists(out))

    def test_export_blocked_409(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        make_pdf(self.a, pages=5)
        st, res = self.req("POST", "/api/export", {"path": str(self.tmp / "o.pdf")})
        self.assertEqual(st, 409)
        self.assertEqual(res["statuses"][0]["state"], "pages_changed")

    def test_reload_after_page_count_change(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        item_id = next(iter(self.state.project.items))
        make_pdf(self.a, pages=4, text="A2")
        _, s = self.req("GET", "/api/state")
        self.assertEqual(s["sources"][0]["state"], "pages_changed")
        st, _ = self.req("POST", "/api/reload", {"item_id": item_id})
        self.assertEqual(st, 200)
        _, s = self.req("GET", "/api/state")
        self.assertEqual((s["sources"][0]["state"], len(s["project"]["pages"])), ("ok", 4))
        out = str(self.tmp / "o.pdf")
        st, res = self.req("POST", "/api/export", {"path": out})
        self.assertEqual((st, res["page_count"]), (200, 4))

    def test_reload_missing_file_400(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        item_id = next(iter(self.state.project.items))
        os.remove(self.a)
        self.assertEqual(self.req("POST", "/api/reload", {"item_id": item_id})[0], 400)

    def test_thumb_png(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        item_id = next(iter(self.state.project.items))
        st, body = self.req("GET", f"/api/thumb?item={item_id}&index=1&rot=0")
        self.assertEqual(st, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))
        self.assertEqual(self.req("GET", "/api/thumb?item=nope&index=0&rot=0")[0], 404)

    def test_autosave_restored(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        again = backend.AppState()
        self.assertEqual(len(again.project.pages), 2)

    def test_project_save_open(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        pf = str(self.tmp / "m.pdfmrg.json")
        self.assertEqual(self.req("POST", "/api/project/save-as", {"path": pf})[0], 200)
        self.req("POST", "/api/project/new", {})
        self.assertEqual(len(self.state.project.pages), 0)
        self.req("POST", "/api/project/open", {"path": pf})
        self.assertEqual(len(self.state.project.pages), 2)
        _, s = self.req("GET", "/api/state")
        self.assertEqual(s["recent"][0], pf)

    def test_open_and_new_back_up_the_current_project(self):
        from pdfmrg.paths import data_dir
        self.req("POST", "/api/add", {"paths": [self.a]})
        self.req("POST", "/api/op", {"op": "rename_project", "name": "Unsaved work"})
        pf = str(self.tmp / "other.pdfmrg.json")
        from pdfmrg import projectfile
        from pdfmrg.model import Project
        projectfile.save(Project(name="Other"), pf)
        self.assertEqual(self.req("POST", "/api/project/open", {"path": pf})[0], 200)
        backups = sorted((data_dir() / "backups").glob("*.pdfmrg.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(projectfile.load(str(backups[0])).name, "Unsaved work")
        self.req("POST", "/api/add", {"paths": [self.b]})
        self.req("POST", "/api/project/new", {})
        self.assertEqual(len(list((data_dir() / "backups").glob("*.pdfmrg.json"))), 2)

    def test_empty_project_not_backed_up(self):
        from pdfmrg.paths import data_dir
        self.req("POST", "/api/project/new", {})
        self.assertEqual(list((data_dir() / "backups").glob("*")) if (data_dir() / "backups").exists() else [], [])

    def test_open_output_only_last_export(self):
        with mock.patch.object(backend.os, "startfile", create=True) as sf:
            st, _ = self.req("POST", "/api/open-output", {"path": self.a})
        self.assertEqual(st, 403)
        sf.assert_not_called()


    # -- bridge-only behaviour (no local server any more) -------------------------------------------
    def test_bridge_exposes_only_call_to_the_page(self):
        # pywebview (util.inject_pywebview) exposes every attribute not starting with "_", recursively
        self.assertEqual([n for n in dir(self.bridge) if not n.startswith("_")], ["call"])

    def test_unknown_path_404_and_non_dict_body_400(self):
        self.assertEqual(self.req("GET", "/api/nope")[0], 404)
        self.assertEqual(self.req("POST", "/api/nope", {})[0], 404)
        self.assertEqual(self.bridge.call("/api/add", [1, 2])["status"], 400)
        self.assertEqual(self.bridge.call("/api/add", "x")["status"], 400)
        self.assertEqual(self.bridge.call(42, None)["status"], 400)

    def test_unexpected_error_is_500_and_logged(self):
        with mock.patch.object(self.state, "snapshot", side_effect=RuntimeError("boom")), \
             mock.patch.object(backend.log, "exception") as logged:
            st, res = self.req("GET", "/api/state")
        self.assertEqual(st, 500)
        self.assertIn("log file", res["error"])
        logged.assert_called_once()

    def test_thumb_comes_back_as_png_data_url(self):
        self.req("POST", "/api/add", {"paths": [self.a]})
        item_id = next(iter(self.state.project.items))
        r = self.bridge.call(f"/api/thumb?item={item_id}&index=0&rot=0&w=120", None)
        self.assertEqual(r["status"], 200)
        self.assertTrue(r["data"]["image"].startswith("data:image/png;base64,"))
        png = base64.b64decode(r["data"]["image"].split(",", 1)[1])
        self.assertAlmostEqual(pymupdf.Pixmap(png).width, 120, delta=1)

    def test_bridge_refuses_any_page_but_the_app_ui(self):
        bridge = backend.Bridge(self.state, current_url=lambda: "https://example.com/")
        self.assertEqual(bridge.call("/api/state", None)["status"], 403)
        ok = backend.Bridge(self.state, current_url=lambda: backend.UI_URL)
        self.assertEqual(ok.call("/api/state", None)["status"], 200)

    def test_ui_page_check_accepts_how_windows_spells_the_address(self):
        path = str(backend.UI_DIR / "index.html")
        raw = "file:///" + path.replace("\\", "/")           # System.Uri.ToString(): spaces not escaped
        self.assertTrue(backend.is_ui_page(raw))
        self.assertTrue(backend.is_ui_page(raw.upper().replace("FILE:", "file:") + "?x=1#top"))
        self.assertTrue(backend.is_ui_page(backend.UI_URL))
        for bad in (None, "", "about:blank", "https://example.com/index.html",
                    "file:///C:/Users/x/Downloads/index.html", "file://server/share" + path[2:].replace("\\", "/")):
            self.assertFalse(backend.is_ui_page(bad), bad)

    def test_ui_never_uses_a_server(self):
        js = (backend.UI_DIR / "app.js").read_text(encoding="utf-8")
        html = (backend.UI_DIR / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("fetch(", js)
        self.assertNotIn("TOKEN", js)
        self.assertIn('http-equiv="Content-Security-Policy"', html)
        self.assertTrue(backend.UI_URL.startswith("file:///") and backend.UI_URL.endswith("/index.html"))


if __name__ == "__main__":
    unittest.main()
