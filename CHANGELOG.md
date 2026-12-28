# Changelog

Full history of Borehole Geology Sections (metadata.txt keeps only the entries of the series under development, now 0.33.x).

Every version is divided into: added (new features), bug fix (larger errors), minor fix (small errors), changed, removed.
The entries up to 0.32.8 were sorted into these groups in 0.33.0 (their text is kept).

## 0.33.1

### added

- Coloured borehole columns in the plugin's 3D viewer: by lithology or by stratigraphic unit, with a column width slider and their own part of the legend (box Boreholes).
- 3D model tab, box Borehole columns: choice of the colouring and the button Show the boreholes in 3D (only the columns, without a model), for the plugin's viewer and for QGIS 3D layers.

### bug fix

- The side faces of the borehole pillars pointed inwards (since the pillars exist): the geometry check reported them as flipped and OBJ / DXF files had wrong normals.
- Faces with more than four corners lost triangles at large map coordinates (about 500 000 m and more), so OBJ / DXF files could have holes.

### minor fix

- A damaged, encrypted or unusually packed Excel workbook gave an unexpected error instead of the usual message about the file.

### changed

- With coloured columns chosen, the QGIS 3D layers of a model contain them; in the fence model they replace the black pillars.

## 0.33.0

### added

- Overview of the prepared sections (2D section tab): every section made from a map line or received from the 3D viewer is listed with its type (straight / broken / inclined), source, length and number of boreholes; names can be changed, entries removed.
- Export of the whole set, broken and inclined sections included, to PNG / SVG / PDF with one pattern of file names: set_number_section_type; all formats of one section share the name and nothing is overwritten. Edits, faults and shown layers of a section window are used.
- Settings, Optional acceleration libraries: a check box for every used library and one that switches all of them off; SciPy, shapely and trimesh go off with NumPy. The choice is remembered.

### minor fix

- Sections exported straight to files showed the ground line, the lithologic patterns and the stratigraphic boundaries that a section window hides at the start; they now look like the window.

### changed

- Stable milestone that closes the series 0.29 - 0.32 (stratigraphy, DEM, broken and inclined sections, project layers, Excel import).
- 3D model tab: Common settings and Intrusions have their own heading (they are no longer under Models); the boxes below have the heading Created models.
- Export of sections sent from the 3D viewer straight to files uses the same file names as the export of the set.

## 0.32.8

### added

- the test of the completeness of the Czech texts now covers the whole plugin and a real Qt run of the whole window

### minor fix

- the X / Y column labels no longer jump back to English after a language change

### changed

- technical clean-up before 0.33.0: remaining texts translated to Czech - the loader warnings (skipped lines, wrong columns, S-JTSK / UTM hints), the choices of the combo boxes of the 3D model tab and of the legend, the names of the coordinate systems, the headers of the tables, the titles and filters of the file dialogs, the captions drawn in a 2D section (title, elevation axis, legend, scale) and several tooltips and messages (a text of the Czech interface was English only because the table had the key with {} and the code wrote {0})

## 0.32.7

### bug fix

- CSV and Excel files are opened without blocking on a named pipe, the time limit of the geometry check uses a monotonic clock, the 'Regenerate' button of a profile window has its own text after the data are reloaded (it said 'section'), a rebuilt 2D section no longer grows by the frame of the paper sheet (the export had an empty margin), a damaged package metadata no longer gives a version of None, the 3D viewer refuses an unknown pick id and forbids workers in its CSP

### changed

- 3D model tab: the section Models is now above Common settings
- Common settings and Intrusions are fold-away boxes that start folded

## 0.32.6

### bug fix

- Data tab: switching between the CSV and Excel roll boxes no longer shows the hint 'First choose a file.' at all (the hint and its helper flags are removed; the columns are only read again when a file is chosen); 2D section: the message 'a hole of a polygon could not be joined to the outline ...' no longer appears for holes that touch the outline or other holes - the join of a hole now has a second try without the midpoint test (a zero-width bridge that crosses no edge always lies in the polygon) and holes that are only slivers are left out; when a hole still cannot be joined, the QGIS log also gives its size

## 0.32.5

### minor fix

- 2D section: a missing DEM is no longer reported as a warning - the message bar now says only that no DEM is chosen and that the ground surface of the section was made from the elevations of the borehole collars (information, 6 s)
- the band width in the 3D viewer no longer shadows the canvas width W, the CORS origin is cleaned of CR/LF, the fault key of the polygon cache is sorted safely, meshcheck.\_overlap and section\_editor.\_d\_z tolerate incomplete data, quality.analyse compares the loader messages case-insensitively, plug\_faces needs at least 3 sides

### changed

- the list of rasters in the Common settings follows the project (a DEM added after the plugin window was opened is offered at once and again before every section, the Refresh button is no longer needed); an empty DEM along the line also says the ground comes from the collars

## 0.32.4

### added

- window Geological cross section: all settings are now in one side panel with the heading 'Settings' that can be hidden to the edge of the window with the handle (the arrow on its edge) and shown again; every group is a fold-away box, closed at the start - only 'Display' (the check boxes) is open

### changed

- the vertical exaggeration moved from the row under the section into the box 'Scale and vertical exaggeration': the HEIGHT and the LENGTH of the profile are set separately as N : 1 against reality (2 : 1 = twice as large) and the result V : H (their ratio) is shown, with a slider and the button Auto; the panels Edit section, Faults, Print scale; are fold-away boxes too

## 0.32.3

### added

- intrusive bodies - the panel 'Intrusions (dikes, sills, plugs)' of the 3D model tab makes dikes (an inclined plate: strike, dip, thickness, length), sills (a horizontal plate) and plugs / stocks (a column with a radius at the top and at the bottom) as closed solids in the group 'Intrusions'; they are shown in the plugin's viewer or as QGIS 3D layers, exported to OBJ / DXF and cut into the 2D sections from the 3D model (new module intrusions.py: parse, describe, solids, volume)

### changed

- the optional QGIS 3D classes (qgis.\_3d) are imported in one place, deps.qgis\_3d() (a missing class gives a message, not an ImportError), and core.quat\_run is public (model3d no longer calls a private function)

## 0.32.2

### minor fix

- autosave cleanup skips symbolic links and hashlib / time are imported at the top of edits.py
- the cache of the pattern icons is limited (256)
- deps.get() writes one line to the log when a library is installed but cannot be imported
- \_no\_overlap() also treats a None geometry as a failure
- section\_editor.py imports in order

### changed

- the folder .ruff\_cache is no longer in the plugin package

### note (no change)

- checked the suspicions of kontrola\_bor.txt (most were already handled or are by design, see KONTROLY.md): the check box 'Set the QGIS project coordinate system ...' of the Data tab moved right under the group 'Coordinate system of the input'

## 0.32.1

### added

- 3D viewer, advanced section planes: (1) broken (poly-line) sections - new way of defining the line 'Boreholes in a row' (a section through a series of boreholes), clicked lines with more points keep working; the kinks are marked (K1, K2 ... with the azimuths before and after) in the 3D scene, in the 2D section window of QGIS (dashed teal lines, check box 'Show the kinks of the section line'), in the 2D preview of the viewer and in the list of prepared sections; (2) inclined section planes - 'Plane: Inclined' in Create 2D section (dip 1-89 degrees, dips to the left / right of A-B, line at the chosen elevation) and the cut 'Inclined plane (dip and direction)' in Section plane (cut) that also drives the line of the section; the plane is cut from the solids (u along the line, real elevation), boreholes are shown as marks where they pierce it, the 2D window uses the true shape V:H = 1 / sin(dip); section definition version 2 with the optional 'plane'
- (3) intersections of the plane with the bodies are bands in the colours of the lithologies with an edge line; quick switching between prepared sections: Previous / Next buttons, keys \[ and \], 'Show only the plane of the selected section'; tie-lines are computed among vertical sections only

## 0.32.0

### added

- 2D section: the window has a row with a slider, a number and Auto for the vertical exaggeration (V:H) - the section is redrawn after a short pause and its width fits the window, a taller drawing is reached with the vertical scroll bar (or Shift + wheel; Fit shows everything)
- new check box 'Ground surface from the DEM (relief raster)' on the 2D section tab: the ground between the boreholes follows the DEM along the section line (zero offset at every borehole, layers keep their thickness, terrain line, relief above the highest collar fits in the frame, editing tools work on the moved drawing; no DEM / NoData -\> straight ground and a message)

### changed

- 3D model tab: the DEM selection moved to Common settings and now serves the fence model AND the full model (smooth layers and blocks): the top of the model is the DEM, the Quaternary cover follows it, the layers of the elevation mode stay horizontal

## 0.31.25

### changed

- the choice of the source on the Data tab (opening the Excel or the CSV roll box without a chosen file) no longer opens a warning window, only a line in the message box
- the column Grain size of the Lithology tab is in one language, the one chosen in Settings (before: English and Czech together) and follows a change of the language

## 0.31.24

### minor fix

- checked suspicions of the pasted review: the dialog is released even when cleanup() fails, \_major() reads versions like v2.1 / 2.0.0rc1, strat\_color() and clean\_strat() survive damaged input, the labels of the borehole logs (Depth, Altitude, Lithology, Stratigraphy) are translated, azimuth 360 is 0 without a warning, multi-point layers and a missing field of the table 'Layers' are handled, the pair tests skipped by the time limit are reported, absolute path of the .mtl file, the duplicate st.get() removed

## 0.31.23

### minor fix

- the hint 'First choose a file.' no longer appears when the plugin starts (only after a click on a roll box)

### changed

- serious errors (unreadable file, one sheet, no file chosen, no data, changed coordinate system) are shown in a warning window like 'No line' (the yellow bar was removed)
- the S-JTSK warning 'the minus sign was added' is back as a line of the message box (not a window)

## 0.31.22

### added

- the project gets the point layer 'Boreholes' AND the table 'Layers' (fields borehole, from\_m, to\_m, thickness, lithology, stratigraphy) joined by a relation on the borehole name; layers made earlier by the plugin are updated, not added again
- the button 'Use layers of the project' (and an offer when generating without loaded data) rebuilds the boreholes from these layers; a big data set (from 2000 boreholes or 40000 layers) goes to a GeoPackage file (Settings: automatic / temporary / always a file)

## 0.31.21

### changed

- yellow bar for serious errors only: an unreadable file, a workbook with one sheet, a roll box opened without a chosen file, a changed coordinate system after loading, and generating on the other tabs (3D, sections, logs, style template) without imported data
- other messages stay in the message box

### removed

- The S-JTSK warning 'the minus sign was added' was removed (the sign is still added automatically)

## 0.31.20

### added

- the report of the geometry check ends with `meshcheck.OVERLAP_NOTE`

### changed

- viewer `note()` replaces the 12 alert() boxes (textContent only, 9 s, click closes)
- opacity value 'mixed'
- check box 'All names (also overlapping)' (`st.bhAll`)

### note (no change)

