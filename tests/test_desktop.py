import unittest

from pdfmrg import desktop


class DropTests(unittest.TestCase):
    def test_paths_from_drop_event(self):
        ev = {"type": "drop", "dataTransfer": {"files": [
            {"name": "Lab 1.pdf", "pywebviewFullPath": "C:\\Users\\Some User\\Labs\\Lab 1.pdf"},
            {"name": "x.png", "pywebviewFullPath": "C:/Users/x.png"},
            {"name": "nopath.pdf"},
        ]}}
        self.assertEqual(desktop.paths_from_drop(ev),
                         ["C:\\Users\\Some User\\Labs\\Lab 1.pdf", "C:\\Users\\x.png"])

    def test_paths_from_empty_or_odd_event(self):
        self.assertEqual(desktop.paths_from_drop({}), [])
        self.assertEqual(desktop.paths_from_drop({"dataTransfer": {"files": None}}), [])

    def test_js_call_is_safe_json(self):
        js = desktop.js_drop_call(['C:\\a "quoted"\\b.pdf', "</script>.pdf"])
        self.assertTrue(js.startswith("window.onFilesDropped("))
        self.assertNotIn("</script>", js)
        self.assertIn('\\"quoted\\"', js)


class HookTests(unittest.TestCase):
    def test_install_retries_until_bridge_ready(self):
        attempts = []

        def attach():
            attempts.append(1)
            if len(attempts) < 3:
                raise TypeError("'NoneType' object is not iterable")  # bridge not ready yet
        self.assertTrue(desktop.install_with_retry(attach, tries=10, delay=0))
        self.assertEqual(len(attempts), 3)

    def test_install_gives_up(self):
        def attach():
            raise TypeError("never ready")
        self.assertFalse(desktop.install_with_retry(attach, tries=4, delay=0))


class OnlyDropHookTests(unittest.TestCase):
    def test_only_drop_is_forwarded_to_python(self):
        """Every forwarded event is serialised with the whole page; dragover would make dragging crawl."""
        hooked = []

        class Events:
            def __getattr__(self, name):
                class Slot:
                    def __iadd__(slot, handler):
                        hooked.append(name)
                        return slot
                return Slot()

            def __setattr__(self, name, value):
                pass

        class Doc:
            events = Events()

        class Dom:
            document = Doc()

        class Win:
            dom = Dom()

        desktop.install_drop_hook(Win(), lambda e: None, lambda fn, prevent_default, stop_propagation: fn)
        self.assertEqual(hooked, ["drop"])


if __name__ == "__main__":
    unittest.main()
