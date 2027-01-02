"""Finding labels: the bar above the page, and what counts as a match."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from .catalog import plain


def matches(terms, wanted):
    """Whether any of a label's terms says `wanted` (already plain)."""
    return any(wanted in plain(term) for term in terms)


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
    replace_wanted = Signal()

    def __init__(self):
        super().__init__(visible=False)
        grid = QGridLayout(self)
        row = QHBoxLayout()
        grid.addWidget(QLabel("Find"), 0, 0)
        grid.addLayout(row, 0, 1)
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
        self.new_title = QLabel("Replace with")
        self.new_row = QWidget()
        row = QHBoxLayout(self.new_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.new_box = FindBox(clearButtonEnabled=True)
        self.new_box.setMaximumWidth(320)
        self.new_box.entered.connect(lambda _by: self.replace_wanted.emit())
        self.whole_words = QCheckBox("Whole words", checked=True)
        self.replace_button = QPushButton("Replace...")
        self.replace_button.setToolTip("Shows what would change first")
        self.replace_button.clicked.connect(lambda: self.replace_wanted.emit())
        row.addWidget(self.new_box, 1)
        row.addWidget(self.whole_words)
        row.addWidget(self.replace_button)
        row.addStretch()
        grid.addWidget(self.new_title, 1, 0)
        grid.addWidget(self.new_row, 1, 1)
        self._show_replace(False)

    def _show_replace(self, on):
        self.new_title.setVisible(on)
        self.new_row.setVisible(on)

    def wanted(self):
        return plain(self.box.text()) if self.isVisible() else ""

    def open(self, replace=False):
        self._show_replace(replace)
        self.show()
        self.box.setFocus()
        self.box.selectAll()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.closed.emit()
        else:
            super().keyPressEvent(event)
