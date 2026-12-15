"""Cartography of the 2D sections (0.29.2): label decluttering, labels of the geological units inside
the polygons, the print scale and the legend of a section.

Pure Python, no Qt: everything works on plain numbers (rectangles ``(x, y, w, h)`` with the origin in the
top-left corner, y growing downwards, as in the scene of the section), so it is tested without QGIS.
"""
import math
import re

PX_PER_MM = 96.0 / 25.4          # the scene unit is a pixel of 96 dpi: the section exports at a true size
MAX_SCALE = 10_000_000


# ------------------------------------------------------------------ print scale
def px_per_metre(scale):
    """Scene units for one metre of the terrain at the print scale 1 : scale."""
    if not isinstance(scale, (int, float)) or isinstance(scale, bool) or not math.isfinite(scale) or scale <= 0:
        raise ValueError("the scale must be a positive number")
    return 1000.0 / scale * PX_PER_MM


def scale_from_px_per_metre(kx):
    """The print scale N (1 : N) of a section drawn with kx scene units for a metre."""
    if not kx or kx <= 0 or not math.isfinite(kx):
        return 0.0
    return 1000.0 * PX_PER_MM / kx


def vexag_from_scales(h_scale, v_scale):
    """Vertical exaggeration from the horizontal and the vertical scale: 1:500 / 1:100 -> 5."""
    if not h_scale or not v_scale or h_scale <= 0 or v_scale <= 0:
        raise ValueError("both scales must be positive")
    return float(h_scale) / float(v_scale)


def vscale_from_vexag(h_scale, vexag):
    """The vertical scale (1 : N) for the horizontal scale and the exaggeration (0 = none given -> same scale)."""
    if not h_scale or h_scale <= 0:
        return 0.0
    return float(h_scale) / (vexag if vexag and vexag > 0 else 1.0)


_SCALE = re.compile(r"^\s*(?:1\s*[:/]\s*)?(\d{1,8})\s*$")


def parse_scale(text):
    """'1 : 500', '1:500', '500' -> 500; ValueError for anything else (zero, negative, text)."""
    m = _SCALE.match(text) if isinstance(text, str) else None
    if not m or int(m.group(1)) < 1 or int(m.group(1)) > MAX_SCALE:
        raise ValueError(f"not a scale: {text!r}")
    return int(m.group(1))


def format_scale(n):
    return f"1 : {int(round(n)):,}".replace(",", " ") if n and n > 0 else ""


# paper formats of the sheet preview (0.30.3): key -> (name, width mm, height mm)
SHEETS = {"a4l": ("A4 landscape", 297.0, 210.0), "a4p": ("A4 portrait", 210.0, 297.0),
          "a3l": ("A3 landscape", 420.0, 297.0), "a3p": ("A3 portrait", 297.0, 420.0)}


def sheet_size_mm(key):
    """(width, height) in mm of a sheet key of SHEETS; ValueError for anything else."""
    if key not in SHEETS:
        raise ValueError(f"unknown sheet: {key!r}")
    return SHEETS[key][1], SHEETS[key][2]


def fits_sheet(key, w_mm, h_mm, margin=10.0):
    """Does a drawing of w x h mm fit the sheet with a margin on every side?"""
    sw, sh = sheet_size_mm(key)
    return w_mm <= sw - 2 * margin and h_mm <= sh - 2 * margin


def section_size_mm(span, z_range, h_scale, vexag):
    """(width, height) of the drawing area of a section on paper, in millimetres."""
    w = span * 1000.0 / h_scale
    return w, z_range * vexag * 1000.0 / h_scale


# ------------------------------------------------------------------ rectangles and decluttering
def rects_overlap(a, b, pad=0.0):
    return (a[0] < b[0] + b[2] + pad and b[0] < a[0] + a[2] + pad and
            a[1] < b[1] + b[3] + pad and b[1] < a[1] + a[3] + pad)


