"""Replacing the same misreading in many labels, after checking them against the page."""

import re

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QPixmap, QTransform
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .labels import MAX_TEXT
from .suggest_dialog import page_picture

PICTURE, BEFORE, AFTER = range(3)
WIDEST = 380  # of a picture, on the screen
HEIGHT = 30


def pattern(wanted, whole_words=True):
    """What finds `wanted` in the text of a label, in capitals or not. OCR often adds or drops
    a space or a full stop, so those don't matter. None if there is nothing to look for."""
    wanted = [c for c in wanted if not c.isspace() and c != "."]
    if not wanted:
        return None
    found = r"[\s.]*".join(map(re.escape, wanted))
    if whole_words:
        if wanted[0].isalnum():
            found = r"(?<![A-Za-z0-9])" + found
        if wanted[-1].isalnum():
            found += r"(?![A-Za-z0-9])"
    return re.compile(found, re.IGNORECASE)


def _in_style(new, found, wanted):
    """`new` in capitals if what was found is, and so on. As typed if it was found as typed."""
    if found == wanted:
        return new
    if not any(c.isalpha() for c in found):
        return new
    if found == found.upper():
        return new.upper()
    if found == found.lower():
        return new.lower()
    return new


def replaced(text, wanted, new, whole_words=True):
    """`text` with `new` for each `wanted`; the same text if it isn't there."""
    finder = pattern(wanted, whole_words)
    if finder is None:
        return text
    wanted = wanted.strip()
    result = finder.sub(lambda match: _in_style(new, match.group(), wanted), text)
    return " ".join(result.split())[:MAX_TEXT] if result != text else text


def _picture(whole, label):
    """A label cut from the image of its page, the right way up. At twice the size it is shown,
    so that it is sharp on any screen."""
    x0, y0, x1, y1 = (round(v) for v in label.word["box"])
    sideways = label.rotation in (90, 270)
    pad = round(0.2 * (x1 - x0 if sideways else y1 - y0))
    part = QRect(x0 - pad, y0 - pad, x1 - x0 + 2 * pad, y1 - y0 + 2 * pad) & whole.rect()
    cut = QPixmap.fromImage(whole.copy(part)).transformed(QTransform().rotate(-label.rotation))
    cut = cut.scaled(2 * WIDEST, 2 * HEIGHT, Qt.AspectRatioMode.KeepAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
    cut.setDevicePixelRatio(2)
    return cut


class ReplaceDialog(QDialog):
    """The labels that would change, each beside its picture. `found` is [(item, new text,
    whether to tick it)]."""

    def __init__(self, file, found, parent=None, title="Replace"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(860, 620)
        self._items = [item for item, _after, _sure in found]
        intro = QLabel(
            "Ticked labels are changed. Compare each with its picture, untick what should stay, "
            "and correct the new text where there is more wrong with it. Doubtful ones are not "
            "ticked.", wordWrap=True)
        self.table = QTableWidget(len(found), 3)
        self.table.setHorizontalHeaderLabels(["On the schematic", "Now", "After"])
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        widest, pages = 0, {}
        for n, (item, after, sure) in enumerate(found):
            label = item.label
            page = item.parentItem().number
            if page not in pages:
                pages[page] = page_picture(file.page_image(page))
            image = _picture(pages[page], label)
            widest = max(widest, image.width() // 2)
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            tick.setData(Qt.ItemDataRole.DecorationRole, image)
            tick.setCheckState(Qt.CheckState.Checked if sure else Qt.CheckState.Unchecked)
            before = QTableWidgetItem(label.text)
            before.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(n, PICTURE, tick)
            self.table.setItem(n, BEFORE, before)
            self.table.setItem(n, AFTER, QTableWidgetItem(after))
        self.table.setIconSize(QSize(widest, 40))
        self.table.resizeColumnsToContents()
        self.table.resizeRowsToContents()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(AFTER, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._edited)
        self.checked = QCheckBox("Mark them checked: I have compared all of their text")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.replace_button = buttons.addButton("", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column = QVBoxLayout(self)
        for widget in (intro, self.table, self.checked, buttons):
            column.addWidget(widget)
        self._count()

    def _edited(self, cell):
        if cell.column() == AFTER:  # somebody who corrects one wants it
            self.table.item(cell.row(), PICTURE).setCheckState(Qt.CheckState.Checked)
        self._count()

    def _count(self):
        total = len(self.chosen())
        self.replace_button.setText(f"Replace {total}")
        self.replace_button.setEnabled(total > 0)

    def chosen(self):
        """[(item, new text)] of the ticked ones."""
        result = []
        for n, item in enumerate(self._items):
            after = self.table.item(n, AFTER).text().strip()[:MAX_TEXT]
            if self.table.item(n, PICTURE).checkState() == Qt.CheckState.Checked and after:
                result.append((item, after))
        return result
