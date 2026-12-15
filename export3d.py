"""Export of the 3D models to Wavefront OBJ (+ MTL with the colours) and to AutoCAD DXF (3DFACE, R12).

No QGIS here: models are [(group name, [(faces, lithology)])] with faces = rings of (x, y, z), the same as the
viewer gets; colours = {lithology: '#rrggbb' or QColor}.  Every face is cut into triangles by the same
routine as the 3D viewer, so a model looks the same in the CAD / 3D program.  The files are written whole
or not at all (see utils.atomic_open) and `progress(done, total)` may raise to cancel.
"""
import math
import os
import re
import unicodedata

from . import utils, viewer3d

DEC = 4                                  # decimals of a coordinate in the files (0.1 mm)


def _rgb(color):
    """(r, g, b) 0-255 from '#rrggbb' text or a QColor; mid grey when unknown."""
    try:
        if isinstance(color, str):
            c = color.strip().lstrip("#")
            return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        return color.red(), color.green(), color.blue()
    except (ValueError, TypeError, AttributeError, IndexError):
        return 136, 136, 136


def _ascii_name(text, limit=31):
    """A name safe for the layer / object names of the formats: ASCII, no special characters."""
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    t = re.sub(r"[^A-Za-z0-9_-]+", "_", t).strip("_")
    return (t or "layer")[:limit]


def build_mesh(models, colors, center=False, progress=None):
    """-> dict(verts=[(x, y, z)], objects=[{name, group, lit, color, tris=[(i, j, k) 0-based]}], shift=(x, y, z)).

    Vertices are shared (equal to 0.1 mm); `center` moves the model so that the middle of its bounding box
    is the origin (CAD / 3D programs that work in single precision need it for coordinates like 1e6)."""
    total = sum(len(s) for _g, s in models) or 1
    # the bounding box (for the shift)
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    for _g, solids in models:
        for faces, _lit in solids:
            for ring in faces:
                for p in ring:
                    for a in range(3):
                        if not math.isfinite(p[a]):
                            raise ValueError("A vertex of the model has a coordinate that is not a number "
                                             "(NaN / infinity): the export would write an invalid file.")
                        lo[a] = min(lo[a], p[a])
                        hi[a] = max(hi[a], p[a])
    shift = (0.0, 0.0, 0.0)
    if center and lo[0] <= hi[0]:
        # X and Y only (like the 3D viewer): the coordinates are ~1e6 m, the elevations stay real metres a.s.l.
        shift = (round((lo[0] + hi[0]) / 2.0, 2), round((lo[1] + hi[1]) / 2.0, 2), 0.0)
    index = {}
    verts = []
    objects = []
    done = 0
    used_names = set()
    for group, solids in models:
        by_lit = {}
        for faces, lit in solids:
            by_lit.setdefault(lit, []).append(faces)
        for lit, bodies in sorted(by_lit.items(), key=lambda kv: str(kv[0])):
            tris = []
            for faces in bodies:
                for ring in faces:
                    ids = []
                    for x, y, z in ring:
                        key = (round(x - shift[0], DEC), round(y - shift[1], DEC), round(z - shift[2], DEC))
                        n = index.get(key)
                        if n is None:
                            n = index[key] = len(verts)
                            verts.append(key)
                        if not ids or ids[-1] != n:                 # a repeated vertex is no vertex
                            ids.append(n)
                    if len(ids) > 1 and ids[0] == ids[-1]:
                        ids.pop()
                    if len(ids) < 3:
                        continue
                    flat = [c for n in ids for c in verts[n]]
                    for t in viewer3d.triangulate_face(list(range(len(ids))), flat):
                        tri = (ids[t[0]], ids[t[1]], ids[t[2]])
                        if len(set(tri)) == 3:
                            tris.append(tri)
                done += 1
                if progress and done % 50 == 0:
                    progress(done, total)
            if not tris:
                continue
            base = _ascii_name(f"{group}_{lit}", 60)
            name, k = base, 2
            while name in used_names:                               # two different names that look alike
                tail = f"_{k}"
                name, k = base[:60 - len(tail)] + tail, k + 1
            used_names.add(name)
            objects.append({"name": name, "group": group, "lit": lit, "color": _rgb(colors.get(lit)),
                            "tris": tris})
    if progress:
        progress(total, total)
    return {"verts": verts, "objects": objects, "shift": shift}


def write_obj(path, models, colors, center=False, crs_text="", progress=None):
    """Write path (.obj) and the colours beside it (same name, .mtl).  Returns (triangles, objects)."""
    mesh = build_mesh(models, colors, center, progress)
    base = os.path.splitext(os.path.basename(path))[0]
    base = base.replace(" ", "_")          # 'mtllib my model.mtl' is read as two names by several programs
    mtl_name = base + ".mtl"
    ntri = 0
    # both files are written under temporary names and put in place together: an error leaves neither changed
    mtl_path = os.path.join(os.path.dirname(os.path.abspath(path)), mtl_name)
    with utils.atomic_open(mtl_path) as m, utils.atomic_open(path) as f:
        m.write("# Borehole Geology Sections - colours of the lithologies\n")
        for o in mesh["objects"]:
            r, g, b = (c / 255.0 for c in o["color"])
            m.write(f"newmtl {o['name']}\nKa {r:.4f} {g:.4f} {b:.4f}\nKd {r:.4f} {g:.4f} {b:.4f}\n"
                    "Ks 0 0 0\nd 1\n\n")
        f.write("# Borehole Geology Sections - 3D model export (Z is up, units: metres)\n")
        if crs_text:
            f.write("# coordinate system: " + str(crs_text).replace("\r", " ").replace("\n", " ") + "\n")
        if any(mesh["shift"]):
            f.write("# the model was moved: add %.2f %.2f %.2f to X Y Z for the original coordinates\n"
                    % mesh["shift"])
        f.write(f"mtllib {mtl_name}\n")
        for x, y, z in mesh["verts"]:
            f.write(f"v {x:.{DEC}f} {y:.{DEC}f} {z:.{DEC}f}\n")
        for o in mesh["objects"]:
            f.write(f"o {o['name']}\nusemtl {o['name']}\n")
            for i, j, k in o["tris"]:
                f.write(f"f {i + 1} {j + 1} {k + 1}\n")
            ntri += len(o["tris"])
    return ntri, len(mesh["objects"])


