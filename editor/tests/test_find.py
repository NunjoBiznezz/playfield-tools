import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from test_editing import opened, pick  # noqa: F401  (opened is a fixture)
from test_label_tools import texts

from schematic_editor.find import plain


@pytest.fixture
def finding(opened):  # noqa: F811
    opened._open_find()
    return opened


def look_for(window, text):
    window.find_bar.box.clear()
    QTest.keyClicks(window.find_bar.box, text)
    return window.find_bar.count.text()


def chosen(window):
    return [item.label.text for item in window.view.selected_items()]


def test_plain():
    assert plain(" Gate R.E. ") == "gatere"


def test_find_as_you_type_then_step_through(finding):
    bar = finding.find_bar
    assert bar.box.hasFocus()
    assert look_for(finding, "re") == "1 of 2"  # TILT RE. and RE.
    assert chosen(finding) == ["TILT RE."]
    assert [item.found for item in finding.view.label_items] == [True, True, False]
    QTest.keyClick(bar.box, Qt.Key.Key_Return)
    assert (chosen(finding), bar.count.text()) == (["RE."], "2 of 2")
    QTest.keyClick(bar.box, Qt.Key.Key_Return)  # round to the first
    assert chosen(finding) == ["TILT RE."]
    QTest.keyClick(bar.box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert chosen(finding) == ["RE."]
    assert bar.box.hasFocus()


def test_finds_lookups_and_says_when_there_is_nothing(finding):
    assert look_for(finding, "tiltrelay") == "1 of 1"
    assert chosen(finding) == ["TILT RE."]
    assert look_for(finding, "jnc") == "Not found"  # those are also shortcuts
    assert len(texts(finding)) == 3
    assert look_for(finding, "") == ""


def test_closing_clears_the_marks(finding):
    look_for(finding, "blu")
    QTest.keyClick(finding.find_bar.box, Qt.Key.Key_Escape)
    assert not finding.find_bar.isVisible()
    assert not any(item.found for item in finding.view.label_items)
    assert chosen(finding) == ["BLU-Y"]  # still there to work on
    assert finding.view.hasFocus()


def test_matches_follow_edits_and_tabs(finding, pdf):
    look_for(finding, "re")
    finding.delete_action.trigger()
    assert finding.find_bar.count.text() == "1 found"
    finding.undo_action.trigger()
    assert finding.find_bar.count.text() == "1 of 2"
    finding.open_path(pdf)
    assert finding.find_bar.count.text() == "Not found"
    finding.tabs.setCurrentIndex(0)
    assert finding.find_bar.count.text() == "1 of 2"


def test_join_button(opened):  # noqa: F811
    button = opened.properties.join_button
    pick(opened, 0)
    assert button.isHidden()
    opened.view.select_items([opened.view.label_items[0], opened.view.label_items[2]])
    assert not button.isHidden()
    button.click()
    assert texts(opened) == ["TILT RE. BLU-Y", "RE."]
    assert button.isHidden()


def right_click(window, x, y):
    """At a position in points on page 1. Returns whether a menu was asked for."""
    asked = []
    view = window.view
    view.menu_wanted.disconnect()
    view.menu_wanted.connect(asked.append)
    spot = view.mapFromScene(view.pages[0].mapToScene(x, y))
    QTest.mousePress(view.viewport(), Qt.MouseButton.RightButton, pos=spot)
    event = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, spot, view.viewport().mapToGlobal(spot))
    view.contextMenuEvent(event)
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.RightButton, pos=spot)
    return bool(asked)


@pytest.mark.parametrize("tool", ["Pan", "Select"])
def test_right_click(opened, tool):  # noqa: F811
    opened.tool_actions[tool].trigger()
    assert right_click(opened, 100, 333)
    assert chosen(opened) == ["BLU-Y"]
    assert not opened.join_action.isEnabled()
    # On one of several, they all stay selected.
    opened.view.select_items(opened.view.label_items)
    assert right_click(opened, 100, 333)
    assert len(chosen(opened)) == 3
    assert opened.join_action in opened.label_menu().actions()
    assert not right_click(opened, 400, 600)  # bare paper


def test_menu_opens(opened):  # noqa: F811
    pick(opened, 0)
    opened._label_menu(opened.mapToGlobal(QPoint(50, 50)))
    QTest.qWait(30)
    from PySide6.QtWidgets import QApplication
    menu = QApplication.activePopupWidget()
    assert menu is not None and opened.delete_action in menu.actions()
    menu.close()
