"""Section edits: copy, JSON file (save / load), refused files, shift of a boundary, lenses."""
import json
import math
import os
import tempfile
import unittest

import _env

edits = _env.module("edits")


def sample():
    ed = edits.SectionEdits()
    ed.forced[(("A", 0.0, 3.0), ("B", 0.0, 4.0))] = "manual"
    ed.forced[(("A", 3.0, 8.0), ("B", 4.0, 9.0))] = "locked"
    ed.forbidden.add((("A", 8.0, 15.0), ("B", 9.0, 15.0)))
    ed.short.add(("B", 9.0, 15.0))
    ed.shifts.append({"d": 40.0, "z": 95.0, "dz": 1.5, "la": "A 3-8 m", "lb": "B 4-9 m"})
    ed.lenses.append({"d1": 10.0, "z1": 98.0, "d2": 30.0, "z2": 97.0, "thick": 2.0, "litho": "sand"})
    return ed


class CopyTests(unittest.TestCase):
    def test_copy_is_independent(self):
        a = sample()
        b = a.copy()
        b.shifts[0]["dz"] = 99.0
        b.lenses.append({"d1": 0, "z1": 0, "d2": 1, "z2": 0, "thick": 1, "litho": "x"})
        b.forced.clear()
        self.assertEqual(a.shifts[0]["dz"], 1.5)
        self.assertEqual(len(a.lenses), 1)
        self.assertEqual(len(a.forced), 2)

    def test_count_and_empty(self):
        self.assertTrue(edits.SectionEdits().is_empty())
        self.assertEqual(sample().count(), 2 + 1 + 1 + 1 + 1)


class JsonTests(unittest.TestCase):
    def test_roundtrip_keeps_everything(self):
        a = sample()
        b = edits.SectionEdits.from_json(a.to_json())
        self.assertEqual(a.forced, b.forced)
        self.assertEqual(a.forbidden, b.forbidden)
        self.assertEqual(a.short, b.short)
        self.assertEqual(a.shifts, b.shifts)
        self.assertEqual(a.lenses, b.lenses)

    def test_nan_is_never_written(self):
        a = sample()
        a.shifts[0]["dz"] = float("nan")
        with self.assertRaises(ValueError):          # a file that from_json would refuse is not made
            a.to_json()

    def test_unknown_state_of_a_forced_link_is_refused(self):
        data = json.loads(sample().to_json())
        data["forced"][0][2] = "lockd"
        with self.assertRaises(ValueError):
            edits.SectionEdits.from_json(json.dumps(data))

    def test_lens_with_reversed_tips_is_turned(self):
        data = json.loads(sample().to_json())
        ln = data["lenses"][0]
        ln["d1"], ln["d2"], ln["z1"], ln["z2"] = 30.0, 10.0, 97.0, 98.0
        got = edits.SectionEdits.from_json(json.dumps(data)).lenses[0]
        self.assertEqual((got["d1"], got["z1"], got["d2"], got["z2"]), (10.0, 98.0, 30.0, 97.0))

    def test_damaged_files_are_refused_not_crashing(self):
        for text in ("", "[]", "null", '{"version": 1, "shifts": "x"}', '{"lenses": [{"d1": "a"}]}',
                     '{"forced": [[1, 2]]}', "{not json"):
            with self.assertRaises((ValueError, KeyError, TypeError)):
                edits.SectionEdits.from_json(text)

    def test_control_characters_in_names_are_refused(self):
        data = json.loads(sample().to_json())
        data["lenses"][0]["litho"] = "sa\tnd"
        with self.assertRaises(ValueError):
            edits.SectionEdits.from_json(json.dumps(data))


class FileTests(unittest.TestCase):
    def test_save_and_load_through_a_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "edits.json")
            a = sample()
            edits.write_text_atomic(path, a.to_json())
            b = edits.SectionEdits.from_json(edits.read_edit_file(path))
            self.assertEqual(a.forced, b.forced)
            self.assertEqual(a.lenses, b.lenses)

    def test_a_directory_or_a_huge_file_is_not_an_edit_file(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises((OSError, ValueError)):
                edits.read_edit_file(d)
            big = os.path.join(d, "big.json")
            with open(big, "wb") as f:
                f.write(b" " * (edits.MAX_FILE_BYTES + 10))
            with self.assertRaises(ValueError):
                edits.read_edit_file(big)


def contact():
    return {"xs": [0.0, 10.0, 20.0, 30.0], "u": [0.0] * 4, "c": [5.0] * 4, "l": [10.0] * 4, "pk": 15.0}


class ShiftTests(unittest.TestCase):
    def polys(self):
        return [([(0, 0), (30, 0), (30, 5), (0, 5)], "a", None),
                ([(0, 5), (30, 5), (30, 10), (0, 10)], "b", None)]

    def test_limits_are_positive_and_inside_the_neighbours(self):
        up, down = edits.shift_limits(contact())
        self.assertGreater(up, 0)
        self.assertGreater(down, 0)
        self.assertTrue(math.isfinite(up) and math.isfinite(down))

    def test_shift_moves_the_boundary_and_never_past_a_neighbour(self):
        out = edits.apply_shift(self.polys(), contact(), 2.0)
        self.assertEqual(len(out), 2)
        for pts, *_ in out:
            for _x, y in pts:
                self.assertTrue(-1e-9 <= y <= 10 + 1e-9, y)
        self.assertNotEqual(out[0][0], self.polys()[0][0])

    def test_zero_shift_changes_nothing(self):
        out = edits.apply_shift(self.polys(), contact(), 0.0)
        self.assertEqual([p[0] for p in out][0][:2], [(0, 0), (30, 0)])

    def test_contact_of_less_than_two_points_is_tolerated(self):
        ct = {"xs": [0.0], "u": [0.0], "c": [5.0], "l": [10.0], "pk": 0.0}
        self.assertEqual(len(edits.apply_shift(self.polys(), ct, 1.0)), 2)


class LensTests(unittest.TestCase):
    def test_outline_of_a_lens(self):
        pts = edits.lens_outline((0.0, 0.0), (20.0, 0.0), 2.0)
        self.assertGreater(len(pts), 4)
        self.assertEqual(edits.lens_outline((5.0, 0.0), (5.0, 3.0), 2.0), [])   # a vertical drag: no lens


if __name__ == "__main__":
    unittest.main()
