# MAPA_KODU.md - mapa pluginu Borehole Geology Sections (pro Clauda)

**Účel:** přečíst PŘED každou úpravou místo opakovaného čtení celého kódu. Co je tady, se nečte znovu;
čte se jen funkce, kterou se mění (hledat podle jména přes Grep, čísla řádků zde schválně nejsou).
Po každé úpravě, která přidá/přesune/přejmenuje soubor, funkci z tabulky nebo změní vazby, TENTO soubor opravit.

Verze v době psaní: 0.28.0 (rozpracovaná, číslo se nezvyšuje, dokud uživatel neřekne). Balíček = tento repozitář:
`borehole_sections_*.zip` (instalovatelný plugin, uvnitř složka `borehole_sections/`), `CHANGELOG.md`, `dev_tools/`, `tests/`.
Do zipu pluginu patří jen složka `borehole_sections/` (bez dev_tools, tests, tohoto souboru).

Pozn.: uživatel v dokumentech občas píše `core_2.py`, `viewer3d_2.html`, `viewer3d_2.py` = **core.py, viewer3d.html, viewer3d.py**.

## 1. Vrstvy a závislosti (kdo koho importuje)

```
plugin.py -> gui.py -> core, model3d, viewer3d, viewer3d_window, export3d, logs, patterns, config, accel, utils, edits, section_editor
                section_editor.py -> core, edits
model3d.py -> core, accel          export3d.py -> viewer3d, utils      logs.py -> core, patterns
viewer3d_window.py -> core, viewer3d       core.py -> accel, edits, patterns
viewer3d.py -> accel               (bez závislostí: accel, config, edits, patterns, utils, __init__)
```
Bez QGIS/Qt (testovatelné čistě): accel, config, edits, patterns*(používá Qt pixmapy), utils, viewer3d, export3d.
Se QGIS: core, model3d (jen _style_layer/build_layers), gui, logs, section_editor, plugin, viewer3d_window.

## 2. Soubory

| soubor | role | hlavní obsah (hledat jménem) |
|---|---|---|
| `plugin.py` | vstup do QGIS (menu, toolbar, unload) | `BoreholePlugin.initGui/run/unload` |
| `gui.py` | celé okno (záložky 1-5), okna řezu/logů, dlouhé úlohy | `BoreholeDialog` (`_tab_data/_tab_colors/_tab_logs/_tab_2d/_tab_3d`), `create_section`, `create_grid`, `create_fence`, `open_viewer`, `_finish_model`, `SectionViewer`, `LogViewer`, `FaultPanel`, `_LongTask` (okno průběhu + Cancel), `_busy` |
| `core.py` | data, CRS, načtení CSV, 2D řez, korelace, SVG scéna | `read_table`, `build_boreholes`, `project_boreholes`, `align_layers`, `fence_polygons`, `correlation_polygons`, `fault_polygons`, `_no_overlap` (GEOS), `age_boundary_lines`, `_top_envelope`, `point_in_polygon`/`points_in_polygon`, `build_section_scene`, `_merged_shapes` + `_close_hairlines` (`LARGE_SECTION`, `set_fast_large_sections`), `make_borehole_point_layer`, `progress()`/`Cancelled`/`set_progress_hook` |
| `model3d.py` | 3D modely (bloky, hladký, plot) + QGIS 3D vrstvy | `grid_model`, `smooth_model`, `fill_smooth`, `fence_solids`, `_CollarIndex` (bucket index vrtů), `_LevelNeighbours`, `_plan_dist`, `_column_runs`, `_join_nodes`, `_style_layer`, `build_layers` |
| `accel.py` | volitelné NumPy (stejný výsledek jako Python, při chybě návrat) | `numpy_module`, `note_fallback`, `points_in_polygon`, `top_envelope` |
| `viewer3d.py` | scéna pro WebGL viewer (čisté Python) | `_Mesh` (`finish`, `_edges`), `smooth_normals` (+`_smooth_py/_smooth_np/_split_py`), `build_scene`, `clean_defaults`/`VIEWER_DEFAULTS`, `render_html`, `write_html`, `triangulate_face` |
| `viewer3d.html` | celý viewer (JS+GLSL, jeden soubor, CSP bez externího kódu) | viz kap. 4 |
| `viewer3d_window.py` | otevření v prohlížeči, mazání dočasných souborů | `open_in_browser`, `cleanup_files`, `stop_timers` |
| `section_editor.py` | ruční úpravy 2D řezu (panel Edit section) | `SectionEditor`, `_boxes` (bbox cache), `_col_at/_poly_at/_link_at`, `_move_*`, `_press_*`, `scene_changed` |
| `edits.py` | data úprav, Undo/Redo, JSON, posun rozhraní | `SectionEdits`, `EditHistory`, `write_text_atomic`, `apply_shift`, `find_contact` |
| `logs.py` | profily vrtů a sedimentární záznam | `guess_grain`, `_layout_labels`, `strat_color` |
| `patterns.py` | FGDC vzory (`patterns/*.png`), barvy čar | `default_pattern`, `tile_pixmap`, `line_is_light`, `pattern_brush` |
| `export3d.py` | OBJ/MTL a DXF | `build_mesh`, `write_obj`, `write_dxf` |
| `config.py` | uložit/načíst nastavení záložek (JSON) | `make`, `dumps`, `loads` |
| `utils.py` | malé čisté pomocné funkce | `atomic_open`, `snapshot_stores`, `restore_stores` |
| `metadata.txt` | verze + posledních 15 změn (CHANGELOG.md má vše) | `version=`, `changelog=` |

