"""Intrusive bodies (0.32.3): dikes, sills and plugs (stocks) as closed 3D solids.

Pure Python (no QGIS): the solids have the same form as every other model of the plugin - [(faces, litho)] with
faces = rings of (x, y, z) - so the viewer, the QGIS 3D layers, the OBJ / DXF export and the 2D sections cut
from the 3D model treat them like the layers.  They are ADDED to the layered model (they overlap the host rock:
the layers are not cut), the group is called GROUP.

kind   what it is                                                  needs
dike   an inclined plate (a vein) of a constant thickness          x, y (the centre of its top edge), azimuth of the
                                                                   strike, dip 1-90 (to the right of the strike),
                                                                   thickness, length, z_top, z_bottom
sill   a horizontal plate (a bedded intrusion)                     x, y (centre), azimuth of its length, length,
                                                                   width, thickness, z_top
plug   a vertical or tapering column (a plug, a stock)             x, y (centre of the top), radius, z_top, z_bottom,
                                                                   radius_bottom (optional: it widens / narrows)
"""
import math

GROUP = "Intrusions"
KINDS = ("dike", "sill", "plug")
MAX_SIZE = 1.0e6                # m, a sanity limit of every length
PLUG_SIDES = 32

_FIELDS = {"dike": ("x", "y", "z_top", "z_bottom", "azimuth", "dip", "thickness", "length"),
           "sill": ("x", "y", "z_top", "azimuth", "thickness", "length", "width"),
           "plug": ("x", "y", "z_top", "z_bottom", "radius")}


def _num(d, key, lo=None, hi=None):
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"'{key}' must be a number")
    v = float(v)
    if lo is not None and v < lo or hi is not None and v > hi:
        raise ValueError(f"'{key}' must be in {lo} .. {hi}")
    return v


def parse(raw):
    """One intrusion of a dict -> a checked dict (ValueError with a readable text for a bad one)."""
    if not isinstance(raw, dict):
        raise ValueError("an intrusion must be an object")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise ValueError("kind must be one of: " + ", ".join(KINDS))
    litho = str(raw.get("litho", "")).strip()[:200]
    if not litho:
        raise ValueError("the lithology (name) is empty")
    out = {"kind": kind, "litho": litho}
    for key in _FIELDS[kind]:
        if key in ("x", "y"):
            out[key] = _num(raw, key)
        elif key in ("z_top", "z_bottom"):
            out[key] = _num(raw, key, -MAX_SIZE, MAX_SIZE)
        elif key == "azimuth":
            out[key] = _num(raw, key, 0.0, 360.0) % 360.0
        elif key == "dip":
            out[key] = _num(raw, key, 1.0, 90.0)
        else:
            out[key] = _num(raw, key, 0.001, MAX_SIZE)
    if "z_bottom" in out and out["z_bottom"] >= out["z_top"]:
        raise ValueError("z_bottom must be below z_top")
    if kind == "plug":
        rb = raw.get("radius_bottom")
        out["radius_bottom"] = out["radius"] if rb in (None, "") else _num(raw, "radius_bottom", 0.001, MAX_SIZE)
    return out


def describe(it):
    """A one-line text of an intrusion for the list of the dialog."""
    k = it["kind"]
    if k == "dike":
        return (f"dike {it['litho']}: X {it['x']:.1f} Y {it['y']:.1f}, strike {it['azimuth']:.0f}°, "
                f"dip {it['dip']:.0f}°, {it['thickness']:g} x {it['length']:g} m, "
                f"z {it['z_top']:.1f} .. {it['z_bottom']:.1f}")
    if k == "sill":
        return (f"sill {it['litho']}: X {it['x']:.1f} Y {it['y']:.1f}, {it['length']:g} x {it['width']:g} m, "
                f"azimuth {it['azimuth']:.0f}°, thickness {it['thickness']:g}, top z {it['z_top']:.1f}")
    return (f"plug {it['litho']}: X {it['x']:.1f} Y {it['y']:.1f}, radius {it['radius']:g}"
            + (f" -> {it['radius_bottom']:g}" if abs(it["radius_bottom"] - it["radius"]) > 1e-9 else "")
            + f" m, z {it['z_top']:.1f} .. {it['z_bottom']:.1f}")


