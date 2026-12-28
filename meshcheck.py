"""Quality of the geometry of the 3D solids (0.30.0): watertight check, degenerate faces, open / non-manifold /
flipped edges, orientation and volume, overlaps and gaps between neighbouring solids, and a repair that closes
what can be closed.

A solid is a list of faces, every face a ring of (x, y, z) - the same as everywhere in the plugin (model3d,
viewer3d, export3d).  Pure Python by design: the topology of the edges is checked here with dictionaries, so it works
in any QGIS.  Optional libraries (deps.py) only make steps faster or give a second opinion:

* SciPy ``cKDTree`` - the welding of close vertices and the search for near vertices of different solids (gaps),
* trimesh - ``is_watertight`` / ``is_winding_consistent`` / ``volume`` of the triangulated solid as a second opinion
  (a difference is reported, the verdict stays the one of the own check).

Every optional step has the pure Python twin that finds the same things (tests compare them).
"""
import math
import time

from . import deps

TOL = 1e-3                  # m: vertices closer than this are ONE vertex (the viewer rounds to 1 mm as well)
GAP_MAX = 0.10              # m: vertices of two solids this close (but not equal) are a possible gap / seam
OVERLAP_MIN = 0.01          # m: a vertex that is deeper inside another solid than this is an overlap
MIN_TREE = 200              # vertices: below this the plain loop is faster than building a tree
MAX_ITEMS = 200             # solids listed in a report
MAX_SAMPLES = 8             # examples listed for one kind of problem
MAX_OVERLAP_TESTS = 50000   # pairs of solids tested for an overlap (more: the rest is reported as skipped)
MAX_TRIMESH_FACES = 20000   # triangles: the trimesh second opinion only for solids up to this size
MAX_CAP_VERTICES = 64       # a hole with more vertices than this is not closed by the repair


# ------------------------------------------------------------------ small vector helpers
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


