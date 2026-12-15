"""The file with the settings of the plugin dialog (Save settings / Load settings).

Pure Python, no Qt: the dialog collects the values and this module writes them as a JSON file and reads
a file back with a strict check - a damaged, hand-edited or foreign file is refused with a ValueError, never
trusted.  What is saved: the two CSV files (path, delimiter, the chosen columns), the values of the check
boxes / drop-downs / numbers of all the tabs, and the colour, grain size and pattern of every lithology.
"""
import hashlib
import json
import math
import re

FORMAT = "borehole-geology-sections-settings"
VERSION = 1
MAX_BYTES = 1_000_000
MAX_ITEMS = 2000
MAX_TEXT = 4096
_HEX = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) < 1e12


def _text(v, what, limit=MAX_TEXT):
    if not isinstance(v, str) or len(v) > limit or any(ord(c) < 32 and c not in "\t" for c in v):
        raise ValueError(f"invalid text in {what}")
    return v


def _scalar(v, what):
    """A value of a widget: bool, finite number, text or None."""
    if v is None or isinstance(v, bool):
        return v
    if _is_number(v):
        return v
    return _text(v, what)


def make(widgets, files, lithologies, plugin_version="", strat_sequence=None, strat_info=None):
    """The settings as a dict ready for dumps().  widgets: {name: {"text": str, "data": scalar} | scalar}."""
    return {"format": FORMAT, "version": VERSION, "plugin_version": plugin_version,
            "files": files, "widgets": widgets, "lithologies": lithologies,
            "strat_sequence": list(strat_sequence or []), "strat_info": dict(strat_info or {})}


def dumps(settings):
    text = json.dumps(settings, ensure_ascii=False, indent=1, allow_nan=False)
    loads(text)                                  # what is written can always be read back
    return text


def loads(text):
    """Check and return the settings dict; ValueError when the file is not a valid settings file."""
    if not isinstance(text, str) or len(text) > MAX_BYTES:
        raise ValueError("the file is too large for a settings file")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"not a JSON file ({e})") from e
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("this is not a settings file of Borehole Geology Sections")
    if not isinstance(data.get("version"), int) or data["version"] > VERSION:
        raise ValueError("the settings file is from a newer version of the plugin")
    out = {"format": FORMAT, "version": data["version"], "files": {}, "widgets": {}, "lithologies": {}}
    out["plugin_version"] = _text(data.get("plugin_version", ""), "plugin_version", 40)

    files = data.get("files", {})
    if not isinstance(files, dict) or len(files) > 8:
        raise ValueError("invalid 'files'")
    for key, item in files.items():
        fkey = _text(key, "files", 20)
        if not isinstance(item, dict):
            raise ValueError("invalid 'files'")
        cols = item.get("columns", {})
        if not isinstance(cols, dict) or len(cols) > 64:
            raise ValueError("invalid 'columns'")
        path = _text(item.get("path", ""), "path")
        if path.startswith(("\\\\", "//")):          # a network (UNC) path of a foreign file would be opened by the
            path = ""                                 # system at once (NTLM hash, a hanging dialog): choose it again
        out["files"][fkey] = {
            "path": path,
            "delimiter": _scalar(item.get("delimiter"), "delimiter"),
            "columns": {_text(k, "column", 64): _text(v, "column") for k, v in cols.items()},
        }
        if item.get("sheet"):                                  # the sheet of an Excel workbook (0.31.8)
            out["files"][fkey]["sheet"] = _text(item["sheet"], "sheet", 64)

    widgets = data.get("widgets", {})
    if not isinstance(widgets, dict) or len(widgets) > MAX_ITEMS:
        raise ValueError("invalid 'widgets'")
    for name, value in widgets.items():
        if not isinstance(name, str) or not _KEY.match(name):
            raise ValueError("invalid name of a setting")
        if isinstance(value, dict):                  # a drop-down: its text and its data
            if set(value) - {"text", "data"}:
                raise ValueError(f"invalid setting {name}")
            out["widgets"][name] = {"text": _text(value.get("text", ""), name),
                                    "data": _scalar(value.get("data"), name)}
        else:
            out["widgets"][name] = _scalar(value, name)

    out["lithologies"] = _check_lithologies(data.get("lithologies", {}))
    from . import strat_sequence
    out["strat_sequence"] = strat_sequence.clean(data.get("strat_sequence", []))
    out["strat_info"] = strat_sequence.clean_info(data.get("strat_info", {}))
    return out


