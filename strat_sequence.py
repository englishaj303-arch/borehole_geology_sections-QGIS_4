"""Order of the stratigraphic units (0.31.0): youngest -> oldest, found automatically from the boreholes
(superposition + the age of the units) and editable by the user.  Pure Python, no Qt / QGIS code."""
import dataclasses
import heapq

MAX_UNITS = 500
MAX_CODE = 40
MAX_NAME = 120
_UNKNOWN = 10 ** 6


def unit_of(layer):
    """The stratigraphic unit of a layer: its text from the file, else the name of its period ("" = none)."""
    text = (getattr(layer, "strat_text", "") or "").strip()
    if text:
        return text
    age = getattr(layer, "age", None)
    if age is None:
        return ""
    from . import core
    return core.age_label(age).capitalize()


def _sorted_layers(bh):
    return sorted(bh.layers, key=lambda item: (item.top, item.bottom))


def auto_order(boreholes):
    """(order, loops): the units youngest first.  A unit above another one in a borehole is younger; units with
    a known age that do not overlap are ordered by it.  Kahn's topological sort; when the data contradict
    each other (a loop), the youngest-looking unit of the rest is taken and returned in `loops`."""
    first, age = {}, {}
    for bh in boreholes:
        for L in _sorted_layers(bh):
            u = unit_of(L)
            if not u:
                continue
            first.setdefault(u, len(first))
            if age.get(u) is None and getattr(L, "age", None) is not None:
                age[u] = L.age
    units = list(first)[:MAX_UNITS]
    known = set(units)
    edges = set()
    for bh in boreholes:
        prev = None
        for L in _sorted_layers(bh):
            u = unit_of(L)
            if not u or u not in known:
                continue
            if prev is not None and prev != u:
                edges.add((prev, u))
            prev = u
    for a in units:
        for b in units:
            if a != b and age.get(a) and age.get(b) and age[a][1] < age[b][0]:
                edges.add((a, b))                 # a is strictly younger than b

    def prio(u):
        a = age.get(u)
        return ((a[0] + a[1]) / 2.0 if a else _UNKNOWN, first[u])

    succ = {u: set() for u in units}
    indeg = dict.fromkeys(units, 0)
    for a, b in edges:
        if b not in succ[a]:
            succ[a].add(b)
            indeg[b] += 1
    heap = [(prio(u), u) for u in units if indeg[u] == 0]
    heapq.heapify(heap)
    order, loops, done = [], [], set()
    while len(order) < len(units):
        if not heap:                              # a loop: break it at the youngest-looking unit
            u = min((x for x in units if x not in done), key=prio)
            loops.append(u)
            indeg[u] = 0
            heapq.heappush(heap, (prio(u), u))
        _p, u = heapq.heappop(heap)
        if u in done:
            continue
        done.add(u)
        order.append(u)
        for v in succ[u]:
            if v not in done:
                indeg[v] -= 1
                if indeg[v] <= 0:
                    heapq.heappush(heap, (prio(v), v))
    return order, loops


def merge_order(current, boreholes):
    """The user's order kept; new units (from newly loaded data) are put where the automatic order has them."""
    auto, _loops = auto_order(boreholes)
    present = set(auto)
    kept = [u for u in current if u in present]
    for i, u in enumerate(auto):
        if u in kept:
            continue
        # after the nearest older neighbour of the automatic order that the user's order already has
        before = [x for x in auto[:i] if x in kept]
        kept.insert(kept.index(before[-1]) + 1 if before else 0, u)
    return kept


def find_conflicts(boreholes, order):
    """[(borehole, depth, upper unit, lower unit)]: a unit lies above a unit that the order says is younger."""
    pos = {u: i for i, u in enumerate(order)}
    out = []
    for bh in boreholes:
        prev = None
        for L in _sorted_layers(bh):
            u = unit_of(L)
            if not u or u not in pos:
                continue
            if prev is not None and prev != u and pos[prev] > pos[u]:
                out.append((bh.name, L.top, prev, u))
            prev = u
    return out


def litho_rank(layers, order):
    """{litho: position of its youngest unit in the order} (a litho of no known unit is missing)."""
    pos = {u: i for i, u in enumerate(order)}
    rank = {}
    for L in layers:
        p = pos.get(unit_of(L), _UNKNOWN)
        if p < rank.get(L.litho, _UNKNOWN + 1):
            rank[L.litho] = p
    return rank


