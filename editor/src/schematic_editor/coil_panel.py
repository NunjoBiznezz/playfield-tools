"""The Coils panel: the coil location tables printed on the schematic, as a list of what
should be marked, beside where it is."""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import components
from .catalog import by_name
from .coil_tables import check, component_for, read_tables
from .suggest_dialog import type_for

CHECK = Qt.ItemDataRole.UserRole
TROUBLE = QColor("#cc3b2f")
WAIT = 250  # milliseconds after the last change


class CoilPanel(QWidget):
    place_chosen = Signal(object)  # a label or symbol
    square_chosen = Signal(int, object, object)  # page, and column and row as numbers or None

    def __init__(self):
        super().__init__()
        self._view = None
        self.checks = []  # (page number, Check)
        self._timer = QTimer(self, singleShot=True, interval=WAIT)
        self._timer.timeout.connect(self.read)
        self.summary = QLabel(wordWrap=True)
        self.only = QCheckBox("Only what needs a look")
        self.only.toggled.connect(self._fill)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Coil", "Table", "Marked"])
        self.tree.setRootIsDecorated(False)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.itemClicked.connect(lambda row, _column: self.go(row))
        self.tree.currentItemChanged.connect(lambda *_: self._buttons())
        self.entry_button = QPushButton("Show in Table")
        self.entry_button.setToolTip("Go to this line of the printed table, to correct its labels")
        self.entry_button.clicked.connect(self._show_entry)
        self.name_button = QPushButton("Name Selected Coil")
        self.name_button.clicked.connect(self._name)
        self.detail = QLabel(wordWrap=True)
        buttons = QHBoxLayout()
        buttons.addWidget(self.entry_button)
        buttons.addWidget(self.name_button)
        column = QVBoxLayout(self)
        for widget in (self.summary, self.only, self.tree, self.detail):
            column.addWidget(widget)
        column.addLayout(buttons)
        self._fill()

    def show_view(self, view):
        if view is not self._view:
            if self._view is not None:
                self._view.selection_changed.disconnect(self._buttons)
            self._view = view
            if view is not None:
                view.selection_changed.connect(self._buttons)
            self.checks = []
            self._fill()
        self.refresh()

    def refresh(self):
        """Read the tables again soon, if anybody is looking."""
        if self.isVisible():
            self._timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def read(self):
        self._timer.stop()
        view, self.checks = self._view, []
        file = view.label_file if view else None
        if file:
            for page in view.pages:
                items = [item for item in view.label_items if item.parentItem() is page]
                entries = read_tables([item.label for item in items], file.glossary)
                found = check(entries, items, file.catalog, view.grid_position)
                self.checks += [(page.number, one) for one in found]
        self.checks.sort(key=lambda pair: by_name({"name": pair[1].entry.name}))
        self._fill()

    def _fill(self, _only=None):
        chosen = self._chosen()
        key = chosen and chosen[1].entry.labels[0]
        self.tree.clear()
        wrong = sum(bool(one.note) for _page, one in self.checks)
        for page, one in self.checks:
            if self.only.isChecked() and not one.note:
                continue
            where = ", ".join(dict.fromkeys(filter(None, map(self._view.place_of, one.coils))))
            row = QTreeWidgetItem([one.entry.name, one.entry.place, where or one.note])
            if one.note:
                row.setForeground(2, TROUBLE)
            row.setToolTip(0, one.entry.printed)
            row.setData(0, CHECK, (page, one))
            self.tree.addTopLevelItem(row)
            if one.entry.labels[0] is key:
                self.tree.setCurrentItem(row)
        if self.checks:
            self.summary.setText(
                f"{len(self.checks)} coils in the tables, {wrong} to look at. Click one to go "
                "to where it is, or should be."
            )
        else:
            self.summary.setText(
                "What the coil location tables printed on the schematic say, checked against "
                "the coils that are marked. None were found, or their labels can't be read yet."
            )
        self._buttons()

    @staticmethod
    def _explain(one):
        if one.coils:
            return ("The coil with this name is in another square than the table says. Either "
                    "may be misread, or the table itself is wrong.")
        if one.nearby:
            several = len(one.nearby) > 1
            return (f"{len(one.nearby)} coil{'s' if several else ''} there without a component. "
                    "Select the right one on the page and click Name Selected Coil.")
        return "No coil there is without a name. It may not be marked, or has another name."

    def _chosen(self):
        row = self.tree.currentItem()
        return row.data(0, CHECK) if row else None

    def go(self, row):
        page, one = row.data(0, CHECK)
        if one.coils or one.nearby:
            self.place_chosen.emit((one.coils or one.nearby)[0])
        else:
            column = ord(one.entry.column) - ord("A") + 1 if one.entry.column else None
            self.square_chosen.emit(page, column, sum(one.entry.rows) / 2)

    def _coil(self):
        """The one coil selected on the page, or None."""
        items = self._view.selected_items() if self._view else []
        return items[0] if len(items) == 1 and items[0].label.symbol == "coil" else None

    def _buttons(self):
        chosen, coil = self._chosen(), self._coil()
        self.entry_button.setEnabled(chosen is not None)
        trouble = bool(chosen and chosen[1].note)
        self.detail.setText(self._explain(chosen[1]) if trouble else "")
        self.detail.setVisible(trouble)
        self.name_button.setEnabled(bool(chosen and coil and coil not in chosen[1].coils))
        self.name_button.setToolTip(
            f"The coil selected on the page is {chosen[1].entry.name}" if chosen else "")

    def _show_entry(self):
        _page, one = self._chosen()
        wanted = {id(label) for label in one.entry.labels}
        items = [item for item in self._view.label_items if id(item.label) in wanted]
        if items:
            self.place_chosen.emit(items[0])
            self._view.select_items(items)

    def _name(self):
        """Have the coil selected on the page be the chosen entry's component."""
        _page, one = self._chosen()
        coil = self._coil()
        name = component_for(one.entry, self._view.label_file.catalog) or one.entry.name
        components.assign(
            self._view, [(name, type_for(name, ["coil"]), [(coil, "Coil", coil.label.mark)])],
            "Name Coil")
        self.read()
