"""Export of the 3D models to OBJ (+ MTL) and DXF."""
import os
import re
import tempfile
import unittest

import _env

export3d = _env.module("export3d")
core = _env.module("core")


def cube(x, y, z, s=1.0):
    p = [(x + dx * s, y + dy * s, z + dz * s) for dz in (0, 1) for dy in (0, 1) for dx in (0, 1)]
    return [[p[0], p[1], p[3], p[2]], [p[4], p[6], p[7], p[5]], [p[0], p[4], p[5], p[1]],
            [p[1], p[5], p[7], p[3]], [p[3], p[7], p[6], p[2]], [p[2], p[6], p[4], p[0]]]


def models():
    return [("Full model", [(cube(0, 0, 0), "clay"), (cube(2, 0, 0), "clay"), (cube(0, 2, 0), "jíl žlutý")]),
            ("Fence", [(cube(5, 5, 0), "sand")])]


COLORS = {"clay": "#a0522d", "jíl žlutý": "#e0c040", "sand": "#ffd700"}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def path(self, name):
        return os.path.join(self.d.name, name)

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8") as f:
            return f.read()


class MeshTests(unittest.TestCase):
    def test_cube_is_8_vertices_and_12_triangles(self):
        mesh = export3d.build_mesh([("g", [(cube(0, 0, 0), "clay")])], COLORS)
        self.assertEqual(len(mesh["verts"]), 8)
        self.assertEqual(len(mesh["objects"][0]["tris"]), 12)

    def test_vertices_are_shared_between_bodies_and_objects(self):
        mesh = export3d.build_mesh([("g", [(cube(0, 0, 0), "a"), (cube(1, 0, 0), "b")])], COLORS)
        self.assertEqual(len(mesh["verts"]), 12)               # two cubes sharing a face
        self.assertEqual(len(mesh["objects"]), 2)

    def test_vertices_closer_than_a_tenth_of_a_millimetre_are_one(self):
        a = cube(0, 0, 0)
        b = [[(x + 0.00001, y, z) for x, y, z in ring] for ring in cube(1, 0, 0)]
        mesh = export3d.build_mesh([("g", [(a, "a"), (b, "b")])], COLORS)
        self.assertEqual(len(mesh["verts"]), 12)

    def test_a_polygon_face_with_more_than_four_corners(self):
        pent = [[(0, 0, 0), (2, 0, 0), (3, 1, 0), (1, 2, 0), (-1, 1, 0)]]
        mesh = export3d.build_mesh([("g", [(pent, "a")])], COLORS)
        self.assertEqual(len(mesh["objects"][0]["tris"]), 3)

    def test_degenerate_faces_are_dropped(self):
        bad = [[(0, 0, 0), (1, 0, 0)], [(0, 0, 0), (0, 0, 0), (0, 0, 0)], [(0, 0, 0), (1, 0, 0), (2, 0, 0)]]
        mesh = export3d.build_mesh([("g", [(bad, "a")])], COLORS)
        self.assertEqual(mesh["objects"], [])

    def test_centre_moves_the_model(self):
        mesh = export3d.build_mesh([("g", [(cube(1000000, 2000000, 300), "a")])], COLORS, center=True)
        xs = [v[0] for v in mesh["verts"]]
        self.assertAlmostEqual((min(xs) + max(xs)) / 2, 0.0, places=3)
        self.assertGreater(mesh["shift"][0], 999999)

    def test_names_are_ascii_and_unique(self):
        mesh = export3d.build_mesh([("Model 1", [(cube(0, 0, 0), "jíl žlutý")]),
                                    ("Model 1", [(cube(3, 0, 0), "jil zluty")])], COLORS)
        names = [o["name"] for o in mesh["objects"]]
        self.assertEqual(len(set(names)), 2)
        for n in names:
            self.assertRegex(n, r"^[A-Za-z0-9_-]+$")

    def test_progress_is_reported_and_may_cancel(self):
        seen = []
        export3d.build_mesh(models(), COLORS, progress=lambda d, t: seen.append((d, t)))
        self.assertEqual(seen[-1][0], seen[-1][1])

        def stop(d, t):
            raise core.Cancelled()
        with self.assertRaises(core.Cancelled):
            export3d.build_mesh(models(), COLORS, progress=stop)


