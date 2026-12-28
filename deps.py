"""One registry of the OPTIONAL libraries (0.30.0): which ones are installed, which ones the plugin really uses
and which step runs in pure Python because a library is missing, switched off or failed.

The plugin works without any of them - the pure Python code is the reference and every accelerated step has a twin
that gives the same result.  Availability is tested WITHOUT importing the library (importlib.util.find_spec and the
package metadata), so the start of QGIS is not slowed down by pandas or matplotlib; a library is imported the first
time a step asks for it (get), and a broken installation (an ImportError, a damaged binary) only means "not
available".  A failure in the middle of an accelerated step is reported once (note_fallback) and switches that
library off until the user switches the accelerators on again.
"""
import importlib
import importlib.util

try:                                           # Python >= 3.8
    from importlib import metadata as _metadata
except ImportError:                            # pragma: no cover
    _metadata = None

# key: (name, what the plugin uses it for, minimum major version or 0, used by the plugin)
LIBS = {
    "numpy": ("NumPy", "faster geometry: full model blocks, smooth normals, cutting many sections, "
              "switching the division by stratigraphy", 0, True),
    "scipy": ("SciPy", "cKDTree: welding of close vertices and the search for gaps between solids", 0, True),
    "shapely": ("Shapely", "exact crossings of the section lines (tie-lines); version 2 or newer", 2, True),
    "trimesh": ("trimesh", "second opinion on watertight meshes, normals orientation and volume", 0, True),
    "pandas": ("pandas", "not used yet (reserved for tables)", 0, False),
    "matplotlib": ("Matplotlib", "not used yet (reserved for charts)", 0, False),
}
ORDER = tuple(LIBS)
# libraries built on another one: switching that one off (or its failure) switches them off too (0.33.0)
REQUIRES = {"scipy": ("numpy",), "shapely": ("numpy",), "trimesh": ("numpy",)}

_STATE = {"enabled": True, "log": None, "mods": {}, "tried": set(), "failed": {}, "off": set()}


def set_logger(func):
    """func(text): where the one-time message about a fallback goes (QGIS message log)."""
    _STATE["log"] = func


def set_enabled(flag):
    _STATE["enabled"] = bool(flag)
    if flag:
        _STATE["failed"] = {}                  # the user asks again: try again


def is_enabled():
    return _STATE["enabled"]


def set_library_enabled(key, flag):
    """Switch one library on or off (the check box in the table of the Settings tab)."""
    if key not in LIBS:
        return
    if flag:
        _STATE["off"].discard(key)
        _STATE["failed"].pop(key, None)         # the user asks again: try again
    else:
        _STATE["off"].add(key)


def set_disabled(keys):
    """The libraries switched off one by one; unknown names are ignored."""
    _STATE["off"] = {k for k in keys if k in LIBS}


def disabled():
    return tuple(k for k in ORDER if k in _STATE["off"])


def blocked_by(key):
    """The required library that is switched off or has failed, or ''."""
    return next((r for r in REQUIRES.get(key, ()) if r in _STATE["off"] or r in _STATE["failed"]), "")


def allowed(key):
    """True when nothing forbids the library: all switched on, its own switch, and what it is built on."""
    return (_STATE["enabled"] and key not in _STATE["off"] and key not in _STATE["failed"]
            and not blocked_by(key))


def _spec(key):
    try:
        return importlib.util.find_spec(key) is not None
    except (ImportError, ValueError, AttributeError, OSError):
        return False


def version(key):
    """The installed version text WITHOUT importing the library, or ''."""
    if _metadata is None:
        return ""
    try:
        return _metadata.version(key) or ""     # a broken dist-info may give None
    except Exception:            # noqa: BLE001 - PackageNotFoundError and a damaged metadata folder alike
        return ""


def _major(text):
    digits = ""
    for ch in str(text).strip():          # "2.1", "v2.1", "2.0.0rc1": the first number
        if ch.isdigit():
            digits += ch
        elif digits:
            break
    return int(digits) if digits else 0


def available(key):
    """True when the library is installed (and new enough); it is not imported by this call."""
    if key not in LIBS or not _spec(key):
        return False
    need = LIBS[key][2]
    return not need or _major(version(key)) >= need


