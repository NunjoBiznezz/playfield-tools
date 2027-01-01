"""Form fields shared by the panels."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QCompleter, QPlainTextEdit


class LinesEdit(QPlainTextEdit):
    """A multi-line box that, like QLineEdit, says when you leave it."""

    editing_finished = Signal()

    def __init__(self, **options):
        super().__init__(tabChangesFocus=True, **options)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self.editing_finished.emit()

    def lines(self):
        """What was typed, without blanks or repeats. Commas separate too."""
        words = [word.strip() for word in self.toPlainText().replace(",", "\n").splitlines()]
        return list(dict.fromkeys(word for word in words if word))


class PickOrType(QComboBox):
    """A list to pick from that also takes something new. Suggests as you type."""

    done = Signal()  # picked, or finished typing
    entered = Signal()  # finished with Enter

    def __init__(self, hint=""):
        super().__init__(editable=True, insertPolicy=QComboBox.InsertPolicy.NoInsert)
        self.setMinimumContentsLength(8)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        completer = self.completer()
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.lineEdit().setPlaceholderText(hint)
        self.lineEdit().editingFinished.connect(self.done)
        self.lineEdit().returnPressed.connect(self.entered)
        self.activated.connect(lambda _index: self.done.emit())

    def text(self):
        return self.currentText().strip()

    def show_choice(self, text, choices):
        if [self.itemText(i) for i in range(self.count())] != list(choices):
            self.clear()
            self.addItems(list(choices))
        self.setCurrentIndex(self.findText(text, Qt.MatchFlag.MatchFixedString) if text else -1)
        self.setEditText(text)
        self.lineEdit().setCursorPosition(0)