- Not done: a sketch of the hanging wall at the fault dip fields (little gain for the size of the code), a note on the 2D preview (the Show drop-down already says in this viewer / in QGIS, and Save SVG is the file)

## 0.31.19

### minor fix

- `geometry_issue` counts the problems of further kinds (`_GEOM_MORE`), `fence_polygons` guards xb == xa, meshcheck `_near_vertex_pairs` clamps a negative gap, `check_model` counts warnings explicitly

## 0.31.18

### minor fix

- overwrite question after the program adds an extension (`_replace_ok`), SVG export without an empty file after an error, `_no_overlap` skips an empty geometry after makeValid, xlsx `_sheets` normalises the part path, config.loads ignores UNC paths, section\_labels guard, translations in section\_editor.py and one in i18n\_cs.py, corridor hint in the error text

## 0.31.17

### bug fix

- Bandit B314 (xml.etree fromstring / iterparse) in xlsx.py: `_fromstring` and `_iterparse` are the only two places that call the parser (`# nosec B314` with the reason; a `# noqa: S314` alone is not read by Bandit); `_refuse_unsafe_xml` now searches the WHOLE part for DOCTYPE / ENTITY / ELEMENT / ATTLIST / NOTATION (case-insensitive) and refuses BOMs, NUL bytes and encodings other than UTF-8 / ASCII / ISO-8859-1 / Windows-1250 / 1252 (UTF-16 would hide the words from a byte search)

### minor fix

- dev\_tools/lint\_lite.py reports B314 without a nosec

### changed

- defusedxml is still used when installed

## 0.31.16

### bug fix

- fixed core `_climb` / align\_layers (function md -\> elevation for broken lines), `parse_strat` 512 characters, `_merged_shapes` empty members, export3d (mtllib without spaces, DXF layer 0, set(tri)), meshcheck `_box_pairs` cell size, model3d `extra` samples of inclined holes, `(L > 0.0)` NaN-safe note, viewer bridge (408, Private-Network only on request), edits (private folder chmod, undo / redo rebuild after an error), viewer `pick` (q\[3\])

## 0.31.15

### bug fix

- (1) QGIS 3D layers: `model3d.clean_ring` removes repeated vertices (1 mm), collinear vertices that continue in one direction and faces without area before the faces go to QGIS (the warning 'geometry's coordinates are too close to each other and simplification failed - skipping' of its tessellator); retraced bridge edges are kept
- (3) A lithology was listed only under the youngest unit where it occurs (sand of the Neogene appeared under the Quaternary); now `strat_sequence.units_of_litho` lists it under every unit, in the viewer legend (`units_of`), the 2D legend and the record legends (`legend.build`)

### changed

- (2) 3D viewer legend: the pillars 'Borehole' are not a rock and are left out

## 0.31.14

### changed

- messages like QGIS: critical ones (file cannot be read, settings file missing, contradictions of the stratigraphy, changed coordinate system after loading, warnings of the loading) in a yellow bar with a triangle and a cross above the tabs, the general ones in the message box of the Data tab
- opening a roll box of the Data tab without a chosen file says 'First choose a file.' (not while settings are loaded)
- 'Source in use:' is a plain heading
- Lithology tab: roll boxes 'Lithologies, colours and patterns' (open, table at least 300 px high), 'Stratigraphic sequence' and 'Stratigraphy in sections, models and legends' (folded)

## 0.31.13

### added

- line 'Source in use: CSV files / Excel workbook'
- Settings \> Interface: 'Numbers before the names of the tabs' (1. Data ... 6. Settings), off by default, also with the icons

### changed

- a red warning under the workbook when it has one sheet
- one shared group 'Coordinate system of the input' above the roll boxes (the mirrored copies are gone)
- 'input file' instead of 'CSV file' in the texts
- the column drop-downs of the Data tab in two columns

## 0.31.12

### minor fix

- review (Bandit-type patterns, XSS, CSRF, clickjacking, tabnabbing, HTTP, logic): fixed xlsx `_number_text` (ValueError for nan / inf cells; 17-digit noise like 0.30000000000000004 -\> 0.3) and the CSV delimiter handler that switched the source to CSV on a language change

## 0.31.11

### changed

- Data tab corrected: the roll box 'Import from CSV files' (open by default) holds the groups 'Boreholes CSV' (file, delimiter, coordinate system, UTM zone, columns) and 'Layers CSV' (file, delimiter, columns); the roll box 'Import from Excel workbook (.xlsx)' holds the workbook and the groups 'Boreholes sheet' and 'Layers sheet' (sheet, coordinate system, UTM zone, columns); Nothing lies outside the roll boxes any more; Each box has its own column drop-downs, the coordinate system / UTM zone is mirrored between the boxes

## 0.31.10

### changed

- Data tab: roll box 'Import from CSV files' (files and delimiters) and roll box 'Import from Excel workbook (.xlsx)' (workbook + sheet of the boreholes + sheet of the layers; opening one box folds the other and it feeds the tables)
- the column drop-downs of both tables ('Boreholes - columns', 'Layers - columns') are shared below them
- the message box is smaller (max 80 px)
- The settings file stores the path and sheet of the source in use

## 0.31.9

### minor fix

- one dip warning per borehole, Czech colour words with endings, thread cap of the bridge, busy guard, FIFO-safe edit file reading, NaN check before 3D export, SECTION\_STYLE defaults, layer visibility kept on viewer reload, unused constant removed)

### note (no change)

- not real: E741, B023, token in URL, file:// origin, clear\_cache, crossings tolerance, duplicate listeners

## 0.31.8

### added

- the tables can be read from an Excel workbook (.xlsx / .xlsm) as well as from CSV: the new module xlsx.py reads the sheets in pure Python (ZIP + XML of the standard library, no openpyxl needed; only values - the cached result of a formula, never the formula; shared / inline strings, sparse cells, blank rows skipped, numbers as the CSV export would show them); core.read\_table(path, ..., sheet=) accepts a workbook, so every later step (columns, CRS, warnings) is unchanged; In the Data tab each file group has the drop-down 'Excel sheet' (shown for a workbook instead of the CSV delimiter); choosing a workbook with two or more sheets in the boreholes group fills the layers group with the same file (sheet 1 = boreholes, sheet 2 = layers; both can be changed); the settings file keeps the sheet (files.\<key\>.sheet, checked); The workbook is untrusted data: the file, every unpacked part, the number of parts, rows, columns and the length of a cell are limited, a part with DOCTYPE / ENTITY is refused, nothing is executed, no external link is followed; defusedxml is used when installed (optional), else the standard parser (lint\_lite.py now honours a '# nosec' comment with the reason, like Bandit)

## 0.31.7

### changed

- the optional libraries for the division by stratigraphy: strat\_sequence.GroupIndex (the finest division = a key per unit + lithology, lookup tables to the coarser ones) and remap\_ids (the new id of every solid through one NumPy fancy-indexing step - deps.get('numpy'), so the switch in Settings and the one-time fallback message of deps.note\_fallback apply - or a plain list; the same result, tested both ways); relabel\_solids uses them; the model is kept as it was built (the finest division) so 'Apply the division to the open 3D model' now switches in every direction, also back to Stratigraphy + lithology (0.31.5 only forward)
- the table of the optional libraries names this use of NumPy

### note (no change)

- The order of the units stays the pure Python Kahn algorithm (strat\_sequence.auto\_order, no library: a library would only be a risk for a few hundred units)
- The visibility and the grouping in the viewer are dictionaries of unit ids in the page (no Python step)

## 0.31.6

### bug fix

- (1) 'Apply the division to the open 3D model' relied on a state that any 2D section or fence call overwrote (with another division the model was relabelled wrongly or refused): the state is now stored only by the builders of the full model and the fence model
- (2) polygons of an unknown age were dimmed by Dim unselected units: only polygons of a known unit are dimmed now

### minor fix

- (3) Uncover Quaternary hid the youngest unit when no cover was known: it now says so

### changed

- (4) the Lithology tab had one overlong group: the sequence (list, detail, move buttons) and 'Stratigraphy in sections, models and legends' (division, legend, dimming, names, correlation, apply to the open model) are two groups

### note (no change)

- Known and left: the colours and patterns of a divided model are lost from current\_patterns when another division is chosen before the viewer is opened again (the viewer keeps the colours it was given), unit data are not removed when a unit disappears from the data

## 0.31.5

### added

- (1) data of the stratigraphic units: code, colour and the flag Cover for the unit selected in the Stratigraphic sequence list (strat\_sequence.clean\_info, saved with the settings as strat\_info, checked on loading); the colour is used when the model is divided by stratigraphy only, the cover flag by Uncover Quaternary of the 3D viewer; (2) with the Bedrock slope switched on, the 2D section draws the boundary between the cover (flagged units, else the Quaternary) and the bedrock as a brown line named Bedrock surface, found from the position of the units in the sequence; (3) the button 'Apply the division to the open 3D model' switches a model built as Stratigraphy + lithology to Lithology only or Stratigraphy only without calculating the geometry again (strat\_sequence.relabel\_solids: NumPy np.unique when available, a dictionary otherwise, the same result)

## 0.31.4

### added

- (1) when no layer has a known age (the stratigraphy column holds names that are not periods), the order of the Stratigraphic sequence list is used as the age of the units in the 2D correlation and in the fence model (strat\_sequence.order\_ages: a synthetic age = position + 1, never the Quaternary 0; the input data are not changed), so that a younger unit is laid over an older one and does not cross it and the older ones end under it (the existing 'older surface' rules, with the Bedrock slope as before); it is not applied when some layers have a real age (check box 'Use the sequence as the age...')
- (2) the borehole profiles have a legend (it was only in the sedimentary records), both are built by the shared logs.\_legend\_block with unit headers
- (3) check box 'Legend: the whole project' for profiles and records

### changed

- (4) the fence model is divided by the chosen 'Divide the model and the section by'

### note (no change)

- Checked against the proposal file V 0.31.x: everything is delivered except what is listed here

## 0.31.3

### added

- the 3D viewer has the panel Stratigraphy (youngest first): every unit with a visibility check box and an opacity slider for all its lithologies, the buttons Uncover Quaternary (hides the cover units, those of Quaternary age) and Show all units; the legend on the canvas (and in Save PNG) lists the lithologies in the stratigraphic order under unit headers (scene key strat, viewer3d.clean\_strat); 2D section: Dim the units not selected in the list (the units selected in the Stratigraphic sequence list stay, the others are drawn at 18 % without hatch, for new sections), the option to name the units above and below every stratigraphic boundary of a borehole, the width of the boundary line, the legend in 1 - 3 columns and below the section instead of right of it (all on the Lithology tab)

### note (no change)

- Not done (still open): the sequence inside the correlation of the 2D section (pinching out, lateral change) and the automatic cover / bedrock boundary of Bedrock surface, the legend of the borehole profiles (they have none) and the choice of 'whole project' legend in the records, the division by stratigraphy for the fence model, profiles and the sections cut from the viewer, the numpy re-mapping when the division is switched (the model is rebuilt instead)

## 0.31.2

