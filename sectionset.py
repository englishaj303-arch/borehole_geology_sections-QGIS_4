"""The set of prepared 2D sections of this session and the unified names of their files (0.33.0).

Pure Python (no Qt, no QGIS): a section of the set keeps what is needed to draw it again (the build function of
its window, the faults and edits made in it); gui.py draws and writes the files.
"""
import math
import os
import re

STRAIGHT, BROKEN, INCLINED = "straight", "broken", "inclined"
FROM_MAP, FROM_3D = "map", "3d"


def safe_file_name(name):
    """A file name made of the letters, digits, spaces and . _ - of `name` (the rest becomes _)."""
    base = re.sub(r"[^\w\-. ]+", "_", str(name)).strip(" ._")[:80]
    return base or "section"


def kind_of(kinks, plane):
    """STRAIGHT, BROKEN (the line has at least one kink) or INCLINED (an inclined plane)."""
    if plane:
        return INCLINED
    return BROKEN if kinks else STRAIGHT


def line_length(line):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(line, line[1:]))


def file_base(prefix, number, count, name, kind):
    """<set>_<number>_<name>_<type> - the one pattern of every file of a set (the number has at least 2 digits,
    so the files sort in the order of the overview)."""
    digits = max(2, len(str(count)))
    head = safe_file_name(prefix)[:40].strip(" ._") or "section"
    body = safe_file_name(name)[:60].strip(" ._") or "section"
    return f"{head}_{number:0{digits}d}_{body}_{kind}"


def free_base(folder, base, exts):
    """`base`, or base_2, base_3 ... so that NO file of the formats `exts` exists: all formats of one section
    share their name and an export never overwrites a file."""
    out, n = base, 1
    while any(os.path.exists(os.path.join(folder, f"{out}.{e}")) for e in exts):
        n += 1
        out = f"{base}_{n}"
    return out


class Entry:
    """One prepared section.  `line` = [(x, y), ...]; `build(faults, edits)` draws it (a QGraphicsScene)."""

    def __init__(self, name, source, line, build, buffer=0.0, kinks=0, plane=None, boreholes=0, editable=True,
                 strat0=False):
        self.name, self.source, self.build = str(name), source, build
        self.line = [(float(x), float(y)) for x, y in line]
        self.buffer, self.boreholes = float(buffer), int(boreholes)
        self.kind = kind_of(kinks, plane)
        self.kinks = 0 if plane else int(kinks)
        self.length = line_length(self.line)
        self.editable, self.strat0 = bool(editable), bool(strat0)
        self.faults = self.edits = None
        self.visible = None                 # check boxes of the section window; None = the defaults of a window
        self.stale = False                  # the data were loaded again after the section was made
        self.viewer = None                  # its open window, if any
        self._plane = tuple(sorted((str(k), str(v)) for k, v in plane.items())) if plane else ()

    def key(self):
        """Two entries with the same key are the same section made again (a map line has no name of its own)."""
        return (self.source, self.name if self.source == FROM_3D else "",
                tuple((round(x, 3), round(y, 3)) for x, y in self.line), self._plane)

    def visibility(self):
        """Which groups of the drawing are shown - as in the section window."""
        if not self.editable:
            return {"strat": self.strat0}
        return dict(self.visible) if self.visible is not None else {
            "strat": self.strat0, "ground": False, "hatch": False, "ties": True, "breaks": True}


class SectionSet:
    def __init__(self):
        self.entries = []
        self._map_lines = 0

    def __len__(self):
        return len(self.entries)

    def add(self, entry):
        """Append the section, or replace the earlier one with the same key (it keeps its place; a map line
        also keeps its name, which the user may have changed)."""
        key = entry.key()
        for i, old in enumerate(self.entries):
            if old.key() == key:
                if entry.source == FROM_MAP:
                    entry.name = old.name
                self.entries[i] = entry
                return entry
        if entry.source == FROM_MAP:
            self._map_lines += 1
            entry.name = f"{entry.name} {self._map_lines}"
        self.entries.append(entry)
        return entry

    def number(self, entry):
        """The 1-based position of the section in the set (the number in its file name)."""
        return next(i for i, e in enumerate(self.entries, 1) if e is entry)

    def remove(self, rows):
        drop = set(rows)
        self.entries = [e for i, e in enumerate(self.entries) if i not in drop]

    def clear(self):
        self.entries, self._map_lines = [], 0

    def mark_stale(self):
        for e in self.entries:
            e.stale = True

    def counts(self):
        out = {STRAIGHT: 0, BROKEN: 0, INCLINED: 0}
        for e in self.entries:
            out[e.kind] += 1
        return out
