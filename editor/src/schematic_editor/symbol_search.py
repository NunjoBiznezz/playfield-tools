"""Find Similar: looking for symbols in the background, and checking what was found."""

from PySide6.QtCore import QSize, Qt, QThread, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
)

from .catalog import SYMBOLS
from .find_symbols import LIKELY, find_similar, split
from .suggest import is_circle, is_short

OPPOSITE = {"switch-open": "switch-closed", "switch-closed": "switch-open"}
AROUND = 26  # pixels of the page shown round each find


def _overlap(a, b):
    across = min(a[2], b[2]) - max(a[0], b[0])
    down = min(a[3], b[3]) - max(a[1], b[1])
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return max(0, across) * max(0, down) / max(1, smaller)


def search(image, samples, kind, known):
    """[(box, kind, score, turned)] of symbols like the samples that are not `known` yet.
    All boxes are in pixels of the page image."""
    matches = find_similar(image, samples)
    if kind in OPPOSITE:
        split(image, matches)
    # The samples say which of two kinds is which.
    there = [m.variant for m in matches if any(_overlap(m.box, s) > 0.5 for s in samples)]
    flipped = sum(there) * 2 > len(there)
    return [
        (m.box, kind if m.variant == flipped else OPPOSITE.get(kind, kind), m.score, m.turned)
        for m in matches
        if all(_overlap(m.box, box) < 0.3 for box in known)
    ]


def in_lettering(box, labels):
    """Whether a find, in pixels, is part of a label: the O of a name, or the 9 in a lamp.
    Not if the label is a lone O, which is how OCR reads a drawn circle, or is a number that
    is printed up against it."""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    for label in labels:
        x0, y0, x1, y1 = label.word["box"]
        if label.symbol or is_circle(label.text) or not (x0 <= x <= x1 and y0 <= y <= y1):
            continue
        across, down = abs(x0 + x1 - 2 * x) / 2, abs(y0 + y1 - 2 * y) / 2
        apart = across > 0.25 * (box[2] - box[0]) or down > 0.25 * (box[3] - box[1])
        if not (is_short(label.text) and apart):
            return True
    return False


class Search(QThread):
    """A search in the background. `found` or `problem` is there once it has finished."""

    def __init__(self, view, page, image, samples, kind, known, parent=None):
        super().__init__(parent)
        self.view, self.page, self.image = view, page, image
        self._ask = (samples, kind, known)
        self.kind = kind
        self.found, self.problem = [], ""

    def run(self):
        try:
            self.found = search(self.image, *self._ask)
        except Exception as error:  # a thread has nobody else to tell
            self.problem = f"{type(error).__name__}: {error}"


def _picture(whole, box):
    x0, y0, x1, y1 = box
    part = whole.copy(x0 - AROUND, y0 - AROUND, x1 - x0 + 2 * AROUND, y1 - y0 + 2 * AROUND)
    picture = QPixmap(part.size())
    picture.fill(Qt.GlobalColor.white)
    painter = QPainter(picture)
    # Outside the page, copy gives black.
    page = whole.rect().translated(AROUND - x0, AROUND - y0)
    painter.setClipRect(page)
    painter.drawImage(0, 0, part)
    painter.setPen(QPen(QColor("#c2188f"), 1))
    painter.drawRect(AROUND - 2, AROUND - 2, x1 - x0 + 3, y1 - y0 + 3)
    painter.end()
    return picture


