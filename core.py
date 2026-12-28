"""Data handling, section drawing and 3D layer creation (no GUI widgets)."""
import contextlib
import csv
import functools
import heapq
import difflib
import io
import itertools
import logging
import math
import os
import re
import stat
from dataclasses import dataclass, field

from qgis.PyQt.QtCore import Qt, QPointF
from qgis.PyQt.QtGui import QColor, QBrush, QPen, QPolygonF, QFont, QPainterPath
from qgis.PyQt.QtWidgets import QGraphicsScene
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProject, QgsFeature, QgsGeometry,
    QgsPoint, QgsPointXY, QgsVectorLayer, QgsMessageLog, Qgis, QgsVectorFileWriter, QgsRelation,
)

from . import accel as _accel
from . import edits as _edits
from . import patterns as _patterns
from . import section_labels as _sl
from . import legend as _legend
from . import xlsx
from . import strat_sequence
from .i18n import tr
from . import terrain as _terrain
from .utils import nonblocking_opener

LOG_TAG = "Borehole Geology"


def log_warning(msg):
    QgsMessageLog.logMessage(msg, LOG_TAG, Qgis.MessageLevel.Warning)


def log_debug(msg):
    QgsMessageLog.logMessage(msg, LOG_TAG, Qgis.MessageLevel.Info)


class Cancelled(BaseException):
    """The user stopped a long operation.  A BaseException on purpose: none of the `except Exception`
    blocks of the plugin may swallow it - it has to reach the window that started the operation."""


_PROGRESS = {"hook": None}
PROGRESS_EVERY = 25          # long loops over polygons report their progress (and can be cancelled) this often


def set_progress_hook(hook):
    """hook(done, total, text) or None.  The hook shows the progress and raises Cancelled when the user
    pressed Cancel (see gui._LongTask)."""
    _PROGRESS["hook"] = hook


def progress(done=None, total=None, text=None):
    """Called from the long loops: done of total (None = unknown) of the step `text`.  Costs nothing
    when nobody listens; may raise Cancelled."""
    hook = _PROGRESS["hook"]
    if hook is not None:
        hook(done, total, text)


_GEOM_ISSUES = {}          # message -> number of occurrences since the last take_geometry_issues()


_GEOM_MORE = "(more problems of other kinds than the listed ones - see the QGIS message log)"


def geometry_issue(msg):
    """A geometric correction failed and the uncorrected geometry was kept: write it to the QGIS
    log at once and remember it, so that the dialog can tell the user (take_geometry_issues)."""
    if msg not in _GEOM_ISSUES and len(_GEOM_ISSUES) >= 20:
        _GEOM_ISSUES[_GEOM_MORE] = _GEOM_ISSUES.get(_GEOM_MORE, 0) + 1     # counted, the dialog says so (0.31.19)
        log_warning(msg)
        return
    if msg not in _GEOM_ISSUES:
        log_warning(msg)
    _GEOM_ISSUES[msg] = _GEOM_ISSUES.get(msg, 0) + 1


def take_geometry_issues():
    """[(message, count)] of the geometry problems reported since the last call (cleared)."""
    out = list(_GEOM_ISSUES.items())
    _GEOM_ISSUES.clear()
    return out


CRS_SJTSK = "EPSG:5514"
CRS_WEB_MERCATOR = "EPSG:3857"
WEB_MERCATOR_LIMIT = 20037508.35
WEB_MERCATOR_RADIUS = 6378137.0

_LONLAT = ("Longitude [deg]", "Latitude [deg]",
           ["lon", "lng", "longitude", "x"], ["lat", "latitude", "y"])
_EASTNORTH = ("Easting (E) [m]", "Northing (N) [m]",
              ["easting", "east", "e", "x"], ["northing", "north", "n", "y"])

# key -> (authid, label, x label, y label, x keywords, y keywords)
# authid None = UTM family: the EPSG code follows from the zone (see UTM_FAMILIES, crs_authid)
INPUT_CRS = {
    "sjtsk": ("EPSG:5514", "S-JTSK (EPSG:5514)",
              "X (northing, latitude)", "Y (easting, longitude)", ["x"], ["y"]),
    "wgs84": ("EPSG:4326", "WGS84 geographic - lon/lat in degrees (EPSG:4326)", *_LONLAT),
    "etrs89": ("EPSG:4258", "ETRS89 geographic - lon/lat in degrees (EPSG:4258)", *_LONLAT),
    "nad83": ("EPSG:4269", "NAD83 geographic - lon/lat in degrees (EPSG:4269)", *_LONLAT),
    "nad83_harn": ("EPSG:4152", "NAD83(HARN) geographic - lon/lat in degrees (EPSG:4152)",
                   *_LONLAT),
    "nad83_nsrs2007": ("EPSG:4759", "NAD83(NSRS2007) geographic - lon/lat in degrees (EPSG:4759)",
                       *_LONLAT),
    "nad83_2011": ("EPSG:6318", "NAD83(2011) geographic - lon/lat in degrees (EPSG:6318)",
                   *_LONLAT),
    "nad83_csrs": ("EPSG:4617", "NAD83(CSRS) geographic - lon/lat in degrees (EPSG:4617)",
                   *_LONLAT),
    "utm_wgs84": (None, "WGS84 / UTM zone (Universal Transverse Mercator, EPSG:326xx N, 327xx S)", *_EASTNORTH),
    "utm_nad83": (None, "NAD83 / UTM zone 1N-23N (Universal Transverse Mercator, EPSG:269xx)", *_EASTNORTH),
    "utm_etrs89": (None, "ETRS89 / UTM zone 28N-38N (Universal Transverse Mercator, EPSG:258xx)", *_EASTNORTH),
    "utm_nad83_csrs": (None, "NAD83(CSRS) / UTM zone 7N-22N (Universal Transverse Mercator)",
                       *_EASTNORTH),
    "utm_nad83_2011": (None, "NAD83(2011) / UTM zone 10N-19N (Universal Transverse Mercator)",
                       *_EASTNORTH),
    "utm_nad83_harn": (None, "NAD83(HARN) / UTM zone 4N-5N, 10N-19N (Universal Transverse Mercator)",
                       *_EASTNORTH),
    "webmerc": (CRS_WEB_MERCATOR, "Web Mercator / Pseudo-Mercator (EPSG:3857)", *_EASTNORTH),
}

# UTM families: key -> (EPSG base of the northern zones, base of the southern zones or None,
#                       first zone, last zone, default zone)
UTM_FAMILIES = {
    "utm_wgs84": (32600, 32700, 1, 60, 33),     # WGS84 / UTM zone 1N..60N (EPSG:326xx), 1S..60S (327xx)
    "utm_nad83": (26900, None, 1, 23, 14),      # NAD83 / UTM zone 1N..23N (EPSG:269xx)
    "utm_etrs89": (25800, None, 28, 38, 33),    # ETRS89 / UTM zone 28N..38N (EPSG:258xx)
}

# geographic systems of the NAD83 family: their metric working system is NAD83 / UTM
_NAD83_GEOGRAPHIC = ("EPSG:4269", "EPSG:4152", "EPSG:4759", "EPSG:6318", "EPSG:4617")


# UTM of the NAD83 realizations: key -> (name in the EPSG registry, first zone, last zone,
# default zone, {zone: EPSG code}).  The codes are only the first guess: every one is checked
# against the name QGIS has for it, and when it does not match (or is missing) the EPSG codes are
# searched for the name "<name> / UTM zone <n>N", so a wrong code can never be used silently.
_HARN_UTM = {4: 3750, 5: 3751, **{z: 3740 + z - 10 for z in range(10, 20)}}    # no 6N-9N in EPSG

_UTM_NAMED = {
    "utm_nad83_csrs": ("NAD83(CSRS)", 7, 22, 17,
                       {7: 3154, 8: 3155, 9: 3156, 10: 3157, 11: 2955, 12: 2956, 13: 2957,
                        14: 3158, 15: 3159, 16: 3160, 17: 2958, 18: 2959, 19: 2960, 20: 2961,
                        21: 2962, 22: 3761}),
    "utm_nad83_2011": ("NAD83(2011)", 10, 19, 17,
                       {z: 6339 + z - 10 for z in range(10, 20)}),
    "utm_nad83_harn": ("NAD83(HARN)", 4, 19, 17, _HARN_UTM),
}
_UTM_FOUND = {}                      # (key, zone) -> authid, found once per session


def is_utm(crs_key):
    return crs_key in UTM_FAMILIES or crs_key in _UTM_NAMED


def utm_zone_info(crs_key):
    """(first zone, last zone, default zone, southern hemisphere possible) of a UTM entry."""
    if crs_key in _UTM_NAMED:
        _, z0, z1, default, _ = _UTM_NAMED[crs_key]
        return z0, z1, default, False
    _, south_base, z0, z1, default = UTM_FAMILIES[crs_key]
    return z0, z1, default, south_base is not None


def utm_valid_zones(crs_key):
    """Sorted list of the UTM zones that exist for a UTM entry (the datums NAD83(HARN) has gaps)."""
    if crs_key in _UTM_NAMED and _UTM_NAMED[crs_key][4]:
        return sorted(_UTM_NAMED[crs_key][4])
    z0, z1, _, _ = utm_zone_info(crs_key)
    return list(range(z0, z1 + 1))


def _utm_name_matches(description, name, zone):  # noqa: D401
    """True for '<name> / UTM zone <zone>N', also when a newer PROJ/GDAL adds a realization or
    an epoch to the datum name (e.g. 'NAD83(CSRS)v7 / UTM zone 17N')."""
    pattern = (re.escape(name) + r"(?:\s*v\d+(?:\.\d+)?|\s*\([^)]*\))*\s*/\s*UTM\s+zone\s+"
               + str(int(zone)) + r"N\b")
    # re.match: an authority or a locale added after the name ("... 17N [EPSG:2958]") is allowed
    return re.match(pattern, description.strip(), re.IGNORECASE) is not None


def _find_named_utm(crs_key, zone):
    """EPSG code of '<datum> / UTM zone <zone>N' (names are checked, see _UTM_NAMED)."""
    if (crs_key, zone) in _UTM_FOUND:
        return _UTM_FOUND[(crs_key, zone)]
    name, _, _, _, known = _UTM_NAMED[crs_key]
    want = f"{name} / UTM zone {zone}N"
    first = known.get(zone)
    # the search is limited to the blocks of the EPSG registry where these systems are
    blocks = itertools.chain(range(2955, 2963), range(3154, 3161), range(3740, 3762),
                             range(6330, 6350))
    codes = ([first] if first else []) + [c for c in blocks if c != first]
    for code in codes:
        crs = QgsCoordinateReferenceSystem(f"EPSG:{code}")
        if crs.isValid() and _utm_name_matches(crs.description(), name, zone):
            _UTM_FOUND[(crs_key, zone)] = f"EPSG:{code}"
            return _UTM_FOUND[(crs_key, zone)]
    raise ValueError(f"'{want}' was not found in the coordinate systems of this QGIS "
                     "installation - choose another zone or coordinate system.")


def crs_authid(crs_key, zone=None, south=False):
    """EPSG code of an input system; the UTM entries need the zone (and the hemisphere)."""
    if not is_utm(crs_key):
        return INPUT_CRS[crs_key][0]
    z0, z1, default, south_ok = utm_zone_info(crs_key)
    zone = default if zone is None else int(zone)
    if not z0 <= zone <= z1:
        raise ValueError(f"UTM zone {zone} is outside {z0}..{z1} for this datum.")
    if south and not south_ok:
        raise ValueError("The southern hemisphere is not available for this datum.")
    if crs_key in _UTM_NAMED:
        if _UTM_NAMED[crs_key][4] and zone not in _UTM_NAMED[crs_key][4]:
            raise ValueError(f"{_UTM_NAMED[crs_key][0]} / UTM zone {zone}N does not exist "
                             f"(zones: {', '.join(str(z) for z in sorted(_UTM_NAMED[crs_key][4]))}).")
        return _find_named_utm(crs_key, zone)
    north, south_base = UTM_FAMILIES[crs_key][:2]
    return f"EPSG:{(south_base if south else north) + zone}"


_GEOGRAPHIC_TO_UTM_KEY = {"EPSG:4617": "utm_nad83_csrs", "EPSG:6318": "utm_nad83_2011",
                          "EPSG:4152": "utm_nad83_harn"}


def utm_authid_and_note(lon, lat, src_authid):
    """(metric UTM system, note) for a point in degrees.  The UTM of the same datum realization
    is used where there is one; otherwise the note says which other datum is the fallback
    (it is empty when the realization is kept)."""
    zone = min(max(int(math.floor((lon + 180.0) / 6.0)) + 1, 1), 60)
    key = _GEOGRAPHIC_TO_UTM_KEY.get(src_authid)
    if key and lat >= 0:                   # NAD83(CSRS), NAD83(2011), NAD83(HARN): no datum shift
        with contextlib.suppress(ValueError):      # zone outside the range of that realization
            return crs_authid(key, zone), ""
    if src_authid in _NAD83_GEOGRAPHIC and lat >= 0 and 1 <= zone <= 23:
        auth, other = f"EPSG:{26900 + zone}", "NAD83 / UTM"
    elif src_authid == "EPSG:4258" and lat >= 0 and 28 <= zone <= 38:
        return f"EPSG:{25800 + zone}", ""
    else:
        auth, other = f"EPSG:{(32600 if lat >= 0 else 32700) + zone}", "WGS84 / UTM"
    note = ""
    if key or src_authid == "EPSG:4759":      # a realization of its own (plain NAD83 = NAD83 / UTM)
        note = (f"no UTM zone {zone}{'N' if lat >= 0 else 'S'} of the same NAD83 realization as the "
                f"file ({src_authid}) - the working system is {other} ({auth}); the datums differ "
                "by up to about 1-2 m")
    return auth, note


# The coordinate system of the loaded boreholes: the one chosen for the CSV file ("source"), and
# the metric one the plugin works in ("work": map layers, sections, 3D).  They are the same for
# every projected system; a geographic system (degrees) and Web Mercator (distances are
# stretched by 1 / cos(latitude)) cannot be used for distances in metres, so the plugin works in
# the UTM zone of the data and the QGIS project keeps the system of the CSV file.
_DATA_CRS = {"source": CRS_SJTSK, "work": CRS_SJTSK}


def source_crs_authid():
    return _DATA_CRS["source"]


def work_crs_authid():
    return _DATA_CRS["work"]


def work_crs():
    return QgsCoordinateReferenceSystem(_DATA_CRS["work"])


DELIMITERS = [("Auto-detect", None), ("Semicolon ;", ";"), ("Comma ,", ","),
              ("Tab", "\t"), ("Space", " "), ("Pipe |", "|")]


@dataclass
class Layer:
    top: float
    bottom: float
    litho: str
    age: tuple = None   # (youngest_index, oldest_index) in STRAT_NAMES, or None
    extra: dict = None  # all columns of the layers CSV row: header -> text
    desc: str = None    # description text for the borehole logs (None = same as litho)
    strat_text: str = ""  # text of the stratigraphy column chosen in a borehole profile ("" = none)


@dataclass
class Borehole:
    name: str
    x: float          # easting in the working CRS (work_crs_authid())
    y: float          # northing in the working CRS (work_crs_authid())
    z: float          # collar altitude
    depth: float
    layers: list = field(default_factory=list)
    azimuth: float = 0.0   # 0..360 deg clockwise from North (0 = N, 90 = E)
    dip: float = 0.0       # 0..90 deg inclination from vertical (0 = vertical, 90 = horizontal)

    def point_at(self, md):
        """3D coordinates (x, y, z) at measured along-hole depth `md`."""
        inc = math.radians(self.dip)
        az = math.radians(self.azimuth)
        horiz = md * math.sin(inc)
        return (
            self.x + horiz * math.sin(az),
            self.y + horiz * math.cos(az),
            self.z - md * math.cos(inc),
        )

    def z_at(self, md):
        """Elevation a.s.l. at measured along-hole depth `md`."""
        return self.z - md * math.cos(math.radians(self.dip))


@dataclass
class Projected:
    bh: Borehole
    dist: float
    offset: float
    d_top: float = None
    d_bot: float = None
    s_top: float = 0.0     # signed distance of the collar from the section line (+ = left of it)
    s_bot: float = 0.0     # the same for the bottom of the borehole
    kx: float = 0.0        # gradient of the strata perpendicular to the section (m per m, + = rising to the left)
    path: object = None    # inclined hole + broken line: md -> (distance along the line, signed offset)

    def __post_init__(self):
        if self.d_top is None:
            self.d_top = self.dist
        if self.d_bot is None:
            self.d_bot = self.dist

    def d_at(self, md):
        """Distance along section polyline at measured along-hole depth `md`."""
        if self.bh.depth <= 1e-9:
            return self.d_top
        if self.path is not None:          # the trace of the hole bends with the line: no interpolation
            return self.path(md)[0]
        t = md / self.bh.depth
        return self.d_top + (self.d_bot - self.d_top) * t

    def s_at(self, md):
        """Signed distance of the borehole from the section plane at along-hole depth `md`
        (an inclined borehole crosses the plane in one point only, there s = 0)."""
        if self.bh.depth <= 1e-9:
            return self.s_top
        if self.path is not None:
            return self.path(md)[1]
        return self.s_top + (self.s_bot - self.s_top) * md / self.bh.depth

    def z_at(self, md):
        """Elevation of the stratum point at `md` moved into the section plane: the strata
        rise by kx per metre to the left of the line, so the point at distance s is
        lowered by kx * s; = real elevation if kx = 0."""
        return self.bh.z_at(md) - self.kx * self.s_at(md)


# ----------------------------------------------------------------- CSV input
def _norm(s):
    """Text without diacritics, lower case (shared with patterns.py, which core imports)."""
    return _patterns.norm_text(s)


MAX_TABLE_BYTES = 100 * 1024 * 1024
# Plausible ranges of the input values; anything outside is a data error (units, a shifted
# column ...) and would only produce absurdly large models.
MAX_COORD = 1e8                 # projected coordinates [m]
# physically sensible ranges of some projected systems [m]: (min, max) of easting and northing
UTM_EASTING = (0.0, 1000000.0)      # the zones overlap: eastings beyond 100-900 km are legal
UTM_NORTHING = (0.0, 10000000.0)
UTM_LAT_MIN, UTM_LAT_MAX = -80.0, 84.0     # latitudes covered by UTM (poles: UPS, not supported)
SJTSK_LIMIT = 3e6               # |X| and |Y| of S-JTSK (the Czech Republic: ~0.4-1.3 million)
MAX_ELEV = 12000.0              # ground elevation [m a.s.l.]: -MAX_ELEV .. +MAX_ELEV
MAX_DEPTH = 20000.0             # total depth and layer depths [m] (deepest borehole: 12.3 km)
MAX_TABLE_ROWS = 1_000_000
MAX_TABLE_COLUMNS = 1000
MAX_TABLE_CELL = 32768
MAX_NAME_LEN = 256                # borehole names and lithology names are cut to this (labels, textures)
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")


def clean_name(text):
    """Name of a borehole / lithology: control characters (a tab or a line break inside a quoted CSV
    cell) become one space - the file of section edits refuses such names, so edits of a project
    that has them could not be loaded again."""
    return _CONTROL_CHARS.sub(" ", text).strip()


_BLANK_HEADER_RE = re.compile(r"^\(column \d+\)$")


def is_blank_header(name):
    """True for the placeholder name '(column N)' that read_table gives to a blank header."""
    return bool(_BLANK_HEADER_RE.match(name or ""))