def get(key):
    """The module when it is installed, switched on and has not failed, else None (-> the caller runs pure Python)."""
    if key not in LIBS or not allowed(key):
        return None
    if key not in _STATE["tried"]:
        _STATE["tried"].add(key)
        mod = None
        if available(key):
            try:
                mod = importlib.import_module(key)
            except (ImportError, OSError, RuntimeError, ValueError, AttributeError):
                mod = None                     # installed but broken: pure Python; one line in the log (0.32.2)
                if _STATE["log"]:
                    _STATE["log"](f"{LIBS[key][0]} is installed but cannot be imported; the plugin uses its own code.")
        _STATE["mods"][key] = mod
    return _STATE["mods"].get(key)


def note_fallback(where, exc, lib="numpy"):
    """An accelerated step failed: that library is switched off and the message goes to the log once."""
    _STATE["failed"][lib] = f"{where}: {type(exc).__name__}: {exc}"
    log = _STATE["log"]
    if log:
        log(f"{LIBS.get(lib, (lib,))[0]} accelerator switched off after an error in {where} "
            f"({type(exc).__name__}: {exc}); the calculation goes on in pure Python.")


def qgis_3d():
    """The classes of the QGIS 3D module in ONE place (0.32.3): (QgsPolygon3DSymbol, QgsVectorLayer3DRenderer,
    QgsPhongMaterialSettings) or None when this QGIS does not have them.  The module qgis._3d is private and
    differs between the QGIS builds (QGIS 4 / Qt 6 bindings), so every access goes through here: the classes
    are looked up in qgis._3d and then in qgis.core (where some builds keep the material settings), and a
    missing piece gives None (the caller reports it) instead of an ImportError somewhere in the model code."""
    if "_3d" in _STATE:
        return _STATE["_3d"]
    found = None
    try:
        mod3d = importlib.import_module("qgis._3d")
        core_mod = importlib.import_module("qgis.core")
        parts = []
        for cls in ("QgsPolygon3DSymbol", "QgsVectorLayer3DRenderer", "QgsPhongMaterialSettings"):
            obj = getattr(mod3d, cls, None) or getattr(core_mod, cls, None)
            if obj is None:
                raise ImportError(f"{cls} not found in qgis._3d or qgis.core")
            parts.append(obj)
        found = tuple(parts)
    except (ImportError, OSError, RuntimeError, AttributeError) as e:
        if _STATE["log"]:
            _STATE["log"](f"QGIS 3D classes are not available ({type(e).__name__}: {e}); "
                          "the 3D layers cannot be styled.")
    _STATE["_3d"] = found
    return found


def mode(key):
    """'in use' | 'fallback' (installed but not used: off / failed / broken) | 'missing' | 'unused'."""
    if key not in LIBS:
        return "missing"
    if not available(key):
        return "missing"
    if not LIBS[key][3]:
        return "unused"
    if not allowed(key):
        return "fallback"
    if key in _STATE["tried"] and _STATE["mods"].get(key) is None:
        return "fallback"                      # tried to import it and could not
    return "in use"


def status():
    """[{"key", "name", "version", "available", "mode", "purpose", "note"}] for the table of the Settings tab."""
    out = []
    for key in ORDER:
        name, purpose, need, used = LIBS[key]
        m = mode(key)
        note = ""
        if m == "missing":
            note = "not installed - pure Python is used"
            if _spec(key) and need and not available(key):
                note = f"version {need} or newer is needed - pure Python is used"
        elif key in _STATE["failed"]:
            note = "switched off after an error: " + _STATE["failed"][key]
        elif used and (not _STATE["enabled"] or key in _STATE["off"]):
            note = "switched off in the settings - pure Python is used"
        elif used and blocked_by(key):
            note = "switched off because it needs NumPy - pure Python is used"
        elif m == "fallback":
            note = "installed but it could not be imported - pure Python is used"
        out.append({"key": key, "name": name, "version": version(key), "available": available(key),
                    "mode": m, "purpose": purpose, "note": note,
                    "used": used, "on": key not in _STATE["off"], "blocked_by": blocked_by(key)})
    return out


def engine_label():
    """Short text for the message log / the dialog."""
    if "numpy" in _STATE["failed"]:
        return "pure Python (NumPy failed, see the log)"
    if not _STATE["enabled"] or "numpy" in _STATE["off"]:
        return "pure Python (NumPy switched off)"
    np = get("numpy")
    if np is None:
        return "pure Python (NumPy not available)"
    label = f"NumPy {np.__version__}"
    for key in ("scipy", "shapely", "trimesh"):
        mod = get(key)
        if mod is not None:
            label += f" + {LIBS[key][0]} {getattr(mod, '__version__', '')}".rstrip()
    return label