class SymbolReview(QDialog):
    """Pictures of what was found, a tab for each kind, the least certain first."""

    def __init__(self, image, found, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Check What Was Found")
        self.resize(900, 640)
        intro = QLabel(
            "Ticked ones are added. They go from the least to the most certain, and each list "
            "opens where the doubtful ones end, so check above and below that. Double-click a "
            "picture to tick or untick it.",
            wordWrap=True,
        )
        height, width = image.shape
        whole = QImage(image.tobytes(), width, height, width, QImage.Format.Format_Grayscale8)
        self.found = found
        self.tabs = QTabWidget()
        self.lists = {}
        kinds = [kind for kind in SYMBOLS if any(f[1] == kind for f in found)]
        for kind in list(kinds):
            if OPPOSITE.get(kind, kind) not in kinds:
                kinds.append(OPPOSITE[kind])
        largest = QSize(0, 0)
        for kind in kinds:
            grid = QListWidget()
            grid.setViewMode(QListView.ViewMode.IconMode)
            grid.setResizeMode(QListView.ResizeMode.Adjust)
            grid.setMovement(QListView.Movement.Static)
            grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            grid.setSpacing(6)
            grid.itemChanged.connect(lambda _item: self._count())
            grid.itemDoubleClicked.connect(self._turn_over)
            self.lists[kind] = grid
            self.tabs.addTab(grid, "")
        for n in sorted(range(len(found)), key=lambda n: found[n][2]):
            box, kind, score, _turned = found[n]
            picture = _picture(whole, box)
            largest = largest.expandedTo(picture.size())
            item = QListWidgetItem(QIcon(picture), "")
            item.setData(Qt.ItemDataRole.UserRole, n)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                          | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if score >= LIKELY else Qt.CheckState.Unchecked)
            self.lists[kind].addItem(item)
        self._starts = {}  # where to open each list, until it has been shown
        for grid in self.lists.values():
            grid.setIconSize(largest)
            self._starts[grid] = next(iter(self._ticked(grid)), None)
        tick, untick = QPushButton("Tick Selected"), QPushButton("Untick Selected")
        tick.clicked.connect(lambda: self._set(Qt.CheckState.Checked))
        untick.clicked.connect(lambda: self._set(Qt.CheckState.Unchecked))
        self.move_button = QPushButton()
        self.move_button.clicked.connect(self.move_selected)
        self.move_button.setVisible(len(kinds) > 1)
        self.tabs.currentChanged.connect(self._shown)
        row = QHBoxLayout()
        for button in (tick, untick, self.move_button):
            row.addWidget(button)
        row.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.add_button = buttons.addButton("", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column = QVBoxLayout(self)
        column.addWidget(intro)
        column.addWidget(self.tabs)
        column.addLayout(row)
        column.addWidget(buttons)
        self._count()

    def showEvent(self, event):
        super().showEvent(event)
        self._shown()

    def _shown(self, _index=None):
        self._count()
        # A list only knows where its pictures are once it has been laid out.
        QTimer.singleShot(0, self, self._go_to_start)

    def _go_to_start(self):
        grid = self.tabs.currentWidget()
        start = self._starts.pop(grid, None)
        if start is not None:
            grid.scrollToItem(start, QAbstractItemView.ScrollHint.PositionAtCenter)

    @staticmethod
    def _turn_over(item):
        ticked = item.checkState() == Qt.CheckState.Checked
        item.setCheckState(Qt.CheckState.Unchecked if ticked else Qt.CheckState.Checked)

    def _ticked(self, grid):
        items = [grid.item(row) for row in range(grid.count())]
        return [item for item in items if item.checkState() == Qt.CheckState.Checked]

    def _count(self):
        total = 0
        for index, (kind, grid) in enumerate(self.lists.items()):
            ticked = len(self._ticked(grid))
            total += ticked
            self.tabs.setTabText(index, f"{SYMBOLS[kind]} ({ticked} of {grid.count()})")
        self.add_button.setText(f"Add {total}")
        self.add_button.setEnabled(total > 0)
        here = list(self.lists)[self.tabs.currentIndex()]
        self.move_button.setText(f"Move Selected to {SYMBOLS[OPPOSITE.get(here, here)]}")

    def _set(self, state):
        for item in self.tabs.currentWidget().selectedItems():
            item.setCheckState(state)

    def move_selected(self):
        here = list(self.lists)[self.tabs.currentIndex()]
        grid, other = self.lists[here], self.lists[OPPOSITE[here]]
        for item in grid.selectedItems():
            other.insertItem(0, grid.takeItem(grid.row(item)))
        self._count()

    def chosen(self):
        """[(box, kind, turned)] of the ticked ones."""
        result = []
        for kind, grid in self.lists.items():
            for item in self._ticked(grid):
                box, _, _, turned = self.found[item.data(Qt.ItemDataRole.UserRole)]
                result.append((box, kind, turned))
        return result
