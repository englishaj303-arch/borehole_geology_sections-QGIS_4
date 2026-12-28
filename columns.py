"""Borehole columns coloured by lithology or by stratigraphic unit (0.33.1): the intervals of every borehole, the
colours of the units and the closed column bodies for the QGIS 3D layers.  No Qt and no QGIS objects here.
"""
import math

from . import core, strat_sequence

LITHO, STRAT, NONE = "litho", "strat", "none"
MODES = (NONE, LITHO, STRAT)


def intervals(bh):
    """[(top, bottom, litho, unit)] along the hole, sorted and without overlaps (the upper layer wins, as in
    the 2D section); depths that are not finite numbers and layers above the collar are left out."""
    good = [L for L in bh.layers if math.isfinite(L.top) and math.isfinite(L.bottom)]
    out = []
    for L in core.clean_layers(good):
        top, bottom = max(float(L.top), 0.0), float(L.bottom)
        if bottom - top > 1e-6:
            out.append((top, bottom, str(L.litho), strat_sequence.unit_of(L)))
    return out


def units_in_order(boreholes, order=()):
    """The units of the boreholes: first as in the user's sequence (youngest first), the others by name."""
    found = {u for b in boreholes for _t, _b, _l, u in intervals(b) if u}
    first = [u for u in order if u in found]
    return first + sorted(found - set(first))


def column_solids(boreholes, width, mode, suffix="", unknown="?"):
    """[(faces, key)]: one closed square prism per interval, following the inclination of the borehole.  key =
    the lithology or the unit (`unknown` when the layer has none) + suffix."""
    half = float(width) / 2.0
    if not (math.isfinite(half) and half > 0) or mode not in (LITHO, STRAT):
        return []
    out = []
    for b in boreholes:
        for top, bottom, litho, unit in intervals(b):
            rings = []
            for md in (top, bottom):
                x, y, z = b.point_at(md)
                rings.append([(x - half, y - half, z), (x + half, y - half, z),
                              (x + half, y + half, z), (x - half, y + half, z)])
            upper, lower = rings
            faces = [list(upper), list(reversed(lower))]
            for k in range(4):
                n = (k + 1) % 4
                faces.append([upper[n], upper[k], lower[k], lower[n]])          # outwards
            key = litho if mode == LITHO else (unit or unknown)
            out.append((faces, key + suffix))
    return out