def _overlap_area(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def _default_candidates(it, pad):
    """Positions tried for a label, nearest first: shifts along the allowed directions."""
    x, y, w, h = it["x"], it["y"], it["w"], it["h"]
    shift = it.get("shift", "v")
    if shift == "none":
        return [(x, y)]
    up = -1 if it.get("dir", -1) < 0 else 1
    out = [(x, y)]
    step = h + pad
    if shift in ("v", "both"):
        for k in range(1, 9):
            out.append((x, y + up * k * step))
            out.append((x, y - up * k * step))
    if shift in ("h", "both"):
        for k in range(1, 7):
            out.append((x + k * (w / 2 + pad), y))
            out.append((x - k * (w / 2 + pad), y))
    if shift == "both":
        for k in (1, 2, 3):
            for sx in (1, -1):
                out.append((x + sx * k * (w / 2 + pad), y + up * k * step))
    return out


def declutter_labels(items, fixed=(), bounds=None, pad=1.5):
    """Positions of the labels so that they do not overlap each other, the fixed rectangles or leave the page.

    items  - dicts {"key", "x", "y", "w", "h", "prio"} (+ optional "shift": "v" | "h" | "both" | "none",
             "dir": -1 (up first) | 1, "optional": True = left out when there is no free place,
             "cands": explicit [(x, y)] positions to try instead of the generated ones)
    fixed  - rectangles that never move (the title, the columns of the boreholes, labels already placed)
    bounds - (x0, y0, x1, y1) the labels must stay inside, or None
    Returns {key: (x, y)}; the key of an optional label that has no free place is missing (-> hide it).
    The more important label (higher prio) is placed first and keeps its place; a label that cannot be
    placed anywhere stays on the position with the smallest overlap."""
    grid = _RectGrid()
    for r in fixed:
        grid.add(tuple(r))
    out = {}
    order = sorted(range(len(items)), key=lambda i: (-items[i].get("prio", 0), i))
    for i in order:
        it = items[i]
        w, h = it["w"], it["h"]
        best, best_cost = None, None
        for (cx, cy) in (it.get("cands") or _default_candidates(it, pad)):
            r = (cx, cy, w, h)
            if bounds is not None and (cx < bounds[0] or cy < bounds[1] or
                                       cx + w > bounds[2] or cy + h > bounds[3]):
                continue
            hit = grid.hits(r, pad)
            if not hit:
                best, best_cost = (cx, cy), 0.0
                break
            cost = sum(_overlap_area(r, p) for p in hit)
            if best_cost is None or cost < best_cost:
                best, best_cost = (cx, cy), cost
        if best is None and bounds is not None:        # every candidate is outside the bounds
            # a label that must be shown is pulled inside the page (0.30.12), not left outside of it
            best = (min(max(it["x"], bounds[0]), max(bounds[0], bounds[2] - it["w"])),
                    min(max(it["y"], bounds[1]), max(bounds[1], bounds[3] - it["h"])))
            best_cost = 1.0
        if best_cost and it.get("optional"):
            continue
        out[it["key"]] = best
        grid.add((best[0], best[1], w, h))
    return out


class _RectGrid:
    """Rectangles in a uniform grid: the overlap test looks only at the rectangles of the neighbouring cells, so
    thousands of fixed labels do not slow the placing of a few hundred movable ones."""
    CELL = 64.0

    def __init__(self):
        self.cells = {}

    def _span(self, r, pad):
        c = self.CELL
        return (int(math.floor((r[0] - pad) / c)), int(math.floor((r[0] + r[2] + pad) / c)),
                int(math.floor((r[1] - pad) / c)), int(math.floor((r[1] + r[3] + pad) / c)))

    def add(self, r):
        x0, x1, y0, y1 = self._span(r, 0.0)
        if (x1 - x0 + 1) * (y1 - y0 + 1) > 400:          # a huge obstacle: kept in one list for every query
            self.cells.setdefault("big", []).append(r)
            return
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                self.cells.setdefault((cx, cy), []).append(r)

    def hits(self, r, pad):
        x0, x1, y0, y1 = self._span(r, pad)
        seen, out = set(), []
        lists = [self.cells.get("big", [])]
        if (x1 - x0 + 1) * (y1 - y0 + 1) > 400:
            lists = list(self.cells.values())
        else:
            lists += [self.cells.get((cx, cy), ()) for cx in range(x0, x1 + 1) for cy in range(y0, y1 + 1)]
        for lst in lists:
            for p in lst:
                if id(p) not in seen:
                    seen.add(id(p))
                    if rects_overlap(r, p, pad):
                        out.append(p)
        return out


# ------------------------------------------------------------------ labels inside the polygons
def _inside(pt, rings):
    """Even-odd test: the outline and the holes are all rings."""
    x, y = pt
    ins = False
    for ring in rings:
        n = len(ring)
        j = n - 1
        for k in range(n):
            xk, yk = ring[k]
            xj, yj = ring[j]
            if (yk > y) != (yj > y) and x < (xj - xk) * (y - yk) / (yj - yk) + xk:
                ins = not ins
            j = k
    return ins


def _rect_in(cx, cy, w, h, rings):
    hw, hh = w / 2, h / 2
    pts = ((cx - hw, cy - hh), (cx + hw, cy - hh), (cx + hw, cy + hh), (cx - hw, cy + hh),
           (cx, cy - hh), (cx, cy + hh), (cx - hw, cy), (cx + hw, cy))
    if not all(_inside(p, rings) for p in pts):
        return False
    # 0.30.11: a narrow tongue, a hole or a notch can reach into the rectangle between the tested points, so no
    # edge of any ring may cross the inside of the rectangle (a hair smaller, the outline may touch it)
    e = 1e-6 * (w + h)
    box = (cx - hw + e, cy - hh + e, cx + hw - e, cy + hh - e)
    return not any(_segment_in_box(a, b, box) for ring in rings for a, b in zip(ring, ring[1:] + ring[:1]))


def _segment_in_box(a, b, box):
    """Does the segment a-b pass through the inside of the rectangle box = (x0, y0, x1, y1)? (Liang-Barsky)"""
    (x0, y0, x1, y1) = box
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if p == 0:
            if q < 0:
                return False
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def ring_area(ring):
    s = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        s += x1 * y2 - x2 * y1
    return s / 2.0


def polygon_label_spots(rings, w, h, avoid=(), max_labels=1, repeat_dx=None, max_samples=300):
    """Where the label (w x h) of a polygon fits INSIDE it: [(cx, cy)], best first, [] when it does not fit.

    rings - [outline, hole, ...], each [(x, y)]; avoid - rectangles (the columns of the boreholes) the label
    must not touch.  The spot is the one with the most room around the label (the rectangle is grown in
    steps and the largest one that still fits wins); the next spots of a long polygon are at least
    repeat_dx further along x."""
    if not rings or len(rings[0]) < 3 or w <= 0 or h <= 0:
        return []
    xs = [p[0] for p in rings[0]]
    ys = [p[1] for p in rings[0]]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if x1 - x0 < w or y1 - y0 < h or abs(ring_area(rings[0])) < w * h:
        return []
    if max_samples and max_samples > 0:
        step = max(1.5, math.sqrt(max(0.0, (x1 - x0 - w) * (y1 - y0 - h)) / max_samples))
    else:
        step = 3.0
    nx = int((x1 - x0 - w) / step) + 1
    ny = int((y1 - y0 - h) / step) + 1
    fits = []
    mid = (x0 + x1) / 2
    midy = (y0 + y1) / 2
    for iy in range(ny + 1):
        cy = y0 + h / 2 + min(iy * step, y1 - y0 - h)
        for ix in range(nx + 1):
            cx = x0 + w / 2 + min(ix * step, x1 - x0 - w)
            if not _inside((cx, cy), rings):
                continue
            r = (cx - w / 2, cy - h / 2, w, h)
            if any(rects_overlap(r, a, 1.0) for a in avoid):
                continue
            if not _rect_in(cx, cy, w, h, rings):
                continue
            room = 1.0
            for s in (1.3, 1.7, 2.2):
                if _rect_in(cx, cy, w * s, h * s, rings):
                    room = s
                else:
                    break
            fits.append((room, -abs(cx - mid) - abs(cy - midy), cx, cy))
    fits.sort(reverse=True)
    spots = []
    for _room, _m, cx, cy in fits:
        if all(repeat_dx is None or abs(cx - sx) >= repeat_dx for sx, _sy in spots):
            spots.append((cx, cy))
            if len(spots) >= max_labels:
                break
    return spots


# ------------------------------------------------------------------ legend
def present_lithologies(borehole_layers, polygon_lithos, all_lithos=None, only_present=True):
    """The lithologies of the legend of a section, in a stable order.

    borehole_layers - lithologies of the layers of the columns drawn in the section (in drawing order);
    polygon_lithos  - lithologies of the polygons drawn in the section;
    all_lithos      - the lithologies of the whole project, used when only_present is off."""
    seen = []
    for lit in list(borehole_layers):
        if lit not in seen:
            seen.append(lit)
    for lit in sorted({p for p in polygon_lithos if p not in seen}, key=str):
        seen.append(lit)
    if only_present or not all_lithos:
        return seen
    return seen + [lit for lit in all_lithos if lit not in seen]
