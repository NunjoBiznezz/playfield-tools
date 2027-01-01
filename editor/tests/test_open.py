import os

import pytest
from PySide6.QtCore import QMarginsF, QRect, QSize, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageSize, QPainter, QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QTest

from schematic_editor.pdf_view import render_part


def colour_at(view, page, x, y):
    """Colour on screen at a position given in page points."""
    spot = view.mapFromScene(view.pages[page].mapToScene(x, y))
    image = view.viewport().grab().toImage()
    ratio = image.devicePixelRatio()
    return image.pixelColor(int(spot.x() * ratio), int(spot.y() * ratio)).name()


def settle(view):
    """Wait until the view has finished drawing."""
    QTest.qWait(50)
    for _ in range(100):
        if not view._settle.isActive():
            return
        QTest.qWait(20)
    pytest.fail("the page was never drawn")


def shown(view):
    return view.mapToScene(view.viewport().rect()).boundingRect()


def test_open_fills_the_short_side_of_the_page(window, app, tmp_path, pdf):
    # The tall page fills the window across, starting at the top.
    window.open_path(pdf)
    settle(window.view)
    page = window.view.pages[0].sceneBoundingRect()
    assert page.width() < shown(window.view).width() < page.width() * 1.1
    assert shown(window.view).top() <= page.top()
    assert shown(window.view).height() < page.height()

    # A wide one fills it top to bottom, starting at the left.
    path = tmp_path / "wide.pdf"
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QSizeF(60, 12), QPageSize.Unit.Inch))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    QPainter(writer).end()
    window.open_path(str(path))
    settle(window.view)
    page = window.view.pages[0].sceneBoundingRect()
    assert page.height() < shown(window.view).height() < page.height() * 1.1
    assert shown(window.view).left() <= page.left()
    assert shown(window.view).width() < page.width()


def test_resizing_keeps_your_place(window, pdf):
    window.open_path(pdf)
    view = window.view
    settle(view)
    view.verticalScrollBar().setValue(view.verticalScrollBar().maximum() // 3)
    top = shown(view).top()
    window.docks["Properties"].hide()
    window.resize(1000, 700)
    settle(view)
    assert shown(view).top() == pytest.approx(top, abs=10)
    page = view.pages[0].sceneBoundingRect()
    assert page.width() < shown(view).width() < page.width() * 1.1


def test_fit_page_shows_and_draws_it(window, pdf):
    assert window.open_path(pdf)
    window.fit_page.trigger()
    view = window.view
    settle(view)
    assert len(view.pages) == 2
    assert view.pages[0].size.height() == pytest.approx(4320, abs=1)
    assert shown(view).contains(view.pages[0].sceneBoundingRect())
    assert colour_at(view, 0, 756, 2916) == "#ff0000"
    assert colour_at(view, 0, 300, 300) == "#ffffff"


def test_zoomed_in_drawing_lands_in_the_right_place(window, pdf):
    window.open_path(pdf)
    view = window.view
    view.set_zoom(4)
    view.centerOn(view.pages[0].mapToScene(720, 2880))  # corner of the square
    settle(view)
    assert view.pages[0].sharp is not None
    assert colour_at(view, 0, 723, 2883) == "#ff0000"
    assert colour_at(view, 0, 717, 2877) == "#ffffff"
    # Only the visible part is held, not the whole enlarged page.
    assert view.pages[0].sharp.width() <= view.viewport().width() * view.devicePixelRatioF() + 2


def test_page_navigation_stays_in_step(window, pdf):
    window.open_path(pdf)
    window.page_box.setValue(2)
    settle(window.view)
    assert window.view.page == 1
    assert window.pages_panel.currentRow() == 1
    window._turn_page(-1)
    settle(window.view)
    assert window.page_box.value() == 1


def test_same_file_opens_once_and_is_remembered(window, pdf):
    window.open_path(pdf)
    window.open_path(pdf)
    assert window.tabs.count() == 1
    assert window._recent() == [os.path.realpath(pdf)]
    window.close_tab()
    assert window.view is None
    assert not window.zoom_in.isEnabled()
    window.recent_menu.actions()[0].trigger()
    assert window.tabs.count() == 1


def test_bad_files_are_reported(window, tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_text("not a pdf")
    assert not window.open_path(str(bad))
    assert not window.open_path(str(tmp_path / "missing.pdf"))
    assert len(window.errors) == 2
    assert window.tabs.count() == 0


def test_pan_and_select_tools(window, pdf):
    window.open_path(pdf)
    view = window.view
    assert view.dragMode() == view.DragMode.ScrollHandDrag
    window.tool_actions["Select"].trigger()
    assert view.dragMode() == view.DragMode.RubberBandDrag
    assert not window.tool_actions["Wire"].isEnabled()


def test_keyboard_zoom(window, pdf):
    window.open_path(pdf)
    window.activateWindow()
    QTest.qWait(50)
    before = window.view.zoom
    QTest.keyClick(window, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
    assert window.view.zoom > before


@pytest.mark.parametrize("width, height", [(1700, 1100), (860, 600), (120, 60)])
def test_part_of_a_page_is_drawn_exactly_where_it_belongs(app, tmp_path, width, height):
    """A scan 1,000 x 6,000 pixels with a black square far down it."""
    image = QImage(1000, 6000, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.fillRect(900, 5900, 50, 50, QColor("black"))
    painter.end()
    path = str(tmp_path / "scan.pdf")
    writer = QPdfWriter(path)
    writer.setResolution(100)
    writer.setPageSize(QPageSize(QSizeF(10, 60), QPageSize.Unit.Inch))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    painter = QPainter(writer)
    painter.drawImage(0, 0, image)
    painter.end()
    document = QPdfDocument()
    document.load(path)
    # At three times the size, its corner is at 2700, 17700.
    clip = QRect(2700 - width // 2, 17700 - height // 2, width, height)
    part = render_part(document, 0, QSize(3000, 18000), clip)

    def dark(x, y):
        return part.pixelColor(width // 2 + x, height // 2 + y).lightness() < 128

    assert dark(4, 4)
    assert not dark(-4, 4) and not dark(4, -4)