# ------------------------------------------------------------------ welding of close vertices
def weld_vertices(points, tol=TOL):
    """rep[i] = the index of the representative of the vertex i: the smallest index of the group of vertices that are
    chained together by distances <= tol (so the result does not depend on the order of the search).  With SciPy
    (cKDTree.query_pairs) for many points, else a hash grid of cells of the size tol."""
    n = len(points)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            if ri < rj:
                parent[rj] = ri
            else:
                parent[ri] = rj

    done = False
    sp = deps.get("scipy") if n >= MIN_TREE else None
    np = deps.get("numpy") if sp is not None else None
    if sp is not None and np is not None:
        try:
            from scipy.spatial import cKDTree
            tree = cKDTree(np.asarray(points, dtype=float).reshape(-1, 3))
            for i, j in tree.query_pairs(tol):
                union(int(i), int(j))
            done = True
        except (ImportError, ValueError, TypeError, MemoryError, RuntimeError) as e:
            deps.note_fallback("weld_vertices", e, "scipy")
            parent = list(range(n))
    if not done:
        cell = tol if tol > 0 else 1e-9
        grid = {}
        t2 = tol * tol
        for i, p in enumerate(points):
            cx, cy, cz = int(math.floor(p[0] / cell)), int(math.floor(p[1] / cell)), int(math.floor(p[2] / cell))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for j in grid.get((cx + dx, cy + dy, cz + dz), ()):
                            q = points[j]
                            if (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2 <= t2:
                                union(i, j)
            grid.setdefault((cx, cy, cz), []).append(i)
    return [find(i) for i in range(n)]


# ------------------------------------------------------------------ one solid
def _clean_ring(ids):
    """Remove consecutive repeated vertices (also around the end of the ring)."""
    out = []
    for v in ids:
        if not out or out[-1] != v:
            out.append(v)
    while len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def _prepare(faces, tol):
    """(points, rings): the distinct welded vertices as coordinates and the faces as rings of their indices;
    faces that collapse to fewer than 3 distinct vertices are counted in the third value."""
    index, pts = {}, []
    for ring in faces:
        for p in ring:
            key = (p[0], p[1], p[2])
            if key not in index:
                index[key] = len(pts)
                pts.append(key)
    rep = weld_vertices(pts, tol) if pts else []
    used = {}
    coords = []
    rings, collapsed = [], 0
    for ring in faces:
        ids = _clean_ring([rep[index[(p[0], p[1], p[2])]] for p in ring])
        if len(ids) < 3 or len(set(ids)) < 3:
            collapsed += 1
            continue
        mapped = []
        for v in ids:
            if v not in used:
                used[v] = len(coords)
                coords.append(pts[v])
            mapped.append(used[v])
        rings.append(mapped)
    return coords, rings, collapsed


def _canon(ring):
    """The ring as a tuple that is the same for every rotation (and for the reversed ring): duplicate faces."""
    m = len(ring)
    k = min(range(m), key=lambda i: ring[i])
    fwd = tuple(ring[(k + i) % m] for i in range(m))
    rev = tuple(ring[(k - i) % m] for i in range(m))
    return min(fwd, rev)


def _edges(rings):
    """{(a, b) with a < b: [number of faces on the edge, number that run a -> b]}"""
    edges = {}
    for ring in rings:
        m = len(ring)
        for k in range(m):
            a, b = ring[k], ring[(k + 1) % m]
            key = (a, b) if a < b else (b, a)
            e = edges.setdefault(key, [0, 0])
            e[0] += 1
            if a < b:
                e[1] += 1
    return edges


def _signed_volume(coords, rings):
    """Volume from the signed tetrahedra of a fan of every face to the centre (> 0 for faces counter-clockwise seen
    from outside)."""
    if not coords:
        return 0.0
    cx = sum(p[0] for p in coords) / len(coords)
    cy = sum(p[1] for p in coords) / len(coords)
    cz = sum(p[2] for p in coords) / len(coords)
    vol = 0.0
    for ring in rings:
        p0 = coords[ring[0]]
        a = (p0[0] - cx, p0[1] - cy, p0[2] - cz)
        for k in range(1, len(ring) - 1):
            q1, q2 = coords[ring[k]], coords[ring[k + 1]]
            b = (q1[0] - cx, q1[1] - cy, q1[2] - cz)
            c = (q2[0] - cx, q2[1] - cy, q2[2] - cz)
            vol += _dot(a, _cross(b, c))
    return vol / 6.0


def _ring_area(coords, ring):
    """Area of a (possibly non-planar) polygon: half the length of the Newell vector."""
    nx = ny = nz = 0.0
    for k in range(len(ring)):
        a, b = coords[ring[k]], coords[ring[(k + 1) % len(ring)]]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    return 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)


def _triangles(rings):
    return [(r[0], r[k], r[k + 1]) for r in rings for k in range(1, len(r) - 1)]


def check_solid(faces, tol=TOL, second_opinion=True):
    """The geometry report of ONE solid (faces = rings of (x, y, z)).

    {"vertices", "faces", "open_edges", "nonmanifold_edges", "flipped_edges", "degenerate_faces",
     "duplicate_faces", "euler", "volume" (signed), "inverted" (normals point inside), "watertight",
     "samples": {kind: [examples]}, "trimesh": None | {"watertight", "consistent", "volume"}}.
    watertight = every edge belongs to exactly two faces that run along it in opposite directions."""
    coords, rings, collapsed = _prepare(faces, tol)
    edges = _edges(rings)
    open_e = [k for k, e in edges.items() if e[0] == 1]
    nonman = [k for k, e in edges.items() if e[0] > 2]
    flipped = [k for k, e in edges.items() if e[0] == 2 and e[1] != 1]
    seen, dup = set(), 0
    for ring in rings:
        key = _canon(ring)
        if key in seen:
            dup += 1
        seen.add(key)
    degenerate = collapsed
    area_eps = tol * tol
    for ring in rings:                     # a whole face without area (a polygon with a collinear corner is fine)
        if _ring_area(coords, ring) <= area_eps:
            degenerate += 1
    vol = _signed_volume(coords, rings)
    report = {
        "vertices": len(coords), "faces": len(rings), "open_edges": len(open_e),
        "nonmanifold_edges": len(nonman), "flipped_edges": len(flipped), "degenerate_faces": degenerate,
        "duplicate_faces": dup, "euler": len(coords) - len(edges) + len(rings), "volume": vol,
        "inverted": vol < 0.0,
        "watertight": len(rings) >= 4 and not open_e and not nonman and not flipped,
        "samples": {}, "trimesh": None,
    }
    for kind, lst in (("open_edges", open_e), ("nonmanifold_edges", nonman), ("flipped_edges", flipped)):
        if lst:
            report["samples"][kind] = [(coords[a], coords[b]) for a, b in lst[:MAX_SAMPLES]]
    if second_opinion:
        report["trimesh"] = _trimesh_opinion(coords, rings)
    return report


