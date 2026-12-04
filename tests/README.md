# Tests of Borehole Geology Sections

Run all the tests that need no QGIS (they run anywhere with Python 3.10+; QGIS is replaced by fakes):

    python3 -m unittest discover -s tests -p "test_*.py" -v

The plugin is found in `../borehole_sections`, in the folder named by the environment variable
`BOREHOLE_PKG_PARENT`, or in the `borehole_sections_*.zip` lying next to this folder.

| file | what it protects |
|---|---|
| `test_edits.py` | section edits: copy, JSON file (save / load, refused damaged files), shift of a boundary, lenses |
| `test_edit_history.py` | Undo / Redo, "Regenerate section" after an edit: a change that cannot be drawn is never kept, the limit of the history |
| `test_atomic_write.py` | saving the edits: whole file or nothing, no temporary file left, a prepared link is not followed |
| `test_cancel_model.py` | creating and cancelling a 3D model: the progress hook, Cancel in `grid_model` / `smooth_model`, removal of the unfinished QGIS 3D layers, of the empty group and of the registry, layers made earlier stay, the earlier models are kept |
| `test_accel.py` | the NumPy accelerator: the same prisms as pure Python (6 settings, inclined holes, ties), the fallback after an error is reported once, the switch, missing NumPy |
| `test_export3d.py` | OBJ / MTL / DXF: shared vertices, triangles, polygons with more corners, names, colours, centring, atomic writing, a cancelled export leaves no file |
| `test_speedups.py` | 0.28.0: the NumPy geometry of the 2D section equals the loops, the bucket index of the boreholes equals sorting, smoothed normals (NumPy = Python, blocks stay flat), checked viewer defaults |
| `test_config.py` | the settings file: written and read back, every kind of damaged / foreign / oversized file is refused |

`qgis_integration/` repeats the important cases with the real QGIS (see its README) and
`MANUAL_CHECKLIST.md` is the list of what a person has to look at before a release.
Run `python3 dev_tools/run_checks.py` to run everything that can be run without QGIS (names, lint, tests).