## 3. Datové toky

* **CSV -> vrty:** gui `_tab_data` -> `core.read_table` -> `core.build_boreholes` -> `core.Borehole/Layer` (`self.boreholes`).
* **2D řez:** gui `create_section` -> `core.project_boreholes` -> `core.build_section_scene(..., build)` -> `SectionViewer` (+ `SectionEditor`). Okamžité `Regenerate`/úpravy volají stejný `build` (bez okna průběhu; `Cancelled` tam NESMÍ vyletět).
* **3D:** gui `create_grid/create_fence` -> `model3d.smooth_model | grid_model | fence_solids | fill_smooth` -> `self.scene3d[name] = solids` -> `_finish_model` -> (QGIS 3D: `model3d.build_layers` / web: `gui.open_viewer` -> `viewer3d.build_scene` -> `write_html` -> `viewer3d_window.open_in_browser`).
* **Dlouhé úlohy:** `with _LongTask(...)` nastaví `core.set_progress_hook`; smyčky volají `core.progress(done,total,text)`; Cancel = `core.Cancelled` (BaseException, žádný `except Exception` ji nesmí polykat; chytá ji až volající okno).
* **NumPy:** vždy přes `accel.numpy_module()`; chyba -> `accel.note_fallback` (vypne do konce sezení, zaloguje 1x). Python smyčka je referenční a testy porovnávají shodu.

## 4. viewer3d.html - orientace (hledat řetězec)

| část | kotva |
|---|---|
| CSS, panel HTML (fieldsety: Models, View, Layers, Opacity, Section plane, Faults, Boreholes, Navigation, Camera views, Export) | `<style>`, `<aside id="side">` |
| shadery | `const VS`, `const FS` (uniformy `uSmooth uSpec uShin uGloss uPatStr uSoft uDepth uZr uHi uOrtho`, atribut `aSN`) |
| data meshů (pos, tri, nrm, edge, unit) | `const meshes = S.meshes.map` |
| výchozí hodnoty ze scény | `const DEF`, `dnum(`, `S.defaults` (klíče viz `viewer3d.VIEWER_DEFAULTS`) |
| stav | `const st = {`, `opOf(` (kreslená průhlednost vč. Dim unselected), `dirty()`+`ver` |
| kreslení | `chunksOf`, `drawMeshes`, `drawLines`, `render`, `overlay` (popisky vrtů s LOD), `gizmo` |
| picking | `function pick`, interval hoveru (přeskočí beze změny) |
| vstup | `pointermove`/`wheel` (zoom ke kurzoru), `document.addEventListener('keydown'`, gizmo `pointerdown` |
| panel vrstev | `const order`, `shown()`, `relayout()`, `syncRows()`, `setSel` |
| zlomy | `// faults (planes added by the user)` |
| pohledy, historie, animace | `camState`, `moveTo`, `stepAnim`, `commitView`, `backView`, `VKEY`, `viewRec` |
| vrty (seznam, výběr, focus) | `selectBh`, `focusBh` |
| smyčka | `function loop`, `fit(); clipLabel();` |