def read_table(path, delimiter=None, max_rows=None, max_bytes=MAX_TABLE_BYTES, sheet=None):
    """Return (header, rows). Auto-detects encoding (UTF-8, UTF-16 with BOM, cp1250, latin-1);
    delimiter=None -> auto.  max_rows=N reads only the beginning of the file (header + at most
    N rows) - enough for a preview of the column names of a big file.  A file larger than
    max_bytes (when read whole) or a binary file (NUL bytes) is rejected."""
    if xlsx.is_xlsx(path):                    # 0.31.8: a sheet of an Excel workbook (the delimiter is not used)
        return _table_from_rows(xlsx.read_rows(path, sheet, max_rows), path, max_rows)
    try:
        fh = open(path, "rb", opener=nonblocking_opener)   # open first, then check the descriptor (no TOCTOU)
    except OSError as e:
        raise ValueError(f"Cannot read the file ({e.strerror or e}): {path}") from e
    with fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode):      # FIFO, device ...: size 0, read() could block forever
            raise ValueError("Not a regular file: " + path)
        if max_rows is None and st.st_size > max_bytes:
            raise ValueError(f"File is larger than {max_bytes // (1024 * 1024)} MB - "
                             f"not a CSV table: {path}")
        head = fh.read(2)
        fh.seek(0)
        utf16 = head in (b"\xff\xfe", b"\xfe\xff")
        if max_rows is None:
            raw = fh.read(max_bytes + 1)        # the file may have grown since os.stat
            if len(raw) > max_bytes:
                raise ValueError(f"File is larger than {max_bytes // (1024 * 1024)} MB - "
                                 f"not a CSV table: {path}")
        else:                              # preview: at most 256 KB, whatever the file looks like
            raw = fh.read(262144)          # (a file without line breaks would be read whole)
            if len(raw) == 262144 and not utf16:      # do not cut a multi-byte character
                cut = max(raw.rfind(b"\n"), raw.rfind(b"\r"))
                if cut > 0:
                    raw = raw[:cut]
    if utf16:
        raw = raw[:len(raw) // 2 * 2]
        text = raw.decode("utf-16", errors="replace" if max_rows is not None else "strict")
    else:
        if b"\x00" in raw:
            raise ValueError("Binary file (contains NUL bytes), not a CSV table: " + path)
        text = None
        for enc in ("utf-8-sig", "cp1250", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                logging.getLogger(__name__).debug("CSV is not %s, trying the next encoding", enc)
                continue
    first = next((ln for ln in text[:65536].splitlines() if ln.strip()), "")   # first non-blank line
    if delimiter is None:
        def _splits(cand):                # the delimiter must split the line outside the quotes
            try:
                return len(next(csv.reader([first], delimiter=cand))) > 1
            except (csv.Error, StopIteration):
                return False
        for cand in (";", "\t", "|", ","):
            if cand in first and _splits(cand):
                delimiter = cand
                break
        else:
            delimiter = " " if len(first.split()) > 1 else ","
    if max_rows is not None:
        text = text[:262144]               # a preview needs only the first lines (as many characters as bytes read)
    raw = None                             # raw bytes and text would otherwise coexist with rows
    rows = []
    try:
        for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter,
                            skipinitialspace=(delimiter == " ")):
            if not any(c.strip() for c in r):
                continue
            if len(r) > MAX_TABLE_COLUMNS:
                raise ValueError(f"More than {MAX_TABLE_COLUMNS} columns - not a CSV table: {path}")
            if max(map(len, r)) > MAX_TABLE_CELL:
                raise ValueError(f"A cell longer than {MAX_TABLE_CELL} characters (row "
                                 f"{len(rows) + 1}) - not a CSV table: {path}")
            rows.append(r)
            if max_rows is not None and len(rows) > max_rows:
                break                      # a preview needs only the header and a few rows
            if len(rows) > MAX_TABLE_ROWS:
                raise ValueError(f"More than {MAX_TABLE_ROWS:,} rows - too large for the plugin: "
                                 f"{path}")
    except csv.Error as e:
        raise ValueError(f"Not a valid CSV table ({e}): {path}") from e
    finally:
        text = None
    return _table_from_rows(rows, path, max_rows)


def _table_from_rows(rows, path, max_rows):
    """(header, rows) from the rows of a CSV file or of a sheet."""
    if not rows:
        raise ValueError("File is empty: " + path)
    if max_rows is not None:
        rows = rows[:max_rows + 1]
    # a blank header would collide with other blank headers (and with "no column") later on
    header, seen = [], {}
    for i, h in enumerate(rows[0]):
        h = h.strip() or f"(column {i + 1})"
        if h in seen:                          # two equal names would overwrite each other
            seen[h] += 1
            h = f"{h} ({seen[h]})"
        else:
            seen[h] = 1
        header.append(h)
    return header, rows[1:]


def to_float(s):
    """Number from text ('1,5', '1 000.5'); None for text, NaN and +/-Inf (the latter would
    break the sorting of layers and the JSON of the 3D viewer)."""
    try:
        v = float(str(s).strip().replace("\xa0", "").replace(" ", "").replace(",", "."))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


# Stratigraphy, youngest -> oldest (index grows with age): ONE table, so that the names, the
# labels and the colours (ICS) of a period can never get out of step
STRATIGRAPHY = [
    # (key, Czech label, English name, colour)
    ("kvarter", "kvartér", "Quaternary", "#F9F97F"),
    ("neogen", "neogén", "Neogene", "#FFE619"),
    ("paleogen", "paleogén", "Palaeogene", "#FD9A52"),
    ("krida", "křída", "Cretaceous", "#7FC64E"),
    ("jura", "jura", "Jurassic", "#34B2C9"),
    ("trias", "trias", "Triassic", "#812B92"),
    ("perm", "perm", "Permian", "#F04028"),
    ("karbon", "karbon", "Carboniferous", "#67A599"),
    ("devon", "devon", "Devonian", "#CB8C37"),
    ("silur", "silur", "Silurian", "#B3E1B6"),
    ("ordovik", "ordovik", "Ordovician", "#009270"),
    ("kambrium", "kambrium", "Cambrian", "#7FA056"),
    ("proterozoikum", "proterozoikum", "Proterozoic", "#F74370"),
]
STRAT_NAMES = [r[0] for r in STRATIGRAPHY]
STRAT_LABELS = [r[1] for r in STRATIGRAPHY]
STRAT_ENGLISH = [r[2] for r in STRATIGRAPHY]
STRAT_COLORS = [r[3] for r in STRATIGRAPHY]
_STRAT_TERMS = {n: (i, i) for i, n in enumerate(STRAT_NAMES)}
_STRAT_TERMS.update({
    "tercier": (1, 2), "mesozoikum": (3, 5), "paleozoikum": (6, 11), "permokarbon": (6, 7),
    # English / Latin synonyms
    "quaternary": (0, 0), "neogene": (1, 1), "paleogene": (2, 2), "cretaceous": (3, 3),
    "jurassic": (4, 4), "triassic": (5, 5), "permian": (6, 6), "carboniferous": (7, 7),
    "devonian": (8, 8), "silurian": (9, 9), "ordovician": (10, 10), "cambrian": (11, 11),
    "proterozoic": (12, 12), "tertiary": (1, 2), "mesozoic": (3, 5), "paleozoic": (6, 11),
    # British spelling
    "palaeogene": (2, 2), "palaeozoic": (6, 11),
})


# Czech adjective endings after the stem of a period name (kridovy, triasovy, permsky, kvarterni)
_STRAT_ENDING = re.compile(r"(?:(?:ov|sk|ck|n)?(?:y|a|e|i|ym|ych|ymi|eho|ou|em|ni)|a|u|y|e|ou)?")


@functools.lru_cache(maxsize=256)
def _garbled_rx(word):
    """Pattern of a word whose ? and * stand for a lost character (one compile per word)."""
    return re.compile("^" + "".join("." if c in "?*" else re.escape(c) for c in word) + "$")


_STRAT_STEMS = {"jura": "jur"}          # jurasky is not "jura" + ending: the adjective is jursky
MAX_STRAT_TEXT = 512                    # characters of a stratigraphy cell that are examined
MAX_STRAT_WORD = 64                     # no period name is longer: longer "words" are not examined


def _strat_word(word):
    """Whole-word match of a period name: the word is the name itself or its Czech adjective
    ('triasovy', 'permsky'); 'permeable' or 'industrial' do not match."""
    if word in _STRAT_TERMS:
        return _STRAT_TERMS[word]
    for name in sorted(_STRAT_TERMS, key=len, reverse=True):
        stem = _STRAT_STEMS.get(name) or (name[:-1] if name.endswith("a") and len(name) > 4 else name)
        if len(stem) >= (3 if name in _STRAT_STEMS else 4) and word.startswith(stem) and \
                _STRAT_ENDING.fullmatch(word[len(stem):]):
            return _STRAT_TERMS[name]
    return None


def parse_strat(text):
    """'neogén', 'Terciér', 'Cretaceous', 'křída-jura' ... -> (youngest_idx, oldest_idx) or None.

    Upper / lower case and diacritics are ignored (é = e, ř = r, ...).  A letter that was
    lost or garbled by a machine error ('k?ida', 'kida') is tolerated as well."""
    t = _norm(str(text)[:MAX_STRAT_TEXT].replace("\ufffd", "?"))     # a period name is never thousands of characters
    if not t:
        return None
    found = []
    left = []
    for word in re.findall(r"[a-z?*]+", t):
        if len(word) > MAX_STRAT_WORD:                 # not a period name (and keeps the regexes fast)
            continue
        word = word.rstrip("?*") if word.strip("?*") else word   # 'kreda?', 'trias??': uncertain, not damaged
        if "?" not in word and "*" not in word:
            hit = _strat_word(word)
            if hit is not None:
                found.append(hit)
                continue
        left.append(word)
    # what is left: words with a lost or garbled character
    for word in (w for w in left if len(w) >= 4):
        rx = _garbled_rx(word)
        hits = [n for n in _STRAT_TERMS if rx.match(n)]
        if not hits:
            hits = difflib.get_close_matches(word.replace("?", "").replace("*", ""),
                                             list(_STRAT_TERMS), n=1, cutoff=0.8)
        if hits:
            found.append(_STRAT_TERMS[hits[0]])
    if not found:
        return None
    return (min(a for a, _ in found), max(b for _, b in found))


def ages_compatible(a, b):
    """Unknown age never blocks a correlation; known ages must overlap."""
    if a is None or b is None:
        return True
    return a[0] <= b[1] and b[0] <= a[1]


def age_label(a):
    if a is None:
        return "?"
    return STRAT_LABELS[a[0]] if a[0] == a[1] else f"{STRAT_LABELS[a[0]]}-{STRAT_LABELS[a[1]]}"


def guess_column(header, keywords, default=0):
    """Index of best matching column: the whole heading, then a heading that CONTAINS the
    keyword (keywords of 3+ characters), then a heading that has a short keyword (x, y, to, do,
    e, n...) as a whole word - so "X (northing, latitude)" is found by "x" and "Layer to [m]" by
    "to", while "to" is never taken from the middle of another word ("total")."""
    h = [_norm(x) for x in header]
    for k in keywords:
        if k in h:
            return h.index(k)
    for k in keywords:
        if len(k) >= 3:
            for i, c in enumerate(h):
                if k in c:
                    return i
    words = [set(re.findall(r"[^\W_]+", c)) for c in h]      # the words of every heading
    for k in keywords:
        if len(k) < 3:
            for i, w in enumerate(words):
                if k in w:
                    return i
    return default


def _convert_to_work_crs(bhs, raw_line, src, src_id, warnings):
    """Boreholes given in degrees (or Web Mercator) -> metres of the UTM zone of their centre.

    bhs: name -> Borehole with the coordinates of the file; the boreholes that cannot be
    converted are removed.  Returns the EPSG code of the working system."""
    ctx = QgsProject.instance().transformContext()
    geographic = src.isGeographic()

    def lonlat(b):
        """Longitude / latitude [deg] of a borehole without a transformation: the file is in
        degrees (of its own datum - the difference to WGS84 does not matter for the zone) or in
        Web Mercator (spherical formulas of EPSG:3857)."""
        if geographic:
            return b.x, b.y
        return (math.degrees(b.x / WEB_MERCATOR_RADIUS),
                math.degrees(2.0 * math.atan(math.exp(b.y / WEB_MERCATOR_RADIUS)) - math.pi / 2.0))
    # centre of the boreholes in degrees: the longitude is a circular mean (boreholes at 179.9
    # and -179.9 deg lie at the antimeridian, not at 0 deg); at most ~2000 boreholes are used
    items = list(bhs.values())
    step = max(1, len(items) // 2000)
    try:
        s_sin = s_cos = s_lat = 0.0
        n_ok = 0
        for b in items[::step]:
            try:
                w_lon, w_lat = lonlat(b)
            except (OverflowError, ValueError) as e:     # the borehole is skipped for the centre
                log_debug(f"Centre of the boreholes: {b.name} skipped ({type(e).__name__}: {e})")
                continue
            if not (math.isfinite(w_lon) and math.isfinite(w_lat)):
                continue
            if not (UTM_LAT_MIN <= w_lat <= UTM_LAT_MAX):    # polar outliers are skipped below:
                continue                                      # they must not move the centre
            rl = math.radians(w_lon)
            s_sin += math.sin(rl)
            s_cos += math.cos(rl)
            s_lat += w_lat
            n_ok += 1
        if n_ok == 0:
            raise ValueError("centre of the boreholes is not finite")
        lon = math.degrees(math.atan2(s_sin, s_cos))
        lat = s_lat / n_ok
        if not (math.isfinite(lon) and math.isfinite(lat)):
            raise ValueError("centre of the boreholes is not finite")
    except Exception as e:                 # QgsCsException, ValueError
        raise ValueError(f"Cannot find the UTM zone of the boreholes ({type(e).__name__}: {e}); "
                         "check the coordinate system.") from e
    work_id, note = utm_authid_and_note(lon, lat, src_id)
    if note:
        warnings.append("Coordinate system: " + note)
    xform = QgsCoordinateTransform(src, QgsCoordinateReferenceSystem(work_id), ctx)
    zone_c = min(max(int(math.floor((lon + 180.0) / 6.0)) + 1, 1), 60)
    cm = (zone_c - 1) * 6.0 - 180.0 + 3.0                  # central meridian of the chosen zone
    n_far, far_max, n_other_hemi = 0, 0.0, 0
    for name in list(bhs):
        bh = bhs[name]
        try:
            b_lat = lonlat(bh)[1]
            if not (UTM_LAT_MIN <= b_lat <= UTM_LAT_MAX):      # beyond the UTM grid (polar caps)
                raise ValueError(f"latitude {b_lat:.2f} deg is outside the UTM range "
                                 f"{UTM_LAT_MIN:g}..{UTM_LAT_MAX:g} deg")
            p = xform.transform(QgsPointXY(bh.x, bh.y))
            if not (math.isfinite(p.x()) and math.isfinite(p.y())
                    and abs(p.x()) <= MAX_COORD and abs(p.y()) <= MAX_COORD):
                raise ValueError("outside the valid range")
            if not (UTM_EASTING[0] <= p.x() <= UTM_EASTING[1] and abs(p.y()) <= UTM_NORTHING[1]):
                raise ValueError(f"UTM coordinates {p.x():.0f}, {p.y():.0f} are outside the range of the "
                                 "zone (the boreholes are too far from its central meridian)")
            b_lon = lonlat(bh)[0]
            d_lon = abs(((b_lon - cm + 180.0) % 360.0) - 180.0)
            if d_lon > 9.0:
                n_far += 1
                far_max = max(far_max, d_lon)
            if (b_lat >= 0) != (lat >= 0):
                n_other_hemi += 1
        except Exception as e:             # QgsCsException, ValueError (range) and the like
            warnings.append(f"Boreholes file, line {raw_line.get(name, '?')} ({name}): coordinate "
                            f"transformation failed ({type(e).__name__}: {e}) - skipped")
            del bhs[name]
            continue
        bh.x, bh.y = p.x(), p.y()
    if n_far:
        warnings.append(f"Coordinate system: {n_far} borehole(s) lie more than 9 deg of longitude "
                        f"(up to {far_max:.1f} deg) from the central meridian of the working UTM zone "
                        f"{work_id} - distances there are distorted; the data should lie in one or two "
                        "neighbouring zones")
    if n_other_hemi:
        warnings.append(f"Coordinate system: {n_other_hemi} borehole(s) lie in the other hemisphere than "
                        f"the centre of the data - their northings are negative / shifted by 10 000 000 m "
                        f"in {work_id}")
    return work_id


MAX_ISSUES_PER_BOREHOLE = 5       # overlaps / gaps listed for one borehole (the rest is only counted)


MAX_WARNINGS = 2000           # a damaged CSV file with hundreds of thousands of lines must not fill the memory


class _Warnings(list):
    """The warnings of the loader: after MAX_WARNINGS one more line says that the rest was left out."""

    def append(self, msg):
        if len(self) < MAX_WARNINGS:
            super().append(msg)
        elif len(self) == MAX_WARNINGS:
            super().append(f"... further warnings omitted (limit {MAX_WARNINGS} reached)")


def build_boreholes(h1, r1, m1, h2, r2, m2, crs_key="sjtsk", utm_zone=None, utm_south=False):
    """m1: dict name,x,y,z,depth[,azimuth,dip] -> column index (-1 = none).
    m2: dict name,top,bottom,litho[,strat] -> column index (-1 = none).

    The coordinate system of the CSV file is given by crs_key (see INPUT_CRS; for the UTM
    families also utm_zone and utm_south).  A projected system is used as it is - the boreholes
    keep the coordinates of the file.  A geographic system (degrees) and Web Mercator cannot be
    used for distances in metres, so those boreholes are converted to the UTM zone of the data
    (see work_crs_authid()); source_crs_authid() is the system of the file.
    S-JTSK: column 'x' = X (northing), 'y' = Y (easting), both negative in
    EPSG:5514; QGIS point = (-Y, -X).  The minus sign is made automatically: in the whole area of
    EPSG:5514 (Czech Republic, Slovakia) both coordinates are negative, so a positive value (the
    usual way of writing S-JTSK) can only be a missing sign and is made negative.
    Other CRS: column 'x' = lon/easting, 'y' = lat/northing.
    """
    src_id = crs_authid(crs_key, utm_zone, utm_south)
    src = QgsCoordinateReferenceSystem(src_id)
    if not src.isValid():
        raise ValueError(f"The coordinate system {src_id} is not known to this QGIS installation.")
    # degrees and Web Mercator (scale 1/cos(lat)) are not metric: work in a local UTM zone
    needs_work_crs = src.isGeographic() or src_id == CRS_WEB_MERCATOR
    raw_line = {}                      # borehole name -> line of the file (for the warnings)
    for key in ("name", "x", "y", "z", "depth"):
        if m1.get(key, -1) < 0:
            raise ValueError(f"Boreholes file: no column selected for '{key}'.")
    for key in ("name", "top", "bottom", "litho"):
        if m2.get(key, -1) < 0:
            raise ValueError(f"Layers file: no column selected for '{key}'.")
    warnings, bhs, bad_strat = _Warnings(), {}, set()
    n_unsigned = 0                     # S-JTSK rows written without the minus sign (it is added)
    n_mixed = 0                        # S-JTSK rows with one negative and one positive coordinate
    n_swapped = 0                      # S-JTSK rows with |X| < |Y| (the columns are probably swapped)
    n_cut = 0                          # names cut to MAX_NAME_LEN
    az_idx = m1.get("azimuth", -1)
    dip_idx = m1.get("dip", -1)
    for n, r in enumerate(r1, start=2):
        try:
            name = clean_name(r[m1["name"]])
            if len(name) > MAX_NAME_LEN:
                name = name[:MAX_NAME_LEN]
                n_cut += 1
            sx, sy = to_float(r[m1["x"]]), to_float(r[m1["y"]])
            z, depth = to_float(r[m1["z"]]), to_float(r[m1["depth"]])
        except IndexError:
            warnings.append(f"Boreholes file, line {n}: too few columns - skipped")
            continue
        if not name or None in (sx, sy, z):
            warnings.append(f"Boreholes file, line {n}: invalid values - skipped")
            continue
        if depth is not None and depth > MAX_DEPTH:
            warnings.append(f"Boreholes file, line {n} ({name}): total depth {depth:g} m is "
                            f"over {MAX_DEPTH:g} m - skipped")
            continue
        if abs(z) > MAX_ELEV:
            warnings.append(f"Boreholes file, line {n} ({name}): elevation {z:g} m is outside "
                            f"+-{MAX_ELEV:g} m - skipped")
            continue
        if depth is None and r[m1["depth"]].strip():
            warnings.append(f"Boreholes file, line {n} ({name}): invalid total depth "
                            f"'{r[m1['depth']].strip()}' - the depth of the layers is used")
        if depth == 0:
            warnings.append(f"Boreholes file, line {n} ({name}): total depth 0 - the depth of the "
                            "layers is used")
        if depth is not None and depth < 0:
            warnings.append(f"Boreholes file, line {n} ({name}): negative total depth {depth:g} "
                            "- replaced by 0 (the depth of the layers is used)")
            depth = 0.0

        raw_az = r[az_idx].strip() if 0 <= az_idx < len(r) else ""
        if not raw_az:
            az = 0.0
        else:
            az = to_float(raw_az)
            if az is None:
                warnings.append(f"Boreholes file, line {n} ({name}): invalid azimuth '{raw_az}' - assumed 0")
                az = 0.0
            elif az == 360.0:
                az = 0.0                   # 360 deg is a usual way to write the north
            elif az < 0.0 or az > 360.0:
                warnings.append(f"Boreholes file, line {n} ({name}): azimuth {az:g} outside 0..360 deg - normalized")
                az = az % 360.0

        raw_dip = r[dip_idx].strip() if 0 <= dip_idx < len(r) else ""
        if not raw_dip:
            dip = 0.0
        else:
            dip = to_float(raw_dip)
            if dip is None:
                warnings.append(f"Boreholes file, line {n} ({name}): invalid dip/deviation '{raw_dip}' - assumed 0")
                dip = 0.0
            else:
                shown = dip                       # one warning per borehole, not one per rule (0.31.9)
                notes = []
                if dip < 0.0 or dip > 90.0:
                    notes.append(tr("outside 0..90 deg - clamped"))
                    dip = min(max(dip, 0.0), 90.0)
                if dip > 89.0:                    # cos(90 deg) = 0: the hole would collapse to zero height
                    notes.append(tr("limited to 89 deg"))
                    dip = 89.0
                if dip > 85.0:
                    notes.append(tr("nearly horizontal, the 2D section uses at most 85 deg"))
                if notes:
                    warnings.append(f"Boreholes file, line {n} ({name}): dip/deviation {shown:g} deg - "
                                    + "; ".join(notes))

        # geographic systems are in degrees, projected ones (S-JTSK, ETRS89 / UTM 33N) in metres
        if src.isGeographic():
            lim_x, lim_y = 180.0, 90.0
        elif src_id == CRS_WEB_MERCATOR:
            lim_x = lim_y = WEB_MERCATOR_LIMIT          # the whole world: +-20037508.34 m
        elif crs_key == "sjtsk":
            lim_x = lim_y = SJTSK_LIMIT
        else:
            lim_x, lim_y = MAX_COORD, MAX_COORD
        if is_utm(crs_key):                # easting / northing in metres (a unit or decimal error)
            ex, ny = sx, sy
            ok = (UTM_EASTING[0] <= ex <= UTM_EASTING[1] and UTM_NORTHING[0] <= ny <= UTM_NORTHING[1])
            if not ok:
                warnings.append(f"Boreholes file, line {n} ({name}): UTM coordinates {sx:g}, {sy:g} "
                                f"are outside the range of easting {UTM_EASTING[0]:g}-{UTM_EASTING[1]:g} m "
                                f"and northing {UTM_NORTHING[0]:g}-{UTM_NORTHING[1]:g} m "
                                "(units? shifted decimal point? swapped columns?) - skipped")
                continue
        if abs(sx) > lim_x or abs(sy) > lim_y:
            warnings.append(f"Boreholes file, line {n} ({name}): coordinates {sx:g}, {sy:g} are "
                            "outside the valid range - skipped")
            continue
        if crs_key == "sjtsk":
            if (sx < 0) != (sy < 0) and sx != 0 and sy != 0:
                n_mixed += 1
            qx, qy = sy, sx
            if qx > 0 or qy > 0:
                n_unsigned += 1
            qx, qy = -abs(qx), -abs(qy)       # both are negative everywhere in EPSG:5514
            if abs(sx) < abs(sy):             # in the Czech Republic and Slovakia |X| (930-1350 thousand) > |Y|
                n_swapped += 1
        else:
            qx, qy = sx, sy                   # kept as in the file (converted below if not metric)
        if name in bhs:
            # the layers file refers to a borehole by its name only: with two holes of one name
            # their layers would be poured into one borehole, so only the first one is kept
            warnings.append(f"Boreholes file, line {n}: duplicate borehole '{name}' - skipped, the "
                            f"first one (line {raw_line.get(name, '?')}) is used; give the holes "
                            "different names to keep both")
            continue
        bhs[name] = Borehole(name, qx, qy, z, depth or 0.0, azimuth=az, dip=dip)
        raw_line[name] = n

    by_folded = {k.casefold(): k for k in bhs}
    for n, r in enumerate(r2, start=2):
        try:
            name = clean_name(r[m2["name"]])
            if len(name) > MAX_NAME_LEN:
                name = name[:MAX_NAME_LEN]
                n_cut += 1
            t, b = to_float(r[m2["top"]]), to_float(r[m2["bottom"]])
            lit = clean_name(r[m2["litho"]]) or "(unknown)"
            if len(lit) > MAX_NAME_LEN:
                lit = lit[:MAX_NAME_LEN]
                n_cut += 1
            raw_age = r[m2["strat"]].strip() if 0 <= m2.get("strat", -1) < len(r) else ""
        except IndexError:
            warnings.append(f"Layers file, line {n}: too few columns - skipped")
            continue
        if name not in bhs:
            same = by_folded.get(name.casefold())      # names are compared exactly (also the case)
            hint = (tr(" - the boreholes file has '{0}': the names differ only in the case of the letters, "
                       "make them equal in one of the files").format(same) if same else "")
            warnings.append(f"Layers file, line {n}: borehole '{name}' not in boreholes file{hint}")
            continue
        if t is None or b is None or b <= t:
            warnings.append(f"Layers file, line {n} ({name}): invalid interval - skipped")
            continue
        if t < -1e-6 or b > MAX_DEPTH:          # depths run downwards from the collar: no negative top
            warnings.append(f"Layers file, line {n} ({name}): depth {t:g}-{b:g} m is outside "
                            f"+-{MAX_DEPTH:g} m - skipped")
            continue
        age = parse_strat(raw_age) if raw_age else None
        if raw_age and age is None:
            bad_strat.add(raw_age)
        extra = {h: r[i].strip() for i, h in enumerate(h2)
                 if i < len(r) and not is_blank_header(h)}
        bhs[name].layers.append(Layer(t, b, lit, age, extra))

    for bh in bhs.values():
        bh.layers.sort(key=lambda L: L.top)
        if bh.layers:
            last = max(L.bottom for L in bh.layers)      # layers may overlap: the deepest bottom
            if bh.depth < last:
                if bh.depth:
                    warnings.append(f"{bh.name}: layers go deeper ({last}) than total depth ({bh.depth})")
                bh.depth = last
            running_bottom = bh.layers[0].bottom       # deepest bottom of the layers above
            prev_aged = None           # the last layer above with a known age (gaps and unknown ages
            for L in bh.layers:        # in between do not hide an inversion)
                if L.age:
                    if prev_aged is not None and L.age[1] < prev_aged.age[0]:
                        warnings.append(f"{bh.name}: younger stratigraphy ({age_label(L.age)}) below "
                                        f"older ({age_label(prev_aged.age)}) at {L.top} m - "
                                        "fault or data error?")
                    prev_aged = L
            if bh.layers[0].top > 0.01:
                warnings.append(f"{bh.name}: the first layer starts at {bh.layers[0].top} m, "
                                f"nothing is described from the surface to that depth")
            n_issue = 0
            for b in bh.layers[1:]:
                problem = None
                if b.top < running_bottom - 1e-6:
                    problem = f"{bh.name}: overlapping layers at {b.top} m"
                elif b.top > running_bottom + 1e-6:
                    problem = f"{bh.name}: gap between {running_bottom} and {b.top} m"
                if problem:
                    n_issue += 1
                    if n_issue <= MAX_ISSUES_PER_BOREHOLE:
                        warnings.append(problem)
                running_bottom = max(running_bottom, b.bottom)
            if n_issue > MAX_ISSUES_PER_BOREHOLE:
                warnings.append(f"{bh.name}: {n_issue - MAX_ISSUES_PER_BOREHOLE} more overlaps or gaps "
                                "of layers not listed")
            n_aged = sum(1 for L in bh.layers if L.age)
            if 0 < n_aged < len(bh.layers):
                warnings.append(f"{bh.name}: stratigraphy is missing for {len(bh.layers) - n_aged} of "
                                f"{len(bh.layers)} layers (they are treated as unknown age)")
        else:
            warnings.append(f"{bh.name}: no layers")
    for raw in sorted(bad_strat):
        warnings.append(f"Unknown stratigraphy '{raw}' - layer treated as unknown age")
    if n_cut:
        warnings.append(f"{n_cut} borehole or lithology name(s) longer than {MAX_NAME_LEN} "
                        "characters were cut")
    if n_mixed:
        warnings.append(f"S-JTSK: {n_mixed} borehole(s) have one negative and one positive coordinate; "
                        "both were made negative (the sign is probably a typing mistake)")
    if n_swapped:
        warnings.append(f"S-JTSK: {n_swapped} borehole(s) have |X| smaller than |Y|; in the Czech Republic and "
                        "Slovakia |X| (about 0.93-1.35 million) is always larger than |Y| - the columns X and Y "
                        "are probably swapped")
    if n_unsigned:
        warnings.append(f"S-JTSK: the minus sign was added to the coordinates of {n_unsigned} "
                        "borehole(s) written without it (EPSG:5514 has negative coordinates)")
    work_id = src_id
    if needs_work_crs and bhs:
        work_id = _convert_to_work_crs(bhs, raw_line, src, src_id, warnings)
    if bhs:                    # no valid borehole: the system of the previous data stays
        wcrs = QgsCoordinateReferenceSystem(work_id)
        if not wcrs.isValid() or wcrs.isGeographic():
            raise ValueError(f"The working coordinate system {work_id or '(none)'} is not a metric "
                             "projected system - the distances in metres cannot be computed.")
        _DATA_CRS["source"] = src_id
        _DATA_CRS["work"] = work_id
    if crs_key == "sjtsk":
        # S-JTSK is used in the Czech Republic and Slovakia: a point elsewhere means a wrong
        # system, a missing minus sign or swapped columns (lon 11.5-22.7, lat 47.7-51.2)
        try:
            to_wgs = QgsCoordinateTransform(src, QgsCoordinateReferenceSystem("EPSG:4326"),
                                            QgsProject.instance().transformContext())
            out = 0
            for bh in bhs.values():
                p = to_wgs.transform(QgsPointXY(bh.x, bh.y))
                if not (11.5 <= p.x() <= 22.7 and 47.7 <= p.y() <= 51.2):
                    out += 1
            if out:
                warnings.insert(0, f"{out} borehole(s) lie outside the Czech Republic and Slovakia - "
                                   "check the coordinate system and the columns X / Y (swapped?)")
        except Exception as e:
            # the location check is only advisory; keep the data but record why it was skipped
            log_warning(f"Coordinate plausibility check skipped: {type(e).__name__}: {e}")
    return list(bhs.values()), warnings


# ------------------------------------------------------------------- colours
# The first entry with a matching word decides (specific words before general ones: "organic
# clay" before "clay", "souvkova hlina" before "hlina", "weathered rock" before "rock").
# A key starting with ^ must begin a word.  RGB from the table of the author of the plugin.
_KEYWORDS = [
    (("uhli", "^coal"), "#000000"),
    (("organic", "organick"), "#5c4e3e"),                                # organic clay
    (("weathered", "zvetral"), "#a2988a"),
    (("sandy gravel", "gravelly sand", "piscity sterk", "sterkopis"), "#dab068"),
    (("slepenec", "conglomerate"), "#9a7322"), (("arkoz", "arkos"), "#cbc9a0"),
    (("sinter", "sintr", "travertin", "marlstone"), "#acb59c"),
    (("slin", "marl"), "#b0bca2"),
    (("shale", "lupek", "jilovit"), "#867c76"),                          # clay shale
    (("slate", "bridlic"), "#80888e"),
    (("^till", "morena", "souvkov"), "#a89888"),
    (("rubble", "^sut", "scree"), "#b2a494"),
    (("colluvium", "koluvium", "deluvium", "svahovin"), "#c29e76"),
    (("alluvium", "aluvium", "naplav"), "#d4c292"),
    (("eluvium",), "#bca27c"),
    (("jilovec", "claystone"), "#6b4423"), (("pisk", "sandstone"), "#e6c27a"),
    (("jil", "clay"), "#60574f"),
    (("pisek", "sand"), "#f2d16b"), (("sterk", "stk", "gravel"), "#e0a458"),
    (("hlina", "silt", "loam", "prach"), "#c9a66b"), (("navaz", "^fill"), "#9a9a9a"),
    (("skal", "rock", "granit", "zula", "rula", "gneis"), "#6e7b8b"),
    (("^dirt",), "#362616"),
    (("humus", "orn", "topsoil", "soil"), "#654423"), (("rasel", "^peat"), "#3b3b2b"),
    (("vapen", "limestone"), "#cfd8dc"),
    (("spras", "loess"), "#ecd68e"), (("brekcie", "breccia"), "#bd7c60"),
    (("krida", "kreda", "chalk"), "#eef0e8"), (("sadrovec", "gypsum"), "#e8dee6"),
    (("dolomit", "dolostone"), "#b6c6d0"), (("bazalt", "basalt", "cedic"), "#585e66"),
    (("^tuf",), "#c6b2c0"), (("kremenec", "kvarcit", "quartzite"), "#dac0cc"),
    (("svor", "schist"), "#8e9c98"),
]
_PALETTE = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b",
            "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"]


# A colour in the NAME of a lithology (green clay, cervený jil, seda hlina) is the default
# colour; the words are matched on whole words, English and Czech (without diacritics).
_COLOUR_WORDS = [
    (r"\b(red|cerven\w*)\b", "#c0463c"), (r"\b(green|zelen\w*)\b", "#60a850"),
    (r"\b(yellow|zlut\w*)\b", "#ebd750"), (r"\b(brown|hned\w*)\b", "#8b5a2b"),
    (r"\b(blue|modr\w*)\b", "#5a8cc8"), (r"\b(grey|gray|sed[yaei]\w{0,3}|sedou)\b", "#969696"),
    (r"\b(white|bil[yaeu]\w{0,3})\b", "#f0f0eb"), (r"\b(black|cern[yaeu]\w{0,3})\b", "#1e1e1e"),
    (r"\b(orange|oranz\w*)\b", "#f09632"), (r"\b(pink|ruzov\w*)\b", "#e696aa"),
    (r"\b(purple|violet|fialov\w*)\b", "#966eaa"), (r"\b(beige|bezov\w*)\b", "#e1cda5"),
    (r"\b(olive|olivov\w*)\b", "#8c8c3c"),
]
_DARK_WORDS = r"\b(dark|tmav\w*)\b"
_LIGHT_WORDS = r"\b(light|pale|svetl\w*|bled\w*)\b"


def colour_from_name(name):
    """QColor for a colour word in the lithology name (the first one in the text), a darker /
    lighter shade for dark / light; None when the name has no colour."""
    n = _norm(name)
    best = None
    for rx, c in _COLOUR_WORDS:
        m = re.search(rx, n)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), c)
    if best is None:
        return None
    col = QColor(best[1])
    if re.search(_DARK_WORDS, n):
        col = col.darker(140)
    elif re.search(_LIGHT_WORDS, n):
        col = col.lighter(130)
    return col