### added

- the shared legend description legend.LegendSpec / legend.build (pure Python): the items in the order of the stratigraphic sequence, a lithology under the header of the unit where it is youngest; used by the legend of the 2D section (also in its PNG / SVG / PDF export, it is part of the scene) and of the sedimentary records; the check box 'Legend: group the lithologies under their stratigraphic unit' (Lithology tab, saved with the settings) switches the headers off

### note (no change)

- Not yet done: the legend of the borehole profiles and of the 3D viewer canvas, a choice of columns and position of the legend, the whole-project legend option in the records, the sequence inside the correlation of the 2D section, the Group by stratigraphy tree of the 3D viewer, the Dim unselected stratigraphy filter and the named stratigraphic boundaries, numpy re-mapping

## 0.31.1

### added

- 'Divide the model and the section by' on the Lithology tab: Lithology only (as before), Stratigraphy only (all lithologies of a unit form one body, coloured by the ICS colour of the period) or Stratigraphy + lithology (keys like 'Quaternary - loess', colour and pattern of the lithology); used by the 2D section from boreholes and by the 3D full model (smooth and block), saved with the settings; the sequence list shows the number of layers and boreholes of every unit; the bodies of the Smooth layers full model are listed from the oldest unit to the youngest

### note (no change)

- Not yet done: use of the sequence inside the correlation of the 2D section and the Bedrock surface, the two-level Group by stratigraphy tree with the Quaternary uncovering in the 3D viewer, the Dim unselected stratigraphy filter and thicker named boundaries in the 2D section, the grouping for the fence model, profiles and 3D sections from the viewer

## 0.31.0

### added

