"""Terrain (DEM) of a 2D section - pure Python, no QGIS (tested in tests/test_terrain.py).

The ground between the boreholes of a section is normally the straight line between the collars.  With a DEM the
ground follows the relief along the section line: the profile of the DEM minus the straight line between the DEM
values at the collars (so the offset is zero at every borehole and the collars stay where the data put them).  The
whole section between the boreholes is moved up and down by this offset (the layers keep their thickness under the
ground), exactly as the panels of the fence model follow the DEM (model3d._dem_shift).

Usage (gui.create_section -> core.build_section_scene(terrain=...)):

    terr = make_terrain(line_xy, collars, dem, d0, d1)          # samples the DEM once (None = no usable data)
    off = terr.offsets(flat)                                    # a function d -> offset in metres
    ring2 = warp_ring(densify_ring(ring, ...), off, d0, kx, ky)
"""
import bisect
import math

MAX_SAMPLES = 600                # grid points of the DEM profile along a section
MIN_STEP = 0.5                   # m, the finest spacing of the profile
MAX_EDGE_POINTS = 4000           # a guard: one polygon edge never gets more inserted vertices than this
_EPS = 1e-9


def point_on_line(pts, d):
    """The point (x, y) at the distance `d` from the first vertex of the polyline `pts` [(x, y), ...].  Before the
    start and behind the end the first / last segment is extended (the boreholes beside the ends of a section line
    project to distances below 0 or above the length)."""
    segs = []
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        ln = math.hypot(bx - ax, by - ay)
        if ln > _EPS:
            segs.append((ax, ay, bx, by, ln))
    if not segs:
        return None
    if d <= 0.0:
        ax, ay, bx, by, ln = segs[0]
        return ax + (bx - ax) / ln * d, ay + (by - ay) / ln * d
    run = 0.0
    for ax, ay, bx, by, ln in segs:
        if d <= run + ln:
            t = (d - run) / ln
            return ax + (bx - ax) * t, ay + (by - ay) * t
        run += ln
    ax, ay, bx, by, ln = segs[-1]
    t = (d - (run - ln)) / ln
    return ax + (bx - ax) * t, ay + (by - ay) * t


def _finite(v):
    return v is not None and isinstance(v, (int, float)) and math.isfinite(v)


def _fill(values):
    """NoData (None) replaced by a linear interpolation between the neighbouring valid values (constant at the
    ends).  Returns None when there is no valid value at all."""
    n = len(values)
    good = [i for i, v in enumerate(values) if _finite(v)]
    if not good:
        return None
    out = list(values)
    for i in range(n):
        if _finite(out[i]):
            continue
        j = bisect.bisect_left(good, i)
        if j == 0:
            out[i] = values[good[0]]
        elif j == len(good):
            out[i] = values[good[-1]]
        else:
            a, b = good[j - 1], good[j]
            out[i] = values[a] + (values[b] - values[a]) * (i - a) / (b - a)
    return out


def _interp(xs, ys, x):
    """Linear interpolation (constant outside the range); xs ascending."""
    if not xs:
        return 0.0
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    j = bisect.bisect_right(xs, x)
    x0, x1 = xs[j - 1], xs[j]
    if x1 - x0 < _EPS:
        return ys[j]
    return ys[j - 1] + (ys[j] - ys[j - 1]) * (x - x0) / (x1 - x0)


class Offsets:
    """The vertical offset of the terrain (DEM relief minus the chord through the collars) as a function of the
    distance d along the section: piecewise linear, exactly 0 within `flat` of every collar."""

    def __init__(self, ds, offs, chord_d, chord_z):
        self.ds, self.offs = ds, offs
        self._cd, self._cz = chord_d, chord_z
        grounds = [self.ground(d) for d in ds]
        self.max_ground = max(grounds)
        self.min_off = min(min(offs), 0.0)
        self.max_off = max(max(offs), 0.0)

    def __call__(self, d):
        return _interp(self.ds, self.offs, d)

    def chord(self, d):
        """The straight ground line between the collars (constant beyond the outer ones)."""
        return _interp(self._cd, self._cz, d)

    def ground(self, d):
        """The ground elevation in the section: the chord plus the offset."""
        return self.chord(d) + self(d)

    def profile(self, d_from, d_to):
        """[(d, ground)] at the nodes between d_from and d_to, ends included (the line drawn as the terrain)."""
        out = [(d_from, self.ground(d_from))]
        out += [(d, self.ground(d)) for d in self.ds if d_from + _EPS < d < d_to - _EPS]
        out.append((d_to, self.ground(d_to)))
        return out


