"""The Components panel: a list of components with the places each appears, and its details."""

from collections import defaultdict

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import components
from .catalog import (
    LOCATIONS,
    MAX_NAME,
    SYMBOLS,
    TYPES,
    by_name,
    guess_type,
    plain,
    sounds_like_unit,
)
from .fields import LinesEdit, PickOrType

KEY = Qt.ItemDataRole.UserRole  # what a row stands for, such as "entry c1" or "place 4"


def unit_names(catalog):
    return [unit["name"] for unit in sorted(catalog.units.values(), key=by_name)]


def type_names(catalog):
    used = {entry["type"] for entry in catalog.components.values() if entry.get("type")}
    return [*TYPES, *sorted(used - set(TYPES))]


class LocationBox(QComboBox):
    def show_location(self, location, inherited=""):
        self.clear()
        self.addItem(f"Same as unit ({inherited})" if inherited else "Not set", "")
        for name in LOCATIONS:
            self.addItem(name, name)
        if location and location not in LOCATIONS:
            self.addItem(location, location)
        self.setCurrentIndex(self.findData(location))


class Tree(QTreeWidget):
    delete_wanted = Signal()

    def event(self, event):
        # Claim the delete keys, which would otherwise delete the selected labels.
        if event.type() == QEvent.Type.ShortcutOverride and self._deletes(event):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if self._deletes(event):
            self.delete_wanted.emit()
        else:
            super().keyPressEvent(event)

    @staticmethod
    def _deletes(event):
        return event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)


class Details(QWidget):
    """The fields of the chosen component or unit."""

    message = Signal(str)
    merged = Signal(str)  # the id it was merged into

    def __init__(self):
        super().__init__()
        self._view = self._id = self._shown = None
        self.form = QFormLayout(self)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.name = QLineEdit(maxLength=MAX_NAME)
        self.type = PickOrType("Relay, coil, ...")
        self.unit = PickOrType("None")
        self.location = LocationBox()
        self.aliases = LinesEdit(maximumHeight=60)
        self.notes = LinesEdit(maximumHeight=80)
        self.form.addRow("Name", self.name)
        self.form.addRow("Type", self.type)
        self.form.addRow("Part of unit", self.unit)
        self.form.addRow("Location in the machine", self.location)
        self.form.addRow("Other names (one per line)", self.aliases)
        self.form.addRow("Notes", self.notes)
        self.name.editingFinished.connect(self.commit)
        for box in (self.type, self.unit):
            box.done.connect(self.commit)
        self.location.activated.connect(lambda _index: self.commit())
        for box in (self.aliases, self.notes):
            box.editing_finished.connect(self.commit)

    def _entry(self):
        if self._view is None or self._id is None:
            return None
        return self._view.label_file.catalog.entries.get(self._id)

    def show_entry(self, view, id):
        self._view, self._id = view, id
        entry = self._entry()
        self.setVisible(entry is not None)
        if entry is None:
            self._shown = None
            return
        catalog = view.label_file.catalog
        unit = catalog.units.get(entry.get("unit"), {})
        self.name.setText(entry["name"])
        self.name.setCursorPosition(0)
        self.type.show_choice(entry.get("type", ""), type_names(catalog))
        self.unit.show_choice(unit.get("name", ""), unit_names(catalog))
        for box in (self.type, self.unit):  # a unit is an assembly: it has neither
            self.form.setRowVisible(box, id not in catalog.units)
        self.location.show_location(entry.get("location", ""), unit.get("location", ""))
        self.aliases.setPlainText("\n".join(entry.get("aliases", [])))
        self.notes.setPlainText(entry.get("notes", ""))
        self._shown = self._typed()

    def _typed(self):
        return (
            self.name.text().strip(), self.type.text(), self.unit.text(),
            self.location.currentData(), self.aliases.lines(), self.notes.toPlainText().strip(),
        )

    def commit(self):
        """Apply what has been typed, if it differs from what was shown."""
        entry, typed, shown = self._entry(), self._typed(), self._shown
        if entry is None or shown is None or typed == shown:
            return
        self._shown = typed  # applying it can bring us back here
        view, id = self._view, self._id
        catalog = view.label_file.catalog
        name, type, unit, location, aliases, notes = typed
        if not plain(name):
            self.message.emit("A component needs a name, so the old one was kept")
            self.show_entry(view, id)
            return
        other = catalog.find(name)
        if other not in (None, id):
            if (other in catalog.units) != (id in catalog.units):
                self.message.emit(f"{catalog.entries[other]['name']} is already in use")
            elif self.ask_merge(entry["name"], catalog.entries[other]["name"]):
                components.merge(view, id, other)
                self.merged.emit(other)
                return
            self.show_entry(view, id)
            return
        fields = {"name": name, "location": location, "aliases": aliases, "notes": notes}
        if id in catalog.units:
            components.change(view, id, **fields)
            return
        clash = catalog.find(unit) if unit else None
        if clash in catalog.components:
            self.message.emit(f"{catalog.entries[clash]['name']} is a component, not a unit")
            self.show_entry(view, id)
            return
        components.change(view, id, unit_name=unit, type=type, **fields)

    def ask_merge(self, old, kept):
        button = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, "Merge Components",
            f"There is already a component called {kept}. Merge {old} into it? "
            "Its labels, other names and notes move over.",
            button.Yes | button.Cancel, button.Cancel,
        )
        return answer == button.Yes


