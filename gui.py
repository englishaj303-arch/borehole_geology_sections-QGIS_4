from qgis.PyQt.QtCore import (Qt, QEvent, QEventLoop, QMarginsF, QPointF, QRectF, QSize, QSizeF,
                              QSortFilterProxyModel, QTimer, pyqtSignal)
from qgis.PyQt.QtGui import (QBrush, QColor, QGuiApplication, QIcon, QImage, QPainter, QPdfWriter,
                             QStandardItem, QStandardItemModel,
                             QPageSize, QPageLayout, QPen, QPixmap, QPolygonF)
from qgis.PyQt.QtSvg import QSvgGenerator
from qgis.PyQt.QtWidgets import (
    QDialog, QDialogButtonBox, QVBoxLayout, QHBoxLayout, QGridLayout, QTabWidget, QWidget, QGroupBox, QFormLayout,
    QComboBox, QCheckBox, QPushButton, QLabel, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QHeaderView, QDoubleSpinBox, QGraphicsView,
    QSplitter, QSpinBox, QScrollArea, QFrame, QAbstractItemView, QListWidget, QListWidgetItem,
    QApplication, QInputDialog, QLineEdit, QListView, QProgressDialog,
    QGraphicsRectItem, QGraphicsSimpleTextItem, QColorDialog, QSlider, QToolButton, QSizePolicy,
)
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsGeometry,
    QgsFeature, QgsPointXY, QgsProject, QgsRasterLayer, QgsRectangle, QgsVectorLayer,
)
from qgis.gui import QgsColorButton, QgsFileWidget, QgsMapTool, QgsRubberBand

try:
    from qgis.gui import QgsCollapsibleGroupBox
except ImportError:                     # not expected; the groups are then plain boxes
    QgsCollapsibleGroupBox = None

import configparser
import contextlib
import os
import math
import stat
import time
from dataclasses import replace

from . import (accel, columns, config, core, deps, export3d, i18n, i18n_cs, intrusions, logs, meshcheck, model3d,
               patterns,
               quality, section_labels, sectionset,
               settings, strat_sequence, terrain, utils, xlsx, viewer3d, viewer3d_window)
from .i18n import tr
from .qt_i18n import EN_ROLE, english_text, find_english, retranslate
from .qt_i18n import FileDialog as QFileDialog
from .qt_i18n import MessageBox as QMessageBox
from . import edits as _edits
from .section_editor import SectionEditor


@contextlib.contextmanager
def _busy():
    """Wait cursor that is always restored, whatever happens inside."""
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


def _plugin_version():
    try:
        parser = configparser.ConfigParser()
        parser.read(os.path.join(os.path.dirname(os.path.abspath(__file__)), "metadata.txt"), encoding="utf-8")
        return parser.get("general", "version", fallback="")
    except (OSError, configparser.Error):             # only informative: never a reason to fail
        return ""


def _fmt_time(seconds):
    s = int(round(seconds))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s"


def _replace_ok(parent, path):
    """True when the file does not exist or the user agrees to replace it.  Asked only after the program added the
    extension: the dialog of the system checked the name WITHOUT it and so did not ask (0.31.18)."""
    if not os.path.exists(path):
        return True
    ans = QMessageBox.question(parent, tr("Export"),
                               tr("The file already exists. Replace it?") + "\n" + os.path.basename(path),
                               QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                               QMessageBox.StandardButton.No)
    return ans == QMessageBox.StandardButton.Yes


class _LongTask:
    """Window with the progress of a long operation and a Cancel button (a wait cursor until it shows).

    The loops of the model code report to it through core.progress(); Cancel or Esc makes the next report
    raise core.Cancelled, which the caller catches to throw the unfinished result away.  The window
    appears only when the operation lasts more than a moment."""

    SHOW_AFTER = 0.8                  # seconds
    active = 0                        # the number of long tasks running (a request of the bridge waits for them)

    def __init__(self, parent, title, first_step):
        self.dlg = QProgressDialog(tr(first_step), tr("Cancel"), 0, 0, parent)
        self.dlg.setWindowTitle(tr(title))
        self.dlg.setWindowModality(Qt.WindowModality.ApplicationModal)   # nothing else is clicked meanwhile
        self.dlg.setMinimumDuration(2 ** 30)       # shown by this class, not by Qt's own timer
        self.dlg.setAutoClose(False)
        self.dlg.setAutoReset(False)
        self.dlg.setMinimumWidth(460)
        self.dlg.hide()
        self.step, self.t0 = first_step, time.monotonic()
        self.step_t0, self.last_ui = self.t0, 0.0
        self.shown = self.determinate = False
        self.cursor = False

    def __enter__(self):
        _LongTask.active += 1
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.cursor = True
        core.set_progress_hook(self._hook)
        return self

    def __exit__(self, *_exc):
        _LongTask.active = max(0, _LongTask.active - 1)
        core.set_progress_hook(None)
        if self.cursor:
            QApplication.restoreOverrideCursor()
            self.cursor = False
        self.dlg.close()
        self.dlg.deleteLater()
        return False                  # core.Cancelled and other exceptions go on to the caller

    def _hook(self, done, total, text):
        now = time.monotonic()
        if text and text != self.step:
            self.step, self.step_t0, self.last_ui = text, now, 0.0     # a new step is shown at once
        if now - self.last_ui < 0.1:                                    # (the loops call very often)
            return
        self.last_ui = now
        if not self.shown and now - self.t0 > self.SHOW_AFTER:
            self.shown = True
            if self.cursor:
                QApplication.restoreOverrideCursor()
                self.cursor = False
            self.dlg.show()
        if self.shown:
            lines = [tr(self.step)]
            if done is not None and total:
                frac = min(1.0, max(0.0, done / total))
                if not self.determinate:
                    self.determinate = True
                    self.dlg.setRange(0, 1000)
                self.dlg.setValue(int(frac * 1000))
                spent = now - self.step_t0
                if frac > 0.03 and spent > 2.0:
                    lines.append(tr("This step: about {} left").replace("{}", _fmt_time(spent * (1 - frac) / frac)))
            elif self.determinate:
                self.determinate = False
                self.dlg.setRange(0, 0)
            lines.append(tr("Elapsed: {}").replace("{}", _fmt_time(now - self.t0)))
            lines.append(tr("Please wait. Cancel stops the creation and discards what has been made so far."))
            self.dlg.setLabelText("\n".join(lines))
        if self.shown:
            QApplication.processEvents()          # the window is modal: only it can be clicked
        else:                                     # nothing is clicked before it shows (a second "Create")
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        if self.dlg.wasCanceled():
            raise core.Cancelled()


# ---------------------------------------------------------------- map tool
class _PatternPopup(QFrame):
    """Drop-down of PatternCombo: a search line above the list of the patterns (with icons).
    Typing filters the list (case-insensitive, anywhere in the code or the name); Up / Down
    move in the list, Enter or a click chooses, Esc closes."""

    def __init__(self, combo):
        super().__init__(combo, Qt.WindowType.Popup)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._combo = combo
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search pattern (code or name)...")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        self._proxy = QSortFilterProxyModel(self)
        self._proxy.setSourceModel(combo.model())
        self._proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._proxy.setFilterRole(Qt.ItemDataRole.DisplayRole)
        self.view = QListView()
        self.view.setModel(self._proxy)
        self.view.setIconSize(QSize(48, 36))
        self.view.setUniformItemSizes(True)
        self.view.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        lay.addWidget(self.view)
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        self.view.clicked.connect(self._choose)
        self.view.activated.connect(self._choose)

    def _filter(self, text):
        self._proxy.setFilterFixedString(text.strip())
        if self._proxy.rowCount():
            self.view.setCurrentIndex(self._proxy.index(0, 0))
            self.view.scrollToTop()

    def _choose(self, index):
        if not index.isValid():
            return
        row = self._proxy.mapToSource(index).row()
        self.close()
        self._combo.setCurrentIndex(row)
        self._combo.activated.emit(row)

    def eventFilter(self, obj, ev):
        if obj is self.search and ev.type() == QEvent.Type.KeyPress:
            key = ev.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
                self.view.setFocus()
                QApplication.sendEvent(self.view, ev)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._choose(self.view.currentIndex())
                return True
        return super().eventFilter(obj, ev)

    def popup(self):
        combo = self._combo
        w = max(combo.width(), 420)
        h = 8 + self.search.sizeHint().height() + 4 + 12 * 40 + 6
        below = combo.mapToGlobal(combo.rect().bottomLeft())
        above = combo.mapToGlobal(combo.rect().topLeft())
        scr = combo.screen().availableGeometry() if combo.screen() else None
        x, y = below.x(), below.y()
        if scr is not None:
            if y + h > scr.bottom():
                y = above.y() - h if above.y() - h >= scr.top() else max(scr.top(), scr.bottom() - h)
            x = max(scr.left(), min(x, scr.right() - w))
        self.setGeometry(x, y, w, h)
        self.search.clear()
        self._proxy.setFilterFixedString("")
        cur = self._proxy.index(max(combo.currentIndex(), 0), 0)
        self.view.setCurrentIndex(cur)
        self.show()
        self.view.scrollTo(cur, QListView.ScrollHint.PositionAtCenter)
        self.search.setFocus()


class PatternCombo(QComboBox):
    """Combo box of the lithologic patterns: the closed box shows the icon and the name, the
    drop-down has a search line (see _PatternPopup) above the list."""

    def showPopup(self):
        if self.model() is None or self.model().rowCount() == 0:
            return
        pop = getattr(self, "_popup", None)
        if pop is None:
            pop = self._popup = _PatternPopup(self)
        pop.popup()

    def hidePopup(self):
        pop = getattr(self, "_popup", None)
        if pop is not None and pop.isVisible():
            pop.close()
        super().hidePopup()


class SectionLineTool(QgsMapTool):
    lineFinished = pyqtSignal(list)
    cancelled = pyqtSignal()
    aborted = pyqtSignal()      # tool was replaced (e.g. by Pan) before the line was finished

    def __init__(self, canvas):
        super().__init__(canvas)
        self.points = []
        self._finished = False
        self.rb = QgsRubberBand(canvas, Qgis.GeometryType.Line)
        self.rb.setColor(QColor(220, 0, 0))
        self.rb.setWidth(2)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _redraw(self, extra=None):
        self.rb.reset(Qgis.GeometryType.Line)
        pts = list(self.points) + ([extra] if extra is not None else [])
        for i, p in enumerate(pts):
            self.rb.addPoint(QgsPointXY(p), i == len(pts) - 1)

    def canvasMoveEvent(self, e):
        if self.points:
            self._redraw(e.mapPoint())

    def canvasReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.points.append(QgsPointXY(e.mapPoint()))
            self._redraw()
        elif e.button() == Qt.MouseButton.RightButton:
            self._finished = True
            pts, self.points = self.points, []
            self.rb.reset(Qgis.GeometryType.Line)
            if len(pts) >= 2:
                self.lineFinished.emit(pts)
            else:
                self.cancelled.emit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._finished = True
            self.points = []
            self.rb.reset(Qgis.GeometryType.Line)
            self.cancelled.emit()

    def abort_silently(self):
        """A deliberate leave of the tool: deactivate() must not emit `aborted` (it would show the dialog again)."""
        self._finished = True
        self.points = []
        self.rb.reset(Qgis.GeometryType.Line)

    def activate(self):
        self._finished = False
        self.points = []
        super().activate()

    def deactivate(self):
        unfinished = not self._finished
        self.points = []
        self.rb.reset(Qgis.GeometryType.Line)
        super().deactivate()
        if unfinished:
            self.aborted.emit()


# ------------------------------------------------------------ section view
class _View(QGraphicsView):
    """Section view: wheel = zoom; with an editing tool active the left button belongs to the
    tool (SectionEditor) and the middle button pans."""
    editor = None
    _pan_last = None

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:      # 0.32.0: Shift + wheel scrolls up / down
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() - e.angleDelta().y() // 2)
            e.accept()
            return
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.scale(f, f)

    def _tool(self):
        return self.editor is not None and self.editor.tool_active()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton:
            self._pan_last = e.position()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            e.accept()
            return
        if self._tool():
            if e.button() == Qt.MouseButton.RightButton:
                self.editor.cancel()
                e.accept()
                return
            if e.button() == Qt.MouseButton.LeftButton:
                self.editor.press(self.mapToScene(e.position().toPoint()))
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._pan_last is not None:
            d = e.position() - self._pan_last
            self._pan_last = e.position()
            hb, vb = self.horizontalScrollBar(), self.verticalScrollBar()
            hb.setValue(hb.value() - int(d.x()))
            vb.setValue(vb.value() - int(d.y()))
            e.accept()
            return
        if self._tool() and self.editor.dragging():
            if not (e.buttons() & Qt.MouseButton.LeftButton):
                self.editor.cancel()              # the release happened outside the window
                e.accept()
                return
            self.editor.move(self.mapToScene(e.position().toPoint()))
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton and self._pan_last is not None:
            self._pan_last = None
            if self._tool():
                self.viewport().setCursor(Qt.CursorShape.CrossCursor)
            else:
                self.viewport().unsetCursor()
            e.accept()
            return
        if self._tool() and e.button() == Qt.MouseButton.LeftButton and self.editor.dragging():
            self.editor.release(self.mapToScene(e.position().toPoint()))
            e.accept()
            return
        super().mouseReleaseEvent(e)


def _link_scale_spins(sp_h, sp_v, sp_ve):
    """Direct recalculation of the print scales and the vertical exaggeration: horizontal 1 : H, vertical 1 : V
    and exaggeration E = H / V.  Changing one of the three updates the others (without a loop); with no
    horizontal scale (Auto) the vertical scale is "same as horizontal" (0)."""
    def sync(src):
        h, v, e = sp_h.value(), sp_v.value(), sp_ve.value()
        sp_v.setEnabled(h > 0)                      # without a horizontal scale there is nothing to set
        for w in (sp_v, sp_ve):
            w.blockSignals(True)
        try:
            if h <= 0:
                sp_v.setValue(0)
            elif src == "v" and v > 0:
                sp_ve.setValue(min(100.0, round(h / v, 2)))
            else:                                   # the horizontal scale or the exaggeration changed
                sp_v.setValue(int(round(section_labels.vscale_from_vexag(h, e))) if e > 0 else 0)
        finally:
            for w in (sp_v, sp_ve):
                w.blockSignals(False)
    sp_h.valueChanged.connect(lambda *_: sync("h"))
    sp_v.valueChanged.connect(lambda *_: sync("v"))
    sp_ve.valueChanged.connect(lambda *_: sync("e"))
    sp_v.setEnabled(sp_h.value() > 0)


class GeometryReportDialog(QDialog):
    """The result of the geometry check of the 3D solids (meshcheck) before an export or the cutting of sections:
    Continue / Repair the solids and continue / Cancel.  `repair` tells which button was pressed."""

    def __init__(self, parent, rep, what):
        super().__init__(parent)
        self.repair = False
        self.setWindowTitle(tr("Geometry of the 3D solids"))
        lay = QVBoxLayout(self)
        head = QLabel(tr(f"Before {tr(what)} the 3D solids were checked and some problems were found. The result is "
                         "still made, but a solid that is not closed has holes in the export, and in a section "
                         "its outline is closed by a straight line."))
        head.setWordWrap(True)
        lay.addWidget(head)
        box = QPlainTextEdit()
        box.setReadOnly(True)
        box.setPlainText("\n".join(meshcheck.summarize(rep, 12, tr)))
        box.setMinimumSize(560, 260)
        lay.addWidget(box)
        lay.addWidget(QLabel(f"{tr(rep['engine'])}  ({rep['seconds']:.1f} s)"))
        row = QHBoxLayout()
        b_go = QPushButton(tr("Continue anyway"))
        b_fix = QPushButton(tr("Repair the solids and continue"))
        b_fix.setToolTip(tr("Welds close vertices, removes faces without area and duplicates, turns the faces "
                            "outwards and closes the holes that are a closed ring of edges."))
        b_fix.setEnabled(bool(rep["problem_solids"]))
        b_no = QPushButton(tr("Cancel"))
        b_go.clicked.connect(self.accept)
        b_fix.clicked.connect(self._fix)
        b_no.clicked.connect(self.reject)
        for b in (b_fix, b_go, b_no):               # the safe choice first and the default
            row.addWidget(b)
        (b_fix if rep["problem_solids"] else b_go).setDefault(True)
        lay.addLayout(row)

    def _fix(self):
        self.repair = True
        self.accept()


class ProjectSections:
    """The settings of single sections kept in the QGIS project (config.section_key, QgsProject entries)."""

    @staticmethod
    def names():
        proj = QgsProject.instance()
        out = []
        for key in proj.entryList(config.SECTION_SCOPE, config.SECTION_PREFIX) or []:
            text, ok = proj.readEntry(config.SECTION_SCOPE, f"{config.SECTION_PREFIX}/{key}")
            if ok:
                with contextlib.suppress(ValueError):
                    out.append(config.load_section(text)["name"])
        return sorted(set(out), key=str.casefold)

    @staticmethod
    def read(name):
        text, ok = QgsProject.instance().readEntry(config.SECTION_SCOPE, config.section_key(name))
        return config.load_section(text) if ok and text else None

    @staticmethod
    def write(name, text):
        proj = QgsProject.instance()
        existing = ProjectSections.names()
        if name not in existing and len(existing) >= config.MAX_SECTIONS_IN_PROJECT:
            raise ValueError("too many sections are stored in the project")
        if not proj.writeEntry(config.SECTION_SCOPE, config.section_key(name), text):
            raise ValueError("the project did not accept the settings")

    @staticmethod
    def remove(name):
        QgsProject.instance().removeEntry(config.SECTION_SCOPE, config.section_key(name))


class SectionStylePanel(QGroupBox):
    """Print scale, labels and legend of ONE section, with saving to / restoring from the project."""

    def __init__(self, style, name, parent=None):
        super().__init__("Print scale, labels and legend", parent)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.sp_h = QSpinBox()
        self.sp_h.setRange(0, section_labels.MAX_SCALE)
        self.sp_h.setSingleStep(100)
        self.sp_h.setPrefix("1 : ")
        self.sp_h.setSpecialValueText("Auto (fit to the window)")
        self.sp_v = QSpinBox()
        self.sp_v.setRange(0, section_labels.MAX_SCALE)
        self.sp_v.setSingleStep(10)
        self.sp_v.setPrefix("1 : ")
        self.sp_v.setSpecialValueText("Same as horizontal")
        self.sp_e = QDoubleSpinBox()
        self.sp_e.setRange(0, 100)
        self.sp_e.setDecimals(2)
        self.sp_e.setSpecialValueText("Auto")
        self.sp_e.setSuffix(" x")
        form.addRow("Horizontal scale", self.sp_h)
        form.addRow("Vertical scale", self.sp_v)
        form.addRow("Vertical exaggeration", self.sp_e)
        self.chk_legend = QCheckBox("Legend: only the lithologies present in the section")
        self.chk_declutter = QCheckBox("Move overlapping labels apart")
        self.cb_sheet = QComboBox()
        self.cb_sheet.addItem("No sheet frame", "")
        for k, (nm, _w, _h) in section_labels.SHEETS.items():
            self.cb_sheet.addItem(nm, k)
        self.cb_sheet.setToolTip("Draws the outline of a sheet of paper (true size at the print scale) over the "
                                 "section, to see whether the drawing fits. It is not part of the exports.")
        form.addRow("Sheet frame (preview)", self.cb_sheet)
        self.lbl_info = QLabel("")
        self.lbl_info.setWordWrap(True)
        lay.addLayout(form)
        for w in (self.chk_declutter, self.chk_legend, self.lbl_info):
            lay.addWidget(w)
        self.set_values(style)
        _link_scale_spins(self.sp_h, self.sp_v, self.sp_e)
        self.sp_h.valueChanged.connect(self._info)
        self.sp_e.valueChanged.connect(self._info)
        self.ed_name = QLineEdit(name)
        self.ed_name.setMaxLength(120)
        self.cb_saved = QComboBox()
        self.cb_saved.setMinimumWidth(120)
        self.btn_save = QPushButton("Save to project")
        self.btn_restore = QPushButton("Restore")
        self.btn_delete = QPushButton("Delete")
        self.btn_save.setToolTip("Stores this section's scale, labels, legend, faults and edits in the QGIS "
                                 "project, under the name on the left.")
        row = QHBoxLayout()
        row.addWidget(QLabel("Section name"))
        row.addWidget(self.ed_name, 1)
        row.addWidget(self.btn_save)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Saved"))
        row2.addWidget(self.cb_saved, 1)
        row2.addWidget(self.btn_restore)
        row2.addWidget(self.btn_delete)
        lay.addLayout(row2)
        self.refresh_saved()
        self._geo = None

    def set_values(self, style):
        h = int(style.get("hscale") or 0)
        e = float(style.get("vexag") or 0)
        for w in (self.sp_h, self.sp_v, self.sp_e):
            w.blockSignals(True)
        self.sp_h.setValue(h)
        self.sp_e.setValue(min(100.0, e))
        self.sp_v.setValue(int(round(section_labels.vscale_from_vexag(h, e))) if h and e > 0 else 0)
        for w in (self.sp_h, self.sp_v, self.sp_e):
            w.blockSignals(False)
        self.chk_legend.setChecked(bool(style.get("legend_present", True)))
        self.chk_declutter.setChecked(bool(style.get("declutter", True)))
        i = self.cb_sheet.findData(style.get("sheet", ""))
        self.cb_sheet.setCurrentIndex(max(0, i))

    def values(self):
        h, v = self.sp_h.value(), self.sp_v.value()
        return {"hscale": h, "vexag": (h / v) if h and v else self.sp_e.value(),
                "legend_present": self.chk_legend.isChecked(),
                "declutter": self.chk_declutter.isChecked(), "sheet": self.cb_sheet.currentData() or ""}

    def refresh_saved(self, select=None):
        try:
            names = ProjectSections.names()
        except (RuntimeError, ValueError):
            names = []
        self.cb_saved.clear()
        self.cb_saved.addItems(names)
        if select in names:
            self.cb_saved.setCurrentIndex(names.index(select))
        self.btn_restore.setEnabled(bool(names))
        self.btn_delete.setEnabled(bool(names))

    def update_info(self, scene):
        """The size of the drawing on paper (needs the section that is shown)."""
        self._geo = getattr(scene, "geo", None)
        self._info()

    def _info(self, *_):
        g = self._geo
        if not g or not g.get("span"):
            self.lbl_info.setText("")
            return
        h = self.sp_h.value()
        if h:
            w, hh = section_labels.section_size_mm(g["span"], g["zr"], h, self.values()["vexag"] or 1.0)
            self.lbl_info.setText(tr(f"On paper the drawing of the section is about {round(w)} x {round(hh)} mm "
                                     "(without the margins and the legend)."))
        else:
            n_scale = round(section_labels.scale_from_px_per_metre(g["kx"]))
            self.lbl_info.setText(tr("Without a print scale the section is fitted to the window; the scale is "
                                     f"1 : {n_scale}."))


class ExtFaultPanel(QGroupBox):
    """Source of the polygons and the fault lines of a section cut out of the 3D model: the faults can be hidden,
    renamed, given another dip and moved along the section; the polygons can be correlated from the boreholes
    of the corridor instead (correlation links and the faults between boreholes are then editable)."""

    def __init__(self, ext, parent=None):
        super().__init__("Section from the 3D model: polygons and faults", parent)
        self.ext = ext
        self.orig = [dict(f) for f in ext["faults"]]
        lay = QVBoxLayout(self)
        self.cb_src = QComboBox()
        self.cb_src.addItem("Polygons from the 3D model", False)
        self.cb_src.addItem("Polygons correlated from the boreholes", True)
        self.cb_src.setToolTip("The second choice draws the section like an ordinary one: the correlation links and "
                               "the faults between the boreholes can be edited. The fault lines of the 3D viewer, "
                               "the crossings and the extent of the section stay.")
        self.cb_src.setCurrentIndex(1 if ext.get("correlate") else 0)
        lay.addWidget(self.cb_src)
        lay.addWidget(QLabel("Fault lines of the 3D viewer (press 'Regenerate section' to apply):"))
        n = len(self.orig)
        self.tbl = QTableWidget(n, 4)
        self.tbl.setHorizontalHeaderLabels([tr(t) for t in ("Show", "Name", "Apparent dip [deg]", "Move [m]")])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.rows = []
        for k, f in enumerate(self.orig):
            chk = QCheckBox()
            chk.setChecked(True)
            name = QLineEdit(str(f.get("name") or f"F{k + 1}"))
            name.setMaxLength(64)
            dip = QDoubleSpinBox()
            dip.setRange(1, 90)
            dip.setDecimals(1)
            dip.setValue(min(90.0, max(1.0, float(f.get("apparent_dip") or 90.0))))
            mv = QDoubleSpinBox()
            mv.setRange(-1e6, 1e6)
            mv.setDecimals(1)
            for col, w in enumerate((chk, name, dip, mv)):
                self.tbl.setCellWidget(k, col, w)
            self.rows.append((chk, name, dip, mv))
        self.tbl.setVisible(n > 0)
        if n == 0:
            lay.addWidget(QLabel("The section is not crossed by any fault of the 3D viewer."))
        lay.addWidget(self.tbl)

    def polygons_from_boreholes(self):
        return bool(self.cb_src.currentData())

    def values(self):
        out = []
        for f, (chk, name, dip, mv) in zip(self.orig, self.rows):
            od = float(f.get("apparent_dip") or 90.0)
            out.append({"show": chk.isChecked(), "name": name.text().strip(),
                        "dip": None if abs(dip.value() - od) < 0.05 else dip.value(), "shift": mv.value()})
        return out

    def set_values(self, values, correlate=None):
        if correlate is not None:
            self.cb_src.setCurrentIndex(1 if correlate else 0)
        for v, (chk, name, dip, mv) in zip(values, self.rows):
            chk.setChecked(bool(v["show"]))
            if v["name"]:
                name.setText(v["name"])
            if v["dip"] is not None:
                dip.setValue(v["dip"])
            mv.setValue(v["shift"])

    def apply(self):
        """Write the edited fault lines and the source of the polygons into the `ext` of the section."""
        faults = []
        for f, v in zip(self.orig, self.values()):
            if v["show"]:
                faults.append(core.edit_fault_line(f, v["dip"], v["shift"], v["name"] or None))
        self.ext["faults"] = faults
        self.ext["correlate"] = self.polygons_from_boreholes()