class Terrain:
    """The DEM sampled along a section: a regular grid d0 + k * step (k = 0..n) and the values at the collars."""

    def __init__(self, d0, step, heights, collar_d, collar_h, collar_z, coverage=1.0):
        self.d0, self.step = d0, step
        self.heights = heights                    # DEM values at the grid points (NoData already filled)
        self.collar_d, self.collar_h, self.collar_z = collar_d, collar_h, collar_z
        self.coverage = coverage                  # share of the grid points where the DEM had a value

    def grid(self):
        return [self.d0 + k * self.step for k in range(len(self.heights))]

    def offsets(self, flat=0.0):
        """The Offsets function; `flat` (m) = the offset is 0 up to this distance from a collar, so the polygons
        next to the borehole columns join the columns exactly."""
        flat = max(flat, 0.0)
        grid = self.grid()
        nodes = set(grid)
        for d in self.collar_d:
            nodes.update((d - flat, d, d + flat))
        ds = sorted(nodes)
        merged = []                                # nodes closer than 1 micrometre are one node
        for d in ds:
            if not merged or d - merged[-1] > 1e-6:
                merged.append(d)
        ds = merged
        offs = []
        for d in ds:
            if any(abs(d - c) <= flat + 1e-6 for c in self.collar_d):
                offs.append(0.0)
                continue
            offs.append(_interp(grid, self.heights, d) - _interp(self.collar_d, self.collar_h, d))
        return Offsets(ds, offs, self.collar_d, self.collar_z)


def make_terrain(line_xy, collars, dem, d0, d1, max_samples=MAX_SAMPLES, min_step=MIN_STEP):
    """Sample the DEM along the section line.  line_xy: [(x, y)] the section line (map units), collars: [(d, z)]
    the borehole collars in the section (distance along the line, elevation as drawn), dem(x, y) -> elevation or
    None (NoData), d0 / d1: the extent of the section along the line.  Returns a Terrain, or None when the DEM has
    no value along the line (another area / only NoData) or the line is degenerate."""
    if len(line_xy) < 2 or not collars or not (d1 > d0):
        return None
    span = d1 - d0
    n = max(8, min(int(max_samples), int(math.ceil(span / max(min_step, span / max_samples)))))
    step = span / n
    raw = []
    for k in range(n + 1):
        p = point_on_line(line_xy, d0 + k * step)
        h = None
        if p is not None:
            try:
                h = dem(p[0], p[1])
            except (ValueError, ArithmeticError):
                h = None
        raw.append(h if _finite(h) else None)
    valid = sum(1 for v in raw if v is not None)
    heights = _fill(raw)
    if heights is None:
        return None
    cs = sorted(collars)
    cd = [d for d, _z in cs]
    cz = [z for _d, z in cs]
    ch = []
    for d in cd:
        p = point_on_line(line_xy, d)
        h = None
        if p is not None:
            try:
                h = dem(p[0], p[1])
            except (ValueError, ArithmeticError):
                h = None
        ch.append(h if _finite(h) else None)
    gd = [d0 + k * step for k in range(n + 1)]
    ch = [h if h is not None else _interp(gd, heights, d) for h, d in zip(ch, cd)]
    return Terrain(d0, step, heights, cd, ch, cz, valid / float(n + 1))


# ------------------------------------------------------------------ polygons of the scene
def _edge_points(p, q, step_x, origin_x):
    """The vertices to insert on the edge p -> q (in the direction of the edge)."""
    (x1, y1), (x2, y2) = p, q
    if abs(x2 - x1) < _EPS:
        return []
    lo, hi = (x1, x2) if x1 < x2 else (x2, x1)
    k0 = int(math.floor((lo - origin_x) / step_x + _EPS)) + 1
    k1 = int(math.ceil((hi - origin_x) / step_x - _EPS)) - 1
    if k1 < k0:
        return []
    if k1 - k0 + 1 > MAX_EDGE_POINTS:
        k1 = k0 + MAX_EDGE_POINTS - 1
    ks = range(k0, k1 + 1) if x2 > x1 else range(k1, k0 - 1, -1)
    out = []
    for k in ks:
        x = origin_x + k * step_x
        out.append((x, y1 + (y2 - y1) * (x - x1) / (x2 - x1)))
    return out


def densify_ring(ring, step_x, origin_x=0.0):
    """Insert vertices on the edges of a ring [(x, y), ...] wherever an edge crosses the vertical lines
    x = origin_x + k * step_x.  The grid is ABSOLUTE (not counted from each edge), so two polygons that share a
    boundary get identical vertices on it and stay glued together after the warp."""
    if step_x <= 0 or len(ring) < 2:
        return list(ring)
    out = []
    n = len(ring)
    for i in range(n):
        out.append(tuple(ring[i]))
        out.extend(_edge_points(ring[i], ring[(i + 1) % n], step_x, origin_x))
    return out


def densify_line(pts, step_x, origin_x=0.0):
    """The same for an open polyline."""
    if step_x <= 0 or len(pts) < 2:
        return [tuple(p) for p in pts]
    out = []
    for i in range(len(pts) - 1):
        out.append(tuple(pts[i]))
        out.extend(_edge_points(pts[i], pts[i + 1], step_x, origin_x))
    out.append(tuple(pts[-1]))
    return out


def warp_points(pts, off, d0, kx, ky):
    """Move the scene points [(x, y)] vertically by the terrain offset: z' = z + off(d), d = d0 + x / kx, in scene
    units y' = y - off * ky."""
    return [(x, y - off(d0 + x / kx) * ky) for x, y in pts]