Scéna: JSON vložený místo `/*SCENE_JSON*/null` (mesh: `pos` float32, `tri` uint32, `nrm` int8 (volitelně, vrcholy rozdělené podle normál), `edge` všechny hrany, `unit` obrysy těles; `edge_kinds`, `edges_note`, `defaults`). Hrany `edge/unit` odkazují na ORIGINÁLNÍ indexy vrcholů (první kopie vrcholu index nemění).
Pozor: shader ve FS potřebuje `uV` a `uZs` deklarované i ve fragmentu; normála při svislém převýšení se DĚLÍ (z/zs).

## 5. Testy (`tests/`, bez QGIS; `BOREHOLE_PKG_PARENT=<složka s borehole_sections/>` jinak vezme starý zip!)

`test_edits, test_edit_history, test_atomic_write` (úpravy řezu) · `test_cancel_model` (zrušení 3D) · `test_accel` (NumPy = Python) · `test_speedups` (0.28.0: bbox/NumPy geometrie, `_CollarIndex`, vyhlazené normály, `clean_defaults`) · `test_export3d` · `test_config`. Ruční: `MANUAL_CHECKLIST.md`, `qgis_integration/`.
Viewer v prohlížeči se testuje ručně nebo Playwrightem (Chromium + `--use-angle=swiftshader`): vygenerovat `viewer3d.render_html(build_scene(...))`, otevřít, sledovat `pageerror`/konzoli; WebGL2 v headless funguje.

## 6. Co změnit společně (vazby)

* Nový klíč výchozí hodnoty vieweru -> `viewer3d.VIEWER_DEFAULTS` + `viewer3d.html` (`DEF`/`dnum`) + (0.28.1) záložka 6 Settings.
* Nový formát v `build_scene` mesh -> `viewer3d.html` (`meshes.map`), `export3d.build_mesh` (čte jiná data, ne `nrm`), test.
* Nová dlouhá smyčka -> `core.progress(...)` (+ `_LongTask` v gui, jen pokud volající umí `Cancelled`).
* Nový soubor .py -> tento soubor (kap. 1+2), `PROCTI_ME.txt`, `check_names/lint` ho berou automaticky (`*.py`).
* Změna verze: `metadata.txt` (version + changelog), `CHANGELOG.md`, README, název zipu `borehole_sections_0_28_0.zip`.
* Barvy čar vzorů: `patterns.line_is_light` ↔ `viewer3d.html` (`lightLines`, `LIGHT_BELOW`) - měnit spolu.

## 7. Plánováno (0.28.1)

Záložka **6. Settings** (jazyk + výchozí hodnoty, `settings.py` nad QSettings, `Restore defaults`); hotové háčky v kódu: `viewer3d.build_scene(defaults=...)`, `core.set_fast_large_sections(enabled, polygons)`.
Zatím NEUDĚLÁNO z návrhu 0.28.0: ikony záložek, odhad velikosti před 3D (Estimate), upozornění na překryvy/mezery při načtení, úroveň popisků 2D řezu (Full/Compact/Minimal), společná alfa výplně a šrafování, posun sondy u tenkých klínů v `age_boundary_lines`, filtr a Show/Hide/Invert v seznamu litologií záložky 5, plná SSAO (je jen stínování podle hloubky).