- order of the stratigraphic units (youngest first): the new module strat\_sequence finds it automatically from the boreholes (a unit above another one is younger, units with known non-overlapping ages are ordered by age; Kahn's topological sort in pure Python, loops in contradicting data are reported), keeps the order set by the user when new data are loaded, and finds the places where a borehole contradicts it; the Lithology tab has the group Stratigraphic sequence (drag and drop, Move up, Move down, Sort automatically); the order is saved with the settings (key strat\_sequence, checked on loading), the data quality summary has the new category of units in the wrong order, and the legend of the 2D sections and of the sedimentary records lists the lithologies by the position of their youngest unit

## 0.30.14

### minor fix

- the 3D viewer hides itself when it is shown inside a frame (clickjacking)
- the style remarks of Flake8 (E127, E306, E114, E116) were corrected

### changed

- the replies of the local bridge carry X-Content-Type-Options nosniff, X-Frame-Options DENY, a Content-Security-Policy with frame-ancestors 'none' and Referrer-Policy no-referrer

### note (no change)

- Checked and found in order: no eval / exec / subprocess / pickle / weak hash / shell / network client in the code, the bridge listens only on 127.0.0.1 (HTTP on the loopback, no data leave the computer), the token is made with secrets and compared with hmac.compare\_digest, Host / Origin checks and the limit of parallel requests, no links with target \_blank or window.open (no tabnabbing), no iframe, every text put into the SVG is escaped, the Ruff B023 findings are closures called inside the same loop pass (no late binding in fact)

## 0.30.13

### added

- new warning when the S-JTSK coordinates of a borehole have mixed signs

### minor fix

- CSV cells beginning with a line feed are defused too
- the settings key log\_lines is never below 10
- the opacity of a saved section style defaults to 1.0 when missing
- quality.analyse sorts the layers itself and its docstring names the right key
- \_dem\_shift and the section series refuse a count that would overflow
- the object names of an OBJ / DXF export stay within 60 characters after the \_2 suffix, the coordinate system text cannot contain a line break
- the 3D viewer: the apostrophe is escaped in svEsc, no-referrer meta, the unique name of a section keeps the limit of 80 characters, a station range outside the base line has its own message
- use\_selected reads only the first selected feature
- FaultPanel.set\_faults tolerates missing keys
- texts longer than 1500 characters are never matched against the {} translation templates

### changed

- inner import of hashlib moved to the top, closure defaults in \_clip\_convex

### removed

- edit\_fault\_line lost the unused parameter zlim

### note (no change)

- Checked and NOT changed: the missing translations listed in the review exist in i18n\_cs.py, strat\_text is the chosen column of a profile (the age text of the CSV is not meant for it), a name cut to 256 characters already gives a warning, the typeof sec in the Escape handler cannot run before the end of the script, E731 / PLC0415 / C901 are not selected, repair\_solid with two components of one solid and the keyword order of the patterns are documented edge cases, the unused h1 of build\_boreholes is part of the call signature

## 0.30.12

### minor fix

- a label that must be shown and has no free place inside the page is pulled inside the bounds (section\_labels.declutter\_labels) instead of staying outside
- the numbers of a section-edit file must be JSON numbers (no strings like "1e5")
- the timer that offers the restoring of the autosaved edits belongs to the editor (dies with it)
- the autosave folder name without getuid() uses 'user'

### changed

- local variables named tr (view transform, coordinate transforms) renamed so that they do not shadow the translation function
- loop variables in age\_boundary\_lines and in the polygon labels renamed

## 0.30.11

### bug fix

- the local bridge no longer answers with Access-Control-Allow-Origin '\*' (only the origin that passed the check, 'null' for a file page) and takes at most 4 POST requests at a time (429 otherwise)
- the ray test of the solid checking (meshcheck) repeats a ray that passes an edge or a vertex in another direction (blocks on a regular grid) and lets the majority decide
- atomic\_open keeps the mode of the old file (0644 for a new one, not 0600)
- the viewer escapes the colour in the SVG of the 2D section, Escape during the picking of a section point only cancels the picking, the bounding box ignores an incomplete last triple of a borehole

### minor fix

- the label of a polygon (section\_labels.\_rect\_in) is also refused when an edge of the outline or of a hole crosses the label rectangle between the tested points
- \_clip\_strip does not divide by a zero dx
- a twisted non-convex quad of the 3D viewer gets the diagonal whose worse triangle is least wrong
- OBJ / DXF centring moves only X and Y (Z stays the real elevation, like in the viewer)
- DXF: unique layer names after the cut to 31 characters, comments with the coordinate system and the shift of the model
- CSV cells beginning with a tab, a carriage return or a space before = + - @ are defused
- the autosave folder must be a real private directory of this user (no symlink, no foreign owner)

### note (no change)

- Checked and NOT changed: the token in the URL (a deliberate compromise: a header would need a preflight), revokeObjectURL after 2 s, \_CollarIndex.nearest (raises ValueError for NaN, no endless loop), network\_solids limit (30000 columns is a hard limit, not a solid count), column\_solids, the lithology list of the section editor, duplicated Newell code (no change of behaviour), Ruff C901 / I001 (not selected), the translations of the messages (the templates are translated, not the filled-in text)

## 0.30.10

### added

- new warning when \|X\| \< \|Y\| in S-JTSK (columns X and Y probably swapped - this passes the check of the area of the Czech Republic and Slovakia in many places)

### bug fix

- Cleanup of the dialog disconnected the wrong slot (show instead of \_to\_front) so the signal stayed connected

### minor fix

- the log windows regenerate with the wait cursor
- the loader keeps at most 2000 warnings (a damaged CSV file)

### changed

- the 2D section tab is divided into three groups (Section line and corridor, Geometry and projection, Appearance and labels)

### removed

- the leftovers of the saved data quality report (the method, the file writers of quality.py, the texts)
- the hidden check boxes for the names of the units inside the polygons are no longer created (old settings files are still read)

### note (no change)

- the summary in the log of the Data tab stays
- Checked and NOT changed: the box 11.5-22.7 E / 47.7-51.2 N is only an advisory plausibility check, the processEvents() note of the review is speculative, C901 / E501 are not selected in the Ruff config and E741 has no finding

## 0.30.9

### bug fix

- the section line could be drawn when the QGIS project had no layer with points - the plugin now shows a message (and offers to add the loaded boreholes to the map) and does not start the drawing

### changed

- on the Data tab the buttons Load data and Add boreholes to map and the window with the warnings, and on the Borehole logs tab the buttons Create profiles and Create sedimentary records, are pinned to the bottom edge of the window (the rest of the tab scrolls)
- the project keeps the coordinate system given by QGIS (the 0.30.8 setting of the CRS of the data was removed)

## 0.30.8

### bug fix

- drawing the section line when the boreholes were loaded but not added to the map (empty map without a coordinate system gave a misleading CRS message) - the plugin now offers to add the boreholes, says when the map is empty and (0.30.9: the CRS setting was removed)

### changed

- the 2D sections cut out of the 3D model are drawn smoother (the facets of the cut are rounded by corner cutting, model3d.smooth\_rings; a boundary shared by two polygons is rounded once, so there are no gaps or overlaps; real corners and the ends of the section stay sharp) - in QGIS and in the preview of the 3D viewer

## 0.30.7

### changed

- the tabs have no numbers (Data, Lithology, Borehole logs, 2D section, 3D model, Settings; the tab 'Lithology (colour, grain size)' is now just Lithology)
- the explanation under the lithology table is behind a Help link next to the style template buttons
- in the borehole logs and sedimentary records the layers table is the button Export CSV next to Export PDF
- the button Create cross section of the 2D section tab is pinned to the bottom edge of the window (the rest of the tab scrolls)
- Save settings / Load settings moved to the Settings tab and ask for which tabs (several can be ticked) the settings are saved / loaded
- both lists of the 3D model tab (A fence model, B full model) start folded
- the text 'tab 3' etc. in the messages and the Czech texts now name the tab

### removed

- the Data quality report button was removed from the Data tab (the summary is still written to the log when the data are loaded)

## 0.30.6

### bug fix

- the plugin window still did not open in 0.30.5 (same error in tab 4): the loop `for w in (sp_off, sp_gap, sp_dash)` in \_tab\_2d rebound the local variable w that held the widget of the tab, so the widget was deleted together with its layout; the loop variable is renamed; a test checks that no *tab*\* method rebinds w

## 0.30.5

### bug fix

- the plugin window did not open (RuntimeError: wrapped C/C++ object of type QVBoxLayout has been deleted in tab 4): the new check box of the corridor shared the name chk\_corr with the check box of the correlation; renamed (chk\_corridor); a test now looks for widget attributes made twice in one method

## 0.30.4

### added

- card '2D sections' at the top of the external 3D viewer - a section of the list (or the current line) can be shown IN THE VIEWER (the model is cut in QGIS, the polygons come back through the local bridge: POST /api/preview-section, drawn as SVG with the boreholes and the legend, vertical exaggeration, Save SVG) or sent to QGIS as before; the choice is remembered

### bug fix

- a 2D section cut from the 3D model no longer ends with UnboundLocalError 'flines' (the polygons of the cut were not taken over; since 0.30.1)

### removed

- the names of the geological units are no longer written into the polygons of the 2D sections (the names are only in the legend; the option was removed, old settings files are still read)

## 0.30.3

### added

- (1) the corridor of the section line (maximum distance) and the boreholes of the section are shown in the QGIS map - green used, orange used with a dashed outline, grey left out by the minimum spacing (core.classify\_corridor; switch in tab 4); (2) preview of the paper sheet (A4 / A3, landscape / portrait) as a dashed frame of true size over the 2D section, with the note whether the drawing fits (never part of the exports; saved with the section settings); (3) style templates: Save / Load style template in tab 2 keep only the colours, grain sizes and patterns of the lithologies (config.dump\_style / load\_style / match\_style); (4) the borehole logs have the layers table (CSV) with depths, thicknesses, lithology, description and stratigraphy (SVG / PDF / PNG export of the logs was already there); (5) autosave of the section edits (QGIS profile folder, restore offered when the same section is opened again, removed when the edits are saved); (6) the 3D viewer switches English / Czech by itself (both texts are in the file; faults, sections and views are kept); (7) Prepared 2D sections: filter by name, show / hide all planes, tables (CSV) of the sections (start and end coordinates, elevations) and of the faults; the right panel of the 3D viewer is grouped into four foldable groups (Model and view, 2D sections, Faults and boreholes, Navigation / language / export) with Open all / Fold all, remembered in the browser

### changed

- Renamed: 0.31.0 is now 0.30.2

## 0.30.2

### added

- Data quality report (button in tab 1, quality.py): boreholes without layers, layers with zero / negative thickness, overlaps, gaps, first layer not at the surface, layers deeper than the total depth, layers without lithology or stratigraphy and the loader warnings, saved as .txt or .csv (formula-like cells are defused), a summary is also written to the log; test of the completeness of the Czech texts

### bug fix

- Fixes after a review of 0.30.1: the section files are checked on the OPEN file (no gap between the check and the read; a pipe does not block)
- the section editor cannot divide by a zero vertical scale

### minor fix

- a polygon face with a collinear corner is no longer reported as degenerate and faces without area are dropped by the repair
- the legend of the borehole records has only lithologies with a visible area
- texts of the borehole logs (Legend, grain sizes, azimuth / inclination) are translated
- viewer: 'Top at the model surface' translated, the surface-height cache drops its oldest entry instead of clearing, a camera state is compared with a tolerance for the Z scale

### note (no change)

- Checked and NOT changed (the finding was wrong): \_CollarIndex.nearest ends correctly, the CSP of the viewer is relaxed for the bridge port, E731 is not selected in the Ruff config

## 0.30.1

### added

- review fixes of 0.30.0: the geometry check reports a solid with fewer than 4 faces as an error and shows the z range of every problem solid

### minor fix

- the repair no longer gives up on ALL holes when two holes meet at one vertex (only the loops through that vertex are left to the user)
- with shapely repeated points of a section line are dropped before the intersection (as in the Python loop)
- the section window comes to the front again after the line drawing is aborted
- the log of tab 4 is no longer limited to 90 px
- the geometry dialog has Repair as the default button
- the vertical scale spin box is disabled while the horizontal scale is Auto
- Czech texts of the section editor tools and link messages, of 'layers' and of the wireframe note in the 3D viewer
- the surface-height cache of the viewer uses a rounded key

### changed

- OBJ + MTL are written together (an error leaves neither changed)

## 0.30.0

### added

- quality of the geometry of the 3D solids - meshcheck.py checks every solid (watertight: open edges, edges shared by more than two faces, flipped faces, degenerate and duplicate faces, orientation and volume, Euler number), the neighbouring solids (overlaps, gaps and seams), and can repair them (close vertices welded, faces without area and duplicates removed, orientation made consistent and outward, holes that are a closed ring of edges capped); before an export or the cutting of sections the plugin shows a report with Continue / Repair and continue / Cancel (switch in the 3D tab)
- Optional SciPy (cKDTree: welding, near vertices) and trimesh (second opinion on watertight, orientation, volume) with the pure Python edge topology as the fallback; New deps.py = one registry of the optional libraries (numpy, scipy, shapely, trimesh, pandas, matplotlib; availability is tested without importing them; per-library fallback)
- tab 6 Settings shows a table 'Optional acceleration libraries' (In use / Pure Python fallback / Not installed); Audit of 0.29.3 (Ruff, Flake8, Bandit rules S, lint\_lite, manual review): no new findings

### minor fix

- label decluttering got a grid index (thousands of fixed labels no longer slow it)

### changed

- accel.py is now a thin facade

## 0.29.3

### added

- optional NumPy and shapely - a batch of sections (a series, a checked list) cuts the 3D model with the vertices of the solids prepared ONCE (model3d.SolidIndex, section\_polygons\_batch; solids outside the piece of the section line are skipped, the same sections as before) and the crossings of the sections (tie-lines) are found exactly with shapely 2 (STRtree)
- without them, or after an error, the pure Python code does the same

### bug fix

- review fixes: the cache of correlation polygons now also depends on the scale, exaggeration and extent of the section (after changing the print scale in the section window Regenerate could bring back the polygons of the old scale) and on the curvature / roundness / dip / bedrock settings

### minor fix

- the settings file is read only when it is a regular file
- SectionBridge.token\_ok rejects a non-text token
- the bridge refuses an incomplete request body
- ProjectSections.write reads the stored names once
- faults between boreholes cannot divide by zero
- pattern icons have a size of at least 1 px

### changed

- edits.from\_json lost a needless wrapper

## 0.29.2

### added

- cartography of the 2D sections - labels of boreholes, elevations, tie-lines and faults are moved apart so they do not overlap (leader lines for the moved ones), the name of the geological unit is written INTO every big enough polygon (repeated along a long one, a thin layer gets a callout), an exact print scale 1 : N (horizontal and vertical scale recalculate the vertical exaggeration; PDF / SVG export has the true size on paper), the legend lists only the lithologies present in the section, the settings of one section (scale, labels, legend, faults, edits) can be saved to the QGIS project and restored; sections cut from the 3D model: fault lines can be hidden, renamed, re-dipped and moved, and the polygons can be correlated from the boreholes of the corridor (correlation links and faults between boreholes editable) - the 0.29.0 limitation is gone; New: section\_labels.py

## 0.29.1

### added

- several 2D sections from the 3D model - the viewer has a list of prepared sections (panel 'Prepared 2D sections': add the current line, update, rename, delete, show / hide the plane in the scene, tick the sections to send, export / import the list to a JSON file \*.sections3d.json like the faults); series of sections made from the current line: parallel (offsets from - to with a spacing, positive = left of A -\> B) or across (sections at right angles to the line, every spacing metres from A, given length), model3d.section\_series (the viewer uses the same algorithm, checked against it); 'Send checked sections to QGIS' (POST /api/create-sections of the local bridge, or the file with Download checked sections and, in QGIS tab 4, Load section from 3D viewer..., which now reads the list as well as a single section) opens every section in its own 2D section window (asks above 8 windows) or exports them all to PNG / SVG / PDF files in a chosen folder (never overwriting a file; core-free writers write\_scene\_png / svg / pdf); crossing sections are marked in every 2D section by a dashed vertical tie-line with the name of the crossing section and its station (model3d.section\_crossings; switch in the viewer, check box in the section window); viewer3d.validate\_sections\_request / parse\_sections\_json / load\_sections\_file (schema borehole\_sections.sections3d, up to 100 sections, unique names); the list survives a restored WebGL context; Czech texts

## 0.29.0

### added

- 2D sections cut out of the 3D model in the own 3D viewer - the panel 'Create 2D section' of the viewer defines a vertical plane by clicks on the model surface (also a broken line), by two boreholes, by centre + azimuth + length, or from the current Section plane (cut); settings: name, corridor (buffer) for the projected boreholes, the model to cut (Full model / Fence model / visible ones), include the visible Faults, add the line to the QGIS map; the preview in the scene shows the translucent plane with A -\> B, the corridor lines, the intersections with the bodies and the boreholes that will be projected; 'Send section to QGIS' posts the definition to a local HTTP bridge (127.0.0.1, random port, random token per viewer file, text/plain POST /api/create-section, size limit, Host check, strict JSON schema) and QGIS cuts the model of the session (model3d.section\_polygons: closed solids x vertical plane per segment, perturbation rule so that the cuts are always closed loops, NumPy prefilter with an identical result, polygons in station x elevation, top edge = the terrain of the model) and opens it in the normal 2D section window (colours of the viewer, FGDC patterns, vertical scale, all editing tools, Undo / Redo, export PNG / SVG / PDF); boreholes in the corridor are projected (inclined ones too, dashed outline off the line); the faults of the viewer become fault lines with the apparent dip (model3d.fault\_section\_lines, apparent\_dip); fallback when the browser or a firewall blocks the bridge: 'Download section file' (\*.section3d.json) and, in tab 4, 'Load section from 3D viewer...'; core.build\_section\_scene(..., ext=) / core.section\_ext; viewer3d.validate\_section\_request / load\_section\_file; viewer3d\_window.SectionBridge; Czech texts of all of it

## 0.28.2

### added

- tests for CSV reading
- Take selected boreholes from the map is now 'Fill the lists from the selection in the map': it also looks at a layer called Boreholes and at the active layer and says why nothing was taken

### minor fix

- \_bridge\_holes takes the candidate pairs from a heap (same result, no full sort), edits.from\_json refuses a boundary shift above 10 km, renamed local names that shadowed others (settings, progress, mid), a long message line wrapped
- SectionLineTool.abort\_silently() instead of writing its private flag, \_leave\_map guarded against a deleted canvas, narrower exceptions in \_plugin\_version / \_apply\_language / accel.numpy\_module, patterns.boost\_lines is public (old name kept), math.isfinite instead of a == a, section editor shortcuts only inside the section window, '# nosec B108' where the temp directory is verified, the PNG export of the viewer translates the legend title

### changed

- dev tools: run\_checks / tests unpack the zip safely and clean up, closed files in check\_names / lint\_lite
- 0.28.2 - fixed: 3D viewer - hatching on steep walls was projected by the smoothed normal and so stretched (it uses the normal of the face again)
- the label 'Delimiter' of tab 1 is 'CSV Delimiter' ('CSV Oddělovač')
- the tab titles are translated when the language is changed
- the plugin windows have a minimize button

### removed

- removed from the repository: dev\_tools/make\_soil\_dirt\_tiles.py (the tiles 901 and 902 are kept as PNG)

## 0.28.0

### added

- own 3D viewer - a toolbar over the model with icon buttons of the views (fit, 3D, above, below, S, N, E, W), 'Model background color' (Light grey / White / Dark / any colour, with a gradient; the labels, grid and panel follow its brightness), a legend on the model (also in the saved PNG)
- optional NumPy accelerator (accel.py) for the Blocks full model with an exactly equal result and a safe fallback to pure Python, switch in the 3D tab
- export of the 3D models to OBJ (+ MTL) and DXF (export3d.py)
- Save settings / Load settings (config.py: the files, columns, all settings of the tabs, colours, grain sizes and patterns of the lithologies; a damaged file is refused).  3D viewer: smoothed normals (Shading: Smooth / Flat; sharp corners of blocks and faults stay sharp), hemisphere light, soft specular (Specular slider, harder rocks and coal shine more), depth shading, a smooth blend of the plan and wall hatching, Pattern strength and Soft fill, Unit outlines vs Mesh wireframe, highlight of the selected layers, Dim unselected layers, layer filter / sorting / invert selection, borehole list with filter, depth, highlight and Focus, label size, label decluttering, saved camera views (browser storage + JSON export / import), Back view, smooth camera transitions, zoom towards the cursor, Navigation (sensitivity, invert vertical rotation), keys and clickable axes, faster picking, chunks by model size, start values from SCENE.defaults (for the 6. Settings tab)
- 2D sections: NumPy accelerated point-in-polygon, stratigraphic boundary lines and top envelope (equal result, safe fallback), progress + Cancel while a section is built, fast mode for very large sections (core.set\_fast\_large\_sections), bounding-box pre-filters of the section editor
- 3D models: bucket index of the boreholes in the grid and full model (equal result), QGIS 3D material with a soft specular
- tests/test\_speedups.py
- also in 0.28.0: tab '6
- Settings' - language English / Czech (remembered in the QGIS profile, used by the plugin windows and by the 3D viewer: i18n.py, i18n\_cs.py, qt\_i18n.py, settings.py), start values of the 3D viewer, icons on the tabs
- estimate of the size of the full model before it is made (with a confirmation when it is large)
- warnings at load: first layer below the surface, layers without stratigraphy, overlaps and gaps (at most 5 per borehole)
- 2D section: label level Full / Compact / Minimal, one opacity for the fill and the hatching
- tab 5: one list of lithologies for both viewers with a filter and Invert selection (the plugin's viewer takes the hidden ones when it is opened)
- thin wedges: the probe of the stratigraphic boundary stays inside the layer
- 3D viewer: ambient occlusion (SSAO) with Strength and Radius

## 0.27.24

### removed

- cleanup (no change of behaviour): three functions that nothing called were removed - core.utm\_authid\_for (a thin wrapper of utm\_authid\_and\_note), core.fence\_secant (replaced by \_fence\_secant\_inclined) and SectionEditor.\_x\_y (the inverse of \_d\_z, never used)

## 0.27.23

### bug fix

- the QGIS 3D layers made so far are removed also when the creation fails with an error, not only when it is cancelled

### minor fix

- a failed preparation of the web viewer no longer says that the viewer was opened
- the edits go back to the last good state when the rebuild of the section raises an exception

### changed

- stabilization (no new feature): the logic was moved into small testable pieces (edits.EditHistory, edits.write\_text\_atomic, utils.snapshot\_stores / restore\_stores) without a change of behaviour

## 0.27.22

### added

- a window with the progress (step, elapsed and remaining time) and a Cancel button while a 3D model is made (fence model, full model, QGIS 3D layers, preparation of the web viewer); Cancel throws away the unfinished model - the QGIS 3D layers made so far are removed, no viewer is opened and the earlier models stay; the model code reports its progress through core.progress()

### minor fix

- dead 3D layers (deleted in QGIS) are forgotten in the list of lithologies, which hides when it is empty
- the layers file with a borehole name differing only in the case of the letters says so in the warning
- LogViewer.regenerate redraws the log
- 3D viewer: the fault option in the X / Y mode says Top at the model surface (terrain)

## 0.27.21

### changed

- 3D viewer: lithologic textures of the full model are drawn from above (horizontally, one direction, also on the undersides) on every surface that is not steep, so they no longer turn with the bends of curved surfaces
- the side panel has the Models check boxes above View and all its sections fold away (rarely used ones start folded)
- plugin tab 3D model: heading Models under Common settings, the list of lithologies in the 3D models appears only when it has content
- Borehole profiles: the Stratigraphy column shows the text of the column chosen in the side panel as it is written in the CSV file (by default the column Stratigraphy, otherwise the nearest column by name)
- Sedimentary record: the legend has no grain size in brackets

## 0.27.20

### changed

- code quality (checked with a Pyflakes / Flake8 / Ruff / Bandit-like check; no finding of Bandit): unused imports removed from section\_editor.py, ambiguous variable name l renamed in edits.py, exceptions re-raised with 'from' in the CSV reader, unused loop variables marked, lines longer than 120 characters wrapped
- no change of behaviour

## 0.27.19

### bug fix

- lithologic textures in the 3D viewer were far too large (one tile was a square of about 15 percent of the model width, so a thin layer showed a piece of one motif) - a tile is now about 1/20 of the model width and on walls its height follows the vertical scale, so the pattern is undistorted at any vertical scale, like in the 2D sections

### minor fix

- the thin lines of the tiles get the same extra opacity as in 2D, so they stay visible when shrunk; the Texture size slider still changes the size from 20 to 400 percent

## 0.27.18

### bug fix

- the pattern colour helpers (line\_is\_light, \_recolor, LIGHT\_LINE) were missing in patterns.py since 0.27.15, so drawing any lithologic pattern ended with a NameError - restored

### minor fix

- the message about too many cells of the smooth model shows the limit (a missing f before the text)
- section edits: an unknown state of a forced link is refused, a lens with the tips in reverse order is turned the right way, apply\_shift tolerates a contact of less than two points
- 3D viewer: the texture filter without tiles, a clearer name in the copy of a fault

## 0.27.17

### changed

- 3D model tab: the groups A) Fence model and B) Full model fold away (opening one folds the other, only A) is open at first)

