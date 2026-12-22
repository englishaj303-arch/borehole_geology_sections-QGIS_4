"""Lithologic patterns of the FGDC Digital Cartographic Standard for Geologic Map Symbolization
(FGDC-STD-013-2006, Appendix A, chapter 37 - a US Government publication).

The tiles are in the folder ``patterns`` (``601.png`` ... ``733.png``, black lines on a
transparent background, 1200 dpi, from the "geologic-patterns" repackaging by Daven Quinn,
CC0; 718 comes from the FGDC PDF) - see LICENSE.  This module gives the names, a default
pattern for a lithology and the Qt brush made from a tile.
"""
import os
import re
import unicodedata

PATTERN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns")

NAMES = {
    "601": "Gravel or conglomerate (1st option)", "602": "Gravel or conglomerate (2nd option)",
    "603": "Crossbedded gravel or conglomerate", "605": "Breccia (1st option)",
    "606": "Breccia (2nd option)", "607": "Massive sand or sandstone",
    "608": "Bedded sand or sandstone", "609": "Crossbedded sand or sandstone (1st option)",
    "610": "Crossbedded sand or sandstone (2nd option)", "611": "Ripple-bedded sand or sandstone",
    "612": "Argillaceous or shaly sandstone", "613": "Calcareous sandstone",
    "614": "Dolomitic sandstone", "616": "Silt, siltstone, or shaly silt",
    "617": "Calcareous siltstone", "618": "Dolomitic siltstone", "619": "Sandy or silty shale",
    "620": "Clay or clay shale", "621": "Cherty shale", "622": "Dolomitic shale",
    "623": "Calcareous shale or marl", "624": "Carbonaceous shale", "625": "Oil shale",
    "626": "Chalk", "627": "Limestone", "628": "Clastic limestone",
    "629": "Fossiliferous clastic limestone", "630": "Nodular or irregularly bedded limestone",
    "631": "Limestone, irregular (burrow?) fillings of saccharoidal dolomite",
    "632": "Crossbedded limestone", "633": "Cherty crossbedded limestone",
    "634": "Cherty and sandy crossbedded clastic limestone", "635": "Oolitic limestone",
    "636": "Sandy limestone", "637": "Silty limestone", "638": "Argillaceous or shaly limestone",
    "639": "Cherty limestone (1st option)", "640": "Cherty limestone (2nd option)",
    "641": "Dolomitic limestone, limy dolostone, or limy dolomite",
    "642": "Dolostone or dolomite", "643": "Crossbedded dolostone or dolomite",
    "644": "Oolitic dolostone or dolomite", "645": "Sandy dolostone or dolomite",
    "646": "Silty dolostone or dolomite", "647": "Argillaceous or shaly dolostone or dolomite",
    "648": "Cherty dolostone or dolomite", "649": "Bedded chert (1st option)",
    "650": "Bedded chert (2nd option)", "651": "Fossiliferous bedded chert",
    "652": "Fossiliferous rock", "653": "Diatomaceous rock", "654": "Subgraywacke",
    "655": "Crossbedded subgraywacke", "656": "Ripple-bedded subgraywacke", "657": "Peat",
    "658": "Coal", "659": "Bony coal or impure coal", "660": "Underclay", "661": "Flint clay",
    "662": "Bentonite", "663": "Glauconite", "664": "Limonite", "665": "Siderite",
    "666": "Phosphatic-nodular rock", "667": "Gypsum", "668": "Salt",
    "669": "Interbedded sandstone and siltstone", "670": "Interbedded sandstone and shale",
    "671": "Interbedded ripple-bedded sandstone and shale",
    "672": "Interbedded shale and silty limestone (shale dominant)",
    "673": "Interbedded shale and limestone (shale dominant, 1st option)",
    "674": "Interbedded shale and limestone (shale dominant, 2nd option)",
    "675": "Interbedded calcareous shale and limestone (shale dominant)",
    "676": "Interbedded silty limestone and shale",
    "677": "Interbedded limestone and shale (1st option)",
    "678": "Interbedded limestone and shale (2nd option)",
    "679": "Interbedded limestone and shale (limestone dominant)",
    "680": "Interbedded limestone and calcareous shale", "681": "Till or diamicton (1st option)",
    "682": "Till or diamicton (2nd option)", "683": "Till or diamicton (3rd option)",
    "684": "Loess (1st option)", "685": "Loess (2nd option)", "686": "Loess (3rd option)",
    "701": "Metamorphism", "702": "Quartzite", "703": "Slate",
    "704": "Schistose or gneissoid granite", "705": "Schist", "706": "Contorted schist",
    "707": "Schist and gneiss", "708": "Gneiss", "709": "Contorted gneiss",
    "710": "Soapstone, talc, or serpentinite", "711": "Tuffaceous rock", "712": "Crystal tuff",
    "713": "Devitrified tuff", "714": "Volcanic breccia and tuff",
    "715": "Volcanic breccia or agglomerate", "716": "Zeolitic rock", "717": "Basaltic flows",
    "718": "Granite (1st option)", "719": "Granite (2nd option)", "720": "Banded igneous rock",
    "721": "Igneous rock (1st option)", "722": "Igneous rock (2nd option)",
    "723": "Igneous rock (3rd option)", "724": "Igneous rock (4th option)",
    "725": "Igneous rock (5th option)", "726": "Igneous rock (6th option)",
    "727": "Igneous rock (7th option)", "728": "Igneous rock (8th option)",
    "729": "Porphyritic rock (1st option)", "730": "Porphyritic rock (2nd option)",
    "731": "Vitrophyre", "732": "Quartz", "733": "Ore",
    # not in the FGDC standard - drawn for this plugin (the tiles 901 and 902 were made once and are kept as PNG files)
    "901": "Soil / humus (organic squiggles, plant ticks)",
    "902": "Dirt / surface layer (dashes, dots, arcs, grass ticks)",
    # supplied with the plugin by its author (not FGDC)
    "903": "Fill / made ground", "904": "Rubble / scree", "905": "Organic clay",
    "906": "Weathered rock (fissures)", "907": "Eluvium (weathering mantle)",
    "908": "Colluvium / deluvium (slope deposits)", "909": "Alluvium (river deposits)",
}