def _trimesh_opinion(coords, rings):
    tm = deps.get("trimesh")
    np = deps.get("numpy") if tm is not None else None
    if tm is None or np is None or not rings:
        return None
    tris = _triangles(rings)
    if len(tris) > MAX_TRIMESH_FACES:
        return None
    try:
        mesh = tm.Trimesh(vertices=np.asarray(coords, dtype=float), faces=np.asarray(tris, dtype=np.int64),
                          process=False)
        return {"watertight": bool(mesh.is_watertight), "consistent": bool(mesh.is_winding_consistent),
                "volume": float(mesh.volume)}
    except (ValueError, TypeError, AttributeError, RuntimeError, MemoryError) as e:
        deps.note_fallback("trimesh check", e, "trimesh")
        return None


def solid_problems(rep):
    """[(severity, text)] of one solid report; severity "error" = the solid is not closed (the export and the cut
    work, but the result has holes), "warning" = the solid is closed but has something odd."""
    out = []
    if rep["faces"] < 4:
        out.append(("error", f"only {rep['faces']} face(s): too few to enclose a volume"))
    if rep["open_edges"]:
        out.append(("error", f"{rep['open_edges']} open edge(s) (a hole in the surface)"))
    if rep["nonmanifold_edges"]:
        out.append(("error", f"{rep['nonmanifold_edges']} edge(s) shared by more than two faces"))
    if rep["flipped_edges"]:
        out.append(("error", f"{rep['flipped_edges']} edge(s) with inconsistent face orientation"))
    if rep["degenerate_faces"]:
        out.append(("warning", f"{rep['degenerate_faces']} degenerate face(s) (no area)"))
    if rep["duplicate_faces"]:
        out.append(("warning", f"{rep['duplicate_faces']} duplicate face(s)"))
    if rep["inverted"] and rep["watertight"]:
        out.append(("warning", "the faces point inside (negative volume)"))
    tm = rep.get("trimesh")
    if tm is not None and tm["watertight"] != rep["watertight"]:
        out.append(("warning", "trimesh disagrees about the closedness of the solid"))
    return out