class ComponentsPanel(QWidget):
    message = Signal(str)
    new_wanted = Signal()
    place_chosen = Signal(object)  # a LabelItem

    def __init__(self):
        super().__init__()
        self._view = None
        self._current = None  # id of the chosen component or unit
        self._followed = False  # it was chosen by clicking a label, not in the list
        self._places = []
        self._rows = {}  # row for each component and unit
        self._closed, self._open = set(), set()  # groups closed, and entries opened, by key

        self.filter = QLineEdit(placeholderText="Filter", clearButtonEnabled=True)
        self.filter.textChanged.connect(lambda _text: self.rebuild())
        self.grouping = QComboBox()
        self.grouping.addItems(["By type", "By unit"])
        self.grouping.currentIndexChanged.connect(lambda _index: self.rebuild())
        self.empty = QLabel(
            "No components yet. Select a label and choose New Component, or type a name "
            "under Belongs to in Properties.",
            wordWrap=True,
        )
        self.empty.setEnabled(False)
        self.tree = Tree()
        self.tree.setHeaderHidden(True)
        self.tree.currentItemChanged.connect(lambda item, _old: self._chosen(item))
        self.tree.itemClicked.connect(lambda item, _column: self._clicked(item))
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.itemDoubleClicked.connect(lambda item, _column: self._rename(item))
        self.tree.itemExpanded.connect(lambda item: self._remember(item, True))
        self.tree.itemCollapsed.connect(lambda item: self._remember(item, False))
        self.tree.delete_wanted.connect(self.delete_current)
        self.new_button = QPushButton("New...")
        self.new_button.clicked.connect(lambda: self.new_wanted.emit())
        self.add_button = QPushButton("Add Selected Labels")
        self.add_button.clicked.connect(self.add_selected)
        self.details = Details()
        self.details.message.connect(self.message)
        self.details.merged.connect(self.choose)

        top = QHBoxLayout()
        top.addWidget(self.filter, 1)
        top.addWidget(self.grouping)
        buttons = QHBoxLayout()
        buttons.addWidget(self.new_button)
        buttons.addWidget(self.add_button, 1)
        listing = QWidget()
        column = QVBoxLayout(listing)
        column.setContentsMargins(0, 0, 0, 0)
        for part in (top, self.empty, self.tree, buttons):
            column.addWidget(part) if isinstance(part, QWidget) else column.addLayout(part)
        scroll = QScrollArea(widgetResizable=True, frameShape=QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.details)
        split = QSplitter(Qt.Orientation.Vertical, childrenCollapsible=False)
        split.addWidget(listing)
        split.addWidget(scroll)
        split.setSizes([400, 300])
        QVBoxLayout(self).addWidget(split)
        self.show_view(None)

    # --- what is shown --------------------------------------------------

    def _catalog(self):
        file = self._view.label_file if self._view else None
        return file.catalog if file else None

    def show_view(self, view):
        if view is self._view and view is not None:
            return
        self.commit()
        self._view, self._current = view, None
        self._closed, self._open = set(), set()
        self.rebuild()

    def commit(self):
        self.details.commit()

    def rebuild(self):
        """List everything again, after any change."""
        catalog = self._catalog()
        self.tree.blockSignals(True)
        self.tree.clear()
        self._places, self._rows = [], {}
        if catalog:
            if self._current not in catalog.entries:
                self._current = None
            self._fill(catalog)
        self.tree.blockSignals(False)
        listed = bool(catalog and catalog.entries)
        self.empty.setVisible(not listed)
        self.new_button.setEnabled(catalog is not None)
        if self._current in self._rows:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(self._rows[self._current])
            self.tree.blockSignals(False)
        self._show_current()

    def _fill(self, catalog):
        places = defaultdict(list)
        for item in self._view.label_items:
            id = item.label.word.get("component")
            if id in catalog.entries:
                places[id].append(item)
        wanted = plain(self.filter.text())

        def listed(entry):
            names = [entry["name"], *entry.get("aliases", [])]
            return not wanted or any(wanted in plain(name) for name in names)

        parts = sorted(filter(listed, catalog.components.values()), key=by_name)
        units = sorted(catalog.units.values(), key=by_name)
        if self.grouping.currentIndex() == 0:
            groups = defaultdict(list)
            for entry in parts:
                groups[entry.get("type", "")].append(entry)
            for type in [*type_names(catalog), ""]:
                if groups[type]:
                    row = self._group(f"{type or 'No type'} ({len(groups[type])})", type)
                    for entry in groups[type]:
                        self._entry_row(row, entry, places)
            units = list(filter(listed, units))
            if units:
                row = self._group(f"Unit ({len(units)})", "units")
                for unit in units:
                    self._entry_row(row, unit, places)
            return
        for unit in units:
            members = [entry for entry in parts if entry.get("unit") == unit["id"]]
            if members or listed(unit):
                row = self._entry_row(self.tree, unit, places, len(members))
                for entry in members:
                    self._entry_row(row, entry, places)
        loose = [entry for entry in parts if "unit" not in entry]
        if loose:
            row = self._group(f"Not in a unit ({len(loose)})", "loose")
            for entry in loose:
                self._entry_row(row, entry, places)

    def _row(self, parent, text, key, opened):
        row = QTreeWidgetItem(parent, [text])
        row.setData(0, KEY, key)
        row.setExpanded(opened)
        return row

    def _group(self, text, name):
        key = f"group {name}"
        return self._row(self.tree, text, key, key not in self._closed)

    def _entry_row(self, parent, entry, places, members=0):
        here = places[entry["id"]]
        count = members or len(here)
        key = f"entry {entry['id']}"
        row = self._row(
            parent, f"{entry['name']} ({count})" if count else entry["name"], key,
            key in self._open,
        )
        where = self._catalog().location(entry)
        row.setToolTip(0, f"{entry['name']}\n{where}" if where else entry["name"])
        self._rows[entry["id"]] = row
        here.sort(key=lambda item: (item.label.word.get("part", "~"), item.parentItem().number,
                                    item.rect.top()))
        for item in here:
            part = item.label.word.get("part")
            what = item.label.text
            if item.label.symbol:
                what = f"{SYMBOLS.get(item.label.symbol, 'Symbol').lower()} symbol"
                what = self._view.coil_number(item)[0] or item.label.mark or what
            text = f"{part}: {what}" if part else what
            if place := self._view.place_of(item):
                text = f"{text} @ {place}"
            self._row(row, text, f"place {len(self._places)}", False)
            self._places.append(item)
        return row

    def _remember(self, row, opened):
        key = row.data(0, KEY)
        changed = self._closed if key.startswith("group") else self._open
        (changed.add if opened != key.startswith("group") else changed.discard)(key)

    # --- choosing -------------------------------------------------------

    def _chosen(self, row):
        kind, _, rest = row.data(0, KEY).partition(" ") if row else ("", "", "")
        if kind == "place":
            rest = self._places[int(rest)].label.word["component"]
        self.commit()
        self._current = rest if kind in ("entry", "place") else None
        self._followed = False
        self._show_current(go=kind == "entry")

    def _rename(self, row):
        """Double-clicking a component goes to its name, ready to type another."""
        if row in self._rows.values() and self.details.isVisibleTo(self):
            self.details.name.setFocus()
            self.details.name.selectAll()

    def _clicked(self, row):
        kind, _, rest = row.data(0, KEY).partition(" ")
        if kind == "place":
            self.place_chosen.emit(self._places[int(rest)])

    def choose(self, id, followed=False):
        """Make a component or unit the current one."""
        self.commit()
        self._current, self._followed = id, followed
        row = self._rows.get(id)
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(row)
        self.tree.blockSignals(False)
        if row:
            self.tree.scrollToItem(row)
        self._show_current()

    def follow_selection(self):
        """After the selection on the page changed: show what the labels belong to."""
        items = self._view.selected_items() if self._view else []
        ids = {item.label.word.get("component") for item in items}
        id = ids.pop() if len(ids) == 1 else None
        if id is not None and id != self._current:
            self.choose(id, followed=True)
        elif id is None and self._followed:
            self.choose(None)
        self._show_buttons()

    def _show_current(self, go=False):
        self.details.show_entry(self._view, self._current)
        if self._catalog():
            here = {
                item for item in self._view.label_items
                if self._current and item.label.word.get("component") == self._current
            }
            self._view.mark_linked(here, show=go)
        self._show_buttons()

    def _show_buttons(self):
        items = self._view.selected_items() if self._view else []
        others = [i for i in items if i.label.word.get("component") != self._current]
        self.add_button.setEnabled(self._current is not None and bool(others))

    # --- changing -------------------------------------------------------

    def add_selected(self):
        self.commit()
        entry = self._catalog().entries[self._current]
        components.link(self._view, self._view.selected_items(), entry["name"])

    def delete_current(self):
        if self._current is not None:
            name = self._catalog().entries[self._current]["name"]
            components.remove(self._view, self._current)
            self.message.emit(f"Deleted {name}. Its labels are still on the page")


