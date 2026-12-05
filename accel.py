"""Optional NumPy accelerator (NumPy is part of every QGIS, but the plugin works without it).

The pure Python code is the reference: every accelerated step has a pure Python twin that gives the
SAME result (the tests compare them).  When NumPy is missing, switched off, or a step fails, the
plugin goes on with pure Python - a failure switches the accelerator off for the rest of the session
and is logged once.
"""
_STATE = {"enabled": True, "np": None, "tried": False, "failed": None, "log": None}


def set_logger(func):
    """func(text): where the one-time message about a fallback goes (QGIS message log)."""
    _STATE["log"] = func


def set_enabled(flag):
    _STATE["enabled"] = bool(flag)
    if flag:
        _STATE["failed"] = None            # the user asks again: try again


def numpy_module():
    """The numpy module when it can be used now, else None."""
    if not _STATE["enabled"] or _STATE["failed"]:
        return None
    if not _STATE["tried"]:
        _STATE["tried"] = True
        try:
            import numpy
            _STATE["np"] = numpy
        except (ImportError, OSError, RuntimeError):      # not installed / broken: pure Python, no complaint
            _STATE["np"] = None
    return _STATE["np"]


def note_fallback(where, exc):
    """An accelerated step failed: switch the accelerator off and say so once."""
    _STATE["failed"] = f"{where}: {type(exc).__name__}: {exc}"
    log = _STATE["log"]
    if log:
        log(f"NumPy accelerator switched off after an error in {where} ({type(exc).__name__}: {exc}); "
            "the calculation goes on in pure Python.")


def engine_label():
    """Short text for the message log / the dialog."""
    if _STATE["failed"]:
        return "pure Python (NumPy failed, see the log)"
    if not _STATE["enabled"]:
        return "pure Python (NumPy switched off)"
    np = numpy_module()
    return f"NumPy {np.__version__}" if np is not None else "pure Python (NumPy not available)"


# ----------------------------------------------------------------- 2D section geometry (core.py)
# Both functions return None when the NumPy way cannot be used (NumPy missing / switched off / a very small
# input / an error); the caller then runs its own pure Python loop, which is the reference.  The formulas
# and the order of the operations are the same as in the Python loops, so the results are equal.
MIN_PIP_WORK = 256                  # points x vertices below this the plain loop is faster than NumPy
_ENV_BLOCK = 2_000_000              # elements of the largest temporary 2D array (x values x edges)


def points_in_polygon(pts, poly):
    """[bool] for every point of pts = [(x, y), ...] against the polygon [(x, y), ...] (even-odd rule, the
    same test as core.point_in_polygon), or None - see above."""
    np = numpy_module()
    if np is None or len(poly) < 3 or len(pts) * len(poly) < MIN_PIP_WORK:
        return None
    try:
        q = np.asarray(pts, dtype=float).reshape(-1, 2)
        v = np.asarray(poly, dtype=float).reshape(-1, 2)
        inside = np.zeros(len(q), dtype=bool)
        # a point outside the bounding box is outside (the ray crosses a closed outline an even number of times)
        near = np.flatnonzero((q[:, 0] >= v[:, 0].min()) & (q[:, 0] <= v[:, 0].max())
                              & (q[:, 1] >= v[:, 1].min()) & (q[:, 1] <= v[:, 1].max()))
        if near.size == 0:
            return inside.tolist()
        x1, y1 = v[:, 0][None, :], v[:, 1][None, :]
        x2, y2 = np.roll(v[:, 0], -1)[None, :], np.roll(v[:, 1], -1)[None, :]
        step = max(1, _ENV_BLOCK // len(v))                 # blocks: no huge (points x vertices) array
        with np.errstate(divide="ignore", invalid="ignore"):
            for s in range(0, near.size, step):
                idx = near[s:s + step]
                px, py = q[idx, 0][:, None], q[idx, 1][:, None]
                crossing = ((y1 > py) != (y2 > py)) & (px < (x2 - x1) * (py - y1) / (y2 - y1) + x1)
                inside[idx] = (crossing.sum(axis=1) % 2) == 1
        return inside.tolist()
    except Exception as e:
        note_fallback("points_in_polygon", e)
        return None


def top_envelope(polys, xl):
    """The smallest y of the edges of all polygons (items whose [0] is the list of points) at every x of xl
    (None where no edge covers the x) - the same as core._top_envelope - or None, see above."""
    np = numpy_module()
    edges = sum(len(item[0]) for item in polys)
    if np is None or edges * len(xl) < MIN_PIP_WORK:
        return None
    try:
        ax, ay, bx, by = [], [], [], []
        for item in polys:
            pts = item[0]
            m = len(pts)
            for k in range(m):
                ax.append(pts[k][0])
                ay.append(pts[k][1])
                bx.append(pts[(k + 1) % m][0])
                by.append(pts[(k + 1) % m][1])
        x1, y1, x2, y2 = (np.asarray(a, dtype=float)[None, :] for a in (ax, ay, bx, by))
        usable = np.abs(x2 - x1) > 1e-12
        xs = np.asarray(xl, dtype=float)
        out = []
        step = max(1, _ENV_BLOCK // max(1, edges))
        with np.errstate(divide="ignore", invalid="ignore"):
            for s in range(0, len(xs), step):
                x = xs[s:s + step][:, None]
                hit = ((x1 <= x) & (x < x2) | (x2 <= x) & (x < x1)) & usable
                y = y1 + (y2 - y1) * (x - x1) / (x2 - x1)
                best = np.where(hit, y, np.inf).min(axis=1)
                found = hit.any(axis=1)
                out.extend(float(b) if f else None for b, f in zip(best.tolist(), found.tolist()))
        return out
    except Exception as e:
        note_fallback("top_envelope", e)
        return None
