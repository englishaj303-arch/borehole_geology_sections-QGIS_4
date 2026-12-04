"""The optional NumPy accelerator: the same result as pure Python, a safe fallback, a working switch."""
import math
import random
import unittest
from unittest import mock

import _env

core = _env.module("core")
model3d = _env.module("model3d")
accel = _env.module("accel")

try:
    import numpy
except ImportError:                      # the tests of the NumPy path are skipped without it
    numpy = None


def make_boreholes(n, seed, inclined=True, span=600.0):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        layers, depth = [], 0.0
        for k, lit in enumerate(["dirt", "clay", "sand", "silt", "gravel", "clay", "sand"]):
            th = rnd.uniform(1.5, 4.0)
            layers.append(core.Layer(depth, depth + th, lit, (k // 3, k // 3)))
            depth += th
        b = core.Borehole(f"B{i}", rnd.uniform(0, span), rnd.uniform(0, span), 100 + rnd.uniform(-3, 3), depth, layers)
        if inclined and i % 5 == 0:
            b.dip, b.azimuth = 20.0 + i % 30, 45.0 * (i % 8)
        out.append(b)
    return out


def prisms(bhs, **kw):
    result, info = model3d.grid_model(bhs, **kw)
    return [(tuple(map(tuple, p[0])),) + tuple(p[1:]) for p in result], info


class Base(unittest.TestCase):
    def setUp(self):
        self.addCleanup(accel.set_enabled, True)
        accel.set_enabled(True)


@unittest.skipUnless(numpy, "NumPy is not installed")
class SameResultTests(Base):
    CASES = [
        dict(cell=25.0, dz=2.0),
        dict(cell=20.0, dz=1.0, k=1),
        dict(cell=20.0, dz=1.0, k=8),
        dict(cell=20.0, dz=1.0, maxdist=120.0),
        dict(cell=20.0, dz=1.0, mode="depth"),
        dict(cell=25.0, dz=2.0, maxdist=60.0, k=3),
    ]

    def test_grid_model_numpy_equals_pure_python(self):
        for n, kw in enumerate(self.CASES):
            bhs = make_boreholes(30, seed=10 + n)
            accel.set_enabled(False)
            python, _ = prisms(bhs, **kw)
            accel.set_enabled(True)
            fast, info = prisms(bhs, **kw)
            self.assertEqual(python, fast, kw)
            self.assertTrue(info["engine"].startswith("NumPy"))

    def test_vertical_boreholes_only(self):
        bhs = make_boreholes(25, seed=77, inclined=False)
        accel.set_enabled(False)
        python, _ = prisms(bhs, cell=25.0, dz=2.0)
        accel.set_enabled(True)
        self.assertEqual(python, prisms(bhs, cell=25.0, dz=2.0)[0])

    def test_boreholes_on_a_regular_grid_ties_are_resolved_the_same_way(self):
        bhs = []
        for i in range(4):
            for j in range(4):
                b = make_boreholes(1, seed=i * 4 + j)[0]
                b.x, b.y, b.name = 100.0 * i, 100.0 * j, f"G{i}{j}"
                bhs.append(b)
        accel.set_enabled(False)
        python, _ = prisms(bhs, cell=50.0, dz=2.0)
        accel.set_enabled(True)
        self.assertEqual(python, prisms(bhs, cell=50.0, dz=2.0)[0])


def vertical_borehole(name, x, y, depth=10.0):
    return core.Borehole(name, x, y, 100.0, depth, [core.Layer(0.0, depth, "clay", (0, 0))])


def kernel(bhs, k, maxdist=0.0):
    cos_dip = {id(b): max(math.cos(math.radians(b.dip)), 1e-4) for b in bhs}
    return model3d._LevelNeighbours(bhs, cos_dip, k, maxdist)


@unittest.skipUnless(numpy, "NumPy is not installed")
class KernelEdgeCaseTests(Base):
    """The two places where the NumPy ranking could differ from the reference."""

    def test_distances_that_numpy_and_python_order_differently(self):
        # np.hypot says B is nearer, math.hypot says A is (they differ in the last digit of 3000):
        # the exact measurement of the candidates has to put A first
        a = vertical_borehole("A", -2235.5589241551374, 2000.5689932182308)
        b = vertical_borehole("B", 2853.8338786186187, -925.0038882320943)
        others = [vertical_borehole(f"F{i}", 9000 + 50 * i, 9000) for i in range(30)]
        bhs = [b, a] + others
        near = kernel(bhs, k=1)
        zcs = [99.0, 95.0, 92.0]
        reference = near._python(0.0, 0.0, zcs)
        self.assertEqual(reference[0][0][1].name, "A")
        fast = near._numpy(0.0, 0.0, zcs)
        self.assertEqual([[(d, x.name) for d, x in row] for row in fast],
                         [[(d, x.name) for d, x in row] for row in reference])

    def test_many_exactly_equal_distances_are_taken_in_the_order_of_the_boreholes(self):
        ring = [(3, 4), (4, 3), (-3, 4), (-4, 3), (3, -4), (4, -3), (-3, -4), (-4, -3),
                (0, 5), (0, -5), (5, 0), (-5, 0)]                   # all exactly 5 m from the origin
        bhs = [vertical_borehole(f"R{i}", x, y) for i, (x, y) in enumerate(ring)]
        bhs += [vertical_borehole(f"F{i}", 500 + 40 * i, 300) for i in range(60)]
        random.Random(4).shuffle(bhs)                      # the equal distances are spread over the list
        ring_names = [b.name for b in bhs if b.name.startswith("R")]
        self.assertNotEqual(ring_names, sorted(ring_names, key=lambda n: int(n[1:])))   # (not in the order of the names)
        for k in (1, 4, 6, 12):
            near = kernel(bhs, k=k)
            zcs = [98.0, 94.0]
            ref = near._python(0.0, 0.0, zcs)
            fast = near._numpy(0.0, 0.0, zcs)
            self.assertEqual([[x.name for _d, x in row] for row in fast],
                             [[x.name for _d, x in row] for row in ref], f"k={k}")
            self.assertEqual([x.name for _d, x in ref[0]], ring_names[:k])      # the first ones in the list


class FallbackTests(Base):
    def test_switched_off_uses_pure_python(self):
        accel.set_enabled(False)
        self.assertIsNone(accel.numpy_module())
        self.assertIn("switched off", accel.engine_label())
        info = prisms(make_boreholes(10, 1), cell=40.0, dz=2.0)[1]
        self.assertIn("pure Python", info["engine"])

    @unittest.skipUnless(numpy, "NumPy is not installed")
    def test_an_error_in_the_numpy_step_falls_back_and_is_reported_once(self):
        messages = []
        accel.set_logger(messages.append)
        self.addCleanup(accel.set_logger, core.log_warning)
        bhs = make_boreholes(15, seed=5)
        accel.set_enabled(False)
        reference, _ = prisms(bhs, cell=30.0, dz=2.0)
        accel.set_enabled(True)
        with mock.patch.object(model3d._LevelNeighbours, "_numpy", side_effect=ValueError("boom")):
            result, info = prisms(bhs, cell=30.0, dz=2.0)
        self.assertEqual(result, reference)                  # the pure Python result
        self.assertEqual(len(messages), 1)                   # one message, not one per cell
        self.assertIn("boom", messages[0])
        self.assertIn("failed", accel.engine_label())
        self.assertIsNone(accel.numpy_module())              # and stays off for the session ...
        accel.set_enabled(True)                              # ... until the user switches it on again
        self.assertIsNotNone(accel.numpy_module())

    def test_missing_numpy_is_not_an_error(self):
        saved = dict(accel._STATE)
        self.addCleanup(accel._STATE.update, saved)
        accel._STATE.update(np=None, tried=True, failed=None, enabled=True)
        self.assertIsNone(accel.numpy_module())
        self.assertIn("not available", accel.engine_label())
        result, _ = prisms(make_boreholes(10, 2), cell=40.0, dz=2.0)
        self.assertGreater(len(result), 0)


if __name__ == "__main__":
    unittest.main()
