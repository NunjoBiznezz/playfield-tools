import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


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


def test_open_fits_the_page_and_draws_it(window, pdf):
    assert window.open_path(pdf)
    view = window.view
    settle(view)
    assert len(view.pages) == 2
    assert view.pages[0].size.height() == pytest.approx(4320, abs=1)
    shown = view.mapToScene(view.viewport().rect()).boundingRect()
    assert shown.contains(view.pages[0].sceneBoundingRect())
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
    assert view.dragMode() == view.DragMode.NoDrag
    assert not window.tool_actions["Wire"].isEnabled()


def test_keyboard_zoom(window, pdf):
    window.open_path(pdf)
    window.activateWindow()
    QTest.qWait(50)
    before = window.view.zoom
    QTest.keyClick(window, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
    assert window.view.zoom > before
