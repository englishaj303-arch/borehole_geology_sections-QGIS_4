"""Saving the edits: the file is written whole or not at all."""
import os
import stat
import tempfile
import unittest
from unittest import mock

import _env

edits = _env.module("edits")


class AtomicWriteTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.d.name, "edits.json")

    def tearDown(self):
        self.d.cleanup()

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def leftovers(self):
        return [n for n in os.listdir(self.d.name) if n != "edits.json"]

    def test_new_file(self):
        edits.write_text_atomic(self.path, '{"a": 1}')
        self.assertEqual(self.read(self.path), '{"a": 1}')
        self.assertEqual(self.leftovers(), [])

    def test_unicode(self):
        edits.write_text_atomic(self.path, '{"litho": "jíl žlutý"}')
        self.assertIn("jíl žlutý", self.read(self.path))

    def test_replaces_an_old_file_and_keeps_its_permissions(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("old")
        os.chmod(self.path, 0o640)
        edits.write_text_atomic(self.path, "new")
        self.assertEqual(self.read(self.path), "new")
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o640)

    def test_failure_leaves_the_old_file_and_no_temporary_file(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("old")
        with mock.patch.object(edits.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                edits.write_text_atomic(self.path, "new")
        self.assertEqual(self.read(self.path), "old")
        self.assertEqual(self.leftovers(), [])

    def test_missing_folder_is_an_oserror(self):
        with self.assertRaises(OSError):
            edits.write_text_atomic(os.path.join(self.d.name, "nope", "x.json"), "x")

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs symbolic links")
    def test_a_prepared_link_is_not_followed(self):
        victim = os.path.join(self.d.name, "victim.txt")
        with open(victim, "w") as f:
            f.write("keep me")
        os.symlink(victim, self.path + ".tmp")               # the name the old code would have used
        edits.write_text_atomic(self.path, "new")
        self.assertEqual(self.read(victim), "keep me")
        self.assertEqual(self.read(self.path), "new")


if __name__ == "__main__":
    unittest.main()
