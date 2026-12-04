"""The progress window with the Cancel button (real Qt, offscreen)."""
import unittest

from qgis.testing import start_app

APP = start_app()

from borehole_sections import core, gui               # noqa: E402


class LongTaskTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(core.set_progress_hook, None)

    def test_cancel_makes_the_next_report_raise(self):
        with gui._LongTask(None, "Test", "A step") as task:
            core.progress(1, 10, "A step")                 # nothing yet
            task.dlg.cancel()                              # the user pressed Cancel
            with self.assertRaises(core.Cancelled):
                core.progress(2, 10, "A step")

    def test_the_hook_is_removed_when_the_window_closes(self):
        with gui._LongTask(None, "Test", "A step"):
            pass
        core.progress(1, 2, "x")                           # no hook, no error

    def test_the_hook_is_removed_also_after_an_error(self):
        with self.assertRaises(RuntimeError):
            with gui._LongTask(None, "Test", "A step"):
                raise RuntimeError("x")
        core.progress(1, 2, "x")

    def test_a_cancelled_operation_ends_with_Cancelled_out_of_the_with_block(self):
        with self.assertRaises(core.Cancelled):
            with gui._LongTask(None, "Test", "A step") as task:
                task.dlg.cancel()
                core.progress(1, 2, "x")

    def test_time_format(self):
        self.assertEqual(gui._fmt_time(7), "7 s")
        self.assertEqual(gui._fmt_time(125), "2 min 05 s")


if __name__ == "__main__":
    unittest.main()
