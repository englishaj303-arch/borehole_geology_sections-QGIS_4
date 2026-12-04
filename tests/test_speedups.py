"""0.28.0 speed-ups and viewer data: every faster way gives the same result as the reference loop."""
import math
import random
import unittest

import _env

core = _env.module("core")
model3d = _env.module("model3d")
accel = _env.module("accel")
viewer3d = _env.module("viewer3d")

try:
    import numpy
except ImportError:
    numpy = None


def old_top_envelope(polys, xl):
    res = []
    for x in xl:
        ymin = None
        for item in polys:
            pts = item[0]
            m = len(pts)
            for k in range(m):
                x1, y1 = pts[k]
                x2, y2 = pts[(k + 1) % m]
                if ((x1 <= x < x2) or (x2 <= x < x1)) and abs(x2 - x1) > 1e-12:
                    y = y1 + (y2 - y1) * (x - x1) / (x2 - x1)
                    if ymin is None or y < ymin:
                        ymin = y
        res.append(ymin)
    return res


def random_polys(rnd, n, k):
    return [([(rnd.uniform(0, 100), rnd.uniform(0, 50)) for _ in range(k)], "l", (0, 0)) for _ in range(n)]


@unittest.skipUnless(numpy, "NumPy is not installed")
class NumpyGeometry(unittest.TestCase):
    def setUp(self):
        self.addCleanup(accel.set_enabled, True)
        accel.set_enabled(True)

    def test_points_in_polygon_same_as_loop(self):
        rnd = random.Random(1)
        for _ in range(40):
            poly = [(rnd.uniform(0, 10), rnd.uniform(0, 10)) for _ in range(rnd.randint(3, 30))]
            pts = [(rnd.uniform(-2, 12), rnd.uniform(-2, 12)) for _ in range(rnd.randint(1, 300))]
            pts += [poly[0], (poly[1][0], poly[1][1] + 1e-9)]          # vertices and almost-vertices
            self.assertEqual(core.points_in_polygon(pts, poly), [core.point_in_polygon(p, poly) for p in pts])

    def test_top_envelope_same_as_loop(self):
        rnd = random.Random(2)
        for _ in range(20):
            polys = random_polys(rnd, rnd.randint(1, 8), rnd.randint(3, 12))
            xl = sorted(set([rnd.uniform(-5, 105) for _ in range(120)] + [polys[0][0][0][0], polys[0][0][1][0]]))
            self.assertEqual(core._top_envelope(polys, xl), old_top_envelope(polys, xl))

    def test_switched_off_gives_python(self):
        accel.set_enabled(False)
        poly = [(0, 0), (10, 0), (10, 10), (0, 10)]
        pts = [(5, 5)] * 500
        self.assertEqual(core.points_in_polygon(pts, poly), [True] * 500)
        self.assertIsNone(accel.top_envelope(random_polys(random.Random(3), 3, 10), [1.0] * 100))

    def test_age_boundary_lines_same_as_reference(self):
        # two stacked layers of different age touching along a line: the boundary is found, with and without NumPy
        a = ([(0, 0), (100, 0), (100, 10), (0, 10)], "a", (1, 1))
        b = ([(0, 10), (100, 10), (100, 20), (0, 20)], "b", (2, 2))
        for enabled in (True, False):
            accel.set_enabled(enabled)
            lines = core.age_boundary_lines([a, b])
            self.assertEqual(len(lines), 2)


