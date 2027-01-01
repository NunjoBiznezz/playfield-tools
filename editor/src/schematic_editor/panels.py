"""Panels around the canvas. Pages, Properties and Output work so far."""

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .labels import MAX_ALSO, MAX_TEXT
from .pdf_view import thumbnail


class PagesPanel(QListWidget):
    page_chosen = Signal(int)

    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.TopToBottom)
        self.setWrapping(False)
        self.setMovement(QListView.Movement.Static)
        self.setIconSize(QSize(120, 150))
        self.setSpacing(6)
        self._view = None
        self._next = 0
        # One thumbnail per tick, so a long PDF doesn't freeze the window.
        self._timer = QTimer(self, interval=0)
        self._timer.timeout.connect(self._draw_next)
        self.itemClicked.connect(lambda item: self.page_chosen.emit(self.row(item)))

    def show_view(self, view):
        self._timer.stop()
        self.clear()
        self._view = view
        self._next = 0
        if view:
            blank = QPixmap(self.iconSize())
            blank.fill(Qt.GlobalColor.transparent)
            for page in view.pages:
                self.addItem(QListWidgetItem(QIcon(blank), str(page.number + 1)))
            self.setCurrentRow(view.page)
            self._timer.start()

    def _draw_next(self):
        if self._view is None or self._next >= self.count():
            self._timer.stop()
            return
        image = thumbnail(self._view.document, self._next)
        pixmap = QPixmap(image.size())
        pixmap.fill(Qt.GlobalColor.white)
        painter = QPainter(pixmap)
        painter.drawImage(0, 0, image)
        painter.end()
        self.item(self._next).setIcon(QIcon(pixmap))
        self._next += 1


class Placeholder(QWidget):
    """Says what a panel is for until it is built."""

    def __init__(self, text):
        super().__init__()
        label = QLabel(text, wordWrap=True)
        label.setAlignment(Qt.AlignmentFlag.AlignTop)
        label.setEnabled(False)
        QVBoxLayout(self).addWidget(label)


# How far the page is turned to read a label, and which way that makes the text run.
DIRECTIONS = {0: "Across", 90: "Down the page", 270: "Up the page", 180: "Upside down"}


class AlsoEdit(QPlainTextEdit):
    """A multi-line box that, like QLineEdit, says when you leave it."""

    editing_finished = Signal()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self.editing_finished.emit()


class PropertiesPanel(QWidget):
    """Shows the selected label and edits its wording."""

    message = Signal(str)
    join_wanted = Signal()

    def __init__(self):
        super().__init__()
        self._view = self._item = None
        form = QFormLayout(self)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.summary = QLabel(wordWrap=True)
        self.text = QLineEdit(maxLength=MAX_TEXT)
        self.also = AlsoEdit(maximumHeight=90, tabChangesFocus=True)
        self.direction = QComboBox()
        for rotation, name in DIRECTIONS.items():
            self.direction.addItem(name, rotation)
        self.direction.activated.connect(self._turn)
        self.check_button = QPushButton("Mark Checked")
        self.text.editingFinished.connect(self.commit)
        # Back to the page, so Undo and the single-key shortcuts act there.
        self.text.returnPressed.connect(lambda: self._view and self._view.setFocus())
        self.also.editing_finished.connect(self.commit)
        self.check_button.clicked.connect(self._mark_checked)
        self.join_button = QPushButton("Join into One Label", visible=False)
        self.join_button.clicked.connect(lambda: self.join_wanted.emit())
        form.addRow(self.summary)
        form.addRow(self.join_button)
        form.addRow("Printed text", self.text)
        form.addRow("Also searchable as (one per line)", self.also)
        form.addRow("Text runs", self.direction)
        form.addRow(self.check_button)
        # In the plan, but not in the PDF's data yet.
        form.addRow("Belongs to", QLineEdit(enabled=False))
        form.addRow("Part", QLineEdit(enabled=False))
        form.addRow("Notes", QPlainTextEdit(enabled=False, maximumHeight=90))
        self.show_view(None)

    def show_view(self, view):
        """Show what is selected in `view`, first keeping anything just typed."""
        self.commit()
        items = view.selected_items() if view else []
        self._view = view
        self._item = items[0] if len(items) == 1 else None
        self.refresh()

    def refresh(self):
        items = self._view.selected_items() if self._view else []
        label = self._item.label if self._item else None
        self.text.setText(label.text if label else "")
        self.text.setCursorPosition(0)
        self.also.setPlainText("\n".join(label.also) if label else "")
        self.text.setEnabled(label is not None)
        self.also.setEnabled(label is not None)
        self.join_button.setVisible(len(items) > 1)
        # Blank when the selected labels differ.
        rotations = {item.label.rotation for item in items}
        same = rotations.pop() if len(rotations) == 1 else None
        self.direction.setCurrentIndex(self.direction.findData(same) if items else -1)
        self.direction.setEnabled(bool(items))
        self.check_button.setEnabled(any(not item.label.checked for item in items))
        if label:
            state = "Checked" if label.checked else f"Not checked ({label.state})"
            self.summary.setText(f"{state}. Read with {label.confidence}% confidence.")
        else:
            self.summary.setText(
                f"{len(items)} labels selected"
                if items
                else "Nothing selected"
            )

    def commit(self):
        """Apply what has been typed, if it differs from the label."""
        if self._item is None:
            return
        label = self._item.label
        # Compare with what was shown first, so just leaving a box changes nothing.
        typed = (self.text.text(), self.also.toPlainText())
        if typed == (label.text, "\n".join(label.also)):
            return
        text = typed[0].strip()
        if not text:
            self.message.emit("A label needs some text, so the old text was kept. Use Edit > Delete to remove it")
            self.refresh()
            return
        # Commas separate too, as in the browser editor.
        words = [word.strip() for word in typed[1].replace(",", "\n").splitlines()]
        also = list(dict.fromkeys(word for word in words if word))
        if len(also) > MAX_ALSO:
            self.message.emit(f"Only the first {MAX_ALSO} also-searchable words were kept")
            also = also[:MAX_ALSO]
        if (text, also) == (label.text, list(label.also)):
            self.refresh()
        else:
            self._view.edit_label(self._item, text, also)

    def _turn(self, index):
        self.commit()
        self._view.turn_selected(self.direction.itemData(index))

    def _mark_checked(self):
        self.commit()
        self._view.mark_checked()


class OutputPanel(QPlainTextEdit):
    def __init__(self):
        super().__init__(readOnly=True)
        self.setMaximumBlockCount(2000)
