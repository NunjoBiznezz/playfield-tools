"""Panels around the canvas: Pages, Properties and Output."""

from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import components
from .catalog import PARTS, SYMBOLS, by_name, plain
from .fields import LinesEdit, PickOrType
from .labels import MAX_ALSO, MAX_TEXT
from .pdf_view import thumbnail, upright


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


class Preview(QWidget):
    """What is selected, close up and turned to read the right way up."""

    MARGIN = 0.25  # of the height of the lettering, shown round it
    ROUND_CONTACT = 1.2  # more for a wiper contact, to show what is printed beside it
    LARGEST = 6  # times actual size; the scan has no more to show

    def __init__(self):
        super().__init__()
        self.setFixedHeight(110)
        self._of = None  # document, page number, box, rotation
        self._margin = self.MARGIN
        self._picture = self._drawn = None

    def show_item(self, view, item):
        self._of = None
        if item is not None:
            label = item.label
            self._of = view.document, item.parentItem().number, tuple(label.box), label.rotation
            self._margin = self.ROUND_CONTACT if label.symbol == "contact" else self.MARGIN
        self.update()

    def picture(self):
        """Drawn for the size and the screen that this is on, and kept until either changes."""
        ratio = self.devicePixelRatioF()
        wanted = (self._of, self._margin, self.width(), ratio)
        if wanted != self._drawn:
            document, page, (x0, y0, x1, y1), rotation = self._of
            sideways = rotation in (90, 270)
            high = x1 - x0 if sideways else y1 - y0
            pad = high * self._margin
            box = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
            across, down = box[2] - box[0], box[3] - box[1]
            if sideways:
                across, down = down, across
            actual = self.logicalDpiX() / 72
            scale = min(self.width() / across, self.height() / down, self.LARGEST * actual)
            self._picture = upright(document, page, box, rotation, scale * ratio)
            self._picture.setDevicePixelRatio(ratio)
            self._drawn = wanted
        return self._picture

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.white)
        if self._of:
            picture = self.picture()
            size = picture.deviceIndependentSize()
            painter.drawPixmap(
                QPointF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2),
                picture,
            )