### removed

- the option 'Coordinates are given without minus sign' was removed from the Data tab - S-JTSK coordinates are made negative automatically (EPSG:5514 has both coordinates negative everywhere, so a positive value is only a missing sign); the log reports how many boreholes got the sign

## 0.27.16

### bug fix

- the columns X, Y (also E / N, lon / lat) and Layer to \[m\] are preselected on the Data tab when the heading of the CSV column contains the wanted word (e.g. 'X (northing, latitude)', 'Layer to \[m\]'); until now the short keywords (x, y, to, do, e, n) matched only a column that was named exactly so and the first column was taken

## 0.27.15

### minor fix

- names of boreholes and lithologies lose control characters (a saved file of section edits could not be loaded again)
- the section edits are written through a new unpredictably named file in the same folder
- undo history of the section editor is limited to 100 steps
- 3D viewer: the cache of surface heights under a dragged fault is limited
- 3D layers report a provider that refuses the features
- a damaged age of a layer no longer breaks the stratigraphic column colours
- the preview of a CSV file reads as many characters as bytes

### changed

- all pattern tiles are black now (901 soil and 902 dirt were light) - the light variant for dark colours is made by the plugin from them
- only the file made by the plugin is opened in the web browser
- pattern cache is LRU

### removed

- the unused functions with\_faults and sanitize\_faults

## 0.27.14

### changed

- lithologic patterns have two colour variants - black lines (as in the FGDC standard), or pale cream ones on a dark colour of the lithology (coal, soil, dirt, peat, dark clay...); the variant is chosen automatically from the luminance of the lithology colour, the same in the 2D sections, borehole logs, legends and the 3D viewer; the tiles 901 (soil) and 902 (dirt) follow the same rule instead of always having light lines; README corrected

## 0.27.13

### added

- 3D viewer, panel Faults - Export faults / Import faults (JSON file), so faults added in a web browser are not lost with the tab and can be carried to another model

### changed

- removing the overlaps of 2D section polygons subtracts only the neighbouring polygons (much faster for long sections)
- README corrected

### removed

- the unused embedded 3D window (Viewer3DWindow, QtWebEngine code) - the viewer opens in the web browser as before

## 0.27.12

### bug fix

- closing the section window after Regenerate no longer touches a deleted scene (and frees the new one)
- duplicate borehole names keep the first borehole instead of mixing the layers of both
- NaN / Inf from a DEM is treated as NoData in the 3D fill

### minor fix

- fixes before the stable release: export to SVG / PDF always ends the painter
- Esc / \[X\] of the main dialog during line drawing no longer re-opens it
- wait cursor while a section is built
- the field 'name' of the Boreholes layer is 256 characters long
- patterns: painter always ended
- 3D window: atomic Save as HTML

### changed

- start-up cleanup of old viewer files is delayed by 5 s
- changelog in metadata.txt shortened (full history in CHANGELOG.md)
- experimental=False

### removed

- development script removed from the package

## 0.27.11

### changed

- hardening: edit files are read like the CSV tables (regular file, at most 5 MB, UTF-8) and saved atomically (a temporary file, then replace)

## 0.27.10

### minor fix

- 3D window - Save as HTML / Open in browser go on after 4 s when the page does not answer, warnings of the page go to the QGIS log, link checks
- faults survive a lost WebGL context in sessionStorage (not window.name)
- a failed edit restores the section without a second error message
- Ctrl+Z / Ctrl+Y / Delete only act when the focus is in the section view or in a button of the edit panel
- edit files reject nonsensical layer depths
- the point layer of the boreholes warns when it cannot be filled
- the number of ticks of a ruler is limited
- the painter of the pattern icons is always ended

### removed

- the unused swap option of build\_boreholes was removed

## 0.27.9

### bug fix

- Unload runs every step on its own
- 3D: fault coordinates fall back to the model centre, picking buffer checked, no wall removed inside one body, colours always #rrggbb

### minor fix

- section / log windows are deleted when closed (with their scene)
- closing or replacing the project clears the borehole layer and the section line
- late-bound dialog reference in the plugin is dropped when the dialog is destroyed
- no modal dialog during a lens drag
- pattern bitmaps cache is limited
- short keywords (coal, peat, till, tuf, fill, dirt) match only at the start of a word
- correlation of huge columns is bounded
- empty section gives a clear message
- zero-width fault / zigzag guards
- strat regexes cached

## 0.27.8

### bug fix

- inclined boreholes are correlated by elevation (not by length along the hole)
- stratigraphic inversion also across gaps and unknown ages
- section edits use the faults of the last Regenerate

### minor fix

- jurassic (jursky) recognised
- very long words in the age column are skipped
- layer names cut at the same length as borehole names are counted
- empty column names are not kept
- zero-thickness layers in a split
- Ctrl+Z / Ctrl+Y / Delete leave the text fields alone and work only in the active window
- edit files: limits and stricter checks
- light pattern lines (901, 902) are no longer turned white
- long words in the logs are split
- the 3D window ignores a late answer of an older load
- SVG export leaves no empty file
- the section window comes to the front after the line is drawn

### changed

- moved boundaries keep the original vertices

## 0.27.7

### added

- patterns 903-909 (fill, rubble, organic clay, weathered rock, eluvium, colluvium / deluvium, alluvium) and default colours and patterns for 28 more rocks (marl, loess, till, breccia, shale, slate, chalk, gypsum, dolomite, basalt, tuff, quartzite, schist, rubble, eluvium, colluvium, alluvium, weathered rock, organic clay, sandy gravel...)

### minor fix

- rock names in Czech are recognised (křída, čedič, kvarcit...)

## 0.27.6

