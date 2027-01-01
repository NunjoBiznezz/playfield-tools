"""Checking what was read from a printed table, beside a picture of each row."""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QPainter, QPixmap, QTransform
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from schematic_ocr.glossary import letters

from .pdf_view import render_part

PICTURE, PRINTED, MEANS, KIND, NOTE = range(5)
KINDS = {"abbreviations": "Abbreviation", "colors": "Wire color"}


def picture(document, page, box, rotation, height=26):
    """Part of a page, turned to read upright. `box` is in points."""
    x0, y0, x1, y1 = box
    pad = (x1 - x0 if rotation in (90, 270) else y1 - y0) * 0.2
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    scale = 2 * height / (x1 - x0 if rotation in (90, 270) else y1 - y0)
    full = (document.pagePointSize(page) * scale).toSize()
    clip = QRect(round(x0 * scale), round(y0 * scale),
                 round((x1 - x0) * scale), round((y1 - y0) * scale))
    clip &= QRect(0, 0, full.width(), full.height())
    image = render_part(document, page, full, clip)
    flat = QPixmap(image.size())
    flat.fill(Qt.GlobalColor.white)
    painter = QPainter(flat)
    painter.drawImage(0, 0, image)
    painter.end()
    turned = flat.transformed(QTransform().rotate(-rotation))
    turned.setDevicePixelRatio(2)  # drawn at twice the size, so it is sharp on any screen
    return turned


class ReviewDialog(QDialog):
    """`found` is (Row, picture) pairs; `now` is what the glossary already says, by kind."""

    def __init__(self, found, now, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Check What Was Read")
        self.resize(720, 620)
        unsure = sum(not row.sure for row, _ in found)
        text = "Compare each row with its picture, and correct it if need be. Ticked rows are added."
        if unsure:
            text += f" {unsure} could not be read well: type them in, or leave them."
        self.table = QTableWidget(len(found), 5)
        self.table.setHorizontalHeaderLabels(["On the schematic", "Printed", "Means", "List", ""])
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.now = now
        self._kinds = []
        for n, (row, image) in enumerate(found):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            tick.setData(Qt.ItemDataRole.DecorationRole, image)
            self.table.setItem(n, PICTURE, tick)
            self.table.setItem(n, PRINTED, QTableWidgetItem(row.printed))
            self.table.setItem(n, MEANS, QTableWidgetItem(row.meaning))
            kind = QComboBox()
            for name, title in KINDS.items():
                kind.addItem(title, name)
            kind.setCurrentIndex(kind.findData(row.kind))
            self.table.setCellWidget(n, KIND, kind)
            self._kinds.append(kind)
            note = QTableWidgetItem()
            note.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(n, NOTE, note)
            self._note(n)
            tick.setCheckState(
                Qt.CheckState.Checked if row.sure and not note.text() else Qt.CheckState.Unchecked
            )
            kind.currentIndexChanged.connect(lambda _index, n=n: self._note(n))
        self.table.itemChanged.connect(self._edited)
        widest = max((image.width() // 2 for _, image in found), default=0)
        self.table.setIconSize(QSize(widest, 40))
        self.table.resizeColumnsToContents()
        self.table.resizeRowsToContents()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(MEANS, QHeaderView.ResizeMode.Stretch)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Add Ticked", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column = QVBoxLayout(self)
        column.addWidget(QLabel(text, wordWrap=True))
        column.addWidget(self.table)
        column.addWidget(buttons)

    def _text(self, n, column):
        return self.table.item(n, column).text().strip()

    def _note(self, n):
        printed, meaning = self._text(n, PRINTED), self._text(n, MEANS)
        says = self.now[self._kinds[n].currentData()].get(letters(printed)) if printed else None
        note = ""
        if not letters(printed) or not meaning:
            note = "Could not read"
        elif says is not None and letters(says) != letters(meaning):
            note = f"Now says {says}"
        self.table.item(n, NOTE).setText(note)

    def _edited(self, item):
        """Typing in a row ticks it, once it is complete."""
        if item.column() in (PRINTED, MEANS):
            n = item.row()
            self._note(n)
            full = bool(letters(self._text(n, PRINTED)) and self._text(n, MEANS))
            state = Qt.CheckState.Checked if full else Qt.CheckState.Unchecked
            self.table.item(n, PICTURE).setCheckState(state)

    def records(self):
        """The ticked rows, as glossary records."""
        records = {name: [] for name in KINDS}
        for n, kind in enumerate(self._kinds):
            printed, meaning = self._text(n, PRINTED), self._text(n, MEANS)
            ticked = self.table.item(n, PICTURE).checkState() == Qt.CheckState.Checked
            if ticked and letters(printed) and meaning:
                records[kind.currentData()].append([printed, meaning])
        return records
