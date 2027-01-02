"""The page canvas.

Scene units are PDF points. Each page is drawn from two images: a modest one
of the whole page, and a sharp one of just the visible part, re-rendered when
scrolling or zooming settles. That keeps very large schematics crisp at any
zoom without holding a giant bitmap in memory.
"""

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
    QUndoCommand,
    QUndoStack,
)
from PySide6.QtPdf import QPdfDocument, QPdfDocumentRenderOptions
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QLineEdit,
)

from .catalog import SYMBOLS
from .grid import Grid, mark_number
from .labels import MAX_TEXT
from .suggest import coil_number_in, is_circle, values

PAGE_GAP = 18  # points between pages
BASE_PIXELS = 2000  # long edge of the whole-page image
MIN_ZOOM, MAX_ZOOM = 0.02, 32.0
SETTLE_MS = 80
DRAWING = ("Label", "Symbol")  # tools that draw a box
GRAB = 6  # pixels either side of a box's edge that take hold of it
SMALLEST_BOX = 1.5  # points; anything less is a slip of the mouse
READING_ZOOM = 1.3  # used when jumping to a label from a zoomed-out view

# The schematic-ocr browser editor's colours.
LABEL_COLOURS = {
    "sure": QColor("#1f8a4c"),
    "unsure": QColor("#c98a06"),
    "doubtful": QColor("#cc3b2f"),
    "checked": QColor("#2457c5"),
    "symbol": QColor("#8a4fd0"),
}
GRID_COLOUR = QColor("#7a4a1e")
NOTE_COLOUR = QColor("#6b7078")
SELECTED_COLOUR = QColor("#c2188f")
FOUND_COLOUR = QColor(255, 214, 0, 115)
LINKED_COLOUR = QColor(0, 170, 190, 90)


def render_part(document, page, full, clip):
    """The part `clip` of a page drawn at the size `full`, both in pixels.

    Qt (6.12, at least) works out its scale from clip.right() - clip.left(), which for a
    QRect is one less than its width. Everything comes out that much too small, measured from
    the top left of the page: a long way down a tall schematic, the drawing was off by several
    pixels from its labels. Asking for one pixel more puts it right. test_open.py checks this,
    and will fail if Qt is ever corrected.
    """
    options = QPdfDocumentRenderOptions()
    options.setScaledSize(full)
    options.setScaledClipRect(clip.adjusted(0, 0, 1, 1))
    return document.render(page, clip.size(), options)


def upright(document, page, box, rotation, scale):
    """Part of a page as a pixmap, turned the way its lettering reads. `box` is in points and
    `scale` is pixels to a point."""
    x0, y0, x1, y1 = (v * scale for v in box)
    full = (document.pagePointSize(page) * scale).toSize()
    clip = QRect(round(x0), round(y0), round(x1 - x0), round(y1 - y0))
    clip &= QRect(0, 0, full.width(), full.height())
    flat = QPixmap(clip.size())
    flat.fill(Qt.GlobalColor.white)
    if not clip.isEmpty():
        painter = QPainter(flat)
        painter.drawImage(0, 0, render_part(document, page, full, clip))
        painter.end()
    return flat.transformed(QTransform().rotate(-rotation))


class PageItem(QGraphicsItem):
    """One page. Overlays belong here as child items, in page points."""

    def __init__(self, document, number):
        super().__init__()
        self.document = document
        self.number = number
        self.size = document.pagePointSize(number)
        self.base = None
        self.sharp = None
        self.sharp_key = None
        self.sharp_rect = QRectF()

    def boundingRect(self):
        return QRectF(QPointF(0, 0), self.size)

    def render_base(self):
        if self.base is None:
            scale = BASE_PIXELS / max(self.size.width(), self.size.height())
            self.base = self.document.render(self.number, (self.size * scale).toSize())
            self.update()

    def render_sharp(self, visible, scale):
        """Render the `visible` part (page points) at `scale` pixels per point."""
        full = (self.size * scale).toSize()
        if max(full.width(), full.height()) <= BASE_PIXELS:
            self.sharp = self.sharp_key = None
            self.update()
            return
        clip = QRectF(visible.topLeft() * scale, visible.size() * scale)
        clip = clip.toAlignedRect() & QRect(0, 0, full.width(), full.height())
        key = (full.width(), full.height(), clip.getRect())
        if clip.isEmpty() or key == self.sharp_key:
            return
        self.sharp = render_part(self.document, self.number, full, clip)
        self.sharp_key = key
        self.sharp_rect = QRectF(
            clip.x() / scale, clip.y() / scale, clip.width() / scale, clip.height() / scale
        )
        self.update()

    def release(self):
        self.base = self.sharp = self.sharp_key = None

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.boundingRect(), Qt.GlobalColor.white)
        if self.base:
            painter.drawImage(self.boundingRect(), self.base)
        if self.sharp:
            # White first: rendered pages can have a transparent background.
            painter.fillRect(self.sharp_rect, Qt.GlobalColor.white)
            painter.drawImage(self.sharp_rect, self.sharp)