### added

- new patterns 901 soil / humus and 902 dirt (not in FGDC), arkose gets 607, soil and dirt get 901 and 902

### changed

- tab 2 - a colour in the lithology name (green clay, cerveny jil...) is the default colour, otherwise defaults: sand, sandstone, coal, conglomerate, arkose, clay, soil, dirt

### removed

- tab 1 - the option to swap the coordinate columns was removed

## 0.27.5

### bug fix

- a one-layer cover (soil / humus) no longer fills a wedge under the thicker cover of the neighbouring borehole

### changed

- section window: Regenerate section button is in the bottom row, the note on the mouse follows the Export buttons, the New lens box was removed (lithology and thickness are asked after drawing a lens)

## 0.27.4

### bug fix

- Merge neighbouring layers of the same lithology joins only layers of the same lithology AND the same age (never across ages)

### minor fix

- polygons that only almost touch (hairline gap) are joined too

## 0.27.3

### bug fix

- the outlines inside one lithology are removed only with Merge neighbouring layers of the same lithology (hairline holes are closed)

### changed

- narrower editing panel and the window as in 0.27.1

## 0.27.2

### changed

- 2D section: with Merge neighbouring layers of the same lithology no outline runs through a lithology any more (touching polygons of the same lithology and age are drawn as one shape)
- the section window with the editing panel is wider (up to 97 % of the screen) and the panel has room for all controls
- the editing tools are in two rows

## 0.27.1

### bug fix

- section editing - boundary search also across a thin sliver, repeated moves of a boundary no longer add vertices, a moved boundary never crosses its neighbours, degenerate lenses are skipped, strict validation of loaded edit files (NaN, types, lens thickness), Delete key does not act while a field is edited, selection highlight follows the links, Lock / Remove buttons enable only when usable

### minor fix

- holes of a polygon that cannot see the outline yet are joined after the others
- DEM sampling catches only expected errors
- ruler labels of the logs match the measured width
- 3D: walls between blocks with 5+ vertices are removed, fault top outside the model takes the highest vertex, fault names cannot break the file markers, faults are carried to a NEW file, smooth model respects the distance of the whole inclined borehole, skipped triangulation points are logged

## 0.27.0

### added

- interactive editing of the 2D section (panel Edit section in the section window): drag a layer boundary up or down (smooth bulge, fixed at the boreholes), make, remove, restore, lock and unlock correlation links between neighbouring boreholes (links are drawn as lines; Lock all / Unlock all), suppress or restore the lens of a layer, draw and delete lenses by hand, Undo / Redo (Ctrl+Z, Ctrl+Y), Reset edits, Save / Load edits (JSON); the edits survive Regenerate section; new modules edits.py and section\_editor.py

## 0.26.8

### changed

- S-JTSK axis labels in tab 1 are X (northing, latitude) and Y (easting, longitude)
- tab 2: compact table rows and a search line above the list of lithologic patterns (filters by code or name)

## 0.26.7

### minor fix

- minor bug fixes

## 0.26.6

### added

- uncertain stratigraphy with trailing ? or \* (kreda?, trias??) is recognised

### bug fix

- data in degrees / Web Mercator are checked after the transformation (UTM easting / northing range, distance from the central meridian over 9 deg, boreholes in the other hemisphere) and polar outliers do not move the centre
- an inclined borehole on a broken section line is projected point by point (d\_at / s\_at), signed\_offset uses the normal of the first segment at a 180 deg turn

### minor fix

- layers with a negative top are rejected
- a DEM that covers no borehole is reported
- log profiles and records draw the part of a borehole below the last layer as an empty column, the axis caption of the records no longer overlaps the first name
- node cache of the 3D grid uses 1 micrometre keys
- the diagnostic WebGL 1 context is released
- plugin unload stops the timers and removes all temporary files

### changed

- the open 3D window keeps the user faults when a new model is loaded

## 0.26.5

### bug fix

- fallback to another NAD83 realization / datum is reported in the warnings
- viewer: lookAt and the pan use safe camera axes in the top view, 24 height-axis labels, a duplicated fault in X,Y mode is shifted, fault X / Y are applied on change

### minor fix

- S-JTSK: warnings for positive coordinates without the minus option and for mixed signs
- UTM easting range widened to 0-1000000 m (overlap of zones)
- the centre of degrees / Web Mercator data is computed without a second transformation (polar limit from the coordinates)
- the name of a UTM system is matched with re.match (a suffix after the name is allowed)
- taper polygons: no division by zero for a zero-length wedge
- total depth 0 is reported
- read\_table opens the file first and checks the descriptor (no TOCTOU)
- loading a file without a valid borehole keeps the previous data
- the map layer id is reset when new data are loaded
- Regenerate section reads the current colours and patterns
- log extent includes the total depth of the borehole
- log windows keep the height of their side panel
- \_marker\_radius steps towards the middle of the axis
- pattern preview rows of the lithology table are 42 px high
- the section-line rubber band is released with deleteLater
- the column list of the log windows matches tab 1
- the log header says incl (deviation from vertical) instead of dip
- 3D viewer window: save\_html reads its path before the dialog, dispose gives the view a new page, the profile has no C++ parent, WebEngine import errors (OSError, SystemError) are caught, loadFinished(False) of a replaced file is ignored
- larger super-triangle of the Delaunay triangulation
- NaN from the DEM is NoData

### changed

- grid\_model keeps cells near the trace of an inclined borehole

## 0.26.4

### bug fix

- the section line is removed when new data are loaded (it was in the CRS of the previous data)
- the column names of the layers file are replaced only after build\_boreholes succeeded

### minor fix

- the Regenerate button of the log windows is disabled when the data are reloaded
- \_set\_line rejects NaN/inf coordinates
- SVG and PDF export check that the scene size is finite
- the column drop-downs are cleared when a file cannot be read
- Reopen 3D viewer checks that the QGIS 3D layers still exist in the project
- \_DATA\_CRS is changed only when at least one borehole was loaded
- boreholes beyond latitude 84 N / 80 S (outside UTM) are skipped with a warning
- transform context used in \_marker\_radius

## 0.26.3

### bug fix

- the working CRS is verified to be a valid metric (non-geographic) system before the data are used

### minor fix

- Bandit B103 (nosec with reason), B110 (contextlib.suppress) and B112 (logged skip)
- memory layers (Boreholes, 3D lithology layers) get their CRS through setCrs(QgsCoordinateReferenceSystem) instead of crs= in the URI
- atexit cleanup is registered once and unregistered in stop\_timers() (re-registered when the plugin is used again)
- colours with an alpha channel (r, g, b, a) are accepted
- finiteness of the 3D coordinates is checked per component (no overflow of x + y + z)

## 0.26.2

### bug fix

- the dashed-outline threshold "auto" is measured in the working CRS of the boreholes (metres), not in the units of the project CRS (degrees / Web Mercator)
- a change of the coordinate system settings after Load data is reported and blocks further steps until the data are loaded again

### minor fix

- NAD83(HARN) UTM zone list contains only existing zones (combo box of valid zones for every UTM entry)
- the UTM zone of data near the antimeridian uses a circular mean of the longitude
- UTM coordinates outside easting 100000-900000 m / northing 0-10000000 m and S-JTSK beyond 3 million m are skipped with a warning
- S-JTSK axis labels (southing / westing, Krovak X / Y)
- named UTM systems are found also when PROJ adds a realization or epoch to the datum name
- no false 'gap' warnings for layers nested in a thicker layer (running bottom)
- ear clipping tolerances follow the size of the polygon
- the ruler label width of the sedimentary record is measured from the formatted values
- the faults placeholder in the viewer uses paired markers /*FAULTS\_JSON\_START*/../*FAULTS\_JSON\_END*/ (no dependence on line breaks)
- blob: navigation is refused in the embedded 3D viewer

## 0.26.1

### added

- NAD83 and its variants (NAD83, HARN, NSRS2007, 2011, CSRS), UTM (WGS84 zones 1-60 N/S, NAD83 zones 1-23N, NAD83(CSRS) 7-22N, NAD83(2011) 10-19N, NAD83(HARN) 4-19N, ETRS89 zones 28-38N) and Web Mercator (EPSG:3857) in the list of coordinate systems; degrees and Web Mercator cannot give distances in metres, so for them the plugin works in the UTM zone of the boreholes and the project keeps the CRS of the file; the check for the Czech Republic is made for S-JTSK only; NAD83(CSRS), NAD83(2011) and NAD83(HARN) UTM zones (HARN only 4N, 5N, 10N-19N; the codes are checked by name in QGIS, the search is limited to the blocks of these systems)

### bug fix

- the viewer file is written to a private folder (\~/.borehole\_sections\_tmp, mode 0700) wherever the temp directory is shared (Linux /tmp), old files of earlier versions are removed from the shared temp directory
- layers thinner than the vertical step are no longer skipped in smooth\_model, fill\_smooth and the block fill (extra samples in the middle of the layers of the nearby boreholes / of the polygons of the sections)
- the bottom of the filled volume follows the terrain offset of the panels when a DEM is used
- smooth\_model also considers inclined boreholes whose collar is farther than the candidates
- the filled volume uses \_section\_refs, the nodes of fill\_smooth have one shared position, fill\_smooth ignores boreholes less than 1 m apart, the block fill respects the remaining max\_solids quota

### minor fix

- with\_faults can be applied repeatedly
- saving the 3D viewer or its image asks before replacing a file whose name got the suffix added
- the deletion timers of files given to the browser are stopped when the plugin is unloaded
- borehole and lithology names are cut to 256 characters

### changed

- coordinates are no longer converted to S-JTSK - the boreholes, the Boreholes layer, the 2D sections and the 3D layers use the coordinate system of the CSV file (a projected system is used as it is); the QGIS project gets the CRS of the CSV file when the boreholes are added to the map (option can be switched off)
- geographic NAD83(CSRS/2011/HARN) data are converted to the UTM of the same realization
- Web Mercator coordinates are limited to +-20037508.35 m
- 3D models: centroid of the filled columns is area-weighted, the in-circle test of the Delaunay triangulation has a relative tolerance, boreholes less than 1 m apart are dropped in neighbour\_edges and fill\_between\_sections, \_dem\_shift of a zero-length panel returns None, a zero-thickness solid has outward walls, densified edges and their reverse give identical points
- one table STRATIGRAPHY (names, labels, colours) in core.py
- patterns.py no longer imports core

## 0.26.0

### added

- added support for other coordinate systems: Web Mercator (Pseudo-Mectator), NAD83, NAD83 (HARN), NAD83(NSRS2007), NAD83(2011), NAD83(CSRS) and their projections with UTM zones

## 0.25.3

### bug fix

- Security fixes for the 3D viewer (temporary directory), corrections to model calculations (grid\_model database, borehole bridges, degenerate triangles) and a number of improvements to the WebGL viewer (textures, lighting, zoom slider, sorting of transparent layers and breaks)

## 0.25.2

### bug fix

