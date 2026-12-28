"""Own 3D viewer of the borehole models (WebGL2, no external libraries).

This module is pure Python (no QGIS / Qt imports): it converts the closed solids made by
`model3d` into compact triangle meshes and writes ONE self-contained HTML file (the viewer
`viewer3d.html` with the scene embedded).  The file is opened in the default web browser
(see `viewer3d_window.py`); nothing is downloaded and no server is needed.
"""
import base64
import contextlib
import json
import logging
import math
import os
import re
import stat
import tempfile
import time
from array import array
from collections import Counter

from . import accel

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "viewer3d.html")
PLACEHOLDER = "/*SCENE_JSON*/null"
_log = logging.getLogger(__name__)
MAX_EDGE_FACES = 400000          # above this number of faces the mesh wireframe is not exported ...
MAX_UNIT_FACES = 1500000         # ... and above this one not even the outlines of the units (just the surfaces)
SMOOTH_ANGLE = 45.0              # degrees: faces that meet at a larger angle keep a sharp edge (no smoothing across)
CREASE_ANGLE = 30.0              # degrees: an edge between faces that bend more than this is a unit outline
_COS_SMOOTH = math.cos(math.radians(SMOOTH_ANGLE))
_COS_CREASE = math.cos(math.radians(CREASE_ANGLE))
MAX_SECTION_LINE_POINTS = 200     # a section line sent by the viewer has at most this many points
_COS_SAME = math.cos(math.radians(3.0))      # smoothing that changes no normal by more than this is not exported


# ------------------------------------------------------------ triangulation
def _ear_clip(P, eps=None):
    """Ear clipping of a simple polygon given as a counter-clockwise list of (u, v).
    Returns triangles as index triples into P.  Collinear vertices are dropped, degenerate
    input never loops forever.  The tolerances follow the size of the polygon (like in
    core._bridge_holes), so thin millimetre wedges are not dropped as collinear: eps is the
    tolerance of the cross products (areas), leps that of the coordinates (lengths)."""
    n = len(P)
    scale = max((max(abs(p[0]), abs(p[1])) for p in P), default=0.0)
    if P:
        scale = max(scale, max(p[0] for p in P) - min(p[0] for p in P),
                    max(p[1] for p in P) - min(p[1] for p in P))
    scale = max(scale, 1e-9)
    if eps is None:
        eps = 1e-12 * scale * scale
    leps = 1e-11 * scale
    prev = [(i - 1) % n for i in range(n)]
    nxt = [(i + 1) % n for i in range(n)]

    def cross(i):
        a, c = P[prev[i]], P[nxt[i]]
        b = P[i]
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    reflex = {i for i in range(n) if cross(i) < -eps}
    tris = []
    remaining = n
    i = 0
    stall = 0

    def remove(i):
        a, c = prev[i], nxt[i]
        nxt[a], prev[c] = c, a
        reflex.discard(i)
        for k in (a, c):                       # the neighbours change their angle: classify again
            if cross(k) < -eps:
                reflex.add(k)
            else:
                reflex.discard(k)
        return c

    while remaining > 3:
        a, c = prev[i], nxt[i]
        cr = cross(i)
        if abs(cr) <= eps:                      # collinear: drop the vertex, no triangle
            i = remove(i)
            remaining -= 1
            stall = 0
            continue
        ear = cr > 0
        if ear and reflex:
            A, B, C = P[a], P[i], P[c]
            lox, hix = min(A[0], B[0], C[0]) - leps, max(A[0], B[0], C[0]) + leps
            loy, hiy = min(A[1], B[1], C[1]) - leps, max(A[1], B[1], C[1]) + leps
            for j in reflex:
                if j == a or j == c or j == i:
                    continue
                p = P[j]
                if p[0] < lox or p[0] > hix or p[1] < loy or p[1] > hiy:
                    continue
                if any(abs(p[0] - q[0]) <= leps and abs(p[1] - q[1]) <= leps for q in (A, B, C)):
                    continue                    # a duplicate of the ear's own vertex (hole bridge)
                d1 = (B[0] - A[0]) * (p[1] - A[1]) - (B[1] - A[1]) * (p[0] - A[0])
                d2 = (C[0] - B[0]) * (p[1] - B[1]) - (C[1] - B[1]) * (p[0] - B[0])
                d3 = (A[0] - C[0]) * (p[1] - C[1]) - (A[1] - C[1]) * (p[0] - C[0])
                if d1 >= -eps and d2 >= -eps and d3 >= -eps:
                    ear = False
                    break
        if ear:
            tris.append((a, i, c))
            i = remove(i)
            remaining -= 1
            stall = 0
            continue
        i = c
        stall += 1
        if stall > remaining:                   # degenerate polygon: force progress
            j0, best, k = i, None, i
            for _ in range(remaining):
                v = cross(k)
                if best is None or v > best:
                    best, j0 = v, k
                k = nxt[k]
            tris.append((prev[j0], j0, nxt[j0]))
            i = remove(j0)
            remaining -= 1
            stall = 0
    if remaining == 3:
        a = i
        if abs(cross(a)) > eps:                 # the last three may have become collinear
            tris.append((prev[a], a, nxt[a]))
    return tris


def _newell(pts):
    """Newell normal (not normalised) of a planar polygon given as a list of (x, y, z)."""
    nx = ny = nz = 0.0
    n = len(pts)
    for k in range(n):
        x1, y1, z1 = pts[k]
        x2, y2, z2 = pts[(k + 1) % n]
        nx += (y1 - y2) * (z1 + z2)
        ny += (z1 - z2) * (x1 + x2)
        nz += (x1 - x2) * (y1 + y2)
    return nx, ny, nz


def _tri_ok(p, t, nrm):
    """True when the triangle t of the polygon p has the same orientation as the polygon
    (a triangle on the other side - or a zero one - means a diagonal outside a concave quad)."""
    return _tri_side(p, t, nrm) > 0.0


def _tri_side(p, t, nrm):
    """The signed orientation of the triangle t of the polygon p against the normal nrm (> 0: the same side)."""
    a, b, c = (p[k] for k in t)
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    return cx * nrm[0] + cy * nrm[1] + cz * nrm[2]