class ObjTests(Base):
    def test_obj_and_mtl(self):
        path = self.path("model.obj")
        ntri, nobj = export3d.write_obj(path, models(), COLORS, crs_text="EPSG:5514")
        self.assertEqual((ntri, nobj), (48, 3))
        obj = self.read(path)
        lines = obj.split("\n")
        verts = [ln for ln in lines if ln.startswith("v ")]
        faces = [ln.split()[1:] for ln in lines if ln.startswith("f ")]
        self.assertEqual(len(faces), 48)
        self.assertTrue(all(1 <= int(i) <= len(verts) for f in faces for i in f))
        self.assertIn("mtllib model.mtl", obj)
        self.assertIn("EPSG:5514", obj)
        mtl = self.read(self.path("model.mtl"))
        self.assertEqual(mtl.count("newmtl "), 3)
        self.assertEqual(sum(1 for ln in lines if ln.startswith("usemtl ")), 3)
        kd = [ln for ln in mtl.split("\n") if ln.startswith("Kd ")][0].split()[1:]
        self.assertTrue(all(0.0 <= float(c) <= 1.0 for c in kd))

    def test_the_files_have_real_line_breaks_not_the_text_backslash_n(self):
        path = self.path("m.obj")
        export3d.write_obj(path, models(), COLORS)
        for p in (path, self.path("m.mtl")):
            text = self.read(p)
            self.assertNotIn("\\n", text)
            self.assertGreater(text.count("\n"), 10)

    def test_a_cancelled_export_leaves_no_file(self):
        def stop(d, t):
            raise core.Cancelled()
        with self.assertRaises(core.Cancelled):
            export3d.write_obj(self.path("m.obj"), models(), COLORS, progress=stop)
        self.assertEqual(os.listdir(self.d.name), [])

    def test_an_old_file_stays_when_the_export_fails(self):
        path = self.path("m.obj")
        with open(path, "w", encoding="utf-8") as f:
            f.write("old")
        with self.assertRaises(RuntimeError):
            export3d.write_obj(path, models(), COLORS, progress=lambda d, t: (_ for _ in ()).throw(RuntimeError("x")))
        self.assertEqual(self.read(path), "old")
        self.assertEqual(os.listdir(self.d.name), ["m.obj"])

    def test_centre_is_noted_in_the_file(self):
        path = self.path("m.obj")
        export3d.write_obj(path, [("g", [(cube(1000, 2000, 5), "clay")])], COLORS, center=True)
        self.assertIn("add 1000.50 2000.50 5.50", self.read(path))


class DxfTests(Base):
    def pairs(self, path):
        lines = self.read(path).split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        self.assertEqual(len(lines) % 2, 0)
        return [(int(lines[i]), lines[i + 1]) for i in range(0, len(lines), 2)]

    def test_structure(self):
        path = self.path("model.dxf")
        ntri, nlayers = export3d.write_dxf(path, models(), COLORS)
        self.assertEqual((ntri, nlayers), (48, 3))
        pairs = self.pairs(path)
        self.assertEqual(pairs[-1], (0, "EOF"))
        self.assertEqual(sum(1 for c, v in pairs if (c, v) == (0, "3DFACE")), 48)
        self.assertEqual(sum(1 for c, v in pairs if (c, v) == (0, "SECTION")), sum(1 for c, v in pairs if (c, v) == (0, "ENDSEC")))
        layers = [v for (c, v), (c2, _v2) in zip(pairs, pairs[1:]) if (c, v) == (0, "LAYER")]
        self.assertEqual(len(layers), 3)
        names = [v for c, v in pairs if c == 2 and v not in ("HEADER", "TABLES", "LTYPE", "LAYER", "ENTITIES", "CONTINUOUS")]
        self.assertTrue(all(len(n) <= 31 and n.isascii() for n in names))

    def test_every_3dface_has_four_corners_with_numbers(self):
        path = self.path("model.dxf")
        export3d.write_dxf(path, models(), COLORS)
        pairs = self.pairs(path)
        i = pairs.index((0, "3DFACE"))
        face = pairs[i + 2:i + 14]
        self.assertEqual([c for c, _v in face], [10, 20, 30, 11, 21, 31, 12, 22, 32, 13, 23, 33])
        for _c, v in face:
            float(v)
        self.assertEqual([v for _c, v in face[6:9]], [v for _c, v in face[9:12]])   # the 4th corner = the 3rd

    def test_layer_colours_are_aci_numbers(self):
        path = self.path("model.dxf")
        export3d.write_dxf(path, models(), COLORS)
        pairs = self.pairs(path)
        colours = [int(v) for c, v in pairs if c == 62]
        self.assertEqual(len(colours), 3)
        self.assertTrue(all(1 <= n <= 255 for n in colours))

    def test_nearest_aci(self):
        self.assertEqual(len(export3d._ACI), 255)
        self.assertIn(export3d.nearest_aci((255, 0, 0)), (1, 10))
        self.assertEqual(export3d.nearest_aci((255, 255, 255)), 7)
        self.assertIn(export3d.nearest_aci((0, 0, 255)), (5, 170))
        self.assertTrue(set(export3d._ACI) == set(range(1, 256)))

    def test_no_text_backslash_n(self):
        path = self.path("model.dxf")
        export3d.write_dxf(path, models(), COLORS)
        self.assertNotIn("\\n", self.read(path))

    def test_empty_model_gives_a_valid_empty_file(self):
        path = self.path("e.dxf")
        self.assertEqual(export3d.write_dxf(path, [], COLORS), (0, 0))
        self.assertEqual(self.pairs(path)[-1], (0, "EOF"))


if __name__ == "__main__":
    unittest.main()