def order_lithologies(lithos, layers, order):
    """The lithologies sorted by the position of their youngest stratigraphic unit (stable; unknown last)."""
    rank = litho_rank(layers, order)
    return sorted(lithos, key=lambda lit: rank.get(lit, _UNKNOWN))


def sort_oldest_first(solids, layers, order):
    """[(faces, litho)] sorted from the oldest unit (base of the model) to the youngest (the ground); stable."""
    rank = litho_rank(layers, order)
    return sorted(solids, key=lambda s: -rank.get(s[1], -1))


def units_of_litho(layers, order):
    """{litho: [units of `order` in which it occurs, youngest first]} (0.31.15: sand of the Quaternary and of the
    Neogene is listed under both)."""
    pos = {u: i for i, u in enumerate(order)}
    found = {}
    for L in layers:
        u = unit_of(L)
        if u in pos:
            found.setdefault(L.litho, set()).add(u)
    return {lit: sorted(us, key=lambda u: pos[u]) for lit, us in found.items()}


def viewer_info(boreholes, order, info=None):
    """For the 3D viewer: {"order": units (youngest first), "unit_of": {litho: unit of its youngest layer},
    "cover": units of the Quaternary age}.  {} when there is no unit."""
    layers = [L for bh in boreholes for L in bh.layers]
    pos = {u: i for i, u in enumerate(order)}
    unit_of_litho, cover = {}, set()
    for L in layers:
        u = unit_of(L)
        if not u:
            continue
        if getattr(L, "age", None) == (0, 0):
            cover.add(u)
        if u in pos and (L.litho not in unit_of_litho or pos[u] < pos[unit_of_litho[L.litho]]):
            unit_of_litho[L.litho] = u
    used = [u for u in order if u in set(unit_of_litho.values())]
    if not used:
        return {}
    flagged = [u for u in used if (info or {}).get(u, {}).get("cover")]
    units_of = {str(k): v for k, v in units_of_litho(layers, order).items()}
    return {"order": used, "unit_of": {str(k): v for k, v in unit_of_litho.items()}, "units_of": units_of,
            "cover": flagged or [u for u in used if u in cover]}


def order_ages(boreholes, order, max_units):
    """(boreholes, applied): when NO layer has a known age (the stratigraphy column holds names the plugin does
    not know), the layers get a synthetic age = the position of their unit in the user's sequence, so that the
    correlation of the 2D section lays a younger unit over an older one and does not cross it.  The input is not
    changed.  Not applied when some layers have a real age or `max_units` (the number of periods) would be exceeded."""
    pos = {u: i for i, u in enumerate(order)}
    if len(pos) < 2 or len(pos) >= max_units:          # age 0 is the Quaternary: positions start at 1
        return boreholes, False
    if any(getattr(L, "age", None) is not None for bh in boreholes for L in bh.layers):
        return boreholes, False
    out = []
    for bh in boreholes:
        new = []
        for L in bh.layers:
            u = unit_of(L)
            new.append(dataclasses.replace(L, age=(pos[u] + 1, pos[u] + 1)) if u in pos else L)
        out.append(dataclasses.replace(bh, layers=new))
    return out, True


def unit_stats(boreholes):
    """{unit: (number of layers, number of boreholes)} of the units found in the data."""
    layers, holes = {}, {}
    for bh in boreholes:
        for L in bh.layers:
            u = unit_of(L)
            if u:
                layers[u] = layers.get(u, 0) + 1
                holes.setdefault(u, set()).add(bh.name)
    return {u: (n, len(holes[u])) for u, n in layers.items()}


MODES = ("litho", "strat", "both")
SEP = " - "


def regroup(boreholes, mode):
    """Copies of the boreholes whose layers carry the key of the chosen division instead of the lithology
    (mode "litho": unchanged; "strat": the unit only; "both": unit + lithology).  Layers without a unit keep
    their lithology.  Returns (boreholes, {key: (unit, litho)})."""
    if mode not in ("strat", "both"):
        return boreholes, {}
    info, out = {}, []
    for bh in boreholes:
        new = []
        for L in bh.layers:
            u = unit_of(L)
            key = L.litho if not u else (u if mode == "strat" else f"{u}{SEP}{L.litho}")
            info.setdefault(key, (u, L.litho))
            new.append(dataclasses.replace(L, litho=key))
        out.append(dataclasses.replace(bh, layers=new))
    return out, info