class CollarIndex(unittest.TestCase):
    def make(self, n, seed, inclined):
        rnd = random.Random(seed)
        out = []
        for i in range(n):
            b = core.Borehole(f"B{i}", rnd.choice([rnd.uniform(0, 500), 250.0]), rnd.uniform(0, 500), 100.0, 20.0,
                              [core.Layer(0, 20, "clay", (0, 0))])
            if inclined and i % 4 == 0:
                b.dip, b.azimuth = 30.0, 90.0 * (i % 4)
            out.append(b)
        return out

    def test_nearest_equals_sort(self):
        for n in (5, 60, 300):
            bhs = self.make(n, n, True)
            idx = model3d._CollarIndex(bhs)
            rnd = random.Random(7)
            for _ in range(60):
                x, y = rnd.uniform(-300, 800), rnd.uniform(-300, 800)
                for m in (1, 4, 9):
                    ref = sorted((math.hypot(b.x - x, b.y - y), i) for i, b in enumerate(bhs))[:m]
                    self.assertEqual(idx.nearest(x, y, m), ref)

    def test_near_trace_equals_min(self):
        bhs = self.make(120, 5, True)
        idx = model3d._CollarIndex(bhs)
        rnd = random.Random(8)
        for _ in range(200):
            x, y, md = rnd.uniform(-100, 600), rnd.uniform(-100, 600), rnd.uniform(5, 150)
            self.assertEqual(idx.near_trace(x, y, md), min(model3d._plan_dist(b, x, y) for b in bhs) <= md)


class SmoothNormals(unittest.TestCase):
    @staticmethod
    def surface(n=12):
        from array import array
        pos, tri = array("f"), array("I")
        for j in range(n + 1):
            for i in range(n + 1):
                pos.extend((float(i), float(j), 1.5 * math.sin(i / 1.5) * math.cos(j / 1.5)))
        for j in range(n):
            for i in range(n):
                a = j * (n + 1) + i
                tri.extend((a, a + 1, a + n + 2, a, a + n + 2, a + n + 1))
        return pos, tri

    def test_blocks_have_nothing_to_smooth(self):
        from array import array
        pos = array("f", [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 0, 0, 1, 1, 0, 1, 1, 1, 1, 0, 1, 1])
        tri = array("I", [0, 2, 1, 0, 3, 2, 4, 5, 6, 4, 6, 7, 0, 1, 5, 0, 5, 4, 1, 2, 6, 1, 6, 5, 2, 3, 7, 2, 7, 6, 3, 0, 4, 3, 4, 7])
        self.assertIsNone(viewer3d.smooth_normals(pos, tri))

    def test_curved_surface_gets_normals(self):
        pos, tri = self.surface()
        res = viewer3d.smooth_normals(pos, tri)
        self.assertIsNotNone(res)
        p2, t2, nrm = res
        self.assertEqual(len(nrm), len(p2))
        self.assertEqual(len(t2), len(tri))
        self.assertTrue(all(abs(v) <= 127 for v in nrm))

    @unittest.skipUnless(numpy, "NumPy is not installed")
    def test_numpy_equals_python(self):
        pos, tri = self.surface()
        corner, flat = viewer3d._smooth_py(pos, tri)
        self.assertFalse(flat)
        p_py, t_py, n_py = viewer3d._split_py(pos, tri, corner)
        p_np, t_np, n_np = viewer3d._smooth_np(numpy, pos, tri)
        self.assertEqual(len(p_py), len(p_np))
        # the normal each corner finally uses is the same (the numbering of the copies may differ)
        for k in range(len(tri)):
            a = tuple(n_py[3 * t_py[k]:3 * t_py[k] + 3])
            b = tuple(n_np[3 * t_np[k]:3 * t_np[k] + 3])
            self.assertTrue(all(abs(x - y) <= 1 for x, y in zip(a, b)), (k, a, b))


class ViewerDefaults(unittest.TestCase):
    def test_clean_defaults(self):
        got = viewer3d.clean_defaults({"shading": "flat", "specular": 5, "ortho": 1, "bogus": 1, "nav_sensitivity": 1.5,
                                       "bg_theme": "<script>", "pattern_strength": float("nan"), "invert_y": True})
        self.assertEqual(got, {"shading": "flat", "nav_sensitivity": 1.5, "invert_y": True})


if __name__ == "__main__":
    unittest.main()