# ------------------------------------------------------------------ overlaps and gaps between solids
def _bbox(coords):
    xs, ys, zs = [p[0] for p in coords], [p[1] for p in coords], [p[2] for p in coords]
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def _pt_tri_dist2(p, a, b, c):
    """Squared distance of the point p from the triangle abc (Ericson, Real-Time Collision Detection)."""
    ab, ac, ap = _sub(b, a), _sub(c, a), _sub(p, a)
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        q = a
    else:
        bp = _sub(p, b)
        d3, d4 = _dot(ab, bp), _dot(ac, bp)
        cp = _sub(p, c)
        d5, d6 = _dot(ab, cp), _dot(ac, cp)
        vc = d1 * d4 - d3 * d2
        vb = d5 * d2 - d1 * d6
        va = d3 * d6 - d5 * d4
        if d3 >= 0 and d4 <= d3:
            q = b
        elif vc <= 0 and d1 >= 0 and d3 <= 0:
            t = d1 / (d1 - d3)
            q = (a[0] + t * ab[0], a[1] + t * ab[1], a[2] + t * ab[2])
        elif d6 >= 0 and d5 <= d6:
            q = c
        elif vb <= 0 and d2 >= 0 and d6 <= 0:
            t = d2 / (d2 - d6)
            q = (a[0] + t * ac[0], a[1] + t * ac[1], a[2] + t * ac[2])
        elif va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
            t = (d4 - d3) / ((d4 - d3) + (d5 - d6))
            bc = _sub(c, b)
            q = (b[0] + t * bc[0], b[1] + t * bc[1], b[2] + t * bc[2])
        else:
            den = 1.0 / (va + vb + vc)
            v, w = vb * den, vc * den
            q = (a[0] + ab[0] * v + ac[0] * w, a[1] + ab[1] * v + ac[1] * w, a[2] + ab[2] * v + ac[2] * w)
    d = _sub(p, q)
    return _dot(d, d)


_RAY = (0.5773502691896258, 0.3421, 0.7391)          # an arbitrary direction: no face is parallel to it by design


_RAYS = (_RAY, (-0.2965, 0.8129, -0.5018), (0.1573, -0.4417, 0.8832))      # fallbacks for a ray on an edge
_EDGE_EPS = 1e-9


def _ray_parity(p, coords, tris, d):
    """(inside by this ray, True when the ray passed (almost) through an edge or a vertex of a triangle - the
    count may then be wrong: a shared edge is counted twice or not at all)."""
    hits = 0
    on_edge = False
    for (ia, ib, ic) in tris:
        a, b, c = coords[ia], coords[ib], coords[ic]
        e1, e2 = _sub(b, a), _sub(c, a)
        h = _cross(d, e2)
        det = _dot(e1, h)
        if abs(det) < 1e-14:
            continue
        f = 1.0 / det
        s = _sub(p, a)
        u = f * _dot(s, h)
        if u < -_EDGE_EPS or u > 1.0 + _EDGE_EPS:
            continue
        q = _cross(s, e1)
        v = f * _dot(d, q)
        if v < -_EDGE_EPS or u + v > 1.0 + _EDGE_EPS:
            continue
        if f * _dot(e2, q) > 1e-12:
            if min(u, v, 1.0 - u - v) < _EDGE_EPS:
                on_edge = True
            hits += 1
    return hits % 2 == 1, on_edge


def _inside(p, coords, tris):
    """Ray casting (an odd number of crossings = inside) with the Moller-Trumbore test.  A ray that hits an edge or
    a vertex (a regular grid of blocks makes that possible) is repeated in another direction (0.30.11); when all
    the rays are doubtful the majority of them decides."""
    votes = []
    for d in _RAYS:
        inside, doubtful = _ray_parity(p, coords, tris, d)
        if not doubtful:
            return inside
        votes.append(inside)
    return sum(votes) * 2 > len(votes)


class _Prepared:
    __slots__ = ("coords", "rings", "tris", "box", "centroid", "lit", "group", "index")

    def __init__(self, faces, lit, group, index, tol):
        self.coords, self.rings, _c = _prepare(faces, tol)
        self.tris = _triangles(self.rings)
        self.box = _bbox(self.coords) if self.coords else None
        n = max(len(self.coords), 1)
        self.centroid = (sum(p[0] for p in self.coords) / n, sum(p[1] for p in self.coords) / n,
                         sum(p[2] for p in self.coords) / n)
        self.lit, self.group, self.index = lit, group, index