- profile header lines no longer overlap and the sediment record shows the dip of inclined holes
- vertex merging uses the nearest vertex and faces met an odd number of times keep one copy

### minor fix

- rulers of the sediment record keep their distance for long altitudes and the legend wraps long descriptions
- thin hatching lines keep their contrast
- pattern code is validated in tile\_path
- 3D viewer: no black pixels from degenerate triangles, hatching independent of the vertical scale, fault planes and edges sorted correctly with transparent layers, the page is rebuilt after a restored WebGL context (faults are kept), camera distance follows the vertical scale, fault name can be cleared while typing
- walls on both sides of hole bridges are not generated
- ear clipping drops a collinear last triangle
- 3D window survives a failed or repeated dispose, keeps a reference to its page and hardens the web settings
- viewer files are made in a private folder when TEMP is shared and removed 15 s after the browser got them at exit
- duplicate boreholes are dropped in the grid model
- invalid total depth is reported
- unused argument removed

## 0.25.1

### bug fix

- fence panels get the panel thickness explicitly (outward normals of zero-width wedges)
- scale NaN/inf and empty borehole lists in the logs
- \*.tsv in the file filter

### minor fix

- changelog written with real line breaks
- export from the 3D window (Save as HTML / Open in web browser) checks that the viewer file still exists after the faults are read
- dynamic imports catch only ImportError / AttributeError / RuntimeError and log the reason
- grid model: the Quaternary base g - qt is kept when cover and bedrock have the same lithology and the column ends in the cover
- warped quadrilaterals of smooth solids are split along the shorter diagonal
- edge buffers of the 3D viewer are exported only when edges are switched on
- the limit of objects covers panels + volume of the network model
- dip above 89 deg is limited (warning above 85 deg)
- delimiter detection ignores separators inside quotes
- the reason of a failed coordinate transformation is reported
- manual cross slope is enabled only in the manual mode
- fault lines of inclined boreholes are sampled along y
- the jagged lithology transition joins the boundary smoothly
- one shared point\_in\_polygon
- open 2D section windows are marked and Regenerate is disabled after the data are reloaded

### changed

- no Qt 5 setPath() branch in the 3D viewer download
- boreholes without stratigraphy vote by depth also in the cover

## 0.25.0

### added

- faults in the 3D viewer (panel Faults) - fault planes with position between two boreholes (or X, Y), dip direction, dip angle, length, top elevation and depth, colour, opacity and labels; the faults are kept by Save as HTML and Open in web browser

## 0.24.1

### minor fix

- lambda assignment in model3d replaced by a def (flake8 E731)

## 0.24.0

### bug fix

- the walls between blocks of the same lithology are removed also where one block has a quadrilateral and its pinching-out neighbour two triangles

### minor fix

- code accepted by the QGIS Plugins Repository validator (Bandit B110/B112: no silent except-pass / except-continue, failures are logged or suppressed explicitly)
- temporary viewer files are removed also on macOS (real paths compared) and only regular files are deleted
- the age cleanup does not run in a shared Windows TEMP outside the user profile
- a failed write of the viewer file leaves no stub in the temp directory
- pixmap and icon caches are cleared when the plugin is unloaded
- no deleteLater() on a half-built viewer window
- 'Save as HTML' adds .html

### changed

- no PyQt5 fallback in the embedded viewer
- pattern PNG files recompressed losslessly

### removed

- removed unreachable download fallback code

## 0.23.9

### changed

- 'Reopen 3D viewer' with no model in the session shows again 'Create a fence model or a full model first.'

## 0.23.8

### changed

- 'Reopen 3D viewer' after the viewer in 'Open the created model in' was changed reports 'Previous model was created for a different viewer; please generate the model again.'; with no model at all it asks to create one

## 0.23.7

### changed

- a 3D model is created only for the viewer chosen in 'Open the created model in' (plugin's viewer in the web browser, or QGIS 3D layers) and opens in it automatically after it is built; a note under the selector asks to choose the viewer before the model is created; the button 'Open 3D viewer' was renamed 'Reopen 3D viewer (models created in this session)'

## 0.23.6

### changed

- every 3D model (fence, full, grid) is built for both outputs at once - the QGIS 3D layers and the plugin's 3D viewer - and the choice 'Open the created model in' is made only afterwards (it can be changed at any time, the model need not be rebuilt)

### removed

- the checkbox 'Open the plugin's viewer in the web browser' from tab 3D model (the plugin's viewer always opens in the web browser)

## 0.23.5

### removed

- the combined output 'Plugin's 3D viewer + QGIS 3D layers' from the list in tab 3D model (left: Plugin's 3D viewer only, QGIS 3D layers only)

## 0.23.4

### removed

- the QGIS setting borehole\_sections/ignore\_gpu\_blocklist and the Chromium flag --ignore-gpu-blocklist (the plugin no longer changes the QtWebEngine start-up of QGIS); the model is shown in the native QGIS 3D Map View (no WebGL) or in the web browser

## 0.23.3

### bug fix

- ETRS89 / UTM zone 33N (EPSG:25833) boreholes were all skipped (the range check treated every CRS except S-JTSK as degrees; now only geographic CRS are checked in degrees)
- Esc in the embedded 3D viewer closes it properly (WebGL context and temporary file released)
- smooth full model: the same number of mesh divisions in every triangle, so no gaps between neighbouring triangles

### minor fix

- the embedded viewer accepts its own file on macOS (real paths compared, /var -\> /private/var)
- 2D section: stratigraphic boundary probe is limited by the thickness of thin layers, the fault line of inclined boreholes is cut where the boreholes cross
- the embedded viewer refuses window.open()

## 0.23.2

### bug fix

