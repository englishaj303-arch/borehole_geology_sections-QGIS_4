"""Translation of Qt widgets (the dialog, the section / log windows): the walker and the message / file dialog shims.

The English text of every widget is kept in a dynamic property, so the language can be switched back and forth
without a restart.  If the code changes a text after the walk (a label that is updated), the new text is taken
as the new English original.  Combo boxes are translated only when asked to (their items often are the
column names of the user's file); the English text of an item is kept in a data role so that the saved
settings stay independent of the language.
"""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QAbstractButton, QComboBox, QFileDialog, QGroupBox, QLabel, QLineEdit, QMessageBox,
                                 QTabWidget, QWidget)

from .i18n import tr

EN_ROLE = int(Qt.ItemDataRole.UserRole) + 777   # a high offset: no other role of Qt / QGIS uses it
_P = "_en_"


def _swap(obj, kind, getter, setter):
    """Translate one text of the object; remember its English original and the last text written here."""
    cur = getter()
    orig = obj.property(_P + kind)
    last = obj.property(_P + kind + "_tr")
    if orig is None or cur != last:
        orig = cur                                   # a text the code set itself
    new = tr(orig)
    if orig:
        obj.setProperty(_P + kind, orig)
        obj.setProperty(_P + kind + "_tr", new)
        if new != cur:
            setter(new)


def retranslate(root, combos=()):
    """Translate the texts of root and of all the widgets below it (labels, buttons, group boxes, tool tips,
    tabs, placeholders, the items of the combo boxes listed in `combos`)."""
    if root.isWindow():
        _swap(root, "wt", root.windowTitle, root.setWindowTitle)
    widgets = [root] + root.findChildren(QWidget)
    skip = {id(c) for c in widgets if isinstance(c, QComboBox)} - {id(c) for c in combos}
    for w in widgets:
        if isinstance(w, (QLabel, QAbstractButton)):
            _swap(w, "text", w.text, w.setText)
        elif isinstance(w, QGroupBox) or hasattr(w, "setCollapsed"):
            if hasattr(w, "title"):
                _swap(w, "title", w.title, w.setTitle)
        if isinstance(w, QLineEdit):
            _swap(w, "ph", w.placeholderText, w.setPlaceholderText)
        if isinstance(w, QTabWidget):
            en = getattr(w, "_en_tabs", None)             # English titles, kept in a Python attribute
            if en is None or len(en) != w.count():
                en = [w.tabText(i) for i in range(w.count())]
                w._en_tabs = en
            for i, title in enumerate(en):
                w.setTabText(i, tr(title))
        if isinstance(w, QComboBox) and id(w) not in skip:
            for i in range(w.count()):
                en = w.itemData(i, EN_ROLE)
                if not isinstance(en, str):
                    en = w.itemText(i)
                    w.setItemData(i, en, EN_ROLE)
                if tr(en) != w.itemText(i):
                    w.setItemText(i, tr(en))
        if w.toolTip():
            _swap(w, "tip", w.toolTip, w.setToolTip)


def english_text(combo, index=None):
    """The English text of a combo item (what the settings file stores)."""
    i = combo.currentIndex() if index is None else index
    en = combo.itemData(i, EN_ROLE)
    return en if isinstance(en, str) else combo.itemText(i)


def find_english(combo, text):
    for i in range(combo.count()):
        if english_text(combo, i) == text or combo.itemText(i) == text:
            return i
    return -1


# ---- QMessageBox: the static functions give translated texts
def _wrap(name):
    original = getattr(QMessageBox, name)

    def call(parent, title, text, *args, **kwargs):
        return original(parent, tr(title), tr(text), *args, **kwargs)
    return staticmethod(call)


def _tr_filter(text):
    """'PNG (*.png);;All files (*)': the whole text when the table has it, else every part (the patterns stay)."""
    if not isinstance(text, str):
        return text
    whole = tr(text)
    return whole if whole != text else ";;".join(tr(part) for part in text.split(";;"))


class FileDialog(QFileDialog):
    """Drop-in for QFileDialog: the static functions translate the title and the file filter (0.32.8)."""
    @staticmethod
    def getSaveFileName(parent=None, caption="", directory="", filter="", *args, **kwargs):      # noqa: A002
        return QFileDialog.getSaveFileName(parent, tr(caption), directory, _tr_filter(filter), *args, **kwargs)

    @staticmethod
    def getOpenFileName(parent=None, caption="", directory="", filter="", *args, **kwargs):      # noqa: A002
        return QFileDialog.getOpenFileName(parent, tr(caption), directory, _tr_filter(filter), *args, **kwargs)

    @staticmethod
    def getExistingDirectory(parent=None, caption="", directory="", *args, **kwargs):
        return QFileDialog.getExistingDirectory(parent, tr(caption), directory, *args, **kwargs)


class MessageBox(QMessageBox):
    """Drop-in for QMessageBox: warning / information / critical / question translate the title and the text."""
    warning = _wrap("warning")
    information = _wrap("information")
    critical = _wrap("critical")
    question = _wrap("question")