class LabelItem(QGraphicsItem):
    """The box round one label."""

    def __init__(self, label, page_item):
        super().__init__()
        self.label = label
        self.found = False  # matches what is being looked for
        self.linked = False  # belongs to the component being shown
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.refresh()
        self.setParentItem(page_item)  # last: this puts it in the scene

    def refresh(self):
        """Call after the label changes."""
        name = SYMBOLS.get(self.label.symbol, self.label.symbol) or self.label.text
        if self.label.mark:
            name += f": {self.label.mark}"
        self.setToolTip("\n".join([name, *self.label.also]))
        x0, y0, x1, y1 = self.label.box
        self.set_rect(QRectF(x0, y0, x1 - x0, y1 - y0))

    def set_rect(self, rect):
        """Where the box is drawn. The label itself is not changed."""
        self.prepareGeometryChange()
        self.rect = rect
        # The outline is a fixed width on screen, so allow for it when zoomed out.
        self.bounds = rect.adjusted(-4, -4, 4, 4)
        # Small boxes go on top, so one inside a larger box can be clicked.
        self.setZValue(-rect.width() * rect.height())
        self.update()

    def boundingRect(self):
        return self.bounds

    def shape(self):
        path = QPainterPath()
        path.addRect(self.rect)
        return path

    def paint(self, painter, option, widget=None):
        selected = self.isSelected()
        colour = QColor(SELECTED_COLOUR if selected else LABEL_COLOURS[self.label.state])
        view = widget.parent() if widget else None
        if not selected and isinstance(view, PdfView) and view.grid_mark(self):
            colour = QColor(GRID_COLOUR)
        elif not selected and self.label.is_note and self.label.checked:
            colour = QColor(NOTE_COLOUR)  # until then, how well it was read matters more
        if not selected:
            # Fade when zoomed out, so the boxes don't hide the drawing.
            zoom = painter.worldTransform().m11()
            colour.setAlphaF(min(1.0, max(0.25, zoom)))
        for marked, fill in ((self.linked, LINKED_COLOUR), (self.found, FOUND_COLOUR)):
            if marked:
                painter.fillRect(self.rect, fill)
        pen = QPen(colour, 2.5 if selected else 1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        if selected:
            fill = QColor(colour)
            fill.setAlphaF(0.15)
            painter.setBrush(fill)
        painter.drawRect(self.rect)


class ChangeLabels(QUndoCommand):
    """Swap in new records for some labels. `changes` is (LabelItem, record) pairs.
    `catalog` and `glossary`, if given, replace the PDF's own in the same step."""

    def __init__(self, view, text, changes, catalog=None, glossary=None):
        super().__init__(text)
        file = view.label_file
        self.old_lists = (file.catalog, file.glossary)
        self.new_lists = (catalog or file.catalog, file.glossary if glossary is None else glossary)
        self.view = view
        self.changes = [(item, item.label.word, word) for item, word in changes]
        self.first = True

    def redo(self):
        self.view.label_file.catalog, self.view.label_file.glossary = self.new_lists
        self._apply([(item, new) for item, _old, new in self.changes], show=not self.first)
        self.first = False

    def undo(self):
        self.view.label_file.catalog, self.view.label_file.glossary = self.old_lists
        self._apply([(item, old) for item, old, _new in self.changes], show=True)

    def _apply(self, changes, show):
        for item, word in changes:
            item.label.word = word
            item.refresh()
        self.view.labels_changed.emit()
        if show and changes:  # undo and redo go to what they changed
            self.view.select_items([item for item, _word in changes])


class ReplaceLabels(QUndoCommand):
    """Take some labels off the page and put others on: add, delete and join."""

    def __init__(self, view, text, old=(), new=(), at=None, select=True):
        super().__init__(text)
        self.select = select  # the new ones, once added
        self.view = view
        self.old, self.new = list(old), list(new)
        self.before = list(view.label_items)
        kept = [item for item in self.before if item not in self.old]
        at = len(kept) if at is None else at
        self.after = kept[:at] + self.new + kept[at:]

    def redo(self):
        self.view.put_items(self.after)
        if self.select:
            self.view.select_items(self.new)

    def undo(self):
        self.view.put_items(self.before)
        self.view.select_items(self.old)


class PdfView(QGraphicsView):
    zoom_changed = Signal(float)
    page_changed = Signal(int)
    cursor_moved = Signal(int, QPointF)  # page number, position in points
    selection_changed = Signal()
    labels_changed = Signal()
    symbol_drawn = Signal(QPoint)  # a box for one, and where on the screen; see finish_symbol
    menu_wanted = Signal(QPoint)  # right-click on a label, in screen coordinates

    def __init__(self, document: QPdfDocument, path, parent=None):
        super().__init__(parent)
        self.document = document
        document.setParent(self)
        self.path = path
        self.label_file = None
        self.locked = False  # opened with a password
        self.notice_hidden = False
        self.undo_stack = QUndoStack(self)
        # "page" shows it all, "width" fills the window across, "fill" fills it in
        # whichever direction the page is short. None once zoomed by hand.
        self.fit = "fill"
        self._placed = False  # until first drawn, sizes are still settling
        self._page = 0
        self._zoom = 1.0
        self._press = None
        self._tool = "Select"
        self._draft = None  # the box being drawn with the Label tool
        self._draft_start = None
        self._entry = None  # where the new label's text is typed
        self._redrawing = None  # the label whose box the next drag replaces
        self._adjusting = None  # (label, side, start, rect) while moving or resizing
        self._adjusted = False
        self._labels_shown = True
        self._resume = 0  # where next_to_check goes on from after a delete
        self.label_items = []  # in the order they are saved
        self._grids = {}  # by page number, until the labels change
        self._numbers = {}  # of coils, by label, also until then
        self.labels_changed.connect(self._grids.clear)
        self.labels_changed.connect(self._numbers.clear)

        self.setScene(QGraphicsScene(self))
        # Without this Qt keeps an index of where items are. On a Mac, new labels could be
        # missing from it, so they were neither drawn nor clickable until it was rebuilt.
        self.scene().setItemIndexMethod(QGraphicsScene.ItemIndexMethod.NoIndex)
        self.scene().selectionChanged.connect(self._selection_changed)
        self.setBackgroundBrush(QColor("#5b6068"))
        self.setMouseTracking(True)
        self.setAcceptDrops(False)  # let the window handle dropped files

        self.pages = []
        widest = max(document.pagePointSize(n).width() for n in range(document.pageCount()))
        y = 0.0
        for number in range(document.pageCount()):
            item = PageItem(document, number)
            item.setPos((widest - item.size.width()) / 2, y)
            self.scene().addItem(item)
            self.pages.append(item)
            y += item.size.height() + PAGE_GAP
        self.scene().setSceneRect(
            self.scene().itemsBoundingRect().adjusted(-PAGE_GAP, -PAGE_GAP, PAGE_GAP, PAGE_GAP)
        )

        self._all = self.scene().sceneRect()
        self._clicked = None  # the label that was last clicked; see _with_handles
        self._held = None  # the scene point zoom_at last kept still

        self._settle = QTimer(self, singleShot=True, interval=SETTLE_MS)
        self._settle.timeout.connect(self.refresh)
        self.horizontalScrollBar().valueChanged.connect(self._view_moved)
        self.verticalScrollBar().valueChanged.connect(self._view_moved)

    # --- zoom -----------------------------------------------------------

    @property
    def zoom(self):
        """1.0 is actual size."""
        return self._zoom

    def set_zoom(self, zoom, keep_fit=False):
        """Zoom about the middle of the view."""
        self.setSceneRect(self._all)
        self._set_scale(zoom, keep_fit)

    def zoom_at(self, zoom, position):
        """Zoom so that what is at `position` in the viewport, such as under the mouse, stays
        there. Qt's AnchorUnderMouse can't be used: it only knows where the mouse is if it
        handles every move itself, and it gives way at the edges of the page."""
        transform = self.viewportTransform()
        point = self._held
        if point is None or (transform.map(point) - position).manhattanLength() > 2:
            point = transform.inverted()[0].map(position)
        self._held = point  # used again next time, or the rounding would add up to a drift
        anchor = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self._set_scale(zoom)
        self.setTransformationAnchor(anchor)
        scale = self.transform().m11()
        left, top = point.x() * scale - position.x(), point.y() * scale - position.y()
        # Scrolling stops at the edge of the scene, so make that reach as far as is needed now.
        size = self.viewport().size()
        shown = QRectF(left - 1, top - 1, size.width() + 2, size.height() + 2)
        shown = QRectF(shown.topLeft() / scale, shown.size() / scale)
        self.setSceneRect(self._all | shown)
        self.horizontalScrollBar().setValue(round(left))
        self.verticalScrollBar().setValue(round(top))

    def _set_scale(self, zoom, keep_fit=False):
        if not keep_fit:
            self.fit = None
        self._zoom = min(max(zoom, MIN_ZOOM), MAX_ZOOM)
        scale = self._zoom * self.logicalDpiX() / 72
        self.setTransform(self.transform().fromScale(scale, scale))
        self.zoom_changed.emit(self._zoom)
        self._view_moved()

    def zoom_step(self, factor):
        """Zoom from the menu or toolbar, about the middle of the view."""
        self.zoom_at(self._zoom * factor, QRectF(self.viewport().rect()).center())

    def set_fit(self, fit):
        self.fit = fit
        self._apply_fit()
        self.go_to_page(self._page)

    def _apply_fit(self):
        page = self.pages[self._page]
        # Allow for a scroll bar, so its appearance doesn't change the fit.
        bar = self.verticalScrollBar().sizeHint().width()
        per_point = self.logicalDpiX() / 72
        across = (self.width() - bar) / (page.size.width() + 2 * PAGE_GAP) / per_point
        down = (self.height() - bar) / (page.size.height() + 2 * PAGE_GAP) / per_point
        zoom = {"page": min(across, down), "width": across, "fill": max(across, down)}[self.fit]
        self.set_zoom(zoom, keep_fit=True)

    # --- pages ----------------------------------------------------------

    @property
    def page(self):
        return self._page

    def go_to_page(self, number):
        item = self.pages[min(max(number, 0), len(self.pages) - 1)]
        shown = self.mapToScene(self.viewport().rect()).boundingRect()
        rect = item.sceneBoundingRect()
        y = rect.center().y()
        if rect.height() > shown.height():
            y = rect.top() - PAGE_GAP / 2 + shown.height() / 2
        x = rect.center().x()
        if self.fit == "fill" and rect.width() > shown.width():
            x = rect.left() - PAGE_GAP / 2 + shown.width() / 2
        self.centerOn(x, y)
        self._set_page(item.number)

    def _set_page(self, number):
        if number != self._page:
            self._page = number
            self.page_changed.emit(number)

    def set_tool(self, name):
        """Pan, Select, Label or Symbol."""
        self.finish_typing()
        self._end_draft()
        self._stop_redraw()
        self._tool = name
        mode = QGraphicsView.DragMode
        modes = {"Pan": mode.ScrollHandDrag, "Select": mode.RubberBandDrag}
        self.setDragMode(modes.get(name, mode.NoDrag))
        self.setRubberBandSelectionMode(Qt.ItemSelectionMode.ContainsItemShape)
        # In the other tools, a drag that starts on a label must not act on the label.
        self.setInteractive(name == "Select")
        self._show_cursor()
        self.viewport().update()  # some tools have no handles

    # --- labels ---------------------------------------------------------

    def set_label_file(self, label_file):
        self.label_file = label_file
        for item, labels in zip(self.pages, label_file.pages):
            self.label_items += [LabelItem(label, item) for label in labels]

    def place_of(self, item):
        """Where on the schematic's own grid a label is, as G-23, or ""."""
        page = item.parentItem()
        return self.place_at(page.number, item.label.box)

    def coil_number(self, item):
        """(the number printed in a coil, such as M-29-1100, what is printed as it was read).
        Both "" if nothing is, or it is no coil."""
        if item.label.symbol != "coil":
            return "", ""
        if item.label not in self._numbers:
            labels = self.label_file.pages[item.parentItem().number]
            self._numbers[item.label] = coil_number_in(item.label.box, labels)
        return self._numbers[item.label]

    def place_at(self, number, box):
        """The same for a box in points on a page."""
        return self._grid(number).place(box) if self.label_file else ""

    def grid_position(self, item):
        """(column, row) of a label as numbers; see Grid.position."""
        return self._grid(item.parentItem().number).position(item.label.box)

    def go_to_square(self, number, column, row):
        """Bring a square of a page's grid to the middle, large enough to read."""
        page = self.pages[number]
        x, y = self._grid(number).middle(column, row)
        if self.zoom < READING_ZOOM / 2:
            self.set_zoom(READING_ZOOM)
        self.centerOn(page.mapToScene(
            page.size.width() / 2 if x is None else x,
            page.size.height() / 2 if y is None else y,
        ))

    def grid_mark(self, item):
        """Column B or Row 8 for a label along the edge that marks the sheet's grid, or ""."""
        return self._grid(item.parentItem().number).name(item.label)

    def set_note(self, items, yes):
        """Say that labels only inform and are no part of the machine, or that they are."""
        changes = [(i, i.label.marking_note(yes)) for i in items if not i.label.symbol]
        text = "Mark as Note" if yes else "Mark as Not a Note"
        self.undo_stack.push(ChangeLabels(self, text, changes))

    def can_mark_grid(self, item):
        """Whether it reads as a grid mark, or is where one should be."""
        reads = mark_number(item.label.text or item.label.mark)
        return bool(reads or self._grid(item.parentItem().number).expected(item.label))

    def set_on_grid(self, items, yes):
        """Say that labels are grid marks, which also corrects what they say, or that they
        are not."""
        changes = [
            (item, item.label.marking_grid(
                yes, self._grid(item.parentItem().number).expected(item.label)))
            for item in items
        ]
        text = "Mark as Grid Mark" if yes else "Mark as Not a Grid Mark"
        self.undo_stack.push(ChangeLabels(self, text, changes))

    def _grid(self, number):
        if number not in self._grids:
            labels, size = self.label_file.pages[number], self.pages[number].size
            self._grids[number] = Grid(labels, size.width(), size.height())
        return self._grids[number]

    def put_items(self, items):
        """Make `items` the labels on show and the ones that will be saved."""
        for item in self.label_items:
            if item not in items:
                item.setVisible(False)  # kept in the scene for undo; also deselects it
        self.label_items = list(items)
        for item in items:
            item.setVisible(self._labels_shown)
        for page, item in enumerate(self.pages):
            self.label_file.pages[page] = [i.label for i in items if i.parentItem() is item]
        self.viewport().update()
        self.labels_changed.emit()

    def add_label(self, page, box, text):
        label = self.label_file.new_label(page, box, text)
        item = LabelItem(label, self.pages[page])
        self.undo_stack.push(ReplaceLabels(self, "Add Label", new=[item]))

    def delete_selected(self):
        items = self.selected_items()
        if items:
            resume = min(self.label_items.index(item) for item in items)
            text = "Delete Label" if len(items) == 1 else "Delete Labels"
            self.undo_stack.push(ReplaceLabels(self, text, old=items))
            self._resume = resume

    def join_problem(self):
        """Why the selected labels can't be joined, or None if they can."""
        items = self.selected_items()
        if len(items) < 2:
            return "Select two or more labels to join"
        if any(item.label.symbol for item in items):
            return "Symbols can't be joined, only labels"
        if len({item.parentItem().number for item in items}) > 1:
            return "Labels on different pages can't be joined"
        if len(" ".join(item.label.text for item in items)) > MAX_TEXT:
            return f"That would be longer than {MAX_TEXT} characters"
        return None

    def join_selected(self):
        items = self.selected_items()
        label = self.label_file.joined_label([item.label for item in items])
        joined = LabelItem(label, items[0].parentItem())
        at = min(self.label_items.index(item) for item in items)
        self.undo_stack.push(ReplaceLabels(self, "Join Labels", old=items, new=[joined], at=at))

    def show_labels(self, on):
        self._labels_shown = on
        for item in self.label_items:
            item.setVisible(on)

    def selected_items(self):
        return self.scene().selectedItems()

    def select_items(self, items):
        """Select labels, bringing the first into view if it is off screen."""
        if set(items) != set(self.selected_items()):
            self.scene().clearSelection()
            for item in items:
                item.setSelected(True)
        if items:
            shown = self.mapToScene(self.viewport().rect()).boundingRect()
            if not shown.intersects(items[0].sceneBoundingRect()):
                self.centerOn(items[0])

    def _selection_changed(self):
        items = self.selected_items()
        if items:
            self._resume = 0
        if self._redrawing is not None and items != [self._redrawing]:
            self._stop_redraw()
        self.viewport().update()  # for the handles, which are drawn over everything
        self.selection_changed.emit()

    def edit_label(self, item, text, also):
        self.undo_stack.push(ChangeLabels(self, "Edit Label", [(item, item.label.edited(text, also))]))

    def replace_texts(self, changes, checked, text="Replace"):
        """Change what many labels say; `changes` is [(item, text)]. They only count as checked
        from then on if `checked`, since there may be more wrong with them."""
        words = []
        for item, new in changes:
            word = item.label.edited(new, item.label.also)
            if not checked and not item.label.checked:
                word = {**item.label.word, "text": new}
            words.append((item, word))
        self.undo_stack.push(ChangeLabels(self, text, words))

    def mark_checked(self):
        items = [item for item in self.selected_items() if self.needs_check(item)]
        if items:
            changes = [
                (item, item.label.marked_checked(bool(self.doubt(item)))) for item in items
            ]
            self.undo_stack.push(ChangeLabels(self, "Mark Checked", changes))

    def doubt(self, item):
        """What is odd about a label that looks like a misread wire color, until somebody has
        said that it is right."""
        label = item.label
        if label.symbol or label.is_note or label.word.get("as_is"):
            return ""
        return self.label_file.glossary.wire_doubt(label.text)

    def needs_check(self, item):
        return not item.label.checked or bool(self.doubt(item))

    def next_to_check(self):
        """Go to the next label to check after the selected one. False if none is left.

        Goes through the unsure and doubtful ones first, and wire colors that are not in the
        color table even if they were checked. Then the rest.
        """
        selected = self.selected_items()
        start = self.label_items.index(selected[0]) + 1 if selected else self._resume
        order = self.label_items[start:] + self.label_items[:start]
        shaky = [
            item for item in order
            if item.label.state in ("unsure", "doubtful") or self.doubt(item)
        ]
        for item in shaky or order:
            if self.needs_check(item):
                self.go_to(item)
                return True
        return False

    def go_to(self, item):
        """Select a label and bring it to the middle, large enough to read."""
        if self.zoom < READING_ZOOM / 2:
            self.set_zoom(READING_ZOOM)
        self.select_items([item])
        self.centerOn(item)

    def mark_linked(self, items, show=False):
        """Shade the places a component appears. With `show`, go to the first if none of
        them can be seen."""
        for item in self.label_items:
            item.linked = item in items
        if show and items:
            shown = self.mapToScene(self.viewport().rect()).boundingRect()
            if not any(shown.intersects(item.sceneBoundingRect()) for item in items):
                self.centerOn(next(item for item in self.label_items if item in items))
        self.viewport().update()

    def mark_found(self, items):
        for item in self.label_items:
            item.found = item in items
        self.viewport().update()

    def _click(self, position, modifiers):
        """Select what was clicked. With Shift or Cmd, add it or take it away."""
        item = self.itemAt(position)
        self._clicked = item if isinstance(item, LabelItem) else None
        self.viewport().update()  # it may have handles now
        adding = modifiers & (
            Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
        )
        if adding:
            if isinstance(item, LabelItem):
                item.setSelected(not item.isSelected())
        else:
            self.select_items([item] if isinstance(item, LabelItem) else [])

    def turn_selected(self, rotation=None):
        """Set which way the selected labels read, or turn them to the next way."""
        following = {0: 270, 270: 90, 90: 180, 180: 0}  # as in the browser editor
        changes = []
        for item in self.selected_items():
            new = following[item.label.rotation] if rotation is None else rotation
            if new != item.label.rotation:
                changes.append((item, item.label.turned(new)))
        if changes:
            self.undo_stack.push(ChangeLabels(self, "Turn Label", changes))

    # --- moving, resizing and redrawing a box ---------------------------

    def _only_selected(self):
        items = self.selected_items()
        return items[0] if len(items) == 1 else None

    def _with_handles(self):
        """The selected box, if it can be resized now. With a tool that draws, only after it was
        clicked: the next box often starts right at the edge of the one just drawn."""
        item = self._only_selected()
        if self._redrawing is not None or (
            self._tool in DRAWING and (item is not self._clicked or self._draft is not None)
        ):
            return None
        return item

    def _on_screen(self, item):
        return QRectF(self.mapFromScene(item.mapRectToScene(item.rect)).boundingRect())

    def _side_at(self, position):
        """The part of the selected box under the mouse: sides such as "n" or "se",
        "move" for the inside, or None. Moving needs the Select tool, so that a drag
        in the Pan tool always pans unless it starts on an edge."""
        item = self._with_handles()
        if item is None:
            return None
        box = self._on_screen(item)
        x, y = position.x(), position.y()
        if not box.adjusted(-GRAB, -GRAB, GRAB, GRAB).contains(x, y):
            return None
        # Inside a small box, leave the middle half free to take hold of.
        across, down = min(GRAB, box.width() / 4), min(GRAB, box.height() / 4)
        side = "n" if y <= box.top() + down else "s" if y >= box.bottom() - down else ""
        side += "w" if x <= box.left() + across else "e" if x >= box.right() - across else ""
        return side or ("move" if self._tool == "Select" else None)

    def _adjust(self, position):
        """Follow the mouse with the box being moved or resized."""
        item, side, start, rect = self._adjusting
        if not self._adjusted and (position - start).manhattanLength() < 3:
            return
        self._adjusted = True
        page = item.parentItem()
        by = self.mapToScene(position) - self.mapToScene(start)
        limits = page.boundingRect()
        if side == "move":
            box = rect.translated(by)
            box.moveLeft(min(max(box.left(), 0), limits.width() - box.width()))
            box.moveTop(min(max(box.top(), 0), limits.height() - box.height()))
        else:
            # Each side stops short of the one opposite.
            left, top, right, bottom = rect.getCoords()
            if "w" in side:
                left = min(max(left + by.x(), 0), right - SMALLEST_BOX)
            if "e" in side:
                right = max(min(right + by.x(), limits.width()), left + SMALLEST_BOX)
            if "n" in side:
                top = min(max(top + by.y(), 0), bottom - SMALLEST_BOX)
            if "s" in side:
                bottom = max(min(bottom + by.y(), limits.height()), top + SMALLEST_BOX)
            box = QRectF(left, top, right - left, bottom - top)
        item.set_rect(box)
        self.viewport().update()

    def _finish_adjusting(self, keep=True):
        (item, side, _start, _rect), self._adjusting = self._adjusting, None
        if self._adjusted and keep:
            self._set_box(item, item.rect, "Move Box" if side == "move" else "Resize Box")
        else:
            item.refresh()
            self.viewport().update()

    def _set_box(self, item, rect, text, redrawn=False):
        page = item.parentItem().number
        word = self.label_file.reboxed(item.label, page, rect.getCoords(), redrawn)
        self.undo_stack.push(ChangeLabels(self, text, [(item, word)]))

    def redraw_selected(self):
        """Make the next drag the selected label's new box."""
        self._redrawing = self._only_selected()
        self._show_cursor()
        self.viewport().update()

    def _stop_redraw(self):
        if self._redrawing is not None:
            self._redrawing = None
            self._end_draft()
            self._show_cursor()
            self.viewport().update()

    def _finish_redraw(self):
        item, box = self._redrawing, self._draft.rect()
        self._stop_redraw()
        if min(box.width(), box.height()) >= SMALLEST_BOX:
            self._set_box(item, box, "Redraw Box", redrawn=True)

    def _show_cursor(self, side=None):
        shapes = Qt.CursorShape
        if self._redrawing is not None or (self._tool in DRAWING and not side):
            shape = shapes.CrossCursor
        elif side == "move":
            shape = shapes.SizeAllCursor
        elif side in ("n", "s"):
            shape = shapes.SizeVerCursor
        elif side in ("w", "e"):
            shape = shapes.SizeHorCursor
        elif side in ("nw", "se"):
            shape = shapes.SizeFDiagCursor
        elif side in ("ne", "sw"):
            shape = shapes.SizeBDiagCursor
        else:
            shape = shapes.OpenHandCursor if self._tool == "Pan" else shapes.ArrowCursor
        if self.viewport().cursor().shape() != shape:
            self.viewport().setCursor(shape)

    def drawForeground(self, painter, rect):
        """Handles on the selected box."""
        item = self._with_handles()
        if item is None:
            return
        box = self._on_screen(item)
        painter.save()
        painter.resetTransform()
        painter.setPen(QPen(SELECTED_COLOUR, 1))
        painter.setBrush(Qt.GlobalColor.white)
        for across in (0, 0.5, 1):
            for down in (0, 0.5, 1):
                # Corners always; the middles of the sides only where there is room.
                roomy = (across != 0.5 or box.width() > 40) and (down != 0.5 or box.height() > 40)
                if (across, down) != (0.5, 0.5) and roomy:
                    x = box.left() + across * box.width()
                    y = box.top() + down * box.height()
                    painter.drawRect(QRectF(x - 3, y - 3, 6, 6))
        painter.restore()

    # --- drawing a new label's box --------------------------------------

    def _start_draft(self, position):
        point = self.mapToScene(position)
        for page in self.pages:
            if page.sceneBoundingRect().contains(point):
                self._draft_start = page.mapFromScene(point)
                self._draft = QGraphicsRectItem(page)
                pen = QPen(SELECTED_COLOUR, 2, Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                self._draft.setPen(pen)
                self._draft.setZValue(1)

    def _stretch_draft(self, position):
        page = self._draft.parentItem()
        end = page.mapFromScene(self.mapToScene(position))
        box = QRectF(self._draft_start, end).normalized() & page.boundingRect()
        self._draft.setRect(box)

    def _end_draft(self):
        entry, self._entry = self._entry, None
        if entry is not None:
            entry.hide()
            entry.deleteLater()
        if self._draft is not None:
            self.scene().removeItem(self._draft)
            self._draft = None

    def _ask_for_text(self):
        """The box is drawn: show somewhere to type, just under it."""
        box = self._draft.rect()
        if min(box.width(), box.height()) < SMALLEST_BOX:
            self._end_draft()
            return
        if self._tool == "Symbol":
            corner = self.mapFromScene(self._draft.sceneBoundingRect().bottomLeft())
            self.symbol_drawn.emit(self.viewport().mapToGlobal(corner))
            return
        self._entry = QLineEdit(self.viewport())
        self._entry.setMaxLength(MAX_TEXT)
        self._entry.setPlaceholderText("Type the text, then Enter")
        # Enter, or clicking anywhere else. Esc is handled by keyPressEvent.
        self._entry.editingFinished.connect(self.finish_typing)
        self._place_entry()
        self._entry.show()
        self._entry.setFocus()

    def finish_symbol(self, kind=None):
        """Make the box just drawn a symbol of this kind, or with none, drop it."""
        if self._draft is None:
            return
        page, box = self._draft.parentItem().number, self._draft.rect().getCoords()
        self._end_draft()
        if kind:
            self.add_symbols([self.label_file.new_symbol(page, box, kind)], [page], select=True)

    def add_symbols(self, labels, pages, select=False):
        """Add symbols in one undo step, each on the page with the number beside it."""
        items = [LabelItem(label, self.pages[page]) for label, page in zip(labels, pages)]
        text = "Add Symbol" if len(items) == 1 else "Add Symbols"
        old = []
        for other in self.label_items:
            for item in items:
                if (item.parentItem() is other.parentItem()
                        and item.rect.contains(other.rect.center())
                        and self._takes_the_place(item, other)):
                    old.append(other)
                    break
        self._mark_contacts(items, old)
        self.undo_stack.push(ReplaceLabels(self, text, old=old, new=items, select=select))

    @staticmethod
    def _takes_the_place(item, other):
        """Whether a new symbol is instead of something that is there. Keeps what that belonged
        to."""
        kind = item.label.symbol
        if kind == "contact":  # a circle that OCR took for an O
            return is_circle(other.label.text)
        if kind != "switch-both" or other.label.symbol not in ("switch-open", "switch-closed"):
            return False
        kept = {k: other.label.word[k] for k in ("component", "part") if k in other.label.word}
        item.label.word = {**kept, **item.label.word}  # the upper half, if both had some
        return True

    def _marks(self, page, contacts, without=()):
        """What is printed beside wiper contacts on a page; see values. The ones that are there
        already are taken into account, so that none gets what belongs to another."""
        there = [item for item in self.label_items if item.parentItem() is page]
        known = [item for item in there if item.label.symbol == "contact"]
        lettering = [
            item.label for item in there if not item.label.symbol and item not in without
        ]
        return values([*known, *contacts], lettering)

    def _mark_contacts(self, items, without):
        """Give new wiper contacts the label that is printed beside them."""
        for page in self.pages:
            new = [i for i in items if i.parentItem() is page and i.label.symbol == "contact"]
            marks = self._marks(page, new, without) if new else {}
            for item in new:
                if id(item) in marks:
                    item.label.word = item.label.with_mark(marks[id(item)])
                    item.refresh()

    def set_mark(self, item, mark):
        self.undo_stack.push(ChangeLabels(self, "Edit Label", [(item, item.label.with_mark(mark))]))

    def make_symbols(self, kind):
        """Turn the selected labels into symbols, where OCR read a drawing as lettering."""
        items = [item for item in self.selected_items() if not item.label.symbol]
        marks = {id(item): item.label.text for item in items if not is_circle(item.label.text)}
        if kind == "contact":
            for page in self.pages:
                circles = [i for i in items if i.parentItem() is page and id(i) not in marks]
                if circles:
                    marks.update(self._marks(page, circles, items))
        changes = [(item, item.label.as_symbol(kind, marks.get(id(item), ""))) for item in items]
        if changes:
            self.undo_stack.push(ChangeLabels(self, "Change to Symbol", changes))

    def set_symbol(self, items, kind):
        """Change what symbols show."""
        changes = [
            (item, {**item.label.word, "symbol": kind})
            for item in items if item.label.symbol and item.label.symbol != kind
        ]
        if changes:
            self.undo_stack.push(ChangeLabels(self, "Change Symbol", changes))

    def _place_entry(self):
        box = self.mapFromScene(self._draft.sceneBoundingRect()).boundingRect()
        width = max(box.width(), 200)
        height = self._entry.sizeHint().height()
        x = min(max(box.left(), 0), self.viewport().width() - width)
        y = box.bottom() + 4
        if y + height > self.viewport().height():
            y = max(box.top() - 4 - height, 0)
        self._entry.setGeometry(x, y, width, height)

    def finish_typing(self):
        """Add the label being typed, if there is one with any text."""
        if self._entry is None:
            return
        text = self._entry.text().strip()
        page, box = self._draft.parentItem().number, self._draft.rect().getCoords()
        had_focus = self._entry.hasFocus()
        self._end_draft()
        if had_focus:
            self.setFocus()
        if text:
            self.add_label(page, box, text)

    # --- drawing --------------------------------------------------------

    def _view_moved(self):
        if self._entry is not None:
            self._place_entry()
        self._settle.start()

    def refresh(self):
        """Render what is on screen, and free pages far from it."""
        self._placed = True
        shown = self.mapToScene(self.viewport().rect()).boundingRect()
        scale = self.transform().m11() * self.devicePixelRatioF()
        nearby = shown.adjusted(0, -shown.height(), 0, shown.height())
        best, best_height = self._page, 0
        for item in self.pages:
            rect = item.sceneBoundingRect()
            visible = rect & shown
            if not visible.isEmpty():
                item.render_base()
                item.render_sharp(item.mapRectFromScene(visible), scale)
                if visible.height() > best_height + 1:
                    best, best_height = item.number, visible.height()
            elif not rect.intersects(nearby):
                item.release()
        # Stay on the chosen page while it is as visible as any other.
        current = self.pages[self._page].sceneBoundingRect() & shown
        if current.height() + 1 < best_height:
            self._set_page(best)

    # --- events ---------------------------------------------------------

    def resizeEvent(self, event):
        corner = self.mapToScene(0, 0)
        super().resizeEvent(event)
        if self.fit:
            page = self._page
            self._apply_fit()
            if self.fit == "page" or not self._placed:
                self.go_to_page(page)
            else:  # stay at the same place on the page
                shown = self.mapToScene(self.viewport().rect()).boundingRect()
                self.centerOn(corner.x() + shown.width() / 2, corner.y() + shown.height() / 2)
        self._view_moved()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:  # Cmd on a Mac
            delta = event.angleDelta().y() or event.pixelDelta().y()
            if delta:
                self.zoom_at(self._zoom * 1.0015**delta, event.position())
            event.accept()
        else:
            super().wheelEvent(event)

    def viewportEvent(self, event):
        if (
            event.type() == QEvent.Type.NativeGesture
            and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
        ):
            self.zoom_at(self._zoom * (1 + event.value()), event.position())
            return True
        return super().viewportEvent(event)

    def mousePressEvent(self, event):
        self.finish_typing()
        if event.button() == Qt.MouseButton.RightButton:
            return  # Qt would clear the selection; contextMenuEvent does the rest
        if event.button() == Qt.MouseButton.LeftButton:
            position = event.position().toPoint()
            shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            if self._redrawing is not None:
                self._start_draft(position)
                if self._draft and self._draft.parentItem() is not self._redrawing.parentItem():
                    self._end_draft()  # a label stays on its own page
                return
            side = None if event.modifiers() else self._side_at(position)
            if side:
                item = self._only_selected()
                self._adjusting = (item, side, position, QRectF(item.rect))
                self._adjusted = False
                return
            if self._tool != "Select":
                self._press = position
                if self._tool in DRAWING:
                    self._start_draft(position)
            elif shift and isinstance(self.itemAt(position), LabelItem):
                self._click(position, event.modifiers())
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._adjusting is not None:
            position = event.position().toPoint()
            self._adjust(position)
            clicked = not self._adjusted
            self._finish_adjusting()
            if clicked:
                self._click(position, event.modifiers())
            return
        if event.button() == Qt.MouseButton.LeftButton and self._redrawing is not None:
            if self._draft is not None:
                self._stretch_draft(event.position().toPoint())
                self._finish_redraw()
            return
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self._press is not None:
            position, start = event.position().toPoint(), self._press
            self._press = None
            if (position - start).manhattanLength() < QApplication.startDragDistance():
                self._end_draft()
                self._click(position, event.modifiers())
            elif self._draft is not None:
                self._stretch_draft(position)
                self._ask_for_text()

    def contextMenuEvent(self, event):
        item = self.itemAt(event.pos())
        busy = self._draft or self._redrawing or self._adjusting
        if busy or not isinstance(item, LabelItem):
            return
        if not item.isSelected():  # on one of several selected, keep them all
            self.select_items([item])
        self.menu_wanted.emit(event.globalPos())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._press = None
            if self._adjusting is not None:
                self._finish_adjusting(keep=False)
            elif self._redrawing is not None:
                self._stop_redraw()
            elif self._draft is not None:
                self._end_draft()
                self.setFocus()
            else:
                self.scene().clearSelection()
        else:
            super().keyPressEvent(event)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        position = event.position().toPoint()
        if self._adjusting is not None:
            self._adjust(position)
        elif self._draft is not None and event.buttons() and self._entry is None:
            self._stretch_draft(position)
        elif not event.buttons():
            self._show_cursor(self._side_at(position))
        point = self.mapToScene(event.position().toPoint())
        for item in self.pages:
            if item.sceneBoundingRect().contains(point):
                self.cursor_moved.emit(item.number, item.mapFromScene(point))
                break


def thumbnail(document, number, box=QSize(120, 150)):
    size = document.pagePointSize(number).scaled(box, Qt.AspectRatioMode.KeepAspectRatio)
    return document.render(number, size.toSize().expandedTo(QSize(1, 1)))