def triangulate_face(ring, verts):
    """Triangles (index triples into `verts`, a flat [x, y, z, ...] list) of one planar face
    given as a ring of vertex indices."""
    n = len(ring)
    if n < 3:
        return []
    if n == 3:
        j = [3 * i for i in ring]               # a triangle of collinear / coincident vertices
        a, b, c = ((verts[k], verts[k + 1], verts[k + 2]) for k in j)   # has no area: drop it
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        wx, wy, wz = c[0] - b[0], c[1] - b[1], c[2] - b[2]
        longest2 = max(ux * ux + uy * uy + uz * uz, vx * vx + vy * vy + vz * vz,
                       wx * wx + wy * wy + wz * wz)
        # |cross| = 2 * area; relative to the longest edge squared, so thin but real slivers stay
        if math.sqrt(cx * cx + cy * cy + cz * cz) <= 1e-9 * longest2:
            return []
        return [tuple(ring)]

    # relative to the first corner: with map coordinates of millions of metres the normal (Newell) and the ear
    # test lose the small faces in rounding (0.33.1; triangles were missing in the OBJ / DXF export)
    ox, oy, oz = (verts[3 * ring[0] + t] for t in range(3))

    def xyz(k):
        j = 3 * ring[k]
        return verts[j] - ox, verts[j + 1] - oy, verts[j + 2] - oz

    if n == 4:                                  # quad: split along the shorter VALID diagonal
        p = [xyz(k) for k in range(4)]
        r = ring
        nrm = _newell(p)
        ok02 = _tri_ok(p, (0, 1, 2), nrm) and _tri_ok(p, (0, 2, 3), nrm)
        ok13 = _tri_ok(p, (1, 2, 3), nrm) and _tri_ok(p, (1, 3, 0), nrm)
        if ok02 or ok13:
            d02 = sum((p[0][t] - p[2][t]) ** 2 for t in range(3))
            d13 = sum((p[1][t] - p[3][t]) ** 2 for t in range(3))
            if ok02 and (d02 <= d13 or not ok13):
                return [(r[0], r[1], r[2]), (r[0], r[2], r[3])]
            return [(r[1], r[2], r[3]), (r[1], r[3], r[0])]
        # neither diagonal passes the test: a warped (slightly twisted) quad of a smooth solid.
        # Projecting it to one coordinate plane for ear clipping could cross the triangles, so
        # it is split along the shorter diagonal; a zero-area quad gives no triangles at all.
        if max(abs(nrm[0]), abs(nrm[1]), abs(nrm[2])) < 1e-12:
            return []
        # 0.30.11: the diagonal whose worse triangle lies least against the normal (a twisted NON-convex quad
        # must not get the outer diagonal); equal quality -> the shorter one
        q02 = min(_tri_side(p, (0, 1, 2), nrm), _tri_side(p, (0, 2, 3), nrm))
        q13 = min(_tri_side(p, (1, 2, 3), nrm), _tri_side(p, (1, 3, 0), nrm))
        d02 = sum((p[0][t] - p[2][t]) ** 2 for t in range(3))
        d13 = sum((p[1][t] - p[3][t]) ** 2 for t in range(3))
        scale = max(abs(q02), abs(q13), 1e-300)
        if abs(q02 - q13) <= 1e-9 * scale:
            use02 = d02 <= d13
        else:
            use02 = q02 > q13
        if use02:
            return [(r[0], r[1], r[2]), (r[0], r[2], r[3])]
        return [(r[1], r[2], r[3]), (r[1], r[3], r[0])]
    pts = [xyz(k) for k in range(n)]
    nx, ny, nz = _newell(pts)                   # Newell normal
    ax, ay, az = abs(nx), abs(ny), abs(nz)
    if max(ax, ay, az) < 1e-12:
        return []
    if az >= ax and az >= ay:
        uv = [(p[0], p[1]) for p in pts]
        sgn = 1.0 if nz > 0 else -1.0
    elif ax >= ay:
        uv = [(p[1], p[2]) for p in pts]
        sgn = 1.0 if nx > 0 else -1.0
    else:
        uv = [(p[2], p[0]) for p in pts]
        sgn = 1.0 if ny > 0 else -1.0
    if sgn < 0:                                 # make the polygon counter-clockwise
        order = list(range(n - 1, -1, -1))
    else:
        order = list(range(n))
    tris = _ear_clip([uv[k] for k in order])
    if sgn < 0:                                 # keep the winding of the ring: reverse the triangles
        return [(ring[order[a]], ring[order[c]], ring[order[b]]) for a, b, c in tris]
    return [(ring[order[a]], ring[order[b]], ring[order[c]]) for a, b, c in tris]


# ---------------------------------------------------------------- meshes
# Two tolerances are kept apart:
#  * the MERGE tolerance decides which vertices are one vertex (shared corners of neighbouring
#    solids; needed so that the walls between blocks of one lithology cancel and the solids have
#    no gaps).  It is a distance (every coordinate differs by at most the tolerance), not the
#    rounding of the coordinates, so two points 0.0001 m apart are never split by a rounding
#    boundary, and the stored coordinates are the real ones (they are not snapped to a grid);
#  * the RENDER precision is that of the float32 buffers sent to WebGL (the coordinates are
#    relative to the model centre).  A merge finer than that would only create triangles that
#    degenerate in the GPU, so the merge tolerance is never smaller than the float32 spacing at
#    the largest coordinate of the model (see merge_tolerance).
MERGE_TOL_MIN = 1e-4                 # m; 0.1 mm - thin layers (cm) are never merged
_F32_REL = 2.0 ** -23                # relative spacing of float32


def merge_tolerance(max_abs):
    """Merge tolerance [m] for a model whose largest coordinate (after the shift to the model
    centre; elevations are not shifted) is `max_abs` m: twice the float32 spacing there, at
    least MERGE_TOL_MIN."""
    try:
        m = abs(float(max_abs))
    except (TypeError, ValueError):
        m = 0.0
    if not math.isfinite(m):
        m = 0.0
    return max(MERGE_TOL_MIN, 2.0 * m * _F32_REL)


def _quantize(sx, sy, sz):
    """Unit vector -> three integers -127..127 with a canonical sign (the shader turns the normal to the viewer,
    so n and -n are the same: they must not split a vertex in two)."""
    q = [int(round(sx * 127)), int(round(sy * 127)), int(round(sz * 127))]
    if q[2] < 0 or (q[2] == 0 and (q[1] < 0 or (q[1] == 0 and q[0] < 0))):
        q = [-c for c in q]
    return q


def _smooth_py(pos, tri):
    """Reference (pure Python) of smooth_normals: per vertex AND triangle the area-weighted mean of the
    normals of the triangles around the vertex that bend by less than SMOOTH_ANGLE from that triangle."""
    nt = len(tri) // 3
    cr, un = [], []
    for t in range(nt):
        a, b, c = 3 * tri[3 * t], 3 * tri[3 * t + 1], 3 * tri[3 * t + 2]
        ux, uy, uz = pos[b] - pos[a], pos[b + 1] - pos[a + 1], pos[b + 2] - pos[a + 2]
        vx, vy, vz = pos[c] - pos[a], pos[c + 1] - pos[a + 1], pos[c + 2] - pos[a + 2]
        x, y, z = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        ln = math.sqrt(x * x + y * y + z * z)
        cr.append((x, y, z))
        un.append((x / ln, y / ln, z / ln) if ln > 0 else None)
    around = {}
    for t in range(nt):
        for j in range(3):
            around.setdefault(tri[3 * t + j], []).append(t)
    corner = [None] * (3 * nt)                  # canonical integer normal of every corner (None: degenerate)
    flat = True
    for t in range(nt):
        n0 = un[t]
        for j in range(3):
            if n0 is None:
                continue
            sx = sy = sz = 0.0
            for u in around[tri[3 * t + j]]:
                n1 = un[u]
                if n1 is None:
                    continue
                d = n0[0] * n1[0] + n0[1] * n1[1] + n0[2] * n1[2]
                if abs(d) > _COS_SMOOTH:
                    w = 1.0 if d > 0 else -1.0
                    sx, sy, sz = sx + w * cr[u][0], sy + w * cr[u][1], sz + w * cr[u][2]
            ln = math.sqrt(sx * sx + sy * sy + sz * sz)
            if ln <= 0:
                continue
            sx, sy, sz = sx / ln, sy / ln, sz / ln
            if abs(sx * n0[0] + sy * n0[1] + sz * n0[2]) < _COS_SAME:
                flat = False
            corner[3 * t + j] = tuple(_quantize(sx, sy, sz))
    return corner, flat


