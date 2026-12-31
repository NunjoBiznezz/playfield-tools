import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from test_editing import opened, pick, words  # noqa: F401  (opened is a fixture)
from test_labels import click

from schematic_editor.labels import LabelFile

LEFT = Qt.MouseButton.LeftButton


def texts(window):
    return [item.label.text for item in window.view.label_items]


def drag(view, start, end):
    """Drag between two positions, in points on page 1."""
    a, b = (view.mapFromScene(view.pages[0].mapToScene(*point)) for point in (start, end))
    QTest.mousePress(view.viewport(), LEFT, pos=a)
    QTest.mouseMove(view.viewport(), (a + b) / 2)
    QTest.mouseMove(view.viewport(), b)
    QTest.mouseRelease(view.viewport(), LEFT, pos=b)
    QTest.qWait(20)


def word(text, box, **more):
    return {"text": text, "conf": 90, "r": 0, "box": box, "src": "ocr", **more}


def test_draw_a_new_label(opened, labelled):
    opened.ask_label_text = lambda: " KNOCKER "
    opened.tool_actions["Label"].trigger()
    drag(opened.view, (300, 200), (400, 230))
    assert texts(opened) == ["TILT RE.", "RE.", "BLU-Y", "KNOCKER"]
    assert opened.properties.text.text() == "KNOCKER"
    assert opened.save()
    new = words(labelled)[-1]
    assert (new["src"], new["r"], new["ok"]) == ("user", 0, True)
    assert new["box"] == pytest.approx([833, 556, 1111, 639], abs=5)  # points * 200 / 72
    opened.undo_action.trigger()
    assert texts(opened) == ["TILT RE.", "RE.", "BLU-Y"]
    assert opened.save()
    assert len(words(labelled)) == 3


def test_new_label_can_be_abandoned(opened):
    opened.ask_label_text = lambda: ""
    opened.tool_actions["Label"].trigger()
    drag(opened.view, (300, 200), (400, 230))
    drag(opened.view, (300, 200), (301, 200))
    assert opened.view.undo_stack.isClean()
    assert opened.view._draft is None
    # A plain click still selects.
    click(opened.view, 100, 160)
    assert opened.properties.text.text() == "TILT RE."


def test_new_sideways_label_reads_like_the_others(labelled):
    file = LabelFile(labelled)  # its one sideways label reads at 90
    assert file.new_label(0, (10, 10, 20, 60), "X").word["r"] == 90
    file.pages[0].clear()
    assert file.new_label(0, (10, 10, 20, 60), "X").word["r"] == 270
    # Kept on the page.
    assert file.new_label(0, (-5, 10, 9999, 30), "X").word["box"] == [0, 28, 2000, 83]


def test_delete_and_undo(opened, labelled):
    view = opened.view
    view.select_items(view.label_items[:2])
    opened.view.setFocus()
    QTest.keyClick(opened, Qt.Key.Key_Backspace)
    assert texts(opened) == ["BLU-Y"]
    assert opened.properties.text.text() == ""
    assert not opened.delete_action.isEnabled()
    assert opened.save()
    assert [w["text"] for w in words(labelled)] == ["BLU-Y"]
    opened.undo_action.trigger()
    assert texts(opened) == ["TILT RE.", "RE.", "BLU-Y"]
    assert len(view.selected_items()) == 2
    opened.redo_action.trigger()
    assert texts(opened) == ["BLU-Y"]


def test_backspace_while_typing_only_edits_the_text(opened):
    pick(opened, 0)
    opened.properties.text.setFocus()
    opened.properties.text.end(False)
    QTest.keyClick(opened.properties.text, Qt.Key.Key_Backspace)
    QTest.keyClicks(opened.properties.text, "j")
    assert opened.properties.text.text() == "TILT REj"
    assert len(texts(opened)) == 3


def test_deleting_while_checking_carries_on(opened):
    opened.next_action.trigger()
    assert opened.properties.text.text() == "RE."
    opened.delete_action.trigger()
    opened.next_action.trigger()
    assert opened.properties.text.text() == "BLU-Y"


def test_deleted_labels_stay_gone_when_labels_are_shown_again(opened):
    pick(opened, 0)
    gone = opened.view.label_items[0]
    opened.delete_action.trigger()
    opened.show_labels.trigger()
    opened.show_labels.trigger()
    assert not gone.isVisible()


def test_join_two_lines(labelled):
    file = LabelFile(labelled)
    parts = [
        word("BK.", [170, 142, 220, 162], also=["BREAK"], conf=70),
        word("ZERO", [100, 140, 160, 160], also=["0", "BREAK"]),
        word("UNIT", [165, 111, 230, 131]),
        word("R.P.", [110, 110, 160, 130]),
    ]
    joined = file.joined_label([file._label(part) for part in parts]).word
    assert joined == {
        "text": "R.P. UNIT ZERO BK.", "conf": 70, "r": 0, "box": [100, 110, 230, 162],
        "src": "user", "ok": True, "h": 20, "also": ["0", "BREAK"],
    }


@pytest.mark.parametrize("rotation, order", [(90, "ONE TWO"), (270, "TWO ONE")])
def test_join_sideways(labelled, rotation, order):
    file = LabelFile(labelled)
    parts = [
        word("TWO", [100, 200, 120, 260], r=rotation),
        word("ONE", [100, 130, 120, 190], r=rotation),
    ]
    assert file.joined_label([file._label(part) for part in parts]).text == order


def test_join_selected_and_undo(opened, labelled):
    view = opened.view
    opened.tool_actions["Select"].trigger()
    assert not opened.join_action.isEnabled()
    pick(opened, 0)
    spot = view.mapFromScene(view.pages[0].mapToScene(100, 333))
    QTest.mouseClick(view.viewport(), LEFT, Qt.KeyboardModifier.ShiftModifier, spot)
    assert len(view.selected_items()) == 2
    QTest.keyClick(opened, Qt.Key.Key_J)
    assert texts(opened) == ["TILT RE. BLU-Y", "RE."]
    assert opened.save()
    assert words(labelled)[0]["also"] == ["TILT RELAY"]
    opened.undo_action.trigger()
    assert texts(opened) == ["TILT RE.", "RE.", "BLU-Y"]


def test_drag_round_labels_selects_them(opened):
    opened.tool_actions["Select"].trigger()
    drag(opened.view, (60, 130), (230, 350))
    assert len(opened.view.selected_items()) == 3
    drag(opened.view, (60, 130), (230, 200))
    assert len(opened.view.selected_items()) == 2


def test_label_tool_needs_labels(opened, pdf):
    opened.tool_actions["Label"].trigger()
    opened.open_path(pdf)
    assert not opened.tool_actions["Label"].isEnabled()
    assert opened.tool_actions["Pan"].isChecked()
    opened.tabs.setCurrentIndex(0)
    assert opened.tool_actions["Label"].isEnabled()


def test_escape_deselects(opened):
    pick(opened, 0)
    opened.view.setFocus()
    QTest.keyClick(opened.view, Qt.Key.Key_Escape)
    assert opened.view.selected_items() == []