def clean(order):
    """A list of unique, non-empty unit names from the settings file (ValueError otherwise)."""
    if not isinstance(order, list) or len(order) > MAX_UNITS:
        raise ValueError("invalid stratigraphic sequence")
    out = []
    for u in order:
        if not isinstance(u, str) or len(u) > MAX_NAME or "\x00" in u:
            raise ValueError("invalid stratigraphic sequence")
        u = u.strip()
        if u and u not in out:
            out.append(u)
    return out


_HEX = "0123456789abcdefABCDEF"


def clean_info(info):
    """{unit: {"code": str, "color": "#rrggbb" or "", "cover": bool}} from a settings file (ValueError when bad)."""
    if not isinstance(info, dict) or len(info) > MAX_UNITS:
        raise ValueError("invalid stratigraphic unit data")
    out = {}
    for u, d in info.items():
        if not isinstance(u, str) or len(u) > MAX_NAME or not isinstance(d, dict):
            raise ValueError("invalid stratigraphic unit data")
        code, color = d.get("code", ""), d.get("color", "")
        if not isinstance(code, str) or len(code) > MAX_CODE or "\x00" in code:
            raise ValueError("invalid stratigraphic unit data")
        if not isinstance(color, str) or (color and not (len(color) == 7 and color[0] == "#"
                                                         and all(c in _HEX for c in color[1:]))):
            raise ValueError("invalid stratigraphic unit data")
        out[u] = {"code": code, "color": color, "cover": bool(d.get("cover", False))}
    return out


def cover_units(boreholes, info=None):
    """The units of the cover (above the bedrock): those the user flagged, else the units of Quaternary age."""
    flagged = {u for u, d in (info or {}).items() if d.get("cover")}
    if flagged:
        return flagged
    return {unit_of(L) for bh in boreholes for L in bh.layers if getattr(L, "age", None) == (0, 0)} - {""}


def remap_ids(ids, table):
    """[table[i] for i in ids] - the new id of every cell / solid / triangle when the division is switched.  With
    NumPy (deps.get, so the switch in the settings is respected) one fancy-indexing step, otherwise a list; the
    result is the same list of ints."""
    from . import deps
    np = deps.get("numpy")
    if np is not None and len(ids) > 64:
        try:
            return np.asarray(table, dtype=np.int64)[np.asarray(ids, dtype=np.int64)].tolist()
        except (ValueError, IndexError, TypeError, MemoryError) as e:
            deps.note_fallback("remap_ids", e)
    return [table[i] for i in ids]


class GroupIndex:
    """The finest division (a key per unit + lithology) and the lookup tables to the coarser ones: every key has an
    id, the tables give the id of its label in a mode, so switching the mode never touches the geometry."""

    def __init__(self, info):
        self.keys = list(info)
        self.pos = {k: i for i, k in enumerate(self.keys)}
        self.info = dict(info)

    def label(self, key, mode):
        unit, litho = self.info[key]
        if mode == "strat" and unit:
            return unit
        if mode == "litho":
            return litho
        return key

    def mapping(self, mode):
        """{key: label} in the mode."""
        return {k: self.label(k, mode) for k in self.keys}

    def table(self, mode):
        """(table, names): table[key id] = id of the label in names."""
        names, where, table = [], {}, []
        for k in self.keys:
            lab = self.label(k, mode)
            if lab not in where:
                where[lab] = len(names)
                names.append(lab)
            table.append(where[lab])
        return table, names


def relabel_solids(solids, index, mode):
    """[(faces, litho)] with the key of every solid replaced by its label in `mode` (index = GroupIndex of the
    finest division; a key that is not in it stays).  The geometry is not touched."""
    table, names = index.table(mode)
    n_known = len(table)
    ids = [index.pos.get(lit, n_known) for _f, lit in solids]          # unknown keys: one id past the table
    new = remap_ids(ids, table + [n_known + len(names)])
    out = []
    for (f, lit), i in zip(solids, new):
        out.append((f, names[i] if i < len(names) else lit))
    return out