def default_colors(lithos):
    out, i = {}, 0
    for lit in lithos:
        named = colour_from_name(lit)
        if named is not None:
            out[lit] = named
            continue
        n = _norm(lit)
        col = None
        for keys, c in _KEYWORDS:
            if any(_patterns.find_key(n, k) >= 0 for k in keys):
                col = c
                break
        if col is None:
            col = _PALETTE[i % len(_PALETTE)]
            i += 1
        out[lit] = QColor(col)
    return out


def lithologies(boreholes):
    seen = []
    for b in boreholes:
        for L in b.layers:
            if L.litho not in seen:
                seen.append(L.litho)
    return seen


# --------------------------------------------------------------- projection
def _extend_polyline(points, ext):
    """Extend the first and last segments of a polyline by `ext` so inclined boreholes
    near the ends of the section line project without endpoint clamping."""
    pts = [QgsPointXY(p) for p in points]
    if len(pts) < 2 or ext <= 0:
        return pts
    dx0, dy0 = pts[1].x() - pts[0].x(), pts[1].y() - pts[0].y()
    ln0 = math.hypot(dx0, dy0)
    if ln0 > 1e-9:
        pts[0] = QgsPointXY(pts[0].x() - ext * dx0 / ln0, pts[0].y() - ext * dy0 / ln0)
    dx1, dy1 = pts[-1].x() - pts[-2].x(), pts[-1].y() - pts[-2].y()
    ln1 = math.hypot(dx1, dy1)
    if ln1 > 1e-9:
        pts[-1] = QgsPointXY(pts[-1].x() + ext * dx1 / ln1, pts[-1].y() + ext * dy1 / ln1)
    return pts


OFF_LINE_TOL = 1.0     # m; default: boreholes farther from the section line are drawn dashed


def drop_close_boreholes(proj, min_gap):
    """Of boreholes closer together than `min_gap` (collar distance, m) only the one nearest
    to the section line is kept."""
    if min_gap <= 0:
        return proj
    kept = []
    for p in sorted(proj, key=lambda q: (q.offset, q.bh.name)):
        if all(math.hypot(p.bh.x - k.bh.x, p.bh.y - k.bh.y) >= min_gap for k in kept):
            kept.append(p)
    kept.sort(key=lambda q: q.dist)
    return kept


MAX_WALL_SLOPE = math.tan(math.radians(85.0))


def signed_offset(points, x, y):
    """Signed distance (+ = left of the direction of the line) of (x, y) from a polyline."""
    cands = []                               # (distance, sign, direction of the segment, end vertex)
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        dx, dy = bx - ax, by - ay
        ln2 = dx * dx + dy * dy
        if ln2 < 1e-18:
            continue
        t = min(max(((x - ax) * dx + (y - ay) * dy) / ln2, 0.0), 1.0)
        dist = math.hypot(x - (ax + t * dx), y - (ay + t * dy))
        cross = dx * (y - ay) - dy * (x - ax)
        ln = math.sqrt(ln2)
        cands.append((dist, 1.0 if cross >= 0 else -1.0, (dx / ln, dy / ln), (ax, ay), (bx, by), t))
    if not cands:
        return 0.0
    best = min(c[0] for c in cands)
    ties = [c for c in cands if c[0] <= best + 1e-9 * max(1.0, best)]
    sign = ties[0][1]
    if len({c[1] for c in ties}) > 1:
        # equally near to the end of one segment and the start of the next (an inner vertex of
        # a broken line) and the two cross products disagree: take the side of the bisector
        for c1, c2 in zip(ties, ties[1:]):
            if c1[4] == c2[3]:
                bx_, by_ = c1[2][0] + c2[2][0], c1[2][1] + c2[2][1]
                vx, vy = c1[4]
                if math.hypot(bx_, by_) > 1e-12:
                    sign = 1.0 if bx_ * (y - vy) - by_ * (x - vx) >= 0 else -1.0
                else:                       # the line turns back by 180 deg: normal of the first segment
                    nx_, ny_ = -c1[2][1], c1[2][0]
                    sign = 1.0 if nx_ * (x - vx) + ny_ * (y - vy) >= 0 else -1.0
                break
    return best * sign


def apply_cross_dip(proj, mode="auto", manual_deg=0.0):
    """Set the cross gradient kx of the strata for the projection into the section plane.
    mode 'off': kx = 0 (orthogonal projection of the real elevations); 'manual': the strata
    rise perpendicular to the section by `manual_deg` degrees (+ = to the left of the line);
    'auto': slope of a plane fitted to the collar elevations (ground surface) across the line.
    Returns kx."""
    kx = 0.0
    if mode == "manual":
        kx = math.tan(math.radians(max(-80.0, min(80.0, manual_deg))))
    elif mode == "auto" and len(proj) >= 3:
        n = len(proj)
        md_, ms_, mz_ = (sum(v) / n for v in zip(*[(p.d_top, p.s_top, p.bh.z) for p in proj]))
        sdd = sds = sss = sdz = ssz = 0.0
        for p in proj:
            a, b, z = p.d_top - md_, p.s_top - ms_, p.bh.z - mz_
            sdd += a * a
            sds += a * b
            sss += b * b
            sdz += a * z
            ssz += b * z
        det = sdd * sss - sds * sds
        if sss / n > 1.0 and det > 1e-6 * sdd * sss:      # boreholes spread across the line
            kx = (sdd * ssz - sds * sdz) / det
            lim = math.tan(math.radians(25.0))
            kx = max(-lim, min(lim, kx))
    for p in proj:
        p.kx = kx
    return kx


def project_boreholes(points, boreholes, max_offset, min_gap=0.0):
    line = QgsGeometry.fromPolylineXY(points)
    if len(points) < 2 or line.length() < 1e-6:
        return []          # degenerate (zero-length) section line
    max_dep = max([b.depth for b in boreholes] or [0.0])
    # the virtual prolongation of the end segments: enough for boreholes that lie beside the
    # ends of the line, but not so long that it could cut another part of a broken line
    ext = max_dep + min(max_offset, line.length() + 1000.0) + 10.0
    ext_pts = _extend_polyline(points, ext)
    ext_line = QgsGeometry.fromPolylineXY(ext_pts)
    has_ext = len(ext_pts) >= 2 and ext_line.length() > line.length()
    out = []
    sp = [(q.x(), q.y()) for q in (ext_pts if has_ext else _extend_polyline(points, 0))]
    for b in boreholes:
        bx, by, _ = b.point_at(b.depth)
        p_top = QgsPointXY(b.x, b.y)
        p_bot = QgsPointXY(bx, by)
        if math.hypot(bx - b.x, by - b.y) > 1e-6:
            trace = QgsGeometry.fromPolylineXY([p_top, p_bot])
        else:
            trace = QgsGeometry.fromPointXY(p_top)
        off = line.distance(trace)
        if off <= max_offset:
            g_top = QgsGeometry.fromPointXY(p_top)
            g_bot = QgsGeometry.fromPointXY(p_bot)
            if has_ext:
                d_top = ext_line.lineLocatePoint(g_top) - ext
                d_bot = ext_line.lineLocatePoint(g_bot) - ext
            else:
                d_top = line.lineLocatePoint(g_top)
                d_bot = line.lineLocatePoint(g_bot)
            d_mid = 0.5 * (d_top + d_bot)

            def trace_path(md, b=b):        # point of the hole at md projected on the broken line
                x, y, _ = b.point_at(md)
                g = QgsGeometry.fromPointXY(QgsPointXY(x, y))
                d = (ext_line.lineLocatePoint(g) - ext) if has_ext else line.lineLocatePoint(g)
                return d, signed_offset(sp, x, y)

            bends = len(points) >= 3 and math.hypot(bx - b.x, by - b.y) > 1e-6
            path_fn = trace_path if bends else None
            out.append(Projected(b, d_mid, off, d_top, d_bot,
                                 signed_offset(sp, b.x, b.y), signed_offset(sp, bx, by), path=path_fn))
    out.sort(key=lambda p: p.dist)
    return drop_close_boreholes(out, min_gap)


def classify_corridor(points, boreholes, max_offset, min_gap=0.0, dash_tol=0.0):
    """What the section line takes from the map (0.30.3): {"used": [bh], "dashed": [bh], "dropped": [bh]} - `used`
    are drawn in the section on the line, `dashed` are used but farther from the line than dash_tol (dashed outline),
    `dropped` are inside the corridor but left out because another borehole is closer than min_gap."""
    every = project_boreholes(points, boreholes, max_offset, 0.0)
    kept = {id(p.bh) for p in drop_close_boreholes(every, min_gap)}
    used, dashed, dropped = [], [], []
    for p in every:
        if id(p.bh) not in kept:
            dropped.append(p.bh)
        elif p.offset > dash_tol:
            dashed.append(p.bh)
        else:
            used.append(p.bh)
    return {"used": used, "dashed": dashed, "dropped": dropped}


def _nice_step(span, target=8):
    raw = max(span, 1e-9) / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def clean_layers(layers):
    """Remove overlaps inside one borehole: only one rock at a time.
    The upper layer wins; the lower one is trimmed (or dropped)."""
    out, run = [], None
    for L in sorted(layers, key=lambda lay: (lay.top, lay.bottom)):
        top = L.top if run is None else max(L.top, run)
        if L.bottom - top > 1e-9:
            out.append(Layer(top, L.bottom, L.litho, L.age, L.extra, L.desc, L.strat_text))
            run = L.bottom if run is None else max(run, L.bottom)
    return out


def merge_same_lithology(layers, tol=1e-6):
    """Merge directly neighbouring layers with the same lithology (and age and stratigraphy text).

    Different descriptions of the merged layers are joined with '; '."""
    out = []
    for L in layers:
        if (out and out[-1].litho == L.litho and out[-1].age == L.age
                and out[-1].strat_text == L.strat_text and abs(L.top - out[-1].bottom) <= tol):
            p = out[-1]
            desc = p.desc
            if L.desc and L.desc != p.desc:
                desc = L.desc if not p.desc else f"{p.desc}; {L.desc}"
            out[-1] = Layer(p.top, L.bottom, L.litho, L.age, p.extra, desc, p.strat_text)
        else:
            out.append(Layer(L.top, L.bottom, L.litho, L.age, L.extra, L.desc, L.strat_text))
    return out


def _forced_pairs(pairs):
    """Order-consistent subset of manually forced pairs (crossing ones are dropped)."""
    keep = []
    for i, j in sorted(pairs):
        if all((a - i) * (b - j) >= 0 for a, b in keep):
            keep.append((i, j))
        else:
            log_warning(f"Manual correlation ({i}, {j}) crosses another manual link - ignored")
    return set(keep)


def _climb(p, z0):
    """Elevation lost per metre along the hole (a number), or - for a hole whose trace bends with the section
    line, where z_at(md) is not linear - the function md -> elevation itself."""
    if getattr(p, "path", None) is not None:
        return p.z_at
    return z0 - p.z_at(1.0)


def align_layers(LA, LB, zA, zB, edit=None, ca=1.0, cb=1.0):
    """Order-preserving, non-crossing correlation of two layer sequences.

    Returns a set of (i, j) pairs (indices into LA / LB).  One layer may be
    paired with several layers of the other borehole (splitting / merging).

    edit (edits.PairEdit) = the geologist's corrections: forced pairs are always kept (their
    layers are left out of the automatic matching, which works around them), forbidden pairs
    are never made."""
    n, m = len(LA), len(LB)
    forced, forbid = set(), set()
    if edit is not None and (edit.forced or edit.forbidden):
        ia = {id(L): i for i, L in enumerate(LA)}
        ib = {id(L): j for j, L in enumerate(LB)}
        forced = _forced_pairs({(ia[a], ib[b]) for a, b in edit.forced if a in ia and b in ib})
        forbid = {(ia[a], ib[b]) for a, b in edit.forbidden if a in ia and b in ib} - forced
    fA, fB = {i for i, _ in forced}, {j for _, j in forced}

    def mid(L):
        return (L.top + L.bottom) / 2.0

    def same(i, j):
        if forced or forbid:
            if (i, j) in forbid or i in fA or j in fB:
                return False
            if not all((a - i) * (b - j) >= 0 for a, b in forced):
                return False
        return LA[i].litho == LB[j].litho and ages_compatible(LA[i].age, LB[j].age)

    def dz(i, j):
        # elevation of the layer middles: ca / cb = metres of elevation per metre along the hole
        # (1 for a vertical one), so an inclined hole is compared by elevation, not by length
        # (0.31.16) a number = elevation lost per metre; for a hole on a broken line a function md -> elevation,
        # because z_at(md) is not linear there
        za = ca(mid(LA[i])) if callable(ca) else zA - ca * mid(LA[i])
        zb = cb(mid(LB[j])) if callable(cb) else zB - cb * mid(LB[j])
        return abs(za - zb)

    def w(i, j):
        return 1.0 + 0.4 / (1.0 + dz(i, j))

    f = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best = max(f[i - 1][j], f[i][j - 1])
            if same(i - 1, j - 1):
                best = max(best, f[i - 1][j - 1] + w(i - 1, j - 1))
            f[i][j] = best
    pairs, i, j = set(forced), n, m
    while i > 0 and j > 0:
        if (same(i - 1, j - 1)
                and abs(f[i][j] - (f[i - 1][j - 1] + w(i - 1, j - 1))) < 1e-12):
            pairs.add((i - 1, j - 1))
            i -= 1
            j -= 1
        elif abs(f[i][j] - f[i - 1][j]) < 1e-12:
            i -= 1
        else:
            j -= 1

    def consistent(i, j):
        return all((a - i) * (b - j) >= 0 for a, b in pairs)

    # extension: split (one A layer -> several B layers) and merge (the opposite); every pass
    # looks at n*m candidates and there may be many passes, so a huge pair of columns (thousands
    # of layers) is left with the matching found above
    if n * m > 250000:
        log_warning(f"Correlation: {n} x {m} layers - splitting / merging of layers skipped")
        return pairs
    while True:
        mA, mB = {a for a, _ in pairs}, {b for _, b in pairs}
        cands = []
        for j in range(m):
            for i in range(n):
                if ((j not in mB) or (i not in mA)) and (i, j) not in pairs \
                        and same(i, j) and consistent(i, j):
                    cands.append((dz(i, j), i, j))
        if not cands:
            break
        _, i, j = min(cands)
        pairs.add((i, j))
    return pairs


