import os
import unittest
import uuid

from pdfmrg import instance
from tests.fixtures import tempdir


class InstanceTests(unittest.TestCase):
    def setUp(self):
        tempdir(self)  # own data dir -> own lock name

    def test_second_copy_sees_the_first(self):
        name = f"Local\\pdfmrg-test-{uuid.uuid4().hex}"
        first = instance.acquire(name)
        self.assertIsNotNone(first)
        self.assertIsNone(instance.acquire(name))
        instance.release(first)
        again = instance.acquire(name)
        self.assertIsNotNone(again)
        instance.release(again)

    def test_lock_name_depends_on_data_dir(self):
        a = instance.lock_name()
        os.environ["PDFMRG_DATA_DIR"] = os.environ["PDFMRG_DATA_DIR"] + "-other"
        self.assertNotEqual(a, instance.lock_name())

    def test_pid_file_written_and_removed_only_by_owner(self):
        instance.write_pid()
        self.assertEqual(instance.read_pid(), os.getpid())
        instance.remove_pid(os.getpid() + 1)  # someone else's
        self.assertEqual(instance.read_pid(), os.getpid())
        instance.remove_pid(os.getpid())
        self.assertIsNone(instance.read_pid())

    def test_old_server_instance_file_is_harmless(self):
        (instance.pid_file()).write_text('{"port": 123, "token": "x", "mode": "app"}', encoding="utf-8")
        self.assertIsNone(instance.read_pid())

    def test_window_of_a_process_without_windows_is_none(self):
        self.assertIsNone(instance.find_window(os.getpid()))
        self.assertFalse(instance.bring_forward(pid=os.getpid(), wait=0))


if __name__ == "__main__":
    unittest.main()
