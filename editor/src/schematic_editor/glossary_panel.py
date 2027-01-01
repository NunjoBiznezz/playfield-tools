"""The Glossary panel: what the abbreviations and wire colours on this schematic mean."""

from collections import Counter

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from schematic_ocr.glossary import WILLIAMS, Glossary, letters

from .pdf_view import ChangeLabels
from .printed_tables import find_tables, read_selected
from .review_dialog import ReviewDialog, picture

LISTS = {"abbreviations": "Abbreviations", "colors": "Wire Colors"}


def change(view, text, glossary):
    """Use another glossary, as one undo step."""
    view.undo_stack.push(ChangeLabels(view, text, (), glossary=glossary))


def add_entries(view, records, text="Add to Glossary", replace=False):
    """Add entries that are not there yet; with `replace`, change those that are. Returns
    how many were added or changed."""
    merged = view.label_file.glossary.records()
    added = 0
    for name in LISTS:
        known = {letters(printed): entry for entry in merged[name] for printed in entry[:1]}
        for printed, meaning in records.get(name, ()):
            entry = known.get(letters(printed))
            if entry is None:
                known[letters(printed)] = [printed, meaning]
                merged[name].append(known[letters(printed)])
                added += 1
            elif replace and entry[1] != meaning:
                entry[1] = meaning
                added += 1
    if added:
        change(view, text, Glossary(merged))
    return added


class Entries(QTableWidget):
    """A list of what is printed and what it means, with an empty row at the end to add to."""

    def __init__(self):
        super().__init__(0, 3)
        self.setHorizontalHeaderLabels(["Printed", "Means", "Labels"])
        self.verticalHeader().hide()
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

    def event(self, event):
        # Claim the delete keys, which would otherwise delete the selected labels.
        if event.type() == QEvent.Type.ShortcutOverride and self._deletes(event):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if self._deletes(event):
            self.delete_rows()
        else:
            super().keyPressEvent(event)

    @staticmethod
    def _deletes(event):
        return event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)

    def delete_rows(self):
        rows = {index.row() for index in self.selectedIndexes()}
        self.blockSignals(True)
        for row in sorted(rows, reverse=True):
            self.removeRow(row)
        self.blockSignals(False)
        self.itemChanged.emit(None)

    def typed(self, row, column):
        item = self.item(row, column)
        return item.text().strip() if item else ""

    def entries(self):
        """The rows that are filled in."""
        rows = ((self.typed(r, 0), self.typed(r, 1)) for r in range(self.rowCount()))
        return [(printed, meaning) for printed, meaning in rows if letters(printed) and meaning]

    def show_entries(self, entries, uses):
        self.blockSignals(True)
        # Left alone if it already says this, as it may be in use.
        if self.entries() != list(entries) or not self.rowCount():
            self.setRowCount(0)
            for printed, meaning in entries:
                self._add_row(printed, meaning)
        last = self.rowCount() - 1
        if last < 0 or self.typed(last, 0) or self.typed(last, 1):
            self._add_row("", "")
        for row in range(self.rowCount()):
            count = uses[(self.typed(row, 0), self.typed(row, 1))]
            self.item(row, 2).setText(str(count) if count else "")
        self.blockSignals(False)

    def _add_row(self, printed, meaning):
        row = self.rowCount()
        self.insertRow(row)
        for column, text in enumerate((printed, meaning, "")):
            item = QTableWidgetItem(text)
            if column == 2:
                item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.setItem(row, column, item)


