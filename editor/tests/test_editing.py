import os
from pathlib import Path

import pikepdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from schematic_editor import labels
from schematic_editor.labels import LabelFile
from schematic_ocr.pdfdata import read_pdf


@pytest.fixture
def opened(window, labelled):
    window.open_path(labelled)
    window.activateWindow()
    QTest.qWait(30)
    return window


def words(path):
    return read_pdf(path)[0]["pages"][0]["words"]


def pick(window, number):
    window.view.select_items([window.view.label_items[number]])


def retype(window, text):
    window.properties.text.setFocus()
    window.properties.text.selectAll()
    QTest.keyClicks(window.properties.text, text)


def test_edit_save_and_reopen(opened, labelled):
    before = words(labelled)
    pick(opened, 1)
    retype(opened, "RELAY 2")
    QTest.keyClick(opened.properties.text, Qt.Key.Key_Return)
    assert opened.tabs.tabText(0).startswith("* ")
    opened.properties.also.setPlainText("Two, Second\nTwo")
    assert opened.save()  # keeps what was typed but not yet applied
    assert not opened.tabs.tabText(0).startswith("*")

    after = words(labelled)
    assert after[1] == {**before[1], "text": "RELAY 2", "also": ["Two", "Second"],
                        "src": "user", "ok": True}
    assert [after[0], after[2]] == [before[0], before[2]]
    # The search text in the page itself was rebuilt too.
    from pypdf import PdfReader
    assert "RELAY 2" in PdfReader(labelled).pages[0].extract_text()
    # And a second save works, since our own save doesn't count as a change.
    pick(opened, 2)
    opened._mark_checked()
    assert opened.save()
    assert words(labelled)[2]["ok"] is True


def test_undo_and_redo(opened):
    item = opened.view.label_items[0]
    original = item.label.word
    pick(opened, 0)
    retype(opened, "TILT")
    opened.view.setFocus()
    assert item.label.text == "TILT"
    pick(opened, 2)
    opened.undo_action.trigger()
    assert item.label.word == original
    assert opened.view.selected_items() == [item]  # shows what was undone
    assert opened.properties.text.text() == "TILT RE."
    assert opened.view.undo_stack.isClean()
    opened.redo_action.trigger()
    assert item.label.text == "TILT"


def test_choosing_another_label_keeps_typing_on_the_right_one(opened):
    pick(opened, 0)
    retype(opened, "FIRST")
    pick(opened, 2)
    assert [i.label.text for i in opened.view.label_items] == ["FIRST", "RE.", "BLU-Y"]
    assert opened.properties.text.text() == "BLU-Y"


def test_looking_changes_nothing(opened):
    for number in range(3):
        pick(opened, number)
        opened.properties.text.setFocus()
        opened.properties.also.setFocus()
        opened.view.setFocus()
    assert opened.view.undo_stack.isClean()


def test_blank_text_is_refused(opened):
    pick(opened, 0)
    opened.properties.text.setText("  ")
    opened.properties.commit()
    assert opened.properties.text.text() == "TILT RE."
    assert opened.view.undo_stack.isClean()


def test_checking_round(opened):
    opened.next_action.trigger()
    assert opened.properties.text.text() == "RE."
    opened.check_action.trigger()
    opened.next_action.trigger()
    assert opened.properties.text.text() == "BLU-Y"
    opened.check_action.trigger()
    assert not opened.view.next_to_check()


def test_save_refuses_if_the_file_changed(opened, labelled, tmp_path):
    pick(opened, 1)
    opened._mark_checked()
    changed = Path(labelled).read_bytes() + b"\n"
    Path(labelled).write_bytes(changed)
    assert not opened.save()
    assert Path(labelled).read_bytes() == changed
    assert not opened.view.undo_stack.isClean()
    # Save As still rescues the edits, and the tab moves to the new file.
    other = os.path.realpath(tmp_path / "other.pdf")
    assert opened._save_to(other)
    assert words(other)[1]["ok"] is True
    assert opened.view.path == other


def test_save_refuses_a_read_only_file(opened, labelled):
    before = Path(labelled).read_bytes()
    os.chmod(labelled, 0o444)
    pick(opened, 1)
    opened._mark_checked()
    assert not opened.save()
    assert Path(labelled).read_bytes() == before


def test_failed_save_leaves_the_file_alone(opened, labelled, monkeypatch):
    def broken(path, *args):
        Path(path).write_bytes(b"half a file")
        raise OSError("disk full")

    before = Path(labelled).read_bytes()
    monkeypatch.setattr(labels, "write_pdf", broken)
    pick(opened, 1)
    opened._mark_checked()
    assert not opened.save()
    assert "disk full" in opened.output.toPlainText()
    assert Path(labelled).read_bytes() == before
    assert os.listdir(os.path.dirname(labelled)).count("labelled.pdf") == 1
    assert not [n for n in os.listdir(os.path.dirname(labelled)) if n.startswith(".schematic")]


def test_asks_before_losing_other_programs_notes(window, labelled, tmp_path):
    noted = str(tmp_path / "noted.pdf")
    with pikepdf.open(labelled) as document:
        document.pages[0].Annots = document.make_indirect(pikepdf.Array([pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Text, Rect=[0, 0, 9, 9])]))
        document.save(noted)
    assert LabelFile(labelled).additions() == []
    window.open_path(noted)
    pick(window, 1)
    window._mark_checked()
    asked = []
    window.ask_lose = lambda name, additions: asked.append(additions)
    assert not window.save()
    assert asked == [["notes, highlights or links"]]
    window.ask_lose = lambda name, additions: True
    assert window.save()


def test_closing_with_unsaved_edits(opened, labelled):
    button = QMessageBox.StandardButton
    pick(opened, 0)
    retype(opened, "KEPT")
    opened.ask_unsaved = lambda name: button.Cancel
    assert not opened.close_tab()
    assert not opened.close()
    assert opened.tabs.count() == 1
    opened.ask_unsaved = lambda name: button.Save
    assert opened.close_tab()
    assert words(labelled)[0]["text"] == "KEPT"