# ------------------------------------------------------------------ DXF
def _aci_table():
    """The AutoCAD colour index (1-255) as (r, g, b): 1-9 basic, 10-249 = 24 hues x 10 shades, 250-255 greys."""
    t = {1: (255, 0, 0), 2: (255, 255, 0), 3: (0, 255, 0), 4: (0, 255, 255), 5: (0, 0, 255), 6: (255, 0, 255),
         7: (255, 255, 255), 8: (128, 128, 128), 9: (192, 192, 192)}
    levels = (255, 204, 153, 127, 76)
    for g in range(24):
        h = g * 15.0 / 60.0
        sector, f = int(h) % 6, h - int(h)
        for n in range(10):
            v, s = levels[n // 2] / 255.0, 1.0 if n % 2 == 0 else 0.5
            p, q, u = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
            r, gg, b = ((v, u, p), (q, v, p), (p, v, u), (p, q, v), (u, p, v), (v, p, q))[sector]
            t[10 + g * 10 + n] = (round(r * 255), round(gg * 255), round(b * 255))
    for n, v in enumerate((51, 91, 132, 173, 214, 255)):
        t[250 + n] = (v, v, v)
    return t


_ACI = _aci_table()


def nearest_aci(rgb):
    return min(_ACI, key=lambda i: sum((a - b) ** 2 for a, b in zip(_ACI[i], rgb)))


def _put(f, *pairs):
    """Write DXF group code / value pairs."""
    for code, value in pairs:
        f.write(f"{code}\n{value}\n")


def write_dxf(path, models, colors, center=False, crs_text="", progress=None):
    """Write an ASCII DXF (R12, 3DFACE entities, one layer per lithology / model).  Returns (triangles, layers)."""
    mesh = build_mesh(models, colors, center, progress)
    verts = mesh["verts"]
    ntri = 0
    layers, taken = [], set()                       # 31 characters at most: unique names after the cut (0.30.11)
    for o in mesh["objects"]:
        base, k = o["name"][:31], 2
        name = base
        while name in taken:
            tail = f"_{k}"
            name, k = base[:31 - len(tail)] + tail, k + 1
        taken.add(name)
        layers.append(name)
    with utils.atomic_open(path) as f:
        _put(f, (999, "Borehole Geology Sections - 3D model export (Z is up, units: metres)"))
        if crs_text:
            _put(f, (999, "coordinate system: " + str(crs_text).replace("\r", " ").replace("\n", " ")))
        if any(mesh["shift"]):
            _put(f, (999, "the model was moved: add %.2f %.2f %.2f to X Y Z for the original coordinates"
                     % mesh["shift"]))
        _put(f, (0, "SECTION"), (2, "HEADER"), (9, "$ACADVER"), (1, "AC1009"), (0, "ENDSEC"))
        _put(f, (0, "SECTION"), (2, "TABLES"))
        _put(f, (0, "TABLE"), (2, "LTYPE"), (70, 1),
             (0, "LTYPE"), (2, "CONTINUOUS"), (70, 0), (3, "Solid line"), (72, 65), (73, 0), (40, "0.0"),
             (0, "ENDTAB"))
        _put(f, (0, "TABLE"), (2, "LAYER"), (70, len(mesh["objects"]) + 1))
        _put(f, (0, "LAYER"), (2, "0"), (70, 0), (62, 7), (6, "CONTINUOUS"))     # layer 0 is required by R12
        for o, layer in zip(mesh["objects"], layers):
            _put(f, (0, "LAYER"), (2, layer), (70, 0), (62, nearest_aci(o["color"])), (6, "CONTINUOUS"))
        _put(f, (0, "ENDTAB"), (0, "ENDSEC"), (0, "SECTION"), (2, "ENTITIES"))
        for o, layer in zip(mesh["objects"], layers):
            for tri in o["tris"]:
                a, b, c = verts[tri[0]], verts[tri[1]], verts[tri[2]]
                _put(f, (0, "3DFACE"), (8, layer))
                for n, (x, y, z) in enumerate((a, b, c, c)):                     # the 4th corner = the 3rd
                    _put(f, (10 + n, f"{x:.{DEC}f}"), (20 + n, f"{y:.{DEC}f}"), (30 + n, f"{z:.{DEC}f}"))
                ntri += 1
        _put(f, (0, "ENDSEC"), (0, "EOF"))
    return ntri, len(mesh["objects"])
