"""Test environment: the plugin package without QGIS.

The plugin is imported with FAKE qgis modules (every name of qgis.core / qgis.PyQt... is a MagicMock),
so everything that does not really need QGIS can be tested anywhere - including the logic of the
cancelling of a 3D model, the undo history and the saving of the edits.  What really needs QGIS
(drawing, dialogs) is in tests/qgis_integration (run it inside QGIS, see the README there).

Where the package is: environment variable BOREHOLE_PKG_PARENT (the folder that contains
borehole_sections/), else ../ of this folder, else the borehole_sections_*.zip lying next to tests/
(it is unpacked into a temporary folder).
"""
import glob
import importlib
import os
import sys
import tempfile
import types
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
_PKG = None


class _FakeModule(types.ModuleType):
    """A module whose every attribute is a MagicMock (so `from qgis.core import Anything` works)."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = mock.MagicMock(name=f"{self.__name__}.{name}")
        setattr(self, name, value)
        return value


def install_fake_qgis():
    for name in ("qgis", "qgis.core", "qgis.gui", "qgis.PyQt", "qgis.PyQt.QtCore", "qgis.PyQt.QtGui",
                 "qgis.PyQt.QtWidgets", "qgis.PyQt.QtSvg", "qgis.PyQt.QtPrintSupport"):
        if name not in sys.modules:
            module = _FakeModule(name)
            module.__path__ = []
            sys.modules[name] = module
    sys.modules["qgis"].core = sys.modules["qgis.core"]
    sys.modules["qgis"].gui = sys.modules["qgis.gui"]
    sys.modules["qgis"].PyQt = sys.modules["qgis.PyQt"]


def _find_parent():
    env = os.environ.get("BOREHOLE_PKG_PARENT")
    if env:
        return env
    for cand in (os.path.dirname(HERE), os.path.join(HERE, "..")):
        if os.path.isdir(os.path.join(cand, "borehole_sections")):
            return os.path.abspath(cand)
    for z in sorted(glob.glob(os.path.join(os.path.dirname(HERE), "borehole_sections_*.zip"))):
        tmp = tempfile.mkdtemp(prefix="bhs_tests_")
        with zipfile.ZipFile(z) as zf:
            for name in zf.namelist():                    # our own zip, but never write outside tmp
                target = os.path.realpath(os.path.join(tmp, name))
                if not target.startswith(os.path.realpath(tmp) + os.sep):
                    raise RuntimeError(f"unsafe path in the zip: {name}")
            zf.extractall(tmp)
        return tmp
    raise RuntimeError("the folder borehole_sections was not found (set BOREHOLE_PKG_PARENT)")


def package():
    """The plugin package `borehole_sections` imported against the fake qgis."""
    global _PKG
    if _PKG is None:
        install_fake_qgis()
        parent = _find_parent()
        if parent not in sys.path:
            sys.path.insert(0, parent)
        _PKG = importlib.import_module("borehole_sections")
    return _PKG


def module(name):
    package()
    return importlib.import_module(f"borehole_sections.{name}")
