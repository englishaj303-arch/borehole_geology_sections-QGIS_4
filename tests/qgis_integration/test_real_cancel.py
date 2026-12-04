"""Cancelling the creation of a 3D model in the REAL QGIS (offscreen)."""
import unittest

from qgis.core import QgsProject
from qgis.testing import start_app

APP = start_app()

from borehole_sections import core, model3d          # noqa: E402  (after start_app)


def ring(x, y, z):
    return [(x, y, z), (x + 1, y, z), (x + 1, y + 1, z), (x, y + 1, z)]


def solids(lithologies=("clay", "sand", "silt"), per=2):
    return [([ring(i, 0, 0.0), ring(i, 0, 1.0)], lit) for lit in lithologies for i in range(per)]


class CancelAfter:
    def __init__(self, n):
        self.n, self.calls = n, 0

    def __call__(self, done, total, text):
        self.calls += 1
        if self.calls >= self.n:
            raise core.Cancelled()


class RealBuildLayersTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.removeAllMapLayers()
        root = self.project.layerTreeRoot()
        root.clear()
        self.addCleanup(core.set_progress_hook, None)

    def group_names(self):
        return [n.name() for n in self.project.layerTreeRoot().children()]

    def test_normal_run(self):
        count, n, err = model3d.build_layers(solids(), {}, "New model", registry={})
        self.assertEqual((count, n), (3, 6))
        self.assertEqual(len(self.project.mapLayers()), 3)
        self.assertEqual(self.group_names(), ["New model"])

    def test_cancel_leaves_no_layer_and_no_group(self):
        for n in (1, 2, 3):
            self.setUp()
            reg = {}
            core.set_progress_hook(CancelAfter(n))
            with self.assertRaises(core.Cancelled):
                model3d.build_layers(solids(), {}, "New model", registry=reg)
            self.assertEqual(len(self.project.mapLayers()), 0, f"cancel at {n}")
            self.assertEqual(self.group_names(), [], f"cancel at {n}")      # the tree nodes went with the layers
            self.assertEqual(reg, {})

    def test_earlier_model_survives_a_cancelled_one(self):
        model3d.build_layers(solids(("clay", "sand")), {}, "Old model", registry={})
        before = sorted(self.project.mapLayers())
        core.set_progress_hook(CancelAfter(2))
        with self.assertRaises(core.Cancelled):
            model3d.build_layers(solids(), {}, "New model", registry={})
        self.assertEqual(sorted(self.project.mapLayers()), before)
        self.assertEqual(self.group_names(), ["Old model"])
        old_group = self.project.layerTreeRoot().children()[0]
        self.assertEqual(len(old_group.children()), 2)


class RealFullModelTests(unittest.TestCase):
    """smooth_model + build_layers on a few boreholes, cancelled in the middle of the calculation."""

    def setUp(self):
        self.project = QgsProject.instance()
        self.project.removeAllMapLayers()
        self.addCleanup(core.set_progress_hook, None)

    def boreholes(self):
        def bh(name, x, y, z):
            return core.Borehole(name, x, y, z, 15.0, [core.Layer(0, 3, "dirt", (0, 0)),
                                                       core.Layer(3, 8, "clay", (1, 1)),
                                                       core.Layer(8, 15, "sand", (1, 1))])
        return [bh("A", 0, 0, 100.0), bh("B", 100, 0, 101.0), bh("C", 0, 100, 99.0),
                bh("D", 100, 100, 100.5), bh("E", 50, 50, 100.2)]

    def test_cancel_in_the_calculation_creates_nothing(self):
        core.set_progress_hook(CancelAfter(3))
        with self.assertRaises(core.Cancelled):
            model3d.smooth_model(self.boreholes(), cell=25.0, dz=2.0)
        self.assertEqual(len(self.project.mapLayers()), 0)

    def test_full_run_then_layers(self):
        sol, info = model3d.smooth_model(self.boreholes(), cell=25.0, dz=2.0)
        count, _n, _err = model3d.build_layers(sol, {}, "Full model", registry={})
        self.assertGreater(count, 0)
        self.assertEqual(len(self.project.mapLayers()), count)


if __name__ == "__main__":
    unittest.main()
