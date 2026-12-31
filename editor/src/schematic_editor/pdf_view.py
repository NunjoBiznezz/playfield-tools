"""The page canvas.

Scene units are PDF points. Each page is drawn from two images: a modest one
of the whole page, and a sharp one of just the visible part, re-rendered when
scrolling or zooming settles. That keeps very large schematics crisp at any
zoom without holding a giant bitmap in memory.
"""

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QUndoCommand, QUndoStack
from PySide6.QtPdf import QPdfDocument, QPdfDocumentRenderOptions
from PySide6.QtWidgets import QApplication, QGraphicsItem, QGraphicsScene, QGraphicsView

PAGE_GAP = 18  # points between pages
BASE_PIXELS = 2000  # long edge of the whole-page image
MIN_ZOOM, MAX_ZOOM = 0.02, 32.0
SETTLE_MS = 80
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
        super().__init__(page_item)
        self.label = label
        x0, y0, x1, y1 = label.box
        self.rect = QRectF(x0, y0, x1 - x0, y1 - y0)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        # Small boxes go on top, so one inside a larger box can be clicked.
        self.setZValue(-self.rect.width() * self.rect.height())
        self.refresh()

    def refresh(self):
        """Call after the label changes."""
        self.setToolTip("\n".join([self.label.text, *self.label.also]))
        self.update()

    def boundingRect(self):
        # The outline is a fixed width on screen, so allow for it when zoomed out.
        return self.rect.adjusted(-4, -4, 4, 4)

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
        self.label_items = []

        self.setScene(QGraphicsScene(self))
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

    def set_pan(self, on):
        mode = QGraphicsView.DragMode
        self.setDragMode(mode.ScrollHandDrag if on else mode.NoDrag)
        # While panning, a drag that starts on a label must still pan.
        self.setInteractive(not on)

    # --- labels ---------------------------------------------------------

    def set_label_file(self, label_file):
        self.label_file = label_file
        for item, labels in zip(self.pages, label_file.pages):
            self.label_items += [LabelItem(label, item) for label in labels]

    def show_labels(self, on):
        for item in self.label_items:
            item.setVisible(on)

    def selected_items(self):
        return self.scene().selectedItems()

    def select_items(self, items):
        """Select labels, bringing the first into view if it isn't already."""
        if set(items) != set(self.selected_items()):
            self.scene().clearSelection()
            for item in items:
                item.setSelected(True)
        if items:
            shown = self.mapToScene(self.viewport().rect()).boundingRect()
            if not shown.contains(items[0].sceneBoundingRect()):
                self.centerOn(items[0])

    def _selection_changed(self):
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
        start = self.label_items.index(selected[0]) + 1 if selected else 0
        for item in self.label_items[start:] + self.label_items[:start]:
            if not item.label.checked:
                if self.zoom < READING_ZOOM / 2:
                    self.set_zoom(READING_ZOOM)
                self.select_items([item])
                self.centerOn(item)
                return True
        return False

    def _click(self, position):
        """Select what was clicked with the Pan tool."""
        self.scene().clearSelection()
        item = self.itemAt(position)
        if isinstance(item, LabelItem):
            item.setSelected(True)

    # --- drawing --------------------------------------------------------

    def _view_moved(self):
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
        if event.button() == Qt.MouseButton.LeftButton and not self.isInteractive():
            self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self._press is not None:
            position, start = event.position().toPoint(), self._press
            self._press = None
            if (position - start).manhattanLength() < QApplication.startDragDistance():
                self._click(position)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        point = self.mapToScene(event.position().toPoint())
        for item in self.pages:
            if item.sceneBoundingRect().contains(point):
                self.cursor_moved.emit(item.number, item.mapFromScene(point))
                break


def thumbnail(document, number, box=QSize(120, 150)):
    size = document.pagePointSize(number).scaled(box, Qt.AspectRatioMode.KeepAspectRatio)
    return document.render(number, size.toSize().expandedTo(QSize(1, 1)))
