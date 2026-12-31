import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from test_editing import opened, pick, words  # noqa: F401  (opened is a fixture)
from test_label_tools import drag
from test_labels import click

# The first label's box is 72, 144 to 216, 180 in points; 200, 400 to 600, 500 in pixels.


@pytest.fixture
def chosen(opened):  # noqa: F811
    opened.tool_actions["Select"].trigger()
    opened.view.set_zoom(2)
    opened.view.centerOn(opened.view.pages[0].mapToScene(144, 162))
    pick(opened, 0)
    return opened


def box(window, number=0):
    return window.view.label_items[number].label.word["box"]


def test_move(chosen, labelled):
    drag(chosen.view, (120, 160), (156, 178))  # 36, 18 points = 100, 50 pixels
    assert box(chosen) == pytest.approx([300, 450, 700, 550], abs=2)
    assert [box(chosen)[2] - box(chosen)[0], box(chosen)[3] - box(chosen)[1]] == [400, 100]
    assert chosen.undo_action.text() == "&Undo Move Box"
    assert chosen.save()
    saved = words(labelled)[0]
    assert (saved["box"], saved["h"], saved["src"]) == (box(chosen), 60, "user")
    chosen.undo_action.trigger()
    assert box(chosen) == [200, 400, 600, 500]
    # The drawn box follows the undo.
    assert chosen.view.label_items[0].rect.left() == pytest.approx(72)


def test_moving_stops_at_the_edge_of_the_page(chosen):
    drag(chosen.view, (120, 160), (-60, 160))
    assert box(chosen) == pytest.approx([0, 400, 400, 500], abs=1)


@pytest.mark.parametrize("tool", ["Pan", "Select"])
@pytest.mark.parametrize("start, end, expected", [
    ((216, 170), (234, 170), [200, 400, 650, 500]),  # right side
    ((72, 144), (90, 126), [250, 350, 600, 500]),  # top left corner
    ((144, 180), (144, 100), [200, 400, 600, 404]),  # bottom, dragged past the top
])
def test_resize(chosen, tool, start, end, expected):
    chosen.tool_actions[tool].trigger()
    drag(chosen.view, start, end)
    assert box(chosen) == pytest.approx(expected, abs=2)
    assert chosen.view.selected_items() == [chosen.view.label_items[0]]


def test_pan_tool_still_pans_from_inside_the_selected_label(chosen):
    chosen.tool_actions["Pan"].trigger()
    before = chosen.view.verticalScrollBar().value()
    drag(chosen.view, (120, 165), (120, 150))
    assert chosen.view.verticalScrollBar().value() > before
    assert chosen.view.undo_stack.isClean()


def test_click_inside_the_selected_label_picks_the_smaller_one(chosen):
    click(chosen.view, 194, 162)
    assert chosen.properties.text.text() == "RE."
    assert chosen.view.undo_stack.isClean()


def test_escape_puts_a_box_back(chosen):
    view = chosen.view
    spot = view.mapFromScene(view.pages[0].mapToScene(120, 160))
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    QTest.mouseMove(view.viewport(), spot + QPoint(40, 40))
    assert view.label_items[0].rect.left() > 80
    QTest.keyClick(view, Qt.Key.Key_Escape)
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=spot + QPoint(40, 40))
    assert view.label_items[0].rect.left() == pytest.approx(72)
    assert view.undo_stack.isClean()


def test_redraw(chosen):
    chosen.redraw_action.trigger()
    drag(chosen.view, (100, 190), (172, 208))
    assert box(chosen) == pytest.approx([278, 528, 478, 578], abs=2)
    assert "h" not in chosen.view.label_items[0].label.word
    assert chosen.properties.text.text() == "TILT RE."
    assert chosen.view._redrawing is None  # only the one drag
    chosen.undo_action.trigger()
    assert chosen.view.label_items[0].label.word["h"] == 60


def test_redraw_can_be_abandoned(chosen):
    chosen.redraw_action.trigger()
    QTest.keyClick(chosen.view, Qt.Key.Key_Escape)
    assert chosen.view._redrawing is None
    chosen.redraw_action.trigger()
    pick(chosen, 2)
    assert chosen.view._redrawing is None
    chosen.redraw_action.trigger()
    drag(chosen.view, (100, 190), (100, 190))
    assert chosen.view.undo_stack.isClean()


def test_turn(chosen):
    direction = chosen.properties.direction
    assert direction.currentText() == "Across"
    chosen.turn_action.trigger()
    assert chosen.view.label_items[0].label.rotation == 270
    assert direction.currentText() == "Up the page"
    chosen.view.select_items(chosen.view.label_items)
    assert direction.currentIndex() == -1  # they differ
    direction.setCurrentIndex(1)
    direction.activated.emit(1)
    assert {item.label.rotation for item in chosen.view.label_items} == {90}
    chosen.undo_action.trigger()
    assert [item.label.rotation for item in chosen.view.label_items] == [270, 90, 0]
