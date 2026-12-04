"""Undo / Redo and "Regenerate section" after an edit: a change that cannot be drawn is never kept."""
import unittest

import _env

edits = _env.module("edits")


def ed(n):
    e = edits.SectionEdits()
    for i in range(n):
        e.short.add(("B", float(i), float(i + 1)))
    return e


class Builder:
    """Stands for SectionViewer.regenerate: remembers what it was asked and can be made to fail."""

    def __init__(self):
        self.calls = []
        self.fail_next = False
        self.raise_next = False

    def __call__(self, quiet):
        self.calls.append(quiet)
        if self.raise_next:
            self.raise_next = False
            raise RuntimeError("boom")
        if self.fail_next and not quiet:
            self.fail_next = False
            return False
        return True


class CommitTests(unittest.TestCase):
    def setUp(self):
        self.h = edits.EditHistory(edits.SectionEdits(), limit=5)
        self.b = Builder()

    def test_a_good_change_is_kept_and_remembered(self):
        self.assertTrue(self.h.commit(ed(1), self.b))
        self.assertEqual(self.h.state.count(), 1)
        self.assertEqual((self.h.pos, len(self.h.hist)), (1, 2))
        self.assertEqual(self.b.calls, [False])

    def test_a_change_that_cannot_be_drawn_is_not_kept(self):
        self.h.commit(ed(1), self.b)
        self.b.fail_next = True
        self.assertIs(self.h.commit(ed(2), self.b), False)
        self.assertEqual(self.h.state.count(), 1)               # the old edits again
        self.assertEqual((self.h.pos, len(self.h.hist)), (1, 2))
        self.assertEqual(self.b.calls[-2:], [False, True])      # the old section is drawn again, quietly
        self.assertFalse(self.h.busy)

    def test_an_exception_of_the_rebuild_restores_the_state(self):
        self.h.commit(ed(1), self.b)
        self.b.raise_next = True
        with self.assertRaises(RuntimeError):
            self.h.commit(ed(2), self.b)
        self.assertEqual(self.h.state.count(), 1)
        self.assertFalse(self.h.busy)
        self.assertEqual(len(self.h.hist), 2)

    def test_a_second_change_during_a_rebuild_is_ignored(self):
        seen = []

        def rebuild(quiet):
            seen.append(self.h.commit(ed(9), self.b))       # the user clicks again meanwhile
            return True
        self.assertTrue(self.h.commit(ed(1), rebuild))
        self.assertEqual(seen, [None])
        self.assertEqual(self.h.state.count(), 1)

    def test_history_keeps_independent_copies(self):
        e = ed(1)
        self.h.commit(e, self.b)
        e.short.clear()                                      # the editor changes its working copy
        self.assertEqual(self.h.hist[1].count(), 1)


class UndoRedoTests(unittest.TestCase):
    def setUp(self):
        self.h = edits.EditHistory(edits.SectionEdits(), limit=100)
        self.b = Builder()
        for n in (1, 2, 3):
            self.h.commit(ed(n), self.b)

    def test_undo_and_redo(self):
        self.assertTrue(self.h.goto(self.h.pos - 1, self.b))
        self.assertEqual(self.h.state.count(), 2)
        self.assertTrue(self.h.goto(self.h.pos + 1, self.b))
        self.assertEqual(self.h.state.count(), 3)

    def test_out_of_range_is_ignored(self):
        self.assertIsNone(self.h.goto(-1, self.b))
        self.assertIsNone(self.h.goto(99, self.b))
        self.assertEqual(self.h.pos, 3)

    def test_a_change_after_undo_drops_the_redo_branch(self):
        self.h.goto(1, self.b)
        self.h.commit(ed(7), self.b)
        self.assertEqual(len(self.h.hist), 3)
        self.assertEqual([s.count() for s in self.h.hist], [0, 1, 7])

    def test_undo_that_cannot_be_drawn_stays_where_it_was(self):
        self.b.fail_next = True
        self.assertIs(self.h.goto(1, self.b), False)
        self.assertEqual((self.h.pos, self.h.state.count()), (3, 3))

    def test_undo_exception_restores_position(self):
        self.b.raise_next = True
        with self.assertRaises(RuntimeError):
            self.h.goto(0, self.b)
        self.assertEqual((self.h.pos, self.h.state.count()), (3, 3))
        self.assertFalse(self.h.busy)


class LimitTests(unittest.TestCase):
    def test_long_session_keeps_only_the_last_steps(self):
        h = edits.EditHistory(edits.SectionEdits(), limit=10)
        b = Builder()
        for n in range(1, 60):
            h.commit(ed(n), b)
        self.assertEqual(len(h.hist), 10)
        self.assertEqual(h.pos, 9)
        self.assertEqual(h.hist[h.pos].count(), 59)
        self.assertEqual(h.hist[0].count(), 50)
        for k in range(9):                                   # Undo works down to the oldest kept step
            self.assertTrue(h.goto(h.pos - 1, b))
        self.assertEqual(h.state.count(), 50)
        self.assertIsNone(h.goto(h.pos - 1, b))


if __name__ == "__main__":
    unittest.main()
