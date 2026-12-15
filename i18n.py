"""Languages of the plugin (English, Czech) - the logic; the Czech texts are in i18n_cs.py.

Pure Python, no Qt.  The English text of the code is the key: `tr("Load data")` returns the Czech text when
the language is Czech and the unchanged text otherwise, so a missing translation always shows English (never
an error or an empty label).  A text with variables is written in the table with `{}` for every variable and
the Czech text uses `{0}`, `{1}`, ...; `tr()` recognises the finished text (the f-string of the code) by that
pattern, so the code does not have to be rewritten.
"""
import re

from .i18n_cs import UI_CS, VIEWER_CS

LANGUAGES = (("en", "English"), ("cs", "Čeština"))
DEFAULT_LANGUAGE = "en"
_TABLES = {"cs": UI_CS}
_VIEWER = {"cs": VIEWER_CS}
_state = {"lang": DEFAULT_LANGUAGE}
_cache = {}                       # (lang, text) -> translated text
_templates = {}                   # lang -> [(compiled regex, czech template)], the longest literal first
_MAX_CACHE = 20000


def is_valid(code):
    return any(code == c for c, _ in LANGUAGES)


def language():
    return _state["lang"]


def set_language(code):
    """Set the language; an unknown code gives English.  Returns the code in use."""
    _state["lang"] = code if is_valid(code) else DEFAULT_LANGUAGE
    return _state["lang"]


def _compiled(lang):
    if lang not in _templates:
        items = []
        for key, value in _TABLES.get(lang, {}).items():
            if "{}" in key:
                parts = [re.escape(p) for p in key.split("{}")]
                items.append((len("".join(key.split("{}"))), re.compile("^" + "(.+?)".join(parts) + "$", re.DOTALL),
                              value))
        items.sort(key=lambda it: -it[0])
        _templates[lang] = [(rx, val) for _n, rx, val in items]
    return _templates[lang]


MAX_TEMPLATE_LEN = 1500            # longer texts are never matched against the {} templates (0.30.13)


def translate(text, lang=None):
    """The text in the language (the current one by default); the unchanged text when there is no translation."""
    lang = lang or _state["lang"]
    if lang == DEFAULT_LANGUAGE or not isinstance(text, str) or not text:
        return text
    hit = _cache.get((lang, text))
    if hit is not None:
        return hit
    table = _TABLES.get(lang, {})
    out = table.get(text)
    if out is None:
        out = text
        for rx, val in (_compiled(lang) if len(text) <= MAX_TEMPLATE_LEN else ()):     # no backtracking on long texts
            m = rx.match(text)
            if m:
                try:
                    out = val.format(*m.groups())
                except (IndexError, KeyError, ValueError):
                    out = text
                break
    if len(_cache) > _MAX_CACHE:
        _cache.clear()
    _cache[(lang, text)] = out
    return out


tr = translate


def viewer_bundle_cs():
    """The Czech texts of the 3D viewer (the viewer can switch to them by itself)."""
    return dict(_VIEWER.get("cs", {}))


def viewer_bundle(lang=None):
    """The texts for the 3D viewer ({english: translated}); empty for English."""
    return dict(_VIEWER.get(lang or _state["lang"], {}))