class PropertiesPanel(QWidget):
    """Shows the selected label and edits its wording."""

    message = Signal(str)
    join_wanted = Signal()
    similar_wanted = Signal()
    suggest_wanted = Signal()

    def __init__(self):
        super().__init__()
        self._view = self._item = None
        self._items = []
        self._shown_link = self._shown_part = ""
        form = QFormLayout(self)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.summary = QLabel(wordWrap=True)
        self.text = QLineEdit(maxLength=MAX_TEXT)
        self.also = LinesEdit(maximumHeight=90)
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
        self.preview = Preview()
        form.addRow(self.summary)
        form.addRow(self.preview)
        form.addRow(self.join_button)
        self.symbol = QComboBox()
        for kind, title in SYMBOLS.items():
            self.symbol.addItem(title, kind)
        self.symbol.activated.connect(self._set_symbol)
        self.similar_button = QPushButton("Find Similar...")
        self.similar_button.setToolTip("Look for the other symbols on the page like this one")
        self.similar_button.clicked.connect(lambda: self.similar_wanted.emit())
        self.number = QLabel(wordWrap=True)
        self.number.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("Shows", self.symbol)
        form.addRow("Coil number", self.number)
        self.mark = QLineEdit(maxLength=MAX_TEXT)
        self.mark.setPlaceholderText("None")
        self.mark.editingFinished.connect(self.commit)
        self.mark.returnPressed.connect(lambda: self._view and self._view.setFocus())
        form.addRow("Label", self.mark)
        form.addRow(self.similar_button)
        self.suggest_button = QPushButton("Suggest Components...")
        self.suggest_button.setToolTip("Work out what the symbols belong to from their labels")
        self.suggest_button.clicked.connect(lambda: self.suggest_wanted.emit())
        form.addRow(self.suggest_button)
        form.addRow("Printed text", self.text)
        form.addRow("Also searchable as (one per line)", self.also)
        self.reads_as = QLabel(wordWrap=True, visible=False)
        self.reads_as.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(self.reads_as)
        form.addRow("Text runs", self.direction)
        form.addRow(self.check_button)
        self.note = QCheckBox("Note (not part of the machine)")
        self.note.setToolTip("Only informs, like the name of the game or the maker's address")
        self.note.clicked.connect(self._set_note)
        form.addRow(self.note)
        self.on_grid = QCheckBox("Grid mark (edge of the sheet)")
        self.on_grid.setToolTip(
            "One of the letters and numbers along the edge that places are given by, as G-23")
        self.on_grid.clicked.connect(self._set_on_grid)
        form.addRow(self.on_grid)
        self.symbol_button = QPushButton("Change to Symbol")
        self.symbol_button.setToolTip("For a drawing, such as a circle, that was read as text")
        menu = QMenu(self.symbol_button)
        for kind, title in SYMBOLS.items():
            menu.addAction(title, lambda kind=kind: self._make_symbol(kind))
        self.symbol_button.setMenu(menu)
        form.addRow(self.symbol_button)
        self.belongs = PickOrType("Component or unit")
        self.part = PickOrType("Coil, Switch A, ...")
        for box in (self.belongs, self.part):
            box.done.connect(self.commit)
            box.entered.connect(lambda: self._view and self._view.setFocus())
        form.addRow("Belongs to", self.belongs)
        form.addRow("Part", self.part)
        self.show_view(None)

    def show_view(self, view):
        """Show what is selected in `view`, first keeping anything just typed."""
        self.commit()
        items = view.selected_items() if view else []
        self._view = view
        self._items = items
        self._item = items[0] if len(items) == 1 else None
        self.refresh()

    def refresh(self):
        items = self._items
        label = self._item.label if self._item else None
        self.text.setText(label.text if label else "")
        self.text.setCursorPosition(0)
        self.also.setPlainText("\n".join(label.also) if label else "")
        drawn = bool(items) and all(item.label.symbol for item in items)
        kinds = {item.label.symbol for item in items}
        form = self.layout()
        for box in (self.symbol, self.similar_button, self.suggest_button):
            form.setRowVisible(box, drawn)
        for box in (self.text, self.also, self.direction, self.check_button):
            form.setRowVisible(box, not drawn)
        grid = self._view.grid_mark(self._item) if label else ""
        marks_grid = bool(grid or (label and label.on_grid))
        if len(items) > 1:
            marks_grid = all(self._view.grid_mark(item) or item.label.on_grid for item in items)
        form.setRowVisible(
            self.on_grid, bool(items) and all(self._view.can_mark_grid(item) for item in items))
        self.on_grid.setChecked(marks_grid)
        note = bool(items) and all(item.label.is_note for item in items)
        form.setRowVisible(
            self.note, bool(items) and not marks_grid and not any(i.label.symbol for i in items))
        self.note.setChecked(note)
        for box in (self.also, self.belongs, self.part):  # it is no component
            hidden = drawn if box is self.also else note
            form.setRowVisible(box, not marks_grid and not hidden)
        form.setRowVisible(self.symbol_button, bool(items) and not drawn and not marks_grid and not note)
        self.symbol.setCurrentIndex(self.symbol.findData(kinds.pop()) if len(kinds) == 1 else -1)
        self.preview.show_item(self._view, self._item)
        form.setRowVisible(self.preview, self._item is not None)
        number, printed = self._view.coil_number(self._item) if label else ("", "")
        form.setRowVisible(self.number, bool(label and label.symbol == "coil"))
        if printed and not number:
            number = f"Can't make it out from \u201c{printed}\u201d. Correct that label"
        self.number.setText(number or "No label in the box")
        form.setRowVisible(self.mark, bool(label and drawn and label.symbol != "coil"))
        self.mark.setText(label.mark if label else "")
        readings = self._view.label_file.glossary.expand(label.text) if label else []
        self.reads_as.setText("Also found as: " + ", ".join(readings))
        self.reads_as.setVisible(bool(readings))
        self.text.setEnabled(label is not None)
        self.also.setEnabled(label is not None)
        self.join_button.setVisible(len(items) > 1 and not any(i.label.symbol for i in items))
        # Blank when the selected labels differ.
        rotations = {item.label.rotation for item in items}
        same = rotations.pop() if len(rotations) == 1 else None
        self.direction.setCurrentIndex(self.direction.findData(same) if items else -1)
        self.direction.setEnabled(bool(items))
        self.check_button.setEnabled(any(self._view.needs_check(item) for item in items))
        if drawn:
            self.summary.setText("Symbol" if label else f"{len(items)} symbols selected")
        elif label:
            state = "Checked" if label.checked else f"Not checked ({label.state})"
            self.summary.setText(f"{state}. Read with {label.confidence}% confidence.")
        else:
            self.summary.setText(
                f"{len(items)} labels selected"
                if items
                else "Nothing selected"
            )
        place = self._view.place_of(self._item) if self._item else ""
        if label and (doubt := self._view.doubt(self._item)):
            self.summary.setText(
                f"Is this a wire color? If so, {doubt}. Correct it, or mark it checked if it is "
                "right. " + self.summary.text())
        if note:
            self.summary.setText(f"Note. {self.summary.text()}")
        if grid:
            self.summary.setText(f"Grid mark: {grid}. {self.summary.text()}")
        elif marks_grid and label:
            self.summary.setText(
                "Grid mark, but it is out of step with the others. Is the text right?")
        elif place:
            self.summary.setText(f"{self.summary.text().rstrip('.')}. At {place}")

        self._show_link(items)

    def _show_link(self, items):
        file = self._view.label_file if self._view else None
        self.belongs.setEnabled(bool(items))
        self.part.setEnabled(bool(items))
        entries = file.catalog.entries if file else {}
        names = [entry["name"] for entry in sorted(entries.values(), key=by_name)]
        links = {entries.get(i.label.word.get("component"), {}).get("name", "") for i in items}
        parts = {item.label.word.get("part", "") for item in items}
        used = {i.label.word["part"] for i in self._view.label_items if "part" in i.label.word} if file else set()
        # Blank, with a hint, when the selected labels differ.
        for box, values, choices, hint in (
            (self.belongs, links, names, "Component or unit"),
            (self.part, parts, [*PARTS, *sorted(used - set(PARTS))], "Coil, Switch A, ..."),
        ):
            box.lineEdit().setPlaceholderText("Several" if len(values) > 1 else hint)
            box.show_choice(values.pop() if len(values) == 1 else "", choices)
        self._shown_link, self._shown_part = self.belongs.text(), self.part.text()

    def commit(self):
        """Apply what has been typed, if it differs from what was shown."""
        # Read it all first: applying one change shows every field again.
        link, part = self.belongs.text(), self.part.text()
        new_link, new_part = link != self._shown_link, part != self._shown_part
        self._shown_link, self._shown_part = link, part
        self._commit_text()
        if new_link and self._items:
            self._commit_link(link)
        if new_part and self._items:
            if all("component" in item.label.word for item in self._items):
                components.set_part(self._view, self._items, part)
            else:
                self.message.emit("Say what it belongs to first, then which part")
                self.refresh()

    def _commit_link(self, name):
        made = components.link(self._view, self._items, name)
        if made:
            entry = self._view.label_file.catalog.entries[made]
            kind = "unit" if made.startswith("u") else entry.get("type", "component").lower()
            self.message.emit(f"Made a new {kind}: {entry['name']}")
        elif plain(name):
            self.refresh()  # to show its name as it is written

    def _commit_text(self):
        if self._item is None:
            return
        label = self._item.label
        if label.symbol:
            mark = self.mark.text().strip()
            if mark != label.mark:
                self._view.set_mark(self._item, mark)
            return
        # Compare with what was shown first, so just leaving a box changes nothing.
        typed = (self.text.text(), self.also.toPlainText())
        if typed == (label.text, "\n".join(label.also)):
            return
        text = typed[0].strip()
        if not text:
            self.message.emit("A label needs some text, so the old text was kept. Use Edit > Delete to remove it")
            self.refresh()
            return
        also = self.also.lines()
        if len(also) > MAX_ALSO:
            self.message.emit(f"Only the first {MAX_ALSO} also-searchable words were kept")
            also = also[:MAX_ALSO]
        if (text, also) == (label.text, list(label.also)):
            self.refresh()
        else:
            self._view.edit_label(self._item, text, also)

    def _set_note(self, yes):
        self.commit()
        self._view.set_note(self._items, yes)

    def _set_on_grid(self, yes):
        self.commit()
        self._view.set_on_grid(self._items, yes)

    def _make_symbol(self, kind):
        self.commit()
        self._view.make_symbols(kind)

    def _set_symbol(self, index):
        self.commit()
        self._view.set_symbol(self._items, self.symbol.itemData(index))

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
