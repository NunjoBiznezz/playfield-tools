import pytest
from PySide6.QtCore import Qt
from test_editing import opened  # noqa: F401  (a fixture)
from test_suggest import label, symbol

from schematic_editor.misreadings import find_misreadings
from schematic_editor.replace import AFTER, PICTURE, ReplaceDialog, replaced
from schematic_ocr.glossary import WILLIAMS, Glossary


@pytest.mark.parametrize("text, wanted, new, after", [
    ("BOLL COUNT UNIT", "Boll", "Ball", "BALL COUNT UNIT"),  # keeps the capitals
    ("Boll Index Re", "Boll", "Ball", "Ball Index Re"),
    ("P-O", "P-", "R-", "R-O"),
    ("No.2 RE", "No 2", "No. 3", "No. 3 RE"),  # full stops and spaces don't matter
    ("B OLL", "BOLL", "BALL", "BALL"),
    ("25C RE", "25C", "25c", "25c RE"),  # found as typed, so replaced as typed
    ("ROLLBOLL", "BOLL", "BALL", "ROLLBOLL"),  # not a whole word
    ("GATE RE.", "x(", "y", "GATE RE."),
    ("GATE RE.", " . ", "y", "GATE RE."),
])
def test_replaced(text, wanted, new, after):
    assert replaced(text, wanted, new) == after


def test_parts_of_words():
    assert replaced("SWITCNES", "TCN", "TCH", whole_words=False) == "SWITCHES"


def found(*texts, **more):
    items = [label(text, 100, 100, ok=False, **more) for text in texts]
    return [(after, sure) for _, after, sure in find_misreadings(items, Glossary(WILLIAMS))]


def test_misreadings():
    assert found("PLAYER PESET RE.", "Boll Index", "TROUGN SW.", "AOVANCE") == [
        ("PLAYER RESET RE.", True), ("Ball Index", True), ("TROUGH SW.", True), ("ADVANCE", True)]
    assert found("RESETRE") == [("RESET RE", True)]
    assert found("P-BLU", "GRSY-W") == [("R-BLU", True), ("GREY-W", True)]


def test_leaves_what_is_right_or_hopeless():
    assert found("BELL", "GATE RE.", "M-29-1100", "GREY-Y", "HICOGO", "B-Y", "No. 2", "2468") == []
    checked = [label("PESET", 100, 100), symbol("coil", 100, 200)]
    assert find_misreadings(checked, Glossary(WILLIAMS)) == []


def test_words_of_checked_labels_are_words():
    items = [label("FOLD", 100, 100 + 20 * n) for n in range(3)] + [label("FOLD", 1, 1, ok=False)]
    assert find_misreadings(items, Glossary(WILLIAMS)) == []
    assert found("FOLD")  # it would be one otherwise


def ask_with(window, change=lambda dialog: None):
    def ask(found, title):
        dialog = ReplaceDialog(window.view.label_file, found, window, title)
        window.dialog = dialog
        change(dialog)
        return dialog.chosen(), dialog.checked.isChecked()
    window.ask_texts = ask


def test_replace_from_the_bar(opened):  # noqa: F811
    view, bar = opened.view, opened.find_bar
    for n, text in enumerate(("BOLL COUNT", "BOLL INDEX", "BOLL RE")):
        view.add_label(0, (300, 300 + 30 * n, 380, 312 + 30 * n), text)
        item = view.label_items[-1]
        item.label.word = {**item.label.word, "ok": False, "src": "ocr", "conf": 50}
    three = view.label_items[-3:]
    opened._open_find(True)
    assert bar.new_row.isVisibleTo(bar)
    bar.box.setText("boll")
    bar.new_box.setText("Ball")

    def change(dialog):
        dialog.table.item(1, PICTURE).setCheckState(Qt.CheckState.Unchecked)
        dialog.table.item(2, AFTER).setText("BALL REL.")
        assert dialog.replace_button.text() == "Replace 2"

    ask_with(opened, change)
    bar.replace_button.click()
    assert [item.label.text for item in three] == ["BALL COUNT", "BOLL INDEX", "BALL REL."]
    assert not any(item.label.checked for item in three)
    view.undo_stack.undo()
    assert three[0].label.text == "BOLL COUNT"
    ask_with(opened, lambda dialog: dialog.checked.setChecked(True))
    bar.replace_button.click()
    assert all(item.label.checked for item in three)
    bar.box.setText("nothing like it")
    opened.dialog = None
    bar.replace_button.click()
    assert opened.dialog is None
    opened._open_find()
    assert not bar.new_row.isVisibleTo(bar)


def test_correct_misreadings_ticks_the_sure_ones(opened):  # noqa: F811
    view = opened.view
    view.label_file.glossary = Glossary(WILLIAMS)
    for n, text in enumerate(("LAYER", "PESET RE")):
        view.add_label(0, (300, 300 + 30 * n, 380, 312 + 30 * n), text)
        item = view.label_items[-1]
        item.label.word = {**item.label.word, "ok": False, "src": "ocr", "conf": 90}
    ask_with(opened)
    opened._correct_misreadings()
    rows = [(opened.dialog.table.item(n, AFTER).text(),
             opened.dialog.table.item(n, PICTURE).checkState() == Qt.CheckState.Checked)
            for n in range(opened.dialog.table.rowCount())]
    assert rows[0] == ("RESET RE", True) and rows[-1] == ("PLAYER", False)
    assert [item.label.text for item in view.label_items[-2:]] == ["LAYER", "RESET RE"]