def _area2(ring):
    return sum(ring[i][0] * ring[(i + 1) % len(ring)][1] - ring[(i + 1) % len(ring)][0] * ring[i][1]
               for i in range(len(ring)))


def prism(ring, ztop, zbot, shift=(0.0, 0.0)):
    """A closed solid with the plan `ring` at ztop and the same ring moved by `shift` at zbot (parallel sides)."""
    ring = [(float(x), float(y)) for x, y in ring]
    if _area2(ring) < 0:
        ring.reverse()                                    # counter-clockwise from above: the faces look outwards
    top = [(x, y, ztop) for x, y in ring]
    bot = [(x + shift[0], y + shift[1], zbot) for x, y in ring]
    faces = [top, list(reversed(bot))]
    m = len(ring)
    for k in range(m):
        faces.append([bot[k], bot[(k + 1) % m], top[(k + 1) % m], top[k]])
    return faces


def dike_faces(it):
    az = math.radians(it["azimuth"])
    e = (math.sin(az), math.cos(az))                      # along the strike
    h = (math.cos(az), -math.sin(az))                     # the dip direction: to the right of the strike
    dip = math.radians(it["dip"])
    half_w = it["thickness"] / (2.0 * math.sin(dip))      # the horizontal half width (the thickness is perpendicular)
    half_l = it["length"] / 2.0
    ring = [(it["x"] + sx * half_l * e[0] + sw * half_w * h[0], it["y"] + sx * half_l * e[1] + sw * half_w * h[1])
            for sx, sw in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    run = (it["z_top"] - it["z_bottom"]) / math.tan(dip)  # the horizontal shift down the dip
    return prism(ring, it["z_top"], it["z_bottom"], (h[0] * run, h[1] * run))


def sill_faces(it):
    az = math.radians(it["azimuth"])
    e, h = (math.sin(az), math.cos(az)), (math.cos(az), -math.sin(az))
    hl, hw = it["length"] / 2.0, it["width"] / 2.0
    ring = [(it["x"] + a * hl * e[0] + b * hw * h[0], it["y"] + a * hl * e[1] + b * hw * h[1])
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return prism(ring, it["z_top"], it["z_top"] - it["thickness"])


def plug_faces(it, sides=PLUG_SIDES):
    if sides < 3:
        raise ValueError("a plug needs at least 3 sides")
    r0, r1 = it["radius"], it["radius_bottom"]
    ang = [2.0 * math.pi * k / sides for k in range(sides)]
    top = [(it["x"] + r0 * math.cos(a), it["y"] + r0 * math.sin(a), it["z_top"]) for a in ang]
    bot = [(it["x"] + r1 * math.cos(a), it["y"] + r1 * math.sin(a), it["z_bottom"]) for a in ang]
    faces = [top, list(reversed(bot))]
    for k in range(sides):
        a, b = k, (k + 1) % sides
        if abs(r0 - r1) < 1e-9:
            faces.append([bot[a], bot[b], top[b], top[a]])
        else:                                              # a tapering side is not flat: two triangles
            faces.append([bot[a], bot[b], top[b]])
            faces.append([bot[a], top[b], top[a]])
    return faces


def solids(items):
    """[intrusion dict] -> [(faces, litho)] (every item is checked by parse())."""
    out = []
    for raw in items:
        it = parse(raw)
        f = {"dike": dike_faces, "sill": sill_faces, "plug": plug_faces}[it["kind"]](it)
        out.append((f, it["litho"]))
    return out


def volume(faces):
    """The volume of a closed solid (m3) by the divergence theorem - a check of the orientation (positive)."""
    v = 0.0
    for ring in faces:
        for i in range(1, len(ring) - 1):
            a, b, c = ring[0], ring[i], ring[i + 1]
            v += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                  + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
    return v