# keyword (lower case, without diacritics) -> pattern.  The keyword standing FIRST in the
# lithology text decides ("jil piscity" = clay, "pisek jilovity" = sand, "sterkopisek" = gravel).
_KEYWORDS = [
    ("601", ("sterk", "gravel", "valoun", "slepenec", "conglomerate", "pebble", "cobble")),
    ("605", ("brekcie", "breccia")),
    ("607", ("pisek", "pisk", "pisc", "sand", "arkoz", "arkos")),
    ("903", ("navaz", "^fill")),
    ("904", ("rubble", "^sut", "scree")),
    ("905", ("organic", "organick")),
    ("906", ("weathered", "zvetral")),
    ("907", ("eluvium",)),
    ("908", ("colluvium", "koluvium", "deluvium", "svahovin")),
    ("909", ("alluvium", "aluvium", "naplav")),
    ("901", ("humus", "topsoil", "soil", "ornice")),
    ("902", ("^dirt",)),
    ("616", ("prach", "silt", "hlin", "loam")),
    ("684", ("spras", "loess")),
    ("620", ("jil", "clay", "shale", "lupek", "mud", "kaolin")),
    ("703", ("slate", "bridlic")),
    ("681", ("^till", "morena", "souvkov")),
    ("623", ("slin", "marl", "sinter", "sintr", "travertin")),
    ("626", ("krida", "kreda", "chalk")),
    ("627", ("vapenec", "limestone")),
    ("642", ("dolomit", "dolostone")),
    ("657", ("raselin", "^peat")),
    ("658", ("uhli", "^coal")),
    ("667", ("sadrovec", "gypsum")),
    ("702", ("kremenec", "kvarcit", "quartzite")),
    ("708", ("rula", "gneis")),
    ("705", ("svor", "schist")),
    ("718", ("zula", "granit", "skal", "rock")),
    ("717", ("bazalt", "basalt", "cedic")),
    ("711", ("^tuf",)),
]