class GlossaryPanel(QWidget):
    message = Signal(str)
    copy_wanted = Signal(str)  # a PDF to copy the glossary from

    def __init__(self):
        super().__init__()
        self._view = None
        self.summary = QLabel(wordWrap=True)
        self.tabs = QTabWidget(documentMode=True)
        self.lists = {}
        for name, title in LISTS.items():
            self.lists[name] = Entries()
            self.lists[name].itemChanged.connect(lambda _item: self.commit())
            self.tabs.addTab(self.lists[name], title)
        self.williams_button = QPushButton("Add Williams List")
        self.williams_button.setToolTip("What Williams printed on Lady Luck in 1968")
        self.williams_button.clicked.connect(self.add_williams)
        self.copy_button = QPushButton("Copy From PDF...")
        self.copy_button.clicked.connect(self._ask_copy)
        self.read_button = QPushButton("Read Printed Tables...")
        self.read_button.setToolTip(
            "Finds the abbreviations and wire color tables on the schematic. If it misses one, "
            "select the labels in the table first."
        )
        self.read_button.clicked.connect(self.read_tables)
        buttons = QHBoxLayout()
        buttons.addWidget(self.williams_button)
        buttons.addWidget(self.copy_button)
        column = QVBoxLayout(self)
        column.addWidget(self.summary)
        column.addWidget(self.tabs)
        column.addWidget(self.read_button)
        column.addLayout(buttons)
        self.show_view(None)

    def show_view(self, view):
        if view is not self._view:
            self.commit()
            self._view = view
            for table in self.lists.values():
                table.blockSignals(True)
                table.setRowCount(0)
                table.blockSignals(False)
        self.refresh()

    def refresh(self):
        file = self._view.label_file if self._view else None
        for widget in (self.tabs, self.read_button, self.williams_button, self.copy_button):
            widget.setEnabled(file is not None)
        uses, labels = Counter(), 0
        if file:
            for item in self._view.label_items:
                uses.update(file.glossary.used(item.label.text))
                labels += bool(file.glossary.expand(item.label.text))
        for name, table in self.lists.items():
            table.show_entries(getattr(file.glossary, name) if file else [], uses)
        if file is None:
            self.summary.setText("Abbreviations and wire colors, and what they mean.")
        elif not file.glossary:
            self.summary.setText(
                "Nothing here yet. Read the tables printed on the schematic, add the Williams "
                "list, or type what is printed and what it means."
            )
        else:
            self.summary.setText(f"Adds look-ups to {labels} labels. The printed text stays as it is.")

    def commit(self):
        """Use what has been typed, if it differs."""
        file = self._view.label_file if self._view else None
        if file is None:
            return
        typed = {name: [list(e) for e in table.entries()] for name, table in self.lists.items()}
        if typed != file.glossary.records():
            change(self._view, "Edit Glossary", Glossary(typed))

    def add_williams(self):
        self.commit()
        added = add_entries(self._view, WILLIAMS, "Add Williams List")
        self.message.emit(f"Added {added} entries. The Glossary tab lists them" if added else "They are all there already")

    def read_tables(self):
        """Read the printed tables, or the one the selected labels are in."""
        self.commit()
        view = self._view
        chosen = view.selected_items()
        found = []
        for page in view.pages:
            words = [
                item.label.word
                for item in (chosen if len(chosen) > 1 else view.label_items)
                if item.parentItem() is page and not item.label.symbol
            ]
            rows = read_selected(words) if len(chosen) > 1 else find_tables(words)
            found += [(page.number, row) for row in rows]
        if not found:
            self.show_problem(
                "No abbreviations or wire color table was found. Select the labels in the table "
                "(Select tool, then drag round them) and choose this again."
            )
            return
        glossary = view.label_file.glossary
        now = {name: {letters(p): m for p, m in getattr(glossary, name)} for name in LISTS}
        new = [(page, row) for page, row in found if not self._already(row, now)]
        if not new:
            self.message.emit(f"All {len(found)} entries in the printed tables are here already")
            return
        scale = 72 / view.label_file.dpi
        pictures = [
            (row, picture(view.document, page, [v * scale for v in row.box], row.rotation))
            for page, row in new
        ]
        records = self.ask_review(pictures, now)
        if records is not None:
            added = add_entries(view, records, "Read Printed Tables", replace=True)
            self.message.emit(f"Added {added} entries from the schematic")

    @staticmethod
    def _already(row, now):
        says = now[row.kind].get(letters(row.printed))
        return bool(row.printed) and says is not None and letters(row.meaning) in {
            letters(choice) for choice in says.split("/")
        }

    def ask_review(self, found, now):
        dialog = ReviewDialog(found, now, self.window())
        return dialog.records() if dialog.exec() == ReviewDialog.DialogCode.Accepted else None

    def show_problem(self, text):
        QMessageBox.information(self, "Read Printed Tables", text)

    def _ask_copy(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Copy Glossary From", self._view.path, "PDF files (*.pdf)")
        if path:
            self.copy_wanted.emit(path)
