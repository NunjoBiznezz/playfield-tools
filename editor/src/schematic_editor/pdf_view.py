"""The page canvas.

Scene units are PDF points. Each page is drawn from two images: a modest one
of the whole page, and a sharp one of just the visible part, re-rendered when
scrolling or zooming settles. That keeps very large schematics crisp at any
zoom without holding a giant bitmap in memory.
"""

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QUndoCommand, QUndoStack
from PySide6.QtPdf import QPdfDocument, QPdfDocumentRenderOptions
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QLineEdit,
)

from .labels import MAX_TEXT

PAGE_GAP = 18  # points between pages
BASE_PIXELS = 2000  # long edge of the whole-page image
MIN_ZOOM, MAX_ZOOM = 0.02, 32.0
SETTLE_MS = 80
SMALLEST_BOX = 1.5  # points; anything less is a slip of the mouse
READING_ZOOM = 1.3  # used when jumping to a label from a zoomed-out view

# The schematic-ocr browser editor's colours.
LABEL_COLOURS = {
    "sure": QColor("#1f8a4c"),
    "unsure": QColor("#c98a06"),
    "doubtful": QColor("#cc3b2f"),
    "checked": QColor("#2457c5"),
}
SELECTED_COLOUR = QColor("#c2188f")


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
        options = QPdfDocumentRenderOptions()
        options.setScaledSize(full)
        options.setScaledClipRect(clip)
        self.sharp = self.document.render(self.number, clip.size(), options)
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
        x0, y0, x1, y1 = label.box
        self.rect = QRectF(x0, y0, x1 - x0, y1 - y0)
        # The outline is a fixed width on screen, so allow for it when zoomed out.
        self.bounds = self.rect.adjusted(-4, -4, 4, 4)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        # Small boxes go on top, so one inside a larger box can be clicked.
        self.setZValue(-self.rect.width() * self.rect.height())
        self.refresh()
        self.setParentItem(page_item)  # last: this puts it in the scene

    def refresh(self):
        """Call after the label changes."""
        self.setToolTip("\n".join([self.label.text, *self.label.also]))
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
        if not selected:
            # Fade when zoomed out, so the boxes don't hide the drawing.
            zoom = painter.worldTransform().m11()
            colour.setAlphaF(min(1.0, max(0.25, zoom)))
        pen = QPen(colour, 2.5 if selected else 1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        if selected:
            fill = QColor(colour)
            fill.setAlphaF(0.15)
            painter.setBrush(fill)
        painter.drawRect(self.rect)


class ChangeLabels(QUndoCommand):
    """Swap in new records for some labels. `changes` is (LabelItem, record) pairs."""

    def __init__(self, view, text, changes):
        super().__init__(text)
        self.view = view
        self.changes = [(item, item.label.word, word) for item, word in changes]
        self.first = True

    def redo(self):
        self._apply([(item, new) for item, _old, new in self.changes], show=not self.first)
        self.first = False

    def undo(self):
        self._apply([(item, old) for item, old, _new in self.changes], show=True)

    def _apply(self, changes, show):
        for item, word in changes:
            item.label.word = word
            item.refresh()
        self.view.labels_changed.emit()
        if show:  # undo and redo go to what they changed
            self.view.select_items([item for item, _word in changes])


class ReplaceLabels(QUndoCommand):
    """Take some labels off the page and put others on: add, delete and join."""

    def __init__(self, view, text, old=(), new=(), at=None):
        super().__init__(text)
        self.view = view
        self.old, self.new = list(old), list(new)
        self.before = list(view.label_items)
        kept = [item for item in self.before if item not in self.old]
        at = len(kept) if at is None else at
        self.after = kept[:at] + self.new + kept[at:]

    def redo(self):
        self.view.put_items(self.after)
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

    def __init__(self, document: QPdfDocument, path, parent=None):
        super().__init__(parent)
        self.document = document
        document.setParent(self)
        self.path = path
        self.label_file = None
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
        self._labels_shown = True
        self._resume = 0  # where next_to_check goes on from after a delete
        self.label_items = []  # in the order they are saved

        self.setScene(QGraphicsScene(self))
        # Without this Qt keeps an index of where items are. On a Mac, new labels could be
        # missing from it, so they were neither drawn nor clickable until it was rebuilt.
        self.scene().setItemIndexMethod(QGraphicsScene.ItemIndexMethod.NoIndex)
        self.scene().selectionChanged.connect(self._selection_changed)
        self.setBackgroundBrush(QColor("#5b6068"))
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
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
        if not keep_fit:
            self.fit = None
        self._zoom = min(max(zoom, MIN_ZOOM), MAX_ZOOM)
        scale = self._zoom * self.logicalDpiX() / 72
        self.setTransform(self.transform().fromScale(scale, scale))
        self.zoom_changed.emit(self._zoom)
        self._view_moved()

    def zoom_step(self, factor):
        """Zoom from the menu or toolbar, about the middle of the view."""
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.set_zoom(self._zoom * factor)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)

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
        """Pan, Select or Label."""
        self.finish_typing()
        self._end_draft()
        self._tool = name
        mode = QGraphicsView.DragMode
        modes = {"Pan": mode.ScrollHandDrag, "Select": mode.RubberBandDrag, "Label": mode.NoDrag}
        self.setDragMode(modes[name])
        self.setRubberBandSelectionMode(Qt.ItemSelectionMode.ContainsItemShape)
        # In the other tools, a drag that starts on a label must not act on the label.
        self.setInteractive(name == "Select")
        if name == "Label":
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        elif name == "Select":
            self.viewport().unsetCursor()

    # --- labels ---------------------------------------------------------

    def set_label_file(self, label_file):
        self.label_file = label_file
        for item, labels in zip(self.pages, label_file.pages):
            self.label_items += [LabelItem(label, item) for label in labels]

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
        if self.selected_items():
            self._resume = 0
        self.selection_changed.emit()

    def edit_label(self, item, text, also):
        self.undo_stack.push(ChangeLabels(self, "Edit Label", [(item, item.label.edited(text, also))]))

    def mark_checked(self):
        items = [item for item in self.selected_items() if not item.label.checked]
        if items:
            changes = [(item, item.label.marked_checked()) for item in items]
            self.undo_stack.push(ChangeLabels(self, "Mark Checked", changes))

    def next_to_check(self):
        """Go to the next unchecked label after the selected one. False if none is left."""
        selected = self.selected_items()
        start = self.label_items.index(selected[0]) + 1 if selected else self._resume
        for item in self.label_items[start:] + self.label_items[:start]:
            if not item.label.checked:
                if self.zoom < READING_ZOOM / 2:
                    self.set_zoom(READING_ZOOM)
                self.select_items([item])
                self.centerOn(item)
                return True
        return False

    def _click(self, position, modifiers):
        """Select what was clicked. With Shift or Cmd, add it or take it away."""
        item = self.itemAt(position)
        adding = modifiers & (
            Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
        )
        if adding:
            if isinstance(item, LabelItem):
                item.setSelected(not item.isSelected())
        else:
            self.select_items([item] if isinstance(item, LabelItem) else [])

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
        self._entry = QLineEdit(self.viewport())
        self._entry.setMaxLength(MAX_TEXT)
        self._entry.setPlaceholderText("Type the text, then Enter")
        # Enter, or clicking anywhere else. Esc is handled by keyPressEvent.
        self._entry.editingFinished.connect(self.finish_typing)
        self._place_entry()
        self._entry.show()
        self._entry.setFocus()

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
                self.set_zoom(self._zoom * 1.0015**delta)
            event.accept()
        else:
            super().wheelEvent(event)

    def viewportEvent(self, event):
        if (
            event.type() == QEvent.Type.NativeGesture
            and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
        ):
            self.set_zoom(self._zoom * (1 + event.value()))
            return True
        return super().viewportEvent(event)

    def mousePressEvent(self, event):
        self.finish_typing()
        if event.button() == Qt.MouseButton.LeftButton:
            position = event.position().toPoint()
            shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            if self._tool != "Select":
                self._press = position
                if self._tool == "Label":
                    self._start_draft(position)
            elif shift and isinstance(self.itemAt(position), LabelItem):
                self._click(position, event.modifiers())
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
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

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._press = None
            if self._draft is not None:
                self._end_draft()
                self.setFocus()
            else:
                self.scene().clearSelection()
        else:
            super().keyPressEvent(event)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self._draft is not None and self._press is not None:
            self._stretch_draft(event.position().toPoint())
        point = self.mapToScene(event.position().toPoint())
        for item in self.pages:
            if item.sceneBoundingRect().contains(point):
                self.cursor_moved.emit(item.number, item.mapFromScene(point))
                break


def thumbnail(document, number, box=QSize(120, 150)):
    size = document.pagePointSize(number).scaled(box, Qt.AspectRatioMode.KeepAspectRatio)
    return document.render(number, size.toSize().expandedTo(QSize(1, 1)))