def norm_text(s):
    """Text without diacritics, lower case (core._norm uses it too: patterns.py imports nothing
    of the plugin, so there is no circular import)."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return s.strip().lower()


def find_key(n, key):
    """Position of a keyword in the normalised name, -1 when absent.  A key that starts with ^
    must be the beginning of a word (^sut = suť, not "sutr" inside another word)."""
    if key.startswith("^"):
        m = re.search(r"\b" + re.escape(key[1:]), n)
        return m.start() if m else -1
    return n.find(key)


def default_pattern(litho):
    """Pattern code guessed from the name of a lithology; '' when nothing fits (plain colour)."""
    n = norm_text(litho)
    best = None
    for code, keys in _KEYWORDS:
        for k in keys:
            pos = find_key(n, k)
            if pos >= 0 and (best is None or pos < best[0]):
                best = (pos, code)
    return best[1] if best else ""


def label(code):
    return f"{code} - {NAMES[code]}" if code in NAMES else "(none)"


def tile_path(code):
    """Path of the PNG tile of a known pattern code (ValueError otherwise: the code is used to
    build a file name, so nothing but the codes in NAMES may get through)."""
    if code not in NAMES:
        raise ValueError(f"Unknown pattern code: {code!r}")
    return os.path.join(PATTERN_DIR, f"{code}.png")


_cache = {}
_CACHE_MAX = 96              # tile pixmaps kept (they are large)
OVERSAMPLE = 2.0       # tiles are kept 2x larger than shown, so the pattern stays sharp when zoomed


def tile_pixmap(code, scale=0.45, oversample=OVERSAMPLE, light=False):
    """QPixmap of a tile.  scale 1 = the tile shown in 300 dpi (the PNG files have 1200 dpi),
    `oversample` makes the pixmap larger by that factor.  None for an unknown code.
    light=False: black lines; light=True: pale cream lines (for dark fills, see line_is_light).
    All the files are black lines on a transparent background; the light variant is made from
    the same file (only its transparency is used)."""
    if code not in NAMES:
        return None
    key = (code, round(scale, 3), oversample, bool(light))
    if key not in _cache:
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtGui import QPixmap
        pm = QPixmap(tile_path(code))
        if pm.isNull():
            _cache[key] = None
        else:
            k = 0.25 * scale * oversample
            w, h = max(8, round(pm.width() * k)), max(8, round(pm.height() * k))
            small = pm.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
            if len(_cache) >= _CACHE_MAX:                 # a zoom slider makes many scales
                _cache.pop(next(iter(_cache)))
            boosted = boost_lines(small)
            if light:                                    # the files are black: only this one is made
                boosted = _recolor(boosted, LIGHT_LINE)
            _cache[key] = boosted
    else:
        _cache[key] = _cache.pop(key)       # least recently used goes first, not the oldest made
    return _cache[key]


LINE_BOOST = 0.6        # extra opacity added to the thin 1-2 px lines of the 1200 dpi tiles


# pale cream: almost white (best contrast on dark fills), warmer than pure white
LIGHT_LINE = (246, 240, 220)
# fills with a relative luminance below this get the light lines (black lines on them would have a contrast
# of less than 3.4 : 1)
LIGHT_BELOW = 0.12


def _rgb(color):
    """(r, g, b) 0-255 of '#rrggbb' text, a QColor or an (r, g, b) tuple; None when unknown."""
    try:
        if color is None:
            return None
        if isinstance(color, str):
            c = color.strip().lstrip("#")
            if len(c) in (6, 8):
                return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
            return None
        if hasattr(color, "red"):
            return color.red(), color.green(), color.blue()
        r, g, b = color[:3]
        return int(r), int(g), int(b)
    except (ValueError, TypeError, IndexError):
        return None


def relative_luminance(rgb):
    """WCAG relative luminance 0 (black) .. 1 (white) of an (r, g, b) tuple, 0-255."""
    def lin(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def line_is_light(color):
    """True when the pattern lines on a fill of this colour should be light, not black (a dark
    fill).  Unknown / missing colour: black, the colour of the FGDC patterns.  The same rule is in
    viewer3d.html (function lightLines) - change both together."""
    rgb = _rgb(color)
    return rgb is not None and relative_luminance(rgb) < LIGHT_BELOW


def _recolor(pm, rgb):
    """The pixmap with the colour `rgb` and its own transparency (the shape of the lines is kept)."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QColor, QPainter, QPixmap
    out = QPixmap(pm.size())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    try:
        p.drawPixmap(0, 0, pm)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        p.fillRect(out.rect(), QColor(*rgb))
    finally:
        p.end()
    return out


def boost_lines(pm):
    """The 1-2 px lines of the tiles are averaged with the transparent background when the tile
    is reduced 4x or more and fade away; adding the pixmap to itself (opacity LINE_BOOST)
    raises the alpha of the pale pixels by 60 % (black stays black, full alpha stays full)."""
    from qgis.PyQt.QtGui import QPainter, QPixmap
    out = QPixmap(pm)
    # (QPixmap: GUI thread only - the tiles are used by the dialogs and the scene builders)
    # Plus adds the alpha; the tiles are black, so the colour stays black (the light variant is
    # made from the result afterwards, see tile_pixmap)
    p = QPainter(out)
    try:
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.setOpacity(LINE_BOOST)
        p.drawPixmap(0, 0, pm)
    finally:
        p.end()                       # the painter is always ended
    return out


def pattern_brush(code, scale=0.45, color=None):
    """Texture brush (lines on a transparent background) or None.  `color` is the colour of the
    fill the pattern is drawn on: a dark one gets light lines, any other black ones.

    The texture is OVERSAMPLE times larger than shown; the brush transform shrinks it
    (the views and exports use SmoothPixmapTransform)."""
    pm = tile_pixmap(code, scale, light=line_is_light(color))
    if pm is None:
        return None
    from qgis.PyQt.QtGui import QBrush, QTransform
    b = QBrush(pm)
    b.setTransform(QTransform.fromScale(1.0 / OVERSAMPLE, 1.0 / OVERSAMPLE))
    return b


_icons = {}


def clear_cache():
    """Drop all cached QPixmap / QIcon objects (plugin unload, QGIS shutdown): module-level
    Qt objects must not outlive the QGuiApplication."""
    _cache.clear()
    _icons.clear()


_ICONS_MAX = 256


def icon(code, size=(64, 48)):
    """Small icon of a pattern on white for menus (None for an unknown code); cached."""
    key = (code, size)
    if key not in _icons:
        if len(_icons) >= _ICONS_MAX:               # 0.32.2: the cache does not grow without a limit
            _icons.pop(next(iter(_icons)))
        _icons[key] = _make_icon(code, size)
    return _icons[key]


def _make_icon(code, size):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QIcon, QPainter, QPixmap
    pm = tile_pixmap(code, 0.3, 1.0)
    if pm is None:
        return None
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    out = QPixmap(w, h)
    out.fill(Qt.GlobalColor.white)
    p = QPainter(out)
    try:
        p.drawTiledPixmap(0, 0, w, h, pm)
    finally:
        p.end()
    return QIcon(out)


_boost_lines = boost_lines          # the old name (kept for code and tests that use it)
