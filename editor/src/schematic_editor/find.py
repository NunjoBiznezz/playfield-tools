"""Finding labels: the bar above the page, and what counts as a match."""

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton


def plain(text):
    """Without case, spaces or full stops, so "gate re" finds GATE RE. and G.ATERE."""
    return re.sub(r"[\s.]", "", text).casefold()


def matches(label, wanted):
    """Whether a label says `wanted` (already plain) in its text or its look-ups."""
    return any(wanted in plain(text) for text in (label.text, *label.also))


class FindBox(QLineEdit):
    entered = Signal(int)  # 1 to go on, -1 to go back

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            back = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            self.entered.emit(-1 if back else 1)
        else:
            super().keyPressEvent(event)


class FindBar(QFrame):
    changed = Signal()
    step = Signal(int)
    closed = Signal()

    def __init__(self):
        super().__init__(visible=False)
        row = QHBoxLayout(self)
        row.addWidget(QLabel("Find"))
        self.box = FindBox(placeholderText="Text or look-up", clearButtonEnabled=True)
        self.box.setMaximumWidth(320)
        self.box.textChanged.connect(lambda _text: self.changed.emit())
        self.box.entered.connect(self.step)
        row.addWidget(self.box, 1)
        self.count = QLabel()
        for text, tip, by in (("Previous", "Shift+Enter", -1), ("Next", "Enter", 1)):
            button = QPushButton(text, toolTip=tip)
            button.clicked.connect(lambda _checked=False, by=by: self.step.emit(by))
            row.addWidget(button)
        row.addWidget(self.count)
        row.addStretch()
        done = QPushButton("Done", toolTip="Esc", flat=True)
        done.clicked.connect(lambda: self.closed.emit())
        row.addWidget(done)

    def wanted(self):
        return plain(self.box.text()) if self.isVisible() else ""

    def open(self):
        self.show()
        self.box.setFocus()
        self.box.selectAll()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.closed.emit()
        else:
            super().keyPressEvent(event)