def _split_py(pos, tri, corner):
    """Positions / triangles with the vertices split by (vertex, normal); the first copy keeps the old index
    (the edge lines refer to it)."""
    pos2, tri2, nrm = array("f", pos), array("I", tri), array("b", [0]) * len(pos)
    assigned, used = {}, set()
    for k, v in enumerate(tri):
        q = corner[k] or (0, 0, 0)
        idx = assigned.get((v, q))
        if idx is None:
            if v not in used:
                idx = v
                used.add(v)
            else:
                idx = len(pos2) // 3
                pos2.extend(pos[3 * v:3 * v + 3])
                nrm.extend((0, 0, 0))
            assigned[(v, q)] = idx
            nrm[3 * idx], nrm[3 * idx + 1], nrm[3 * idx + 2] = q
        tri2[k] = idx
    return pos2, tri2, nrm


def _smooth_np(np, pos, tri):
    P = np.frombuffer(pos, dtype=np.float32).reshape(-1, 3).astype(np.float64)
    T = np.frombuffer(tri, dtype=np.uint32).reshape(-1, 3).astype(np.int64)
    nt, nv0 = len(T), len(P)
    cr = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    ln = np.linalg.norm(cr, axis=1)
    good = ln > 0
    un = np.zeros_like(cr)
    un[good] = cr[good] / ln[good][:, None]
    cv, ct = T.reshape(-1), np.repeat(np.arange(nt), 3)
    order = np.argsort(cv, kind="stable")
    sv, st = cv[order], ct[order]
    starts = np.flatnonzero(np.r_[True, sv[1:] != sv[:-1]])
    counts = np.diff(np.r_[starts, len(sv)])
    sm = np.zeros((3 * nt, 3))
    for d in np.unique(counts):                 # the vertices that have d triangles are done together
        sel = np.flatnonzero(counts == d)
        batch = max(1, 2_000_000 // int(d * d))
        for b0 in range(0, len(sel), batch):
            rows = starts[sel[b0:b0 + batch]][:, None] + np.arange(d)[None, :]
            tids, cidx = st[rows], order[rows]
            N, C = un[tids], cr[tids]
            D = np.einsum("ijk,ilk->ijl", N, N)
            w = np.where(np.abs(D) > _COS_SMOOTH, np.sign(D), 0.0)
            S = np.einsum("ijl,ilk->ijk", w, C)
            L = np.linalg.norm(S, axis=2)
            sm[cidx] = np.where(L[..., None] > 0, S / np.where(L > 0, L, 1.0)[..., None], 0.0)
    live = good[ct] & (np.abs(sm).sum(axis=1) > 0)
    if not live.any() or np.abs((sm * un[ct]).sum(axis=1))[live].min() >= _COS_SAME:
        return None                              # the normals would be the flat ones: nothing to export
    q = np.rint(sm * 127).astype(np.int64)
    flip = (q[:, 2] < 0) | ((q[:, 2] == 0) & ((q[:, 1] < 0) | ((q[:, 1] == 0) & (q[:, 0] < 0))))
    q[flip] *= -1
    keys = (cv << 24) | ((q[:, 0] + 128) << 16) | ((q[:, 1] + 128) << 8) | (q[:, 2] + 128)
    uniq, inv = np.unique(keys, return_inverse=True)
    vk = uniq >> 24
    first = np.r_[True, vk[1:] != vk[:-1]]
    new_index = np.where(first, vk, nv0 + np.cumsum(~first) - 1)
    pos2 = np.concatenate([P.astype(np.float32), P[vk[~first]].astype(np.float32)])
    nrm = np.zeros((nv0 + int((~first).sum()), 3), dtype=np.int8)
    nrm[new_index] = np.stack([((uniq >> 16) & 255) - 128, ((uniq >> 8) & 255) - 128, (uniq & 255) - 128], axis=1)
    out_pos, out_tri, out_nrm = array("f"), array("I"), array("b")
    out_pos.frombytes(pos2.tobytes())
    out_tri.frombytes(new_index[inv.reshape(-1)].astype(np.uint32).tobytes())
    out_nrm.frombytes(nrm.tobytes())
    return out_pos, out_tri, out_nrm


def smooth_normals(pos, tri):
    """Smoothed normals of a triangle mesh (pos = float array x, y, z, tri = vertex indices), or None when the
    mesh has nothing to smooth (blocks: every corner is a sharp one).  Returns (positions, triangles, normals):
    a vertex shared by faces that bend by more than SMOOTH_ANGLE is split into copies (the first copy keeps the
    old index), so the edges of blocks and of faults stay sharp while curved surfaces are smooth.  The normals
    are 3 signed bytes per vertex (-127..127 = -1..1).  NumPy is used when it is there (the same result)."""
    np = accel.numpy_module()
    if np is not None:
        try:
            return _smooth_np(np, pos, tri)
        except Exception as e:
            accel.note_fallback("smooth normals", e)
    corner, flat = _smooth_py(pos, tri)
    if flat:
        return None
    return _split_py(pos, tri, corner)


class _Mesh:
    def __init__(self, tol=MERGE_TOL_MIN):
        self.tol = float(tol) if tol and tol > 0 else MERGE_TOL_MIN
        self._h = 8.0 * self.tol                 # cell of the lookup grid; merge radius = h / 8
        self.cells = {}                          # grid cell -> indices of the vertices in it
        self.verts = []                          # flat x, y, z (float, real coordinates)
        self.faces = []                          # rings of vertex indices
        self.owner = []                          # body (solid) number of every face
        self.body = 0

    def vertex(self, x, y, z):
        h, tol, verts = self._h, self.tol, self.verts
        fx, fy, fz = x / h, y / h, z / h
        cx, cy, cz = math.floor(fx), math.floor(fy), math.floor(fz)
        # a point within tol of a cell border can have its partner in the neighbouring cell
        ox = (0, -1) if fx - cx < 0.125 else ((0, 1) if fx - cx > 0.875 else (0,))
        oy = (0, -1) if fy - cy < 0.125 else ((0, 1) if fy - cy > 0.875 else (0,))
        oz = (0, -1) if fz - cz < 0.125 else ((0, 1) if fz - cz > 0.875 else (0,))
        best, best_d = None, None               # the NEAREST vertex within tol (not the first one found:
        for dx in ox:                           # a chain of close points then joins the same representative)
            for dy in oy:
                for dz in oz:
                    for i in self.cells.get((cx + dx, cy + dy, cz + dz), ()):
                        k = 3 * i
                        if (abs(verts[k] - x) <= tol and abs(verts[k + 1] - y) <= tol
                                and abs(verts[k + 2] - z) <= tol):
                            d = (verts[k] - x) ** 2 + (verts[k + 1] - y) ** 2 + (verts[k + 2] - z) ** 2
                            if best_d is None or d < best_d:
                                best, best_d = i, d
        if best is not None:
            return best
        i = len(verts) // 3
        self.cells.setdefault((cx, cy, cz), []).append(i)
        verts.extend((float(x), float(y), float(z)))
        return i

    def add_face(self, ring3d, ox, oy):
        ring = []
        for x, y, z in ring3d:
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                return                           # NaN / Inf: the face cannot be placed, drop it
            i = self.vertex(x - ox, y - oy, z)
            if not ring or ring[-1] != i:
                ring.append(i)
        if len(ring) > 1 and ring[0] == ring[-1]:
            ring.pop()
        if len(ring) >= 3:
            self.faces.append(tuple(ring))
            self.owner.append(self.body)

    def _quad_vs_triangles(self, count, keys=None):
        """Indices of faces forming a wall between two blocks of the same lithology where one
        block has the wall as ONE quadrilateral and the neighbouring (pinching-out) block as
        TWO triangles (either diagonal): such a wall is inside the solid and is dropped too."""
        if keys is None:
            keys = [tuple(sorted(f)) for f in self.faces]
        tri_at = {}
        for i, f in enumerate(self.faces):
            if len(f) == 3:
                key = keys[i]
                if count[key] == 1:
                    tri_at[key] = i
        drop = set()
        if not tri_at:
            return drop
        for i, f in enumerate(self.faces):
            if len(f) != 4 or len(set(f)) != 4 or count[keys[i]] != 1:
                continue
            a, b, c, d = f
            for t1, t2 in (((a, b, c), (a, c, d)), ((a, b, d), (b, c, d))):   # the two diagonals
                i1, i2 = tri_at.get(tuple(sorted(t1))), tri_at.get(tuple(sorted(t2)))
                if i1 is not None and i2 is not None and i1 not in drop and i2 not in drop \
                        and self.owner[i] not in (self.owner[i1], self.owner[i2]):   # a wall BETWEEN bodies
                    drop.update((i, i1, i2))
                    break
        return drop

    def finish(self, edges, smooth=False):
        """Drop faces that appear twice (the wall between two blocks of the same lithology),
        triangulate, return (positions, triangles, edges, unit outlines, normals) as arrays.
        edges: True = every edge of the faces (wireframe) and the unit outlines, "unit" = only the unit
        outlines, False = none.  smooth: also the smoothed normals (None when they would not differ from the
        flat ones); the positions and triangles then have the vertices split where the normals differ."""
        keys = [tuple(sorted(f)) for f in self.faces]          # sorted once, used by every step below
        count = Counter(keys)
        drop = self._quad_vs_triangles(count, keys)
        owners = {}                              # face key -> the bodies it comes from
        for key, o in zip(keys, self.owner):
            owners.setdefault(key, set()).add(o)
        # faces met an even number of times are walls between two blocks (inside the solid) and
        # go all; an odd number (3 coplanar faces at a hole bridge: 2 inner + 1 outer) leaves ONE.
        # Twin faces of ONE body are no inner wall: they are the front and the back of a panel
        # so thin that its vertices were merged (width <= 2 * tol); one sheet of it stays
        # (the panel would vanish, while its bigger faces of 5+ vertices stayed).
        kept, once = [], set()
        for i, f in enumerate(self.faces):
            if i in drop:
                continue
            key = keys[i]
            single_body = len(owners[key]) == 1
            if len(f) in (3, 4):
                if (count[key] % 2 == 0 and not single_body) or key in once:
                    continue
                once.add(key)
            elif count[key] % 2 == 0 and not single_body:
                continue                         # the wall between two blocks, any number of vertices
            elif single_body:
                if key in once:                  # the coincident back of a collapsed panel face
                    continue
                once.add(key)
            kept.append(f)
        tri = array("I")
        for f in kept:
            for t in triangulate_face(f, self.verts):
                tri.extend(t)
        lines, outline = array("I"), array("I")
        if edges:
            self._edges(kept, edges is True, lines, outline)
        pos = array("f", self.verts)
        nrm = None
        if smooth and len(tri):
            res = smooth_normals(pos, tri)
            if res is not None:
                pos, tri, nrm = res
        return pos, tri, lines, outline, nrm

    def _edges(self, kept, wire, lines, outline):
        """lines <- every edge of the faces once (when wire); outline <- the edges that bound a unit: an edge of
        one face only, or one between faces that bend by more than CREASE_ANGLE (a wireframe shows the
        division of the faces as well, which hides the units)."""
        verts = self.verts
        first, seen, unit = {}, set(), set()
        for f in kept:
            m = len(f)
            nx, ny, nz = _newell([(verts[3 * i], verts[3 * i + 1], verts[3 * i + 2]) for i in f])
            ln = math.sqrt(nx * nx + ny * ny + nz * nz)
            nv = (nx / ln, ny / ln, nz / ln) if ln > 0 else None
            for k in range(m):
                a, b = f[k], f[(k + 1) % m]
                e = (a, b) if a < b else (b, a)
                if e not in seen:
                    seen.add(e)
                    first[e] = nv
                    if wire:
                        lines.extend(e)
                    continue
                n0 = first[e]
                if n0 is None or nv is None or abs(n0[0] * nv[0] + n0[1] * nv[1] + n0[2] * nv[2]) < _COS_CREASE:
                    unit.add(e)
        counts = Counter()
        for f in kept:                                  # edges of ONE face are the border of the surface
            m = len(f)
            for k in range(m):
                a, b = f[k], f[(k + 1) % m]
                counts[(a, b) if a < b else (b, a)] += 1
        for e in seen:
            if counts[e] == 1 or e in unit:
                outline.extend(e)


def _b64(arr):
    return base64.b64encode(arr.tobytes()).decode("ascii")


_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")


def _hex(c):
    """Colour as '#rrggbb' (QColor, (r, g, b) or a hex string); anything else is rejected, so a
    colour can never carry markup into the page."""
    if isinstance(c, str):
        h = c
    else:
        try:
            h = c.name()                         # QColor
        except AttributeError:
            r, g, b = c[:3]                      # (r, g, b) or (r, g, b, a)
            h = "#%02x%02x%02x" % (int(r), int(g), int(b))
    if not _HEX_RE.match(h):
        raise ValueError(f"Invalid colour: {h!r}")
    return h[:7].lower()                     # #rrggbb only: the page parses 6 digits (no alpha)


VIEWER_DEFAULTS = {          # start values of the viewer's own controls: key -> (kind, allowed values / limits)
    "bg_theme": ("choice", ("light_grey", "white", "dark")),
    "ortho": ("bool", None),
    "z_scale": ("float", (0.0, 30.0)),                # 0 = automatic
    "shading": ("choice", ("smooth", "flat")),
    "specular": ("float", (0.0, 1.0)),
    "depth_shade": ("float", (0.0, 1.0)),
    "pattern_strength": ("float", (0.0, 1.0)),
    "pattern_fill": ("choice", ("normal", "soft")),
    "nav_sensitivity": ("float", (0.2, 3.0)),
    "invert_y": ("bool", None),
    "label_size": ("choice", ("off", "small", "medium", "large")),
    "ssao": ("bool", None),
    "ssao_strength": ("float", (0.0, 1.0)),
}


def clean_defaults(defaults):
    """The start values for the viewer (SCENE.defaults) with every value checked: an unknown key, a value of
    the wrong kind or out of the limits is dropped (the viewer then uses its own default).  The values come
    from the settings of the plugin, so they are never trusted."""
    out = {}
    for key, value in (defaults or {}).items():
        spec = VIEWER_DEFAULTS.get(key)
        if spec is None:
            continue
        kind, rule = spec
        if kind == "bool" and isinstance(value, bool):
            out[key] = value
        elif kind == "choice" and value in rule:
            out[key] = value
        elif kind == "float" and isinstance(value, (int, float)) and not isinstance(value, bool) \
                and math.isfinite(value) and rule[0] <= value <= rule[1]:
            out[key] = float(value)
    return out


def clean_i18n(bundle):
    """The texts of the viewer in another language ({english: translated}); only short text pairs are kept."""
    out = {}
    for k, val in (bundle or {}).items():
        if isinstance(k, str) and isinstance(val, str) and len(k) <= 1000 and len(val) <= 1000:
            out[k] = val
    return out


def clean_strat(info):
    """The stratigraphic units of the viewer ({"order", "unit_of", "cover"}); {} when it is not usable."""
    if not isinstance(info, dict) or not isinstance(info.get("order"), list):
        return {}
    order = [u for u in info["order"] if isinstance(u, str) and 0 < len(u) <= 200][:500]
    raw_unit_of = info.get("unit_of")
    unit_of = ({str(k): v for k, v in raw_unit_of.items() if v in order}
               if isinstance(raw_unit_of, dict) else {})
    raw_cover = info.get("cover")
    cover = [u for u in (raw_cover if isinstance(raw_cover, list) else []) if u in order]
    units_of = {}
    raw_units_of = info.get("units_of")
    for k, us in (raw_units_of.items() if isinstance(raw_units_of, dict) else ()):
        if isinstance(us, list):
            ok = [u for u in us if u in order][:500]
            if ok:
                units_of[str(k)] = ok
    return ({"order": order, "unit_of": unit_of, "units_of": units_of, "cover": cover}
            if order and unit_of else {})


def _edges_note(edge_mode, edges, nfaces, bundle):
    """The note under the viewer when the wireframe was left out (translated with the viewer's bundle)."""
    if edge_mode is True or not edges:
        return ""
    bundle = bundle or {}

    def t(text):
        return bundle.get(text, text)
    head = t("The wireframe was not exported: the model has {} faces (the limit is {}).").format(
        f"{nfaces:,}", f"{MAX_EDGE_FACES:,}")
    tail = t("Only the outlines of the units are drawn.") if edge_mode == "unit" else t("The edges are off.")
    return f"{head} {tail}"


MAX_COLUMN_SEGMENTS = 100000


def _column_tables(columns):
    """(tables, intervals) of the coloured borehole columns: the index of every lithology / unit and what the page
    needs ({} and no intervals without columns)."""
    if not columns or not columns.get("intervals"):
        return {"li": {}, "ui": {}, "scene": {}}, {}
    intervals = columns["intervals"]
    lithos = sorted({str(iv[2]) for segs in intervals.values() for iv in segs})
    present = {iv[3] for segs in intervals.values() for iv in segs if iv[3]}
    units = [u for u in columns.get("units", ()) if u in present]
    units += sorted(present - set(units))

    def table(names, colours):
        return [[str(n), _hex(colours[n]) if n in colours else "#9a9a9a"] for n in names]
    mode = columns.get("mode")
    return ({"li": {n: i for i, n in enumerate(lithos)}, "ui": {u: i for i, u in enumerate(units)},
             "scene": {"mode": mode if mode in ("none", "litho", "strat") else "none",
                       "litho": table(lithos, columns.get("litho") or {}),
                       "strat": table(units, columns.get("strat") or {})}}, intervals)


def build_scene(models, colors, boreholes=None, title="3D model", edges=True,
                progress=None, textures=None, defaults=None, smooth=True, i18n=None, hidden=None,
                i18n_cs=None, lang="en", strat=None, columns=None):
    """models: [(group name, [(faces, litho)])] with faces = rings of (x, y, z) map coordinates.
    colors: litho -> QColor / '#rrggbb'.  boreholes: core.Borehole objects (traces + labels).
    textures: {litho: (pattern code, PNG bytes of a square tile - black pattern on a transparent
    background, aspect = tile width / height)} for the lithology textures of the viewer.
    defaults: start values of the viewer's controls (see VIEWER_DEFAULTS); smooth: export the smoothed
    normals of the curved surfaces (Shading: Smooth in the viewer).
    columns (0.33.1): {"mode": "none" | "litho" | "strat", "intervals": {borehole name: [(top, bottom, litho,
    unit)]}, "litho": {name: colour}, "strat": {unit: colour}, "units": [units, youngest first]} - the coloured
    borehole columns; with them `models` may be empty (only the boreholes are shown).
    Returns a JSON-able dict."""
    xs0 = ys0 = math.inf
    xs1 = ys1 = -math.inf
    zabs = 0.0
    nfaces = 0
    for _g, solids in models:
        for faces, _lit in solids:
            for ring in faces:
                nfaces += 1
                for x, y, z in ring:
                    if abs(z) > zabs:
                        zabs = abs(z)
                    if x < xs0:
                        xs0 = x
                    if x > xs1:
                        xs1 = x
                    if y < ys0:
                        ys0 = y
                    if y > ys1:
                        ys1 = y
    bhs = list(boreholes or [])
    for b in bhs:
        for x, y, _z in (b.point_at(0.0), b.point_at(b.depth)):
            xs0, xs1 = min(xs0, x), max(xs1, x)
            ys0, ys1 = min(ys0, y), max(ys1, y)
    if not math.isfinite(xs0):
        raise ValueError("The model is empty.")
    ox, oy = round((xs0 + xs1) / 2.0), round((ys0 + ys1) / 2.0)
    # edge buffers only when asked for; a huge model gets the outlines of its units but no wireframe
    edge_mode = False
    if edges:
        edge_mode = True if nfaces <= MAX_EDGE_FACES else ("unit" if nfaces <= MAX_UNIT_FACES else False)
    want_edges = bool(edge_mode)
    # vertices are merged within a distance that is not finer than the float32 buffers of WebGL
    tol = merge_tolerance(max(xs1 - ox, ox - xs0, ys1 - oy, oy - ys0, zabs))

    meshes = []
    zmin = zmax = None
    total = sum(len(s) for _g, s in models) or 1
    done = 0
    for group, solids in models:
        by_lit = {}
        for faces, lit in solids:
            by_lit.setdefault(lit, []).append(faces)
        for lit, bodies in sorted(by_lit.items(), key=lambda kv: str(kv[0])):
            mesh = _Mesh(tol)
            for faces in bodies:
                mesh.body += 1
                for ring in faces:
                    mesh.add_face(ring, ox, oy)
                done += 1
                if progress and done % 100 == 0:
                    progress(done / total)
            pos, tri, lines, outline, nrm = mesh.finish(edge_mode, smooth)
            if not len(tri):
                continue
            zs = pos[2::3]
            lo, hi = min(zs), max(zs)
            zmin = lo if zmin is None else min(zmin, lo)
            zmax = hi if zmax is None else max(zmax, hi)
            meshes.append({"group": group, "litho": str(lit), "pos": _b64(pos),
                           "tri": _b64(tri), "edge": _b64(lines) if len(lines) else "",
                           "unit": _b64(outline) if len(outline) else "",
                           "nrm": _b64(nrm) if nrm is not None else "",
                           "ntri": len(tri) // 3})
    col, intervals = _column_tables(columns)
    if not meshes and not any(intervals.get(b.name) for b in bhs):
        raise ValueError("The model has no faces to show.")
    seg_total = 0

    traces = []
    for b in bhs:
        n = 1 if b.dip <= 0.01 else 24
        pts = []
        for k in range(n + 1):
            x, y, z = b.point_at(b.depth * k / n)
            pts += [round(x - ox, 3), round(y - oy, 3), round(z, 3)]
        traces.append({"name": str(b.name), "pts": pts, "depth": round(b.depth, 2)})
        low, high = pts[-1], pts[2]
        segs = []
        for top, bottom, litho, unit in intervals.get(b.name, ()):
            x1, y1, z1 = b.point_at(top)
            x2, y2, z2 = b.point_at(bottom)
            segs.append([round(x1 - ox, 3), round(y1 - oy, 3), round(z1, 3),
                         round(x2 - ox, 3), round(y2 - oy, 3), round(z2, 3),
                         col["li"][litho], col["ui"].get(unit, -1)])
            low, high = min(low, z2), max(high, z1)
        if segs:
            traces[-1]["seg"] = segs
            seg_total += len(segs)
            if seg_total > MAX_COLUMN_SEGMENTS:
                raise ValueError(f"Too many layers for coloured borehole columns (more than {MAX_COLUMN_SEGMENTS}) "
                                 "- show fewer boreholes.")
        zmin = low if zmin is None else min(zmin, low)
        zmax = high if zmax is None else max(zmax, high)
    tex, litho_tex = [], {}
    used = {m["litho"] for m in meshes}
    for lit, (code, png, asp) in sorted((textures or {}).items(), key=lambda kv: str(kv[0])):
        if str(lit) not in used or not png:
            continue
        if all(t["code"] != code for t in tex):
            tex.append({"code": code, "asp": round(float(asp), 4),
                        "png": "data:image/png;base64," + base64.b64encode(png).decode("ascii")})
        litho_tex[str(lit)] = code
    sc = {
        "title": title,
        "tex": tex, "litho_tex": litho_tex,
        "origin": [ox, oy],
        "groups": [g for g, s in models if s],
        "colors": {str(k): _hex(v) for k, v in colors.items()},
        "meshes": meshes,
        "boreholes": traces,
        "columns": col["scene"],
        "edges": bool(want_edges),
        "edges_on": bool(want_edges),
        "edge_kinds": "all" if edge_mode is True else ("unit" if edge_mode == "unit" else ""),
        "edges_note": _edges_note(edge_mode, edges, nfaces, i18n),
        "defaults": clean_defaults(defaults),
        "i18n": clean_i18n(i18n),
        "i18n_cs": clean_i18n(i18n_cs),       # always there: the language can be switched in the viewer (0.30.3)
        "lang": lang if lang in ("en", "cs") else "en",
        "strat": clean_strat(strat),
        "hidden": [str(h) for h in (hidden or [])][:5000],
        "zmin": zmin, "zmax": zmax,
    }
    return sc


# ---------------------------------------------------------------- html output
def _json_for_html(obj):
    """JSON that can sit inside a <script>: no '<', '>', '&' or line separators survive."""
    return (json.dumps(obj, separators=(",", ":"), allow_nan=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
            # a name must not contain /* or */ (the template marks its placeholders with them)
            .replace("/*", "\\u002f*").replace("*/", "*\\u002f"))


BRIDGE_PLACEHOLDER = "/*BRIDGE_JSON*/null"
CSP_NO_CONNECT = "connect-src 'none'"


def render_html(scene, bridge=None):
    """The viewer page with the scene embedded.  bridge = {"port": int, "token": str} of the local HTTP bridge
    to QGIS (see viewer3d_window.SectionBridge): the page may then send a 2D section to QGIS, and ONLY to
    http://127.0.0.1:<port> (the Content-Security-Policy of the page is opened for that one address)."""
    with open(TEMPLATE, "r", encoding="utf-8") as fh:
        html = fh.read()
    if PLACEHOLDER not in html:
        raise RuntimeError("viewer3d.html is damaged (scene placeholder missing).")
    if BRIDGE_PLACEHOLDER not in html or CSP_NO_CONNECT not in html:
        raise RuntimeError("viewer3d.html is damaged (bridge placeholder missing).")
    if bridge is not None:
        port, token = int(bridge["port"]), str(bridge["token"])
        if not (0 < port < 65536) or not re.fullmatch(r"[A-Za-z0-9_-]{16,100}", token):
            raise ValueError("Invalid bridge settings.")
        html = html.replace(CSP_NO_CONNECT, f"connect-src http://127.0.0.1:{port}", 1)
        html = html.replace(BRIDGE_PLACEHOLDER, _json_for_html({"port": port, "token": token}), 1)
    # "<" only occurs inside JSON strings, where \u003c means the same: no "</script>", "<!--"
    # or "<script" sequence from the data can ever reach the HTML parser
    return html.replace(PLACEHOLDER, _json_for_html(scene), 1)


# ------------------------------------------------- 2D section requested in the viewer (0.29.0)
SECTION_SCHEMA = "borehole_sections.section3d"
SECTION_VERSION = 2          # 2 (0.32.1): the optional "plane" (an inclined section plane)
SECTION_FILE_SUFFIX = ".section3d.json"
MAX_SECTION_BYTES = 5 * 1024 * 1024
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_COORD_LIMIT = 1e8


def _num(v, what, lo=-_COORD_LIMIT, hi=_COORD_LIMIT):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError(f"{what} must be a number between {lo:g} and {hi:g}.")
    return float(v)


def _text(v, what, limit, default=""):
    if v is None:
        return default
    if not isinstance(v, str):
        raise ValueError(f"{what} must be a text.")
    return _CTRL_RE.sub(" ", v).strip()[:limit]


def _sources(v):
    """The model group(s) to cut: None (all), a name, or a list of names -> None or a list of names."""
    if v is None or v == "":
        return None
    items = [v] if isinstance(v, str) else v
    if not isinstance(items, list) or len(items) > 100 or any(not isinstance(i, str) for i in items):
        raise ValueError("source must be a name of a model, a list of names, or null.")
    names = [_text(i, "source", 256) for i in items]
    return [n for n in names if n] or None


def _colour(v, what):
    if not isinstance(v, str) or not _HEX_RE.match(v):
        raise ValueError(f"{what} must be a colour #rrggbb.")
    return v[:7].lower()


def _plane(raw, npoints):
    """The optional inclined plane of a section definition: None (vertical) or {"dip", "side": 1 | -1, "z_ref"}."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("plane must be an object.")
    dip = _num(raw.get("dip", 90.0), "plane dip", 1.0, 90.0)
    if dip >= 90.0 - 1e-9:
        return None                                    # a vertical plane is the usual section
    if npoints != 2:
        raise ValueError("An inclined plane needs a straight line of two points.")
    side = raw.get("side", "left")
    if side not in ("left", "right"):
        raise ValueError("plane side must be 'left' or 'right'.")
    zr = raw.get("z_ref")
    return {"dip": dip, "side": 1 if side == "left" else -1, "z_ref": None if zr is None else _num(zr, "plane z_ref")}


def validate_section_request(obj):
    """The definition of a 2D section sent by the viewer (JSON) checked and cleaned; ValueError with a clear
    message when it is not usable.  Nothing in it is trusted: the file / the request comes from outside.

    {"schema": "borehole_sections.section3d", "version": 1, "name": text, "line": [[x, y], ...] (2 - 200 points,
    coordinates of the working CRS of the model), "buffer": metres (corridor of the boreholes), "source": name(s) of
    the model group(s) or null (all), "include_faults": bool, "faults": [{"name", "color", "corners": [[x, y, z] x4],
    "dip", "dip_direction"}], "lithologies": {"colors": {name: "#rrggbb"}, "hidden": [name]},
    "vertical_scale": 0.5 - 30 or null, "add_line_to_map": bool,
    "plane": {"dip": 1 - 90 degrees, "side": "left" | "right", "z_ref": elevation of the line or null} (version 2,
    optional: an inclined plane through the line, which must then be straight; without it or with dip 90 the plane
    is vertical)}"""
    if not isinstance(obj, dict):
        raise ValueError("The section definition must be a JSON object.")
    if obj.get("schema") != SECTION_SCHEMA:
        raise ValueError("This is not a section definition of the 3D viewer.")
    ver = obj.get("version")
    if isinstance(ver, bool) or not isinstance(ver, int) or not 1 <= ver <= SECTION_VERSION:
        raise ValueError(f"Unsupported version of the section definition: {ver!r}.")
    line = obj.get("line")
    if not isinstance(line, list) or not 2 <= len(line) <= MAX_SECTION_LINE_POINTS:
        raise ValueError(f"The line needs 2 to {MAX_SECTION_LINE_POINTS} points.")
    pts = []
    for k, p in enumerate(line):
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise ValueError(f"Point {k + 1} of the line must be [x, y].")
        pts.append((_num(p[0], "X"), _num(p[1], "Y")))
    if sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])) < 1e-6:
        raise ValueError("The section line has no length.")
    buf = obj.get("buffer", 50.0)
    out = {
        "name": _text(obj.get("name"), "name", 80) or "3D section",
        "line": pts,
        "buffer": _num(buf, "buffer", 0.0, 1e6),
        "source": _sources(obj.get("source")),
        "include_faults": obj.get("include_faults", True) is not False,
        "add_line_to_map": obj.get("add_line_to_map", False) is True,
    }
    vs = obj.get("vertical_scale")
    out["vertical_scale"] = None if vs is None else _num(vs, "vertical_scale", 0.0, 30.0)
    out["plane"] = _plane(obj.get("plane"), len(pts))
    faults = obj.get("faults")
    faults = [] if faults is None else faults
    if not isinstance(faults, list) or len(faults) > 100:
        raise ValueError("At most 100 faults are accepted.")
    out["faults"] = []
    for k, f in enumerate(faults):
        if not isinstance(f, dict):
            raise ValueError(f"Fault {k + 1} must be an object.")
        corners = f.get("corners")
        if not isinstance(corners, list) or len(corners) != 4 or any(
                not isinstance(c, (list, tuple)) or len(c) != 3 for c in corners):
            raise ValueError(f"Fault {k + 1} needs four corners [x, y, z].")
        out["faults"].append({
            "name": _text(f.get("name"), "fault name", 60) or f"Fault {k + 1}",
            "color": _colour(f.get("color", "#d9302c"), "fault colour"),
            "corners": [(_num(c[0], "X"), _num(c[1], "Y"), _num(c[2], "Z")) for c in corners],
            "dip": _num(f.get("dip", 60.0), "dip", 0.0, 90.0),
            "dip_direction": _num(f.get("dip_direction", 0.0), "dip direction", -720.0, 720.0) % 360.0})
    lit = obj.get("lithologies")
    lit = {} if lit is None else lit
    if not isinstance(lit, dict):
        raise ValueError("lithologies must be an object.")
    cols, hidden = lit.get("colors", {}), lit.get("hidden", [])
    if not isinstance(cols, dict) or len(cols) > 5000 or not isinstance(hidden, list) or len(hidden) > 5000:
        raise ValueError("The lists of lithologies are not valid (at most 5000 items).")
    out["colors"] = {_text(k, "lithology", 256): _colour(v, "lithology colour") for k, v in cols.items()}
    out["hidden"] = [_text(h, "lithology", 256) for h in hidden if isinstance(h, str)]
    return out


def preview_payload(cut, boreholes, marks=None):
    """The answer of the bridge to a preview request (0.30.4): the polygons of the cut {"ring": [[d, z]], "lit"},
    the length and the elevation range, and the boreholes [{"name", "d", "layers": [[z_top, z_bottom, lit]]}] (d =
    distance along the line).  Raises ValueError when the cut is too big for the viewer."""
    polys, n = [], 0
    zs = []
    for ring, lit, _age in cut["polys"]:
        n += len(ring)
        if n > MAX_PREVIEW_POINTS:
            raise ValueError("The section is too detailed for the preview in the viewer - send it to QGIS.")
        polys.append({"ring": [[round(d, 2), round(z, 2)] for d, z in ring], "lit": str(lit)})
        zs.extend(z for _d, z in ring)
    bhs = []
    for b in boreholes[:500]:
        lay = [[round(a, 2), round(c, 2), str(lit)] for a, c, lit in b["layers"][:500]]
        zs.extend(v for row in lay for v in row[:2])
        bhs.append({"name": str(b["name"])[:80], "d": round(b["d"], 2), "layers": lay})
    if not zs:
        raise ValueError("The plane does not cut the model: nothing to show.")
    brk = [{"d": round(b["d"], 2), "turn": round(b["turn"], 1), "az_before": round(b["az_before"], 1),
            "az_after": round(b["az_after"], 1)} for b in (cut.get("breaks") or [])[:200]]
    pts = [{"name": str(m["name"])[:80], "d": round(m["d"], 2), "z": round(m["z"], 2)} for m in (marks or [])[:500]]
    zs.extend(m["z"] for m in pts)
    fr = cut.get("plane")
    plane = None if not fr else {"dip": round(fr["dip"], 1), "dip_direction": round(fr["dip_direction"], 1),
                                 "z_ref": round(fr["z_ref"], 2)}
    return {"length": round(float(cut["length"]), 2), "zmin": min(zs), "zmax": max(zs), "polys": polys,
            "boreholes": bhs, "open": int(cut.get("open", 0)), "breaks": brk, "marks": pts, "plane": plane}


def _read_regular(path, limit, too_large):
    """The bytes of a regular file (at most limit), checked on the OPEN file (no swap between the check and the
    read); a pipe or a device does not block the opening."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except IsADirectoryError as e:
        raise ValueError("This is not a regular file.") from e
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("This is not a regular file.")
        if st.st_size > limit:
            raise ValueError(too_large)
        with os.fdopen(fd, "rb") as fh:
            fd = None
            return fh.read(limit + 1)
    finally:
        if fd is not None:
            os.close(fd)


def load_section_file(path):
    """Read and check a *.section3d.json file (the fallback of the bridge): a regular file of at most 5 MB, UTF-8,
    a valid definition.  Raises ValueError / OSError with a message for the user."""
    raw = _read_regular(path, MAX_SECTION_BYTES, "The section file is too large (more than 5 MB).")
    return parse_section_json(raw)


def parse_section_json(raw):
    """bytes / text of a section definition -> the checked definition (see validate_section_request)."""
    if len(raw) > MAX_SECTION_BYTES:
        raise ValueError("The section definition is too large (more than 5 MB).")
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        obj = json.loads(text)
    except (UnicodeDecodeError, ValueError) as e:
        raise ValueError(f"The section definition is not valid JSON ({e}).") from e
    return validate_section_request(obj)


# ------------------------------------------------- several sections at once (0.29.1)
SECTIONS_SCHEMA = "borehole_sections.sections3d"
SECTIONS_FILE_SUFFIX = ".sections3d.json"
MAX_SECTIONS = 100               # sections in one batch
MAX_BATCH_BYTES = 8 * 1024 * 1024
MAX_PREVIEW_POINTS = 400_000                 # points of the polygons sent back to the viewer for the preview
SECTION_OUTPUTS = ("windows", "files")


def validate_sections_request(obj):
    """The batch of sections sent by the viewer (all the checked sections of its list), checked and cleaned.

    {"schema": "borehole_sections.sections3d", "version": 1, "output": "windows" | "files", "ties": bool (mark the
    crossings of the sections), "sections": [one definition of validate_section_request each, 1 - 100]}.
    Returns {"output", "ties", "sections": [cleaned definitions with UNIQUE names]}.  A single definition
    (schema borehole_sections.section3d) is accepted too and gives a batch of one."""
    if isinstance(obj, dict) and obj.get("schema") == SECTION_SCHEMA:
        return {"output": "windows", "ties": False, "sections": [validate_section_request(obj)]}
    if not isinstance(obj, dict) or obj.get("schema") != SECTIONS_SCHEMA:
        raise ValueError("This is not a list of sections of the 3D viewer.")
    ver = obj.get("version")
    if isinstance(ver, bool) or not isinstance(ver, int) or not 1 <= ver <= SECTION_VERSION:
        raise ValueError(f"Unsupported version of the list of sections: {ver!r}.")
    output = obj.get("output", "windows")
    if output not in SECTION_OUTPUTS:
        raise ValueError("output must be 'windows' or 'files'.")
    items = obj.get("sections")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_SECTIONS:
        raise ValueError(f"The list needs 1 to {MAX_SECTIONS} sections.")
    sections, used = [], set()
    for k, item in enumerate(items):
        try:
            sec = validate_section_request(item)
        except ValueError as e:
            raise ValueError(f"Section {k + 1}: {e}") from e
        base, n = sec["name"], 1
        while sec["name"].lower() in used:                       # the names become file names: keep them different
            n += 1
            sec["name"] = f"{base[:70]} ({n})"
        used.add(sec["name"].lower())
        sections.append(sec)
    return {"output": output, "ties": obj.get("ties", True) is not False, "sections": sections}


def parse_sections_json(raw):
    """bytes / text of a list of sections (or of a single section) -> the checked batch."""
    if len(raw) > MAX_BATCH_BYTES:
        raise ValueError("The list of sections is too large (more than 8 MB).")
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        obj = json.loads(text)
    except (UnicodeDecodeError, ValueError) as e:
        raise ValueError(f"The section file is not valid JSON ({e}).") from e
    return validate_sections_request(obj)


def load_sections_file(path):
    """Read and check a *.sections3d.json (a list) or *.section3d.json (one section) file: a regular file of at most
    8 MB, UTF-8.  Raises ValueError / OSError with a message for the user."""
    raw = _read_regular(path, MAX_BATCH_BYTES, "The section file is too large (more than 8 MB).")
    return parse_sections_json(raw)


_PREFIX = "borehole_3d_"


def _same_dir(a, b):
    """True when two directories are the same one (real paths: /var -> /private/var on macOS)."""
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def is_viewer_file(path):
    """True for a viewer file made by write_html: an .html file whose name starts with the plugin
    prefix, lying directly in the viewer directory (compared by real paths), a regular file and
    not a link.  Anything else (another program, a URL, a link) is never opened or deleted."""
    try:
        return (isinstance(path, str)
                and os.path.basename(path).startswith(_PREFIX)
                and path.lower().endswith(".html")
                and _same_dir(os.path.dirname(os.path.abspath(path)), _viewer_dir())
                and stat.S_ISREG(os.lstat(path).st_mode))
    except OSError as e:                      # includes ViewerDirError
        _log.debug("%s is not a viewer file: %s", path, e)
        return False


def remove_file(path):
    """Delete a viewer file made by write_html (never any other file, see is_viewer_file)."""
    try:
        if is_viewer_file(path):
            os.remove(path)
    except OSError as e:
        _log.debug("viewer file %s was not removed: %s", path, e)


class ViewerDirError(OSError):
    """No private directory for the viewer files is available (the files hold geological data,
    so a shared directory is never used as a fallback)."""


def _viewer_dir():
    """Directory of the viewer files: the temp directory when it is private to this user (the
    per-user temp folder of macOS, Windows TEMP inside the profile), otherwise (the shared /tmp
    of Linux, whose listing shows the names and times of the files to every local user, or a
    Windows TEMP outside the profile) a folder .borehole_sections_tmp in the user's home
    directory (mode 0700), which only the user (and administrators) can read.
    When that private folder cannot be made or verified, ViewerDirError is raised: the shared
    temp directory is NOT used as a fallback."""
    d = tempfile.gettempdir()      # nosec B108 - used only when it is private (_temp_dir_is_private)
    if _temp_dir_is_private():
        return d
    sub = os.path.join(os.path.expanduser("~"), ".borehole_sections_tmp")
    try:
        os.makedirs(sub, mode=0o700, exist_ok=True)
    except OSError as e:
        raise ViewerDirError(
            f"the private directory {sub} cannot be made ({e}); "
            "the viewer file is not written to a shared temporary directory") from e
    problem = _private_dir_problem(sub)
    if problem:
        raise ViewerDirError(f"the directory {sub} is not private ({problem}); "
                             "the viewer file is not written there")
    return sub


def _private_dir_problem(path):
    """Why `path` cannot hold private files (empty string when it can).  Checked on the
    directory itself (no link followed): a real directory; on POSIX owned by this user and not
    accessible to group or others (a looser mode of our own directory is tightened first).
    Windows ACLs are not inspected: the folder lies in the user profile, which is private."""
    try:
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return "not a regular directory"
        if hasattr(os, "getuid"):
            if st.st_uid != os.getuid():
                return "owned by another user"
            if st.st_mode & 0o077:
                os.chmod(path, 0o700)  # nosec B103 - owner-only directory permissions (rwx------)
                if os.lstat(path).st_mode & 0o077:
                    return "its permissions cannot be restricted"
    except OSError as e:
        return str(e)
    return ""


def _temp_dir_is_private():
    """Is the temp directory private to this user (nobody else can even list the names and
    times of the viewer files)?  POSIX: owned by this user and closed to group and others (the
    per-user macOS temp folder; the shared /tmp of Linux, mode 1777, is not).  Windows has no
    getuid(), so the temp directory must lie inside the user profile (a shared TEMP such as
    C:\\Temp is not private)."""
    if hasattr(os, "getuid"):
        try:
            st = os.stat(tempfile.gettempdir())      # nosec B108 - its owner and mode are checked
        except OSError:
            return False
        return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077
    profile = os.environ.get("USERPROFILE")
    if not profile:
        return False
    tmp, prof = (os.path.normcase(os.path.realpath(p)) for p in (tempfile.gettempdir(), profile))
    try:
        return os.path.commonpath([tmp, prof]) == prof
    except ValueError:                                # different drives
        return False


def remove_old_files(*a, **k):
    """Public name of the age cleanup (used when the plugin starts)."""
    _remove_old_files(*a, **k)


def _remove_old_files(max_age=2 * 3600):
    """Remove viewer files of this plugin older than two hours (the browser timer is one hour) from the
    temp directory (only regular files owned by the current user; links and foreign files are never
    touched)."""
    dirs = []
    try:
        dirs.append(_viewer_dir())
    except ViewerDirError as e:
        _log.debug("old viewer files are not removed from the private directory: %s", e)
    shared = tempfile.gettempdir()             # nosec B108 - files of the versions that wrote there (own files only)
    if hasattr(os, "getuid") and not any(_same_dir(shared, x) for x in dirs):
        dirs.append(shared)                    # POSIX only: the owner of every file is checked
    for d in dirs:
        _remove_old_files_in(d, max_age)


def _remove_old_files_in(d, max_age):
    now = time.time()
    uid = os.getuid() if hasattr(os, "getuid") else None
    try:
        names = os.listdir(d)
    except OSError as e:
        _log.debug("temp directory cannot be listed: %s", e)
        return
    for f in names:
        if not (f.startswith(_PREFIX) and f.endswith(".html")):
            continue
        p = os.path.join(d, f)
        try:
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode) or (uid is not None and st.st_uid != uid):
                continue
            if now - st.st_mtime > max_age:
                os.remove(p)
        except OSError as e:
            _log.debug("old viewer file %s was not removed: %s", p, e)


def write_html(scene, bridge=None):
    """Write the viewer + scene to a NEW temporary file and return its path.  The file has a
    unique, unpredictable name and is readable only by the current user (mode 0600), so no
    other local user can pre-create it, replace it by a link or read the exported data.
    bridge: see render_html."""
    return write_html_text(render_html(scene, bridge))


def write_html_text(html):
    """Write ready HTML text to a NEW private temporary file (see write_html); returns its path."""
    _remove_old_files()
    fh = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".html",
                                     prefix=_PREFIX, dir=_viewer_dir(), delete=False)
    name = fh.name
    try:
        with fh:
            fh.write(html)
    except BaseException:                             # e.g. disk full: do not leave a stub behind
        with contextlib.suppress(OSError):
            os.remove(name)
        raise
    return name