class SectionViewer(QDialog):
    def __init__(self, scene, parent=None, proj=None, rebuild=None, strat0=True,
                 title="Geological cross section", from_3d=False, ties=False, style=None, ext=None,
                 section_name=None):
        """from_3d: the section was cut out of the 3D model in the 3D viewer (0.29.0) - the polygons are not
        correlated from the boreholes, so the panel of faults between boreholes works only when the polygons are
        correlated on request (ExtFaultPanel, 0.29.2), and the editing tools are offered even with fewer than two
        boreholes in the corridor.  style = the dict the build function reads (print scale, labels, legend),
        ext = the section of the 3D model (its fault lines and source of polygons are edited)."""
        super().__init__(parent)
        self.setWindowTitle(tr(title))
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
        editable = proj is not None and rebuild is not None and (len(proj) > 1 or from_3d)
        # the window with the editing panel is wider: the panel needs ~620 px, the section
        # keeps about the width it had
        _fit_to_screen(self, 1900 if editable else 1550, 780, 0.97 if editable else 0.9)
        self.scene = scene
        self.rebuild = rebuild
        self.view = _View(scene)
        self.view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.view.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        lay = QVBoxLayout(self)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.split = split
        split.addWidget(self.view)
        self.panel = None
        self.btn_regen = None
        self.editor = None
        self.applied_faults = None                # the faults of the last (re)generation
        self.style = style
        self.style_panel = None
        self.ext_panel = None
        self.section_name = section_name or title
        self._strat0 = strat0
        self.chk_v_strat = None
        self.sl_vex = None
        self._side_boxes = []
        self._side_wrap = None
        if editable:
            side = QWidget()
            sl = QVBoxLayout(side)
            self.chk_v_strat = QCheckBox("Show stratigraphic boundaries")
            self.chk_v_strat.setChecked(strat0)
            self.chk_v_ground = QCheckBox("Show ground surface line (green)")
            self.chk_v_ground.setChecked(False)
            self.chk_v_hatch = QCheckBox("Lithologic patterns (FGDC)")
            self.chk_v_hatch.setChecked(False)
            self.chk_v_strat.toggled.connect(self._apply_visibility)
            self.chk_v_ground.toggled.connect(self._apply_visibility)
            self.chk_v_hatch.toggled.connect(self._apply_visibility)
            self.chk_v_ties = None
            if ties:                                  # the crossings with the other sections of a batch (0.29.1)
                self.chk_v_ties = QCheckBox("Show the crossings with the other sections (tie-lines)")
                self.chk_v_ties.setChecked(True)
                self.chk_v_ties.toggled.connect(self._apply_visibility)
            self.chk_v_breaks = None
            if (getattr(scene, "geo", None) or {}).get("break_items"):        # a broken line (0.32.1)
                self.chk_v_breaks = QCheckBox("Show the kinks of the section line (K1, K2 ...)")
                self.chk_v_breaks.setChecked(True)
                self.chk_v_breaks.toggled.connect(self._apply_visibility)
            # 0.32.4: every group of the settings is a fold-away box, closed at the start; only "Display" is open
            box_disp = _collapsible("Display")
            dl = QVBoxLayout(box_disp)
            for chk in (self.chk_v_strat, self.chk_v_ground, self.chk_v_hatch, self.chk_v_ties, self.chk_v_breaks):
                if chk is not None:
                    dl.addWidget(chk)
            sl.addWidget(box_disp)
            self._side_boxes = [box_disp]
            if rebuild is not None and style is not None:     # the vertical exaggeration (0.32.0, moved here 0.32.4)
                box_vex = self._vexag_box()
                sl.addWidget(box_vex)
                self._side_boxes.append(box_vex)
            self.editor = SectionEditor(self, proj)
            self.view.editor = self.editor
            self._side_boxes.append(self._boxed(sl, self.editor, "Edit section (geologist's corrections)"))
            if from_3d and ext is not None:
                self.ext_panel = ExtFaultPanel(ext)
                self._side_boxes.append(
                    self._boxed(sl, self.ext_panel, "Section from the 3D model: polygons and faults"))
            if len(proj) > 1:
                self.panel = FaultPanel(proj)
                self._side_boxes.append(self._boxed(sl, self.panel, "Faults"))
                if from_3d:                           # between boreholes only when the polygons come from them
                    self.panel.setEnabled(self.ext_panel is not None and self.ext_panel.polygons_from_boreholes())
                    if self.ext_panel is not None:
                        self.ext_panel.cb_src.currentIndexChanged.connect(
                            lambda *_: self.panel.setEnabled(self.ext_panel.polygons_from_boreholes()))
            if style is not None:
                self.style_panel = SectionStylePanel(style, self.section_name)
                self._side_boxes.append(self._boxed(sl, self.style_panel, "Print scale, labels and legend"))
                self.style_panel.btn_save.clicked.connect(self.save_section_settings)
                self.style_panel.btn_restore.clicked.connect(self.restore_section_settings)
                self.style_panel.btn_delete.clicked.connect(self.delete_section_settings)
                self.style_panel.update_info(scene)
                self.style_panel.cb_sheet.currentIndexChanged.connect(self._update_sheet)
                self.style_panel.sp_h.valueChanged.connect(self._update_sheet)
                self.style_panel.sp_e.valueChanged.connect(self._update_sheet)
                self._update_sheet()
            btn = QPushButton("Regenerate section")     # placed in the bottom row (below)
            btn.clicked.connect(self.regenerate)
            self.btn_regen = btn
            sl.addStretch()
            scroll = QScrollArea()                 # the panel with the editing tools is tall
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(side)
            for box in self._side_boxes[1:]:                # after the content is in: fold (only Display stays open)
                _fold(box)
            # the whole side part: a handle on its edge (like the side menu of mapy.com) + the heading Settings + boxes
            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.setSpacing(0)
            self.btn_side = QToolButton()
            self.btn_side.setText("\u203a")
            self.btn_side.setAutoRaise(True)
            self.btn_side.setFixedWidth(18)
            self.btn_side.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
            self.btn_side.setToolTip("Hide the settings to the edge of the window / show them again")
            self.btn_side.clicked.connect(self._toggle_side)
            self._side_content = QWidget()
            cl = QVBoxLayout(self._side_content)
            cl.setContentsMargins(0, 0, 0, 0)
            head = QLabel("Settings")
            head.setStyleSheet("font-size: 15px; font-weight: bold; padding: 2px 4px;")
            cl.addWidget(head)
            cl.addWidget(scroll, 1)
            wl.addWidget(self.btn_side)
            wl.addWidget(self._side_content, 1)
            self._side_wrap = wrap
            scroll.setMinimumWidth(430)
            split.addWidget(wrap)
            split.setChildrenCollapsible(False)
            split.setStretchFactor(0, 3)
            split.setStretchFactor(1, 2)
            split.setSizes([max(600, self.width() - 490), 490])
            self._side_width = 490
        lay.addWidget(split, 1)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        row = QHBoxLayout()
        self._export_row = row
        for label, fn in (("Fit", self.fit), ("Export PNG", self.export_png),
                          ("Export SVG", self.export_svg), ("Export PDF", self.export_pdf)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addWidget(QLabel("Mouse wheel = zoom, Shift + wheel = scroll up / down, drag = pan "
                             "(editing tools: middle button = pan)"))
        row.addStretch()
        if self.btn_regen is not None:
            row.addWidget(self.btn_regen)               # always visible, not in the scrolling panel
        lay.addLayout(row)
        self._apply_visibility()
        if self.editor is not None:
            self.editor.scene_changed()

    def _boxed(self, layout, panel, title):
        """The panel (a group box with its own title) inside a fold-away box; returns the box."""
        box = _collapsible(title)
        bl = QVBoxLayout(box)
        panel.setTitle("")
        panel.setFlat(True)
        bl.addWidget(panel)
        layout.addWidget(box)
        return box

    def _toggle_side(self):
        """Hide the settings to the edge (only the handle stays) or show them again."""
        wrap, content, split = self._side_wrap, self._side_content, self.split
        total = sum(split.sizes())
        if content.isVisible():
            self._side_width = max(wrap.width(), 300)
            content.hide()
            w = self.btn_side.width()
            wrap.setMinimumWidth(w)
            wrap.setMaximumWidth(w)
            split.setSizes([total - w, w])
            self.btn_side.setText("\u2039")
        else:
            content.show()
            wrap.setMinimumWidth(430 + self.btn_side.width())
            wrap.setMaximumWidth(16777215)
            split.setSizes([max(300, total - self._side_width), self._side_width])
            self.btn_side.setText("\u203a")
        QTimer.singleShot(0, self.fit_width)

    # ---- vertical exaggeration in the settings (0.32.4: the height and the length separately, as N : 1 to reality)
    VEX_STEPS = 10                                  # the slider counts in tenths: 1..400 = 0.1x .. 40x
    VEX_MAX_SLIDER = 400
    VEX_MAX = 100.0

    def _vexag_box(self):
        """The fold-away box "Scale and vertical exaggeration": the stretch of the HEIGHT and of the LENGTH of the
        profile against reality (1 : 1 = true scale, 2 : 1 = twice as large) and their ratio V : H, which is what
        the section is drawn with.  A change rebuilds the section after a short pause (the correlation is
        calculated again) and fits its WIDTH to the window; a taller drawing is reached with the vertical scroll
        bar (or Shift + wheel)."""
        box = _collapsible("Scale and vertical exaggeration")
        lay = QVBoxLayout(box)
        form = QFormLayout()
        self.sp_vex_h = QDoubleSpinBox()
        self.sp_vex_l = QDoubleSpinBox()
        for sp, tip in ((self.sp_vex_h, "How many times the HEIGHT of the profile is enlarged against reality "
                                        "(2 : 1 = twice as high as it is)."),
                        (self.sp_vex_l, "How many times the LENGTH of the profile is enlarged against reality "
                                        "(0.5 : 1 = the profile is drawn half as long as it is).")):
            sp.setRange(0.1, self.VEX_MAX)
            sp.setDecimals(2)
            sp.setSingleStep(0.5)
            sp.setSuffix(" : 1")
            sp.setToolTip(tip)
        self._vex_h, self._vex_l = 1.0, 1.0
        form.addRow("Height (against reality)", self.sp_vex_h)
        form.addRow("Length (against reality)", self.sp_vex_l)
        lay.addLayout(form)
        self.sl_vex = QSlider(Qt.Orientation.Horizontal)
        self.sl_vex.setRange(1, self.VEX_MAX_SLIDER)
        self.sl_vex.setPageStep(self.VEX_STEPS)
        self.sl_vex.setToolTip("Vertical exaggeration V : H = height / length. A tall drawing goes beyond the window: "
                               "use the vertical scroll bar or Shift + the mouse wheel. 'Fit' shows the whole "
                               "drawing again.")
        lay.addWidget(self.sl_vex)
        self.lbl_vex = QLabel("")
        self.lbl_vex.setWordWrap(True)
        lay.addWidget(self.lbl_vex)
        self.btn_vex_auto = QPushButton("Auto")
        self.btn_vex_auto.setToolTip("The exaggeration that fits the section into the window (the height of the "
                                     "drawing is about 45 % of its width); the length is 1 : 1.")
        lay.addWidget(self.btn_vex_auto)
        self._vex_timer = QTimer(self)
        self._vex_timer.setSingleShot(True)
        self._vex_timer.setInterval(350)
        self._vex_timer.timeout.connect(self._vexag_apply)
        self.sl_vex.valueChanged.connect(self._vexag_from_slider)
        self.sl_vex.sliderReleased.connect(self._vexag_apply)
        self.sp_vex_h.valueChanged.connect(self._vexag_from_spin)
        self.sp_vex_l.valueChanged.connect(self._vexag_from_spin)
        self.btn_vex_auto.clicked.connect(self._vexag_auto)
        self._vexag_sync()
        return box

    @staticmethod
    def _vex_text(h, length, ratio, auto):
        """The sentence under the controls: the ratio of the exaggeration and what it means against reality."""
        txt = (tr("Result: V : H = ") + f"{ratio:.2f} : 1" + tr(" (height ") + f"{h:g} : 1"
               + tr(", length ") + f"{length:g} : 1)")
        return txt + (tr(" - automatic") if auto else "")

    def _vexag_effective(self):
        g = getattr(self.scene, "geo", None) or {}
        return (g["ky"] / g["kx"]) if g.get("kx") and g.get("ky") else 1.0

    def _vexag_sync(self):
        """The controls show the exaggeration of the section that is drawn: the length keeps its value (1 : 1 for
        the automatic one) and the height follows, so that height / length = V : H."""
        if getattr(self, "sl_vex", None) is None:
            return
        auto = not (self.style or {}).get("vexag")
        eff = max(0.1, min(self.VEX_MAX, self._vexag_effective()))
        length = 1.0 if auto else self._vex_l
        h = eff * length
        if h > self.VEX_MAX:                                # the pair must stay in the range of the boxes
            length, h = self.VEX_MAX / eff, self.VEX_MAX
        if h < 0.1:
            length, h = 0.1 / eff, 0.1
        self._vex_h, self._vex_l = round(h, 2), round(length, 2)
        widgets = (self.sl_vex, self.sp_vex_h, self.sp_vex_l)
        for w in widgets:
            w.blockSignals(True)
        self.sp_vex_h.setValue(self._vex_h)
        self.sp_vex_l.setValue(self._vex_l)
        self.sl_vex.setValue(min(self.VEX_MAX_SLIDER, max(1, int(round(eff * self.VEX_STEPS)))))
        for w in widgets:
            w.blockSignals(False)
        self.lbl_vex.setText(self._vex_text(self._vex_h, self._vex_l, eff, auto))

    def _vexag_ratio(self):
        return self.sp_vex_h.value() / max(self.sp_vex_l.value(), 1e-9)

    def _vexag_from_slider(self, v):
        """The slider sets V : H; the length stays, the height follows."""
        ratio = v / float(self.VEX_STEPS)
        h = min(self.VEX_MAX, max(0.1, ratio * self.sp_vex_l.value()))
        self.sp_vex_h.blockSignals(True)
        self.sp_vex_h.setValue(h)
        self.sp_vex_h.blockSignals(False)
        self.lbl_vex.setText(self._vex_text(self.sp_vex_h.value(), self.sp_vex_l.value(), self._vexag_ratio(), False))
        if not self.sl_vex.isSliderDown():              # a key or the wheel: wait for the pause; a drag: the release
            self._vex_timer.start()

    def _vexag_from_spin(self, _v):
        ratio = self._vexag_ratio()
        self.sl_vex.blockSignals(True)
        self.sl_vex.setValue(min(self.VEX_MAX_SLIDER, max(1, int(round(ratio * self.VEX_STEPS)))))
        self.sl_vex.blockSignals(False)
        self.lbl_vex.setText(self._vex_text(self.sp_vex_h.value(), self.sp_vex_l.value(), ratio, False))
        self._vex_timer.start()

    def _vexag_apply(self):
        self._vex_timer.stop()
        v = round(self._vexag_ratio(), 2)
        self._vex_h, self._vex_l = self.sp_vex_h.value(), self.sp_vex_l.value()
        if abs(v - self._vexag_effective()) < 0.005 and (self.style or {}).get("vexag"):
            return                                       # nothing changed
        self.set_vexag(v)

    def _vexag_auto(self):
        self._vex_timer.stop()
        self._vex_l = 1.0
        self.set_vexag(0.0)

    def set_vexag(self, value):
        """Draw the section with another vertical exaggeration (0 = auto); the style of the section, the panel of
        the print scale and the controls under the view follow."""
        self.style["vexag"] = float(value)
        sp = self.style_panel
        if sp is not None:
            sp.set_values({**sp.values(), "vexag": float(value)})
        bar = self.view.verticalScrollBar()
        frac = (bar.value() / float(bar.maximum())) if bar.maximum() > 0 else 0.0    # the part that was looked at
        if self.regenerate(keep_view=True, fit_width=True) is not False:
            bar = self.view.verticalScrollBar()
            bar.setValue(int(round(frac * bar.maximum())))
        self._vexag_sync()

    def fit_width(self):
        """Zoom so that the whole WIDTH of the drawing is visible; a taller drawing (a large vertical exaggeration)
        goes beyond the window and the vertical scroll bar shows the rest."""
        r = self.scene.sceneRect()
        if r.width() <= 0 or r.height() <= 0:
            return
        view = self.view
        fw = 2 * view.frameWidth()
        avail_w, avail_h = view.width() - fw, view.height() - fw
        scale = avail_w / r.width()
        if r.height() * scale > avail_h:                 # a vertical scroll bar will take its width
            scale = (avail_w - view.verticalScrollBar().sizeHint().width()) / r.width()
        scale = max(scale * 0.99, 1e-6)
        view.resetTransform()
        view.scale(scale, scale)
        view.centerOn(QPointF(r.center().x(), r.top()))

    def _apply_visibility(self, *_):
        geo = getattr(self.scene, "geo", None)
        if not geo:
            return
        if self.chk_v_strat is None:      # single-borehole section: no side panel
            for it in geo.get("strat_items", []):
                it.setVisible(self._strat0)
            return
        _show_section_groups(self.scene, self.visible_groups())

    def visible_groups(self):
        """The check boxes of the box 'Display' as {group: shown} (only of a window with the side panel)."""
        boxes = {"strat": self.chk_v_strat, "ground": self.chk_v_ground, "hatch": self.chk_v_hatch,
                 "ties": getattr(self, "chk_v_ties", None), "breaks": getattr(self, "chk_v_breaks", None)}
        return {k: c.isChecked() for k, c in boxes.items() if c is not None}

    # ---- settings of this section kept in the QGIS project (0.29.2)
    def _section_settings(self):
        sp = self.style_panel
        st = dict(self.style)
        st.update(sp.values())
        faults = {}
        if self.panel is not None and self.panel.isEnabled():
            faults = {str(k): v for k, v in self.panel.faults().items()}
        edits = None
        if self.editor is not None and not self.editor.state.is_empty():
            edits = self.editor.state.to_json()
        return config.make_section(
            sp.ed_name.text().strip(), st, faults,
            self.ext_panel.values() if self.ext_panel is not None else [],
            self.ext_panel.polygons_from_boreholes() if self.ext_panel is not None else None,
            edits, _plugin_version())

    def save_section_settings(self):
        sp = self.style_panel
        try:
            text = config.dump_section(self._section_settings())
            ProjectSections.write(sp.ed_name.text().strip(), text)
        except ValueError as e:
            QMessageBox.warning(self, "Save the section", str(e))
            return
        sp.refresh_saved(sp.ed_name.text().strip())
        QMessageBox.information(self, "Save the section",
                                f"The settings of the section '{sp.ed_name.text().strip()}' are stored in the QGIS "
                                "project. Save the project to keep them.")

    def delete_section_settings(self):
        sp = self.style_panel
        name = sp.cb_saved.currentText()
        if name and QMessageBox.question(
                self, "Delete", f"Remove the stored settings of the section '{name}' from the project?"
                ) == QMessageBox.StandardButton.Yes:
            ProjectSections.remove(name)
            sp.refresh_saved()

    def restore_section_settings(self):
        sp = self.style_panel
        name = sp.cb_saved.currentText()
        try:
            data = ProjectSections.read(name) if name else None
            if data is None:
                return
            new_edits = _edits.SectionEdits.from_json(data["edits"]) if data["edits"] else None
        except (ValueError, KeyError, TypeError) as e:
            QMessageBox.warning(self, "Restore the section", f"The stored settings cannot be used:\n{e}")
            return
        st = data["style"]
        self.style.update({"label_level": st["label_level"], "alpha": st["alpha"]})
        sp.set_values(st)
        sp.ed_name.setText(data["name"])
        if self.ext_panel is not None:
            self.ext_panel.set_values(data["ext_faults"], data["correlate"])
            self.ext_panel.apply()
        if self.panel is not None:
            self.panel.set_faults(data["faults"])
        self.applied_faults = (self.panel.faults() or None) if self.panel is not None else None
        self.style.update(sp.values())
        if new_edits is not None and self.editor is not None:
            self.editor.sel = None
            ok = self.editor._commit(new_edits, "Settings restored.")
        else:
            ok = self.regenerate()
        if ok is not False:
            self.fit()

    def mark_stale(self):
        """The data were loaded again: Regenerate would redraw the OLD set of boreholes, so it is
        switched off; the drawing stays available (view, export) and a new section can be drawn."""
        if self.editor is not None:
            self.editor.mark_stale()
        if self.btn_regen is not None:
            self.btn_regen.setEnabled(False)
            self.btn_regen.setToolTip(tr("The data were loaded again after this section was drawn. "
                                         "Draw the section again to use the new data."))
            self.btn_regen.setText(tr("Regenerate section (data reloaded - draw the section again)"))
        self.setWindowTitle(self.windowTitle() + tr(" [old data]"))

    def regenerate(self, keep_view=False, quiet=False, fit_width=False):
        """Build the section again (faults of the panel + the edits of the editing tools).
        keep_view: the zoom and the position are kept (used after every edit); with fit_width the zoom is set so that
        the whole width of the drawing is visible (a change of the vertical exaggeration, 0.32.0).
        Returns False when the section could not be built."""
        if keep_view and self.editor is not None:
            faults = self.applied_faults          # an edit does not pick up unfinished fault inputs
        else:
            faults = (self.panel.faults() or None) if self.panel is not None else None
            self.applied_faults = faults
            if self.style_panel is not None and self.style is not None:
                self.style.update(self.style_panel.values())
            if self.ext_panel is not None:
                self.ext_panel.apply()
        edits = self.editor.state if self.editor is not None else None
        try:
            with _busy():
                scene = self.rebuild(faults, edits)
        except Exception as e:
            if not quiet:                       # quiet: the second try after a failed edit
                QMessageBox.critical(self, "Error", f"{type(e).__name__}: {e}")
            return False
        old = self.scene
        view_tr = self.view.transform()
        centre = self.view.mapToScene(self.view.viewport().rect().center())
        base = getattr(self, "_sheet_base", None)      # without the frame of the paper sheet (0.32.7)
        rect = old.sceneRect() if base is None else base
        self.scene = scene
        self.view.setScene(scene)
        if keep_view and not fit_width:
            scene.setSceneRect(rect.united(scene.sceneRect()))
        old.deleteLater()
        self._apply_visibility()
        if self.style_panel is not None:
            self.style_panel.update_info(scene)
            self._sheet_items, self._sheet_base = [], None       # they belonged to the old scene
            self._update_sheet()
        if keep_view and not fit_width:                # after the sheet: the view may look at its frame
            self.view.setTransform(view_tr)
            self.view.centerOn(centre)
        if not keep_view:
            self.fit()
        elif fit_width:
            self.fit_width()
        self._vexag_sync()
        if self.editor is not None:
            self.editor.scene_changed()
        return True

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_translated", False):
            self._translated = True
            retranslate(self)
        self.fit()
        QTimer.singleShot(0, self._trim_height)

    def _trim_height(self):
        """The section is wide and low: shrink the window so that no empty band is left below
        the drawing and below the buttons."""
        if self.isMaximized() or self.isFullScreen():
            return
        r = self.scene.sceneRect()
        vp = self.view.viewport()
        if r.width() <= 0 or r.height() <= 0 or vp.width() <= 0:
            return
        extra = vp.height() - int(vp.width() * r.height() / r.width()) - 6
        if extra > 20:
            side = getattr(self, "_side_panel", None)      # the side panel of the log windows
            floor = 300 if side is None else max(300, side.sizeHint().height() + 60)
            self.resize(self.width(), max(self.height() - extra, floor))
            self.fit()

    def fit(self):
        self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _ask(self, filt, ext):
        path, _ = QFileDialog.getSaveFileName(self, "Export", "", filt)
        if path and not path.lower().endswith(ext):
            path += ext
            if not _replace_ok(self, path):
                return ""
        return path

    # --- sheet preview (0.30.3): a frame of the paper over the section, never part of an export
    def _update_sheet(self, *_):
        sp = self.style_panel
        old = getattr(self, "_sheet_items", [])
        for it in old:
            with contextlib.suppress(RuntimeError):
                if it.scene() is not None:
                    it.scene().removeItem(it)
        self._sheet_items = []
        base = getattr(self, "_sheet_base", None)
        if base is not None:
            self.scene.setSceneRect(base)
        self._sheet_base = None
        key = sp.values().get("sheet") if sp is not None else ""
        if not key:
            return
        base = QRectF(self.scene.sceneRect())
        try:
            sw, sh = section_labels.sheet_size_mm(key)
        except ValueError:
            return
        px = section_labels.PX_PER_MM
        h = sp.sp_h.value()
        frame = QGraphicsRectItem(QRectF(base.left(), base.top(), sw * px, sh * px))
        pen = QPen(QColor(0, 90, 200))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        pen.setWidth(2)
        frame.setPen(pen)
        frame.setZValue(1e6)
        text = f"{section_labels.SHEETS[key][0]}  {sw:g} x {sh:g} mm"
        if h:
            g = getattr(self.scene, "geo", None) or {}
            if g.get("span"):
                w, hh = section_labels.section_size_mm(g["span"], g["zr"], h, sp.values()["vexag"] or 1.0)
                ok = section_labels.fits_sheet(key, w, hh)
                text += tr(f" - drawing {round(w)} x {round(hh)} mm: ") + (tr("fits") if ok else tr("does not fit"))
        else:
            text += tr(" (set a print scale for the true size)")
        label = QGraphicsSimpleTextItem(text)
        label.setBrush(QBrush(QColor(0, 90, 200)))
        label.setPos(base.left() + 4, base.top() + sh * px + 2)
        label.setZValue(1e6)
        for it in (frame, label):
            self.scene.addItem(it)
            self._sheet_items.append(it)
        self._sheet_base = base
        self.scene.setSceneRect(base.united(frame.rect()).united(label.sceneBoundingRect()))

    @staticmethod
    def _plain_export(fn):
        """The exports leave the sheet preview out."""
        def wrapper(self, *a, **k):
            items = getattr(self, "_sheet_items", [])
            base = getattr(self, "_sheet_base", None)
            if not items or base is None:
                return fn(self, *a, **k)
            wide = self.scene.sceneRect()
            for it in items:
                it.setVisible(False)
            self.scene.setSceneRect(base)
            try:
                return fn(self, *a, **k)
            finally:
                self.scene.setSceneRect(wide)
                for it in items:
                    it.setVisible(True)
        wrapper.__name__ = fn.__name__
        wrapper.__doc__ = fn.__doc__
        return wrapper

    MAX_PNG_PIXELS = 100_000_000          # 400 MB of ARGB32; more would freeze or crash QGIS
    MAX_PNG_SIDE = 30000                  # the raster paint engine works up to 32767 px

    @_plain_export.__func__
    def export_png(self):
        r = self.scene.sceneRect()
        if not (math.isfinite(r.width()) and math.isfinite(r.height())) \
                or r.width() <= 0 or r.height() <= 0:
            QMessageBox.warning(self, "Export", "The scene is empty - nothing to export.")
            return
        items = ["1x (screen size)", "2x (default)", "3x", "4x"]
        choice, ok = QInputDialog.getItem(self, "PNG export", "Resolution:", items, 1, False)
        if not ok:
            return
        scale = float(items.index(choice) + 1)
        # the largest scale that keeps the image within the pixel and side limits
        fit = min(scale, math.sqrt(self.MAX_PNG_PIXELS / (r.width() * r.height())),
                  self.MAX_PNG_SIDE / max(r.width(), r.height()))
        if fit < 0.25:
            QMessageBox.warning(self, "Export", "The section is too large for a PNG image even "
                                "at a low resolution. Export it to SVG or PDF instead.")
            return
        if fit < scale:
            w, h = int(r.width() * fit), int(r.height() * fit)
            if QMessageBox.question(
                    self, "Export",
                    f"At {scale:g}x the image would be too large. Export it at a reduced "
                    f"resolution ({w} x {h} px) instead?") != QMessageBox.StandardButton.Yes:
                return
            scale = fit
        path = self._ask("PNG (*.png)", ".png")
        if not path:
            return
        w, h = max(1, int(r.width() * scale)), max(1, int(r.height() * scale))
        try:
            img = QImage(w, h, QImage.Format.Format_ARGB32)
        except (MemoryError, ValueError, OverflowError):
            img = None
        if img is None or img.isNull():                  # no memory / over the QImage limit
            QMessageBox.warning(self, "Export", "The image could not be created (not enough "
                                "memory). Choose a lower resolution or export to SVG or PDF.")
            return
        img.fill(Qt.GlobalColor.white)
        p = QPainter(img)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            self.scene.render(p, QRectF(img.rect()), r)
        finally:
            p.end()
        if not img.save(path):
            QMessageBox.warning(self, "Export", f"Could not write the file:\n{path}")

    @_plain_export.__func__
    def export_svg(self):
        path = self._ask("SVG (*.svg)", ".svg")
        if not path:
            return
        r = self.scene.sceneRect()
        if not (math.isfinite(r.width()) and math.isfinite(r.height())) \
                or r.width() <= 0 or r.height() <= 0:
            QMessageBox.warning(self, "Export", "The scene is empty - nothing to export.")
            return
        existed = os.path.exists(path)
        try:
            with open(path, "ab"):                  # can the file be written (not locked)?
                pass
        except OSError as e:
            QMessageBox.warning(self, "Export", f"Could not write the file:\n{path}\n{e}")
            return
        g = QSvgGenerator()
        g.setFileName(path)
        g.setSize(r.size().toSize())
        g.setViewBox(QRectF(0, 0, r.width(), r.height()))
        if _scaled_scene(self.scene):
            g.setResolution(96)                      # a unit = 1/96 inch: the print scale is true
        p = QPainter(g)
        if not p.isActive():
            if not existed:                          # the probe above created an empty file
                with contextlib.suppress(OSError):
                    os.remove(path)
            QMessageBox.warning(self, "Export", f"Could not write the SVG:\n{path}")
            return
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            self.scene.render(p, QRectF(0, 0, r.width(), r.height()), r)
        except BaseException:
            p.end()
            if not existed:                          # no empty file of the probe stays behind after an error
                with contextlib.suppress(OSError):
                    os.remove(path)
            raise
        finally:
            p.end()                                  # also when the rendering fails

    @_plain_export.__func__
    def export_pdf(self):
        path = self._ask("PDF (*.pdf)", ".pdf")
        if not path:
            return
        r = self.scene.sceneRect()
        if not (math.isfinite(r.width()) and math.isfinite(r.height())) \
                or r.width() <= 0 or r.height() <= 0:
            QMessageBox.warning(self, "Export", "The scene is empty - nothing to export.")
            return
        w = _pdf_writer(path, self.scene)
        p = QPainter()
        if not p.begin(w):
            QMessageBox.warning(self, "Export",
                                f"Could not write the PDF (is it open in another program?):\n{path}")
            return
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            target = QRectF(0, 0, p.device().width(), p.device().height())
            self.scene.render(p, target, self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        finally:
            p.end()                                  # also when the rendering fails


# ---- export of a scene without a window (batch export of the sections cut from the 3D model, 0.29.1)
def _scene_size_ok(scene):
    r = scene.sceneRect()
    return math.isfinite(r.width()) and math.isfinite(r.height()) and r.width() > 0 and r.height() > 0


def write_scene_png(scene, path, scale=2.0):
    """The scene as a PNG image; None when it worked, else the problem as a text."""
    if not _scene_size_ok(scene):
        return "The scene is empty - nothing to export."
    r = scene.sceneRect()
    fit = min(float(scale), math.sqrt(SectionViewer.MAX_PNG_PIXELS / (r.width() * r.height())),
              SectionViewer.MAX_PNG_SIDE / max(r.width(), r.height()))
    if fit < 0.25:
        return "The section is too large for a PNG image (export it to SVG or PDF)."
    w, h = max(1, int(r.width() * fit)), max(1, int(r.height() * fit))
    try:
        img = QImage(w, h, QImage.Format.Format_ARGB32)
    except (MemoryError, ValueError, OverflowError):
        img = None
    if img is None or img.isNull():
        return "The image could not be created (not enough memory)."
    img.fill(Qt.GlobalColor.white)
    p = QPainter(img)
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        scene.render(p, QRectF(img.rect()), r)
    finally:
        p.end()
    return None if img.save(path) else f"Could not write the file {path}"


def _scaled_scene(scene):
    """True for a section drawn with a print scale (core: SECTION_STYLE hscale): it is exported at its true size."""
    geo = getattr(scene, "geo", None)
    return bool(geo and geo.get("h_scale"))


def _pdf_writer(path, scene):
    """A4 (portrait or landscape) for a section fitted to the window; a page of exactly the size of the drawing
    for a section with a print scale (a scene unit is a pixel of 96 dpi), so 1 m of the terrain is true to scale."""
    w = QPdfWriter(path)
    r = scene.sceneRect()
    if _scaled_scene(scene):
        k = 25.4 / 96.0
        w.setPageSize(QPageSize(QSizeF(r.width() * k, r.height() * k), QPageSize.Unit.Millimeter))
        w.setPageMargins(QMarginsF(0, 0, 0, 0))
    else:
        w.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        w.setPageOrientation(QPageLayout.Orientation.Portrait if r.height() > r.width()
                             else QPageLayout.Orientation.Landscape)
    return w


def write_scene_svg(scene, path):
    if not _scene_size_ok(scene):
        return "The scene is empty - nothing to export."
    r = scene.sceneRect()
    g = QSvgGenerator()
    g.setFileName(path)
    g.setSize(r.size().toSize())
    g.setViewBox(QRectF(0, 0, r.width(), r.height()))
    if _scaled_scene(scene):
        g.setResolution(96)                         # a unit = 1/96 inch: the print scale is true
    p = QPainter(g)
    if not p.isActive():
        with contextlib.suppress(OSError):
            os.remove(path)
        return f"Could not write the SVG {path}"
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        scene.render(p, QRectF(0, 0, r.width(), r.height()), r)
    finally:
        p.end()
    return None


def write_scene_pdf(scene, path):
    if not _scene_size_ok(scene):
        return "The scene is empty - nothing to export."
    r = scene.sceneRect()
    w = _pdf_writer(path, scene)
    p = QPainter()
    if not p.begin(w):
        return f"Could not write the PDF {path}"
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        scene.render(p, QRectF(0, 0, p.device().width(), p.device().height()), r,
                     Qt.AspectRatioMode.KeepAspectRatio)
    finally:
        p.end()
    return None


SECTION_GROUPS = {"strat": "strat_items", "ground": "terrain_items", "hatch": "hatch_items",
                  "ties": "tie_items", "breaks": "break_items"}


def _show_section_groups(scene, visible):
    """Show / hide the groups of a section drawing: visible = {key of SECTION_GROUPS: bool}."""
    geo = getattr(scene, "geo", None) or {}
    for key, on in visible.items():
        for it in geo.get(SECTION_GROUPS[key], []):
            it.setVisible(on)


class SectionSetPanel(QWidget):
    """The overview of the prepared sections (a table), their export as one set and their removal."""
    KINDS = {sectionset.STRAIGHT: "Straight", sectionset.BROKEN: "Broken", sectionset.INCLINED: "Inclined"}
    SOURCES = {sectionset.FROM_MAP: "Map line", sectionset.FROM_3D: "3D viewer"}
    HEADS = ("No.", "Name", "Type", "Source", "Length (m)", "Boreholes", "State")

    def __init__(self, sections, export, parent=None):
        super().__init__(parent)
        self.sections = sections
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lbl = QLabel("")
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        self.tbl = QTableWidget(0, len(self.HEADS))
        self.tbl.setHorizontalHeaderLabels([tr(h) for h in self.HEADS])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl.setMinimumHeight(180)
        self.tbl.setToolTip("The sections made in this session. Double click a name to change it.")
        self.tbl.itemChanged.connect(self._renamed)
        lay.addWidget(self.tbl)
        row = QHBoxLayout()
        self.btn_export = QPushButton("Export the whole set...")
        self.btn_export.clicked.connect(export)
        self.btn_remove = QPushButton("Remove selected")
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_clear = QPushButton("Clear the overview")
        self.btn_clear.clicked.connect(self.clear)
        for b in (self.btn_export, self.btn_remove, self.btn_clear):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.refresh()

    def refresh(self):
        entries = self.sections.entries
        self.tbl.blockSignals(True)
        self.tbl.setRowCount(len(entries))
        for r, e in enumerate(entries):
            kind = tr(self.KINDS[e.kind]) + (f" ({e.kinks})" if e.kinks else "")
            cells = (str(r + 1), e.name, kind, tr(self.SOURCES[e.source]), f"{e.length:.1f}", str(e.boreholes),
                     tr("Old data") if e.stale else tr("Ready"))
            for c, txt in enumerate(cells):
                it = QTableWidgetItem(txt)
                if c != 1:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.tbl.setItem(r, c, it)
        self.tbl.blockSignals(False)
        n = self.sections.counts()
        total = sum(e.length for e in entries)
        self.lbl.setText(tr(f"Sections: {len(entries)} (straight {n[sectionset.STRAIGHT]}, broken "
                            f"{n[sectionset.BROKEN]}, inclined {n[sectionset.INCLINED]}), total length "
                            f"{total:.1f} m") if entries else
                         tr("No section is prepared yet. Every section made from a map line or received from "
                            "the 3D viewer is listed here."))
        for b in (self.btn_export, self.btn_remove, self.btn_clear):
            b.setEnabled(bool(entries))

    def _renamed(self, item):
        if item.column() == 1 and item.row() < len(self.sections):
            entry = self.sections.entries[item.row()]
            if item.text().strip():
                entry.name = item.text().strip()
            else:
                self.refresh()

    def remove_selected(self):
        self.sections.remove({i.row() for i in self.tbl.selectedIndexes()})
        self.refresh()

    def clear(self):
        self.sections.clear()
        self.refresh()


class BatchExportDialog(QDialog):
    """Folder and formats of the batch export of the sections made in the 3D viewer."""

    def __init__(self, parent, count, prefix="Section"):
        super().__init__(parent)
        self.setWindowTitle("Export the sections")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"{count} sections will be exported, one file per section and format.\n"
                             "An existing file is never overwritten (a number is added to the new name)."))
        row = QHBoxLayout()
        self.ed_folder = QLineEdit()
        self.ed_folder.setPlaceholderText("Folder of the files")
        b = QPushButton("Browse...")
        b.clicked.connect(self._browse)
        row.addWidget(self.ed_folder, 1)
        row.addWidget(b)
        lay.addLayout(row)
        nr = QHBoxLayout()
        nr.addWidget(QLabel("Name of the set:"))
        self.ed_prefix = QLineEdit(prefix)
        nr.addWidget(self.ed_prefix, 1)
        lay.addLayout(nr)
        hint = QLabel("File names: set_number_section_type (type: straight, broken, inclined).")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.chk = {}
        fr = QHBoxLayout()
        for key, on in (("png", True), ("svg", False), ("pdf", False)):
            c = QCheckBox(key.upper())
            c.setChecked(on)
            self.chk[key] = c
            fr.addWidget(c)
        fr.addStretch()
        lay.addLayout(fr)
        sr = QHBoxLayout()
        sr.addWidget(QLabel("PNG resolution:"))
        self.cb_scale = QComboBox()
        self.cb_scale.addItems(["1x (screen size)", "2x (default)", "3x", "4x"])
        self.cb_scale.setCurrentIndex(1)
        sr.addWidget(self.cb_scale)
        sr.addStretch()
        lay.addLayout(sr)
        self.lbl = QLabel("")
        lay.addWidget(self.lbl)
        br = QHBoxLayout()
        br.addStretch()
        ok = QPushButton("Export")
        ok.setDefault(True)
        ok.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        br.addWidget(ok)
        br.addWidget(cancel)
        lay.addLayout(br)
        self.setMinimumWidth(460)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Folder of the files", self.ed_folder.text())
        if d:
            self.ed_folder.setText(d)

    def _accept(self):
        folder = self.ed_folder.text().strip()
        if not folder or not os.path.isdir(folder):
            self.lbl.setText(tr("Choose an existing folder."))
            return
        if not any(c.isChecked() for c in self.chk.values()):
            self.lbl.setText(tr("Tick at least one format."))
            return
        self.accept()

    def result_options(self):
        return {"folder": self.ed_folder.text().strip(), "prefix": self.ed_prefix.text().strip(),
                "formats": [k for k, c in self.chk.items() if c.isChecked()],
                "scale": float(self.cb_scale.currentIndex() + 1)}


