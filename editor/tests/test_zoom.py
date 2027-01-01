import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication
from test_editing import opened  # noqa: F401  (a fixture)

COMMAND, PLAIN = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.NoModifier


def wheel(view, at, delta, keys=COMMAND):
    port = view.viewport()
    event = QWheelEvent(
        QPointF(at), port.mapToGlobal(QPointF(at)), QPoint(), QPoint(0, delta),
        Qt.MouseButton.NoButton, keys, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(port, event)
    QApplication.processEvents()


def drift(view, at, delta, times):
    """How far what was under the mouse is from it after zooming, in pixels."""
    point = view.mapToScene(at)
    for _ in range(times):
        wheel(view, at, delta)
    return (view.mapFromScene(point) - at).manhattanLength()


@pytest.mark.parametrize("across, down", [(0.5, 0.5), (0.4, 0.1), (0.6, 0.95), (0.02, 0.02)])
def test_what_is_under_the_mouse_stays(opened, across, down):  # noqa: F811
    view = opened.view
    at = QPoint(int(view.viewport().width() * across), int(view.viewport().height() * down))
    before = view.zoom
    assert drift(view, at, 120, 10) <= 2 and view.zoom > 4 * before
    for _ in range(4):
        wheel(view, at, -120, PLAIN)  # scroll on, with the mouse where it is
    assert drift(view, at, 60, 5) <= 2
    assert drift(view, at, -5, 200) <= 2  # many small steps, as from a trackpad


def test_zoom_from_the_toolbar_keeps_the_middle(opened):  # noqa: F811
    view = opened.view
    view.set_zoom(2)
    view.centerOn(view.pages[0].mapToScene(300, 500))
    middle = view.viewport().rect().center()
    point = view.mapToScene(middle)
    view.zoom_step(1.5)
    assert (view.mapFromScene(point) - middle).manhattanLength() <= 2


def test_fitting_takes_back_the_space_round_the_page(opened):  # noqa: F811
    view = opened.view
    for _ in range(8):
        wheel(view, QPoint(5, 5), -120)
    assert view.sceneRect() != view.scene().sceneRect()
    view.set_fit("page")
    assert view.sceneRect() == view.scene().sceneRect()