def _check_lithologies(litho):
    """The checked {name: {"color", "grain", "pattern"}} of a settings file or a style template."""
    out = {}
    if not isinstance(litho, dict) or len(litho) > MAX_ITEMS:
        raise ValueError("invalid 'lithologies'")
    for name, item in litho.items():
        if not isinstance(item, dict):
            raise ValueError("invalid lithology")
        entry = {}
        if item.get("color") is not None:
            if not isinstance(item["color"], str) or not _HEX.match(item["color"]):
                raise ValueError(f"invalid colour of {name}")
            entry["color"] = item["color"]
        for k in ("grain", "pattern"):
            if item.get(k) is not None:
                entry[k] = _text(item[k], k, 64)
        out[_text(name, "lithology", 256)] = entry
    return out


# ------------------------------------------------------------------ style templates (0.30.3)
# Only the colours, grain sizes and patterns of the lithologies, apart from the paths and columns of the CSV files.
STYLE_FORMAT = "borehole-geology-sections-style"


def dump_style(lithologies, plugin_version=""):
    text = json.dumps({"format": STYLE_FORMAT, "version": VERSION, "plugin_version": plugin_version,
                       "lithologies": _check_lithologies(lithologies)}, ensure_ascii=False, indent=1, allow_nan=False)
    load_style(text)                       # what is written can always be read back
    return text


def load_style(text):
    """{lithology: {"color", "grain", "pattern"}} of a style template; ValueError for anything else."""
    if not isinstance(text, str) or len(text) > MAX_BYTES:
        raise ValueError("the style template is too large")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"not a JSON text ({e})") from e
    if not isinstance(data, dict) or data.get("format") != STYLE_FORMAT:
        raise ValueError("this is not a style template")
    if not isinstance(data.get("version"), int) or data["version"] > VERSION:
        raise ValueError("the style template is from a newer version of the plugin")
    return _check_lithologies(data.get("lithologies", {}))


def match_style(template, names):
    """Apply a template to the lithologies `names`: ({name: entry} for the names found, ignoring the case and
    the spaces at the ends, [names of the template that no lithology uses])."""
    by = {n.strip().lower(): n for n in names}
    found, unused = {}, []
    for lit, entry in template.items():
        real = by.get(lit.strip().lower())
        if real is None:
            unused.append(lit)
        else:
            found[real] = entry
    return found, unused


# ------------------------------------------------------------------ settings of ONE section (0.29.2)
# The print scale, the labels, the legend, the faults and the edits of a single section, stored in the QGIS
# project (QgsProject entries) so that the section can be drawn again exactly as it was left.
SECTION_FORMAT = "borehole-geology-section-settings"
SECTION_VERSION = 1
SECTION_SCOPE = "borehole_sections"
SECTION_PREFIX = "section"
MAX_SECTION_BYTES = 400_000
MAX_SECTIONS_IN_PROJECT = 200
LABEL_LEVELS = ("full", "compact", "minimal")
_BOOLS = ("unit_labels", "legend_present", "declutter")


def section_key(name):
    """The key of a section in the project: a safe text made of the name (the name itself is kept inside)."""
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("invalid name of a section")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip())[:40].strip("_") or "s"
    return f"{SECTION_PREFIX}/{safe}_{hashlib.sha256(name.strip().encode('utf-8')).hexdigest()[:8]}"


def _num(v, what, lo, hi):
    if not _is_number(v) or not lo <= v <= hi:
        raise ValueError(f"invalid {what}")
    return v


