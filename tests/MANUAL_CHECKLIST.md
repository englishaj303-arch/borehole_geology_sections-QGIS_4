# Manual checklist before a release (the parts that only a person with QGIS can see)

Use the data `Boreholes.csv` + `Layers.csv`.  Tick every line; write down what was different.

## Data tab
- [ ] After choosing both files every combo box is preselected (X, Y, Layer from, Layer to, Lithology, Stratigraphy ...).
- [ ] S-JTSK coordinates without the minus sign load; the log says that the sign was added.

## 2D section: editing, saving, Regenerate
- [ ] Create a section; Regenerate section works and keeps the edits and the faults of the table.
- [ ] Shift a layer boundary; Undo, Redo; the section is drawn after every step.
- [ ] Make a link by hand, lock an automatic one, remove one; Undo brings each back.
- [ ] Draw a lens (also a vertical drag: nothing is drawn, no error); Undo.
- [ ] Save edits, close the window, create the section again, Load edits: the same section.
- [ ] Save edits into a folder without permission: a message, no half-written file, no `.edits_*.tmp` left.
- [ ] Press Esc / close the main dialog while drawing the section line: the dialog does not appear again.
- [ ] 100+ edits: Undo still works, the editor stays fast.

## 3D models: making, cancelling, keeping the earlier ones
Make a model first (A fence), look at the layers and the viewer, then for every row below cancel
the NEXT model and check the result:
- [ ] Full model, smooth layers, small mesh size (long): Cancel in the window -> message "Cancelled", no
      viewer opened, the layer panel has only the earlier layers, the earlier models are still in the viewer
      (Reopen 3D viewer).
- [ ] Full model, blocks: the same.
- [ ] Fence model: the same (the wait is in `Fence panels - correlating the sections`).
- [ ] Output = QGIS 3D layers: Cancel while the layers are being made -> no new group, no new layers, the
      list "Lithologies in the 3D models" is as before.
- [ ] Output = own viewer: Cancel while the scene is prepared -> the viewer is not opened.
- [ ] Esc in the progress window = Cancel.
- [ ] A short model: the progress window does not flash (it shows only after about 1 s).
- [ ] While the window is open nothing else in QGIS can be clicked.
- [ ] After a Cancel the next model is made normally.
- [ ] Delete a 3D layer by hand in the layer panel, then tick / untick in the list of lithologies: no error,
      the lithology without layers disappears from the list.

## 0.28.0 - viewer look, NumPy, export, settings
- [ ] 3D viewer: the toolbar over the model (fit, 3D, above, below, S N E W) works; the view from below is not upside down.
- [ ] Model background color: Light grey, White, Dark, Custom (the colour box) - the gradient is visible, the labels and the panel
      are readable on every colour; the light / dark panel follows the brightness.
- [ ] Legend on the model: follows the visible layers and a changed colour; the box switches it off; Save PNG contains it.
- [ ] A very old GPU / browser without WebGL2 features: the background is a plain colour, nothing else breaks.
- [ ] Full model, Blocks, with NumPy ticked and unticked: the same picture; the message line says which engine ran.
- [ ] Export OBJ: open in Blender / MeshLab - colours (the .mtl is next to the .obj), no holes, Z up. With *Move to centre*: the note in the file.
- [ ] Export DXF: open in a CAD program - one layer per lithology, the faces are there. Both exports with the QGIS 3D layers output too.
- [ ] Cancel the export in the progress window: no file is left.
- [ ] Save settings, restart QGIS, Load settings: both files, delimiters, columns, the tabs' values and (after Load data) the colours,
      grain sizes and patterns of the lithologies are back. A hand-damaged settings file gives a message, not an error.

## Viewers
- [ ] 3D viewer: the textures are small (like in 2D), the full model patterns are horizontal also underneath.
- [ ] Side panel: Models above View, sections fold away.
- [ ] Faults: Export faults / Import faults.
- [ ] Borehole profiles: the Stratigraphy column shows the text of the chosen column.
- [ ] Sedimentary record: the legend has no grain size in brackets.