def _run_age(run):
    """Thickness-weighted mean age index of a list of layers (None = unknown)."""
    tot = sum(lay.bottom - lay.top for lay in run)
    known = sum(lay.bottom - lay.top for lay in run if lay.age is not None)
    if tot <= 0 or known < 0.5 * tot:
        return None
    return sum((lay.bottom - lay.top) * (lay.age[0] + lay.age[1]) / 2.0
               for lay in run if lay.age is not None) / known


def _older(X, Z, margin=1.5):
    """True when the layers X are clearly older than the layers Z."""
    ax, az = _run_age(X), _run_age(Z)
    return ax is not None and az is not None and ax - az >= margin


def _run_range(run):
    if not run or any(lay.age is None for lay in run):
        return None
    return (min(lay.age[0] for lay in run), max(lay.age[1] for lay in run))


def _thickness(run):
    return sum(lay.bottom - lay.top for lay in run)


def blend_slopes(s1, s2):
    """Slope at a borehole from the dips on both sides (no overshoot)."""
    if s1 is None:
        return 0.0 if s2 is None else s2
    if s2 is None:
        return s1
    if s1 * s2 <= 0:
        return 0.0
    return 2.0 * s1 * s2 / (s1 + s2)


def _band(top, bot, xl):
    """Polygons of the region between curves top(x) and bot(x) where bot > top;
    the ends are located by interpolation so layers taper out cleanly."""
    ds = [bot(x) - top(x) for x in xl]
    out, i, n = [], 0, len(xl)
    while i < n:
        if ds[i] <= 1e-6:
            i += 1
            continue
        j = i
        while j + 1 < n and ds[j + 1] > 1e-6:
            j += 1
        seg = list(xl[i:j + 1])
        if i > 0:
            d0, d1 = ds[i - 1], ds[i]
            seg.insert(0, xl[i - 1] + (xl[i] - xl[i - 1]) * (-d0) / (d1 - d0))
        if j < n - 1:
            d0, d1 = ds[j], ds[j + 1]
            seg.append(xl[j] + (xl[j + 1] - xl[j]) * d0 / (d0 - d1))
        out.append([(x, top(x)) for x in seg] + [(x, bot(x)) for x in reversed(seg)])
        i = j + 1
    return out