class NewComponentDialog(QDialog):
    def __init__(self, catalog, name="", labels=0, parent=None, location=""):
        super().__init__(parent)
        self.catalog = catalog
        self.setWindowTitle("New Component")
        form = QFormLayout(self)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.name = QLineEdit(name, maxLength=MAX_NAME)
        self.name.setMinimumWidth(280)
        self.is_unit = QCheckBox("This is a unit that other components are part of")
        self.type = PickOrType("Relay, coil, ...")
        self.type.show_choice("", type_names(catalog))
        self.unit = PickOrType("None")
        self.unit.show_choice("", unit_names(catalog))
        self.location = LocationBox()
        self.location.show_location(location)
        self.hint = QLabel(wordWrap=True)
        form.addRow("Name", self.name)
        form.addRow("", self.is_unit)
        form.addRow("Type", self.type)
        form.addRow("Part of unit", self.unit)
        form.addRow("Location in the machine", self.location)
        form.addRow(self.hint)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self._labels = labels
        self._type_touched = False
        self.type.done.connect(self._touch)
        self.name.textChanged.connect(lambda _text: self._guess())
        self.is_unit.toggled.connect(lambda _on: self._update())
        self._guess()
        self.name.selectAll()

    def _touch(self):
        self._type_touched = self._type_touched or self.type.text() != guess_type(self.name.text())

    def _guess(self):
        self.is_unit.setChecked(sounds_like_unit(self.name.text()))
        if not self._type_touched:
            self.type.show_choice(guess_type(self.name.text()), type_names(self.catalog))
        self._update()

    def _update(self):
        name = self.name.text()
        known = self.catalog.find(name) if plain(name) else None
        for box in (self.type, self.unit):
            box.setEnabled(not self.is_unit.isChecked() and known is None)
        self.location.setEnabled(known is None)
        self.is_unit.setEnabled(known is None)
        many = f"{self._labels} selected label{'s' * (self._labels != 1)}"
        if known:
            there = f"{self.catalog.entries[known]['name']} already exists. "
            self.hint.setText(there + (f"The {many} will be added to it." if self._labels else ""))
        else:
            self.hint.setText(f"The {many} will belong to it." if self._labels else "")
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(bool(plain(name)) and (known is None or self._labels > 0))

    def choices(self):
        unit = self.is_unit.isChecked()
        return {
            "name": self.name.text().strip(),
            "unit": unit,
            "type": "" if unit else self.type.text(),
            "unit_name": "" if unit else self.unit.text(),
            "location": self.location.currentData(),
        }