def _overlap(a, b, tol):
    """(vertices of a deeper inside b than OVERLAP_MIN, the largest such depth) - a vertex on the common surface
    of two touching solids is not an overlap."""
    if not b.tris or b.box is None:
        return 0, 0.0
    count, depth = 0, 0.0
    pts = list(a.coords) + [a.centroid]
    for p in pts:
        if not (b.box[0] < p[0] < b.box[3] and b.box[1] < p[1] < b.box[4] and b.box[2] < p[2] < b.box[5]):
            continue
        if not _inside(p, b.coords, b.tris):
            continue
        d2 = min(_pt_tri_dist2(p, b.coords[t[0]], b.coords[t[1]], b.coords[t[2]]) for t in b.tris)
        d = math.sqrt(d2)
        if d > max(OVERLAP_MIN, 5 * tol):
            count += 1
            depth = max(depth, d)
    return count, depth


def _near_vertex_pairs(owner_pts, gap_max, tol):
    """{(i, j): [number of vertex pairs, smallest distance]} for vertices of DIFFERENT solids i < j that are
    farther apart than tol but not farther than gap_max.  SciPy cKDTree.query_pairs, or a hash grid."""
    out = {}
    gap_max = max(0.0, float(gap_max))                # a negative limit must not search abs(limit)
    n = len(owner_pts)
    sp = deps.get("scipy") if n >= MIN_TREE else None
    np = deps.get("numpy") if sp is not None else None
    if sp is not None and np is not None:
        try:
            from scipy.spatial import cKDTree
            xyz = np.asarray([p for _o, p in owner_pts], dtype=float).reshape(-1, 3)
            own = np.asarray([o for o, _p in owner_pts], dtype=np.int64)
            tree = cKDTree(xyz)
            pairs = tree.query_pairs(gap_max, output_type="ndarray")
            if len(pairs):
                a, b = pairs[:, 0], pairs[:, 1]
                keep = own[a] != own[b]
                a, b = a[keep], b[keep]
                dist = np.sqrt(((xyz[a] - xyz[b]) ** 2).sum(axis=1))
                far = dist > tol
                for ia, ib, d in zip(a[far].tolist(), b[far].tolist(), dist[far].tolist()):
                    i, j = sorted((int(own[ia]), int(own[ib])))
                    e = out.setdefault((i, j), [0, d])
                    e[0] += 1
                    e[1] = min(e[1], d)
            return out
        except (ImportError, ValueError, TypeError, MemoryError, RuntimeError, IndexError) as e:
            deps.note_fallback("near vertices", e, "scipy")
            out = {}
    cell = gap_max if gap_max > 0 else 1e-9
    grid = {}
    g2 = gap_max * gap_max
    for o, p in owner_pts:
        cx, cy, cz = int(math.floor(p[0] / cell)), int(math.floor(p[1] / cell)), int(math.floor(p[2] / cell))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for o2, q in grid.get((cx + dx, cy + dy, cz + dz), ()):
                        if o2 == o:
                            continue
                        d2 = (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2
                        if d2 <= g2 and d2 > tol * tol:
                            d = math.sqrt(d2)
                            i, j = (o, o2) if o < o2 else (o2, o)
                            e = out.setdefault((i, j), [0, d])
                            e[0] += 1
                            e[1] = min(e[1], d)
        grid.setdefault((cx, cy, cz), []).append((o, p))
    return out


def _box_pairs(boxes, margin):
    """Pairs (i, j), i < j, of solids whose boxes overlap by more than `margin` in every direction."""
    spans = sorted(max(b[3] - b[0], b[4] - b[1]) for b in boxes if b is not None)
    if not spans:
        return
    # the cell follows the typical solid, not the largest one (a single body over the whole area would put all the
    # solids in one cell: O(N^2)); a big box then covers many cells, at most ~50 x 50 (0.31.16)
    cell = max(spans[len(spans) // 2], spans[-1] / 50.0)
    cell = cell or 1.0
    grid = {}
    for i, b in enumerate(boxes):
        if b is None:
            continue
        for cx in range(int(math.floor(b[0] / cell)), int(math.floor(b[3] / cell)) + 1):
            for cy in range(int(math.floor(b[1] / cell)), int(math.floor(b[4] / cell)) + 1):
                grid.setdefault((cx, cy), []).append(i)
    seen = set()
    for members in grid.values():
        for ai in range(len(members)):
            for bi in range(ai + 1, len(members)):
                i, j = members[ai], members[bi]
                if (i, j) in seen:
                    continue
                seen.add((i, j))
                a, b = boxes[i], boxes[j]
                if (min(a[3], b[3]) - max(a[0], b[0]) > margin and min(a[4], b[4]) - max(a[1], b[1]) > margin
                        and min(a[5], b[5]) - max(a[2], b[2]) > margin):
                    yield (i, j)


# ------------------------------------------------------------------ a whole model
def check_model(models, tol=TOL, gap_max=GAP_MAX, progress=None, pairs=True, max_seconds=None):
    """The geometry report of a model: {group name: [(faces, litho)]} (what the viewer, the export and the section
    cut use).  progress(done, total) is called now and then (it may raise to cancel).
    Returns {"solids", "faces", "closed", "problem_solids", "errors", "warnings", "counts": {kind: total},
    "items": [{"group", "index", "litho", "problems": [(severity, text)]}] (at most MAX_ITEMS),
    "overlaps": [{"a", "b", "vertices", "depth"}], "gaps": [{"a", "b", "pairs", "distance"}],
    "skipped_overlap_tests", "engine", "seconds"}; a and b are "group #index (litho)"."""
    t0 = time.monotonic()
    flat = [(g, i, faces, lit) for g, sol in models.items() for i, (faces, lit) in enumerate(sol)]
    total = len(flat)
    counts = {"open_edges": 0, "nonmanifold_edges": 0, "flipped_edges": 0, "degenerate_faces": 0,
              "duplicate_faces": 0, "inverted": 0}
    items, errors, warnings, closed, nfaces = [], 0, 0, 0, 0
    prepared = []
    for n, (g, i, faces, lit) in enumerate(flat):
        if progress and n % 50 == 0:
            progress(n, total)
        rep = check_solid(faces, tol)
        nfaces += rep["faces"]
        for k in counts:
            counts[k] += (1 if rep[k] is True else 0) if k == "inverted" else rep[k]
        probs = solid_problems(rep)
        closed += 1 if rep["watertight"] else 0
        if probs:
            errors += any(s == "error" for s, _t in probs)
            warnings += 1 if all(s == "warning" for s, _t in probs) else 0
            if len(items) < MAX_ITEMS:
                zs = [p[2] for ring in faces for p in ring]
                items.append({"group": g, "index": i, "litho": lit, "problems": probs,
                              "zrange": (min(zs), max(zs)) if zs else None})
        if pairs:
            prepared.append(_Prepared(faces, lit, g, i, tol))
    overlaps, gaps, skipped = [], [], 0
    if pairs and len(prepared) > 1 and max_seconds is not None and time.monotonic() - t0 >= max_seconds:
        # the time is over before the pairs: none of them is tested, and the report says so
        skipped = sum(1 for _ in _box_pairs([p.box for p in prepared], max(OVERLAP_MIN, 5 * tol)))
    elif pairs and len(prepared) > 1:
        if progress:
            progress(total, total)
        label = [f"{p.group} #{p.index} ({p.lit})" for p in prepared]
        owner_pts = [(k, v) for k, p in enumerate(prepared) for v in p.coords]
        for (i, j), (cnt, dmin) in sorted(_near_vertex_pairs(owner_pts, gap_max, tol).items()):
            if len(gaps) < MAX_ITEMS:
                gaps.append({"a": label[i], "b": label[j], "pairs": cnt, "distance": dmin})
        tested = 0
        for i, j in _box_pairs([p.box for p in prepared], max(OVERLAP_MIN, 5 * tol)):
            if tested >= MAX_OVERLAP_TESTS or (max_seconds is not None and time.monotonic() - t0 > max_seconds):
                skipped += 1
                continue
            tested += 1
            a, b = prepared[i], prepared[j]
            c1, d1 = _overlap(a, b, tol)
            c2, d2 = _overlap(b, a, tol)
            if c1 + c2 and len(overlaps) < MAX_ITEMS:
                overlaps.append({"a": label[i], "b": label[j], "vertices": c1 + c2, "depth": max(d1, d2)})
    return {"solids": total, "faces": nfaces, "closed": closed, "problem_solids": errors + warnings,
            "errors": errors, "warnings": warnings, "counts": counts, "items": items, "overlaps": overlaps,
            "gaps": gaps, "skipped_overlap_tests": skipped, "engine": deps.engine_label(),
            "seconds": time.monotonic() - t0}


def report_ok(rep):
    """True when there is nothing to tell the user: closed solids, no overlaps, no gaps."""
    return not (rep["problem_solids"] or rep["overlaps"] or rep["gaps"])


def report_has_errors(rep):
    return bool(rep["errors"] or rep["overlaps"])


OVERLAP_NOTE = ("Overlaps are tested at the vertices and centres of the solids: a thin lens that pierces another "
                "solid between its vertices is not found, and crossings of edges and faces are not tested.")


def summarize(rep, limit=6, tr=None):
    """The report as short lines of text (English; `tr` translates every sentence, the dialog passes i18n.tr)."""
    tr = tr or (lambda text: text)
    if report_ok(rep):
        return [tr(f"All {rep['solids']} solids are closed; no overlaps or gaps were found."), tr(OVERLAP_NOTE)]
    lines = [tr(f"{rep['problem_solids']} of {rep['solids']} solids have geometry problems "
                f"({rep['errors']} not closed, {rep['warnings']} with warnings).")]
    c = rep["counts"]
    for key, text in (("open_edges", "open edges"), ("nonmanifold_edges", "non-manifold edges"),
                      ("flipped_edges", "edges with flipped faces"), ("degenerate_faces", "degenerate faces"),
                      ("duplicate_faces", "duplicate faces")):
        if c[key]:
            lines.append(tr(f"{c[key]} {text}"))
    if rep["overlaps"]:
        lines.append(tr(f"{len(rep['overlaps'])} pair(s) of solids overlap, e.g. {rep['overlaps'][0]['a']} and "
                        f"{rep['overlaps'][0]['b']} (up to {max(o['depth'] for o in rep['overlaps']):.2f} m deep)"))
    if rep["gaps"]:
        lines.append(tr(f"{len(rep['gaps'])} pair(s) of solids have a possible gap or seam (vertices "
                        f"{min(g['distance'] for g in rep['gaps']) * 1000:.0f} mm or more apart, not joined)"))
    if rep["skipped_overlap_tests"]:
        lines.append(tr(f"{rep['skipped_overlap_tests']} pair(s) of solids were not tested for an overlap "
                        "(too many or out of time)"))
    for it in rep["items"][:limit]:
        zr = it.get("zrange")
        where = f" [z {zr[0]:.1f} to {zr[1]:.1f} m]" if zr else ""
        lines.append(f"{it['group']} #{it['index']} ({it['litho']}){where}: "
                     + "; ".join(tr(t) for _s, t in it["problems"]))
    lines.append(tr(OVERLAP_NOTE))
    return lines


# ------------------------------------------------------------------ repair
def repair_solid(faces, tol=TOL, cap_holes=True):
    """A repaired copy of a solid: close vertices welded, faces without area and duplicate faces dropped, the
    orientation of the faces made consistent (and outward: positive volume), and the holes whose edges form a
    closed ring of at most MAX_CAP_VERTICES vertices closed by a flat cap.
    Returns (faces, info) with info = {"welded", "dropped", "flipped", "caps", "open_left"}; the solid is only
    changed where it is not already fine (a closed solid comes back with the same faces)."""
    coords, rings, collapsed = _prepare(faces, tol)
    welded = len({(p[0], p[1], p[2]) for ring in faces for p in ring}) - len(coords)
    dropped = collapsed
    seen, kept = set(), []
    for ring in rings:
        if _ring_area(coords, ring) <= tol * tol:     # no area: nothing to keep
            dropped += 1
            continue
        key = _canon(ring)
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        kept.append(list(ring))
    rings = kept
    # consistent orientation: walk over the faces that share an edge, flip a neighbour that runs the same way
    flipped = 0
    by_edge = {}
    for fi, ring in enumerate(rings):
        for k in range(len(ring)):
            a, b = ring[k], ring[(k + 1) % len(ring)]
            by_edge.setdefault((a, b) if a < b else (b, a), []).append(fi)
    visited = [False] * len(rings)
    for start in range(len(rings)):
        if visited[start]:
            continue
        visited[start] = True
        stack = [start]
        while stack:
            fi = stack.pop()
            ring = rings[fi]
            for k in range(len(ring)):
                a, b = ring[k], ring[(k + 1) % len(ring)]
                others = by_edge[(a, b) if a < b else (b, a)]
                if len(others) != 2:
                    continue
                gi = others[0] if others[1] == fi else others[1]
                if visited[gi]:
                    continue
                visited[gi] = True
                other = rings[gi]
                same = any(other[m] == a and other[(m + 1) % len(other)] == b for m in range(len(other)))
                if same:
                    rings[gi] = other[::-1]
                    flipped += 1
                stack.append(gi)
    # holes: the open edges, reversed, chain into closed rings -> a cap
    caps = 0
    open_left = 0
    edges = _edges(rings)
    if cap_holes:
        nxt, ambiguous = {}, set()
        for ring in rings:
            for k in range(len(ring)):
                a, b = ring[k], ring[(k + 1) % len(ring)]
                if edges[(a, b) if a < b else (b, a)][0] == 1:
                    if b in nxt:                     # two holes touch at this vertex: left to the user
                        ambiguous.add(b)
                    nxt[b] = a                       # the cap runs b -> a
        used = set()
        for s0 in list(nxt):
            if s0 in used or s0 in ambiguous:
                continue
            loop, v = [], s0
            while v in nxt and v not in used and v not in ambiguous and len(loop) <= MAX_CAP_VERTICES:
                used.add(v)
                loop.append(v)
                v = nxt[v]
            if v == s0 and 3 <= len(loop) <= MAX_CAP_VERTICES:
                rings.append(loop)
                caps += 1
    edges = _edges(rings)
    open_left = sum(1 for e in edges.values() if e[0] == 1)
    if rings and _signed_volume(coords, rings) < 0.0:
        rings = [r[::-1] for r in rings]
    out = [[coords[v] for v in ring] for ring in rings]
    return out, {"welded": welded, "dropped": dropped, "flipped": flipped, "caps": caps, "open_left": open_left}


def repair_model(models, tol=TOL, only=None, progress=None):
    """Repair every solid of {group: [(faces, litho)]} that has a problem (only: the {(group, index)} set of the
    report, or None to check all).  Returns ({group: new list}, {"repaired", "caps", "welded", "dropped", "flipped",
    "open_left"}); groups without a change come back as the same list object."""
    out, tot = {}, {"repaired": 0, "caps": 0, "welded": 0, "dropped": 0, "flipped": 0, "open_left": 0}
    total = sum(len(s) for s in models.values())
    done = 0
    for g, sol in models.items():
        new, changed = [], False
        for i, (faces, lit) in enumerate(sol):
            if progress and done % 50 == 0:
                progress(done, total)
            done += 1
            if only is not None and (g, i) not in only:
                new.append((faces, lit))
                continue
            rep, info = repair_solid(faces, tol)
            if rep and (info["caps"] or info["dropped"] or info["flipped"] or info["welded"]):
                new.append((rep, lit))
                changed = True
                tot["repaired"] += 1
                for k in ("caps", "welded", "dropped", "flipped"):
                    tot[k] += info[k]
                tot["open_left"] += info["open_left"]
            else:
                new.append((faces, lit))
                tot["open_left"] += info["open_left"]
        out[g] = new if changed else sol
    return out, tot