def _clip_halfplane(pts, f, keep_negative=True):
    """Sutherland-Hodgman clip of a polygon by the line f(point) = 0."""
    sgn = 1.0 if keep_negative else -1.0
    out = []
    n = len(pts)
    for k in range(n):
        p, q = pts[k], pts[(k + 1) % n]
        fp, fq = sgn * f(p), sgn * f(q)
        if fp <= 0:
            out.append(p)
        if (fp < 0 < fq) or (fq < 0 < fp):
            t = fp / (fp - fq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    return out


def fence_polygons(LA, LB, zA, zB, xa, xb, YA, YB, curvature=0.6, roundness=0.6,
                   dips=None, transitions=True, bedrock=None, cover=False, edit=None,
                   pairs_out=None, ca=1.0, cb=1.0):
    """Polygons between two neighbouring borehole columns.

    YA(depth) / YB(depth) -> scene y.  dips = (secant, slope_at_A, slope_at_B)
    in scene dy/dx; boundaries follow the dip of the neighbouring boreholes.
    curvature 0..1 (0 = straight lines), roundness 0..1 (pinch-out ends).
    bedrock = minimal slope (scene dy/dx) of an older surface that is not
    reached by the younger borehole, or None.

    Situations between the columns:
      * matched layers (same lithology and compatible age): smooth contacts,
        splitting / merging of layers possible,
      * older and younger rocks (known stratigraphy): the younger layers lap
        onto the older surface, older layers continue with their dip and are
        cut by that surface,
      * unmatched layers on both sides with similar total thickness: lateral
        change of lithology, drawn as a jagged boundary,
      * otherwise: layers taper out; thin layers end close to their own
        borehole, thick layers reach further.
    Everything is constructed inside the space left by the neighbours, so the
    polygons do not overlap.

    edit (edits.PairEdit): correlation corrected by hand, layers whose lens is suppressed.
    pairs_out: a list that receives (id(layer A), id(layer B)) of the pairs used.
    The polygons are (points, litho, age) or (points, litho, age, meta) - meta says what the
    polygon is (("pair", id A, id B), ("lens", id), ...) for the editing tools."""
    if not LA or not LB or abs(xb - xa) <= 1e-9:      # no columns, or both at the same place (no division by 0)
        return []
    pairs = sorted(align_layers(LA, LB, zA, zB, edit, ca, cb))
    if pairs_out is not None:
        pairs_out.extend((id(LA[i]), id(LB[j])) for i, j in pairs)
    short = edit.short if edit is not None else frozenset()
    span = xb - xa
    xm = (xa + xb) / 2.0
    kc = min(max(curvature, 0.0), 1.0)
    P = 1.0 - 0.5 * min(max(roundness, 0.0), 1.0)
    GAMMA = 0.5
    sec, mA, mB = dips if dips else (0.0, 0.0, 0.0)
    mAe, mBe = sec + kc * (mA - sec), sec + kc * (mB - sec)
    D = sec * span

    def tau(x):
        t = (x - xa) / span
        return (1 - kc) * t + kc * t * t * (3 - 2 * t)

    def base(x):
        t = (x - xa) / span
        return ((3 * t * t - 2 * t ** 3) * D
                + ((t ** 3 - 2 * t * t + t) * mAe + (t ** 3 - t * t) * mBe) * span)

    def S(yl, yr):
        return lambda x: base(x) + (1 - tau(x)) * yl + tau(x) * (yr - D)

    def adjust(f, yl, yr):
        return lambda x: (f(x) + (yl - f(xa)) * (1 - tau(x)) + (yr - f(xb)) * tau(x))

    def wf(w):
        w = min(max(w, 0.0), 1.0)
        return (1.0 - (1.0 - w) ** 2) ** P

    N = 14
    taus = [(k / N) ** 2 for k in range(N + 1)]
    xs_left = [xm - (xm - xa) * t for t in reversed(taus)]     # xa .. xm
    xs_right = [xm + (xb - xm) * t for t in taus]               # xm .. xb
    xs = sorted(set(round(x, 6) for x in
                    xs_left + xs_right + [xa + span * k / 40.0 for k in range(41)]))
    xd = sorted(set(xs + [round(xa + span * k / 120.0, 6) for k in range(121)]))

    def split(own, other, idx_own, idx_other):
        res = {}
        for i in {p[idx_own] for p in pairs}:
            parts = [p for p in pairs if p[idx_own] == i]
            ts = [other[p[idx_other]].bottom - other[p[idx_other]].top for p in parts]
            if sum(ts) <= 1e-12:               # zero-thickness layers: share equally
                ts = [1.0] * len(parts)
            tot = sum(ts)
            cum = 0.0
            for p, t in zip(parts, ts):
                th = own[i].bottom - own[i].top
                res[p] = (own[i].top + th * cum / tot, own[i].top + th * (cum + t) / tot)
                cum += t
        return res

    left = split(LA, LB, 0, 1)
    right = split(LB, LA, 1, 0)
    nP, n, m = len(pairs), len(LA), len(LB)

    def fan(G, L, d0, d1, xsw, cf):
        res, run = [], d1 - d0
        if not G or run <= 1e-9:
            return res
        for i in G:
            f0 = min(max((L[i].top - d0) / run, 0.0), 1.0)
            f1 = min(max((L[i].bottom - d0) / run, 0.0), 1.0)
            pts = ([(x, cf(x, f0)) for x in xsw] + [(x, cf(x, f1)) for x in reversed(xsw)])
            res.append((pts, L[i].litho, L[i].age, ("fan", id(L[i]))))
        return res

    def trough_end(Ubase, xO, xY):
        """Older strata end where the base of the younger stratum is deepest
        ('most concave'), but not before 30 % and not after 90 % of the span."""
        best_x, best_y = xO, Ubase(xO)
        for x in xd:
            y = Ubase(x)
            if y > best_y:
                best_x, best_y = x, y
        D = min(max(abs(best_x - xO), 0.3 * span), 0.9 * span)
        return xO + math.copysign(D, xY - xO)

    def make_taper(xO, xend):
        De = abs(xend - xO)
        d0 = 0.4 * De

        def w(x):
            d = abs(x - xO)
            if d <= d0:
                return 1.0
            if d >= De:
                return 0.0
            return wf((De - d) / (De - d0))
        return w

    def end_samples(xO, xend):
        """Sample positions between the borehole and the end, dense near the end."""
        De = xend - xO
        pts = [xO + De * k / 40.0 for k in range(41)]
        pts += [xend - De * (k / 16.0) ** 2 for k in range(17)]
        return sorted(set(round(x, 6) for x in pts))

    def run_info(G, L, dd, Ysrc, side, dmax):
        """Segments of a run (layers and unlogged gaps) with their tip positions:
        the thinner the layer, the closer to its own borehole it ends."""
        segs, cur = [], dd[0]
        for i in G:
            lay = L[i]
            if lay.top > cur + 1e-9:
                segs.append([Ysrc(lay.top) - Ysrc(cur), None, None, None])
            segs.append([Ysrc(lay.bottom) - Ysrc(lay.top), lay.litho, lay.age, id(lay)])
            cur = lay.bottom
        if dd[1] > cur + 1e-9:
            segs.append([Ysrc(dd[1]) - Ysrc(cur), None, None, None])
        dist = []
        for h, lit, _age, lid in segs:
            if lit is None:
                dist.append(None)
            elif lid in short:          # lens suppressed by the geologist: a short stub only
                dist.append(span * 0.03)
            else:
                dist.append(span * (0.08 + (dmax - 0.08)
                                    * (1.0 - math.exp(-max(h, 0.0) / (0.25 * span)))))
        denv = max([d for d in dist if d is not None] or [dmax * span])
        tips = []
        for d in dist:
            d = denv if d is None else d
            tips.append(xa + d if side == "A" else xb - d)
        return {"segs": segs, "tips": tips, "denv": denv, "side": side}

    def taper_polys(info, ctop, cbot):
        side, segs, tips = info["side"], info["segs"], info["tips"]
        hs = [sg[0] for sg in segs]
        toth = sum(hs) or 1.0

        def omega(i, x):
            xt = tips[i]
            if side == "A":
                if xt - xa <= 1e-12:                 # zero-length wedge: no division by zero
                    return 0.0
                return hs[i] * wf((xt - x) / (xt - xa)) if x <= xt else 0.0
            if xb - xt <= 1e-12:
                return 0.0
            return hs[i] * wf((x - xt) / (xb - xt)) if x >= xt else 0.0

        def frac(j, x):
            om = [omega(i, x) for i in range(len(segs))]
            tot = sum(om)
            if tot < 1e-9:
                return sum(hs[:j]) / toth
            return sum(om[:j]) / tot

        res = []
        for s, (h, lit, age, lid) in enumerate(segs):
            if lit is None or h <= 1e-9:
                continue
            xt = tips[s]
            if side == "A":
                xsw = [xt - (xt - xa) * (k / 16.0) ** 2 for k in range(16, -1, -1)]
            else:
                xsw = [xt + (xb - xt) * (k / 16.0) ** 2 for k in range(0, 17)]
            up = [(x, ctop(x) + (cbot(x) - ctop(x)) * frac(s, x)) for x in xsw]
            lo = [(x, ctop(x) + (cbot(x) - ctop(x)) * frac(s + 1, x)) for x in reversed(xsw)]
            res.append((up + lo, lit, age, ("lens", lid)))
        return res

    gaps = []
    for c in range(nP + 1):
        a0 = pairs[c - 1][0] + 1 if c > 0 else 0
        a1 = pairs[c][0] if c < nP else n
        b0 = pairs[c - 1][1] + 1 if c > 0 else 0
        b1 = pairs[c][1] if c < nP else m
        Ag, Bg = list(range(a0, a1)), list(range(b0, b1))
        above = pairs[c - 1] if c > 0 else None
        below = pairs[c] if c < nP else None

        def edge(G, L, iv, above=above, below=below):
            top = (iv[above][1] if above else (L[G[0]].top if G else iv[below][0]))
            bot = (iv[below][0] if below else (L[G[-1]].bottom if G else iv[above][1]))
            return top, bot

        dA = edge(Ag, LA, left)
        dB = edge(Bg, LB, right)
        T = S(YA(dA[0]), YB(dB[0]))
        Bt = S(YA(dA[1]), YB(dB[1]))
        runA = [LA[i] for i in Ag]
        runB = [LB[j] for j in Bg]

        mode, young = "lens", None
        if cover:               # Quaternary cover: continuous, fills its space completely
            if Ag and Bg:
                mode = "trans"
            elif Ag or Bg:
                mode = "fill"
        elif Ag and Bg:
            if _older(runA, runB):
                mode, young = "stack", "B"
            elif _older(runB, runA):
                mode, young = "stack", "A"
            elif transitions and 0.4 <= (min(_thickness(runA), _thickness(runB))
                                         / max(_thickness(runA), _thickness(runB), 1e-9)) \
                    and ages_compatible(_run_range(runA), _run_range(runB)):
                mode = "trans"
        elif Ag and c == nP and _older(runA, LB):
            mode = "ext"
        elif Bg and c == nP and _older(runB, LA):
            mode = "ext"
        if short and not cover and (any(id(LA[i]) in short for i in Ag)
                                    or any(id(LB[j]) in short for j in Bg)):
            mode, young = "lens", None      # the geologist suppressed the lens of a layer

        polys = []
        if mode == "lens":
            dmax = 0.5 if (Ag and Bg) else 0.7
            iA = run_info(Ag, LA, dA, YA, "A", dmax) if Ag else None
            iB = run_info(Bg, LB, dB, YB, "B", dmax) if Bg else None
            xtA = xa + iA["denv"] if iA else None
            xtB = xb - iB["denv"] if iB else None

            def wx(x, xtA=xtA, xtB=xtB):
                if xtA is not None and x <= xtA:
                    return wf((xtA - x) / (xtA - xa))
                if xtB is not None and x >= xtB:
                    return wf((x - xtB) / (xb - xtB))
                return 0.0

            if c == nP and (bool(Ag) != bool(Bg)):
                # layers below the bottom of the neighbouring borehole: they cannot be
                # correlated and end "in the ground" - horizontal, with rounded ends
                yb0 = YA(dA[1]) if Ag else YB(dB[1])
                ctop = T

                def cbot(x, T=T, wx=wx, yb0=yb0):
                    return T(x) + max(yb0 - T(x), 0.0) * wx(x)
            else:
                def ctop(x, T=T, Bt=Bt, wx=wx):
                    return T(x) + (Bt(x) - T(x)) * GAMMA * (1.0 - wx(x))

                def cbot(x, T=T, Bt=Bt, wx=wx):
                    return T(x) + (Bt(x) - T(x)) * (GAMMA + (1.0 - GAMMA) * wx(x))

            for info in (iA, iB):
                if info:
                    polys += taper_polys(info, ctop, cbot)

        elif mode == "fill":    # one-sided layers of the cover fill the whole gap
            ctop, cbot = T, Bt

            def cf(x, f, T=T, Bt=Bt):
                return T(x) + (Bt(x) - T(x)) * f
            polys = fan(Ag, LA, dA[0], dA[1], xs, cf) + fan(Bg, LB, dB[0], dB[1], xs, cf)

        elif mode == "ext":     # older strata not found in the shallower borehole: they end
            xO, xY = (xa, xb) if Ag else (xb, xa)
            xend = trough_end(T, xO, xY)
            wO = make_taper(xO, xend)
            ctop = T

            def cbot(x, T=T, Bt=Bt, wO=wO):
                return T(x) + (Bt(x) - T(x)) * wO(x)

            def cf(x, f, T=T, Bt=Bt, wO=wO):
                return T(x) + (Bt(x) - T(x)) * f * wO(x)
            xe = end_samples(xO, xend)
            polys = (fan(Ag, LA, dA[0], dA[1], xe, cf) + fan(Bg, LB, dB[0], dB[1], xe, cf))

        elif mode == "trans":   # lateral change of lithology, jagged boundary
            ctop, cbot = T, Bt
            amp = min(0.05 * span, 10.0)
            # the sampled grid xs has a step of span / 40; the ends of the jagged band are added so
            # that the boundary follows the top / bottom curves right up to the zigzag
            xl = [x for x in xs if x < xm - amp - 1e-9] + [xm - amp]
            xr = [xm + amp] + [x for x in xs if x > xm + amp + 1e-9]

            def cq(x, f, T=T, Bt=Bt):
                return T(x) + (Bt(x) - T(x)) * f
            nT = max(3, int(abs(Bt(xm) - T(xm)) / 16.0))
            verts = ([(0.0, 0.0)] + [(k / (2.0 * nT), 1.0 if k % 2 else -1.0)
                                     for k in range(1, 2 * nT)] + [(1.0, 0.0)])

            def zz(u0, u1, cq=cq, verts=verts, amp=amp):
                def pt(u):
                    s = 0.0
                    for (ua, sa), (ub, sb) in zip(verts, verts[1:]):
                        if ua <= u <= ub:
                            s = sa + (sb - sa) * ((u - ua) / (ub - ua)) if ub - ua > 1e-12 else sa
                            break
                    x = xm + amp * s
                    return (x, cq(x, u))
                pts = [pt(u0)]
                pts += [pt(ua) for ua, _ in verts if u0 < ua < u1]
                pts.append(pt(u1))
                return pts

            def frac(L, i, d0, d1):
                run = d1 - d0
                return (min(max((L[i].top - d0) / run, 0.0), 1.0),
                        min(max((L[i].bottom - d0) / run, 0.0), 1.0))

            if dA[1] - dA[0] > 1e-9 and dB[1] - dB[0] > 1e-9:
                for i in Ag:
                    f0, f1 = frac(LA, i, *dA)
                    pts = ([(x, cq(x, f0)) for x in xl] + zz(f0, f1)
                           + [(x, cq(x, f1)) for x in reversed(xl)])
                    polys.append((pts, LA[i].litho, LA[i].age, ("trans", id(LA[i]))))
                for j in Bg:
                    g0, g1 = frac(LB, j, *dB)
                    zp = zz(g0, g1)
                    pts = ([zp[0]] + [(x, cq(x, g0)) for x in xr]
                           + [(x, cq(x, g1)) for x in reversed(xr)] + list(reversed(zp)))
                    polys.append((pts, LB[j].litho, LB[j].age, ("trans", id(LB[j]))))

        else:                   # "stack": younger layers lap onto the older surface
            ctop, cbot = T, Bt
            if young == "B":
                xY, xO, YY, YO, GY, LY, GO, LO = xb, xa, YB, YA, Bg, LB, Ag, LA

                def Uw(x):
                    return tau(x)
            else:
                xY, xO, YY, YO, GY, LY, GO, LO = xa, xb, YA, YB, Ag, LA, Bg, LB

                def Uw(x):
                    return 1.0 - tau(x)
            if c == nP and bedrock is not None:
                # nothing below: the older surface may run deeper than the drilled depth
                yO0 = T(xO)
                sU = max(bedrock, (Bt(xY) - yO0) / span, 0.0)

                def U(x, T=T, yO0=yO0, sU=sU, xO=xO):
                    return max(yO0 + sU * abs(x - xO), T(x))
            else:
                def U(x, T=T, Bt=Bt, Uw=Uw):
                    return T(x) + (Bt(x) - T(x)) * Uw(x)
            term = not (c == nP and bedrock is not None)
            if term:
                # older strata end at the deepest point of the younger base
                xend = trough_end(U, xO, xY)
                wO = make_taper(xO, xend)

                def cbot(x, U=U, Bt=Bt, wO=wO):
                    return U(x) + (Bt(x) - U(x)) * wO(x)
                xdo = sorted(set(xd + end_samples(xO, xend)))
            else:
                def wO(x):
                    return 1.0
                xdo = xd
            for k, idx in enumerate(GY):
                L = LY[idx]

                def ct(x, y=YY(L.top)):
                    return y + base(x) - base(xY)

                def cb(x, y=YY(L.bottom)):
                    return y + base(x) - base(xY)
                top = (lambda x, T=T: T(x)) if k == 0 else (lambda x, ct=ct, T=T: max(ct(x), T(x)))
                bot = U if k == len(GY) - 1 else (lambda x, cb=cb, U=U: min(cb(x), U(x)))
                polys += [(p, L.litho, L.age, ("stack", id(L))) for p in _band(top, bot, xd)]
            for k, idx in enumerate(GO):
                L = LO[idx]

                def ct(x, y=YO(L.top)):
                    return y + base(x) - base(xO)

                def cb(x, y=YO(L.bottom)):
                    return y + base(x) - base(xO)
                top = U if k == 0 else (lambda x, ct=ct, U=U, wO=wO:
                                        U(x) + (max(ct(x), U(x)) - U(x)) * wO(x))
                bot = ((lambda x, U=U, Bt=Bt, wO=wO: U(x) + (Bt(x) - U(x)) * wO(x))
                       if k == len(GO) - 1 else
                       (lambda x, cb=cb, U=U, Bt=Bt, wO=wO:
                        U(x) + (min(cb(x), Bt(x)) - U(x)) * wO(x)))
                polys += [(p, L.litho, L.age, ("stack", id(L))) for p in _band(top, bot, xdo)]

        gaps.append({"ctop": ctop, "cbot": cbot, "polys": polys, "has": bool(Ag or Bg)})

    out_main, out_wedge = [], []
    for c, p in enumerate(pairs):
        (lt, lb), (rt, rb) = left[p], right[p]
        top = (adjust(gaps[c]["cbot"], YA(lt), YB(rt)) if gaps[c]["has"]
               else S(YA(lt), YB(rt)))
        bot = (adjust(gaps[c + 1]["ctop"], YA(lb), YB(rb)) if gaps[c + 1]["has"]
               else S(YA(lb), YB(rb)))
        pts = [(x, top(x)) for x in xs] + [(x, bot(x)) for x in reversed(xs)]
        out_main.append((pts, LA[p[0]].litho, LA[p[0]].age or LB[p[1]].age,
                         ("pair", id(LA[p[0]]), id(LB[p[1]]))))
    for g in gaps:
        out_wedge += g["polys"]
    return _no_overlap(out_main + out_wedge)


def quat_run(layers):
    """Number of leading layers of Quaternary age (not affected by tectonics)."""
    n = 0
    for lay in layers:
        if lay.age == (0, 0):
            n += 1
        else:
            break
    return n


def _contact_curve(xa, xb, yl, yr, dips, curvature):
    """The same smooth contact curve that fence_polygons uses between two columns."""
    span = xb - xa
    kc = min(max(curvature, 0.0), 1.0)
    sec, mA, mB = dips if dips else (0.0, 0.0, 0.0)
    mAe, mBe = sec + kc * (mA - sec), sec + kc * (mB - sec)
    D = sec * span

    def f(x):
        t = (x - xa) / span
        tau = (1 - kc) * t + kc * t * t * (3 - 2 * t)
        base = ((3 * t * t - 2 * t ** 3) * D
                + ((t ** 3 - 2 * t * t + t) * mAe + (t ** 3 - t * t) * mBe) * span)
        return base + (1 - tau) * yl + tau * (yr - D)
    return f


def fault_polygons(LA, LB, xa, xb, YA, YB, pos, dip_deg, direction, mA, mB, aspect,
                   G=None):
    """Two separate blocks divided by a fault.  Layers of each borehole continue
    with the dip of their own block and are cut by the fault plane.
    pos 0..1 = fault position between the columns at the surface, direction
    +1/-1 = fault plane dips to the right/left (0 = vertical).
    Returns (polygons, ((x1, y1), (x2, y2)) fault line)."""
    if not LA and not LB:
        return [], None                 # nothing below the cover: no fault line to draw
    span = xb - xa
    if span <= 1e-6:
        return [], None                 # the two columns are at the same place
    if G is None:
        def G(x):
            return YA(0.0) + (YB(0.0) - YA(0.0)) * (x - xa) / span
    y_bot = max(YA(max([lay.bottom for lay in LA] or [0.0])), YB(max([lay.bottom for lay in LB] or [0.0])))
    x_ft = xa + min(max(pos, 0.05), 0.95) * span
    # the fault plane starts exactly at the ground surface at the requested position: a
    # different reference height (the higher collar) would shift it along the slope
    y_ref = G(x_ft)
    sf = 0.0
    if direction and dip_deg < 89.5:
        sf = direction / (max(aspect, 1e-6) * math.tan(math.radians(max(dip_deg, 20.0))))
    hy = max(y_bot - y_ref, 1e-6)
    allowed = min(x_ft - xa, xb - x_ft) - 2.0
    if allowed > 0 and abs(sf) * hy > allowed:
        sf = math.copysign(allowed / hy, sf)

    def xf(y):
        return x_ft + sf * (y - y_ref)

    def fval(p):
        return p[0] - xf(p[1])
    xd = sorted(set(round(xa + span * k / 120.0, 6) for k in range(121)))
    out = []
    for LL, Y_, x0, mm, keep_left in ((LA, YA, xa, mA, True), (LB, YB, xb, mB, False)):
        for k, lay in enumerate(LL):
            def ct(x, y=Y_(lay.top), x0=x0, mm=mm):
                return y + mm * (x - x0)

            def cb(x, y=Y_(lay.bottom), x0=x0, mm=mm):
                return y + mm * (x - x0)
            top = G if k == 0 else (lambda x, ct=ct: max(ct(x), G(x)))
            for poly in _band(top, cb, xd):
                clipped = _clip_halfplane(poly, fval, keep_negative=keep_left)
                if len(clipped) >= 3:
                    out.append((clipped, lay.litho, lay.age))
    y_top = G(x_ft)
    return _no_overlap(out), ((xf(y_top), y_top), (xf(y_bot), y_bot))


def _ring_area(r):
    return sum(r[k][0] * r[(k + 1) % len(r)][1] - r[(k + 1) % len(r)][0] * r[k][1]
               for k in range(len(r))) / 2.0


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _segments_conflict(p, q, a, b, eps):
    """True when the open segment p-q is crossed or touched by the segment a-b anywhere but at
    the common end points (a bridge may start and end on a vertex, nowhere else)."""
    if a == p or a == q or b == p or b == q:
        # the segments share an end point: only a collinear overlap is a conflict
        if abs(_cross(p, q, a)) <= eps and abs(_cross(p, q, b)) <= eps:
            dx, dy = q[0] - p[0], q[1] - p[1]
            n2 = dx * dx + dy * dy
            if n2 <= 0.0:
                return False
            ta = ((a[0] - p[0]) * dx + (a[1] - p[1]) * dy) / n2
            tb = ((b[0] - p[0]) * dx + (b[1] - p[1]) * dy) / n2
            return max(min(ta, tb), 0.0) < min(max(ta, tb), 1.0) - 1e-12
        return False
    m = 1e-6                                            # quick reject: the boxes do not meet
    if (max(p[0], q[0]) < min(a[0], b[0]) - m or min(p[0], q[0]) > max(a[0], b[0]) + m
            or max(p[1], q[1]) < min(a[1], b[1]) - m or min(p[1], q[1]) > max(a[1], b[1]) + m):
        return False
    d1, d2 = _cross(p, q, a), _cross(p, q, b)
    d3, d4 = _cross(a, b, p), _cross(a, b, q)
    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and \
            ((d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)):
        return True                                    # proper crossing

    def on_seg(u, v, w):                               # w lies on the segment u-v
        return (abs(_cross(u, v, w)) <= eps
                and min(u[0], v[0]) - 1e-9 <= w[0] <= max(u[0], v[0]) + 1e-9
                and min(u[1], v[1]) - 1e-9 <= w[1] <= max(u[1], v[1]) + 1e-9)
    return on_seg(p, q, a) or on_seg(p, q, b) or on_seg(a, b, p) or on_seg(a, b, q)


def _ring_edges(ring):
    n = len(ring)
    return [(ring[k], ring[(k + 1) % n]) for k in range(n)]


def _bridge_pairs(outer, hole):
    """The heap of the candidate bridges (squared length, index in outer, index in hole): the nearest pair first."""
    pairs = [((outer[a][0] - hole[b][0]) ** 2 + (outer[a][1] - hole[b][1]) ** 2, a, b)
             for a in range(len(outer)) for b in range(len(hole))]
    heapq.heapify(pairs)
    return pairs


def _bridge_holes(rings):
    """One closed outline of a polygon with holes: every hole is joined to the outer ring by
    a zero-width bridge between two vertices (the hole stays open when filled).

    The bridge is the shortest connection that is VISIBLE: it must not cross or touch any edge
    of the outline (including the bridges already made), of the hole itself or of the holes still
    to be joined, and it must run inside the original polygon (its midpoint is in the polygon, not
    in a hole and not outside).  When no such connection exists (invalid input) the nearest pair
    is used as the last resort and the problem is reported."""
    outer = list(rings[0])
    if len(outer) > 1 and outer[0] == outer[-1]:
        outer.pop()
    sign = _ring_area(outer) >= 0
    holes = []
    for hole in rings[1:]:
        hole = list(hole)
        if len(hole) > 1 and hole[0] == hole[-1]:
            hole.pop()
        if len(hole) < 3:
            continue
        if (_ring_area(hole) >= 0) == sign:            # the hole runs the other way round
            hole.reverse()
        holes.append(hole)
    orig = [list(rings[0])] + [list(h) for h in holes]    # even-odd test of the bridge midpoint
    xs = [pt[0] for pt in outer]
    ys = [pt[1] for pt in outer]
    scale = max(max(xs) - min(xs), max(ys) - min(ys), 1e-9)
    eps = 1e-12 * scale * scale                        # tolerance of the orientation tests

    def inside_polygon(pt):
        return sum(1 for r in orig if len(r) >= 3 and point_in_polygon(pt, r)) % 2 == 1

    # 0.32.6: a hole that is practically a line or a point (a sliver left by a difference of the polygons) has no area
    # to show and no bridge can be tested on it: it is left out (the fill would not show it anyway)
    holes = [h for h in holes if abs(_ring_area(h)) > 1e-9 * scale * scale]
    todo = list(holes)
    stalled = 0
    while todo:
        hole = todo[0]
        others = [e for h in todo[1:] for e in _ring_edges(h)]
        own = _ring_edges(hole)
        edges = _ring_edges(outer)
        # the candidate pairs as a heap: the nearest pair first (the same order as a full sort), but only as
        # many pairs are taken out as are needed until a visible one is found
        pairs = _bridge_pairs(outer, hole)
        nearest_pair = pairs[0]
        best = None
        while pairs:
            _d, i, j = heapq.heappop(pairs)
            p, q = outer[i], hole[j]
            mid = ((p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0)
            if not inside_polygon(mid):
                continue
            if any(_segments_conflict(p, q, u, v, eps) for u, v in edges) or \
                    any(_segments_conflict(p, q, u, v, eps) for u, v in own) or \
                    any(_segments_conflict(p, q, u, v, eps) for u, v in others):
                continue
            best = (i, j)
            break
        if best is None and stalled < len(todo) - 1:
            # this hole cannot see the outline yet (another hole is in the way): join the others
            # first - the bridges change the outline - and come back to it
            todo.append(todo.pop(0))
            stalled += 1
            continue
        if best is None:
            # 0.32.6: second try - a bridge of zero width that crosses no edge of the outline, of the hole or of the
            # other holes always lies in the polygon (the hole is inside it), so the midpoint test of the first
            # try is not needed; it only failed for a bridge on the boundary (a hole touching the outline) and for
            # slivers, where the even-odd test of a point on an edge is not decisive
            pairs = _bridge_pairs(outer, hole)
            while pairs and best is None:
                _d, i, j = heapq.heappop(pairs)
                p, q = outer[i], hole[j]
                if any(_segments_conflict(p, q, u, v, eps) for u, v in edges + own + others):
                    continue
                best = (i, j)
        todo.pop(0)
        stalled = 0
        if best is None:
            geometry_issue("2D section: a hole of a polygon could not be joined to the outline by "
                           "a connection lying inside the polygon (invalid or degenerate "
                           "geometry); the nearest vertices were used and the fill of that "
                           "polygon may show an artefact")
            log_warning(f"2D section: the hole has {len(hole)} vertices, the outline {len(outer)}, the extent "
                        f"{scale:g}, the area of the hole {abs(_ring_area(hole)):g}")
            _d, i, j = nearest_pair
        else:
            i, j = best
        outer = (outer[:i + 1] + hole[j:] + hole[:j] + [hole[j], outer[i]] + outer[i + 1:])
    return outer


def _no_overlap(items):
    """Safety net: subtract everything already drawn from each polygon.

    When a GEOS operation fails (the result is a null geometry, or an exception is raised), the
    polygon is kept as it was - it is NOT corrected - and the failure is written to the QGIS log
    and registered with geometry_issue(), so the dialog can warn the user that the overlaps of
    that section were not removed.

    Only the earlier polygons whose bounding box meets the polygon are subtracted: the others
    cannot overlap it, and the union of everything drawn so far (which grows with every polygon)
    is never built - the work stays almost linear for long sections with many boreholes."""
    prior, out = [], []          # prior: (bounding box, geometry) of the polygons kept so far
    total = len(items)
    try:
        for n_item, item in enumerate(items):
            if n_item % PROGRESS_EVERY == 0 and total > PROGRESS_EVERY:
                progress(n_item, total, "2D section - removing the overlaps of the polygons")
            pts, rest = item[0], item[1:]
            raw = QgsGeometry.fromPolygonXY([[QgsPointXY(x, y) for x, y in pts]])
            g, failed = raw, None
            try:
                if not g.isGeosValid():
                    g = g.makeValid()
                    if g.isNull():
                        failed = "makeValid()"
                if failed is None and g.isEmpty():      # a thin wedge that collapsed: nothing to draw or to cut
                    continue
                if failed is None:
                    box = g.boundingBox()
                    near = [pg for pb, pg in prior if pb.intersects(box)]
                    if near:
                        g = g.difference(near[0] if len(near) == 1 else QgsGeometry.unaryUnion(near))
                        if g is None or g.isNull():     # an empty result is fine, a null one is an error
                            failed = "difference()"
            except Exception as e:
                failed = f"{type(e).__name__}: {e}"
            if failed is not None:
                geometry_issue(f"2D section: GEOS operation {failed} failed - the overlaps of "
                               f"some polygons were NOT removed (the uncorrected geometry is "
                               f"shown)")
                out.append((list(pts),) + rest)
                try:                           # at least keep the polygon out of the later ones
                    prior.append((raw.boundingBox(), raw))
                except Exception as e:
                    log_warning(f"2D section: an uncorrected polygon could not be remembered: "
                                f"{type(e).__name__}: {e}")
                continue
            if g.isEmpty():
                continue
            prior.append((g.boundingBox(), g))
            for part in g.asGeometryCollection():
                if part.type() != Qgis.GeometryType.Polygon:
                    continue        # degenerate line / point left by difference()
                rings = part.asPolygon()
                if not rings:
                    continue
                pp = _bridge_holes([[(q.x(), q.y()) for q in ring] for ring in rings])
                area = abs(sum(pp[k][0] * pp[(k + 1) % len(pp)][1]
                               - pp[(k + 1) % len(pp)][0] * pp[k][1]
                               for k in range(len(pp)))) / 2.0 if len(pp) >= 3 else 0
                if area > 1e-6:
                    out.append((pp,) + rest)
        return out
    except Exception as e:
        geometry_issue(f"2D section: removing the overlaps failed ({type(e).__name__}: {e}) - "
                       f"the polygons are shown uncorrected and may overlap")
        return items


def _age_disjoint(a, b):
    return a is not None and b is not None and not ages_compatible(a, b)


def point_in_polygon(pt, poly):
    """Even-odd test: is the point pt = (x, y) inside the polygon [(x, y), ...]? (one shared
    implementation, also used by model3d)"""
    x, y = pt
    ins = False
    n = len(poly)
    for k in range(n):
        x1, y1 = poly[k]
        x2, y2 = poly[(k + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            ins = not ins
    return ins


def points_in_polygon(pts, poly):
    """[bool] for every point of pts against the polygon (the same result as point_in_polygon one by one;
    many points at once are tested by the NumPy accelerator when it is available)."""
    res = _accel.points_in_polygon(pts, poly)
    if res is None:
        res = [point_in_polygon(p, poly) for p in pts]
    return res


def age_boundary_lines(items, offset=1.5):
    """items = [(points, litho, age)] (section polygons and borehole columns).
    Returns polylines along the edges where polygons of different age touch."""
    boxes = []
    for it in items:
        xs = [p[0] for p in it[0]]
        ys = [p[1] for p in it[0]]
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    lines = []
    for i, it in enumerate(items):
        pts, age = it[0], it[2]
        if age is None or len(pts) < 3:
            continue
        bi = boxes[i]
        hi = bi[3] - bi[1]
        cands = [j for j, o in enumerate(items)
                 if j != i and _age_disjoint(age, o[2])
                 and boxes[j][0] <= bi[2] + 2 * offset and boxes[j][2] >= bi[0] - 2 * offset
                 and boxes[j][1] <= bi[3] + 2 * offset and boxes[j][3] >= bi[1] - 2 * offset]
        if not cands:
            continue
        m = len(pts)
        flags = [False] * m
        mids = []                    # (k, mid x, mid y, unit normal x, unit normal y) of the usable edges
        for k in range(m):
            p, q = pts[k], pts[(k + 1) % m]
            dx, dy = q[0] - p[0], q[1] - p[1]
            ln = math.hypot(dx, dy)
            if ln < 1e-9:
                continue
            mids.append((k, (p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0, -dy / ln, dx / ln))
        for j in cands:
            b = boxes[j]
            # the probes of all the edges of this polygon that lie near the candidate, tested at once
            # (an edge already known to be on a boundary is not tested again)
            todo = [e for e in mids if not flags[e[0]]
                    and b[0] - offset <= e[1] <= b[2] + offset and b[1] - offset <= e[2] <= b[3] + offset]
            if not todo:
                continue
            # the probe must stay inside a thin layer (never jump over it into the next one)
            off = min(offset, max(0.02, 0.25 * min(hi, b[3] - b[1])))
            plus = [(mx + nx * off, my + ny * off) for _k, mx, my, nx, ny in todo]
            minus = [(mx - nx * off, my - ny * off) for _k, mx, my, nx, ny in todo]
            hit_p = points_in_polygon(plus, items[j][0])
            hit_m = points_in_polygon(minus, items[j][0])
            for e, hit_plus, hit_minus in zip(todo, hit_p, hit_m):
                if hit_plus or hit_minus:
                    flags[e[0]] = True
        if not any(flags):
            continue
        if all(flags):
            lines.append(list(pts) + [pts[0]])
            continue
        start = flags.index(False)
        run = None
        for step in range(1, m + 1):
            k = (start + step) % m
            if flags[k]:
                if run is None:
                    run = [pts[k]]
                run.append(pts[(k + 1) % m])
            elif run is not None:
                lines.append(run)
                run = None
        if run is not None:
            lines.append(run)
    return lines


def _top_envelope(polys, xl):
    """y of the upper edge of the polygon union at each x (None where nothing is drawn)."""
    fast = _accel.top_envelope(polys, xl)           # NumPy, the same result; None = use the loop below
    if fast is not None:
        return fast
    res = []
    for x in xl:
        ymin = None
        for item in polys:
            pts = item[0]
            m = len(pts)
            for k in range(m):
                x1, y1 = pts[k]
                x2, y2 = pts[(k + 1) % m]
                if ((x1 <= x < x2) or (x2 <= x < x1)) and abs(x2 - x1) > 1e-12:
                    y = y1 + (y2 - y1) * (x - x1) / (x2 - x1)
                    if ymin is None or y < ymin:
                        ymin = y
        res.append(ymin)
    return res


def _fill_cover_gap(rest, base, xa, xb, left, right):
    """Where the older layers (rest) start below the base of the Quaternary cover, the
    gap is filled with the nearest Quaternary layer (left / right = lowest Quaternary
    layers of the two boreholes)."""
    if not rest:
        return []
    span = xb - xa
    xm = (xa + xb) / 2.0
    xl = sorted(set([xa + span * k / 80.0 for k in range(81)] + [xm]))
    xl[0] += 1e-6
    xl[-1] -= 1e-6
    env = _top_envelope(rest, xl)
    ys = [e if e is not None else base(x) for x, e in zip(xl, env)]

    def bot(x):
        if x <= xl[0]:
            return ys[0]
        if x >= xl[-1]:
            return ys[-1]
        lo, hi = 0, len(xl) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if xl[mid] <= x:
                lo = mid
            else:
                hi = mid
        t = (x - xl[lo]) / (xl[hi] - xl[lo])
        return ys[lo] + (ys[hi] - ys[lo]) * t

    out = []
    for lay, sel in ((left, [x for x in xl if x <= xm]), (right, [x for x in xl if x >= xm])):
        if len(sel) < 2:
            continue
        for poly in _band(base, bot, sel):
            out.append((poly, lay.litho, lay.age))
    return out


def _bh_column_geom(p, X, Y, cw):
    """Scene-space geometry for a (possibly inclined) borehole column.

    Returns dict with:
      x0, y0   : collar center in scene coordinates
      x1, y1   : bottom center in scene coordinates
      tx, ty   : unit tangent vector along borehole (collar -> bottom)
      nx, ny   : right-hand unit normal vector perpendicular to borehole
      left(md) : (x, y) on left edge at measured depth `md`
      right(md): (x, y) on right edge at measured depth `md`
      quad(t, b): [(x, y), ...] 4 corners of interval [t, b]
    """
    bh = p.bh
    x0, y0 = X(p.d_top), Y(p.z_at(0.0))
    x1, y1 = X(p.d_bot), Y(p.z_at(bh.depth))
    dx, dy = x1 - x0, y1 - y0
    ln = math.hypot(dx, dy)
    if ln > 1e-9:
        tx, ty = dx / ln, dy / ln
    else:
        tx, ty = 0.0, 1.0
    nx, ny = ty, -tx
    hw = cw / 2.0

    def left(md):
        xc, yc = X(p.d_at(md)), Y(p.z_at(md))
        return (xc - hw * nx, yc - hw * ny)

    def right(md):
        xc, yc = X(p.d_at(md)), Y(p.z_at(md))
        return (xc + hw * nx, yc + hw * ny)

    def quad(top, bot):
        return [left(top), right(top), right(bot), left(bot)]

    return {
        "x0": x0, "y0": y0, "x1": x1, "y1": y1,
        "tx": tx, "ty": ty, "nx": nx, "ny": ny,
        "left": left, "right": right, "quad": quad,
    }


def _map_to_inclined(pts, span_ref, x_A, x_B, y_cross_hi=None, y_cross_lo=None):
    """Map reference polygon coordinates (xr in [0, span_ref], y) onto the region
    between tilted borehole edges x_A(y) and x_B(y)."""
    mapped = []
    for xr, y in pts:
        u = xr / span_ref
        mapped.append(((1.0 - u) * x_A(y) + u * x_B(y), y))
    if y_cross_lo is not None:
        mapped = _clip_halfplane(mapped, lambda p: p[1] - y_cross_lo, keep_negative=True)
    if y_cross_hi is not None:
        mapped = _clip_halfplane(mapped, lambda p: y_cross_hi - p[1], keep_negative=True)
    return mapped


MAX_GROUND_SLOPE = 10.0          # limit of the ground slope (scene dy/dx) between two columns


def _fence_secant_inclined(LA, LB, YA, YB, x_A, x_B, zA=0.0, zB=0.0, edit=None, ca=1.0, cb=1.0):
    """Median apparent dip (scene dy/dx) of correlated contacts between inclined walls.
    zA, zB: elevations of the collars - the same correlation as the one that is drawn."""
    sl = []
    for i, j in align_layers(LA, LB, zA, zB, edit, ca, cb):
        ya_t, yb_t = YA(LA[i].top), YB(LB[j].top)
        dx_t = x_B(yb_t) - x_A(ya_t)
        if abs(dx_t) > 1e-6:
            sl.append((yb_t - ya_t) / dx_t)
        ya_b, yb_b = YA(LA[i].bottom), YB(LB[j].bottom)
        dx_b = x_B(yb_b) - x_A(ya_b)
        if abs(dx_b) > 1e-6:
            sl.append((yb_b - ya_b) / dx_b)
    if not sl:
        return None
    sl.sort()
    return sl[len(sl) // 2]


def _poly_meta(k, meta, idkey):
    """What a correlation polygon is, in terms that survive a rebuild (layer keys, not ids)."""
    if not meta:
        return {"k": k, "kind": "other"}
    if meta[0] == "pair":
        return {"k": k, "kind": "pair", "a": idkey.get(meta[1]), "b": idkey.get(meta[2])}
    return {"k": k, "kind": meta[0], "layer": idkey.get(meta[1])}


def correlation_polygons(proj, LAY, X, Y, cw, curvature=0.6, roundness=0.6,
                         use_dip=True, transitions=True, faults=None, aspect=1.0,
                         bedrock=None, edits=None, info=None):
    """All correlation polygons of a section (supports both vertical and inclined boreholes).
    faults = {k: {"pos": 0..1, "dip": degrees, "dir": +1/-1/0}} for the fence
    between proj[k] and proj[k+1].  Layers of Quaternary age are not cut by
    faults.  Returns ([(points, litho, age)], fault_lines: one polyline [(x, y), ...] per fault).

    edits (edits.SectionEdits): the geologist's correlation links and suppressed lenses.
    info (dict, optional) receives "meta" (what each returned polygon is, same order), "links"
    (the correlation links drawn: {"k", "a", "b", "state", "p1", "p2"}), "removed" (removed
    links that could be restored) and "missing" (edits that no longer match any layer)."""
    faults = faults or {}
    cols_geom = [_bh_column_geom(p, X, Y, cw) for p in proj]
    fences = []
    for k, (a, b) in enumerate(zip(proj, proj[1:])):
        gA, gB = cols_geom[k], cols_geom[k + 1]
        pRA0 = gA["right"](0.0)
        pLB0 = gB["left"](0.0)
        pRA1 = gA["right"](a.bh.depth)
        pLB1 = gB["left"](b.bh.depth)

        tyA = gA["ty"] if abs(gA["ty"]) > 1e-4 else (1e-4 if gA["ty"] >= 0 else -1e-4)
        tyB = gB["ty"] if abs(gB["ty"]) > 1e-4 else (1e-4 if gB["ty"] >= 0 else -1e-4)
        # a (nearly) horizontal borehole has ty -> 0: the slope would grow to +-10000 while the
        # layer height is zero; it is limited to the slope of an 85 deg inclination
        mxA = max(-MAX_WALL_SLOPE, min(MAX_WALL_SLOPE, gA["tx"] / tyA))
        mxB = max(-MAX_WALL_SLOPE, min(MAX_WALL_SLOPE, gB["tx"] / tyB))

        def x_A(y, x0=pRA0[0], y0=pRA0[1], mx=mxA):
            return x0 + mx * (y - y0)

        def x_B(y, x0=pLB0[0], y0=pLB0[1], mx=mxB):
            return x0 + mx * (y - y0)

        y_top_mid = 0.5 * (pRA0[1] + pLB0[1])
        y_bot_mid = 0.5 * (pRA1[1] + pLB1[1])
        s_top = x_B(y_top_mid) - x_A(y_top_mid)
        s_bot = x_B(y_bot_mid) - x_A(y_bot_mid)
        span_ref = max(s_top, s_bot, 0.5 * (s_top + s_bot))
        if span_ref < 2.0:
            fences.append(None)
            continue

        y_cross_lo = y_cross_hi = None
        if abs(mxA - mxB) > 1e-9:
            yc = (x_B(0.0) - x_A(0.0)) / (mxA - mxB)
            if mxA > mxB:
                y_cross_lo = yc
            else:
                y_cross_hi = yc

        def YA(d, pp=a):
            return Y(pp.z_at(d))

        def YB(d, pp=b):
            return Y(pp.z_at(d))

        LAk, LBk = LAY[id(a.bh)], LAY[id(b.bh)]
        zA0, zB0 = a.z_at(0.0), b.z_at(0.0)
        cA, cB = _climb(a, zA0), _climb(b, zB0)            # elevation lost per metre along the hole
        faulted = k in faults
        pe = edits.resolve(a.bh.name, LAk, b.bh.name, LBk) if edits is not None else None
        sec = qsec = None
        if not faulted:
            sec = _fence_secant_inclined(LAk, LBk, YA, YB, x_A, x_B, zA0, zB0, pe, cA, cB)
        matched = sec is not None
        dx_g = pLB0[0] - pRA0[0]
        # ground slope; a (nearly) vertical projection must not give a huge slope
        ground = (max(-MAX_GROUND_SLOPE, min(MAX_GROUND_SLOPE, (pLB0[1] - pRA0[1]) / dx_g))
                  if abs(dx_g) >= 1.0 else 0.0)
        if faulted:
            qa, qb = quat_run(LAk), quat_run(LBk)
            if qa and qb:
                qsec = _fence_secant_inclined(LAk[:qa], LBk[:qb], YA, YB, x_A, x_B, zA0, zB0, pe,
                                              cA, cB)
                if qsec is None:
                    qsec = ground
        if sec is None:         # nothing correlated: follow the ground surface
            sec = ground
        fences.append((0.0, span_ref, YA, YB, sec, faulted, qsec, matched,
                       x_A, x_B, y_cross_hi, y_cross_lo, pe, []))

    def real_sec(k):            # dip usable for neighbours (Quaternary continues over faults)
        fc = fences[k] if 0 <= k < len(fences) else None
        if not fc:
            return None
        return fc[6] if fc[5] else fc[4]

    def block_sec(k):           # dip of a tectonic block: only unfaulted fences
        fc = fences[k] if 0 <= k < len(fences) else None
        return fc[4] if fc and not fc[5] and fc[7] else None

    out, lines, metas = [], [], []
    for k, fc in enumerate(fences):
        if fc is None:
            continue
        xa, xb, YA, YB, sec, faulted, qsec, matched, x_A, x_B, y_cross_hi, y_cross_lo, pe, plist = fc
        LA, LB = LAY[id(proj[k].bh)], LAY[id(proj[k + 1].bh)]
        zA, zB = proj[k].z_at(0.0), proj[k + 1].z_at(0.0)
        cA, cB = _climb(proj[k], zA), _climb(proj[k + 1], zB)
        idkey = {id(L): _edits.layer_key(proj[k].bh.name, L) for L in LA}
        idkey.update({id(L): _edits.layer_key(proj[k + 1].bh.name, L) for L in LB})

        def map_polys(raw_polys, k=k, idkey=idkey):
            res = []
            for item in raw_polys:
                mp = _map_to_inclined(item[0], xb, x_A, x_B, y_cross_hi, y_cross_lo)
                if len(mp) >= 3:
                    res.append((mp, item[1], item[2]))
                    metas.append(_poly_meta(k, item[3] if len(item) > 3 else None, idkey))
            return res

        if faulted:
            f = faults[k]
            sl, sr = block_sec(k - 1), block_sec(k + 1)
            mA = sl if sl is not None else 0.0     # not correlated: horizontal strata
            mB = sr if sr is not None else 0.0
            if not use_dip:
                mA = mB = 0.0
            G = None
            if qsec is not None:        # Quaternary cover continues across the fault
                qa, qb = quat_run(LA), quat_run(LB)
                dq = (LA[qa - 1].bottom, LB[qb - 1].bottom)
                dipsq = (qsec, blend_slopes(real_sec(k - 1), qsec),
                         blend_slopes(qsec, real_sec(k + 1))) if use_dip else None
                out += map_polys(fence_polygons(LA[:qa], LB[:qb], zA, zB, xa, xb, YA, YB,
                                                curvature, roundness, dipsq, transitions, None, True,
                                                pe, plist, cA, cB))
                G = _contact_curve(xa, xb, YA(dq[0]), YB(dq[1]), dipsq, curvature)
                LA, LB = LA[qa:], LB[qb:]
            polys, line = fault_polygons(LA, LB, xa, xb, YA, YB, f.get("pos", 0.5),
                                         f.get("dip", 80.0), f.get("dir", 1), mA, mB, aspect,
                                         G)
            out += map_polys(polys)
            if line is None:            # only Quaternary cover in both boreholes: no fault line
                continue
            (fx1, fy1), (fx2, fy2) = line
            # the fault line, like the polygons, ends where the two inclined boreholes cross
            lo_y = y_cross_hi if y_cross_hi is not None else -math.inf    # y must stay above
            hi_y = y_cross_lo if y_cross_lo is not None else math.inf     # and below
            if lo_y > -math.inf or hi_y < math.inf:
                t0, t1 = 0.0, 1.0
                dyl = fy2 - fy1
                if abs(dyl) < 1e-12:
                    if not (lo_y < fy1 < hi_y):
                        continue
                else:
                    ta, tb = (lo_y - fy1) / dyl, (hi_y - fy1) / dyl
                    t0, t1 = max(t0, min(ta, tb)), min(t1, max(ta, tb))
                    if t1 - t0 <= 1e-9:
                        continue
                fx1, fy1, fx2, fy2 = (fx1 + t0 * (fx2 - fx1), fy1 + t0 * dyl,
                                      fx1 + t1 * (fx2 - fx1), fy1 + t1 * dyl)
            # boreholes of different inclination: the image of a straight reference line is a
            # curve in y (x_A(y), x_B(y) differ), so it is sampled in steps along y
            nseg = 16 if abs(fy2 - fy1) > 1e-9 else 1
            fpts = []
            for s in range(nseg + 1):
                f = s / nseg
                fx, fy = fx1 + f * (fx2 - fx1), fy1 + f * (fy2 - fy1)
                u = fx / xb if abs(xb) > 1e-9 else 0.0
                fpts.append(((1.0 - u) * x_A(fy) + u * x_B(fy), fy))
            lines.append(fpts)               # ONE polyline per fault
            continue
        sl, sr = real_sec(k - 1), real_sec(k + 1)
        dips = (sec, blend_slopes(sl, sec), blend_slopes(sec, sr)) if use_dip else None
        qa, qb = quat_run(LA), quat_run(LB)
        if qa and qb and qa < len(LA) and qb < len(LB):
            # Quaternary cover is a separate, continuous sequence (never terminated)
            out += map_polys(fence_polygons(LA[:qa], LB[:qb], zA, zB, xa, xb, YA, YB,
                                            curvature, roundness, dips, transitions, None, True,
                                            pe, plist, cA, cB))
            qlast = (LA[qa - 1], LB[qb - 1])
            # The gap under the cover is filled with the lowest cover layer of each borehole.  A
            # cover that is ONE thin top layer (soil, humus) must not fill a wedge under the
            # thicker cover of the neighbour: that side takes the neighbour's lowest layer.
            if qa == 1 and qb > 1:
                fill = (qlast[1], qlast[1])
            elif qb == 1 and qa > 1:
                fill = (qlast[0], qlast[0])
            else:
                fill = qlast
            base = _contact_curve(xa, xb, YA(qlast[0].bottom), YB(qlast[1].bottom), dips,
                                  curvature)
            LA, LB = LA[qa:], LB[qb:]
            rest = fence_polygons(LA, LB, zA, zB, xa, xb, YA, YB,
                                  curvature, roundness, dips, transitions, bedrock, False,
                                  pe, plist, cA, cB)
            out += map_polys(rest)
            out += map_polys(_fill_cover_gap(rest, base, xa, xb, fill[0], fill[1]))
        else:
            out += map_polys(fence_polygons(LA, LB, zA, zB, xa, xb, YA, YB,
                                            curvature, roundness, dips, transitions, bedrock,
                                            False, pe, plist, cA, cB))
    if info is not None:
        info["meta"] = metas
        info["links"], info["removed"] = _link_info(proj, LAY, fences, cols_geom, edits)
        info["missing"] = _missing_edits(proj, LAY, edits)
    return out, lines


def _link_info(proj, LAY, fences, cols_geom, edits):
    """Correlation links of the section for the editing tools: the links that were drawn and
    the removed ones (drawn dashed so that they can be restored)."""
    links, removed = [], []
    for k, fc in enumerate(fences):
        if fc is None or fc[5]:                 # no fence / a fault: blocks are not correlated
            continue
        a, b = proj[k], proj[k + 1]
        byA = {id(L): L for L in LAY[id(a.bh)]}
        byB = {id(L): L for L in LAY[id(b.bh)]}
        keyA = {_edits.layer_key(a.bh.name, L): L for L in byA.values()}
        keyB = {_edits.layer_key(b.bh.name, L): L for L in byB.values()}
        gA, gB = cols_geom[k], cols_geom[k + 1]

        def mk(la, lb, state, a=a, b=b, k=k, gA=gA, gB=gB):
            return {"k": k, "a": _edits.layer_key(a.bh.name, la), "b": _edits.layer_key(b.bh.name, lb),
                    "state": state, "same": la.litho == lb.litho,
                    "p1": gA["right"](0.5 * (la.top + la.bottom)),
                    "p2": gB["left"](0.5 * (lb.top + lb.bottom))}
        seen = set()
        for ida, idb in fc[13]:
            if (ida, idb) in seen or ida not in byA or idb not in byB:
                continue
            seen.add((ida, idb))
            la, lb = byA[ida], byB[idb]
            key = (_edits.layer_key(a.bh.name, la), _edits.layer_key(b.bh.name, lb))
            links.append(mk(la, lb, (edits.forced.get(key) if edits is not None else None) or "auto"))
        if edits is not None:
            for ka, kb in edits.forbidden:
                if ka in keyA and kb in keyB:
                    removed.append(mk(keyA[ka], keyB[kb], "removed"))
    return links, removed


def _missing_edits(proj, LAY, edits):
    """Number of correlation edits whose layers are not found next to each other any more
    (e.g. after merging identical lithologies)."""
    if edits is None:
        return 0
    keys = {i: {_edits.layer_key(p.bh.name, L) for L in LAY[id(p.bh)]} for i, p in enumerate(proj)}
    fences = {(i, i + 1) for i in range(len(proj) - 1)}
    n = 0
    for ka, kb in list(edits.forced) + list(edits.forbidden):
        ok = any(ka in keys[i] and kb in keys[j] for i, j in fences)
        n += 0 if ok else 1
    return n


def _section_bounds(proj):
    """(d0, d1, zmax, zmin) accounting for collar and inclined bottom positions."""
    if not proj:
        raise ValueError("No borehole lies near the section line - there is nothing to draw. "
                         "Draw the line closer to the boreholes or increase the corridor width.")
    ds = [d for p in proj for d in (p.d_top, p.d_bot)]
    d0, d1 = min(ds), max(ds)
    zmax = max(p.z_at(0.0) for p in proj)
    zmin = min(p.z_at(p.bh.depth) for p in proj)
    return d0, d1, zmax, zmin


def section_geo(proj, vexag=0.0, curvature=0.6, roundness=0.6, merge_same=False,
                use_dip=True, transitions=True, bedrock_dip=0.0):
    """Geometry of a section in scene units (the same as build_section_scene(...).geo)
    without creating any graphics."""
    d0, d1, zmax, zmin = _section_bounds(proj)
    span = max(d1 - d0, 1.0)
    kx = 1000.0 / span
    ky = kx * vexag if vexag > 0 else 450.0 / max(zmax - zmin, 1.0)
    cw = 16.0

    def X(d):
        return (d - d0) * kx

    def Y(z):
        return (zmax - z) * ky

    LAY = {id(p.bh): clean_layers(p.bh.layers) for p in proj}
    if merge_same:
        LAY = {k: merge_same_lithology(v) for k, v in LAY.items()}
    bedrock = (math.tan(math.radians(bedrock_dip)) * ky / kx) if bedrock_dip and bedrock_dip > 0 else None
    polys, _ = correlation_polygons(proj, LAY, X, Y, cw, curvature, roundness, use_dip,
                                    transitions, None, ky / kx, bedrock)
    cols = []
    for p in proj:
        cg = _bh_column_geom(p, X, Y, cw)
        for L in LAY[id(p.bh)]:
            cols.append((cg["quad"](L.top, L.bottom), L.litho, L.age))
    return {"polys": polys, "cols": cols, "d0": d0, "kx": kx, "ky": ky, "zmax": zmax,
            "line": None, "strat_items": [], "terrain_items": []}


def section_ext(polys, faults, proj, length, title="3D model section", ties=None, breaks=None, plane=None,
                marks=None):
    """The `ext` argument of build_section_scene: a section cut out of the 3D model.  polys: [(ring [(d, z)],
    litho, age)], faults: the lines of model3d.fault_section_lines, proj: the projected boreholes of the corridor,
    length: length of the section line.  The bounds hold the whole cut and every borehole; the fault lines are
    cut to the elevations of the model (a fault plane goes on below it).  ties (0.29.1): the crossings of the other
    sections of the batch, [{"d": station on this section, "name": name of the crossing section, "d_other": its
    station}] - drawn as vertical marks (tie-lines).  0.32.1: breaks = the kinks of a broken line (model3d.
    section_breaks) - drawn as dashed vertical lines; plane = the frame of an inclined section plane (model3d.
    plane_frame) or None; marks = where the boreholes pierce an inclined plane (model3d.borehole_plane_hits)."""
    zs = [z for ring, _l, _a in polys for _d, z in ring]
    ds = [0.0, float(length)]
    for m in marks or []:
        zs.append(m["z"])
    for p in proj:
        ds += [p.d_top, p.d_bot]
        zs += [p.z_at(0.0), p.z_at(p.bh.depth)]
    if not zs:
        raise ValueError("The section plane does not cut the model and no borehole lies near it.")
    zmax, zmin = max(zs), min(zs)
    lines = []
    for fl in faults:
        (da, za), (db, zb) = fl["pts"]
        pts = [(da, za), (db, zb)]
        if za < zmin or zb < zmin or za > zmax or zb > zmax:          # clip to the elevation range of the section
            if abs(zb - za) < 1e-12:
                continue
            t0, t1 = sorted(((zmax - za) / (zb - za), (zmin - za) / (zb - za)))
            t0, t1 = max(t0, 0.0), min(t1, 1.0)
            if t1 - t0 < 1e-9:
                continue
            pts = [(da + (db - da) * t0, za + (zb - za) * t0), (da + (db - da) * t1, za + (zb - za) * t1)]
        lines.append(dict(fl, pts=pts))
    return {"polys": list(polys), "faults": lines, "title": title, "ties": list(ties or []),
            "bounds": (min(ds), max(ds), zmax, zmin), "correlate": False,
            "breaks": list(breaks or []), "plane": plane, "marks": list(marks or [])}


def edit_fault_line(fl, dip=None, shift=0.0, name=None):
    """A fault line of a 3D-model section (section_ext) with another apparent dip, moved along the section by
    `shift` metres and/or renamed (0.29.2).  The line keeps its elevations (its upper and lower end) and its
    side (the sign of the horizontal run); dip = None keeps the dip; 90 gives a vertical line.  The original
    dict is not changed."""
    (da, za), (db, zb) = fl["pts"]
    if dip is not None:
        d = float(dip)
        if not math.isfinite(d) or not 1.0 <= d <= 90.0:
            raise ValueError("the dip of a fault must be between 1 and 90 degrees")
        run = 0.0 if d >= 90.0 else abs(zb - za) / math.tan(math.radians(d))
        side = -1.0 if (db - da) < 0 else 1.0
        db = da + side * run
    out = dict(fl, pts=[(da + shift, za), (db + shift, zb)])
    if dip is not None:
        out["apparent_dip"] = float(dip)
    if name is not None:
        out["name"] = name
    return out


def hatch_brush(code, color=None):
    """Brush with the FGDC lithologic pattern `code` (patterns.py); None when there is none.
    `color` = the colour of the lithology: a dark one gets light pattern lines, any other black."""
    return _patterns.pattern_brush(code, 0.35, color) if code else None


# Look of the 2D section that the dialog sets before a section is built (kept out of the long argument list):
# label level "full" / "compact" / "minimal" (used when labels are on) and the common opacity of the fill of the
# layers and of their hatching (1 = opaque, the hatching keeps its slightly lighter 0.85 relative to it).
LABEL_LEVELS = ("full", "compact", "minimal")
SECTION_STYLE = {"label_level": "full", "alpha": 1.0, "hscale": 0, "unit_labels": False,
                 "legend_present": True, "declutter": True,
                 # set by the Lithology tab (0.31.x); the defaults here keep a section drawn without the dialog
                 # (a test, a script) from inheriting the values of a section drawn before
                 "strat_show": None, "strat_names": False, "cover_units": None, "legend_pos": "right",
                 "strat_order": None, "legend_group": True, "legend_cols": 1, "strat_width": 2.6}


def set_section_style(label_level="full", alpha=1.0, hscale=0, unit_labels=False, legend_present=True,
                      declutter=True):
    """hscale = the print scale N of 1 : N (0 = the section is fitted to the window); unit_labels = names of the
    geological units inside the polygons (switched off for good since 0.30.4: the names are in the legend, so
    the value is ignored); legend_present = only the lithologies drawn in the section;
    declutter = labels moved apart so that they do not overlap."""
    SECTION_STYLE["label_level"] = label_level if label_level in LABEL_LEVELS else "full"
    try:
        hs = float(hscale)
    except (TypeError, ValueError):
        hs = 0.0
    SECTION_STYLE["hscale"] = hs if math.isfinite(hs) and 1 <= hs <= _sl.MAX_SCALE else 0
    SECTION_STYLE["unit_labels"] = False         # 0.30.4: the names of the units are only in the legend
    SECTION_STYLE["legend_present"] = bool(legend_present)
    SECTION_STYLE["declutter"] = bool(declutter)
    try:
        a = float(alpha)
    except (TypeError, ValueError):
        a = 1.0
    SECTION_STYLE["alpha"] = min(1.0, max(0.1, a)) if math.isfinite(a) else 1.0


MAX_UNIT_LABELS = 400       # polygons that get the name of their unit (the largest ones)


def _text_rect(it):
    r = it.sceneBoundingRect()
    return (r.x(), r.y(), r.width(), r.height())


def _quad_rect(quad):
    xs = [q[0] for q in quad]
    ys = [q[1] for q in quad]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def _place_section_labels(text, all_texts, movable, shapes, colors, patterns, col_quads, style, scene):
    """Names of the geological units written INTO the polygons of the section (0.29.2) and a collision-free
    placing of all the labels that may move (names of the boreholes, elevations, tie-lines, faults, callouts).

    A unit gets a label where one fits inside its polygon (the font shrinks from 8 to 6 pt; a long polygon
    gets the label repeated); a polygon too thin for the text gets a small callout with a leader line, which is
    left out when there is no free place.  Returns the items created here (for showing / hiding)."""
    created = []
    col_rects = [_quad_rect(q) for q in col_quads]
    if style.get("unit_labels") and shapes:
        taken = list(col_rects)
        order = sorted(shapes, key=lambda sh: -abs(_sl.ring_area(sh[0][0])))
        for rings, lit, _age in order[:MAX_UNIT_LABELS]:
            c = colors.get(lit)
            dark = c is not None and (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) < 110
            it = text(str(lit), 0, 0, 8, "l", False, QColor(255, 255, 255) if dark else QColor(0, 0, 0))
            w8, h8 = it.boundingRect().width(), it.boundingRect().height()
            xs = [p[0] for p in rings[0]]
            n_rep = max(1, min(4, int((max(xs) - min(xs)) // (w8 * 6 + 1)) + 1))
            spots, size = [], 8
            for pt_size in (8, 7, 6):
                sc = pt_size / 8.0
                spots = _sl.polygon_label_spots(rings, w8 * sc + 3, h8 * sc + 1, taken, n_rep,
                                                max(150.0, w8 * 5), 300)
                size = pt_size
                if spots:
                    break
            if spots:
                f = QFont()
                f.setPointSizeF(size)
                it.setFont(f)
                w, h = it.boundingRect().width(), it.boundingRect().height()
                has_pattern = bool(patterns and patterns.get(lit))
                for n_s, (cx, cy) in enumerate(spots):
                    cur = it
                    if n_s:
                        cur = text(str(lit), 0, 0, size, "l", False, QColor(255, 255, 255) if dark else QColor(0, 0, 0))
                    cur.setPos(cx - w / 2, cy - h / 2)
                    created.append(cur)
                    if has_pattern:           # the hatching must not make the name unreadable
                        pl = cur.scene().addRect(cx - w / 2 - 1, cy - h / 2, w + 2, h,
                                                 QPen(Qt.PenStyle.NoPen), QBrush(QColor(255, 255, 255, 170)))
                        pl.setZValue(4.9)
                        created.append(pl)
                    taken.append((cx - w / 2, cy - h / 2, w, h))
                continue
            # too thin for the name: a callout beside it (a thin layer is still named)
            anchor = _sl.polygon_label_spots(rings, 6, 3, col_rects, 1, None, 120)
            if not (anchor and style.get("unit_labels")):
                it.setVisible(False)
                continue
            ax_, ay_ = anchor[0]
            it.setBrush(QBrush(QColor(0, 0, 0)))
            cands = []
            for r in (14, 28, 44, 66):
                cands += [(ax_ + r, ay_ - h8 / 2), (ax_ - r - w8, ay_ - h8 / 2),
                          (ax_ - w8 / 2, ay_ - r - h8), (ax_ - w8 / 2, ay_ + r)]
            it.setPos(*cands[0])
            movable.append((it, {"prio": 1, "cands": cands, "optional": True, "anchor": (ax_, ay_),
                                 "callout": True}))
            created.append(it)

    mov_ids = {id(it) for it, _m in movable}
    fixed = col_rects + [_text_rect(t) for t in all_texts if id(t) not in mov_ids]
    items = []
    for n_i, (it, m) in enumerate(movable):
        r = _text_rect(it)
        items.append({"key": n_i, "x": r[0], "y": r[1], "w": r[2], "h": r[3], "prio": m.get("prio", 0),
                      "shift": m.get("shift", "v"), "dir": m.get("dir", -1),
                      "optional": m.get("optional", False), "cands": m.get("cands")})
    if style.get("declutter", True):
        res = _sl.declutter_labels(items, fixed)
    else:
        res = {i["key"]: (i["x"], i["y"]) for i in items}
    for n_i, (it, m) in enumerate(movable):
        if n_i not in res:
            it.setVisible(False)
            continue
        x, y = res[n_i]
        r0 = items[n_i]
        moved = abs(x - r0["x"]) > 1.0 or abs(y - r0["y"]) > 1.0
        dx, dy = x - r0["x"], y - r0["y"]
        it.setPos(it.pos().x() + dx, it.pos().y() + dy)
        anchor = m.get("anchor")
        if anchor is not None and (moved or m.get("callout")):
            px = min(max(anchor[0], x), x + r0["w"])
            py = min(max(anchor[1], y), y + r0["h"])
            ln = it.scene().addLine(anchor[0], anchor[1], px, py, QPen(QColor(90, 90, 90), 0.8))
            ln.setZValue(4.8)
            created.append(ln)
            if m.get("callout"):
                pl = it.scene().addRect(x - 1, y, r0["w"] + 2, r0["h"], QPen(Qt.PenStyle.NoPen),
                                        QBrush(QColor(255, 255, 255, 215)))
                pl.setZValue(4.9)
                created.append(pl)
    return created


def build_section_scene(proj, colors, vexag=0.0, correlate=True, labels=True,
                        curvature=0.6, roundness=0.6, merge_same=False,
                        use_dip=True, transitions=True, faults=None, bedrock_dip=0.0,
                        strat_lines=True, patterns=None, off_tol=OFF_LINE_TOL,
                        edits=None, poly_cache=None, ext=None, terrain=None, breaks=None):
    """Return a QGraphicsScene with the cross section. vexag<=0 -> auto.

    terrain (terrain.Terrain, 0.32.0) = the DEM sampled along the section line: the ground between the boreholes
    follows the relief (the section between the boreholes is moved up and down by the DEM profile minus the chord
    through the collars, zero at every borehole); not used with `ext` (the polygons of the 3D model).

    breaks (0.32.1) = the kinks of a broken section line [{"d", "az_before", "az_after", "turn"}] (model3d.
    section_breaks): a dashed vertical line with the label K1, K2 ... at each of them; with `ext` they come from
    ext["breaks"].  ext["marks"] = the boreholes that pierce an inclined plane (a marker with the name).

    ext (see section_ext) = a section cut out of the 3D model in the 3D viewer (0.29.0): its polygons and fault
    lines replace the correlation of the boreholes (the boreholes of the corridor are still drawn as columns,
    and the editing tools work on the polygons).

    edits (edits.SectionEdits) = the interactive corrections of the geologist (correlation
    links, suppressed lenses, moved boundaries, hand-drawn lenses); passing it also draws the
    correlation links (hidden) for the editing tools.  poly_cache (dict) keeps the correlation
    polygons, so edits that only move a boundary or add a lens do not run the correlation again."""
    scene = QGraphicsScene()
    scene.setBackgroundBrush(QBrush(Qt.GlobalColor.white))

    all_texts, movable = [], []          # every text of the scene / the labels that may be moved apart

    def text(s, x, y, size=9, align="c", bold=False, color=Qt.GlobalColor.black, move=None):
        """move = None: the label stays; a dict {"prio", "shift", "dir", "anchor"}: it is a candidate for
        decluttering (anchor = the point it belongs to; a leader line is drawn when it is moved away)."""
        it = scene.addSimpleText(s)
        f = QFont()
        f.setPointSizeF(size)
        f.setBold(bold)
        it.setFont(f)
        it.setBrush(QBrush(color))
        w = it.boundingRect().width()
        it.setPos(x - (w / 2 if align == "c" else w if align == "r" else 0), y)
        it.setZValue(5)
        all_texts.append(it)
        if move is not None:
            movable.append((it, move))
        return it

    d0, d1, zmax, zmin = ext["bounds"] if ext is not None else _section_bounds(proj)
    span = max(d1 - d0, 1.0)
    kx = 1000.0 / span
    h_scale = SECTION_STYLE["hscale"]
    if h_scale:                     # print scale: a metre of the terrain has its true size on paper
        kx = _sl.px_per_metre(h_scale)
    cw = 16.0
    terr = None                     # 0.32.0: the offset of the DEM relief (a function of d), None = straight ground
    if terrain is not None and ext is None:
        terr = terrain.offsets(0.5 * cw / kx + 1e-3)
        zmax = max(zmax, terr.max_ground)          # the relief may rise above the highest collar
        zmin = min(zmin, zmin + terr.min_off)      # and the bottoms of the polygons are moved with it
    zr = max(zmax - zmin, 1.0)
    if h_scale:
        ky = kx * (vexag if vexag > 0 else 1.0)
    else:
        ky = kx * vexag if vexag > 0 else 450.0 / zr

    def X(d):
        return (d - d0) * kx

    def Y(z):
        return (zmax - z) * ky

    # grid + elevation axis
    step = _nice_step(zr)
    ax = X(d0) - cw / 2 - 70
    xr = X(d1) + cw / 2 + 20
    z = math.floor(zmin / step) * step
    grid = QPen(QColor(220, 220, 220))
    while z <= zmax + step:
        if zmin - 1e-9 <= z <= zmax + step:
            g = scene.addLine(ax, Y(z), xr, Y(z), grid)
            g.setZValue(-2)
            scene.addLine(ax - 4, Y(z), ax, Y(z))
            text(f"{z:g}", ax - 6, Y(z) - 8, 8, "r")
        z += step
    scene.addLine(ax, Y(zmax + step), ax, Y(math.floor(zmin / step) * step))
    text(tr("Elevation [m a.s.l.]"), ax - 60, Y(zmax) - 62, 8, "l")

    # cleaned (non-overlapping) layers of each borehole
    LAY = {id(p.bh): clean_layers(p.bh.layers) for p in proj}
    if merge_same:
        LAY = {k: merge_same_lithology(v) for k, v in LAY.items()}

    hatch_items = []        # lithologic patterns, shown or hidden in the section window
    no_pen = QPen(Qt.PenStyle.NoPen)

    def add_hatch(item_poly, lit, z):
        # black lines, or light ones on a dark colour of the lithology (the same in the columns,
        # in the correlated polygons and in the legend)
        brush = hatch_brush(patterns.get(lit), colors.get(lit)) if patterns else None
        if brush is not None:
            h = item_poly(brush)
            h.setZValue(z)
            h.setOpacity(0.85 * SECTION_STYLE["alpha"])
            hatch_items.append(h)

    # correlation polygons
    polys, flines, meta, info, missing = [], [], [], {}, 0
    shapes = []
    ext_polys, ext_meta = [], []
    # ext["correlate"] (0.29.2): the polygons are correlated from the boreholes of the corridor (links, faults between
    # boreholes and the editing tools work as in an ordinary section) instead of taken from the 3D model; the faults
    # of the 3D viewer, the tie-lines and the bounds of the section stay
    ext_model = ext is not None and not ext.get("correlate")
    if ext_model:
        for i_ext, (ring, lit_ext, age_ext) in enumerate(ext["polys"]):
            ext_polys.append(([(X(d_), Y(z_)) for d_, z_ in ring], lit_ext, age_ext))
            ext_meta.append({"k": -2, "kind": "ext", "idx": i_ext})
    if correlate or ext is not None:
        bedrock = (math.tan(math.radians(bedrock_dip)) * ky / kx) if bedrock_dip and bedrock_dip > 0 else None
        ckey = None
        if poly_cache is not None:
            # the polygons are in scene units: another scale / exaggeration / extent (0.29.2: changed in the
            # window of the section) must not bring back the polygons of the old one
            ckey = (tuple(sorted((str(k), tuple(sorted((str(i), x) for i, x in v.items()))) for k, v in
                                 (faults or {}).items())),
                    edits.corr_signature() if edits is not None else None,
                    round(kx, 9), round(ky, 9), round(d0, 6), round(zmax, 6),
                    (curvature, roundness, bool(use_dip), bool(transitions), bedrock_dip, bool(merge_same)))
        hit = poly_cache.get(ckey) if poly_cache is not None else None
        if ext_model:
            polys, flines, info = ext_polys, [], {"meta": ext_meta}      # already cut out of the 3D model
        elif hit is None:
            info = {}
            polys, flines = correlation_polygons(proj, LAY, X, Y, cw, curvature, roundness,
                                                 use_dip, transitions, faults, ky / kx, bedrock,
                                                 edits, info)
            if poly_cache is not None:
                if len(poly_cache) >= 12:                 # undo / redo steps come back quickly
                    poly_cache.pop(next(iter(poly_cache)))
                poly_cache[ckey] = (polys, flines, info)
        else:
            polys, flines, info = hit
        meta = list(info.get("meta", []))
        polys = list(polys)
        missing = info.get("missing", 0)
        if edits is not None and (edits.shifts or edits.lenses):
            polys, meta, bad = apply_edit_geometry(polys, meta, edits, X, Y, ky)
            missing += bad
        if terr is not None:                      # the DEM: the polygons follow the relief (after the edits)
            polys, flines = _warp_to_terrain(polys, flines, terrain, terr, d0, kx, ky)
        # "merge neighbouring layers of the same lithology": polygons of the same lithology (and
        # age) that touch are drawn as ONE shape, so no outline runs through the lithology
        if merge_same:
            # "Merge neighbouring layers of the same lithology": the polygons of one lithology AND
            # one age that touch (or lie a hairline apart) are ONE shape, so no outline runs
            # through it; layers of different ages are never joined.  Hairline holes are closed
            # (they would show as white specks); the big shapes are drawn first so a lens inside
            # one stays visible.
            shapes = []
            for rings, lit, age in _merged_shapes(polys):
                holes = [h for h in rings[1:] if abs(_ring_area(h)) > MIN_HOLE_AREA]
                shapes.append(([rings[0]] + holes, lit, age))
            shapes.sort(key=lambda s_: -abs(_ring_area(s_[0][0])))
        else:
            shapes = [([pts], lit, age) for pts, lit, age in polys]
        shown_units = SECTION_STYLE.get("strat_show")           # 0.31.3: Dim unselected stratigraphy
        age_unit = {}
        if shown_units:
            for p_ in proj:
                for L_ in LAY[id(p_.bh)]:
                    if L_.age is not None:
                        age_unit.setdefault(L_.age, strat_sequence.unit_of(L_))
        for rings, lit, _age in shapes:
            dim = bool(shown_units) and bool(age_unit.get(_age)) and age_unit[_age] not in shown_units
            c = QColor(colors.get(lit, QColor(Qt.GlobalColor.gray)))
            c.setAlpha(170)
            shape = QPainterPath()                 # even-odd fill: the holes stay open
            for ring in rings:
                shape.addPolygon(QPolygonF([QPointF(x, y) for x, y in ring]))
                shape.closeSubpath()
            it = scene.addPath(shape, QPen(c.darker(150), 0.6), QBrush(c))
            it.setZValue(0)
            it.setOpacity(SECTION_STYLE["alpha"] * (0.18 if dim else 1.0))
            if not dim:
                add_hatch(lambda b, shape=shape: scene.addPath(shape, no_pen, b), lit, 0.5)
        for n_f, fpts in enumerate(flines, start=1):
            pen = QPen(QColor(170, 0, 0), 2.6)
            for (xa_, ya_), (xb_, yb_) in zip(fpts, fpts[1:]):
                ln = scene.addLine(xa_, ya_, xb_, yb_, pen)
                ln.setZValue(4)
            text(f"F{n_f}", fpts[0][0], fpts[0][1] - 18, 9, "c", True, QColor(170, 0, 0),
                 move={"prio": 6, "shift": "both", "dir": -1, "anchor": (fpts[0][0], fpts[0][1])})

    # faults of the 3D viewer: the lines where their planes cross the section (true apparent dip)
    if ext is not None:
        for n_f, fl in enumerate(ext["faults"], start=1):
            col_f = QColor(fl.get("color") or "#aa0000")
            pen = QPen(col_f.darker(110), 2.6)
            (xa_, ya_), (xb_, yb_) = [(X(d_), Y(z_)) for d_, z_ in fl["pts"]]
            ln = scene.addLine(xa_, ya_, xb_, yb_, pen)
            ln.setZValue(4)
            if labels:
                lbl = f"{fl['name']} {fl['apparent_dip']:.0f}°" if fl.get("name") else f"F{n_f}"
                text(lbl, xa_, ya_ - 18, 9, "c", True, col_f.darker(110),
                     move={"prio": 6, "shift": "both", "dir": -1, "anchor": (xa_, ya_)})

    # crossings with the other sections of a batch (tie-lines): a dashed vertical mark with the name of the section
    tie_items = []
    if ext is not None:
        tie_pen = QPen(QColor(120, 0, 140), 1.6)
        tie_pen.setDashPattern([6.0, 3.0])
        for n_t, tie in enumerate(ext.get("ties", [])):
            xt = X(tie["d"])
            ln = scene.addLine(xt, Y(zmax) - 12, xt, Y(zmin) + 4, tie_pen)
            ln.setZValue(4.5)
            tie_items.append(ln)
            lbl = f"\u00d7 {tie['name']}"
            if SECTION_STYLE["label_level"] == "full":
                lbl += f"  (d = {tie['d_other']:.0f} m)"
            tie_items.append(text(lbl, xt, Y(zmax) - 64 + 13 * (n_t % 2), 8, "c", True, QColor(120, 0, 140),
                                  move={"prio": 7, "shift": "both", "dir": -1, "anchor": (xt, Y(zmax) - 12)}))

    # kinks of a broken section line (0.32.1): a dashed vertical line with the azimuths of the pieces
    break_items = []
    brks = breaks if breaks is not None else (ext.get("breaks") if ext is not None else None)
    if brks:
        k_col = QColor(0, 105, 140)
        k_pen = QPen(k_col, 1.5)
        k_pen.setDashPattern([2.0, 3.0])
        for n_k, bk in enumerate(brks, start=1):
            xk = X(bk["d"])
            ln = scene.addLine(xk, Y(zmax) - 12, xk, Y(zmin) + 4, k_pen)
            ln.setZValue(4.4)
            break_items.append(ln)
            lbl = f"\u2220 K{n_k}"
            if SECTION_STYLE["label_level"] == "full":
                lbl += f"  {bk['az_before']:.0f}\u00b0\u2192{bk['az_after']:.0f}\u00b0"
            break_items.append(text(lbl, xk, Y(zmax) - 38 - 13 * (n_k % 2), 8, "c", True, k_col,
                                    move={"prio": 7, "shift": "both", "dir": -1, "anchor": (xk, Y(zmax) - 12)}))

    # the boreholes that pierce an inclined section plane (0.32.1): a marker at the point where they cross it
    hit_items = []
    if ext is not None:
        for hit in ext.get("marks", []):
            xh, yh = X(hit["d"]), Y(hit["z"])
            dot = scene.addEllipse(xh - 3.5, yh - 3.5, 7.0, 7.0, QPen(QColor(0, 0, 0), 1.2),
                                   QBrush(QColor(255, 255, 255)))
            dot.setZValue(6)
            hit_items.append(dot)
            hit_items.append(text(hit["name"], xh, yh - 20, 8, "c", True, QColor(0, 0, 0),
                                  move={"prio": 5, "shift": "both", "dir": -1, "anchor": (xh, yh - 4)}))

    # boreholes (vertical or inclined)
    col_geoms = {}
    for p in proj:
        bh = p.bh
        cg = _bh_column_geom(p, X, Y, cw)
        col_geoms[id(bh)] = cg
        q_full = QPolygonF([QPointF(px, py) for px, py in cg["quad"](0.0, bh.depth)])
        # a borehole off the section line has dashed edges
        dashed = p.offset > off_tol
        full = scene.addPolygon(q_full, QPen(Qt.GlobalColor.black, 1), QBrush(Qt.GlobalColor.white))
        full.setZValue(1)
        for L in LAY[id(bh)]:
            c = colors.get(L.litho, QColor(Qt.GlobalColor.gray))
            q_lay = QPolygonF([QPointF(px, py) for px, py in cg["quad"](L.top, L.bottom)])
            r = scene.addPolygon(q_lay, QPen(Qt.GlobalColor.black, 0.8), QBrush(c))
            r.setZValue(2)
            r.setOpacity(SECTION_STYLE["alpha"])
            add_hatch(lambda b, q_lay=q_lay: scene.addPolygon(q_lay, no_pen, b), L.litho, 2.5)
        if dashed:
            # dashed outline on a white halo: stays readable above lithologic patterns
            halo = scene.addPolygon(q_full, QPen(QColor(255, 255, 255), 4.0))
            halo.setZValue(3.4)
            dash = QPen(QColor(0, 0, 0), 1.8)
            dash.setDashPattern([3.0, 2.0])
            dash_it = scene.addPolygon(q_full, dash)
            dash_it.setZValue(3.5)
        if labels:
            x_top, y_top = cg["x0"], cg["y0"]
            x_bot, y_bot = cg["x1"], cg["y1"]
            z_bot = bh.z_at(bh.depth)
            level = SECTION_STYLE["label_level"]
            text(bh.name, x_top, y_top - 36, 9, "c", True,
                 move={"prio": 10, "shift": "both", "dir": -1, "anchor": (x_top, y_top)})
            if level != "minimal":
                text(f"{bh.z:.2f}", x_top, y_top - 20, 8, move={"prio": 5, "shift": "v", "dir": -1})
                text(f"{z_bot:.2f}", x_bot, y_bot + 3, 8, move={"prio": 5, "shift": "v", "dir": 1})
            if level == "full":
                info_lbl = f"d={p.d_top - d0:.1f} m\noff={p.offset:.1f} m"
                if bh.dip > 0:
                    info_lbl += f"\naz={bh.azimuth:g}°, dip={bh.dip:g}°"
                text(info_lbl, x_top, Y(zmin) + 22, 7, move={"prio": 3, "shift": "v", "dir": 1})

    # interfaces between stratigraphic sequences of different age
    strat_pen = QPen(QColor(30, 30, 30), float(SECTION_STYLE.get("strat_width", 2.6)))
    strat_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    strat_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    cols, col_layers = [], []
    for ip, p in enumerate(proj):
        cg = col_geoms[id(p.bh)]
        for L in LAY[id(p.bh)]:
            quad = cg["quad"](L.top, L.bottom)
            cols.append((quad, L.litho, L.age))
            col_layers.append({"i": ip, "key": _edits.layer_key(p.bh.name, L), "quad": quad,
                               "litho": L.litho})
    strat_found = False
    strat_items, terrain_items = [], []
    if strat_lines:
        for p in proj:
            cg = col_geoms[id(p.bh)]
            lays = LAY[id(p.bh)]
            for L1, L2 in zip(lays, lays[1:]):
                if _age_disjoint(L1.age, L2.age):
                    pL, pR = cg["left"](L2.top), cg["right"](L2.top)
                    it = scene.addLine(pL[0], pL[1], pR[0], pR[1], strat_pen)
                    it.setZValue(3)
                    strat_items.append(it)
                    strat_found = True
                    if SECTION_STYLE.get("strat_names"):         # 0.31.3: the units above and below the boundary
                        u1, u2 = strat_sequence.unit_of(L1), strat_sequence.unit_of(L2)
                        if u1:
                            strat_items.append(text(u1, pR[0] + 3, pR[1] - 11, 7, "l"))
                        if u2:
                            strat_items.append(text(u2, pR[0] + 3, pR[1] + 1, 7, "l"))
        try:
            for line in age_boundary_lines(list(polys) + cols):
                path = QPainterPath()
                path.moveTo(line[0][0], line[0][1])
                for (px, py) in line[1:]:
                    path.lineTo(px, py)
                it = scene.addPath(path, strat_pen)
                it.setZValue(3)
                strat_items.append(it)
                strat_found = True
        except Exception as e:
            # stratigraphic boundary lines are optional decoration; the section is still drawn
            log_warning(f"Stratigraphic boundary lines skipped: {type(e).__name__}: {e}")

    # 0.31.5: the boundary between the cover and the bedrock, found from the position in the stratigraphic sequence
    cover_set = SECTION_STYLE.get("cover_units")
    if cover_set:
        try:
            age_unit_all = {}
            for p_ in proj:
                for L_ in LAY[id(p_.bh)]:
                    if L_.age is not None:
                        age_unit_all.setdefault(L_.age, strat_sequence.unit_of(L_))
            cls_items = []
            for it_ in list(polys) + cols:
                u_ = age_unit_all.get(it_[2], "")
                cls_items.append((it_[0], it_[1], None if not u_ else ((0, 0) if u_ in cover_set else (1, 1))))
            bed_pen = QPen(QColor(150, 75, 0), float(SECTION_STYLE.get("strat_width", 2.6)) + 1.0)
            bed_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            first = True
            for line in age_boundary_lines(cls_items):
                path = QPainterPath()
                path.moveTo(line[0][0], line[0][1])
                for (px, py) in line[1:]:
                    path.lineTo(px, py)
                it = scene.addPath(path, bed_pen)
                it.setZValue(3)
                strat_items.append(it)
                if first:
                    strat_items.append(text(tr("Bedrock surface"), line[0][0] + 4, line[0][1] - 12, 8, "l", True,
                                            QColor(150, 75, 0)))
                    first = False
        except Exception as e:
            log_warning(f"The bedrock surface line was skipped: {type(e).__name__}: {e}")

    # correlation links and marks of suppressed lenses (editing tools)
    links, link_items, mark_items = [], [], []
    if edits is not None:
        for lk in list(info.get("links", [])) + list(info.get("removed", [])):
            st = lk["state"]
            col = {"auto": QColor(70, 70, 70, 190), "locked": QColor(230, 120, 0),
                   "manual": QColor(0, 110, 220), "removed": QColor(200, 0, 0)}[st]
            pen = QPen(col, 2.4 if st in ("locked", "manual") else 1.3)
            if st == "removed" or not lk["same"]:
                pen.setStyle(Qt.PenStyle.DashLine)
            path = QPainterPath()
            path.moveTo(*lk["p1"])
            path.lineTo(*lk["p2"])
            for (ex, ey) in (lk["p1"], lk["p2"]):
                path.addEllipse(QPointF(ex, ey), 2.6, 2.6)
            it = scene.addPath(path, pen)
            it.setZValue(6)
            it.setVisible(False)
            links.append(lk)
            link_items.append(it)
        for cl in col_layers:
            if cl["key"] in edits.short:
                pen = QPen(QColor(200, 0, 0), 1.6)
                pen.setStyle(Qt.PenStyle.DashLine)
                it = scene.addPolygon(QPolygonF([QPointF(x, y) for x, y in cl["quad"]]), pen)
                it.setZValue(6)
                mark_items.append(it)

    # terrain (connects borehole collars; with a DEM it follows the relief)
    pen = QPen(QColor(40, 120, 40), 1.6)
    if terr is not None and len(proj) > 1:
        prof = terr.profile(min(p.d_top for p in proj), max(p.d_top for p in proj))
        for (da, za), (db, zb) in zip(prof, prof[1:]):
            it = scene.addLine(X(da), Y(za), X(db), Y(zb), pen)
            it.setZValue(3)
            terrain_items.append(it)
    else:
        for a, b in zip(proj, proj[1:]):
            it = scene.addLine(X(a.d_top), Y(a.z_at(0.0)), X(b.d_top), Y(b.z_at(0.0)), pen)
            it.setZValue(3)
            terrain_items.append(it)

    # legend
    lx, ly = xr + 25, Y(zmax)
    if SECTION_STYLE.get("legend_pos") == "below":              # 0.31.3: the legend under the section
        br = scene.itemsBoundingRect()
        lx, ly = br.left() + 20, br.bottom() + 45
    text(tr("Legend"), lx, ly - 20, 9, "l", True)
    used = _sl.present_lithologies(
        [L.litho for p in proj for L in LAY[id(p.bh)]],
        [lit_ for _r, lit_, _a in shapes] + [lit_ for _pts, lit_, _a in polys] + [e[1] for e in ext_polys],
        list(colors), SECTION_STYLE["legend_present"])
    spec = _legend.build(used, [L for p in proj for L in LAY[id(p.bh)]], SECTION_STYLE.get("strat_order"),
                         SECTION_STYLE.get("legend_group", True))     # 0.31.1: sequence order, unit headers
    used = spec.lithologies()
    n_ent = len(spec.entries)
    n_cols = max(1, min(4, int(SECTION_STYLE.get("legend_cols", 1) or 1)))
    per_col = max(1, -(-n_ent // n_cols))
    col_w = 24 + 6.5 * max([len(str(n)) for _k, n in spec.entries] or [10]) + 20
    for n_e, (kind, name) in enumerate(spec.entries):
        cx, row = lx + (n_e // per_col) * col_w, n_e % per_col
        if kind == _legend.HEAD:
            text(name, cx, ly + row * 20 - 1, 9, "l", True)
        else:
            scene.addRect(cx, ly + row * 20, 18, 14, QPen(Qt.GlobalColor.black, 0.8),
                          QBrush(colors.get(name, QColor(Qt.GlobalColor.gray))))
            add_hatch(lambda b, row=row, cx=cx: scene.addRect(cx, ly + row * 20, 18, 14, no_pen, b), name, 0.5)
            text(name, cx + 24, ly + row * 20 - 1, 9, "l")
    row = min(per_col, n_ent)
    if strat_found:
        yy = ly + row * 20 + 8
        strat_items.append(scene.addLine(lx, yy + 7, lx + 18, yy + 7, strat_pen))
        strat_items.append(text(tr("Stratigraphic boundary"), lx + 24, yy - 1, 9, "l"))

    scale_txt = ""
    if h_scale:
        scale_txt = tr(", scale {0} (vertical {1})").format(
            _sl.format_scale(h_scale), _sl.format_scale(_sl.vscale_from_vexag(h_scale, ky / kx)))
    fr_plane = ext.get("plane") if ext is not None else None
    n_bh = len(ext.get("marks", [])) if fr_plane else len(proj)
    plane_txt = ""
    if fr_plane:                          # an inclined plane: the dip, the direction and the V:H of the true shape
        plane_txt = tr(", inclined plane {0}\u00b0 towards {1}\u00b0 (true shape at V:H = {2}:1)").format(
            f"{fr_plane['dip']:.0f}", f"{fr_plane['dip_direction']:.0f}",
            f"{1.0 / math.sin(math.radians(fr_plane['dip'])):.1f}")
    kink_txt = tr(", {0} kink" if len(brks) == 1 else ", {0} kinks").format(len(brks)) if brks else ""
    text(tr("{0} - {1} boreholes, length {2} m, V:H = {3}:1").format(
            ext['title'] if ext is not None else tr('Geological cross section'), n_bh, f"{span:.1f}", f"{ky / kx:.1f}")
         + f"{scale_txt}{plane_txt}{kink_txt}"
         + (tr(", terrain: DEM") if terr is not None else ""),
         ax, Y(zmax) - 82, 11, "l", True)

    # names of the geological units inside the polygons + collision-free placing of the labels
    unit_items = _place_section_labels(text, all_texts, movable, shapes, colors, patterns,
                                       [col_geoms[id(p.bh)]["quad"](0.0, p.bh.depth) for p in proj],
                                       SECTION_STYLE, scene)
    scene.setSceneRect(scene.itemsBoundingRect().adjusted(-20, -20, 20, 20))
    # geometry of the section in scene units, used for the 3D fence model
    scene.geo = {"polys": list(polys), "cols": cols, "d0": d0, "kx": kx, "ky": ky,
                 "zmax": zmax, "line": None,
                 "strat_items": strat_items, "terrain_items": terrain_items,
                 "hatch_items": hatch_items, "tie_items": tie_items, "unit_items": unit_items,
                 "break_items": break_items, "hit_items": hit_items,
                 "h_scale": h_scale, "legend": list(used), "span": span, "zr": zr, "terr": terr,
                 # for the editing tools
                 "meta": meta, "links": links, "link_items": link_items,
                 "mark_items": mark_items, "col_layers": col_layers, "edits_missing": missing}
    return scene


def _warp_to_terrain(polys, flines, terrain, off, d0, kx, ky):
    """The correlation polygons (and the fault lines) of a section moved vertically by the offset of the DEM.  The
    edges are first cut at the vertical lines of the profile grid (terrain.densify_ring: an absolute grid, so
    neighbouring polygons stay glued together), then every vertex is moved by off(d)."""
    step_x = terrain.step * kx
    origin = (terrain.d0 - d0) * kx
    out = []
    for pts, lit, age in polys:
        ring = _terrain.densify_ring(pts, step_x, origin)
        out.append((_terrain.warp_points(ring, off, d0, kx, ky), lit, age))
    lines = [_terrain.warp_points(_terrain.densify_line(f, step_x, origin), off, d0, kx, ky) for f in flines]
    return out, lines


MERGE_CLOSE = 0.6           # scene units: polygons of one lithology closer than 2x this are joined


def _close_hairlines(g):
    """Morphological closing of a shape: polygons of the same layer that only almost touch
    (a hairline gap left by the construction) become one shape.  Corners stay sharp (mitre
    joins); when the result looks wrong the shape is returned unchanged."""
    try:
        args = (4, Qgis.EndCapStyle.Flat, Qgis.JoinStyle.Miter, 2.0)
        grown = g.buffer(MERGE_CLOSE, *args)
        if grown.isNull() or grown.isEmpty():
            return g
        c = grown.buffer(-MERGE_CLOSE, *args)
        if not c.isNull() and not c.isEmpty() and c.area() <= g.area() * 1.02 + 50.0:
            return c
    except Exception as e:
        log_warning(f"2D section: closing hairline gaps failed ({type(e).__name__}: {e})")
    return g


MIN_HOLE_AREA = 60.0        # scene units^2: smaller holes inside a merged shape are closed

# "Fast mode for large sections": with more polygons than `polygons` the (expensive) closing of hairline
# gaps is skipped when the polygons are merged for drawing; the shapes are still joined, only hairline gaps
# between polygons of one lithology stay.  (The 6. Settings tab of 0.28.1 will switch it.)
LARGE_SECTION = {"fast": True, "polygons": 400}


def set_fast_large_sections(enabled=True, polygons=400):
    LARGE_SECTION["fast"] = bool(enabled)
    LARGE_SECTION["polygons"] = max(1, int(polygons))


def _merged_shapes(polys, by_age=True):
    """[(rings, litho, age)]: touching polygons of the same lithology (and, with by_age, the
    same age) joined into one shape (rings = the outline followed by its holes).  Used for
    DRAWING only - the polygons themselves (3D export, the editing tools, the stratigraphic
    boundaries) stay as they are.  When GEOS fails the polygons of the group are drawn
    separately."""
    groups = {}
    for pts, lit, age in polys:
        groups.setdefault((lit, repr(age) if by_age else None), []).append((pts, age))
    out = []
    fast = LARGE_SECTION["fast"] and len(polys) > LARGE_SECTION["polygons"]
    if fast:
        log_debug(f"2D section: {len(polys)} polygons - fast mode, hairline gaps between the merged polygons "
                  "are not closed")
    for n_group, ((lit, _a), members) in enumerate(groups.items()):
        progress(n_group, len(groups), "2D section - joining the polygons of the same lithology")
        age = members[0][1] if by_age else None
        if len(members) > 1:
            try:
                geoms = []
                for pts, _ag in members:
                    g = QgsGeometry.fromPolygonXY([[QgsPointXY(x, y) for x, y in pts]])
                    if not g.isGeosValid():
                        g = g.makeValid()
                    if not g.isNull() and not g.isEmpty():          # a sliver that vanished is no member
                        geoms.append(g)
                u = QgsGeometry.unaryUnion(geoms) if geoms else QgsGeometry()
                if not fast:
                    u = _close_hairlines(u)
                parts = [] if u.isNull() else [p for p in u.asGeometryCollection()
                                               if p.type() == Qgis.GeometryType.Polygon]
                if parts:
                    for part in parts:
                        rings = [[(q.x(), q.y()) for q in ring] for ring in part.asPolygon()]
                        if rings and len(rings[0]) >= 3:
                            out.append((rings, lit, age))
                    continue
            except Exception as e:
                log_warning(f"2D section: joining the polygons of {lit} failed "
                            f"({type(e).__name__}: {e}) - they are drawn separately")
        out.extend(([pts], lit, age) for pts, age in members)
    return out


def apply_edit_geometry(polys, meta, edits, X, Y, ky):
    """Moved boundaries and hand-drawn lenses on top of the correlation polygons.

    Returns (polygons, meta, number of edits that could not be applied)."""
    bad = 0
    polys = list(polys)
    for sh in edits.shifts:
        if sh.get("la") is not None and sh.get("lb") is not None:
            ct = _edits.find_contact(polys, X(sh["d"]), Y(sh["z"]), 60.0, sh["la"], sh["lb"])
        else:
            ct = _edits.find_contact(polys, X(sh["d"]), Y(sh["z"]), 6.0)
        if ct is None:
            bad += 1
            continue
        up, down = _edits.shift_limits(ct)
        dy = max(-up, min(down, -sh["dz"] * ky))      # elevation up = scene y down
        polys = _edits.apply_shift(polys, ct, dy)
    if edits.lenses:
        items = []
        for i, ln in enumerate(edits.lenses):
            pts = _edits.lens_outline((X(ln["d1"]), Y(ln["z1"])), (X(ln["d2"]), Y(ln["z2"])),
                                      ln["thick"] * ky)
            if len(pts) < 3:                          # no area (tips on top of each other)
                continue
            items.append((pts, ln["litho"], None, {"k": -1, "kind": "manual", "idx": i}))
        items += [(p[0], p[1], p[2], m) for p, m in zip(polys, meta)]
        res = _no_overlap(items)
        polys = [(r[0], r[1], r[2]) for r in res]
        meta = [r[3] for r in res]
    return polys, meta, bad


# ------------------------------------------------------------------- layers
POINT_BATCH = 1000


BOREHOLES_LAYER = "Boreholes"            # the point layer
LAYERS_TABLE = "Layers"                  # the table without geometry: one row per layer of a borehole
ROLE_PROP = "borehole_sections/role"     # custom property of our layers: "points" / "table"
RELATION_ID = "borehole_sections_layers"
TABLE_FIELDS = ("borehole", "from_m", "to_m", "thickness", "lithology", "stratigraphy")
GPKG_MIN_BOREHOLES = 2000                # automatic choice: from this size the layers go to a GeoPackage file
GPKG_MIN_LAYERS = 40000                  # (a temporary layer lives in the memory of QGIS)


def _add_batches(lyr, feats, total, label):
    """Add features in batches (thousands of rows: can be cancelled by the progress callback)."""
    ok, batch = True, []
    for n, f in enumerate(feats):
        batch.append(f)
        if len(batch) >= POINT_BATCH:
            progress(n, total, label)
            ok = lyr.dataProvider().addFeatures(batch)[0] and ok
            batch = []
    if batch:
        ok = lyr.dataProvider().addFeatures(batch)[0] and ok
    if not ok:
        log_warning(f"The layer '{lyr.name()}' could not be filled (the provider refused the features)")
    lyr.updateExtents()
    return ok


def fill_borehole_points(lyr, boreholes):
    def feats():
        for b in boreholes:
            f = QgsFeature(lyr.fields())
            f.setGeometry(QgsGeometry(QgsPoint(b.x, b.y, b.z)))
            f.setAttributes([b.name, b.z, b.depth, b.azimuth, b.dip])
            yield f
    return _add_batches(lyr, feats(), len(boreholes), "Boreholes layer")


def make_borehole_point_layer(boreholes):
    lyr = QgsVectorLayer(
        "PointZ?field=name:string(256)&field=z:double&field=depth:double"
        "&field=azimuth:double&field=dip:double",
        BOREHOLES_LAYER, "memory")
    lyr.setCrs(work_crs())              # the CRS object, not an authid text in the URI
    fill_borehole_points(lyr, boreholes)
    lyr.setCustomProperty(ROLE_PROP, "points")
    return lyr


def layer_rows(boreholes, strat_col=""):
    """Rows (borehole, from, to, thickness, lithology, stratigraphy) of the table of the layers."""
    rows = []
    for b in boreholes:
        for L in b.layers:
            strat = L.strat_text or ((L.extra or {}).get(strat_col, "") if strat_col else "")
            rows.append((b.name, float(L.top), float(L.bottom), float(L.bottom - L.top), L.litho, strat or ""))
    return rows


def fill_layers_table(lyr, boreholes, strat_col=""):
    rows = layer_rows(boreholes, strat_col)

    def feats():
        for r in rows:
            f = QgsFeature(lyr.fields())
            f.setAttributes(list(r))
            yield f
    return _add_batches(lyr, feats(), len(rows), "Layers table")


def make_layers_table(boreholes, strat_col=""):
    lyr = QgsVectorLayer(
        "None?field=borehole:string(256)&field=from_m:double&field=to_m:double&field=thickness:double"
        "&field=lithology:string(256)&field=stratigraphy:string(256)", LAYERS_TABLE, "memory")
    fill_layers_table(lyr, boreholes, strat_col)
    lyr.setCustomProperty(ROLE_PROP, "table")
    return lyr


def clear_layer(lyr):
    """Remove all rows of a layer (the layer, its styles and its relation stay)."""
    prov = lyr.dataProvider()
    try:
        if prov.truncate():
            return
    except Exception as e:     # a provider without truncate: the rows are deleted one by one  # noqa: BLE001
        log_warning(f"truncate failed ({type(e).__name__}: {e})")
    prov.deleteFeatures([f.id() for f in lyr.getFeatures()])


def want_gpkg(mode, n_boreholes, n_layers):
    """mode: 'auto' (a file from a big data set), 'memory' (never), 'gpkg' (always)."""
    if mode == "gpkg":
        return True
    if mode == "memory":
        return False
    return n_boreholes >= GPKG_MIN_BOREHOLES or n_layers >= GPKG_MIN_LAYERS


def save_to_gpkg(lyr, path, name, first):
    """Write a (memory) layer into a GeoPackage file and return the layer that reads the file."""
    opt = QgsVectorFileWriter.SaveVectorOptions()
    opt.driverName = "GPKG"
    opt.layerName = name
    act = QgsVectorFileWriter.ActionOnExistingFile
    opt.actionOnExistingFile = act.CreateOrOverwriteFile if first else act.CreateOrOverwriteLayer
    res = QgsVectorFileWriter.writeAsVectorFormatV3(lyr, path, QgsProject.instance().transformContext(), opt)
    code = getattr(res[0], "value", res[0])
    if code != 0:
        raise ValueError(f"The GeoPackage file could not be written: {res[1]}")
    out = QgsVectorLayer(f"{path}|layername={name}", name, "ogr")
    if not out.isValid():
        raise ValueError(f"The GeoPackage layer '{name}' could not be opened.")
    out.setCustomProperty(ROLE_PROP, lyr.customProperty(ROLE_PROP))
    if lyr.crs().isValid():
        out.setCrs(lyr.crs())
    return out


def _has_fields(lyr, names):
    try:
        return lyr is not None and all(lyr.fields().indexFromName(n) >= 0 for n in names)
    except Exception:          # a deleted layer object  # noqa: BLE001
        return False


def find_plugin_layers(project=None, marked_only=False):
    """(points, table) of the QGIS project: the layers marked by the plugin, else the layers called
    'Boreholes' / 'Layers' that have the needed fields (own data of the user; not with marked_only).  None
    where there is none."""
    project = project or QgsProject.instance()
    pts = tbl = None
    for lyr in project.mapLayers().values():
        role = lyr.customProperty(ROLE_PROP)
        if role == "points" and _has_fields(lyr, ("name",)):
            pts = pts or lyr
        elif role == "table" and _has_fields(lyr, TABLE_FIELDS[:3] + ("lithology",)):
            tbl = tbl or lyr
    if marked_only:
        return pts, tbl
    if pts is None:
        pts = next((lyr for lyr in project.mapLayersByName(BOREHOLES_LAYER)
                    if _has_fields(lyr, ("name", "z"))), None)
    if tbl is None:
        tbl = next((lyr for lyr in project.mapLayersByName(LAYERS_TABLE)
                    if _has_fields(lyr, TABLE_FIELDS[:3] + ("lithology",))), None)
    return pts, tbl


def set_relation(pts, tbl, project=None):
    """The relation Layers.borehole -> Boreholes.name (the attribute form of a borehole shows its layers)."""
    project = project or QgsProject.instance()
    mgr = project.relationManager()
    if RELATION_ID in mgr.relations():
        mgr.removeRelation(RELATION_ID)
    rel = QgsRelation()
    rel.setId(RELATION_ID)
    rel.setName("Layers of the borehole")
    rel.setReferencingLayer(tbl.id())
    rel.setReferencedLayer(pts.id())
    rel.addFieldPair("borehole", "name")
    if rel.isValid():
        mgr.addRelation(rel)
        return True
    log_warning("The relation Layers -> Boreholes is not valid and was not added")
    return False


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def boreholes_from_layers(pts, tbl):
    """Rebuild the boreholes from the point layer and the table of the layers of the project.
    Returns (boreholes, warnings); the working coordinate system is the one of the point layer."""
    warnings = []
    authid = pts.crs().authid()
    if not pts.crs().isValid() or not authid or pts.crs().isGeographic():
        raise ValueError("The layer of the boreholes needs a projected coordinate system (metres).")
    bhs = {}
    for f in pts.getFeatures():
        name = f["name"]
        if name is None or (hasattr(name, "isNull") and name.isNull()) or str(name).strip() == "":
            continue
        name = str(name).strip()
        g = f.geometry()
        if g is None or g.isNull() or g.isEmpty():
            warnings.append(f"Borehole {name}: no geometry - skipped")
            continue
        if g.isMultipart():                      # a multi-point layer: the first point
            mp = g.asMultiPoint()
            if not mp:
                warnings.append(f"Borehole {name}: empty multi-point geometry - skipped")
                continue
            p = mp[0]
        else:
            p = g.asPoint()
        z = _num(f["z"]) if pts.fields().indexFromName("z") >= 0 else None
        if z is None:
            z = _num(getattr(g.constGet(), "z", lambda: 0.0)()) or 0.0
        depth = _num(f["depth"]) if pts.fields().indexFromName("depth") >= 0 else None
        az = _num(f["azimuth"]) if pts.fields().indexFromName("azimuth") >= 0 else None
        dip = _num(f["dip"]) if pts.fields().indexFromName("dip") >= 0 else None
        if name in bhs:
            warnings.append(f"Borehole {name} is in the layer more than once - the first one is used")
            continue
        bhs[name] = Borehole(name, p.x(), p.y(), z, depth or 0.0, [], az or 0.0, dip or 0.0)
    if not _has_fields(tbl, ("borehole", "from_m", "to_m", "lithology")):
        raise ValueError("The table 'Layers' is missing a required field (borehole, from_m, to_m, lithology).")
    has_strat = tbl.fields().indexFromName("stratigraphy") >= 0
    n_bad = 0
    for f in tbl.getFeatures():
        name = f["borehole"]
        name = None if name is None or (hasattr(name, "isNull") and name.isNull()) else str(name).strip()
        t, b = _num(f["from_m"]), _num(f["to_m"])
        lit = f["lithology"]
        lit = "" if lit is None or (hasattr(lit, "isNull") and lit.isNull()) else str(lit).strip()
        if name not in bhs:
            continue                      # a row of a borehole that is not in the point layer
        if t is None or b is None or b <= t or t < -1e-6 or b > MAX_DEPTH or not lit:
            n_bad += 1
            continue
        raw = ""
        if has_strat:
            raw = f["stratigraphy"]
            raw = "" if raw is None or (hasattr(raw, "isNull") and raw.isNull()) else str(raw).strip()
        age = parse_strat(raw) if raw else None
        bhs[name].layers.append(Layer(t, b, lit, age, {"lithology": lit, "stratigraphy": raw}, None, raw))
    if n_bad:
        warnings.append(f"Layers table: {n_bad} row(s) with an invalid interval or an empty lithology - skipped")
    out = [b for b in bhs.values() if b.layers]
    for b in out:
        b.layers.sort(key=lambda lay: lay.top)
        if b.depth <= 0:
            b.depth = max(lay.bottom for lay in b.layers)
    if len(out) < len(bhs):
        warnings.append(f"{len(bhs) - len(out)} borehole(s) have no layers in the table - skipped")
    if not out:
        raise ValueError("No borehole of the layer 'Boreholes' has a row in the table 'Layers'.")
    _DATA_CRS["source"] = _DATA_CRS["work"] = authid
    return out, warnings
