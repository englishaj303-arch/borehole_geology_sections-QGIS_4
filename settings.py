"""Remembered settings of the plugin (the tab 6 and the language), kept between the sessions of QGIS.

The values live in QGIS's own settings store (QgsSettings) under `borehole_sections/`; when QGIS is not
available (the tests) an in-memory dictionary is used instead.  Every value read is checked against the kind
of its default, so a damaged or hand-edited store never gives the plugin a value of a wrong kind.
"""
import json

from . import i18n

PREFIX = "borehole_sections/"
DEFAULTS = {
    "language": i18n.DEFAULT_LANGUAGE,
    "viewer_defaults": "{}",          # JSON text: start values of the 3D viewer (viewer3d.VIEWER_DEFAULTS)
    "log_lines": 500,                 # lines kept in the message box of tab 1
    "icons_in_tabs": True,
    "layer_storage": "auto",         # layers of the boreholes: "auto" (a file from a big data set) / "memory" / "gpkg"
    "libs_enabled": True,             # optional libraries: all of them ...
    "libs_off": "",                   # ... and the ones switched off one by one (names separated by commas)
    "numbers_in_tabs": False,        # "1. Data" ... "6. Settings" (the numbering of older versions)
}
_MEMORY = {}


def _store():
    try:
        from qgis.core import QgsSettings
        return QgsSettings()
    except Exception:                 # QGIS is not available (tests)  # noqa: BLE001
        return None


def get(key):
    default = DEFAULTS[key]
    store = _store()
    raw = store.value(PREFIX + key, None) if store is not None else _MEMORY.get(key)
    if raw is None:
        return default
    try:
        if isinstance(default, bool):
            if isinstance(raw, str):
                return raw.lower() in ("true", "1")
            return bool(raw)
        if isinstance(default, int):
            val = int(raw)
            return max(10, val) if key == "log_lines" else val
        return str(raw)
    except (TypeError, ValueError):
        return default


def set(key, value):                  # noqa: A001 - the name is the clear one inside this small module
    if key not in DEFAULTS:
        raise KeyError(key)
    store = _store()
    if store is not None:
        store.setValue(PREFIX + key, value)
    else:
        _MEMORY[key] = value


def reset(keys=None):
    for key in (keys or DEFAULTS):
        store = _store()
        if store is not None:
            store.remove(PREFIX + key)
        else:
            _MEMORY.pop(key, None)


def language():
    code = get("language")
    return code if i18n.is_valid(code) else i18n.DEFAULT_LANGUAGE


def viewer_defaults():
    """The remembered start values of the 3D viewer as a dict (not yet cleaned: viewer3d.clean_defaults does it)."""
    try:
        data = json.loads(get("viewer_defaults"))
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def set_viewer_defaults(defaults):
    set("viewer_defaults", json.dumps(defaults, ensure_ascii=False))
