# Tests that need the real QGIS

These repeat the most important cases of `tests/` with the real QGIS (real layer tree, real Qt
dialogs).  They were written for the release 0.27.23 but **could not be run in the environment where the
plugin was written (no QGIS there)** - run them once on your machine before the release.

Run with the Python of QGIS (OSGeo4W shell / QGIS Python console / `qgis_process`-less):

    set QT_QPA_PLATFORM=offscreen
    set PYTHONPATH=C:\path\to\folder\that\contains\borehole_sections
    python -m unittest discover -s tests\qgis_integration -p "test_*.py" -v

(Linux / macOS: `QT_QPA_PLATFORM=offscreen PYTHONPATH=... python3 -m unittest discover ...`.)

If a test fails because of the test itself and not the plugin (a QGIS function with another signature),
please send the output - the plugin code is covered by the tests in `tests/` anyway.
