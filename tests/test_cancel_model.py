"""Creating and cancelling a 3D model.

* core.progress / core.Cancelled: the hook, and that nothing swallows the cancelling;
* grid_model / smooth_model: Cancel stops them at any moment, the hook does not change the result;
* build_layers (QGIS 3D layers): after Cancel (or an error) every unfinished layer is removed from the
  project, the empty layer group too, the registry is cleaned, and layers made EARLIER stay;
* the models made before a cancelled one are kept (utils.snapshot_stores / restore_stores).

QGIS is replaced by small fakes of the project, the layer tree and the layers (see FakeProject);
tests/qgis_integration repeats the important cases with the real QGIS.
"""
import sys
import unittest
from unittest import mock

import _env

core = _env.module("core")
model3d = _env.module("model3d")
utils = _env.module("utils")


# ------------------------------------------------------------------ fakes of QGIS
class FakeLayer:
    count = 0

    def __init__(self, uri, name, provider):
        FakeLayer.count += 1
        self._id = f"layer_{FakeLayer.count}"
        self.name = name

    def id(self):
        return self._id

    def setCrs(self, crs):
        pass

    def fields(self):
        return []

    def dataProvider(self):
        return mock.Mock(addFeatures=lambda feats: (True, list(feats)))

    def updateExtents(self):
        pass


class FakeGroup:
    def __init__(self, name):
        self.name = name
        self.layers = []

    def addLayer(self, layer):
        self.layers.append(layer)

    def children(self):
        return list(self.layers)


class FakeRoot:
    def __init__(self, project):
        self.project = project
        self.groups = []

    def insertGroup(self, index, name):
        g = FakeGroup(name)
        self.groups.insert(index, g)
        return g

    def removeChildNode(self, group):
        self.groups.remove(group)


class FakeProject:
    """The part of QgsProject the plugin uses.  As in QGIS, removing a layer from the project also
    removes its node from the layer tree."""
    _instance = None

    def __init__(self):
        self.layers = {}
        self.root = FakeRoot(self)

    @classmethod
    def instance(cls):
        return cls._instance

    def layerTreeRoot(self):
        return self.root

    def addMapLayer(self, layer, add_to_legend=True):
        self.layers[layer.id()] = layer
        return layer

    def removeMapLayers(self, ids):
        for lid in ids:
            self.layers.pop(lid, None)
        for g in self.root.groups:
            g.layers = [lyr for lyr in g.layers if lyr.id() in self.layers]

    def mapLayer(self, lid):
        return self.layers.get(lid)


def ring(x, y, z):
    return [(x, y, z), (x + 1, y, z), (x + 1, y + 1, z), (x, y + 1, z)]


def solids(lithologies=("clay", "sand", "silt"), per=2, z0=0.0):
    return [([ring(i, 0, z0), ring(i, 0, z0 + 1)], lit) for lit in lithologies for i in range(per)]


def make_borehole(name, x, y, z=100.0):
    layers = [core.Layer(0, 3, "dirt", (0, 0)), core.Layer(3, 8, "clay", (1, 1)),
              core.Layer(8, 15, "sand", (1, 1))]
    return core.Borehole(name, x, y, z, 15.0, layers)


BOREHOLES = [make_borehole("A", 0, 0), make_borehole("B", 100, 0, 101), make_borehole("C", 0, 100, 99),
             make_borehole("D", 100, 100, 100.5), make_borehole("E", 50, 50, 100.2)]


class CancelAfter:
    """A progress hook that raises Cancelled at the n-th call (like Cancel pressed in the window)."""

    def __init__(self, n):
        self.n = n
        self.calls = 0
        self.seen = []

    def __call__(self, done, total, text):
        self.calls += 1
        self.seen.append((done, total, text))
        if self.calls >= self.n:
            raise core.Cancelled()


class Base(unittest.TestCase):
    def setUp(self):
        self.addCleanup(core.set_progress_hook, None)
        core.set_progress_hook(None)