NO_STRAT = "(none)"
STRAT_KEYWORDS = ["strat", "period", "perioda", "utvar", "vek", "age", "system", "geolog"]


class LogViewer(SectionViewer):
    """Window of borehole profiles / sedimentary records with a side panel. Every drop-down
    changes only its own item; the log is redrawn by the Regenerate button:
      profiles:  Lithology (column of the profile + merging), Lithological description,
                 Stratigraphy (column of the stratigraphy column, none = hidden);
      records:   Lithology (column of the record + merging), Legend (text of the legend)."""

    def __init__(self, scene, parent, title, kind, columns, start, rebuild, table=None):
        super().__init__(scene, parent, title=title)
        self.log_rebuild = rebuild
        self.log_table = table
        side = QWidget()
        sl = QVBoxLayout(side)

        def combo(items, current):
            cb = QComboBox()
            cb.addItems(items)
            cb.setCurrentIndex(max(items.index(current), 0) if current in items else 0)
            return cb

        box = QGroupBox("Lithology")
        form = QFormLayout(box)
        self.cb_prof = combo(columns, start["prof"])
        self.chk_merge = QCheckBox("Merge identical lithologies")
        self.chk_merge.setChecked(start["merge"])
        form.addRow("Lithology from column", self.cb_prof)
        form.addRow(self.chk_merge)
        sl.addWidget(box)
        box = QGroupBox("Lithological description" if kind == "profiles" else "Legend")
        form = QFormLayout(box)
        self.cb_desc = combo(columns, start["desc"])
        form.addRow("Description from column" if kind == "profiles" else "Legend text from column",
                    self.cb_desc)
        sl.addWidget(box)
        self.cb_strat = None
        if kind == "profiles":
            box = QGroupBox("Stratigraphy")
            form = QFormLayout(box)
            self.cb_strat = combo([NO_STRAT] + list(columns), start["strat"])
            form.addRow("Stratigraphy from column", self.cb_strat)
            sl.addWidget(box)
        self._side_panel = side
        if table is not None:
            b_csv = QPushButton("Export CSV")
            b_csv.setToolTip("The layers of the boreholes of this log with the depths, thicknesses, lithology, "
                             "description and stratigraphy, as a table for the documentation.")
            b_csv.clicked.connect(self.save_table)
            self._export_row.insertWidget(4, b_csv)          # right after Export PDF
        btn = QPushButton("Regenerate")
        btn.clicked.connect(self.regenerate_log)
        self.btn_regen = btn                # mark_stale() disables it when the data are reloaded
        sl.addWidget(btn)
        sl.addStretch()
        side.setMinimumWidth(300)
        self.split.addWidget(side)
        self.split.setStretchFactor(0, 4)
        self.split.setStretchFactor(1, 1)
        # the log is redrawn only by the Regenerate button, not when a parameter is changed

    def save_table(self):
        path = self._ask("CSV (*.csv)", ".csv")
        if not path:
            return
        try:
            rows = self.log_table(self.cb_desc.currentText(), self.cb_prof.currentText(),
                                  self.chk_merge.isChecked(),
                                  self.cb_strat.currentText() if self.cb_strat else NO_STRAT)
            utils.write_csv(path, rows)
        except Exception as e:
            QMessageBox.warning(self, "Layers table", f"Could not write the file:\n{e}")

    def mark_stale(self):
        """The data were loaded again: the log keeps the old boreholes, so Regenerate is switched off."""
        if self.btn_regen is not None:
            self.btn_regen.setEnabled(False)
            self.btn_regen.setToolTip(tr("The data were loaded again after this log was drawn. "
                                         "Create it again to use the new data."))
            self.btn_regen.setText(tr("Regenerate (data reloaded - create the log again)"))
        self.setWindowTitle(self.windowTitle() + tr(" [old data]"))

    def regenerate(self, keep_view=False, quiet=False, fit_width=False):
        """The inherited section rebuild does not apply here: the Regenerate button redraws the log."""
        self.regenerate_log()
        return True

    def regenerate_log(self, *_):
        try:
            with _busy():
                scene = self.log_rebuild(self.cb_desc.currentText(), self.cb_prof.currentText(),
                                         self.chk_merge.isChecked(),
                                         self.cb_strat.currentText() if self.cb_strat else NO_STRAT)
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))
            return
        old = self.scene
        self.scene = scene
        self.view.setScene(scene)
        self.fit()
        old.deleteLater()


# ------------------------------------------------------------- main dialog
class FaultPanel(QGroupBox):
    """Table of faults shown next to the section (blocks are not correlated)."""

    def __init__(self, proj, parent=None):
        super().__init__("Faults", parent)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "Tick the pairs of neighbouring boreholes separated by a fault, then press\n"
            "'Regenerate section'. Position = place of the fault between the boreholes\n"
            "at the surface."))
        n = len(proj) - 1
        self.tbl = QTableWidget(n, 6)
        self.tbl.setHorizontalHeaderLabels(
            [tr(t) for t in ("Fault", "Between boreholes", "Distance [m]", "Position [% from left]",
                             "Dip [deg]", "Fault plane dips")])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.rows = []
        for k in range(n):
            a, b = proj[k], proj[k + 1]
            chk = QCheckBox()
            self.tbl.setCellWidget(k, 0, chk)
            for col, txt in ((1, f"{a.bh.name}  -  {b.bh.name}"),
                             (2, f"{a.dist:.0f} - {b.dist:.0f}  ({b.dist - a.dist:.0f})")):
                it = QTableWidgetItem(txt)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.tbl.setItem(k, col, it)
            pos = QDoubleSpinBox()
            pos.setRange(5, 95)
            pos.setValue(50)
            pos.setSuffix(" %")
            dip = QDoubleSpinBox()
            dip.setRange(30, 90)
            dip.setValue(80)
            dirc = QComboBox()
            dirc.addItems(["to the right", "to the left"])
            for col, w in ((3, pos), (4, dip), (5, dirc)):
                self.tbl.setCellWidget(k, col, w)
            self.rows.append((chk, pos, dip, dirc))
        lay.addWidget(self.tbl)
        self.tbl.horizontalHeader().setMinimumSectionSize(56)
        self.setMinimumWidth(420)

    def set_faults(self, faults):
        """Fill the table from {pair index (text or number): {"pos", "dip", "dir"}}; pairs not in it are cleared."""
        for k, (chk, pos, dip, dirc) in enumerate(self.rows):
            f = faults.get(str(k)) or faults.get(k)
            chk.setChecked(f is not None)
            if f is not None:
                pos.setValue(float(f.get("pos", 0.5)) * 100.0)
                dip.setValue(float(f.get("dip", 80.0)))
                dirc.setCurrentIndex(0 if f.get("dir", 1) == 1 else 1)

    def faults(self):
        out = {}
        for k, (chk, pos, dip, dirc) in enumerate(self.rows):
            if chk.isChecked():
                out[k] = {"pos": pos.value() / 100.0, "dip": dip.value(),
                          "dir": 1 if dirc.currentIndex() == 0 else -1}
        return out


BH_FIELDS = [("name", "Borehole name", ["name", "borehole", "vrt", "nazev", "id", "sonda", "oznaceni"]),
             ("x", "X", ["x"]),
             ("y", "Y", ["y"]),
             ("z", "Altitude Z", ["z", "alt", "altitude", "kota", "elev", "vyska"]),
             ("depth", "Total depth", ["depth", "hloub", "total", "delka"]),
             ("azimuth", "Azimuth [deg] (optional)",
              ["azimuth", "azimut", "azim", "az", "smer", "direction", "bearing"]),
             ("dip", "Dip / deviation [deg] (optional)",
              ["dip", "deviation", "inclination", "incl", "sklon", "odklon", "angle", "tilt"])]
LY_FIELDS = [("name", "Borehole name", ["name", "borehole", "vrt", "nazev", "id", "sonda", "oznaceni"]),
             ("top", "Layer from [m]", ["from", "od", "top", "start", "begin", "zacatek", "pocatek"]),
             ("bottom", "Layer to [m]", ["to", "do", "bottom", "end", "konec"]),
             ("litho", "Lithology", ["litho", "lit", "type", "druh", "typ", "hornin", "zemin", "petro"]),
             ("strat", "Stratigraphy (optional)",
              STRAT_KEYWORDS)]


def _fit_to_screen(widget, width, height, max_width=0.9):
    """Resize a window to the wanted size, but never larger than 90 % of the screen
    (max_width: the share of the screen width that may be used)."""
    with contextlib.suppress(AttributeError, RuntimeError):      # no screen (yet): keep the size
        scr = widget.screen() or QGuiApplication.primaryScreen()
        area = scr.availableGeometry()
        width, height = min(width, int(area.width() * max_width)), min(height, int(area.height() * 0.85))
    widget.resize(width, height)


LITHO_HELP = ("Colours, grain sizes and patterns are filled after loading data. Colours are\n"
              "used in all outputs. The grain size (guessed from the name - check it) is\n"
              "used in the sedimentary records of the Borehole logs tab. The pattern (FGDC lithologic\n"
              "patterns) is used in the logs of the Borehole logs tab and in the 2D section.")


def _scrolled(widget):
    """Tab content in a scroll area, so a tall tab never makes the window taller than the screen."""
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setWidget(widget)
    return sa


def _heading(text):
    """A bold, slightly larger title above a group of boxes of a tab."""
    title = QLabel(text)
    f = title.font()
    f.setBold(True)
    f.setPointSizeF(f.pointSizeF() * 1.2)
    title.setFont(f)
    title.setContentsMargins(0, 6, 0, 0)
    return title


def _collapsible(title):
    """A group box with a fold-away arrow (QGIS's own look), a plain one when it is not available.
    The state is not remembered between sessions: the dialog always opens the same way.  Fold it
    with _fold() only AFTER its content has been added."""
    if QgsCollapsibleGroupBox is None:
        return QGroupBox(title)
    box = QgsCollapsibleGroupBox(title)
    box.setSaveCollapsedState(False)
    return box


def _fold(box):
    if hasattr(box, "setCollapsed"):
        box.setCollapsed(True)


def _accordion(*boxes):
    """Opening one of the boxes folds the others away (only one long list of settings at a time)."""
    def opened(box, collapsed):
        if not collapsed:
            for other in boxes:
                if other is not box and hasattr(other, "setCollapsed"):
                    other.setCollapsed(True)
    for b in boxes:
        if hasattr(b, "collapsedStateChanged"):
            b.collapsedStateChanged.connect(lambda c, b=b: opened(b, c))


_STRAT_HELP_HEAD = ("Stratigraphy (optional): the age of each layer. It is used to correlate the layers and "
                    "to decide what is older (bedrock) and what is younger. Periods from the youngest to "
                    "the oldest: ")
_STRAT_HELP_TAIL = (".\nAlso accepted: terciér (Tertiary = Neogene + Palaeogene), mesozoikum (Mesozoic = "
                    "Cretaceous + Jurassic + Triassic), paleozoikum (Palaeozoic = Permian, Carboniferous, "
                    "Devonian, Silurian, Ordovician, Cambrian), permokarbon (Permian + Carboniferous).\n"
                    "It does not matter whether the first letter is upper or lower case; 'e' instead of 'é' "
                    "and 'r' instead of 'ř' (krida) are accepted too.")


def _strat_help():
    cz = ", ".join(f"{c} ({e})" for c, e in zip(core.STRAT_LABELS, core.STRAT_ENGLISH))
    text = _STRAT_HELP_HEAD + cz + _STRAT_HELP_TAIL
    cs_head, cs_tail = i18n_cs.STRAT_HELP_CS
    i18n_cs.UI_CS.setdefault(text, cs_head + cz + cs_tail)       # the text has the list of the periods in it
    return text


STRAT_HELP = _strat_help()

# Czech names shown in brackets in the grain-size menu of the Lithology tab


def _tab_icon(index, color):
    """Icon of tab `index` (0 data, 1 lithology, 2 logs, 3 2D section, 4 3D model, 5 settings), 16 x 16 px."""
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, 2.2)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if index == 0:                                     # table
        p.drawRect(4, 6, 24, 20)
        p.drawLine(4, 12, 28, 12)
        p.drawLine(14, 6, 14, 26)
    elif index == 1:                                   # colour swatches
        for k, c in enumerate((QColor(214, 170, 90), QColor(150, 95, 60), QColor(140, 150, 160))):
            p.fillRect(5, 5 + k * 8, 22, 6, c)
        p.drawRect(5, 5, 22, 22)
    elif index == 2:                                   # borehole log
        p.drawRect(10, 4, 12, 24)
        p.drawLine(10, 12, 22, 12)
        p.drawLine(10, 19, 22, 19)
    elif index == 3:                                   # section
        p.drawRect(4, 6, 24, 20)
        p.drawLine(4, 16, 12, 12)
        p.drawLine(12, 12, 20, 18)
        p.drawLine(20, 18, 28, 14)
    elif index == 4:                                   # cube
        p.drawPolygon(QPolygonF([QPointF(16, 3), QPointF(28, 10), QPointF(28, 22), QPointF(16, 29),
                                 QPointF(4, 22), QPointF(4, 10)]))
        p.drawLine(16, 16, 16, 29)
        p.drawLine(16, 16, 4, 10)
        p.drawLine(16, 16, 28, 10)
    else:                                              # sliders
        for y, x in ((8, 10), (16, 21), (24, 13)):
            p.drawLine(4, y, 28, y)
            p.setBrush(color)
            p.drawEllipse(QPointF(x, y), 3, 3)
            p.setBrush(Qt.BrushStyle.NoBrush)
    p.end()
    return QIcon(pm)


class BoreholeDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.setWindowTitle("Borehole Geology Sections")
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)      # minimize next to the close button
        _fit_to_screen(self, 720, 600)
        self.boreholes, self.colors, self.section_pts = [], {}, None
        self.hdr = {"bh": None, "ly": None}
        self.hdr_idx = {"bh": None, "ly": None}      # file column of every drop-down entry
        self.line_rb = None
        self.corr_rbs = []
        self.tool = SectionLineTool(self.canvas)
        self.tool.lineFinished.connect(self._line_done)
        self.tool.cancelled.connect(self._line_cancel)
        self.tool.aborted.connect(self._to_front)
        self.bh_layer_id = None
        QgsProject.instance().cleared.connect(self._project_cleared)
        QgsProject.instance().layerWillBeRemoved.connect(self._layer_will_be_removed)
        QgsProject.instance().layersAdded.connect(self._layers_changed)       # 0.32.5: the DEM list stays current
        QgsProject.instance().layersRemoved.connect(self._layers_changed)
        self.viewers = []
        self.section_set = sectionset.SectionSet()      # 0.33.0: the overview on the 2D section tab
        self.scene3d, self.scene3d_colors, self.scene3d_bhs = {}, {}, {}   # models of the own 3D viewer
        self.export_models, self.export_colors = {}, {}      # the models for the export (either viewer)
        self._geom_reports = {}                              # the geometry reports of the models (meshcheck)
        self._pending_litho = {}             # lithology settings of a loaded file waiting for the data

        i18n.set_language(settings.language())
        deps.set_enabled(settings.get("libs_enabled"))       # 0.33.0: the switches of the libraries are kept
        deps.set_disabled(settings.get("libs_off").split(","))
        tabs = QTabWidget()
        self.tabs = tabs
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        tabs.addTab(self._pinned(self._tab_data(), self._data_bottom), "Data")
        tabs.addTab(_scrolled(self._tab_colors()), "Lithology")
        tabs.addTab(self._pinned(self._tab_logs(), self._logs_bottom), "Borehole logs")
        tabs.addTab(self._pinned(self._tab_2d(), self._create_btn_2d), "2D section")
        tabs.addTab(_scrolled(self._tab_3d()), "3D model")
        tabs.addTab(_scrolled(self._tab_settings()), "Settings")
        self._set_tab_icons()
        self._apply_language()

    # ---- language and the remembered settings (the Settings tab)
    def _translatable_combos(self):
        """The combo boxes whose items are fixed texts of the plugin (not the columns of the user's files)."""
        names = ("cb_logmode", "cb_xdip", "cb_utm_hemi", "cb_crs", "cb_dem",
                 "cb_out", "cb_net", "cb_fillmode", "cb_gmethod", "cb_extent", "cb_gmode", "cb_ikind",
                 "cb_labellevel", "cb_legcols", "cb_legpos", "cb_group",
                 "cb_colby")          # 0.32.8: fixed texts of the plugin
        found = [getattr(self, n) for n in names if hasattr(self, n)]
        found += list(getattr(self, "delims", {}).values())
        found += [w for n, w in vars(self).items() if n.startswith("set_") and isinstance(w, QComboBox)]
        found += list(getattr(self, "grain_boxes", {}).values())      # the grain sizes follow the language
        return found

    def _apply_language(self):
        retranslate(self, self._translatable_combos())
        if hasattr(self, "set_panel"):
            self.set_panel.refresh()
        if hasattr(self, "tbl_deps"):
            self._refresh_deps()
        if hasattr(self, "_number_tabs"):
            self._number_tabs()
        if hasattr(self, "_crs_changed"):
            with contextlib.suppress(KeyError, ValueError, AttributeError, TypeError, IndexError):
                self._crs_changed()

    def _change_language(self, *_):
        code = self.lang_combo.currentData()
        if code is None or code == i18n.language():
            return
        i18n.set_language(code)
        settings.set("language", code)
        self._apply_language()
        self._msg("Language set to English." if code == "en" else "Jazyk byl nastaven na češtinu.")

    def _viewer_defaults_changed(self, *_):
        if getattr(self, "_loading_defaults", False):
            return
        d = {"bg_theme": self.set_bg.currentData(), "ortho": self.set_ortho.isChecked(),
             "shading": self.set_shading.currentData(), "specular": self.set_specular.value(),
             "depth_shade": self.set_depth.value(), "ssao": self.set_ssao.isChecked(),
             "ssao_strength": self.set_ssao_strength.value(), "pattern_strength": self.set_patstrength.value(),
             "pattern_fill": self.set_patfill.currentData(), "nav_sensitivity": self.set_nav.value(),
             "invert_y": self.set_invert.isChecked(), "label_size": self.set_labels.currentData()}
        settings.set_viewer_defaults(viewer3d.clean_defaults(d))

    def _reset_viewer_defaults(self):
        settings.set_viewer_defaults({})
        self._fill_viewer_defaults()
        self._msg("The start values of the 3D viewer were reset.")

    def _fill_viewer_defaults(self):
        d = {**{"bg_theme": "light_grey", "ortho": False, "shading": "smooth", "specular": 0.25, "depth_shade": 0.25,
                "ssao": False, "ssao_strength": 0.6, "pattern_strength": 0.6, "pattern_fill": "normal",
                "nav_sensitivity": 1.0, "invert_y": False, "label_size": "medium"},
             **viewer3d.clean_defaults(settings.viewer_defaults())}
        self._loading_defaults = True
        try:
            for combo, key in ((self.set_bg, "bg_theme"), (self.set_shading, "shading"),
                               (self.set_patfill, "pattern_fill"), (self.set_labels, "label_size")):
                combo.setCurrentIndex(max(0, combo.findData(d[key])))
            self.set_ortho.setChecked(d["ortho"])
            self.set_invert.setChecked(d["invert_y"])
            self.set_ssao.setChecked(d["ssao"])
            for sp, key in ((self.set_specular, "specular"), (self.set_depth, "depth_shade"),
                            (self.set_ssao_strength, "ssao_strength"), (self.set_patstrength, "pattern_strength"),
                            (self.set_nav, "nav_sensitivity")):
                sp.setValue(d[key])
        finally:
            self._loading_defaults = False

    def _deps_box(self):
        """Overview of the optional libraries: installed or not, and whether the plugin uses them or runs its pure
        Python fallback (deps.py, 0.30.0)."""
        box = QGroupBox("Optional acceleration libraries")
        v = QVBoxLayout(box)
        self.chk_libs_off = QCheckBox("Switch off all optional libraries")
        self.chk_libs_off.setChecked(not deps.is_enabled())
        self.chk_libs_off.toggled.connect(lambda off: self.chk_numpy.setChecked(not off))
        v.addWidget(self.chk_libs_off)
        self.tbl_deps = QTableWidget(len(deps.ORDER), 4)
        self.tbl_deps.setHorizontalHeaderLabels([tr("Library"), tr("Version"), tr("Status"), tr("Used for")])
        self.tbl_deps.verticalHeader().setVisible(False)
        self.tbl_deps.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_deps.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        hh = self.tbl_deps.horizontalHeader()
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_deps.setMinimumHeight(30 * (len(deps.ORDER) + 1))
        self.tbl_deps.itemChanged.connect(self._library_toggled)
        v.addWidget(self.tbl_deps)
        self.lbl_deps = QLabel("")
        self.lbl_deps.setWordWrap(True)
        v.addWidget(self.lbl_deps)
        note = QLabel("None of them is required: without a library the plugin uses its own pure Python code with "
                      "the same results. Untick a library to switch it off. SciPy, shapely and trimesh need NumPy: "
                      "without it they are off too.")
        note.setWordWrap(True)
        v.addWidget(note)
        b = QPushButton("Refresh")
        b.clicked.connect(self._refresh_deps)
        v.addWidget(b)
        self._refresh_deps()
        return box

    def _refresh_deps(self, *_):
        """Fill the table of the optional libraries from deps.status()."""
        texts = {"in use": "In use", "fallback": "Pure Python fallback", "missing": "Not installed - pure Python",
                 "unused": "Available (not used yet)"}
        colors = {"in use": QColor(0, 120, 0), "fallback": QColor(190, 110, 0), "missing": QColor(120, 120, 120),
                  "unused": QColor(80, 80, 80)}
        self.tbl_deps.blockSignals(True)
        for r, row in enumerate(deps.status()):
            cells = (row["name"], row["version"] or "-", tr(texts[row["mode"]]), tr(row["purpose"]))
            for c, txt in enumerate(cells):
                it = QTableWidgetItem(txt)
                if c == 0:                                      # the switch of the library
                    usable = row["used"] and row["available"] and deps.is_enabled() and not row["blocked_by"]
                    it.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
                                if usable else Qt.ItemFlag.ItemIsUserCheckable)
                    it.setData(Qt.ItemDataRole.UserRole, row["key"])
                    on = row["on"] and row["used"] and deps.is_enabled() and not row["blocked_by"]
                    it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                if c == 2:
                    it.setForeground(QBrush(colors[row["mode"]]))
                    if row["note"]:
                        it.setToolTip(tr(row["note"]))
                self.tbl_deps.setItem(r, c, it)
        self.tbl_deps.blockSignals(False)
        self.lbl_deps.setText(tr("Running in: ") + tr(deps.engine_label()))

    def _library_toggled(self, item):
        key = item.data(Qt.ItemDataRole.UserRole)
        if item.column() != 0 or not key:
            return
        deps.set_library_enabled(key, item.checkState() == Qt.CheckState.Checked)
        settings.set("libs_off", ",".join(deps.disabled()))
        QTimer.singleShot(0, self._refresh_deps)     # not from inside the signal of the replaced item

    def _libraries_toggled(self, on):
        """The check box of the 3D model tab and its opposite on the Settings tab are one switch."""
        accel.set_enabled(on)
        settings.set("libs_enabled", bool(on))
        if hasattr(self, "tbl_deps"):
            self.chk_libs_off.blockSignals(True)
            self.chk_libs_off.setChecked(not on)
            self.chk_libs_off.blockSignals(False)
            self._refresh_deps()

    def _tab_settings(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QGroupBox("Language")
        form = QFormLayout(box)
        self.lang_combo = QComboBox()
        for code, name in i18n.LANGUAGES:
            self.lang_combo.addItem(name, code)
        self.lang_combo.setCurrentIndex(max(0, self.lang_combo.findData(i18n.language())))
        self.lang_combo.currentIndexChanged.connect(self._change_language)
        self.lang_combo.setToolTip("The language of the plugin windows and of the 3D viewer. It is remembered for "
                                   "the next start of QGIS. Windows that are already open keep their language "
                                   "until they are opened again.")
        form.addRow("Language of the plugin", self.lang_combo)
        note = QLabel("The choice is applied at once, remembered for the next start and used also in the 3D viewer "
                      "(the next time it is opened).")
        note.setWordWrap(True)
        form.addRow(note)
        lay.addWidget(box)

        fbox = QGroupBox("Settings file")
        frow = QHBoxLayout(fbox)
        b_save = QPushButton("Save settings...")
        b_save.setToolTip("Save the files, the chosen columns, the settings of the tabs and the colours,\n"
                          "grain sizes and patterns of the lithologies to a file. You choose the tabs first.")
        b_save.clicked.connect(self.save_settings_to_file)
        b_load = QPushButton("Load settings...")
        b_load.setToolTip("Load such a file for the tabs you choose. The files are read again; press Load data "
                          "afterwards.\nThe lithology table is filled after the data are loaded.")
        b_load.clicked.connect(self.load_settings_from_file)
        frow.addWidget(b_save)
        frow.addWidget(b_load)
        frow.addStretch(1)
        lay.addWidget(fbox)

        vb = QGroupBox("Start values of the 3D viewer")
        vf = QFormLayout(vb)
        self.set_bg = QComboBox()
        for label, val in (("Light grey", "light_grey"), ("White", "white"), ("Dark", "dark")):
            self.set_bg.addItem(label, val)
        vf.addRow("Model background color", self.set_bg)
        self.set_ortho = QCheckBox("Orthographic projection")
        vf.addRow(self.set_ortho)
        self.set_shading = QComboBox()
        self.set_shading.addItem("Smooth surfaces", "smooth")
        self.set_shading.addItem("Flat (faceted)", "flat")
        vf.addRow("Shading", self.set_shading)

        def spin(lo, hi, step):
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setSingleStep(step)
            sp.setDecimals(2)
            return sp
        self.set_specular = spin(0, 1, 0.05)
        vf.addRow("Specular", self.set_specular)
        self.set_depth = spin(0, 1, 0.05)
        vf.addRow("Depth shading", self.set_depth)
        self.set_ssao = QCheckBox("Ambient occlusion (SSAO)")
        vf.addRow(self.set_ssao)
        self.set_ssao_strength = spin(0, 1, 0.05)
        vf.addRow("Strength", self.set_ssao_strength)
        self.set_patstrength = spin(0, 1, 0.05)
        vf.addRow("Pattern strength", self.set_patstrength)
        self.set_patfill = QComboBox()
        self.set_patfill.addItem("Normal", "normal")
        self.set_patfill.addItem("Soft fill + crisp pattern", "soft")
        vf.addRow("Pattern display", self.set_patfill)
        self.set_nav = spin(0.2, 3.0, 0.1)
        vf.addRow("Sensitivity", self.set_nav)
        self.set_invert = QCheckBox("Invert vertical rotation")
        vf.addRow(self.set_invert)
        self.set_labels = QComboBox()
        for label, val in (("Hidden", "off"), ("Small", "small"), ("Medium", "medium"), ("Large", "large")):
            self.set_labels.addItem(label, val)
        vf.addRow("Label size", self.set_labels)
        b_reset = QPushButton("Reset the start values")
        b_reset.clicked.connect(self._reset_viewer_defaults)
        vf.addRow(b_reset)
        hint = QLabel("These values are used each time the 3D viewer is opened; the controls of the viewer can "
                      "still be changed there.")
        hint.setWordWrap(True)
        vf.addRow(hint)
        lay.addWidget(vb)
        self._fill_viewer_defaults()
        for sp in (self.set_specular, self.set_depth, self.set_ssao_strength, self.set_patstrength, self.set_nav):
            sp.valueChanged.connect(self._viewer_defaults_changed)
        for cb in (self.set_bg, self.set_shading, self.set_patfill, self.set_labels):
            cb.currentIndexChanged.connect(self._viewer_defaults_changed)
        for ck in (self.set_ortho, self.set_ssao, self.set_invert):
            ck.toggled.connect(self._viewer_defaults_changed)

        lay.addWidget(self._deps_box())

        gb = QGroupBox("Interface")
        gf = QFormLayout(gb)
        self.set_icons = QCheckBox("Icons on the tabs")
        self.set_icons.setChecked(settings.get("icons_in_tabs"))
        self.set_icons.toggled.connect(self._icons_toggled)
        gf.addRow(self.set_icons)
        self.set_numbers = QCheckBox("Numbers before the names of the tabs (1. Data ... 6. Settings)")
        self.set_numbers.setChecked(settings.get("numbers_in_tabs"))
        self.set_numbers.toggled.connect(self._numbers_toggled)
        gf.addRow(self.set_numbers)
        self.set_storage = QComboBox()
        for label, key in (("Automatic (a GeoPackage file for a big data set)", "auto"),
                           ("Temporary layers (memory of QGIS)", "memory"),
                           ("Always a GeoPackage file", "gpkg")):
            self.set_storage.addItem(label, key)
        self.set_storage.setCurrentIndex(max(0, self.set_storage.findData(settings.get("layer_storage"))))
        self.set_storage.currentIndexChanged.connect(
            lambda *_: settings.set("layer_storage", self.set_storage.currentData() or "auto"))
        self.set_storage.setToolTip(f"Layers 'Boreholes' and 'Layers' of the project.  Automatic: from "
                                    f"{core.GPKG_MIN_BOREHOLES} boreholes or {core.GPKG_MIN_LAYERS} layers "
                                    "the plugin asks "
                                    "for a GeoPackage file (temporary layers use the memory and are lost when the "
                                    "project is closed).")
        gf.addRow("Layers of the boreholes in the project", self.set_storage)
        lay.addWidget(gb)
        info = QLabel(f"Borehole Geology Sections {_plugin_version()}\nThe settings above are stored in the QGIS "
                      f"profile; the settings of the tabs are saved with 'Save settings...'.")
        info.setWordWrap(True)
        lay.addWidget(info)
        lay.addStretch(1)
        return w

    def _icons_toggled(self, on):
        settings.set("icons_in_tabs", bool(on))
        self._set_tab_icons()

    def _numbers_toggled(self, on):
        settings.set("numbers_in_tabs", bool(on))
        self._number_tabs()

    def _number_tabs(self):
        """'1. Data' ... '6. Settings' when the option is on (the names come from the English titles, so a change
        of the language never doubles the numbers)."""
        en = getattr(self.tabs, "_en_tabs", None) or [self.tabs.tabText(i) for i in range(self.tabs.count())]
        on = settings.get("numbers_in_tabs")
        for i, title in enumerate(en[:self.tabs.count()]):
            self.tabs.setTabText(i, f"{i + 1}. {tr(title)}" if on else tr(title))

    def _set_tab_icons(self):
        """Small icons on the tabs (drawn here, so they follow the light / dark theme of QGIS)."""
        on = settings.get("icons_in_tabs")
        fg = self.palette().windowText().color()
        for i in range(self.tabs.count()):
            self.tabs.setTabIcon(i, _tab_icon(i, fg) if on else QIcon())

    # ---- tabs
    # the widgets of the active source (the CSV roll box or the Excel roll box), each box has a full set
    def _active(self):
        return self._bundles[self._src]

    cb_bh = property(lambda self: self._active()["cb"]["bh"])
    cb_ly = property(lambda self: self._active()["cb"]["ly"])

    def _combos(self, key):
        return self._active()["cb"][key]

    @property
    def _src(self):
        return self._src_value

    @_src.setter
    def _src(self, value):
        """The source in use ("csv" / "xlsx"): the roll box that was opened last."""
        self._src_value = value

    def _file_group(self, src, bundle, title, fields, key):
        """One table of one source: the file (CSV) or the sheet (Excel) with the delimiter, then the column
        drop-downs in two columns (0.31.13)."""
        box = QGroupBox(title)
        vb = QVBoxLayout(box)
        form = QFormLayout()
        vb.addLayout(form)
        if src == "csv":
            fw = QgsFileWidget()
            fw.setFilter("CSV files (*.csv *.tsv *.txt);;All files (*)")
            form.addRow("File", fw)
            dl = QComboBox()
            for text, val in core.DELIMITERS:
                dl.addItem(text, val)
            form.addRow("CSV Delimiter", dl)
            setattr(self, "fw_" + key, fw)
            self.delims[key] = dl
            fw.fileChanged.connect(lambda _p, k=key: self._csv_edited(k))
            dl.currentIndexChanged.connect(lambda _i, k=key: self._csv_delim_edited(k))
        else:
            sh = QComboBox()
            sh.setToolTip("The sheet of the workbook that holds this table.")
            form.addRow("Sheet", sh)
            self.sheets[key] = sh
            sh.currentIndexChanged.connect(lambda _i, k=key: self._xlsx_sheet_edited(k))
        grid = QGridLayout()
        vb.addLayout(grid)
        combos, labels = {}, {}
        for i, (k, label, _) in enumerate(fields):
            cb = QComboBox()
            lab = QLabel(label)
            combos[k], labels[k] = cb, lab
            grid.addWidget(lab, i // 2, (i % 2) * 2)
            grid.addWidget(cb, i // 2, (i % 2) * 2 + 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.fields[key] = fields
        bundle["cb"][key] = combos
        bundle["lab"][key] = labels
        if key == "ly":
            combos["strat"].setToolTip(STRAT_HELP)
        return box

    def _source_boxes(self):
        """The roll box 'Import from CSV files' (open) and the roll box 'Import from Excel workbook', each with
        the complete import: the two tables, their parameters and their columns."""
        self._bundles = {}
        boxes = {}
        for src, title in (("csv", "Import from CSV files"), ("xlsx", "Import from Excel workbook (.xlsx)")):
            bundle = {"cb": {}, "lab": {}}
            self._bundles[src] = bundle
            box = _collapsible(title)
            vl = QVBoxLayout(box)
            if src == "xlsx":
                top = QFormLayout()
                self.fw_xl = QgsFileWidget()
                self.fw_xl.setFilter("Excel workbooks (*.xlsx *.xlsm);;All files (*)")
                top.addRow("Workbook", self.fw_xl)
                vl.addLayout(top)
                self.fw_xl.fileChanged.connect(self._workbook_changed)
                self.lbl_sheets = QLabel("")           # a warning under the workbook (one sheet only ...)
                self.lbl_sheets.setWordWrap(True)
                self.lbl_sheets.setStyleSheet("color: #c0392b; font-weight: bold;")
                self.lbl_sheets.setVisible(False)
                vl.addWidget(self.lbl_sheets)
            names = (("Boreholes CSV", "Layers CSV") if src == "csv"
                     else ("Boreholes sheet", "Layers sheet"))
            vl.addWidget(self._file_group(src, bundle, names[0], BH_FIELDS, "bh"))
            vl.addWidget(self._file_group(src, bundle, names[1], LY_FIELDS, "ly"))
            boxes[src] = box
        self.csv_box, self.xl_box = boxes["csv"], boxes["xlsx"]
        _accordion(self.csv_box, self.xl_box)
        for src, box in boxes.items():
            if hasattr(box, "collapsedStateChanged"):
                box.collapsedStateChanged.connect(lambda c, s_=src: self._source_toggled(s_, c))
        _fold(self.xl_box)                     # the CSV box is open by default
        return self.csv_box, self.xl_box

    def _crs_group(self):
        """One coordinate system for both sources (above the roll boxes)."""
        box = QGroupBox("Coordinate system of the input")
        form = QFormLayout(box)
        self.cb_crs = QComboBox()
        for k, v in core.INPUT_CRS.items():
            self.cb_crs.addItem(v[1], k)
        form.addRow("Input coordinate system", self.cb_crs)
        self.cb_utm_zone = QComboBox()         # only the zones that exist for the datum (HARN has gaps)
        self.cb_utm_hemi = QComboBox()
        self.cb_utm_hemi.addItem("N (northern hemisphere)", False)
        self.cb_utm_hemi.addItem("S (southern hemisphere)", True)
        self.utm_row = QWidget()
        ul = QHBoxLayout(self.utm_row)
        ul.setContentsMargins(0, 0, 0, 0)
        ul.addWidget(self.cb_utm_zone)
        ul.addWidget(self.cb_utm_hemi)
        ul.addStretch()
        form.addRow("UTM zone", self.utm_row)
        self._crs_form = form
        return box

    def _tab_data(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.delims, self.fields, self.sheets = {}, {}, {}
        self._src_value = "csv"            # which roll box feeds the tables: "csv" or "xlsx"
        crs_box = self._crs_group()
        src_csv, src_xlsx = self._source_boxes()
        self.lbl_src = QLabel("Source in use:")        # only a heading of the roll boxes (0.31.14)
        self.lbl_src.setStyleSheet("font-weight: bold;")
        self.chk_proj = QCheckBox("Set the QGIS project coordinate system to that of the input file "
                                  "(when the boreholes are added to the map)")
        self.chk_proj.setChecked(True)
        lay.addWidget(crs_box)
        lay.addWidget(self.chk_proj)            # 0.32.2: right under the coordinate system of the input
        lay.addWidget(self.lbl_src)
        lay.addWidget(src_csv)
        lay.addWidget(src_xlsx)
        self._loaded_sig = None            # input settings of the loaded data
        self._stale_warned = False
        self.cb_crs.currentIndexChanged.connect(self._crs_changed)
        self._crs_changed()
        for sig in (self.cb_crs.currentIndexChanged, self.cb_utm_zone.currentIndexChanged,
                    self.cb_utm_hemi.currentIndexChanged):
            sig.connect(self._crs_settings_changed)
        row = QHBoxLayout()
        b = QPushButton("Load data")
        b.clicked.connect(self.load_data)
        b3 = QPushButton("Add boreholes to map")
        b3.clicked.connect(self.add_points)
        b4 = QPushButton("Use layers of the project")
        b4.setToolTip("Takes the boreholes from the point layer 'Boreholes' and the table 'Layers' of the QGIS "
                      "project (made earlier by 'Add boreholes to map', or your own with the same fields).")
        b4.clicked.connect(self.use_project_layers)
        row.addWidget(b)
        row.addWidget(b3)
        row.addWidget(b4)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(40)
        self.log.setMaximumHeight(80)              # 0.31.10: a small box for the messages
        bottom = QWidget()                       # pinned to the bottom edge of the tab by _pinned()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addLayout(row)
        bl.addWidget(self.log, 1)
        self._data_bottom = bottom
        lay.addStretch()
        return w

    def _utm_zone(self):
        z = self.cb_utm_zone.currentData()
        return int(z) if z is not None else None

    def _crs_signature(self):
        """Input settings that decide the coordinates of the loaded boreholes."""
        return (self.cb_crs.currentData(), self._utm_zone(), bool(self.cb_utm_hemi.currentData()))

    def _crs_settings_changed(self, *_):
        """The coordinate settings were changed after Load data: the boreholes (and the map layer,
        sections, 3D models) still have the old coordinates, so say that they must be reloaded."""
        if self.boreholes and self._loaded_sig is not None \
                and self._crs_signature() != self._loaded_sig and not self._stale_warned:
            self._stale_warned = True
            self._msg("WARNING: the coordinate system settings were changed after the data were "
                      "loaded - press Load data again, otherwise the old coordinates are used.", True)

    def _source_crs_text(self):
        """Name of the coordinate system chosen for the CSV file (with the UTM zone)."""
        key = self.cb_crs.currentData()
        if not core.is_utm(key):
            return self.cb_crs.currentText()
        try:
            return core.crs_authid(key, self._utm_zone(), bool(self.cb_utm_hemi.currentData()))
        except ValueError:
            return self.cb_crs.currentText()

    def _crs_changed(self, *_):
        """Labels of the X / Y columns (in both roll boxes), the UTM zones and the guessed X / Y columns."""
        key = self.cb_crs.currentData()
        _, _, lx, ly, kx, ky = core.INPUT_CRS[key]
        for b in self._bundles.values():
            b["lab"]["bh"]["x"].setText(tr(lx))
            b["lab"]["bh"]["y"].setText(tr(ly))
        utm = core.is_utm(key)
        self.utm_row.setVisible(utm)
        self._crs_form.labelForField(self.utm_row).setVisible(utm)
        if utm:
            z0, z1, default, south_ok = core.utm_zone_info(key)
            zone = self.cb_utm_zone
            zone.blockSignals(True)
            zone.clear()
            for z in core.utm_valid_zones(key):
                zone.addItem(f"{z}", z)
            zone.setCurrentIndex(max(zone.findData(default), 0))
            zone.blockSignals(False)
            if not south_ok:
                self.cb_utm_hemi.setCurrentIndex(0)
            self.cb_utm_hemi.setEnabled(south_ok)
        hdr = self.hdr.get("bh")
        if hdr:
            combos = self.cb_bh
            combos["x"].setCurrentIndex(core.guess_column(hdr, kx))
            combos["y"].setCurrentIndex(core.guess_column(hdr, ky))

    def _tab_colors(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.tbl = QTableWidget(0, 4)
        self.tbl.verticalHeader().setDefaultSectionSize(30)     # compact rows (32x24 pattern icons)
        self.tbl.setHorizontalHeaderLabels([tr(t) for t in ("Lithology", "Colour", "Grain size", "Pattern")])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl.setMinimumHeight(300)                  # the colours and patterns need room (0.31.14)
        box_tbl = _collapsible("Lithologies, colours and patterns")      # open; the other boxes are folded
        QVBoxLayout(box_tbl).addWidget(self.tbl)
        lay.addWidget(box_tbl)
        box_seq = _collapsible("Stratigraphic sequence (youngest first)")
        vseq = QVBoxLayout(box_seq)
        box_disp = _collapsible("Stratigraphy in sections, models and legends")
        vdisp = QVBoxLayout(box_disp)
        self.strat_order = []
        self.lst_strat = QListWidget()
        self.lst_strat.setMaximumHeight(130)
        self.lst_strat.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.lst_strat.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.lst_strat.setToolTip("The stratigraphic units from the layers file, youngest at the top. Drag them, "
                                  "or use the buttons. The order is used in the legend of the sections and "
                                  "records, and the data are checked against it.")
        self.lst_strat.model().rowsMoved.connect(lambda *_: self._strat_list_changed())
        vseq.addWidget(self.lst_strat)
        self.strat_info = {}                       # {unit: {"code", "color", "cover"}} (0.31.5)
        rdet = QHBoxLayout()
        self.ed_ucode = QLineEdit()
        self.ed_ucode.setMaxLength(strat_sequence.MAX_CODE)
        self.ed_ucode.setPlaceholderText("Code")
        self.ed_ucode.setToolTip("An optional code of the selected unit (e.g. Q, N1).")
        self.btn_ucolor = QPushButton("Colour...")
        self.btn_ucolor.setToolTip("The colour of the selected unit (used when the model is divided by "
                                   "stratigraphy only). Right-click: back to the colour of the period.")
        self.chk_ucover = QCheckBox("Cover")
        self.chk_ucover.setToolTip("The unit belongs to the cover above the bedrock (the Quaternary is detected "
                                   "by its age when no unit is flagged). Used by Uncover Quaternary and by the "
                                   "bedrock surface line of the 2D section.")
        for w_ in (self.ed_ucode, self.btn_ucolor, self.chk_ucover):
            rdet.addWidget(w_)
        vseq.addLayout(rdet)
        rseq = QHBoxLayout()
        for text, fn in (("Move up", lambda: self._strat_move(-1)), ("Move down", lambda: self._strat_move(1)),
                         ("Sort automatically", self._strat_auto)):
            b_seq = QPushButton(text)
            b_seq.clicked.connect(fn)
            rseq.addWidget(b_seq)
        rseq.addStretch()
        vseq.addLayout(rseq)
        self.lst_strat.currentItemChanged.connect(lambda *_: self._strat_show_info())
        self.ed_ucode.editingFinished.connect(self._strat_store_info)
        self.chk_ucover.toggled.connect(lambda *_: self._strat_store_info())
        self.btn_ucolor.clicked.connect(self._strat_pick_color)
        self.btn_ucolor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.btn_ucolor.customContextMenuRequested.connect(lambda *_: self._strat_pick_color(reset=True))
        self.chk_legendgroup = QCheckBox("Legend: group the lithologies under their stratigraphic unit")
        self.chk_legendgroup.setChecked(True)
        self.chk_legendgroup.toggled.connect(lambda *_: self._strat_sync())
        vdisp.addWidget(self.chk_legendgroup)
        self.cb_legcols = QComboBox()
        self.cb_legpos = QComboBox()
        self.cb_legcols.addItem("1 column", 1)
        self.cb_legcols.addItem("2 columns", 2)
        self.cb_legcols.addItem("3 columns", 3)
        self.cb_legpos.addItem("Legend right of the section", "right")
        self.cb_legpos.addItem("Legend below the section", "below")
        self.chk_dimstrat = QCheckBox("Dim the units not selected in the list (new 2D sections)")
        self.chk_stratnames = QCheckBox("Name the units at the stratigraphic boundaries")
        self.chk_seqcorr = QCheckBox("Use the sequence as the age of the units in the 2D correlation "
                                     "(when the ages are not known)")
        self.chk_seqcorr.setChecked(True)
        self.chk_seqcorr.setToolTip("When the stratigraphy column holds names the plugin does not know as a period, "
                                    "the order of the list is used: a younger unit is laid over an older one and "
                                    "does not cross it, the older ones end under it (see also the bedrock slope).")
        self.sp_stratw = QDoubleSpinBox()
        self.sp_stratw.setRange(0.5, 8.0)
        self.sp_stratw.setSingleStep(0.5)
        self.sp_stratw.setValue(2.6)
        self.chk_dimstrat.toggled.connect(lambda *_: self._strat_sync())
        self.lst_strat.itemSelectionChanged.connect(lambda: self._strat_sync())
        for c_ in (self.cb_legcols, self.cb_legpos):
            c_.currentIndexChanged.connect(lambda *_: self._strat_sync())
        self.chk_stratnames.toggled.connect(lambda *_: self._strat_sync())
        self.sp_stratw.valueChanged.connect(lambda *_: self._strat_sync())
        fgr = QFormLayout()
        fgr.addRow("Legend columns", self.cb_legcols)
        fgr.addRow("Legend position", self.cb_legpos)
        fgr.addRow("Stratigraphic boundary width", self.sp_stratw)
        vdisp.addWidget(self.chk_dimstrat)
        vdisp.addWidget(self.chk_stratnames)
        vdisp.addWidget(self.chk_seqcorr)
        self.cb_group = QComboBox()
        self.cb_group.addItem("Lithology only", "litho")
        self.cb_group.addItem("Stratigraphy only", "strat")
        self.cb_group.addItem("Stratigraphy + lithology", "both")
        self.cb_group.setToolTip("How the bodies of the 2D section from boreholes and of the 3D full model are "
                                 "divided: by lithology (as before), by stratigraphic unit (all lithologies of a "
                                 "unit form one body) or by unit and lithology (e.g. Quaternary - loess and "
                                 "Neogene - clay are separate units that share a pattern).")
        fgr.addRow("Divide the model and the section by", self.cb_group)
        vdisp.addLayout(fgr)
        b_rel = QPushButton("Apply the division to the open 3D model")
        b_rel.setToolTip("Switches a model that was built as 'Stratigraphy + lithology' to the division chosen "
                         "above without calculating its geometry again.")
        b_rel.clicked.connect(self.relabel_model)
        vdisp.addWidget(b_rel)
        lay.addWidget(box_seq)
        lay.addWidget(box_disp)
        _fold(box_seq)
        _fold(box_disp)
        row = QHBoxLayout()
        b_ssave = QPushButton("Save style template...")
        b_ssave.setToolTip("Saves only the colours, grain sizes and patterns of the lithologies (not the paths of "
                           "the CSV files), to use in another project.")
        b_sload = QPushButton("Load style template...")
        b_sload.setToolTip("Applies the colours, grain sizes and patterns of a template to the lithologies with "
                           "the same names; the other ones wait for data that contain them.")
        b_ssave.clicked.connect(self.save_style_template)
        b_sload.clicked.connect(self.load_style_template)
        row.addWidget(b_ssave)
        row.addWidget(b_sload)
        lnk = QLabel('<a href="#help">Help</a>')
        lnk.setToolTip(LITHO_HELP)
        lnk.linkActivated.connect(lambda *_: QMessageBox.information(self, "Lithology", tr(LITHO_HELP)))
        row.addWidget(lnk)
        row.addStretch()
        lay.addLayout(row)
        return w

    def _strat_fill(self, order):
        self.strat_order = list(order)
        self.lst_strat.clear()
        stats = strat_sequence.unit_stats(self.boreholes)
        for u in self.strat_order:
            n, m = stats.get(u, (0, 0))
            code = self.strat_info.get(u, {}).get("code")
            text = f"{u}   ({n} {tr('layers')}, {m} {tr('boreholes')})" if n else u
            it = QListWidgetItem((f"[{code}] " if code else "") + text)
            it.setData(Qt.ItemDataRole.UserRole, u)
            self.lst_strat.addItem(it)
        self._strat_paint()
        self._strat_sync()

    def _strat_unit(self):
        it = self.lst_strat.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it is not None else None

    def _strat_show_info(self):
        u = self._strat_unit()
        d = self.strat_info.get(u, {}) if u else {}
        for w_ in (self.ed_ucode, self.chk_ucover):
            w_.blockSignals(True)
        self.ed_ucode.setText(d.get("code", ""))
        self.chk_ucover.setChecked(bool(d.get("cover")))
        for w_ in (self.ed_ucode, self.chk_ucover):
            w_.blockSignals(False)
        c = d.get("color", "")
        self.btn_ucolor.setStyleSheet(f"background-color: {c};" if c else "")

    def _strat_store_info(self, color=None):
        u = self._strat_unit()
        if not u:
            return
        d = dict(self.strat_info.get(u, {"code": "", "color": "", "cover": False}))
        d["code"] = self.ed_ucode.text().strip()
        d["cover"] = self.chk_ucover.isChecked()
        if color is not None:
            d["color"] = color
        self.strat_info[u] = d
        self._strat_paint()
        self._strat_show_info()
        self._strat_sync()

    def _strat_pick_color(self, *_a, reset=False):
        if self._strat_unit() is None:
            return
        if reset:
            self._strat_store_info("")
            return
        c = QColorDialog.getColor(QColor(self.strat_info.get(self._strat_unit(), {}).get("color") or "#cccccc"),
                                  self, "Colour of the unit")
        if c.isValid():
            self._strat_store_info(c.name())

    def _strat_paint(self):
        for i in range(self.lst_strat.count()):
            it = self.lst_strat.item(i)
            c = self.strat_info.get(it.data(Qt.ItemDataRole.UserRole), {}).get("color")
            it.setBackground(QColor(c) if c else QBrush())

    def _strat_list_changed(self):
        self.strat_order = [self.lst_strat.item(i).data(Qt.ItemDataRole.UserRole)
                            for i in range(self.lst_strat.count())]
        self._strat_sync()

    def _strat_sync(self):
        core.SECTION_STYLE["strat_order"] = list(self.strat_order)
        core.SECTION_STYLE["legend_group"] = self.chk_legendgroup.isChecked()
        core.SECTION_STYLE["legend_cols"] = self.cb_legcols.currentData() or 1
        core.SECTION_STYLE["legend_pos"] = self.cb_legpos.currentData() or "right"
        core.SECTION_STYLE["strat_width"] = self.sp_stratw.value()
        core.SECTION_STYLE["strat_names"] = self.chk_stratnames.isChecked()
        picked = {it.data(Qt.ItemDataRole.UserRole) for it in self.lst_strat.selectedItems()}
        core.SECTION_STYLE["strat_show"] = picked if self.chk_dimstrat.isChecked() and picked else None

    def _new_model_state(self):
        mode, info, ics = getattr(self, "_last_group", ("litho", {}, {}))
        return {"built": mode, "shown": mode, "info": info, "ics": ics, "fine": None}

    def relabel_model(self):
        """The open 3D model, built divided by 'Stratigraphy + lithology', switched to the division chosen now
        (any of the three, back and forth) without computing the geometry again."""
        st = getattr(self, "_model_state", None)
        new_mode = self.cb_group.currentData()
        if not st or st["built"] != "both" or not self.scene3d:
            QMessageBox.information(self, "3D model", "Build the 3D model divided by 'Stratigraphy + lithology' "
                                    "first; it can then be switched to the other divisions without a new "
                                    "calculation.")
            return
        if new_mode == st["shown"]:
            return
        if st["fine"] is None:                       # the model as it was built (the finest division)
            st["fine"] = ({n: list(v) for n, v in self.scene3d.items()}, dict(self.scene3d_bhs))
        fine_solids, fine_bhs = st["fine"]
        index = strat_sequence.GroupIndex(st["info"])
        mapping = index.mapping(new_mode)
        base_c = {lit: b.color() for lit, b in getattr(self, "btns", {}).items()}
        base_p = {lit: b.currentData() for lit, b in getattr(self, "pat_boxes", {}).items()}
        self._group_colors, self._group_patterns = {}, {}
        for k, (u, lit) in st["info"].items():
            new = mapping[k]
            if new_mode == "strat" and u:
                uc = self.strat_info.get(u, {}).get("color")
                self._group_colors[new] = QColor(uc) if uc else (st["ics"].get(u) or QColor(Qt.GlobalColor.gray))
                self._group_patterns[new] = ""
            else:
                if lit in base_c:
                    self._group_colors[new] = base_c[lit]
                if lit in base_p:
                    self._group_patterns[new] = base_p[lit]
        for name, solids in fine_solids.items():
            self.scene3d[name] = strat_sequence.relabel_solids(solids, index, new_mode)
        for name, bh in fine_bhs.items():
            layers = [replace(L, litho=mapping.get(L.litho, L.litho)) for L in bh.layers]
            self.scene3d_bhs[name] = replace(bh, layers=layers)
        self.scene3d_colors.update(self._group_colors)
        st["shown"] = new_mode
        self.open_web_viewer()

    def _strat_move(self, d):
        r = self.lst_strat.currentRow()
        if r < 0 or not 0 <= r + d < self.lst_strat.count():
            return
        it = self.lst_strat.takeItem(r)
        self.lst_strat.insertItem(r + d, it)
        self.lst_strat.setCurrentRow(r + d)
        self._strat_list_changed()

    def _strat_auto(self):
        order, loops = strat_sequence.auto_order(self.boreholes)
        self._strat_fill(order)
        if loops:
            self._msg(tr("WARNING: the stratigraphy of the boreholes contradicts itself at: ") + ", ".join(loops))
        n = len(strat_sequence.find_conflicts(self.boreholes, order))
        if n:
            self._msg(f"WARNING: {n} places where the boreholes contradict the sequence.")

    def _tab_logs(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QGroupBox("Boreholes (one to four)")
        form = QFormLayout(box)
        explain = QLabel("Choose up to four boreholes in one of two ways:\n"
                         "1) in the lists below - pick each borehole by its name;\n"
                         "2) in the map - select points of the 'Boreholes' layer with a QGIS selection tool "
                         "and press the button: the selected boreholes are filled into the lists.")
        explain.setWordWrap(True)
        form.addRow(explain)
        b_sel = QPushButton("Fill the lists from the selection in the map")
        b_sel.clicked.connect(self.logs_from_selection)
        form.addRow(b_sel)
        self.cb_logs = []
        for i in range(4):
            cb = QComboBox()
            cb.addItem("(none)", None)
            self.cb_logs.append(cb)
            form.addRow(f"Borehole {i + 1}", cb)
        lay.addWidget(box)

        opt = QGroupBox("Settings")
        of = QFormLayout(opt)
        self.cb_logmode = QComboBox()
        self.cb_logmode.addItem("Depth below the surface [m]", "depth")
        self.cb_logmode.addItem("Altitude [m a.s.l.]", "alt")
        of.addRow("Vertical axis", self.cb_logmode)
        self.sp_logscale = QDoubleSpinBox()
        self.sp_logscale.setRange(0, 500)
        self.sp_logscale.setSpecialValueText("auto")
        self.sp_logscale.setSuffix(" px/m")
        of.addRow("Vertical scale", self.sp_logscale)
        self.chk_logpat = QCheckBox("Lithologic patterns (FGDC) in the profiles")
        self.chk_logpat.setChecked(True)
        of.addRow(self.chk_logpat)
        self.chk_legall = QCheckBox("Legend: the whole project (not only the shown boreholes)")
        of.addRow(self.chk_legall)
        self.chk_logstrat = QCheckBox("Stratigraphy column next to the lithology column")
        self.chk_logstrat.setChecked(True)
        of.addRow(self.chk_logstrat)
        self.sp_patscale = QDoubleSpinBox()
        self.sp_patscale.setRange(0.1, 2.0)
        self.sp_patscale.setSingleStep(0.05)
        self.sp_patscale.setValue(0.45)
        of.addRow("Size of the patterns", self.sp_patscale)
        self.chk_recsep = QCheckBox("A separate window for each borehole (profiles and sedimentary records)")
        of.addRow(self.chk_recsep)
        lay.addWidget(opt)

        b1 = QPushButton("Create profiles (columns with layer descriptions)")
        b1.clicked.connect(self.create_profiles)
        b2 = QPushButton("Create sedimentary records (grain size + rock type legend)")
        b2.clicked.connect(self.create_records)
        bottom = QWidget()                       # pinned to the bottom edge of the tab by _pinned()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(b1)
        bl.addWidget(b2)
        self._logs_bottom = bottom
        lay.addWidget(QLabel("Colours and grain sizes of the rocks are set in the Lithology tab."))
        lay.addStretch()
        return w

    def _tab_2d(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        box1 = QGroupBox("Section line and corridor")
        lay1 = QVBoxLayout(box1)
        row = QHBoxLayout()
        b = QPushButton("Draw section line on map")
        b.clicked.connect(self.draw_line)
        b2 = QPushButton("Use selected line feature (active layer)")
        b2.clicked.connect(self.use_selected)
        row.addWidget(b)
        row.addWidget(b2)
        lay1.addLayout(row)
        b_clr = QPushButton("Clear section line")
        b_clr.clicked.connect(self.clear_line)
        lay1.addWidget(b_clr)
        b3d = QPushButton("Load section from 3D viewer...")
        b3d.setToolTip("Open a *.section3d.json file saved by the 3D viewer (panel Create 2D section). The 3D model "
                       "the section is cut from must have been created in this session. When the viewer is "
                       "connected to QGIS, 'Send section to QGIS' does the same without a file.")
        b3d.clicked.connect(self.load_section_from_viewer)
        lay1.addWidget(b3d)
        self.lbl_line = QLabel("No section line defined.")
        lay1.addWidget(self.lbl_line)
        form = QFormLayout()
        self.sp_off = QDoubleSpinBox()
        self.sp_off.setRange(0, 1e6)
        self.sp_off.setValue(50)
        self.sp_off.setSuffix(" m")
        form.addRow("Max. distance of borehole from line", self.sp_off)
        self.chk_corridor = QCheckBox("Show the corridor and the boreholes of the section in the map")
        self.chk_corridor.setChecked(True)
        self.chk_corridor.setToolTip(
            "The corridor (the maximum distance) around the line, and the boreholes: green = "
            "used, orange = used with a dashed outline (farther than the dashed limit), "
            "grey = left out because another borehole is closer than the minimum spacing.")
        form.addRow(self.chk_corridor)
        self.sp_gap = QDoubleSpinBox()
        self.sp_gap.setRange(0, 1e5)
        self.sp_gap.setValue(5)
        self.sp_gap.setSuffix(" m")
        self.sp_gap.setSpecialValueText("off")
        self.sp_gap.setToolTip("Boreholes closer together than this: only the one nearer to the "
                               "section line is used (0 = use all). Boreholes off the line are "
                               "drawn with dashed edges.")
        form.addRow("Min. spacing of boreholes", self.sp_gap)
        self.sp_dash = QDoubleSpinBox()
        self.sp_dash.setRange(0, 1e5)
        self.sp_dash.setValue(0)
        self.sp_dash.setSuffix(" m")
        self.sp_dash.setSpecialValueText("auto (size of the map marker)")
        self.sp_dash.setToolTip("A borehole whose distance from the section line is larger than "
                                "this is drawn with a dashed outline. Auto: the radius of the "
                                "circular marker of the 'Boreholes' layer at the current map "
                                "scale, i.e. the line passes through the marker.")
        form.addRow("Dashed outline farther than", self.sp_dash)
        lay1.addLayout(form)
        lay.addWidget(box1)
        box2 = QGroupBox("Geometry and projection")
        lay2 = QVBoxLayout(box2)
        form = QFormLayout()
        for sp in (self.sp_off, self.sp_gap, self.sp_dash):
            sp.valueChanged.connect(self._draw_corridor)
        self.chk_corridor.toggled.connect(self._draw_corridor)
        self.cb_xdip = QComboBox()
        self.cb_xdip.addItem("Auto (ground slope across the line)", "auto")
        self.cb_xdip.addItem("Manual (angle below)", "manual")
        self.cb_xdip.addItem("Off (real elevations)", "off")
        self.cb_xdip.setToolTip(
            "An inclined borehole crosses the section plane in one point only; its layers lie "
            "at a distance from the plane (known from the azimuth, the inclination and the "
            "distances of the collar and of the bottom from the line). The elevations of the "
            "layer boundaries are moved into the plane along the strata, which rise "
            "perpendicular to the section by the chosen cross slope.")
        form.addRow("Heights of layers in the section plane", self.cb_xdip)
        self.sp_xdip = QDoubleSpinBox()
        self.sp_xdip.setRange(-80, 80)
        self.sp_xdip.setDecimals(1)
        self.sp_xdip.setSuffix(" deg")
        self.sp_xdip.setToolTip("Manual cross slope of the strata: + = rising to the left of "
                                "the section line (looking from its start to its end).")
        form.addRow("Cross slope of the strata (manual)", self.sp_xdip)

        def _xdip_mode(*_):                       # the angle matters only in the manual mode
            self.sp_xdip.setEnabled(self.cb_xdip.currentData() == "manual")
        self.cb_xdip.currentIndexChanged.connect(_xdip_mode)
        _xdip_mode()
        self.sp_vex = QDoubleSpinBox()
        self.sp_vex.setRange(0, 100)
        self.sp_vex.setSpecialValueText("Auto")
        self.sp_vex.setValue(0)
        form.addRow("Vertical exaggeration", self.sp_vex)
        self.sp_hscale = QSpinBox()
        self.sp_hscale.setRange(0, section_labels.MAX_SCALE)
        self.sp_hscale.setSingleStep(100)
        self.sp_hscale.setPrefix("1 : ")
        self.sp_hscale.setSpecialValueText("Auto (fit to the window)")
        self.sp_hscale.setToolTip("Print scale of the section, e.g. 1 : 500. The section then has its true size "
                                  "on paper (PDF and SVG export); the vertical exaggeration follows from the "
                                  "vertical scale.")
        form.addRow("Print scale (horizontal)", self.sp_hscale)
        self.sp_vscale = QSpinBox()
        self.sp_vscale.setRange(0, section_labels.MAX_SCALE)
        self.sp_vscale.setSingleStep(10)
        self.sp_vscale.setPrefix("1 : ")
        self.sp_vscale.setSpecialValueText("Same as horizontal")
        self.sp_vscale.setToolTip("Vertical scale, e.g. 1 : 100 with the horizontal 1 : 500 = 5x exaggeration. "
                                  "Changing it sets the vertical exaggeration above and vice versa.")
        form.addRow("Vertical scale", self.sp_vscale)
        _link_scale_spins(self.sp_hscale, self.sp_vscale, self.sp_vex)
        self.sp_curv = QDoubleSpinBox()
        self.sp_curv.setRange(0, 1)
        self.sp_curv.setSingleStep(0.1)
        self.sp_curv.setValue(0.6)
        form.addRow("Boundary curvature (0 = straight, 1 = follow dip)", self.sp_curv)
        self.sp_bed = QDoubleSpinBox()
        self.sp_bed.setRange(0, 60)
        self.sp_bed.setValue(0)
        self.sp_bed.setSuffix(" deg")
        self.sp_bed.setSpecialValueText("off")
        form.addRow("Bedrock surface dip when not reached (off = connect borehole bottoms)", self.sp_bed)
        self.sp_round = QDoubleSpinBox()
        self.sp_round.setRange(0, 1)
        self.sp_round.setSingleStep(0.1)
        self.sp_round.setValue(0.6)
        form.addRow("Pinch-out roundness (0 = pointed, 1 = blunt)", self.sp_round)
        lay2.addLayout(form)
        self.chk_corr = QCheckBox("Correlate same lithology between neighbouring boreholes")
        self.chk_corr.setChecked(True)
        self.chk_merge = QCheckBox("Merge neighbouring layers of the same lithology")
        self.chk_merge.setChecked(True)
        self.chk_dip = QCheckBox("Follow the dip of neighbouring boreholes")
        self.chk_dip.setChecked(True)
        self.chk_trans = QCheckBox("Jagged boundary for lateral change of lithology")
        self.chk_trans.setChecked(True)
        self.chk_lab = QCheckBox("Show labels")
        self.chk_lab.setChecked(True)
        self.cb_labellevel = QComboBox()
        for label, val in (("Full", "full"), ("Compact", "compact"), ("Minimal", "minimal")):
            self.cb_labellevel.addItem(label, val)
        self.cb_labellevel.setToolTip("Full: name, elevations, distance from the line, azimuth and dip. "
                                      "Compact: name and elevations. Minimal: the name only.")
        self.chk_lab.toggled.connect(self.cb_labellevel.setEnabled)
        self.chk_legendpres = QCheckBox("Legend: only the lithologies present in the section")
        self.chk_legendpres.setChecked(True)
        self.chk_declutter = QCheckBox("Move overlapping labels apart")
        self.chk_declutter.setChecked(True)
        self.sp_alpha = QSpinBox()
        self.sp_alpha.setRange(10, 100)
        self.sp_alpha.setValue(100)
        self.sp_alpha.setSuffix(" %")
        self.sp_alpha.setToolTip("One opacity for the colour fill of the layers and for their hatching "
                                 "(100 % = opaque).")
        self.chk_strat = QCheckBox("Show stratigraphic boundaries when the section opens")
        self.chk_strat.setChecked(False)
        for chk in (self.chk_corr, self.chk_merge, self.chk_dip, self.chk_trans):
            lay2.addWidget(chk)
        # 0.32.0: the ground between the boreholes from the DEM (the raster is chosen on the 3D model tab)
        self.chk_dem2d = QCheckBox("Ground surface from the DEM (relief raster)")
        self.chk_dem2d.setChecked(False)
        self.chk_dem2d.setToolTip("The ground between the boreholes follows the DEM along the section line, "
                                  "like the 3D models: the section is moved up and down by the profile of the DEM "
                                  "minus the straight line between the collars (zero at every borehole, the layers "
                                  "keep their thickness under the ground). The raster is chosen in the "
                                  "Common settings of the 3D model tab. Without it, or where the DEM has no value, "
                                  "the ground is the straight line between the collars.")
        self.lbl_dem2d = QLabel("")
        self.lbl_dem2d.setWordWrap(True)
        self.lbl_dem2d.setContentsMargins(22, 0, 0, 0)
        self.chk_dem2d.toggled.connect(self._dem2d_label)
        lay2.addWidget(self.chk_dem2d)
        lay2.addWidget(self.lbl_dem2d)
        lay.addWidget(box2)
        box3 = QGroupBox("Appearance and labels")
        lay3 = QVBoxLayout(box3)
        lay3.addWidget(self.chk_lab)
        lay3.addWidget(self.chk_declutter)
        lay3.addWidget(self.chk_legendpres)
        lbl_row = QFormLayout()
        lbl_row.addRow("Label level", self.cb_labellevel)
        lbl_row.addRow("Opacity of fill and hatching", self.sp_alpha)
        lay3.addLayout(lbl_row)
        lay3.addWidget(self.chk_strat)
        lay.addWidget(box3)
        box4 = _collapsible("Overview of the prepared sections")
        lay4 = QVBoxLayout(box4)
        self.set_panel = SectionSetPanel(self.section_set, self.export_section_set)
        lay4.addWidget(self.set_panel)
        lay.addWidget(box4)
        b3 = QPushButton("Create cross section")
        b3.clicked.connect(self.create_section)
        self._create_btn_2d = b3                 # pinned to the bottom of the tab by _pinned()
        lay.addStretch()
        return w

    def _tab_3d(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        vw = QGroupBox("Output and 3D viewer")
        vf = QFormLayout(vw)
        self.cb_out = QComboBox()
        self.cb_out.addItems(["Plugin's 3D viewer (in the web browser)",
                              "QGIS 3D layers (for the QGIS 3D Map View)"])
        self.cb_out.setCurrentIndex(0)                 # default: the plugin's viewer
        self.cb_out.setToolTip("The model is created for the viewer chosen here: the plugin's own "
                               "viewer (WebGL, in the web browser) or the native QGIS 3D Map View with the "
                               "3D layers of the model. The model is created only "
                               "for the viewer chosen here and opens in it automatically.")
        vf.addRow("Open the created model in", self.cb_out)
        note = QLabel("Before creating the model, select the 3D viewer in which the results "
                      "will be displayed")
        note.setWordWrap(True)
        vf.addRow(note)
        bview = QPushButton("Reopen 3D viewer (models created in this session)")
        bview.setToolTip("Opens again the models created in this session for the viewer chosen in "
                         "'Open the created model in'.")
        bview.clicked.connect(self.open_viewer)
        vf.addRow(bview)
        lay.addWidget(vw)
        lay.addWidget(_heading("Models"))       # the two ways of making a 3D model

        gn = _collapsible("A) Fence model - network of 2D sections between neighbouring boreholes")
        fn = QFormLayout(gn)
        self.cb_net = QComboBox()
        self.cb_net.addItems(["Grid-like (nearest borehole in each direction)",
                              "Delaunay triangulation"])
        fn.addRow("Connect boreholes", self.cb_net)
        self.sp_maxe = QDoubleSpinBox()
        self.sp_maxe.setRange(0, 100000)
        self.sp_maxe.setSpecialValueText("auto")
        self.sp_maxe.setSuffix(" m")
        fn.addRow("Longest panel", self.sp_maxe)
        self.sp_pw = QDoubleSpinBox()
        self.sp_pw.setRange(0.2, 50)
        self.sp_pw.setValue(1.0)
        self.sp_pw.setSuffix(" m")
        fn.addRow("Panel thickness", self.sp_pw)
        self.sp_nslab = QDoubleSpinBox()
        self.sp_nslab.setRange(0.5, 200)
        self.sp_nslab.setValue(5.0)
        self.sp_nslab.setSuffix(" m")
        self.sp_nslab.setToolTip("Spacing of the DEM samples along a panel of the fence model (DEM: Common settings).")
        fn.addRow("Terrain sampling step (with a DEM)", self.sp_nslab)
        self.sp_colw = QDoubleSpinBox()
        self.sp_colw.setRange(0, 50)
        self.sp_colw.setValue(3.0)
        self.sp_colw.setSuffix(" m")
        self.sp_colw.setSpecialValueText("off")
        fn.addRow("Borehole columns (black pillars), width", self.sp_colw)
        self.chk_fill = QCheckBox("Interpolate layers between the sections (volume model)")
        self.chk_fill.setToolTip("Calculates the layers between the 2D sections: every triangle of \n"
                                 "neighbouring boreholes is interpolated from its three sections.")
        fn.addRow(self.chk_fill)
        self.cb_fillmode = QComboBox()
        self.cb_fillmode.addItems(["Smooth layers (sloped solids)", "Blocks (columns of boxes, old method)"])
        self.cb_fillmode.setToolTip("Smooth layers: layer boundaries are interpolated surfaces, dipping layers stay\n"
                                    "inclined and layers pinch out smoothly. "
                                    "Blocks: the method of versions up to 0.18.")
        fn.addRow("Interpolation", self.cb_fillmode)
        self.sp_fillcell = QDoubleSpinBox()
        self.sp_fillcell.setRange(0, 1000)
        self.sp_fillcell.setSpecialValueText("auto")
        self.sp_fillcell.setSuffix(" m")
        self.sp_fillcell.setToolTip("Mesh size of the interpolated volume "
                                    "(auto = 1/8 of the median distance of boreholes).")
        fn.addRow("Mesh size of the interpolated volume", self.sp_fillcell)
        bnet = QPushButton("Create network fence model")
        bnet.clicked.connect(self.build_network)
        fn.addRow(bnet)
        lay.addWidget(gn)

        ga = _collapsible("B) Full model from boreholes (all boreholes interpolated, no sections needed)")
        _accordion(gn, ga)                 # one of the two long lists of settings is open at a time
        fa = QFormLayout(ga)
        self.cb_gmethod = QComboBox()
        self.cb_gmethod.addItems(["Smooth layers (sloped solids)", "Blocks (bricks on a square grid)"])
        self.cb_gmethod.setToolTip("Smooth layers: the layer stack is interpolated at the nodes of a fine mesh "
                                   "and the \n"
                                   "layers are joined into smooth bodies - layer boundaries are exact surfaces and \n"
                                   "dipping layers stay inclined. Blocks: the older brick model.")
        fa.addRow("Method", self.cb_gmethod)
        self.cb_extent = QComboBox()
        self.cb_extent.addItems(["Between the boreholes (their hull)", "Rectangle around the boreholes"])
        self.cb_extent.setToolTip("Hull: only the triangles between neighbouring boreholes (no extrapolation).\n"
                                  "Rectangle: the model is extended around the boreholes (limited by the\n"
                                  "maximum distance from a borehole).")
        fa.addRow("Extent of the smooth model", self.cb_extent)
        self.cb_gmethod.currentIndexChanged.connect(lambda i: self.cb_extent.setEnabled(i == 0))
        self.sp_cell = QDoubleSpinBox()
        self.sp_cell.setRange(0, 5000)
        self.sp_cell.setSpecialValueText("auto")
        self.sp_cell.setSuffix(" m")
        self.sp_cell.setToolTip("Mesh size (smooth layers) or cell size (blocks); auto = 1/25 of the extent.")
        fa.addRow("Mesh / grid cell size", self.sp_cell)
        self.cb_gmode = QComboBox()
        self.cb_gmode.addItems(["Horizontal layers", "Layers parallel to the ground surface"])
        fa.addRow("Layer geometry (Quaternary always follows the surface)", self.cb_gmode)
        self.sp_k = QSpinBox()
        self.sp_k.setRange(1, 12)
        self.sp_k.setValue(4)
        fa.addRow("Nearest boreholes used for a node / cell", self.sp_k)
        self.sp_maxd = QDoubleSpinBox()
        self.sp_maxd.setRange(0, 100000)
        self.sp_maxd.setSpecialValueText("unlimited")
        self.sp_maxd.setSuffix(" m")
        self.sp_maxd.setToolTip("Hull: triangles with a side longer than twice this distance are left out.\n"
                                "Rectangle / blocks: nodes or cells farther than this from a borehole are left out.")
        fa.addRow("Max. distance from a borehole", self.sp_maxd)
        bg = QPushButton("Create full model")
        bg.clicked.connect(self.create_grid)
        fa.addRow(bg)
        lay.addWidget(ga)
        _fold(ga)                          # both lists start folded (see _accordion)
        _fold(gn)

        cols = _collapsible("Borehole columns")                  # 0.33.1: lithology / stratigraphy on the holes
        cl = QFormLayout(cols)
        self.cb_colby = QComboBox()
        self.cb_colby.addItems(["Black (as before)", "Lithology", "Stratigraphic units"])
        self.cb_colby.setToolTip("Colours of the borehole columns in the 3D viewer and in the QGIS 3D layers. In "
                                 "the plugin's viewer the choice can also be changed there (box Boreholes).")
        cl.addRow("Colour the columns by", self.cb_colby)
        btn = QPushButton("Show the boreholes in 3D (without a model)")
        btn.clicked.connect(self.show_borehole_columns)
        cl.addRow(btn)
        lay.addWidget(cols)

        lay.addWidget(_heading("Common settings and intrusions"))        # 0.33.0: not a part of Models
        com = _collapsible("Common settings")
        cf = QFormLayout(com)
        self.sp_dz = QDoubleSpinBox()
        self.sp_dz.setRange(0.25, 50)
        self.sp_dz.setValue(2.0)
        self.sp_dz.setSuffix(" m")
        cf.addRow("Vertical step (grid model, inclined borehole columns)", self.sp_dz)
        self.chk_edges = QCheckBox("Show block edges")
        self.chk_edges.setToolTip("Thin outlines of the blocks / panels in the 3D view "
                                  "(off = smooth surfaces without a mesh).")
        cf.addRow(self.chk_edges)
        self.chk_sel = QCheckBox("Use only boreholes selected in the 'Boreholes' map layer")
        cf.addRow(self.chk_sel)
        # 0.32.0: the DEM is a common setting - the fence model, the full model (smooth layers and blocks) and the
        # 2D section (check box on its tab) take the ground surface from it
        drow = QHBoxLayout()
        self.cb_dem = QComboBox()
        self.cb_dem.setToolTip("A raster layer of the relief. The ground surface of the fence model, of the full "
                               "model and (with the check box on the 2D section tab) of the 2D section follows it; "
                               "without a DEM the ground is interpolated from the borehole collars.")
        drow.addWidget(self.cb_dem, 1)
        bdem = QPushButton("Refresh")
        bdem.clicked.connect(self._refresh_dem)
        drow.addWidget(bdem)
        cf.addRow("DEM (ground between boreholes)", drow)
        self.cb_dem.currentIndexChanged.connect(self._dem2d_label)
        self._refresh_dem()
        self.chk_numpy = QCheckBox("Use the optional libraries when they are available (NumPy, SciPy, ...)")
        self.chk_numpy.setChecked(deps.is_enabled())
        self.chk_numpy.setToolTip("NumPy is part of QGIS; SciPy, shapely and trimesh are used when they are "
                                  "installed. They speed up the full model, the cutting of many sections, the "
                                  "checking of the solids and the tie-lines; the result is the same. Without "
                                  "them, or when this is off, the plugin calculates in pure Python "
                                  "(the Settings tab shows which library is used).")
        self.chk_numpy.toggled.connect(self._libraries_toggled)
        cf.addRow(self.chk_numpy)
        self.chk_geomcheck = QCheckBox("Check the geometry of the solids before exporting or cutting a model")
        self.chk_geomcheck.setChecked(True)
        self.chk_geomcheck.setToolTip("Looks for open surfaces, degenerate faces, flipped faces, overlaps and gaps "
                                      "between neighbouring solids and shows a warning; the solids can be repaired "
                                      "(close vertices welded, holes capped, faces turned outwards).")
        cf.addRow(self.chk_geomcheck)
        lay.addWidget(com)
        _fold(com)                         # folded at the start (0.32.7)

        intr = self._intrusion_box()
        lay.addWidget(intr)
        _fold(intr)
        lay.addWidget(_heading("Created models"))
        lay.addWidget(self._lithology_visibility_box())
        lay.addWidget(self._export_box())
        lay.addWidget(QLabel("QGIS layers: open them with View > New 3D Map View "
                             "(raise the vertical scale in the 3D view settings)."))
        lay.addStretch()
        return w

    # ---- visibility of lithologies in the 3D models
    # ---- intrusive bodies: dikes, sills, plugs (0.32.3)
    def _intrusion_box(self):
        box = _collapsible("Intrusions (dikes, sills, plugs)")
        # one inner widget: folding shows / hides only it, so the rows hidden for a kind of body stay hidden
        inner = QWidget()
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(inner)
        v = QVBoxLayout(inner)
        hint = QLabel("Bodies of intrusive rocks added to the 3D model as closed solids (they overlap the layers: "
                      "hide a layer or use the section plane in the viewer to see them; 2D sections cut from the 3D "
                      "model contain them). Dike: an inclined plate dipping to the right of its strike, X, Y is the "
                      "centre of its top edge. Sill: a horizontal plate. Plug: a column that may widen or narrow "
                      "with depth.")
        hint.setWordWrap(True)
        v.addWidget(hint)
        form = QFormLayout()
        self.cb_ikind = QComboBox()
        for code, text in (("dike", "Dike (vein)"), ("sill", "Sill (bedded intrusion)"), ("plug", "Plug (stock)")):
            self.cb_ikind.addItem(text, code)
        self.cb_ilit = QComboBox()
        self.cb_ilit.setEditable(True)
        self.cb_ilit.setToolTip("Lithology (the name and the colour come from the Lithology tab; "
                                "a new name gets a red colour).")
        form.addRow("Kind", self.cb_ikind)
        form.addRow("Lithology", self.cb_ilit)
        self._ispin = {}
        specs = (("x", "X", 0, -1e9, 1e9, 2, " m"), ("y", "Y", 0, -1e9, 1e9, 2, " m"),
                 ("z_top", "Top elevation", 0, -1e5, 1e5, 2, " m"),
                 ("z_bottom", "Bottom elevation", -50, -1e5, 1e5, 2, " m"),
                 ("azimuth", "Azimuth of the strike / length", 0, 0, 360, 1, " °"), ("dip", "Dip", 90, 1, 90, 1, " °"),
                 ("thickness", "Thickness", 2, 0.01, 1e5, 2, " m"), ("length", "Length", 100, 0.01, 1e5, 2, " m"),
                 ("width", "Width", 50, 0.01, 1e5, 2, " m"), ("radius", "Radius (top)", 20, 0.01, 1e5, 2, " m"),
                 ("radius_bottom", "Radius at the bottom (0 = the same)", 0, 0, 1e5, 2, " m"))
        self._irows = {}
        for key, label, val, lo, hi, dec, suf in specs:
            sp = QDoubleSpinBox()
            sp.setDecimals(dec)
            sp.setRange(lo, hi)
            sp.setValue(val)
            sp.setSuffix(suf)
            self._ispin[key] = sp
            lab = QLabel(label)
            form.addRow(lab, sp)
            self._irows[key] = (lab, sp)
        v.addLayout(form)
        row = QHBoxLayout()
        b_c = QPushButton("Centre of the boreholes")
        b_c.setToolTip("Fills X, Y and the top elevation from the loaded boreholes.")
        b_c.clicked.connect(self._intr_centre)
        b_add = QPushButton("Add to the list")
        b_add.clicked.connect(self._intr_add)
        b_rm = QPushButton("Remove selected")
        b_rm.clicked.connect(self._intr_remove)
        for b in (b_c, b_add, b_rm):
            row.addWidget(b)
        v.addLayout(row)
        self.lst_intr = QListWidget()
        self.lst_intr.setMaximumHeight(110)
        v.addWidget(self.lst_intr)
        b_go = QPushButton("Create the intrusions in the viewer")
        b_go.setToolTip("Replaces the group 'Intrusions' of the viewer by the bodies of the list "
                        "(an empty list removes it).")
        b_go.clicked.connect(self.create_intrusions)
        v.addWidget(b_go)
        self._intrusions = []
        self.cb_ikind.currentIndexChanged.connect(self._intr_kind)
        self._intr_kind()
        return box

    def _intr_kind(self, *_):
        show = {"dike": ("x", "y", "z_top", "z_bottom", "azimuth", "dip", "thickness", "length"),
                "sill": ("x", "y", "z_top", "azimuth", "thickness", "length", "width"),
                "plug": ("x", "y", "z_top", "z_bottom", "radius", "radius_bottom")}[self.cb_ikind.currentData()]
        for key, (lab, sp) in self._irows.items():
            lab.setVisible(key in show)
            sp.setVisible(key in show)

    def _intr_centre(self):
        if not self.boreholes:
            self._msg(tr("Load the data first."))
            return
        n = len(self.boreholes)
        self._ispin["x"].setValue(sum(b.x for b in self.boreholes) / n)
        self._ispin["y"].setValue(sum(b.y for b in self.boreholes) / n)
        self._ispin["z_top"].setValue(max(b.z for b in self.boreholes))

    def _intr_lithos(self):
        names = list(getattr(self, "btns", {}))
        have = {self.cb_ilit.itemText(i) for i in range(self.cb_ilit.count())}
        for n in names:
            if n not in have:
                self.cb_ilit.addItem(n)

    def _intr_add(self):
        self._intr_lithos()
        kind = self.cb_ikind.currentData()
        raw = {"kind": kind, "litho": self.cb_ilit.currentText()}
        raw.update({k: sp.value() for k, sp in self._ispin.items()})
        if raw["radius_bottom"] <= 0:
            raw["radius_bottom"] = None
        try:
            it = intrusions.parse(raw)
        except ValueError as e:
            QMessageBox.warning(self, "Intrusions", str(e))
            return
        self._intrusions.append(it)
        self.lst_intr.addItem(intrusions.describe(it))

    def _intr_remove(self):
        for item in self.lst_intr.selectedItems():
            row = self.lst_intr.row(item)
            self.lst_intr.takeItem(row)
            del self._intrusions[row]

    def create_intrusions(self):
        """The group 'Intrusions' of the viewer = the bodies of the list (the layers are not touched)."""
        if not self._intrusions:
            if self.scene3d.pop(intrusions.GROUP, None) is not None:
                self._msg(tr("The group Intrusions was removed from the viewer."))
                if self.cb_out.currentIndex() == 0 and self.scene3d:
                    self.open_web_viewer()
            else:
                self._msg(tr("The list of intrusions is empty."))
            return
        try:
            solids = intrusions.solids(self._intrusions)
        except ValueError as e:
            QMessageBox.warning(self, "Intrusions", str(e))
            return
        known = self.current_colors()
        colors = {}
        for it in self._intrusions:
            colors[it["litho"]] = known.get(it["litho"]) or QColor("#b03030")
        bhs = list(self.scene3d_bhs.values()) or list(self.boreholes)
        what = f"{len(solids)} intrusive bod{'y' if len(solids) == 1 else 'ies'}"
        self._finish_model({intrusions.GROUP: solids}, colors, "3D intrusions", solids, None, bhs, what)

    def _lithology_visibility_box(self):
        box = QGroupBox("Lithologies in the 3D models (tick = shown)")
        self.box_lit = box
        box.setVisible(False)               # there is nothing in the list before a model is made
        v = QVBoxLayout(box)
        self.lst_lit = QListWidget()
        self.lst_lit.setMaximumHeight(170)
        self.lst_lit.itemChanged.connect(self._apply_lithology_visibility)
        self.ed_litfilter = QLineEdit()
        self.ed_litfilter.setPlaceholderText("Filter lithologies...")
        self.ed_litfilter.setClearButtonEnabled(True)
        self.ed_litfilter.textChanged.connect(self._filter_lithologies)
        v.addWidget(self.ed_litfilter)
        v.addWidget(self.lst_lit)
        row = QHBoxLayout()
        for text, state in (("Show all", True), ("Hide all", False)):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, s=state: self._set_all_lithologies(s))
            row.addWidget(b)
        b_inv = QPushButton("Invert selection")
        b_inv.clicked.connect(self._invert_lithologies)
        row.addWidget(b_inv)
        v.addLayout(row)
        note = QLabel("One list for both viewers: it switches the QGIS 3D layers at once; the plugin's own viewer "
                      "takes it the next time it is opened.")
        note.setWordWrap(True)
        v.addWidget(note)
        self.model_layers = {}              # lithology -> ids of the 3D layers
        return box

    def _register_models(self, registry, colors):
        """Add the lithologies of a new 3D model to the list."""
        self.lst_lit.blockSignals(True)
        for lit, ids in registry.items():
            self.model_layers.setdefault(lit, []).extend(ids)
            if not self.lst_lit.findItems(lit, Qt.MatchFlag.MatchExactly):
                it = QListWidgetItem(lit)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked)
                c = colors.get(lit)
                if c is not None:
                    pm = QPixmap(14, 14)
                    pm.fill(QColor(c))
                    it.setIcon(QIcon(pm))
                self.lst_lit.addItem(it)
        self.lst_lit.blockSignals(False)
        self.box_lit.setVisible(self.lst_lit.count() > 0)
        self._apply_lithology_visibility()

    def _web_lithologies(self):
        return {lit for sol in self.scene3d.values() for _faces, lit in sol}

    def _register_lithologies(self, lithos, colors):
        """Add lithologies of a model for the plugin's own viewer (they have no QGIS layers) to the list."""
        self.lst_lit.blockSignals(True)
        for lit in sorted(lithos):
            if not self.lst_lit.findItems(lit, Qt.MatchFlag.MatchExactly):
                it = QListWidgetItem(lit)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked)
                c = colors.get(lit)
                if c is not None:
                    pm = QPixmap(14, 14)
                    pm.fill(QColor(c))
                    it.setIcon(QIcon(pm))
                self.lst_lit.addItem(it)
        self.lst_lit.blockSignals(False)
        self.box_lit.setVisible(self.lst_lit.count() > 0)

    def _hidden_lithologies(self):
        return [self.lst_lit.item(i).text() for i in range(self.lst_lit.count())
                if self.lst_lit.item(i).checkState() != Qt.CheckState.Checked]

    def _filter_lithologies(self, text):
        needle = text.strip().casefold()
        for i in range(self.lst_lit.count()):
            it = self.lst_lit.item(i)
            it.setHidden(bool(needle) and needle not in it.text().casefold())

    def _invert_lithologies(self):
        self.lst_lit.blockSignals(True)
        for i in range(self.lst_lit.count()):
            it = self.lst_lit.item(i)
            if not it.isHidden():
                on = it.checkState() == Qt.CheckState.Checked
                it.setCheckState(Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)
        self.lst_lit.blockSignals(False)
        self._apply_lithology_visibility()

    def _forget_removed_models(self):
        """Forget the 3D layers that were deleted from the QGIS project and the lithologies left without
        any layer (the list is then empty again and hides)."""
        project = QgsProject.instance()
        for lit in list(self.model_layers):
            alive = [lid for lid in self.model_layers[lit] if project.mapLayer(lid) is not None]
            if alive:
                self.model_layers[lit] = alive
            else:
                del self.model_layers[lit]
        self.lst_lit.blockSignals(True)
        web = self._web_lithologies()
        for i in reversed(range(self.lst_lit.count())):
            if self.lst_lit.item(i).text() not in self.model_layers and self.lst_lit.item(i).text() not in web:
                self.lst_lit.takeItem(i)
        self.lst_lit.blockSignals(False)
        self.box_lit.setVisible(self.lst_lit.count() > 0)

    def _apply_lithology_visibility(self, _item=None):
        self._forget_removed_models()
        root = QgsProject.instance().layerTreeRoot()
        for i in range(self.lst_lit.count()):
            it = self.lst_lit.item(i)
            on = it.checkState() == Qt.CheckState.Checked
            for lid in self.model_layers.get(it.text(), []):
                node = root.findLayer(lid)
                if node is not None:
                    node.setItemVisibilityChecked(on)

    def _set_all_lithologies(self, on):
        self.lst_lit.blockSignals(True)
        for i in range(self.lst_lit.count()):
            self.lst_lit.item(i).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.lst_lit.blockSignals(False)
        self._apply_lithology_visibility()

    # ---- data
    def _msg(self, s, critical=False):
        """Into the message box.  A serious error (critical=True: unreadable file, one-sheet workbook, no file
        chosen, no data loaded, changed coordinate system) is also shown in a warning window (like 'No line');
        warnings and information stay in the message box only (0.31.22)."""
        self.log.appendPlainText(tr(s))
        if critical:
            QMessageBox.warning(self, "Warning", tr(s))

    def _path(self, key):
        """The file of a table: the CSV file, or the workbook (both tables) - by the roll box in use."""
        if self._src == "xlsx":
            return self.fw_xl.filePath()
        return (self.fw_bh if key == "bh" else self.fw_ly).filePath()

    def _sheet_of(self, key, path):
        return self.sheets[key].currentData() if self._src == "xlsx" and xlsx.is_xlsx(path) else None

    def _csv_edited(self, key):
        self._src = "csv"
        self._reload_columns(key)

    def _csv_delim_edited(self, key):
        """A delimiter changed (also by a language change): only the CSV source is read again."""
        if self._src == "csv":
            self._reload_columns(key)

    def _xlsx_sheet_edited(self, key):
        self._src = "xlsx"
        self._reload_columns(key)

    def _source_toggled(self, src, collapsed):
        """A roll box was opened: its source feeds the tables now (the columns are read again)."""
        if collapsed:
            return
        self._src = src
        for key in ("bh", "ly"):
            path = self._path(key)
            if path and os.path.isfile(path):
                self._reload_columns(key)
            else:                                    # nothing chosen in this box: no columns of the other source
                self.hdr[key] = None
                self.hdr_idx[key] = None
                for cb in self._combos(key).values():
                    cb.clear()

    def _show_source(self, src):
        box = self.xl_box if src == "xlsx" else self.csv_box
        self._src = src
        if hasattr(box, "setCollapsed"):
            box.setCollapsed(False)

    def _fill_workbook(self, path):
        """The sheets of the workbook into both drop-downs (the first one for the boreholes, the second for the
        layers; the sheets chosen before stay when they exist)."""
        names = xlsx.sheet_names(path)
        for key, default in (("bh", 0), ("ly", 1)):
            sh = self.sheets[key]
            old = sh.currentText()
            sh.blockSignals(True)
            sh.clear()
            for n in names:
                sh.addItem(n, n)
            sh.setCurrentIndex(names.index(old) if old in names else min(default, len(names) - 1))
            sh.blockSignals(False)
        return names

    def _workbook_changed(self, path):
        if not path or not os.path.isfile(path) or not xlsx.is_xlsx(path):
            return
        self._src = "xlsx"
        try:
            names = self._fill_workbook(path)
        except Exception as e:
            self._msg(f"Cannot read {path}: {e}", True)
            return
        if len(names) >= 2:
            self._msg(f"The workbook has {len(names)} sheets: '{names[0]}' is used for the boreholes and "
                      f"'{names[1]}' for the layers (change it in the drop-downs of the sheets).")
            self.lbl_sheets.setVisible(False)
        else:
            warn = tr("The workbook has only one sheet: the boreholes and the layers need two sheets.")
            self.lbl_sheets.setText(warn)
            self.lbl_sheets.setVisible(True)
            self._msg(warn, True)                     # serious: red text + yellow bar
        for key in ("bh", "ly"):
            self._reload_columns(key)

    def _reload_columns(self, key):
        path = self._path(key)
        if not path or not os.path.isfile(path):       # e.g. a path that is being typed
            return
        try:
            header, _ = core.read_table(path, self.delims[key].currentData(), max_rows=1,
                                        sheet=self._sheet_of(key, path))
        except Exception as e:
            self.hdr[key] = None
            self.hdr_idx[key] = None
            for cb in self._combos(key).values():     # no column names of the previous file
                cb.clear()
            self._msg(f"Cannot read {path}: {e}", True)
            return
        # only columns with a heading are offered (blank headers were named "(column N)")
        kept = [i for i, h in enumerate(header) if not core.is_blank_header(h)]
        header = [header[i] for i in kept]
        self.hdr[key] = header
        self.hdr_idx[key] = kept
        combos = self._combos(key)
        crs_key = self.cb_crs.currentData() if hasattr(self, "cb_crs") else "sjtsk"
        for k, _, kw in self.fields[key]:
            if key == "bh" and k == "x":
                kw = core.INPUT_CRS[crs_key][4]
            elif key == "bh" and k == "y":
                kw = core.INPUT_CRS[crs_key][5]
            cb = combos[k]
            cb.clear()
            if k in ("strat", "azimuth", "dip"):
                cb.addItem("(none)")
                cb.addItems(header)
                cb.setCurrentIndex(core.guess_column(header, kw, default=-1) + 1)
            else:
                cb.addItems(header)
                cb.setCurrentIndex(core.guess_column(header, kw))

    def _file_col(self, key, i):
        """Column of the file for the index of a drop-down entry (-1 stays -1 = none)."""
        idx = self.hdr_idx.get(key)
        if i < 0:
            return -1
        return idx[i] if idx is not None and i < len(idx) else i

    def load_data(self):
        p1, p2 = self._path("bh"), self._path("ly")
        if not p1 or not p2:
            QMessageBox.warning(self, "Missing file", "Select both files (CSV, or sheets of an Excel workbook).")
            return
        try:
            h1, r1 = core.read_table(p1, self.delims["bh"].currentData(), sheet=self._sheet_of("bh", p1))
            h2, r2 = core.read_table(p2, self.delims["ly"].currentData(), sheet=self._sheet_of("ly", p2))
            if any(c.currentIndex() < 0 for c in list(self.cb_bh.values()) + list(self.cb_ly.values())
                   if c not in (self.cb_bh["azimuth"], self.cb_bh["dip"], self.cb_ly["strat"])):
                raise ValueError("Choose a column for every required field (a drop-down is empty).")
            m1 = {k: self._file_col("bh", c.currentIndex()) for k, c in self.cb_bh.items()}
            m1["azimuth"] = self._file_col("bh", self.cb_bh["azimuth"].currentIndex() - 1)  # -1 = none
            m1["dip"] = self._file_col("bh", self.cb_bh["dip"].currentIndex() - 1)
            m2 = {k: self._file_col("ly", c.currentIndex()) for k, c in self.cb_ly.items()}
            m2["strat"] = self._file_col("ly", self.cb_ly["strat"].currentIndex() - 1)
            bhs, warns = core.build_boreholes(
                h1, r1, m1, h2, r2, m2, self.cb_crs.currentData(),
                self._utm_zone(), bool(self.cb_utm_hemi.currentData()))
            if not bhs:                      # nothing valid: the previous data stay as they were
                msg = "\n".join(warns[:10]) if warns else "No valid boreholes found in the input file."
                QMessageBox.warning(self, "No boreholes loaded", msg)
                return
            # the column names are replaced only when the new data were built successfully
            self.boreholes = bhs
            self.bh_layer_id = None          # the map layer of the previous data set is not ours any more
            # the columns offered in the Data tab (no blank headers), like in the windows of the logs
            self.ly_header = [h for h in h2 if not core.is_blank_header(h)]
            self.litho_col = h2[m2["litho"]]
            self.strat_col = h2[m2["strat"]] if m2["strat"] >= 0 else ""
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))
            return
        self._after_load(warns, self._source_crs_text())

    def _after_load(self, warns, crs_text):
        """The data are in self.boreholes: reset everything that was made from the previous data and fill the
        tables of the tabs (after Load data and after the use of the layers of the project)."""
        self.clear_line()                    # the old line is in the CRS of the previous data
        self._loaded_sig = self._crs_signature()
        self._stale_warned = False
        self.log.clear()
        for v in list(self.viewers):         # open windows drawn from the previous data set
            stale = getattr(v, "mark_stale", None)
            if stale is not None:
                stale()
        self.scene3d.clear()                 # models of the previous data set
        self.section_set.mark_stale()
        self.set_panel.refresh()
        self.export_models.clear()
        self._geom_reports.clear()
        self.export_colors.clear()
        self.scene3d_colors.clear()
        self.scene3d_bhs.clear()
        self.model_layers.clear()
        self.lst_lit.clear()
        self.box_lit.setVisible(False)       # the list is empty again
        n_l = sum(len(b.layers) for b in self.boreholes)
        self._msg(f"Loaded {len(self.boreholes)} boreholes, {n_l} layers "
                  f"(input CRS: {crs_text}).")
        if core.work_crs_authid() != core.source_crs_authid():
            self._msg(f"The file is in degrees or Web Mercator, which cannot be used for distances "
                      f"in metres: the plugin works in {core.work_crs_authid()} (UTM zone of the "
                      f"boreholes); the QGIS project keeps {core.source_crs_authid()}.")
        if self.boreholes:
            b = self.boreholes[0]
            self._msg(f"First borehole {b.name}: x={b.x:.2f}, y={b.y:.2f} ({core.work_crs_authid()})")
        for w in warns[:200]:
            self._msg(tr("WARNING: ") + tr(w))
        self._strat_fill(strat_sequence.merge_order(self.strat_order, self.boreholes))
        rep = quality.analyse(self.boreholes, warns, bool(self.strat_col), self.strat_order)
        self._msg(" ".join(quality.summary_lines(rep, tr)[1:]) if rep["findings"] else tr("No problems found."))
        lithos = core.lithologies(self.boreholes)
        defaults = core.default_colors(lithos)
        self.tbl.setRowCount(len(lithos))
        self.btns, self.grain_boxes, self.pat_boxes = {}, {}, {}
        pat_model = self._pattern_model()
        for i, lit in enumerate(lithos):
            it = QTableWidgetItem(lit)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tbl.setItem(i, 0, it)
            cb = QgsColorButton()
            cb.setColor(defaults[lit])
            self.tbl.setCellWidget(i, 1, cb)
            self.btns[lit] = cb
            gb = QComboBox()
            for g in logs.GRAINS:
                gb.addItem(tr(logs.GRAIN_LABELS[g]), g)       # one language: the one of the Settings (0.31.25)
                gb.setItemData(gb.count() - 1, logs.GRAIN_LABELS[g], EN_ROLE)
            gb.setCurrentIndex(logs.GRAINS.index(logs.guess_grain(lit)))
            self.tbl.setCellWidget(i, 2, gb)
            self.grain_boxes[lit] = gb
            pb = PatternCombo()
            pb.setIconSize(QSize(32, 24))
            pb.setModel(pat_model)               # one model (133 icons) for all rows
            pb.setCurrentIndex(max(pb.findData(patterns.default_pattern(lit)), 0))
            self.tbl.setCellWidget(i, 3, pb)
            self.pat_boxes[lit] = pb
        self._apply_pending_litho()          # colours / grain sizes / patterns of a loaded settings file
        for i, cb in enumerate(self.cb_logs):
            cb.clear()
            cb.addItem("(none)", None)
            for b in self.boreholes:
                cb.addItem(b.name, b.name)
            if i == 0 and self.boreholes:
                cb.setCurrentIndex(1)

    def _pattern_model(self):
        """ONE item model with the pattern icons, shared by the combos of all lithologies."""
        model = QStandardItemModel(self)
        none = QStandardItem("(none)")
        none.setData("", Qt.ItemDataRole.UserRole)
        model.appendRow(none)
        for code in patterns.NAMES:
            ic = patterns.icon(code)
            item = QStandardItem(ic, patterns.label(code)) if ic is not None \
                else QStandardItem(patterns.label(code))
            item.setData(code, Qt.ItemDataRole.UserRole)
            model.appendRow(item)
        old = getattr(self, "_pat_model", None)
        if old is not None:
            old.deleteLater()                # the previous set of combos is being replaced
        self._pat_model = model
        return model

    # ---- the settings file (Save settings / Load settings)
    SETTINGS_TABS = (0, 1, 2, 3, 4)        # the tabs whose settings go to the file (not the Settings tab)

    def _pinned(self, content, bottom, bottom_stretch=0):
        """A tab whose content scrolls while `bottom` (a button, or a widget with buttons and the log) stays at the
        bottom edge, always visible; bottom_stretch > 0 lets it share the height with the content."""
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(_scrolled(content), 3 if bottom_stretch else 1)
        v.addWidget(bottom, bottom_stretch)
        return page

    def _ask_tabs(self, title):
        """Which tabs the settings file is saved from / loaded to: the indices (None = cancelled)."""
        dlg = QDialog(self)
        dlg.setWindowTitle(tr(title))
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel(tr("Choose the tabs:")))
        boxes = {}
        for i in self.SETTINGS_TABS:
            cb = QCheckBox(self.tabs.tabText(i))
            cb.setChecked(True)
            boxes[i] = cb
            v.addWidget(cb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if not dlg.exec():
            return None
        chosen = {i for i, cb in boxes.items() if cb.isChecked()}
        if not chosen:
            QMessageBox.warning(self, tr(title), tr("Choose at least one tab."))
            return None
        return chosen

    def _tab_of(self, widget):
        """Index of the tab that contains the widget (None when it is in none of them)."""
        for i in range(self.tabs.count()):
            if widget is not None and self.tabs.widget(i).isAncestorOf(widget):
                return i
        return None

    def _settings_widgets(self):
        """{name: widget} of the simple controls of the dialog (named cb_*, chk_*, sp_*)."""
        kinds = (QComboBox, QCheckBox, QSpinBox, QDoubleSpinBox)
        return {n: w for n, w in vars(self).items() if n.startswith(("cb_", "chk_", "sp_")) and isinstance(w, kinds)}

    def _collect_settings(self, tabs=None):
        """tabs = the indices of the tabs to save (None = all)."""
        tabs = set(self.SETTINGS_TABS) if tabs is None else set(tabs)
        widgets = {}
        for name, w in self._settings_widgets().items():
            if self._tab_of(w) not in tabs:
                continue
            if isinstance(w, QCheckBox):
                widgets[name] = w.isChecked()
            elif isinstance(w, QComboBox):
                data = w.currentData()
                widgets[name] = {"text": english_text(w),
                                 "data": data if data is None or isinstance(data, (str, int, float, bool)) else None}
            else:
                widgets[name] = w.value()
        files = {}
        for key, _fw, combos in (("bh", self.fw_bh, self.cb_bh), ("ly", self.fw_ly, self.cb_ly)):
            if 0 not in tabs:
                break
            path = self._path(key)
            files[key] = {"path": path, "delimiter": self.delims[key].currentData(),
                          "sheet": self.sheets[key].currentText() if self._sheet_of(key, path) else "",
                          "columns": {k: cb.currentText() for k, cb in combos.items()}}
        litho = dict(self._pending_litho) if 1 in tabs else {}    # not yet applied entries are kept
        for lit, btn in (getattr(self, "btns", {}).items() if 1 in tabs else ()):
            litho[lit] = {"color": btn.color().name(), "grain": self.grain_boxes[lit].currentData(),
                          "pattern": self.pat_boxes[lit].currentData() or ""}
        return config.make(widgets, files, litho, _plugin_version(),
                           list(self.strat_order) if 1 in tabs else [],
                           dict(self.strat_info) if 1 in tabs else {})

    def save_settings_to_file(self):
        tabs = self._ask_tabs("Save settings")
        if tabs is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save settings", "borehole_sections_settings.json",
                                              "Settings (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
            if not _replace_ok(self, path):
                return
        try:
            text = config.dumps(self._collect_settings(tabs))
            with utils.atomic_open(path) as f:
                f.write(text)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Save settings", f"The settings could not be saved: {e}")
            return
        self._msg(f"Settings saved to {path}.")

    def load_settings_from_file(self):
        tabs = self._ask_tabs("Load settings")
        if tabs is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Load settings", "", "Settings (*.json);;All files (*)")
        if not path:
            return
        try:
            with open(path, "rb") as fh:
                if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):      # a pipe / device would block QGIS
                    raise ValueError("not a regular file")
                raw = fh.read(config.MAX_BYTES + 1)
            loaded = config.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as e:
            QMessageBox.warning(self, "Load settings", f"This is not a usable settings file: {e}")
            return
        loaded["widgets"] = {n: v for n, v in loaded["widgets"].items()
                             if self._tab_of(self._settings_widgets().get(n)) in tabs}
        if 0 not in tabs:
            loaded["files"] = {}
        if 1 not in tabs:
            loaded["lithologies"] = {}
        self._apply_settings(loaded, path)

    def _apply_settings(self, s, path=""):
        if s.get("strat_info"):
            self.strat_info = {u: dict(d) for u, d in s["strat_info"].items()}
        if s.get("strat_sequence"):
            self._strat_fill(strat_sequence.merge_order(s["strat_sequence"], self.boreholes)
                             if self.boreholes else s["strat_sequence"])
        # 1. the files (the delimiter first: it re-reads the file; then the path; then the chosen columns)
        for key, fw, combos in (("bh", self.fw_bh, self.cb_bh), ("ly", self.fw_ly, self.cb_ly)):
            item = s["files"].get(key)
            if not item:
                continue
            dl = self.delims[key]
            idx = dl.findData(item["delimiter"])
            if idx >= 0:
                dl.blockSignals(True)
                dl.setCurrentIndex(idx)
                dl.blockSignals(False)
            if item["path"] and os.path.isfile(item["path"]):
                if xlsx.is_xlsx(item["path"]):
                    if self.fw_xl.filePath() != item["path"]:
                        self.fw_xl.blockSignals(True)
                        self.fw_xl.setFilePath(item["path"])
                        self.fw_xl.blockSignals(False)
                        self._fill_workbook(item["path"])
                    i_sh = self.sheets[key].findText(item.get("sheet", ""))
                    if i_sh >= 0:
                        self.sheets[key].blockSignals(True)
                        self.sheets[key].setCurrentIndex(i_sh)
                        self.sheets[key].blockSignals(False)
                    self._show_source("xlsx")
                else:
                    fw.blockSignals(True)
                    fw.setFilePath(item["path"])
                    fw.blockSignals(False)
                    self._show_source("csv")
                self._reload_columns(key)              # also when the path is the same as before
                combos = self.cb_bh if key == "bh" else self.cb_ly       # those of the source in use
                for k, text in item["columns"].items():
                    cb = combos.get(k)
                    if cb is not None and cb.findText(text) >= 0:
                        cb.setCurrentIndex(cb.findText(text))
            elif item["path"]:
                self._msg(f"WARNING: the file {item['path']} of the settings was not found - choose it again.")
        # 2. the check boxes, drop-downs and numbers
        known = self._settings_widgets()
        applied = skipped = 0
        for name, value in s["widgets"].items():
            w = known.get(name)
            if w is None:
                skipped += 1
                continue
            if isinstance(w, QCheckBox) and isinstance(value, bool):
                w.setChecked(value)
            elif isinstance(w, QComboBox) and isinstance(value, dict):
                i = w.findData(value["data"]) if value["data"] is not None else -1
                if i < 0:
                    i = find_english(w, value["text"])
                if i < 0:
                    skipped += 1
                    continue
                w.setCurrentIndex(i)
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)) and isinstance(value, (int, float)) \
                    and not isinstance(value, bool):
                w.setValue(value)
            else:
                skipped += 1
                continue
            applied += 1
        # 3. the lithologies (now when the table exists, else when the data are loaded)
        if s["lithologies"]:                          # a file without them (or not chosen) keeps the waiting ones
            self._pending_litho = dict(s["lithologies"])
        self._apply_pending_litho()
        waiting = len(self._pending_litho)
        where = tr(" from {0}").format(path) if path else ""
        text = tr("Settings loaded{0}: {1} values").format(where, applied)
        if skipped:
            text += tr(", {0} skipped").format(skipped)
        text += tr("; {0} lithologies wait for the data (press Load data).").format(waiting) if waiting else "."
        self._msg(text + tr(" Press Load data to read the files."))

    def _style_entries(self):
        """{lithology: {"color", "grain", "pattern"}} of the table of the Lithology tab."""
        return {lit: {"color": btn.color().name(), "grain": self.grain_boxes[lit].currentData(),
                      "pattern": self.pat_boxes[lit].currentData()} for lit, btn in getattr(self, "btns", {}).items()}

    def save_style_template(self):
        entries = self._style_entries()
        if not entries:
            self._msg("Load data first: the table of the lithologies is empty.", True)
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save style template", "lithology_style.json",
                                              "Style template (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
            if not _replace_ok(self, path):
                return
        try:
            with utils.atomic_open(path) as f:
                f.write(config.dump_style(entries, _plugin_version()))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Style template", f"The template could not be saved: {e}")
            return
        self._msg(f"Style template saved to {path} ({len(entries)} lithologies).")

    def load_style_template(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load style template", "", "Style template (*.json)")
        if not path:
            return
        try:
            with open(path, "rb") as fh:
                if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                    raise ValueError("not a regular file")
                raw = fh.read(config.MAX_BYTES + 1)
            template = config.load_style(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as e:
            QMessageBox.warning(self, "Style template", f"This is not a usable style template: {e}")
            return
        names = list(getattr(self, "btns", {}))
        found, unused = config.match_style(template, names)
        self._pending_litho.update(found)
        self._apply_pending_litho()
        for lit in unused:                        # not in the table yet: applied when the data are loaded
            self._pending_litho.setdefault(lit, template[lit])
        self._msg(tr("Style template loaded: {0} of {1} lithologies styled").format(len(found), len(names))
                  + (tr(", {0} entries wait for other data.").format(len(unused)) if unused else "."))

    def _apply_pending_litho(self):
        """Colour, grain size and pattern from a loaded settings file for the lithologies of the table."""
        btns = getattr(self, "btns", {})
        for lit in [name for name in self._pending_litho if name in btns]:
            entry = self._pending_litho.pop(lit)
            if "color" in entry:
                btns[lit].setColor(QColor(entry["color"]))
            gb = self.grain_boxes[lit]
            if entry.get("grain") is not None and gb.findData(entry["grain"]) >= 0:
                gb.setCurrentIndex(gb.findData(entry["grain"]))
            pb = self.pat_boxes[lit]
            if entry.get("pattern") is not None and pb.findData(entry["pattern"]) >= 0:
                pb.setCurrentIndex(pb.findData(entry["pattern"]))

    def current_colors(self):
        out = {lit: b.color() for lit, b in getattr(self, "btns", {}).items()}
        out.update(getattr(self, "_group_colors", {}))           # keys of the division by stratigraphy
        return out

    def _grouped(self, bhs):
        """The boreholes divided as chosen in 'Divide the model and the section by' (Lithology tab); the colours
        and patterns of the new keys are kept for current_colors / current_patterns."""
        mode = self.cb_group.currentData()
        self._group_colors, self._group_patterns = {}, {}
        new, info = strat_sequence.regroup(bhs, mode)
        self._last_group = (mode, dict(info), {})
        if not info:
            return bhs
        base_c = {lit: b.color() for lit, b in getattr(self, "btns", {}).items()}
        base_p = {lit: b.currentData() for lit, b in getattr(self, "pat_boxes", {}).items()}
        units = sorted({u for u, _l in info.values() if u})
        ics = {}
        for bh in bhs:
            for L in bh.layers:
                u = strat_sequence.unit_of(L)
                if u and u not in ics and L.age is not None and L.age[0] == L.age[1]:
                    ics[u] = QColor(core.STRAT_COLORS[L.age[0]])
        fallback = core.default_colors(units)
        self._last_group = (mode, dict(info), ics)
        for key, (u, lit) in info.items():
            if mode == "both" or not u:
                if lit in base_c:
                    self._group_colors[key] = base_c[lit]
                if lit in base_p:
                    self._group_patterns[key] = base_p[lit]
            else:
                uc = self.strat_info.get(u, {}).get("color")
                self._group_colors[key] = ((QColor(uc) if uc else None) or ics.get(u) or fallback.get(u)
                                           or QColor(Qt.GlobalColor.gray))
                self._group_patterns[key] = ""
        return new

    def current_grains(self):
        return {lit: b.currentData() for lit, b in getattr(self, "grain_boxes", {}).items()}

    def current_patterns(self):
        out = {lit: b.currentData() for lit, b in getattr(self, "pat_boxes", {}).items()}
        out.update(getattr(self, "_group_patterns", {}))
        return out

    def _offer_project_layers(self):
        """No data in the plugin, but the project has the layers 'Boreholes' and 'Layers': offer to use them."""
        pts, tbl = core.find_plugin_layers()
        if pts is None or tbl is None or getattr(self, "_layers_declined", False):
            return False
        ask = QMessageBox.question(
            self, tr("Layers in the project"),
            tr("No data are loaded in the plugin, but the project has the layers 'Boreholes' and 'Layers'. "
               "Use them for the models and the sections?"))
        if ask != QMessageBox.StandardButton.Yes:
            self._layers_declined = True
            return False
        return self.use_project_layers()

    def _need_data(self):
        if not self.boreholes and self._offer_project_layers():
            return True
        if not self.boreholes:
            self._msg("No input data were imported: load data first (the Data tab), "
                      "or use the layers of the project.", True)
            return False
        if self._loaded_sig is not None and self._crs_signature() != self._loaded_sig:
            self._msg("The coordinate system settings (the Data tab) were changed after the data "
                      "were loaded. Press Load data again so that the boreholes, the map "
                      "layer, the sections and the 3D models use the new settings.", True)
            return False
        return True

    def _gpkg_path(self):
        """The GeoPackage file for the layers (asked once; the same file while the layers use it); None = cancelled."""
        for lyr in core.find_plugin_layers(marked_only=True):
            src = lyr.source().split("|")[0] if lyr is not None and lyr.providerType() == "ogr" else ""
            if src.lower().endswith(".gpkg"):
                return src
        start = os.path.join(os.path.expanduser("~"), "boreholes.gpkg")
        path, _ = QFileDialog.getSaveFileName(self, tr("GeoPackage for the layers of the boreholes"), start,
                                              "GeoPackage (*.gpkg)")
        if not path:
            return None
        if not path.lower().endswith(".gpkg"):
            path += ".gpkg"
            if not _replace_ok(self, path):
                return None
        return path

    def add_points(self):
        """The point layer 'Boreholes' and the table 'Layers' (with the relation between them) in the project.  The
        layers made earlier by the plugin are updated, not added again; a big data set goes to a GeoPackage file."""
        if not self._need_data():
            return
        pts, tbl = core.find_plugin_layers(marked_only=True)
        n_l = sum(len(b.layers) for b in self.boreholes)
        path = None
        if (pts is None or tbl is None) and core.want_gpkg(settings.get("layer_storage"), len(self.boreholes), n_l):
            path = self._gpkg_path()
            if path is None:
                self._msg("No GeoPackage file chosen: the layers are temporary (they live only in this QGIS session).")
        project = QgsProject.instance()
        try:
            with _busy():
                new = []
                if pts is None:
                    pts = core.make_borehole_point_layer(self.boreholes)
                    if path:
                        pts = core.save_to_gpkg(pts, path, core.BOREHOLES_LAYER, True)
                    new.append(pts)
                else:
                    core.clear_layer(pts)
                    core.fill_borehole_points(pts, self.boreholes)
                    pts.triggerRepaint()
                if tbl is None:
                    tbl = core.make_layers_table(self.boreholes, self.strat_col)
                    if path:
                        tbl = core.save_to_gpkg(tbl, path, core.LAYERS_TABLE, False)
                    new.append(tbl)
                else:
                    core.clear_layer(tbl)
                    core.fill_layers_table(tbl, self.boreholes, self.strat_col)
                    tbl.triggerRepaint()
                if self.chk_proj.isChecked():
                    crs = QgsCoordinateReferenceSystem(core.source_crs_authid())
                    if crs.isValid():
                        project.setCrs(crs)     # the project uses the CRS of the CSV file
                for lyr in new:
                    project.addMapLayer(lyr)
                core.set_relation(pts, tbl)
        except Exception as e:                  # a file that cannot be written, a provider that refuses ...
            core.log_warning(f"Adding the layers failed: {type(e).__name__}: {e}")
            self._msg(tr("Cannot add the layers to the project: {0}").format(e), True)
            return
        self.bh_layer_id = pts.id()
        nb = len(self.boreholes)
        if path:
            self._msg(tr("The layers 'Boreholes' ({0}) and 'Layers' ({1}) were added to the project and saved in the "
                         "GeoPackage {2}").format(nb, n_l, path))
        elif new:
            self._msg(tr("The layers 'Boreholes' ({0}) and 'Layers' ({1}) were added to the project as temporary "
                         "layers (lost when the project is closed).").format(nb, n_l))
        else:
            self._msg(tr("The layers 'Boreholes' ({0}) and 'Layers' ({1}) were updated in the project (no new "
                         "layers were added).").format(nb, n_l))
        self.iface.mapCanvas().zoomToFullExtent()

    def use_project_layers(self):
        """Take the boreholes from the layers 'Boreholes' and 'Layers' of the QGIS project (no file is loaded)."""
        pts, tbl = core.find_plugin_layers()
        if pts is None or tbl is None:
            self._msg("The project has no point layer 'Boreholes' together with a table 'Layers' "
                      "(fields borehole, from_m, to_m, lithology).", True)
            return False
        try:
            with _busy():
                bhs, warns = core.boreholes_from_layers(pts, tbl)
        except Exception as e:
            self._msg(tr("Cannot use the layers of the project: {0}").format(e), True)
            return False
        self.boreholes = bhs
        self.bh_layer_id = pts.id()
        self.ly_header = list(core.TABLE_FIELDS)
        self.litho_col = "lithology"
        self.strat_col = "stratigraphy" if any(lay.strat_text for b in bhs for lay in b.layers) else ""
        self._after_load(warns, tr("layers of the QGIS project") + " " + core.work_crs_authid())
        return True

    def _bh_layers(self):
        """The borehole point layer added by this plugin (by id), else layers named 'Boreholes'."""
        lyr = QgsProject.instance().mapLayer(self.bh_layer_id) if self.bh_layer_id else None
        return [lyr] if lyr is not None else QgsProject.instance().mapLayersByName("Boreholes")

    @staticmethod
    def _selected_names(lyr):
        """Names (attribute 'name') of the selected features; a foreign layer called
        'Boreholes' without such an attribute gives nothing."""
        if not hasattr(lyr, "selectedFeatures") or lyr.fields().indexFromName("name") < 0:
            return []
        names = []
        for f in lyr.selectedFeatures():
            v = f["name"]
            if v is None or (hasattr(v, "isNull") and v.isNull()):     # NULL in the table
                continue
            names.append(str(v))
        return names

    # ---- borehole logs
    def logs_from_selection(self):
        """Fill the four lists with the boreholes selected in the map: in the layer made by the plugin, else in
        a layer called 'Boreholes', else in the active layer of QGIS - the first one that has a selection."""
        if not self._need_data():
            return
        layers = list(self._bh_layers())
        active = self.iface.activeLayer() if hasattr(self.iface, "activeLayer") else None
        if active is not None and all(active.id() != lyr.id() for lyr in layers):
            layers.append(active)
        known = {b.name for b in self.boreholes}
        names, selected, seen_layer = [], 0, False
        for lyr in layers:
            if not hasattr(lyr, "selectedFeatures") or lyr.fields().indexFromName("name") < 0:
                continue
            seen_layer = True
            picked = self._selected_names(lyr)
            selected += len(picked)
            names = [n for n in dict.fromkeys(picked) if n in known]
            if names:
                break
        if not names:
            if not seen_layer:
                text = ("There is no point layer 'Boreholes' with a 'name' column in the project. Add the boreholes "
                        "to the map first (the Data tab: Add boreholes to map).")
            elif selected == 0:
                text = ("Nothing is selected in the map. Select points of the 'Boreholes' layer with a QGIS "
                        "selection tool (Select Features by Rectangle / by Value), then press this button again.")
            else:
                text = ("The selected points are not boreholes of the loaded data (their 'name' does not match). "
                        "Press Load data again after changing the files.")
            QMessageBox.information(self, "Selection", text)
            return
        if len(names) > 4:
            QMessageBox.information(self, "Selection",
                                    f"{len(names)} boreholes are selected - the first four are used.")
        for i, cb in enumerate(self.cb_logs):
            cb.setCurrentIndex(max(0, cb.findData(names[i])) if i < len(names) else 0)
        self._msg(f"Borehole logs: {min(len(names), 4)} borehole(s) taken from the map selection.")

    def _log_boreholes(self):
        if not self._need_data():
            return []
        picked = []
        for cb in self.cb_logs:
            name = cb.currentData()
            if name is not None and name not in [b.name for b in picked]:
                picked += [b for b in self.boreholes if b.name == name][:1]
        picked = [b for b in picked if b.layers]
        if not picked:
            QMessageBox.warning(self, "No borehole", "Select at least one borehole with layers.")
        return picked

    def _log_view(self, bhs, desc_col, prof_col, merge, strat_col):
        """Copies of the boreholes: litho = value of the lithology column (colours, patterns),
        desc = value of the description column, age = from the stratigraphy column; each item
        is taken from its own column; optionally identical neighbours are merged."""
        def value(L, col):
            if not col:                       # column without a header name: no value
                return ""
            if col == self.litho_col:
                return L.litho
            return ((L.extra or {}).get(col) or "").strip()

        def strat_of(L):
            """(age for the colour, text of the column): the text is the CSV value as it is written."""
            if strat_col == NO_STRAT:
                return None, ""
            raw = value(L, strat_col)
            if self.strat_col and strat_col == self.strat_col and L.age is not None:
                return L.age, raw
            return (core.parse_strat(raw) if raw else None), raw

        out = []
        for b in bhs:
            lay = []
            for L in core.clean_layers(b.layers):
                prof = value(L, prof_col) or "(unknown)"
                age, stext = strat_of(L)
                lay.append(core.Layer(L.top, L.bottom, prof, age, L.extra,
                                      value(L, desc_col) or prof, stext))
            out.append(replace(b, layers=core.merge_same_lithology(lay) if merge else lay))
        return out

    def _default_strat_col(self):
        """The column the stratigraphy of the profiles is taken from at first: the one chosen on the Data
        tab (by default the column called Stratigraphy), when there is none the nearest column by its
        name (period, age, system...); "" when the file has nothing like it.  The side panel of the
        window can change it."""
        if self.strat_col:
            return self.strat_col
        i = core.guess_column(self.ly_header, STRAT_KEYWORDS, -1)
        return self.ly_header[i] if 0 <= i < len(self.ly_header) and self.ly_header[i] else ""

    def _log_style(self, bhs):
        """Colours, grain sizes and patterns: those of the Lithology tab, defaults for other values."""
        lithos = core.lithologies(bhs)
        colors = {lit: c.name() for lit, c in self.current_colors().items()}
        for lit, c in core.default_colors([lit for lit in lithos if lit not in colors]).items():
            colors[lit] = c.name()
        grains = self.current_grains()
        pats = self.current_patterns()
        for lit in lithos:
            grains.setdefault(lit, logs.guess_grain(lit))
            pats.setdefault(lit, patterns.default_pattern(lit))
        return colors, grains, pats

    def _open_log(self, kind, bhs):
        """Window with the profiles (kind 'profiles') or the sedimentary records of `bhs`."""
        mode, scale = self.cb_logmode.currentData(), self.sp_logscale.value()
        show_pat = self.chk_logpat.isChecked()
        pscale = self.sp_patscale.value()

        def build(desc_col, prof_col, merge, strat_col):
            view = self._log_view(bhs, desc_col, prof_col, merge, strat_col)
            whole = (self._log_view(self.boreholes, desc_col, prof_col, merge, strat_col)
                     if self.chk_legall.isChecked() else None)
            colors, grains, pats = self._log_style(list(view) + list(whole or []))
            if kind == "profiles":
                cmds = logs.build_profiles(view, colors, pats, mode, scale, logs.qt_measure(),
                                           show_pat, strat_col != NO_STRAT, True, self.strat_order,
                                           self.chk_legendgroup.isChecked(), whole)
            else:
                cmds = logs.build_records(view, colors, grains, pats, scale, logs.qt_measure(),
                                          mode=mode, strat_order=self.strat_order,
                                          strat_group=self.chk_legendgroup.isChecked(), whole=whole)
            return logs.to_scene(cmds, pscale)

        def table(desc_col, prof_col, merge, strat_col):
            return logs.layers_table(self._log_view(bhs, desc_col, prof_col, merge, strat_col))

        names = ", ".join(b.name for b in bhs)
        title = tr("Borehole profiles: " if kind == "profiles" else "Sedimentary record: ") + names
        col = self.litho_col
        strat = (self._default_strat_col() or NO_STRAT) \
            if kind == "profiles" and self.chk_logstrat.isChecked() else NO_STRAT
        v = LogViewer(build(col, col, False, strat), self, title, kind, self.ly_header,
                      {"prof": col, "desc": col, "merge": False, "strat": strat}, build, table)
        self._track_viewer(v)
        v.show()

    def _create_logs(self, kind):
        bhs = self._log_boreholes()
        if not bhs:
            return
        for grp in ([[b] for b in bhs] if self.chk_recsep.isChecked() else [bhs]):
            self._open_log(kind, grp)

    def create_profiles(self):
        self._create_logs("profiles")

    def create_records(self):
        self._create_logs("records")

    # ---- 2D
    def _has_point_layer(self):
        """A layer with the boreholes (the plugin's one, or 'Boreholes') or any other point layer in the project."""
        if self._bh_layers():
            return True
        return any(hasattr(lyr, "geometryType") and lyr.geometryType() == Qgis.GeometryType.Point
                   for lyr in QgsProject.instance().mapLayers().values())

    def _map_ready(self):
        """The section line is drawn among the boreholes on the map.  Without any layer with points (the data are
        not loaded, or the boreholes were not added to the map) the user gets a message and the drawing does not
        start (0.30.9).  The project keeps the coordinate system QGIS gives it."""
        if self._has_point_layer():
            return True
        if self.boreholes:
            ask = QMessageBox.question(self, tr("Section line"),
                                       tr("There is no layer with points (boreholes) in the QGIS project. "
                                          "Add the boreholes to the map now?"))
            if ask == QMessageBox.StandardButton.Yes:
                self.add_points()
                return self._has_point_layer()
            return False
        QMessageBox.warning(self, tr("Section line"),
                            tr("There is no layer with points (boreholes) in the QGIS project. Load the data "
                               "and add the boreholes to the map first (the Data tab)."))
        return False

    def draw_line(self):
        if not self._map_ready():
            return
        self.hide()
        self.canvas.setMapTool(self.tool)
        self.iface.messageBar().pushMessage(
            "Section line", "Left-click = vertex, right-click = finish, Esc = cancel",
            level=Qgis.MessageLevel.Info, duration=8)

    def clear_line(self):
        """Remove the current section line (from the map and from memory)."""
        self.section_pts = None
        self._drop_line_rb()
        self.tool.points = []
        self.tool.rb.reset(Qgis.GeometryType.Line)
        self.lbl_line.setText("No section line defined.")

    def _drop_corridor(self):
        for rb in getattr(self, "corr_rbs", []):
            with contextlib.suppress(RuntimeError):
                rb.reset(Qgis.GeometryType.Polygon)
                sc = self.canvas.scene()
                if sc is not None and rb.scene() is sc:
                    sc.removeItem(rb)
        self.corr_rbs = []

    def _draw_corridor(self, *_):
        """The corridor (buffer of the section line) and the boreholes of the section on the map canvas."""
        self._drop_corridor()
        if not (self.section_pts and self.boreholes and self.chk_corridor.isChecked()):
            return
        try:
            pts = list(self.section_pts)
            line = QgsGeometry.fromPolylineXY(pts)
            off = self.sp_off.value()
            cls = core.classify_corridor(pts, self.boreholes, off, self.sp_gap.value(),
                                         self.sp_dash.value() or self._marker_radius())
            layers = []
            if off > 0:
                layers.append((line.buffer(off, 8), QColor(220, 0, 0, 30), QColor(220, 0, 0, 140)))
            r = self._marker_radius() * 1.8
            for key, fill in (("used", QColor(43, 160, 60, 200)), ("dashed", QColor(240, 140, 0, 200)),
                              ("dropped", QColor(130, 130, 130, 200))):
                geoms = [QgsGeometry.fromPointXY(QgsPointXY(b.x, b.y)).buffer(r, 12) for b in cls[key]]
                if geoms:
                    layers.append((QgsGeometry.collectGeometry(geoms), fill, QColor(0, 0, 0, 160)))
            for geom, fill, stroke in layers:
                rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Polygon)
                rb.setFillColor(fill)
                rb.setStrokeColor(stroke)
                rb.setWidth(1)
                rb.setToGeometry(geom, core.work_crs())
                self.corr_rbs.append(rb)
        except Exception as e:                        # a preview must never break the dialog
            self._drop_corridor()
            core.log_warning(f"Corridor preview: {type(e).__name__}: {e}")

    def _drop_line_rb(self):
        """Reset the section-line rubber band and remove it from the canvas scene."""
        self._drop_corridor()
        if self.line_rb:
            self.line_rb.reset(Qgis.GeometryType.Line)
            sc = self.canvas.scene()
            if sc is not None and self.line_rb.scene() is sc:
                sc.removeItem(self.line_rb)      # a QgsRubberBand is a graphics item, not a QObject
            self.line_rb = None

    def _line_cancel(self):
        self.canvas.unsetMapTool(self.tool)
        self._to_front()

    def _to_front(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def _line_done(self, pts):
        self.canvas.unsetMapTool(self.tool)
        src = self.canvas.mapSettings().destinationCrs()
        self._set_line(pts, src)
        self._to_front()

    def use_selected(self):
        lyr = self.iface.activeLayer()
        if lyr is None or not hasattr(lyr, "selectedFeatureCount") or not lyr.selectedFeatureCount():
            QMessageBox.warning(self, "Selection", "Select a line feature in the active layer.")
            return
        feat = next(iter(lyr.getSelectedFeatures()), None)       # only the first one, not thousands in memory
        g = feat.geometry() if feat is not None else None
        if g is None or g.isNull() or g.isEmpty():
            QMessageBox.warning(self, "Selection", "The selected feature has an empty geometry.")
            return
        if g.type() != Qgis.GeometryType.Line:
            QMessageBox.warning(self, "Selection", "Selected feature is not a line.")
            return
        g = QgsGeometry(g)                      # arcs (CircularString, CompoundCurve) -> segments
        if g.constGet() is not None and g.constGet().hasCurvedSegments():
            g = g.convertToStraightSegment()    # returns a NEW geometry
        parts = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
        pts = next((p for p in parts if len(p) >= 2), [])      # first usable part
        if len(pts) < 2:
            QMessageBox.warning(self, "Selection", "The selected line needs at least two vertices.")
            return
        self._set_line(pts, lyr.crs())
        n_sel = len(lyr.selectedFeatures())
        if n_sel > 1 and self.section_pts:
            self.lbl_line.setText(self.lbl_line.text() + f"  (the first of {n_sel} selected features)")

    def _set_line(self, pts, src_crs):
        dst = core.work_crs()                  # the coordinate system of the boreholes
        xf = QgsCoordinateTransform(src_crs, dst, QgsProject.instance().transformContext())
        if not src_crs.isValid() or not xf.isValid():       # invalid CRS would pass unchanged
            QMessageBox.warning(self, "Section line",
                                "The layer (or the project) has no valid coordinate system, so "
                                "the section line cannot be transformed to the coordinate system "
                                f"of the boreholes ({core.work_crs_authid()}). Assign a CRS "
                                "to the layer first.")
            return
        try:
            new_pts = [xf.transform(QgsPointXY(p)) for p in pts]
        except (QgsCsException, ValueError) as e:
            QMessageBox.warning(self, "Section line",
                                "The section line could not be transformed to "
                                f"{core.work_crs_authid()} "
                                f"(layer or project without a valid CRS?):\n{e}")
            return
        if not all(math.isfinite(p.x()) and math.isfinite(p.y()) for p in new_pts):
            QMessageBox.warning(self, "Section line",
                                "The section line lies outside the valid area of "
                                f"{core.work_crs_authid()}.")
            return
        length = QgsGeometry.fromPolylineXY(new_pts).length() if len(new_pts) >= 2 else 0.0
        if not math.isfinite(length) or length < 1e-6:
            QMessageBox.warning(self, "Section line",
                                "The section line has zero length - click two different points.")
            return
        self.section_pts = new_pts
        self.lbl_line.setText(f"Section line: {len(pts)} vertices, length {length:.1f} m")
        self._drop_line_rb()
        self.line_rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Line)
        self.line_rb.setColor(QColor(220, 0, 0))
        self.line_rb.setWidth(2)
        self.line_rb.setToGeometry(QgsGeometry.fromPolylineXY(list(pts)), src_crs)
        self._draw_corridor()

    def _marker_radius(self):
        """Radius (m) of the circular borehole marker on the map, measured in the working CRS
        of the boreholes (metres of UTM / S-JTSK): the pixel size of the canvas is in the units
        of the project CRS (degrees for EPSG:4326, stretched metres for Web Mercator), so two
        points one marker radius apart are transformed into the working CRS and measured there."""
        size_mm = 2.0
        try:
            for lyr in self._bh_layers():
                rend = lyr.renderer() if hasattr(lyr, "renderer") else None
                sym = rend.symbol() if rend is not None and hasattr(rend, "symbol") else None
                if sym is not None and sym.size() > 0:
                    size_mm = sym.size()
                    break
            ms = self.canvas.mapSettings()
            r_px = size_mm / 2.0 * ms.outputDpi() / 25.4
            r_map = r_px * self.canvas.mapUnitsPerPixel()          # in the units of the canvas CRS
            c = self.canvas.center()
            canvas_crs = ms.destinationCrs()
            xf = QgsCoordinateTransform(canvas_crs, core.work_crs(),
                                        QgsProject.instance().transformContext())
            if not xf.isValid():                 # no valid CRS yet: no transformation, no log noise
                return core.OFF_LINE_TOL
            p1 = xf.transform(QgsPointXY(c.x(), c.y()))
            dx = -r_map if c.x() > 0 else r_map      # towards the middle of the axis: no step beyond +-180
            p2 = xf.transform(QgsPointXY(c.x() + dx, c.y()))
            r = math.hypot(p2.x() - p1.x(), p2.y() - p1.y())
            if not math.isfinite(r) or r <= 0:
                raise ValueError("marker radius is not finite")
        except Exception as e:
            core.log_warning(f"Marker size not available: {type(e).__name__}: {e}")
            return core.OFF_LINE_TOL
        return max(r, 0.1)

    def create_section(self):
        if not self._need_data():
            return
        if not self.section_pts:
            QMessageBox.warning(self, "No line", "Define the section line first.")
            return
        try:
            src = self._grouped(self.boreholes)
            if self.chk_seqcorr.isChecked():                       # 0.31.4: the user's sequence orders the units
                src, used_seq = strat_sequence.order_ages(src, self.strat_order, len(core.STRAT_LABELS))
                if used_seq:
                    self._msg("The stratigraphic sequence was used as the age of the units in the correlation.")
            proj = core.project_boreholes(self.section_pts, src, self.sp_off.value(), self.sp_gap.value())
            core.apply_cross_dip(proj, self.cb_xdip.currentData(), self.sp_xdip.value())
        except Exception as e:
            QMessageBox.warning(self, "2D section", f"{type(e).__name__}: {e}")
            return
        if not proj:
            QMessageBox.warning(self, "No boreholes",
                                "No borehole within the given distance of the line.")
            return
        _colors, opts, bedrock, strat = self._section_options()
        line = list(self.section_pts)
        tol = self.sp_dash.value() or self._marker_radius()
        terr = self._terrain_for(proj, line)             # 0.32.0: the DEM along the line (None = straight ground)
        kinks = (model3d.section_breaks([(p.x(), p.y()) for p in line]) if len(line) > 2 else None) or None   # 0.32.1

        poly_cache = {}                                  # correlation polygons of the edit steps
        style = self._section_style()                    # kept by the section: its window may change it

        def build(faults, edits=None, proj=proj, opts=opts, bedrock=bedrock, strat=strat,
                  line=line, tol=tol, poly_cache=poly_cache, style=style, terr=terr, kinks=kinks):
            core.take_geometry_issues()                  # forget the problems of older builds
            self._apply_style(style)
            opts = (style["vexag"],) + tuple(opts[1:])
            # colours and patterns of the Lithology tab are read again at every (re)generation
            sc = core.build_section_scene(proj, self.current_colors(), *opts, faults, bedrock, True,
                                          self.current_patterns(), off_tol=tol,
                                          edits=edits, poly_cache=poly_cache, terrain=terr, breaks=kinks)
            sc.geo["line"] = line
            self._report_geometry_issues()
            return sc

        try:
            # the correlation can take seconds in a long section: a progress window with Cancel (it shows
            # only when the work lasts longer than a moment)
            with _LongTask(self, "2D section", "Building the section"):
                v = SectionViewer(build(None, _edits.SectionEdits() if len(proj) > 1 else None),
                                  self, proj, build, strat, style=style, section_name="Section")
                entry = sectionset.Entry(tr("Section"), sectionset.FROM_MAP, [(p.x(), p.y()) for p in line],
                                         build, self.sp_off.value(), len(kinks or ()), None, len(proj),
                                         len(proj) > 1, strat)
        except core.Cancelled:
            self.iface.messageBar().pushMessage("2D section", "The creation of the section was cancelled.",
                                                level=Qgis.MessageLevel.Info, duration=5)
            return
        except Exception as e:
            QMessageBox.warning(self, "2D section", f"{type(e).__name__}: {e}")
            return
        self._track_viewer(v)
        self._register_section(entry, v)
        v.show()

    def _terrain_for(self, proj, line):
        """terrain.Terrain = the DEM of the Common settings sampled along the section line, when the check box
        'Ground surface from the DEM' of the 2D section tab is on; None = the ground is the straight line between
        the collars (no DEM chosen, no value of the DEM along the line, or the box is off)."""
        if not self.chk_dem2d.isChecked():
            return None
        bar = self.iface.messageBar()
        self._refresh_dem()                                  # 0.32.5: a raster added meanwhile is offered
        dem = self._dem_func()
        if dem is None:
            if not self.cb_dem.currentData():
                # not an error: without a DEM the ground simply follows the collars (information only)
                bar.pushMessage("2D section",
                                tr("No DEM is chosen (3D model tab, Common settings) - the ground surface of the "
                                   "section was made from the elevations of the borehole collars."),
                                level=Qgis.MessageLevel.Info, duration=6)
            return None
        d0, d1, _zmax, _zmin = core._section_bounds(proj)
        with _busy():
            terr = terrain.make_terrain([(p.x(), p.y()) for p in line], [(p.d_top, p.z_at(0.0)) for p in proj],
                                        dem, d0, d1)
        if terr is None:
            bar.pushMessage("2D section", tr("The DEM has no value along the section line - the ground surface of "
                                             "the section was made from the elevations of the borehole "
                                             "collars."), level=Qgis.MessageLevel.Warning, duration=10)
        elif terr.coverage < 0.5:
            bar.pushMessage("2D section", tr(f"The DEM covers only {terr.coverage * 100:.0f} % of the section line; "
                                             "the rest is interpolated."), level=Qgis.MessageLevel.Warning,
                            duration=10)
        return terr

    def _report_geometry_issues(self):
        """Tell the user that a geometric correction failed (core.geometry_issue)."""
        issues = core.take_geometry_issues()
        if not issues:
            return
        text = "; ".join(m + (f" (x{n})" if n > 1 else "") for m, n in issues)
        self.iface.messageBar().pushMessage(
            tr("Geometry"), text + tr(". Details are in the QGIS log (Borehole Geology)."),
            level=Qgis.MessageLevel.Warning, duration=20)

    # ---- 2D section cut out of the 3D model in the 3D viewer (0.29.0)
    SECTION_LAYER_NAME = "Sections from 3D viewer"

    def load_section_from_viewer(self):
        """The fallback of the bridge: the file *.sections3d.json (the list) or *.section3d.json (one section) that
        the 3D viewer offers for download."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Load section from 3D viewer", "",
            "Sections of the 3D viewer (*.section3d.json *.sections3d.json);;JSON (*.json)")
        if not path:
            return
        try:
            batch = viewer3d.load_sections_file(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Section from 3D viewer", f"{type(e).__name__}: {e}")
            return
        self._on_sections_request(batch)

    def _on_preview_request(self, req, holder):
        """Slot of the bridge (main thread): cut the model and give the polygons back to the viewer, which shows
        them in its card '2D sections' without opening a window in QGIS."""
        try:
            if _LongTask.active:                # the event loop of a long calculation must not start another one
                raise ValueError("The plugin is busy with a calculation - try again in a moment.")
            models = dict(self.scene3d)
            if not models or not self.boreholes:
                raise ValueError("There is no 3D model of the plugin's viewer in this session.")
            for g in req["source"] or []:
                if g not in models:
                    raise ValueError(f'The model "{g}" is not available in this session.')
            cut = model3d.section_cut(models, req, progress=False)
            cut["polys"] = model3d.smooth_polys(cut["polys"])
            bhs = list(self.scene3d_bhs.values()) or self.boreholes
            if cut.get("plane"):              # inclined plane: boreholes are marks
                marks = model3d.borehole_plane_hits(bhs, cut["plane"], req["buffer"])
                holder["result"] = viewer3d.preview_payload(cut, [], marks)
            else:
                proj = core.project_boreholes([QgsPointXY(x, y) for x, y in req["line"]], bhs, req["buffer"],
                                              self.sp_gap.value())
                rows = [{"name": p.bh.name, "d": p.dist,
                         "layers": [(p.bh.z_at(L.top), p.bh.z_at(L.bottom), L.litho)
                                    for L in core.clean_layers(p.bh.layers)]} for p in proj]
                holder["result"] = viewer3d.preview_payload(cut, rows)
        except Exception as e:                  # the viewer shows the text; the slot must not raise
            holder["result"] = {"error": f"{type(e).__name__}: {e}"}
        finally:
            holder["event"].set()

    def _on_section_request(self, req):
        """Slot of the bridge: the 3D viewer sent a (checked) definition of one section."""
        self._on_sections_request({"output": "windows", "ties": False, "sections": [req]})

    def _on_sections_request(self, batch):
        """Slot of the bridge / the file: a checked batch of sections (0.29.1)."""
        try:
            if _LongTask.active:
                raise ValueError("The plugin is busy with a calculation - send the sections again in a moment.")
            self.create_sections_from_3d(batch)
        except Exception as e:                 # a slot must not raise: the user sees what failed
            core.log_warning(f"Section from the 3D viewer failed: {type(e).__name__}: {e}")
            QMessageBox.warning(self, "Section from 3D viewer", f"{type(e).__name__}: {e}")

    def create_section_from_3d(self, req):
        """One section of the 3D viewer (kept for the callers of 0.29.0)."""
        self.create_sections_from_3d({"output": "windows", "ties": False, "sections": [req]})

    MAX_SECTION_WINDOWS = 8                    # more windows than this are asked for

    def _cut_section_3d(self, req, models, ties, index=None):
        """Cut the 3D model(s) with the plane of the line `req` (viewer3d.validate_section_request) and prepare
        everything the window / the export needs: {"req", "proj", "ext", "cut", "build", "strat"}.  `ties` = the
        crossings with the other sections of the batch.  Raises on an error."""
        line = req["line"]
        pts = [QgsPointXY(x, y) for x, y in line]
        bhs = list(self.scene3d_bhs.values()) or self.boreholes
        colors = dict(self.current_colors())
        for lit, hx in req["colors"].items():                # the colours of the 3D viewer
            colors[lit] = QColor(hx)
        cut = model3d.section_cut(models, req, index=index)
        cut["polys"] = model3d.smooth_polys(cut["polys"])
        plane = cut.get("plane")                 # 0.32.1: an inclined plane (a straight line, no faults, no columns)
        marks = []
        if plane:
            faults, proj = [], []
            marks = model3d.borehole_plane_hits(bhs, plane, req["buffer"])
        else:
            faults = model3d.fault_section_lines(req["faults"], line) if req["include_faults"] else []
            proj = core.project_boreholes(pts, bhs, req["buffer"], self.sp_gap.value())
            core.apply_cross_dip(proj, self.cb_xdip.currentData(), self.sp_xdip.value())
        ext = core.section_ext(cut["polys"], faults, proj, cut["length"], req["name"], ties,
                               breaks=cut.get("breaks"), plane=plane, marks=marks)
        if cut["open"]:
            core.log_warning(f"Section {req['name']}: {cut['open']} cut outline(s) of the 3D model were not "
                             "closed (an open mesh) and were closed by a straight line")
        _c, opts, bedrock, strat = self._section_options()
        style = self._section_style()
        if req["vertical_scale"] and req["vertical_scale"] >= 0.5:      # the vertical scale of the viewer
            style["vexag"] = req["vertical_scale"]
        elif plane:                                                     # the true shape of the inclined plane
            style["vexag"] = round(1.0 / math.sin(math.radians(plane["dip"])), 2)
        tol = self.sp_dash.value() or self._marker_radius()
        poly_cache = {}

        def build(faults_, edits=None, proj=proj, opts=opts, bedrock=bedrock, line=line, tol=tol,
                  poly_cache=poly_cache, ext=ext, colors=colors, style=style):
            core.take_geometry_issues()
            self._apply_style(style)
            opts = (style["vexag"],) + tuple(opts[1:])
            cols = dict(self.current_colors())
            cols.update(colors)
            # faults_: the faults between boreholes of the panel (used when the polygons are correlated from the
            # boreholes, ext["correlate"]); the fault lines of the 3D viewer are ext["faults"]
            sc = core.build_section_scene(proj, cols, *opts, faults_, bedrock, True, self.current_patterns(),
                                          off_tol=tol, edits=edits, poly_cache=poly_cache, ext=ext)
            sc.geo["line"] = [QgsPointXY(x, y) for x, y in line]
            self._report_geometry_issues()
            return sc
        return {"req": req, "proj": proj, "ext": ext, "cut": cut, "build": build, "strat": strat, "style": style}

    def create_sections_from_3d(self, batch):
        """Cut the 3D model(s) of this session with the vertical planes of the sections of `batch` (the checked
        batch, viewer3d.validate_sections_request) and open each in a window of the 2D section, or (output "files")
        export each to PNG / SVG / PDF files in a folder.  With `ties` the crossings of the sections are marked
        in every section (tie-lines with the name of the crossing section)."""
        title = "Section from 3D viewer"
        if not self._need_data():
            return
        models = dict(self.scene3d)
        if not models:
            QMessageBox.warning(self, title, "There is no 3D model of the plugin's viewer in this session. Create "
                                "the model first (tab 3D model, viewer: web browser).")
            return
        sections = batch["sections"]
        for req in sections:
            missing = [g for g in (req["source"] or []) if g not in models]
            if missing:
                QMessageBox.warning(self, title, f"The model \"{missing[0]}\" is not available in this session "
                                    f"(available: {', '.join(models)}). Create it first.")
                return
        to_files = batch["output"] == "files"
        export = None
        if to_files:
            export = self._ask_batch_export(len(sections))
            if export is None:
                return
        elif len(sections) > self.MAX_SECTION_WINDOWS and QMessageBox.question(
                self, title, f"{len(sections)} section windows will be opened. Continue?"
        ) != QMessageBox.StandardButton.Yes:
            return
        used = {g for g in models if any(not (r["source"] or []) or g in r["source"] for r in sections)}
        checked = self._geometry_gate({g: models[g] for g in used}, "the cutting")
        if checked is None:
            return
        models.update(checked)
        crossings = None
        vertical = [i for i, s in enumerate(sections) if not s.get("plane")]     # an inclined plane has no tie-lines
        if batch["ties"] and len(vertical) > 1:
            found = model3d.section_crossings([sections[i]["line"] for i in vertical])
            crossings = [[] for _ in sections]
            for k, i in enumerate(vertical):
                crossings[i] = [dict(c, other=vertical[c["other"]]) for c in found[k]]
        jobs, failures, cancelled = [], [], False
        index = model3d.SolidIndex(models) if len(sections) > 1 else None       # vertices prepared once (0.29.3)
        core.take_geometry_issues()
        with _LongTask(self, "2D section from the 3D model", "Cutting the 3D model"):
            try:
                for i, req in enumerate(sections):
                    core.progress(i, len(sections), f"Cutting section {i + 1} of {len(sections)}: {req['name']}")
                    ties = ([{"d": c["d"], "name": sections[c["other"]]["name"], "d_other": c["d_other"]}
                             for c in crossings[i]] if crossings else [])
                    try:
                        jobs.append(self._cut_section_3d(req, models, ties, index))
                    except core.Cancelled:
                        raise
                    except Exception as e:
                        failures.append((req["name"], e))
            except core.Cancelled:
                cancelled = True
        if cancelled:
            self.iface.messageBar().pushMessage(title, "The creation of the section was cancelled.",
                                                level=Qgis.MessageLevel.Info, duration=5)
            return
        if failures and not jobs:
            name, e = failures[0]
            QMessageBox.warning(self, title, f"{name}: {type(e).__name__}: {e}")
            return
        empty = [j["req"]["name"] for j in jobs if not j["cut"]["polys"]]
        if empty and len(sections) == 1:
            self.iface.messageBar().pushMessage(
                title, "The section plane does not cut the chosen 3D model - only the boreholes are drawn.",
                level=Qgis.MessageLevel.Warning, duration=10)
        done, files = 0, 0
        try:
            with _LongTask(self, "2D section from the 3D model", "Building the section"):
                for i, job in enumerate(jobs):
                    req = job["req"]
                    core.progress(i, len(jobs), f"Building section {i + 1} of {len(jobs)}: {req['name']}")
                    entry = sectionset.Entry(
                        req["name"], sectionset.FROM_3D, req["line"], job["build"], req["buffer"],
                        len(job["cut"].get("breaks") or ()), job["cut"].get("plane"),
                        len(job["ext"]["marks"] if job["cut"].get("plane") else job["proj"]), True, job["strat"])
                    if to_files:
                        self._register_section(entry)
                        files += self._export_entry(entry, export, failures)
                    else:
                        v = SectionViewer(job["build"](None, _edits.SectionEdits()), self, job["proj"], job["build"],
                                          job["strat"], title=f"{req['name']} - section from the 3D model",
                                          from_3d=True, ties=bool(job["ext"]["ties"]), style=job["style"],
                                          ext=job["ext"], section_name=req["name"])
                        self._track_viewer(v)
                        self._register_section(entry, v)
                        v.show()
                        job["viewer"] = v
                    if req["add_line_to_map"]:
                        self._add_section_line_layer(req["name"], req["line"])
                    done += 1
        except core.Cancelled:
            self.iface.messageBar().pushMessage(title, "The creation of the section was cancelled.",
                                                level=Qgis.MessageLevel.Info, duration=5)
        except Exception as e:
            QMessageBox.warning(self, title, f"{type(e).__name__}: {e}")
            return
        if not to_files and jobs and jobs[-1].get("viewer") is not None:
            jobs[-1]["viewer"].raise_()
            jobs[-1]["viewer"].activateWindow()
        if len(sections) == 1 and jobs and not to_files:
            j = jobs[0]
            self.iface.messageBar().pushMessage(
                title, f"{j['req']['name']}: {len(j['proj'])} boreholes in the corridor of {j['req']['buffer']:g} m, "
                       f"{len(j['ext']['polys'])} polygons, {len(j['ext']['faults'])} fault lines.",
                level=Qgis.MessageLevel.Success, duration=8)
        else:
            what = (f"{files} files in {export['folder']}" if to_files else f"{done} section windows")
            self.iface.messageBar().pushMessage(
                title, f"{done} of {len(sections)} sections done: {what}.",
                level=Qgis.MessageLevel.Success if done == len(sections) and not failures
                else Qgis.MessageLevel.Warning, duration=10)
        if failures:
            self._show_section_failures(title, failures)

    def _ask_batch_export(self, count):
        """Ask where and in which formats the sections are exported; None = cancelled."""
        project = QgsProject.instance().baseName()
        dlg = BatchExportDialog(self, count, project or tr("Section"))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return dlg.result_options()

    def _register_section(self, entry, viewer=None):
        """Put a section into the overview; what is changed in its window is taken over when it is closed."""
        entry = self.section_set.add(entry)
        if viewer is not None:
            entry.viewer = viewer

            def _closed(_r=0, e=entry, v=viewer):
                if e.viewer is v:
                    self._take_from_viewer(e)
                    e.viewer = None
                    self.set_panel.refresh()
            viewer.finished.connect(_closed)
        self.set_panel.refresh()

    @staticmethod
    def _take_from_viewer(entry):
        """The state of the open window of a section: faults, edits, shown groups and a changed name."""
        v = entry.viewer
        if v is None:
            return
        entry.faults = v.applied_faults
        if v.editor is not None:
            entry.edits = v.editor.state
        if v.chk_v_strat is not None:
            entry.visible = v.visible_groups()
        if v.style_panel is not None:
            name = v.style_panel.ed_name.text().strip()
            if name and name != v.section_name:
                entry.name = name

    def _export_entry(self, entry, opts, failures):
        """Draw one section of the overview and write its files; returns the number of files."""
        self._take_from_viewer(entry)
        try:
            edits = entry.edits
            if edits is None and entry.editable:
                edits = _edits.SectionEdits()
            scene = entry.build(entry.faults, edits)
        except core.Cancelled:
            raise
        except Exception as e:                  # one broken section must not stop the others
            failures.append((entry.name, e))
            return 0
        try:
            _show_section_groups(scene, entry.visibility())
            base = sectionset.file_base(opts["prefix"] or tr("Section"), self.section_set.number(entry),
                                        len(self.section_set), entry.name, entry.kind)
            return self._export_scene_files(scene, entry.name, base, opts, failures)
        finally:
            scene.deleteLater()

    def export_section_set(self):
        """All sections of the overview as files of one folder, with one pattern of names."""
        title = "Export the sections"
        if _LongTask.active or not len(self.section_set):
            return
        entries = list(self.section_set.entries)
        opts = self._ask_batch_export(len(entries))
        if opts is None:
            return
        failures, files, done = [], 0, 0
        core.take_geometry_issues()
        try:
            with _LongTask(self, title, "Building the section"):
                for i, entry in enumerate(entries):
                    core.progress(i, len(entries), f"Building section {i + 1} of {len(entries)}: {entry.name}")
                    n = self._export_entry(entry, opts, failures)
                    files += n
                    done += bool(n)
        except core.Cancelled:
            self.iface.messageBar().pushMessage(title, "The export was cancelled.",
                                                level=Qgis.MessageLevel.Info, duration=5)
        self.set_panel.refresh()
        self.iface.messageBar().pushMessage(
            title, f"{done} of {len(entries)} sections done: {files} files in {opts['folder']}.",
            level=Qgis.MessageLevel.Success if done == len(entries) and not failures
            else Qgis.MessageLevel.Warning, duration=10)
        if failures:
            self._show_section_failures(title, failures)

    def _show_section_failures(self, title, failures):
        QMessageBox.warning(self, title, tr("These sections could not be made:") + "\n" + "\n".join(
            f"{n}: {type(e).__name__}: {e}" if isinstance(e, Exception) else f"{n}: {e}"
            for n, e in failures[:15]))

    def _export_scene_files(self, scene, name, base, opts, failures):
        """Write the scene of one section as PNG / SVG / PDF files of one name (never over an existing file);
        returns the number of files written, problems are added to `failures`."""
        n = 0
        base = sectionset.free_base(opts["folder"], base, opts["formats"])
        for ext_, writer in (("png", lambda p: write_scene_png(scene, p, opts["scale"])),
                             ("svg", lambda p: write_scene_svg(scene, p)),
                             ("pdf", lambda p: write_scene_pdf(scene, p))):
            if ext_ not in opts["formats"]:
                continue
            err = writer(os.path.join(opts["folder"], f"{base}.{ext_}"))
            if err:
                failures.append((f"{name} ({ext_.upper()})", err))
            else:
                n += 1
        return n

    def _add_section_line_layer(self, name, line):
        """Add / update the section line in a temporary (memory) line layer of the project, so that the section
        is also located on the 2D map; a section of the same name replaces its earlier line."""
        project = QgsProject.instance()
        lyr = project.mapLayer(self._section_layer_id) if getattr(self, "_section_layer_id", None) else None
        if lyr is None:
            lyr = QgsVectorLayer("LineString?field=name:string(80)&field=length:double",
                                 self.SECTION_LAYER_NAME, "memory")
            lyr.setCrs(core.work_crs())
            if not lyr.isValid():
                core.log_warning("The layer of the sections from the 3D viewer could not be created")
                return
            project.addMapLayer(lyr)
            self._section_layer_id = lyr.id()
            with contextlib.suppress(AttributeError, RuntimeError):          # a red line, as the section line
                sym = lyr.renderer().symbol()
                sym.setColor(QColor(220, 0, 0))
                sym.setWidth(0.8)
        prov = lyr.dataProvider()
        old = [f.id() for f in lyr.getFeatures() if f["name"] == name]
        if old:
            prov.deleteFeatures(old)
        feat = QgsFeature(lyr.fields())
        geom = QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in line])
        feat.setGeometry(geom)
        feat.setAttributes([name, round(geom.length(), 2)])
        if not prov.addFeatures([feat])[0]:
            core.log_warning("The section line could not be added to the layer of the 3D sections")
        lyr.updateExtents()
        lyr.triggerRepaint()

    def _track_viewer(self, v):
        """Keep a reference while the window is open; forget it when it is closed."""
        self.viewers.append(v)
        # closed = deleted (with its scene and pattern bitmaps), not hidden and kept as a child
        v.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        def _drop_scene(_r=0, v=v):
            # the CURRENT scene of the window: Regenerate replaces (and deletes) the first one
            sc = getattr(v, "scene", None)
            if sc is not None and hasattr(sc, "deleteLater"):
                with contextlib.suppress(RuntimeError):      # already deleted
                    sc.deleteLater()

        v.finished.connect(_drop_scene)
        v.finished.connect(lambda _r=0, v=v: self.viewers.remove(v) if v in self.viewers else None)

    def _section_style(self):
        """The look of a section as set in the dialog (a dict a section keeps and may change in its window)."""
        hs, vs = self.sp_hscale.value(), self.sp_vscale.value()
        return {"label_level": self.cb_labellevel.currentData(), "alpha": self.sp_alpha.value() / 100.0,
                "hscale": hs, "vexag": (hs / vs) if hs and vs else self.sp_vex.value(),
                "unit_labels": False, "legend_present": self.chk_legendpres.isChecked(),
                "declutter": self.chk_declutter.isChecked()}

    @staticmethod
    def _apply_style(style):
        core.set_section_style(style["label_level"], style["alpha"], style["hscale"], style["unit_labels"],
                               style["legend_present"], style["declutter"])

    def _section_options(self):
        self._apply_style(self._section_style())
        colors = self.current_colors()
        # 0.31.5: with the Bedrock slope switched on, the cover / bedrock boundary is found from the sequence
        cover = strat_sequence.cover_units(self.boreholes, self.strat_info) if self.sp_bed.value() > 0 else set()
        core.SECTION_STYLE["cover_units"] = cover or None
        opts = (self.sp_vex.value(), self.chk_corr.isChecked(), self.chk_lab.isChecked(),
                self.sp_curv.value(), self.sp_round.value(), self.chk_merge.isChecked(),
                self.chk_dip.isChecked(), self.chk_trans.isChecked())
        return colors, opts, self.sp_bed.value(), self.chk_strat.isChecked()

    # ---- 3D
    def _bh_subset(self):
        bhs = self.boreholes
        if self.chk_sel.isChecked():
            names = set()
            for lyr in self._bh_layers():
                names |= set(self._selected_names(lyr))
            sub = [b for b in bhs if b.name in names]
            if len(sub) >= 2:
                return sub
            QMessageBox.information(self, "Selection",
                                    "Fewer than two boreholes are selected in the 'Boreholes' "
                                    "layer - all boreholes are used.")
        return bhs

    def _pillar_width(self):
        """The black pillars of the fence model: left out where coloured columns take their place (QGIS 3D)."""
        coloured = self.cb_out.currentIndex() == 1 and self._column_mode() != columns.NONE
        return 0.0 if coloured else self.sp_colw.value()

    def _add_qgis_columns(self, solids, colors, bhs, wanted):
        """The solids of a model for the QGIS 3D layers with the coloured borehole columns added (the plugin's
        own viewer draws the columns by itself)."""
        mode = self._column_mode()
        if not wanted or mode == columns.NONE or self.cb_out.currentIndex() != 1:
            return solids
        try:
            extra, extra_colors = self._column_bodies(bhs, mode)
        except Exception as e:                       # the model is made without the columns
            core.log_warning(f"Coloured borehole columns: {type(e).__name__}: {e}")
            QMessageBox.warning(self, "3D viewer", str(e))
            return solids
        colors.update(extra_colors)
        return solids + extra

    def _show_3d_result(self, count, n, err, what):
        self.iface.messageBar().pushMessage(
            "3D", f"{what}: {n} objects in {count} layers.",
            level=Qgis.MessageLevel.Success, duration=10)
        if err:
            QMessageBox.warning(
                self, "3D style",
                tr("The layers were created, but the 3D style could not be applied:") + "\n\n" + err +
                "\n\n" + tr("Set it manually: Layer Properties > 3D View > single symbol, "
                            "altitude clamping 'absolute', extrusion 0 (the objects are closed bodies "
                            "made of PolygonZ faces)."))

    def create_grid(self):
        if not self._need_data():
            return
        bhs = self._grouped(self._bh_subset())
        mode = "depth" if self.cb_gmode.currentIndex() == 1 else "elevation"
        smooth = self.cb_gmethod.currentIndex() == 0
        est = model3d.estimate_full_model(bhs, self.sp_cell.value(), smooth,
                                          "rectangle" if self.cb_extent.currentIndex() == 1 else "hull")
        if est is not None:
            self._msg(f"Estimate: mesh {est['nx']} x {est['ny']} ({est['cell']:.1f} m), about "
                      f"{est['columns']} columns and {est['bodies']} bodies.")
            if est["too_large"]:
                QMessageBox.warning(self, "3D full model",
                                    f"The model would be too large (about {est['bodies']} bodies, mesh "
                                    f"{est['nx']} x {est['ny']}). Increase the mesh / cell size.")
                return
            if est["large"] and QMessageBox.question(
                    self, "3D full model",
                    f"The model will have about {est['bodies']} bodies (mesh {est['nx']} x {est['ny']}) and "
                    "may take several minutes. Continue?") != QMessageBox.StandardButton.Yes:
                return
        dem = self._dem_func()                                        # 0.32.0: the DEM of the Common settings
        failure = None
        cancelled = False
        with _LongTask(self, "3D full model", "Preparing the full model"):
            try:
                if self.cb_gmethod.currentIndex() == 0:
                    solids, info = model3d.smooth_model(
                        bhs, self.sp_cell.value(), self.sp_dz.value(), mode, self.sp_k.value(),
                        self.sp_maxd.value(),
                        "rectangle" if self.cb_extent.currentIndex() == 1 else "hull", dem=dem)
                    name, layer_group = "Full model", "3D full model"
                    # 0.31.1: the bodies are listed from the oldest unit (base) to the youngest (ground)
                    solids = strat_sequence.sort_oldest_first(solids, [L for b in bhs for L in b.layers],
                                                              self.strat_order)
                    what = (f"Full model ({info['bodies']} smooth bodies, mesh {info['cell']:.1f} m"
                            + (", DEM" if dem else "") + ")")
                else:
                    prisms, info = model3d.grid_model(bhs, self.sp_cell.value(), self.sp_dz.value(),
                                                      mode, self.sp_k.value(), self.sp_maxd.value(), dem=dem)
                    solids = model3d.prisms_to_solids(prisms)
                    name, layer_group = "Grid blocks", "3D grid model"
                    what = (f"Grid model ({info['cells']} cells of {info['cell']:.1f} m, "
                            f"{info.get('engine', 'pure Python')}" + (", DEM" if dem else "") + ")")
            except core.Cancelled:
                cancelled = True
            except Exception as e:
                failure = e
        if cancelled:
            self._model_cancelled()
            return
        if failure is not None:
            e = failure
            QMessageBox.warning(self, "3D full model", str(e))
            return
        self._model_state = self._new_model_state()
        # one of the two methods replaces the other result in the viewer
        for old in ("Full model", "Grid blocks"):
            if old != name:
                self.scene3d.pop(old, None)
        model_colors = self.current_colors()
        all_solids = self._add_qgis_columns(solids, model_colors, bhs, self._column_mode() != columns.NONE)
        self._finish_model({name: all_solids}, model_colors, layer_group, all_solids, None, bhs, what)

    def _textures(self, lithos):
        """Hatching patterns (the Lithology tab) of the lithologies for the 3D viewer: {litho: (code, PNG, aspect)}."""
        pats = self.current_patterns()
        codes = {lit: pats.get(lit, patterns.default_pattern(lit)) for lit in lithos}
        try:
            tiles = viewer3d_window.pattern_tiles([c for c in codes.values() if c])
        except Exception as e:                       # textures are optional
            core.log_warning(f"3D viewer textures not available: {type(e).__name__}: {e}")
            return {}
        return {lit: (c, *tiles[c]) for lit, c in codes.items() if c in tiles}

    def _finish_model(self, groups, colors, layer_group, solids, volume, bhs, what):
        """Put a new model into the viewer chosen in 'Open the created model in' only
        (0 = plugin's viewer in the web browser, 1 = QGIS 3D layers) and open it."""
        if self.cb_out.currentIndex() == 0:
            stores = (self.scene3d, self.scene3d_colors, self.scene3d_bhs)
            before = utils.snapshot_stores(*stores)
            for name, sol in groups.items():
                if sol:
                    self.scene3d[name] = sol
                else:
                    self.scene3d.pop(name, None)
            self.scene3d_colors.update(colors)
            self.scene3d_bhs.update({b.name: b for b in bhs})
            result = self.open_web_viewer()
            if result == "cancelled":                   # the new model is thrown away, the old ones stay
                utils.restore_stores(stores, before)
                self._model_cancelled()
                return
            self._remember_for_export(groups, colors)
            self._register_lithologies(self._web_lithologies(), colors)
            if result == "ok":
                self.iface.messageBar().pushMessage(
                    "3D", f"{what} - the plugin's 3D viewer was opened.",
                    level=Qgis.MessageLevel.Success, duration=8)
            return
        reg = {}
        try:
            with _LongTask(self, "3D layers", "Creating the QGIS 3D layers"):
                count, n, err = model3d.build_layers(solids, colors, layer_group,
                                                     edges=self.chk_edges.isChecked(),
                                                     registry=reg, volume=volume)
                self._register_models(reg, colors)
        except core.Cancelled:                          # build_layers has removed its layers
            self._model_cancelled()
            return
        self._remember_for_export(groups, colors)
        self._show_3d_result(count, n, err, what)
        self.open_qgis_3d_view()

    def _geometry_gate(self, models, what):
        """Check the geometry of the solids ({group: [(faces, litho)]}) before `what` (an export or the cutting of
        sections) and, when something is wrong, show the report with the choice to go on, to repair the solids and
        go on, or to cancel.  Returns the models to use (repaired copies where the user chose that) or None when
        the user cancelled."""
        if not models or not self.chk_geomcheck.isChecked():
            return models
        key = tuple(sorted((n, id(sol), len(sol)) for n, sol in models.items()))
        rep = self._geom_reports.get(key)
        if rep is None:
            try:
                with _LongTask(self, "Geometry of the 3D solids", "Checking the geometry of the 3D solids"):
                    rep = meshcheck.check_model(
                        models, progress=lambda d, t: core.progress(d, t, "Checking the geometry of the 3D solids"),
                        max_seconds=90)
            except core.Cancelled:
                self._model_cancelled()
                return None
            except Exception as e:                       # the check is a help: its failure must not block the work
                core.log_warning(f"Geometry check failed ({type(e).__name__}: {e}) - skipped")
                return models
            self._geom_reports[key] = rep
        if meshcheck.report_ok(rep):
            return models
        dlg = GeometryReportDialog(self, rep, what)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        if not dlg.repair:
            return models
        only = {(it["group"], it["index"]) for it in rep["items"]} if len(rep["items"]) < meshcheck.MAX_ITEMS else None
        try:
            with _LongTask(self, "Geometry of the 3D solids", "Repairing the 3D solids"):
                fixed, tot = meshcheck.repair_model(
                    models, only=only, progress=lambda d, t: core.progress(d, t, "Repairing the 3D solids"))
        except core.Cancelled:
            self._model_cancelled()
            return None
        for name, sol in fixed.items():                  # the repaired solids replace the old ones in this session
            for store in (self.scene3d, self.export_models):
                if name in store and store[name] is models.get(name):
                    store[name] = sol
        self._geom_reports.clear()
        self.iface.messageBar().pushMessage(
            "3D", tr(f"Repaired {tot['repaired']} solids ({tot['caps']} holes closed, {tot['welded']} vertices "
                     f"welded, {tot['flipped']} faces turned, {tot['dropped']} faces removed); "
                     f"{tot['open_left']} open edges are left."),
            level=Qgis.MessageLevel.Info if not tot["open_left"] else Qgis.MessageLevel.Warning, duration=12)
        return fixed

    def _remember_for_export(self, groups, colors):
        """Keep the finished model for 'Export the models' (the lists are shared, not copied)."""
        for name, sol in groups.items():
            if sol:
                self.export_models[name] = sol
            else:
                self.export_models.pop(name, None)
        self.export_colors.update(colors)

    def export_models_to_file(self):
        """OBJ (+ MTL) or DXF of all the models made in this session, with a progress window."""
        if not self.export_models:
            QMessageBox.information(self, "Export the 3D models",
                                    "There is no 3D model yet - create one (A or B) first.")
            return
        path, chosen = QFileDialog.getSaveFileName(
            self, "Export the 3D models", "", "Wavefront OBJ (*.obj);;AutoCAD DXF (*.dxf)")
        if not path:
            return
        low = path.lower()
        as_dxf = low.endswith(".dxf") or (not low.endswith(".obj") and "dxf" in chosen.lower())
        if not low.endswith((".obj", ".dxf")):
            path += ".dxf" if as_dxf else ".obj"
            if not _replace_ok(self, path):
                return
        checked = self._geometry_gate(dict(self.export_models), "the export")
        if checked is None:
            return
        models = list(checked.items())
        center = self.chk_export_center.isChecked()

        def report_progress(done, total):
            core.progress(done, total, "Exporting the 3D models")
        try:
            with _LongTask(self, "Export the 3D models", "Exporting the 3D models"):
                if as_dxf:
                    ntri, nobj = export3d.write_dxf(path, models, self.export_colors, center,
                                                    core.work_crs_authid(), report_progress)
                else:
                    ntri, nobj = export3d.write_obj(path, models, self.export_colors, center,
                                                    core.work_crs_authid(), report_progress)
        except core.Cancelled:
            self._model_cancelled()
            return
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Export the 3D models", f"The export failed: {e}")
            return
        msg = tr("Exported {0} triangles of {1} lithology bodies to {2}").format(f"{ntri:,}", nobj, path)
        if not as_dxf:
            msg += tr(" (+ the .mtl file with the colours)")
        self.iface.messageBar().pushMessage("3D", msg + ".", level=Qgis.MessageLevel.Success, duration=10)

    def _export_box(self):
        box = QGroupBox("Export the models (OBJ / DXF)")
        v = QVBoxLayout(box)
        self.chk_export_center = QCheckBox("Move the model to its centre (CAD / 3D programs with coordinates like 1e6)")
        self.chk_export_center.setToolTip("The coordinates are those of the working CRS; the file says how much "
                                          "the model was moved. Z is up, units are metres.")
        v.addWidget(self.chk_export_center)
        btn = QPushButton("Export all models of this session to OBJ / DXF...")
        btn.setToolTip("OBJ: triangles + a .mtl file with the colours of the lithologies (Blender, MeshLab, ...).\n"
                       "DXF: 3DFACE entities, one layer per lithology (AutoCAD, BricsCAD, QCAD, ...).\n"
                       "Works for both viewers: the models are kept when they are made.")
        btn.clicked.connect(self.export_models_to_file)
        v.addWidget(btn)
        return box

    def _model_cancelled(self):
        self.iface.messageBar().pushMessage(
            "3D", "Cancelled - nothing was added and no viewer was opened.",
            level=Qgis.MessageLevel.Info, duration=8)

    def open_viewer(self, _checked=False):
        """Button 'Reopen 3D viewer': the models created in this session for the viewer chosen in
        'Open the created model in' (0 = plugin's viewer in the web browser, 1 = QGIS 3D Map View)."""
        web = self.cb_out.currentIndex() == 0
        has_qgis_layers = any(QgsProject.instance().mapLayer(lid) is not None
                              for ids in self.model_layers.values() for lid in ids)
        if not (self.scene3d if web else has_qgis_layers):
            if has_qgis_layers or self.scene3d:       # a model exists, but for the other viewer
                msg = "Previous model was created for a different viewer; please generate the model again."
            else:
                msg = "Create a fence model or a full model first."
            QMessageBox.information(self, "3D viewer", msg)
            return
        if web:
            if self.open_web_viewer() == "cancelled":      # the plugin's own WebGL viewer
                self._model_cancelled()
        else:
            self.open_qgis_3d_view()                # the native QGIS 3D Map View

    def _zoom_to_model(self):
        """Zoom the main canvas to the 3D layers: a new 3D Map View takes this extent."""
        try:
            canvas = self.iface.mapCanvas()
            dest = canvas.mapSettings().destinationCrs()
            box = QgsRectangle()
            box.setNull()
            for ids in self.model_layers.values():
                for lid in ids:
                    lyr = QgsProject.instance().mapLayer(lid)
                    if lyr is None or lyr.extent().isNull():
                        continue
                    ext = lyr.extent()
                    if lyr.crs() != dest and lyr.crs().isValid() and dest.isValid():
                        ext = QgsCoordinateTransform(lyr.crs(), dest,
                                                     QgsProject.instance().transformContext()
                                                     ).transformBoundingBox(ext)
                    box.combineExtentWith(ext)
            if not box.isNull() and not box.isEmpty():
                box.scale(1.15)
                canvas.setExtent(box)
                canvas.refresh()
        except Exception as e:                       # framing is a convenience only
            core.log_warning(f"3D Map View: zoom to the model failed: {type(e).__name__}: {e}")

    def open_qgis_3d_view(self):
        """Open the native QGIS 3D Map View (Qt3D on OpenGL/Metal; no WebGL, no QtWebEngine)."""
        from qgis.PyQt.QtGui import QAction
        with _busy():
            self._apply_lithology_visibility()
            self._zoom_to_model()
        action = None
        # QgisInterface.actionNew3DMapCanvas() where the build has it, else the action of the
        # main window by its object name (View > New 3D Map View)
        getter = getattr(self.iface, "actionNew3DMapCanvas", None)
        if callable(getter):
            try:
                action = getter()
            except Exception as e:
                core.log_warning(f"3D Map View: iface.actionNew3DMapCanvas failed: "
                                 f"{type(e).__name__}: {e}")
        if action is None:
            action = self.iface.mainWindow().findChild(QAction, "mActionNew3DMapCanvas")
        if action is None or not action.isEnabled():
            self.iface.messageBar().pushMessage(
                "3D", "The 3D layers are in the project, but this QGIS cannot open the 3D Map View "
                "from the plugin (QGIS built without 3D support?). Try View > New 3D Map View.",
                level=Qgis.MessageLevel.Warning, duration=15)
            return
        action.trigger()

    # ---- borehole columns coloured by lithology / stratigraphic unit (0.33.1)
    def _column_mode(self):
        return columns.MODES[max(self.cb_colby.currentIndex(), 0)]

    def _column_data(self, names, mode):
        """What viewer3d.build_scene needs for the columns of the boreholes `names`.  The data as loaded are used,
        not the copies divided by stratigraphy for a model."""
        bhs = [b for b in self.boreholes if b.name in names]
        ivs = {b.name: columns.intervals(b) for b in bhs}
        lithos = sorted({iv[2] for segs in ivs.values() for iv in segs})
        litho = core.default_colors(lithos)
        litho.update({lit: b.color() for lit, b in getattr(self, "btns", {}).items() if lit in litho})
        units = columns.units_in_order(bhs, self.strat_order)
        return {"mode": mode, "intervals": ivs, "litho": litho, "units": units,
                "strat": self._unit_colors(bhs, units)}

    def _unit_colors(self, bhs, units):
        """{unit: QColor}: the colour chosen for the unit, else the ICS colour of its period, else by its name."""
        ics = {}
        for b in bhs:
            for L in b.layers:
                u = strat_sequence.unit_of(L)
                if u and u not in ics and L.age is not None and L.age[0] == L.age[1]:
                    ics[u] = QColor(core.STRAT_COLORS[L.age[0]])
        fallback = core.default_colors(units)
        out = {}
        for u in units:
            chosen = self.strat_info.get(u, {}).get("color")
            out[u] = ((QColor(chosen) if chosen else None) or ics.get(u) or fallback.get(u)
                      or QColor(Qt.GlobalColor.gray))
        return out

    def _column_bodies(self, bhs, mode):
        """(solids, colours) of the coloured columns for the QGIS 3D layers."""
        names = {b.name for b in bhs}
        data = self._column_data(names, mode)
        suffix = " - " + tr("boreholes")
        unknown = tr("No unit")
        solids = columns.column_solids([b for b in self.boreholes if b.name in names],
                                       self.sp_colw.value() or 3.0, mode, suffix, unknown)
        table = data["litho"] if mode == columns.LITHO else data["strat"]
        colors = {f"{k}{suffix}": v for k, v in table.items()}
        colors.setdefault(f"{unknown}{suffix}", QColor(154, 154, 154))
        if len(solids) > 60000:
            raise ValueError("Too many layers for coloured borehole columns (more than 60000) - show fewer "
                             "boreholes.")
        return solids, colors

    def show_borehole_columns(self, _checked=False):
        """Button 'Show the boreholes in 3D': only the coloured columns, in the chosen viewer."""
        if _LongTask.active or not self._need_data():
            return
        bhs = [b for b in self._bh_subset() if b.layers]
        if not bhs:
            QMessageBox.warning(self, "3D viewer", "There is no borehole with layers to show.")
            return
        mode = self._column_mode()
        mode = columns.LITHO if mode == columns.NONE else mode
        if mode == columns.STRAT and not columns.units_in_order(bhs):
            QMessageBox.information(self, "3D viewer", "The data have no stratigraphic units - choose Lithology, "
                                    "or select the stratigraphy column in the Data tab.")
            return
        if self.cb_out.currentIndex() == 0:
            if self.open_web_viewer(only=bhs, mode=mode) == "cancelled":
                self._model_cancelled()
            return
        try:
            with _LongTask(self, "3D layers", "Creating the QGIS 3D layers"):
                solids, colors = self._column_bodies(bhs, mode)
                reg = {}
                count, n, err = model3d.build_layers(solids, colors, "3D boreholes",
                                                     edges=self.chk_edges.isChecked(), registry=reg)
                self._register_models(reg, colors)
        except core.Cancelled:
            self._model_cancelled()
            return
        except Exception as e:
            QMessageBox.warning(self, "3D viewer", f"{type(e).__name__}: {e}")
            return
        self._show_3d_result(count, n, err, "Borehole columns")
        self.open_qgis_3d_view()

    def open_web_viewer(self, only=None, mode=None):
        """Show all models created in this session in the plugin's own WebGL viewer, or with `only` (boreholes)
        just their coloured columns.
        Returns "ok", "cancelled" (the user stopped the preparation, nothing was opened) or "failed"."""
        failure = None
        with _LongTask(self, "3D viewer", "Preparing the 3D scene"):
            try:
                cols = dict(self.scene3d_colors)
                cols.setdefault("Borehole", core.QColor(20, 20, 20))
                models = [] if only else list(self.scene3d.items())
                shown = only or list(self.scene3d_bhs.values())
                title = tr("Boreholes") if only else "Boreholes - " + " + ".join(self.scene3d)
                lithos = {lit for _name, sol in models for _faces, lit in sol}
                col_data = self._column_data({b.name for b in shown}, mode or self._column_mode())
                layers = sum(len(v) for v in col_data["intervals"].values())
                if layers > viewer3d.MAX_COLUMN_SEGMENTS and not only:       # the model is shown all the same
                    core.log_warning(f"3D viewer: {layers} layers - no coloured borehole columns")
                    col_data = None
                scene = viewer3d.build_scene(models, cols, shown, title, columns=col_data,
                                             edges=self.chk_edges.isChecked(),
                                             progress=lambda fr: core.progress(fr, 1.0, "Preparing the 3D scene"),
                                             textures=self._textures(lithos),
                                             defaults=settings.viewer_defaults(), i18n=i18n.viewer_bundle(),
                                             i18n_cs=i18n.viewer_bundle_cs(), lang=i18n.language(),
                                             hidden=self._hidden_lithologies(),
                                             strat=None if only else strat_sequence.viewer_info(
                                                 shown, self.strat_order, self.strat_info))
                # without a model there is nothing to cut: no connection for 2D sections
                bridge = None if only else viewer3d_window.section_bridge()
                if bridge is not None and not getattr(self, "_bridge_hooked", False):
                    bridge.received.connect(self._on_section_request)       # delivered in the main thread
                    bridge.received_batch.connect(self._on_sections_request)
                    bridge.preview_requested.connect(self._on_preview_request)
                    self._bridge_hooked = True
                path = viewer3d.write_html(scene, {"port": bridge.port, "token": bridge.new_token()}
                                           if bridge is not None else None)
            except core.Cancelled:
                return "cancelled"
            except Exception as e:
                failure = e
        if failure is not None:
            e = failure
            QMessageBox.warning(self, "3D viewer", f"{type(e).__name__}: {e}")
            return "failed"
        if not viewer3d_window.open_in_browser(path):
            QMessageBox.warning(self, "3D viewer", f"The web browser could not be started. "
                                                   f"Open this file manually:\n{path}")
            return "failed"
        return "ok"

    def _layers_changed(self, *_):
        """A layer was added to / removed from the project: the list of the rasters follows (0.32.5; before, a DEM
        added after the window had been opened was missing until the button Refresh was pressed)."""
        if hasattr(self, "cb_dem"):
            self._refresh_dem()

    def _refresh_dem(self):
        keep = self.cb_dem.currentData()                    # 0.32.0: the chosen raster stays chosen
        self.cb_dem.blockSignals(True)
        self.cb_dem.clear()
        self.cb_dem.addItem("(none - straight line between the borehole collars)", None)
        for lyr in QgsProject.instance().mapLayers().values():
            if isinstance(lyr, QgsRasterLayer):
                self.cb_dem.addItem(lyr.name(), lyr.id())
        i = self.cb_dem.findData(keep) if keep else -1
        self.cb_dem.setCurrentIndex(max(i, 0))
        self.cb_dem.blockSignals(False)
        self._dem2d_label()

    def _dem2d_label(self, *_):
        """The line under the check box of the 2D section: which raster it will use."""
        lbl = getattr(self, "lbl_dem2d", None)
        if lbl is None or not hasattr(self, "cb_dem"):
            return
        if self.cb_dem.currentData():
            lbl.setText(tr("DEM: ") + self.cb_dem.currentText())
        else:
            lbl.setText(tr("No DEM is chosen - select the raster in the Common settings of the 3D model tab."))
        lbl.setVisible(self.chk_dem2d.isChecked())

    def _dem_func(self):
        lid = self.cb_dem.currentData()
        if not lid:
            return None
        lyr = QgsProject.instance().mapLayer(lid)
        if lyr is None:
            return None
        prov = lyr.dataProvider() if lyr.isValid() else None
        xf = None
        if prov is not None and lyr.crs().isValid():
            xf = QgsCoordinateTransform(core.work_crs(), lyr.crs(),
                                        QgsProject.instance().transformContext())
        if prov is None or xf is None or not xf.isValid():
            QMessageBox.warning(self, "DEM", f"The raster layer \"{lyr.name()}\" is not usable "
                                "(invalid layer, data provider or coordinate system) - "
                                "the model is built without the DEM.")
            return None

        warned = []

        def f(x, y):
            try:
                v, ok = prov.sample(xf.transform(QgsPointXY(x, y)), 1)
                return float(v) if (ok and math.isfinite(v)) else None   # NoData may be NaN
            except (QgsCsException, ValueError, RuntimeError) as e:
                if not warned:
                    warned.append(1)
                    core.log_warning(f"DEM: a point could not be sampled ({type(e).__name__}: {e})")
                return None
        # does the raster cover the boreholes at all? (another region / only NoData: the model
        # would silently follow the straight line between the collars)
        collars = [(b.x, b.y) for b in self.boreholes]
        if collars and all(f(x, y) is None for x, y in collars):
            QMessageBox.warning(self, "DEM", f"The raster layer \"{lyr.name()}\" gives no elevation at "
                                "any borehole (it lies in another area, or has only NoData there) - "
                                "the model is built without the DEM.")
            return None
        return f

    def build_network(self):
        if not self._need_data():
            return
        src = self._grouped(self._bh_subset())                        # 0.31.4: the division by stratigraphy
        if self.chk_seqcorr.isChecked():
            src, _used = strat_sequence.order_ages(src, self.strat_order, len(core.STRAT_LABELS))
        bhs = model3d.drop_coincident([b for b in src if b.layers])
        failure = None
        with _busy():
            try:
                edges = model3d.neighbour_edges(
                    bhs, "delaunay" if self.cb_net.currentIndex() == 1 else "grid", self.sp_maxe.value())
            except Exception as e:
                failure = e
        if failure is not None:
            e = failure
            QMessageBox.warning(self, "3D fence model", f"{type(e).__name__}: {e}")
            return
        if not edges:
            QMessageBox.warning(self, "3D fence model",
                                "No pair of neighbouring boreholes found - increase the longest panel.")
            return
        colors, opts, bedrock, _strat = self._section_options()

        def make_geo(A, B, L):
            proj = core.project_boreholes(
                [QgsPointXY(A.x, A.y), QgsPointXY(B.x, B.y)], [A, B], 1e9)
            return core.section_geo(proj, opts[0], opts[3], opts[4], opts[5], opts[6], opts[7],
                                    bedrock)
        dem = self._dem_func()
        failure = None
        cancelled = False
        core.take_geometry_issues()
        with _LongTask(self, "3D fence model", "Preparing the fence model"):
            try:
                solids, volume = model3d.network_solids(
                    bhs, edges, make_geo, self.sp_pw.value(), self.sp_nslab.value(),
                    self.sp_dz.value(), dem, self._pillar_width(), self.chk_fill.isChecked(),
                    self.sp_fillcell.value(), self.sp_maxe.value(), 60000,
                    "blocks" if self.cb_fillmode.currentIndex() == 1 else "smooth")
            except core.Cancelled:
                cancelled = True
            except Exception as e:
                failure = e
        if cancelled:
            core.take_geometry_issues()
            self._model_cancelled()
            return
        if failure is not None:
            e = failure
            QMessageBox.warning(self, "3D fence model", str(e))
            return
        self._report_geometry_issues()
        self._model_state = self._new_model_state()
        cols = dict(colors)
        cols["Borehole"] = core.QColor(20, 20, 20)
        solids = self._add_qgis_columns(solids, cols, bhs, self.sp_colw.value() > 0)
        self._finish_model({"Fence panels": solids, "Fence volume": volume}, cols,
                           "3D fence network", solids, volume, bhs,
                           f"Fence network ({len(edges)} panels" + (", DEM" if dem else "") + ")")

    # ---- closing / reopening the dialog: the red section line must not stay on the map
    def _leave_map(self):
        with contextlib.suppress(RuntimeError):         # the canvas may already be deleted when QGIS closes
            if self.canvas is not None and self.canvas.mapTool() is self.tool:
                self.tool.abort_silently()
                self.canvas.unsetMapTool(self.tool)
        self._drop_line_rb()

    def reject(self):                      # Esc
        self._leave_map()
        super().reject()

    def closeEvent(self, e):               # the [X] button
        self._leave_map()
        super().closeEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        if self.section_pts and self.line_rb is None and self.canvas.mapTool() is not self.tool:
            # the line stays defined: draw it again when the dialog is reopened
            self.line_rb = QgsRubberBand(self.canvas, Qgis.GeometryType.Line)
            self.line_rb.setColor(QColor(220, 0, 0))
            self.line_rb.setWidth(2)
            self.line_rb.setToGeometry(QgsGeometry.fromPolylineXY(list(self.section_pts)),
                                       core.work_crs())
            self._draw_corridor()

    def _project_cleared(self):
        """A new / closed project: the borehole layer and the line on the canvas are gone."""
        with contextlib.suppress(RuntimeError):
            self._drop_line_rb()
        self.bh_layer_id = None
        self.section_set.clear()
        self.set_panel.refresh()

    def _layer_will_be_removed(self, layer_id):
        if layer_id == self.bh_layer_id:
            self.bh_layer_id = None

    def cleanup(self):
        with contextlib.suppress(TypeError, RuntimeError):      # already disconnected / deleted
            QgsProject.instance().cleared.disconnect(self._project_cleared)
            QgsProject.instance().layerWillBeRemoved.disconnect(self._layer_will_be_removed)
        with contextlib.suppress(TypeError, RuntimeError):
            QgsProject.instance().layersAdded.disconnect(self._layers_changed)
            QgsProject.instance().layersRemoved.disconnect(self._layers_changed)
        with contextlib.suppress(TypeError, RuntimeError):      # already disconnected / deleted
            self.tool.aborted.disconnect(self._to_front)
        for v in list(self.viewers):
            v.close()
        self.viewers.clear()
        viewer3d_window.cleanup_files()             # files given to a web browser a while ago
        viewer3d_window.stop_timers()               # no deletion timer stays in the Qt event loop
        with contextlib.suppress(RuntimeError):       # the canvas may already be deleted when QGIS is closing
            self._drop_line_rb()
            if self.canvas is not None:
                self.tool.abort_silently()
                self.canvas.unsetMapTool(self.tool)
                sc = self.canvas.scene()
                if sc is not None:
                    sc.removeItem(self.tool.rb)