- the button 'Open 3D viewer' follows 'Show the created model in' - 'QGIS 3D layers only' builds the 3D layers (also of models made earlier with the plugin's viewer only), zooms the canvas to the model and opens the native QGIS 3D Map View (no WebGL / QtWebEngine needed); 'Plugin's 3D viewer + QGIS 3D layers' opens both; the plugin's WebGL viewer opens in the web browser by default (the embedded QGIS browser often has no WebGL 2) and the message about missing WebGL 2 points to the native view

## 0.23.1

### changed

- the 3D viewer is never opened automatically after a model is created (also with 'Plugin's 3D viewer + QGIS 3D layers'); the QGIS 3D layers are created without touching the embedded browser, the viewer opens only with the 'Open 3D viewer' button

## 0.23.0

### changed

- borehole profile and sedimentary record windows are redrawn only by the Regenerate button (not when a drop-down or the merge box changes)
- the 2D section window is trimmed to the drawing (no empty band below the profile and the buttons)
- tab 3D model opens with 'Plugin's 3D viewer only' and the web browser box unticked
- a missing WebGL 2 in the embedded viewer is reported in the message bar instead of a modal dialog
- tab Data offers only CSV columns that have a heading

## 0.22.9

### bug fix

- holes of 2D section polygons are joined to the outline by the shortest VISIBLE bridge (it must not cross or touch any edge and must run inside the polygon; concave polygons and polygons with several holes no longer get a bridge through the outside)

### minor fix

- a failed GEOS operation (makeValid, difference, combine) is written to the QGIS log, the polygon stays uncorrected, and a warning is shown in the message bar after the 2D section or the 3D fence model is built (a null result of difference() is no longer taken for an empty one)
- vertices of the 3D viewer meshes are merged by distance (0.1 mm, never finer than the float32 precision of WebGL at the model size) instead of by rounding to 1 mm, the stored coordinates are not snapped, faces with NaN/Inf are dropped
- the embedded 3D viewer is not opened at all when its page with the navigation control cannot be created - the model opens in the web browser instead

## 0.22.8

### bug fix

- concave quadrilateral faces were split along a diagonal outside the polygon (triangulate\_face checks the diagonal and the triangles keep the winding of the face)
- fence panel faces have outward normals in any outline direction
- layers of the same lithology are matched between mesh nodes by elevation (sand-clay-sand next to a single sand) and a pinch-out tip lies on a boundary of the node's own layers
- boreholes on one line get a chain of panels in Delaunay mode

### minor fix

- the neighbours of a clipped ear are classified again
- duplicate bridge vertices are ignored in the ear test
- anisotropic filtering is limited to the GPU maximum
- depth picking on the far clipping plane
- transparent layers are sorted in spatial chunks
- the fault at the surface starts at the requested position on sloping ground
- inclination of horizontal boreholes limited to 85 deg in the 2D correlation
- side of a point at an inner vertex of a broken section line
- explicit object-src 'none' in the CSP

### changed

- the browser temporary file is kept for an hour and old files are removed when the plugin starts

## 0.22.7

### bug fix

- the 3D viewer is released in the order view -\> page -\> profile when the plugin is unloaded

### minor fix

- a missing QWebEngineSettings class no longer raises AttributeError
- SVG and PDF export set the antialiasing render hints
- the stratigraphy column test uses 'age is not None'

## 0.22.6

### bug fix

- PNG export of a 2D section asks for the resolution (1x-4x), keeps the image within 100 million pixels and 30000 px per side (offers a reduced resolution instead of failing), and reports a failed allocation

### minor fix

- input values are checked against plausible ranges (coordinates, elevation +-12000 m, depths up to 20000 m, degrees for WGS84/ETRS89) and boreholes or layers outside them are skipped with a warning

## 0.22.5

### changed

- hardening: only about:blank may be navigated to in the embedded 3D viewer
- CSV tables are limited to 1,000,000 rows, 1,000 columns and 32,768 characters per cell, the raw file data are released before the rows are built and a preview stops reading after the needed rows

## 0.22.4

### bug fix

- QgsCoordinateTransform gets the transform context (section line, DEM)
- CSV reading accepts only regular files and reads at most the size limit

### minor fix

- DEM layer/provider/CRS is validated and reported
- closing QGIS no longer raises RuntimeError for a deleted map canvas
- NaN/Inf are not numbers (CSV, 3D viewer JSON is strict)
- delimiter detected from the first non-blank line
- period names are matched as whole words (permeable, industrial)
- .png added to the name of the 3D viewer screenshot
- picking in a minimized 3D viewer
- PNG export of a very large 2D section is checked
- blob: navigation allowed only in sub-frames
- the smooth 3D meshes have a size limit checked before the loops

## 0.22.3

### added

- stratigraphic boundaries of a 2D section (new option Show stratigraphic boundaries when the section opens)

### bug fix

- selection of a feature without geometry / a multi-line with an empty first part

### minor fix

- colours of jilovec (claystone) and sandstone were never reached
- an empty column drop-down is reported when data are loaded
- NULL borehole names in the selection
- equal column names in a CSV header get unique names
- old Mac line ends (CR) in CSV files
- boreholes without stratigraphy no longer shift the layers of the 3D models (grid and full model, mode depth)
- viewer: missing origin in the scene data, lost WebGL context is reported
- the page is deleted only together with its own profile

### changed

- security: the scene data in the 3D viewer page have every \< \> \& escaped (no markup from a borehole or lithology name can reach the HTML parser); the preview of CSV column names reads at most 256 KB and a path that is being typed is ignored; data: navigation is blocked in the embedded viewer and the suggested PNG name is reduced to a file name; temporary files given to a web browser are also deleted when the plugin is unloaded

## 0.22.2

### bug fix

- arc (curved) section lines were not converted to straight segments
- the prolongation of the section line ends could cut a broken line (wrong stationing)
- holes of polygons were lost when overlaps were removed
- DEM NoData samples are interpolated, so the fence panels and the volume agree

### minor fix

- the temporary file of a viewer opened in the web browser is deleted 10 minutes later (not at once, not never)
- the red section line is removed from the map when the dialog is closed and drawn again when it is reopened
- a foreign layer called 'Boreholes' without the attribute name no longer crashes the plugin
- page is released before its profile when the plugin is unloaded
- SVG/PDF export checks an empty scene and a locked file
- UTF-16 CSV files (Excel Unicode text) can be read
- texture mipmaps of the viewer are built once

### changed

- security: the 3D viewer page has a strict Content-Security-Policy (no network requests) and the embedded window can show only the viewer file itself (other navigation is blocked); CSV files over 100 MB and binary files (NUL bytes) are rejected; colours passed to the viewer are validated

## 0.22.1

### bug fix

- section line rubber band drawn with the layer CRS
- total borehole depth with overlapping layers (deepest bottom)
- the correlation of inclined boreholes in the fence uses the collar elevations
- the ground slope of a nearly vertical projection is limited
- PNG export of the viewer without a blob

### minor fix

- layer without a valid CRS is reported
- auto-detection of the delimiter knows \| and space
- reading only the header of a big CSV when a file is selected
- previous 3D models and lithology list are cleared when new data are loaded
- 3D viewer window without a parent
- wait cursor always restored
- faster filling of the lithology table (one shared pattern model)

### changed

- security: the embedded 3D viewer has its own private (off-the-record) web profile and its download handler is disconnected on close; the unsafe software-WebGL flag --enable-unsafe-swiftshader is no longer used (only the optional, default-off QGIS setting borehole\_sections/ignore\_gpu\_blocklist; without a usable GPU the viewer opens in the web browser); the temporary 3D viewer file is deleted when the window is closed and old ones after 6 hours

## 0.22.0

### changed

- 2D section: better rendering of inclined boreholes (integrated from the separate 0.19.0 branch) - the signed distances of the collar and of the bottom from the section line (from the azimuth and the inclination) give the distance of every layer boundary from the section plane and the elevations are moved into the plane along the strata (new option Heights of layers in the section plane: auto from the ground slope across the line, manual cross slope, or off); the ground line and the columns use the same corrected heights

## 0.21.2

### bug fix

- NaN NoData values of a DEM spoiled the 3D model
- fault line drawn through the Quaternary cover when both boreholes had only Quaternary
- section line with an unusable CRS raised an unhandled error
- thin Quaternary cover (\< dz/2) disappeared in the grid model
- wedges of layers pinching out could stick out above the terrain
- lost precision of the Delaunay triangulation in S-JTSK
- PNG export of the 3D viewer was silently dropped when the window lost focus
- negative borehole depth

### minor fix

- mesh nodes of neighbouring triangles of the smooth fence volume did not coincide
- curved (arc) section lines
- blank CSV column headers
- wait cursor when building the fence model
- cleanup of the plugin action on unload

### changed

- security: the 3D viewer file is written as a unique temporary file readable only by the current user (no predictable name or shared folder); the software-WebGL flags of QtWebEngine are set only when the 3D viewer is opened for the first time (can be switched off: setting borehole\_sections/software\_webgl=false)

### removed

- removed unused code

## 0.21.1

### minor fix

- code quality: removed the Bandit warnings 'Try, Except, Continue detected' in the 3D viewer window (QtWebEngine and WebGL settings lookup refactored into helper functions, behaviour unchanged)

## 0.21.0

### added

- FULL 3D model made directly from the boreholes with smooth layers (tab 3D model, group B, method Smooth layers): mesh nodes interpolate the layer stack from the nearest boreholes with continuous weights, layers are joined into closed sloped bodies with exact boundaries, extent = hull of the boreholes or a rectangle; the old brick model stays as method Blocks; 3D viewer: checkbox Lithology textures (hatching) with Texture size slider - the FGDC patterns chosen in tab 2 are drawn on tops and walls, pattern thumbnails in the layer list

## 0.20.2

### bug fix

- closing the embedded 3D viewer (or unloading the plugin) wrongly reported 'no WebGL 2' and opened the web browser

## 0.20.1

### changed

- embedded 3D viewer: the plugin allows the software WebGL renderer of QtWebEngine (flags --ignore-gpu-blocklist, --enable-unsafe-swiftshader, effective after restarting QGIS) and enables the WebGL settings; when the embedded browser still has no WebGL 2, the viewer switches to the web browser for the following models and the reason is written to the QGIS log

## 0.20.0

### added

- fence model: layers are interpolated between the 2D sections as smooth closed solids with sloped tops and bottoms (nodes of a fine triangular mesh read the layer stack from the three surrounding sections, boundaries are exact, layers pinch out smoothly, neighbouring triangles meet without gaps) instead of blocks
- 3D viewer: docked side panel in the style of the 2D section windows with a layer list (tick = visible, colour, selection by click in the list or in the model), opacity slider for the selected layers, hide / show / show only selected, double-click shows only one layer

### changed

- the old block method stays selectable (Interpolation)
- the global opacity slider was replaced by per-layer opacity

## 0.19.0

### added

- own 3D viewer (tab 5): the fence and grid models open in a WebGL viewer built into the plugin (embedded QtWebEngine window, or the default web browser when QGIS has no QtWebEngine) - rotate / pan / zoom, perspective or orthographic view, vertical exaggeration, transparency, section plane along X, Y or Z, lithology legend with tick boxes and colour pickers, borehole traces and names, picking of lithology, coordinates and elevation, PNG export and saving as one self-contained HTML file; new selector Show the created model in (viewer + QGIS layers / viewer only / QGIS layers only); no extra Python package is needed

## 0.18.2

### changed

- borehole log windows: the side panel is split into sections, each drop-down changes only its own item and redraws the log (profiles: Lithology, Lithological description, Stratigraphy - column of the stratigraphy can be chosen or switched off; sedimentary records: Lithology and Legend)
- the Index of the sedimentary record is renamed to Legend

## 0.18.1

### bug fix

- boreholes with identical data at the same place were not left out of the 3D fence model

## 0.18.0

### bug fix

- fixed the error min() iterable argument is empty in the 3D fence model (boreholes at the same place, e.g. MK 111 = HV 111, are left out)

### changed

- 2D section: a borehole is drawn dashed only when the section line misses the circular marker of the Boreholes layer at the current map scale (new field Dashed outline farther than, auto or in metres)

## 0.17.0

### added

- tab 5: Fence model is now A) and Grid model B)
- fence model can fill the space between the sections (checkbox, every triangle of boreholes is interpolated from its three sections)

### changed

- 2D section: boreholes off the section line have a dashed outline on a white halo (readable above lithologic patterns)
- list with tick boxes to show or hide single lithologies of the 3D models
- grid model blocks are closed 3D bodies like the fence model (no extrusion style needed)

## 0.16.0

### changed

- 3D: fence model made of smooth closed 3D solids (PolygonZ faces) instead of stepped blocks, terrain from a DEM followed without quantisation
- grid model has one layer per lithology (data-defined extrusion height), its top is the ground surface and the Quaternary base is exact
- block edges are optional (off by default)
- borehole columns follow inclined boreholes
- README updated

## 0.15.1

### minor fix

- bug fixes

## 0.15.0

### added

- 2D section: boreholes that do not lie on the section line (farther than 1 m) are drawn with dashed edges; new option Min; spacing of boreholes (default 5 m, 0 = off): of boreholes that are almost at the same point only the one nearer to the section line is used

## 0.14.0

### added

- Support for inclined boreholes: optional azimuth (0-360 deg clockwise from North) and dip/deviation (0-90 deg from vertical) columns in tab 1; inclined 2D section projection, column geometry, and stratigraphic correlation in tab 4; inclined 3D borehole intervals, grid blocks, fence panels, and borehole pillars in tab 5

## 0.13.0

### changed

- borehole profiles and sedimentary records: side panel (column for the description, column for the profile, merge identical lithologies, Regenerate); separate window for each borehole also for profiles
- description column before stratigraphy column; hanging labels with slanted lines for thin layers; high-resolution FGDC patterns (CC0, FGDC-STD-013-2006) with a separate licence section

## 0.12.0

### added

- FGDC lithologic patterns (117 patterns, e.g. 620 Clay or clay shale as dashes): pattern column in tab 2 (default guessed from the lithology name), used in the borehole logs and sedimentary records of tab 3 instead of the grain-size hatching, and optional in the Geological cross section window (Lithologic patterns)
- borehole profiles have a stratigraphy column next to the lithology column

### removed

- removed the Highlight boundaries between stratigraphic sequences checkbox from tab 4

## 0.11.4

### changed

- plugin window fits on the screen (size limited to 90 percent of the screen, tabs scroll when the window is small)
- smaller log window at the bottom of tab 1

### removed

- removed the grey stratigraphy help text from tab 1 (it stays as a tooltip of the Stratigraphy field)

## 0.11.3

### added

- 2D section: new checkbox for hatching by grain size in the section window

### changed

- stratigraphic boundaries and the ground surface line are switched off by default

## 0.11.2

### minor fix

- small bug fixes

## 0.11.1

### changed

- metadata.txt changes: qgisMaximumVersion=4.99 instead of the deprecated supportsQt6

## 0.11.0

### added

- new tab 3 Borehole logs (profiles of 1-4 boreholes and sedimentary records with grain size)
- grain size column in tab 2
- gravel (štěrk) recognised in default colours

### changed

- 2D section is now tab 4 and 3D model tab 5

## 0.10.1

### bug fix

- fixed gaps between Quarternary and older layers in 2D sections

## 0.9.1

### changed

- menu for creating faults has been moved to the window displaying cross-sections

## 0.8.1

### bug fix

- fixed gaps ocuring on edges of different lithologies

## 0.6.1

### added

- added Stratigraphy line on Data tab

## 0.5.1

### minor fix

- bug fixes in 2D section tab

## 0.2.1

### bug fix

- fixed bug with importing data on Data tab in S-JTSK coordinates system without minus

## 0.10

### added

- stratigraphy boundary function and improved rendering of layer splitting

## 0.9

### added

- function of faults in cross sections

## 0.8

### changed

- changes to the rendering of cross-sections for a smoother result

## 0.7

### added

- function for merging neighbouring layers of same litology in section

## 0.6

### changed

- changes in Cross-section creation logic

## 0.5

### changed

- changes in 2D section tab design

## 0.4

### added

- 2D section tab and 3D model tab

## 0.3

### added

- tab Lithology colours

## 0.2

### changed

- improved importing tab Data

## 0.1

### added

- initial release