# ------------------------------------------------------------------ the hook
class HookTests(Base):
    def test_no_hook_is_free_and_silent(self):
        self.assertIsNone(core.progress(1, 10, "x"))

    def test_the_hook_gets_the_arguments(self):
        got = []
        core.set_progress_hook(lambda d, t, x: got.append((d, t, x)))
        core.progress(3, 10, "step")
        core.progress()
        self.assertEqual(got, [(3, 10, "step"), (None, None, None)])

    def test_cancelled_is_not_an_exception_so_no_except_exception_swallows_it(self):
        self.assertTrue(issubclass(core.Cancelled, BaseException))
        self.assertFalse(issubclass(core.Cancelled, Exception))

        def careless():
            try:
                raise core.Cancelled()
            except Exception:               # a broad handler of the plugin
                return "swallowed"
        with self.assertRaises(core.Cancelled):
            careless()

    def test_the_hook_can_be_removed(self):
        core.set_progress_hook(CancelAfter(1))
        core.set_progress_hook(None)
        core.progress(1, 2, "x")             # nothing raised


# ------------------------------------------------------------------ the calculations
class GridModelTests(Base):
    def run_model(self):
        return model3d.grid_model(BOREHOLES, cell=20.0, dz=2.0)

    def test_hook_does_not_change_the_result(self):
        plain, info = self.run_model()
        core.set_progress_hook(lambda d, t, x: None)
        hooked, info2 = self.run_model()
        self.assertEqual(len(plain), len(hooked))
        self.assertEqual(info, info2)

    def test_progress_is_reported_and_ends_below_the_total(self):
        hook = CancelAfter(10 ** 9)
        core.set_progress_hook(hook)
        self.run_model()
        self.assertGreater(hook.calls, 3)
        done, total, text = hook.seen[-1]
        self.assertLessEqual(done, total)
        self.assertTrue(text)

    def test_cancel_at_any_moment(self):
        hook = CancelAfter(10 ** 9)
        core.set_progress_hook(hook)
        self.run_model()
        for n in (1, 2, hook.calls // 2, hook.calls):
            core.set_progress_hook(CancelAfter(n))
            with self.assertRaises(core.Cancelled):
                self.run_model()
        core.set_progress_hook(None)
        self.assertGreater(len(self.run_model()[0]), 0)       # and the next run works as usual


class SmoothModelTests(Base):
    def run_model(self):
        return model3d.smooth_model(BOREHOLES, cell=25.0, dz=2.0)

    def test_hook_does_not_change_the_result(self):
        plain, info = self.run_model()
        core.set_progress_hook(lambda d, t, x: None)
        hooked, info2 = self.run_model()
        self.assertEqual(len(plain), len(hooked))
        self.assertEqual(info["bodies"], info2["bodies"])

    def test_cancel_at_any_moment(self):
        hook = CancelAfter(10 ** 9)
        core.set_progress_hook(hook)
        self.run_model()
        self.assertGreater(hook.calls, 3)
        for n in (1, 2, hook.calls // 2, hook.calls):
            core.set_progress_hook(CancelAfter(n))
            with self.assertRaises(core.Cancelled):
                self.run_model()
        core.set_progress_hook(None)
        self.assertGreater(len(self.run_model()[0]), 0)


# ------------------------------------------------------------------ QGIS 3D layers
class BuildLayersTests(Base):
    def setUp(self):
        super().setUp()
        FakeLayer.count = 0
        FakeProject._instance = FakeProject()
        self.project = FakeProject._instance
        qgis_core = sys.modules["qgis.core"]
        for name, fake in (("QgsProject", FakeProject), ("QgsVectorLayer", FakeLayer)):
            p = mock.patch.object(qgis_core, name, fake, create=True)
            p.start()
            self.addCleanup(p.stop)
        for target, value in ((model3d, {"_style_layer": lambda lyr, color, edges: None}),
                              (core, {"work_crs": lambda: None})):
            for attr, val in value.items():
                p = mock.patch.object(target, attr, val)
                p.start()
                self.addCleanup(p.stop)

    def build(self, sol, registry=None, volume=None):
        return model3d.build_layers(sol, {}, "New model", registry=registry, volume=volume)

    def test_a_normal_run_makes_one_layer_per_lithology(self):
        reg = {}
        count, n, err = self.build(solids(), reg)
        self.assertEqual((count, n, err), (3, 6, None))
        self.assertEqual(len(self.project.layers), 3)
        self.assertEqual([g.name for g in self.project.root.groups], ["New model"])
        self.assertEqual(sorted(reg), ["clay", "sand", "silt"])

    def test_cancel_removes_the_unfinished_layers_the_group_and_the_registry(self):
        for n in (1, 2, 3):                       # before the first layer, after one, after two
            self.setUp()
            reg = {}
            core.set_progress_hook(CancelAfter(n))
            with self.assertRaises(core.Cancelled):
                self.build(solids(), reg)
            self.assertEqual(self.project.layers, {}, f"cancel at {n}")
            self.assertEqual(self.project.root.groups, [], f"cancel at {n}")
            self.assertEqual(reg, {}, f"cancel at {n}")

    def test_cancel_in_the_volume_part_removes_the_panels_too(self):
        core.set_progress_hook(CancelAfter(4))      # 3 lithologies of the panels, then the volume
        with self.assertRaises(core.Cancelled):
            self.build(solids(), {}, volume=solids(("clay",), z0=5.0))
        self.assertEqual(self.project.layers, {})
        self.assertEqual(self.project.root.groups, [])

    def test_layers_made_earlier_stay_untouched(self):
        old = self.project.layerTreeRoot().insertGroup(0, "Old model")
        old_ids = []
        old_reg = {}
        for lit in ("clay", "sand"):
            lyr = FakeLayer("", f"{lit} old", "memory")
            self.project.addMapLayer(lyr, False)
            old.addLayer(lyr)
            old_ids.append(lyr.id())
            old_reg[lit] = [lyr.id()]
        core.set_progress_hook(CancelAfter(2))
        with self.assertRaises(core.Cancelled):
            self.build(solids(), old_reg)
        self.assertEqual(sorted(self.project.layers), sorted(old_ids))
        self.assertEqual([g.name for g in self.project.root.groups], ["Old model"])
        self.assertEqual(len(old.layers), 2)
        self.assertEqual(old_reg, {"clay": [old_ids[0]], "sand": [old_ids[1]]})   # no id of the new model

    def test_an_error_cleans_up_too(self):
        calls = []

        def style(lyr, color, edges):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("styling failed")
        with mock.patch.object(model3d, "_style_layer", style):
            with self.assertRaises(RuntimeError):
                self.build(solids(), {})
        self.assertEqual(self.project.layers, {})
        self.assertEqual(self.project.root.groups, [])

    def test_a_new_run_after_a_cancel_works(self):
        core.set_progress_hook(CancelAfter(2))
        with self.assertRaises(core.Cancelled):
            self.build(solids(), {})
        core.set_progress_hook(None)
        count, _n, _err = self.build(solids(), {})
        self.assertEqual(count, 3)
        self.assertEqual(len(self.project.layers), 3)


# ------------------------------------------------------------------ previous models after Cancel
class PreviousModelsTests(unittest.TestCase):
    def stores(self):
        return ({"fence": ["panel"]}, {"clay": "#a0522d"}, {"A": object(), "B": object()})

    def test_cancel_gives_back_exactly_the_models_before(self):
        stores = self.stores()
        keep = [dict(s) for s in stores]
        ids = [id(s) for s in stores]
        snap = utils.snapshot_stores(*stores)
        stores[0]["full"] = ["new body"]                      # the new model is stored ...
        stores[0].pop("fence")                                # ... replacing an old one
        stores[1]["sand"] = "#ffd700"
        stores[2]["C"] = object()
        utils.restore_stores(stores, snap)
        self.assertEqual([dict(s) for s in stores], keep)
        self.assertEqual([id(s) for s in stores], ids)        # the same dict objects as before

    def test_snapshot_is_independent_of_later_changes(self):
        stores = self.stores()
        snap = utils.snapshot_stores(*stores)
        stores[0]["x"] = 1
        self.assertNotIn("x", snap[0])

    def test_mismatching_lengths_are_refused(self):
        with self.assertRaises(ValueError):
            utils.restore_stores(self.stores(), [{}])


if __name__ == "__main__":
    unittest.main()
