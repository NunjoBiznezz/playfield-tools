"""Checking which component each symbol seems to belong to, before it is done."""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from .catalog import by_name, guess_type, sounds_like_unit

NAME, PART, NOTE, MARK = range(4)
LOCATION = Qt.ItemDataRole.UserRole + 1
PAD = 8  # pixels of the page shown round each
WIDEST, HIGHEST = 300, 90  # of a picture, on the screen


def page_picture(image):
    height, width = image.shape
    return QImage(image.tobytes(), width, height, width, QImage.Format.Format_Grayscale8).copy()


def _picture(whole, symbol, lettering):
    """A symbol, outlined, and the lettering it was named by. Boxes are in pixels."""
    mark = QRect(*symbol[:2], symbol[2] - symbol[0], symbol[3] - symbol[1])
    words = QRect(*lettering[:2], lettering[2] - lettering[0], lettering[3] - lettering[1])
    part = mark.united(words).adjusted(-PAD, -PAD, PAD, PAD) & whole.rect()
    picture = QPixmap.fromImage(whole.copy(part).convertToFormat(QImage.Format.Format_RGB32))
    painter = QPainter(picture)
    painter.setPen(QPen(QColor("#c2188f"), 2))
    painter.drawRect(mark.translated(-part.topLeft()))
    painter.end()
    if picture.width() > WIDEST or picture.height() > HIGHEST:
        picture = picture.scaled(WIDEST, HIGHEST, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
    return picture


def type_for(name, symbols):
    """What a new component is: as its name says, or else a coil if it has one drawn."""
    return guess_type(name) or ("Coil" if "coil" in symbols else "")


class SuggestDialog(QDialog):
    """`found` is (Suggestion, QImage of its page, pixels per point), in order."""

    def __init__(self, found, catalog, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Suggested Components")
        self.resize(900, 680)
        self.catalog = catalog
        intro = QLabel(
            "Each symbol was named by the lettering just above or beside it. Ticked ones are added. "
            "Double-click a name, a part or a contact's label to correct it; two names made the same become one "
            "component. Names that are not ticked are from labels nobody has checked yet.",
            wordWrap=True,
        )
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Component", "Part", "", "Label"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.itemDoubleClicked.connect(self._edit)
        groups = {}
        for suggestion, page, scale in found:
            groups.setdefault(suggestion.name, []).append((suggestion, page, scale))
        largest = QSize(1, 1)
        every = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
        self._symbols = []
        for name in sorted(groups, key=lambda name: by_name({"name": name})):
            group = QTreeWidgetItem([name])
            places = {suggestion.location for suggestion, _page, _scale in groups[name]} - {""}
            group.setData(NAME, LOCATION, places.pop() if len(places) == 1 else "")
            group.setFlags(every | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsAutoTristate)
            font = group.font(NAME)
            font.setBold(True)
            group.setFont(NAME, font)
            for suggestion, page, scale in groups[name]:
                row = QTreeWidgetItem(
                    ["", suggestion.part, suggestion.printed, suggestion.mark]
                )
                row.setFlags(every | Qt.ItemFlag.ItemIsEditable)
                row.setCheckState(
                    NAME, Qt.CheckState.Checked if suggestion.sure else Qt.CheckState.Unchecked
                )
                symbol, lettering = (
                    [round(v * scale) for v in box]
                    for box in (suggestion.item.label.box, suggestion.box)
                )
                picture = _picture(page, symbol, lettering)
                largest = largest.expandedTo(picture.size())
                row.setIcon(NAME, QIcon(picture))
                row.setData(NAME, Qt.ItemDataRole.UserRole, len(self._symbols))
                self._symbols.append(suggestion.item)
                group.addChild(row)
            self.tree.addTopLevelItem(group)
            group.setExpanded(True)
            self._describe(group)
        self.tree.setIconSize(largest)
        header = self.tree.header()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(NAME, QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(NAME, largest.width() + 90)
        self.tree.setColumnWidth(NOTE, 190)
        self.tree.itemChanged.connect(self._changed)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.add_button = buttons.addButton("", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column = QVBoxLayout(self)
        column.addWidget(intro)
        column.addWidget(self.tree)
        column.addWidget(buttons)
        self._count()

    def _groups(self):
        return [self.tree.topLevelItem(n) for n in range(self.tree.topLevelItemCount())]

    def _edit(self, row, column):
        contact = row.parent() and self._symbol(row).label.symbol == "contact"
        if column == MARK and contact or column == (PART if row.parent() else NAME):
            self.tree.editItem(row, column)

    def _kinds(self, group):
        rows = [group.child(n) for n in range(group.childCount())]
        return [self._symbol(row).label.symbol for row in rows]

    def _symbol(self, row):
        return self._symbols[row.data(NAME, Qt.ItemDataRole.UserRole)]

    def _describe(self, group):
        name = group.text(NAME)
        if self.catalog.find(name):
            note = "Already there"
        elif sounds_like_unit(name):
            note = "New unit"
        else:
            note = " ".join(["New", type_for(name, self._kinds(group)).lower()]).strip()
        if (place := group.data(NAME, LOCATION)) and note.startswith("New"):
            note += f", {place.lower()}"
        group.setText(NOTE, note)

    def _changed(self, row, column):
        if row.parent() is None and column == NAME:
            self.tree.blockSignals(True)
            self._describe(row)
            self.tree.blockSignals(False)
        self._count()

    def _count(self):
        total = sum(len(places) for _name, _type, places, _location in self.chosen())
        self.add_button.setText(f"Add {total}")
        self.add_button.setEnabled(total > 0)

    def chosen(self):
        """[(component name, type, [(symbol, part, label)], location)] of the ticked ones."""
        result = []
        for group in self._groups():
            name = group.text(NAME).strip()
            places = [
                (self._symbol(row), row.text(PART).strip(), row.text(MARK).strip())
                for row in (group.child(n) for n in range(group.childCount()))
                if row.checkState(NAME) == Qt.CheckState.Checked
            ]
            if name and places:
                location = group.data(NAME, LOCATION) or ""
                result.append((name, type_for(name, self._kinds(group)), places, location))
        return result