def make_section(name, style, faults=None, ext_faults=None, correlate=None, edits=None, plugin_version=""):
    """The settings of a section as a dict ready for dump_section().
    style: {"label_level", "alpha", "hscale", "vexag", "unit_labels", "legend_present", "declutter"};
    faults: {borehole pair index: {"pos", "dip", "dir"}}; ext_faults: [{"show", "name", "dip", "shift"}] of the
    fault lines of a section from the 3D viewer; correlate: polygons from the boreholes (True) or from the model;
    edits: the text of the interactive corrections (edits.SectionEdits.to_json)."""
    return {"format": SECTION_FORMAT, "version": SECTION_VERSION, "plugin_version": plugin_version,
            "name": name, "style": style, "faults": faults or {}, "ext_faults": ext_faults or [],
            "correlate": correlate, "edits": edits}


def dump_section(settings):
    text = json.dumps(settings, ensure_ascii=False, indent=1, allow_nan=False)
    load_section(text)                      # what is written can always be read back
    return text


def load_section(text):
    """Check and return the settings of a section; ValueError for anything that is not a valid file / entry."""
    if not isinstance(text, str) or len(text) > MAX_SECTION_BYTES:
        raise ValueError("the settings of the section are too large")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"not a JSON text ({e})") from e
    if not isinstance(data, dict) or data.get("format") != SECTION_FORMAT:
        raise ValueError("these are not the settings of a section")
    if not isinstance(data.get("version"), int) or data["version"] > SECTION_VERSION:
        raise ValueError("the settings of the section are from a newer version of the plugin")
    name = _text(data.get("name"), "name", 120)
    if not name.strip():
        raise ValueError("invalid name of a section")
    st = data.get("style")
    if not isinstance(st, dict):
        raise ValueError("invalid style")
    if st.get("label_level") not in LABEL_LEVELS:
        raise ValueError("invalid label level")
    style = {"label_level": st["label_level"],
             "alpha": _num(st.get("alpha", 1.0), "opacity", 0.1, 1.0),
             "hscale": _num(st.get("hscale", 0), "scale", 0, 10_000_000),
             "vexag": _num(st.get("vexag", 0), "vertical exaggeration", 0, 100)}
    if 0 < style["hscale"] < 1:
        raise ValueError("invalid scale")
    if st.get("sheet", "") not in ("", "a4l", "a4p", "a3l", "a3p"):
        raise ValueError("invalid sheet")
    if "sheet" in st:
        style["sheet"] = st["sheet"]
    for k in _BOOLS:
        val = st.get(k, True)
        if not isinstance(val, bool):
            raise ValueError(f"invalid {k}")
        style[k] = val

    faults = data.get("faults", {})
    if not isinstance(faults, dict) or len(faults) > 1000:
        raise ValueError("invalid faults")
    out_faults = {}
    for k, f in faults.items():
        if not isinstance(k, str) or not k.isdigit() or not isinstance(f, dict):
            raise ValueError("invalid fault")
        if f.get("dir") not in (1, -1):
            raise ValueError("invalid fault direction")
        out_faults[k] = {"pos": _num(f.get("pos"), "fault position", 0.0, 1.0),
                         "dip": _num(f.get("dip"), "fault dip", 1, 90), "dir": f["dir"]}

    ext = data.get("ext_faults", [])
    if not isinstance(ext, list) or len(ext) > 1000:
        raise ValueError("invalid fault lines")
    out_ext = []
    for f in ext:
        if not isinstance(f, dict) or not isinstance(f.get("show", True), bool):
            raise ValueError("invalid fault line")
        dip = f.get("dip")
        out_ext.append({"show": f.get("show", True), "name": _text(f.get("name", ""), "fault name", 64),
                        "dip": None if dip is None else _num(dip, "fault dip", 1, 90),
                        "shift": _num(f.get("shift", 0.0), "fault shift", -1e6, 1e6)})
    correlate = data.get("correlate")
    if correlate is not None and not isinstance(correlate, bool):
        raise ValueError("invalid correlation mode")
    edits = data.get("edits")
    if edits is not None:
        edits = _text(edits, "edits", MAX_SECTION_BYTES)
    return {"format": SECTION_FORMAT, "version": data["version"],
            "plugin_version": _text(data.get("plugin_version", ""), "plugin_version", 40),
            "name": name, "style": style, "faults": out_faults, "ext_faults": out_ext,
            "correlate": correlate, "edits": edits}
