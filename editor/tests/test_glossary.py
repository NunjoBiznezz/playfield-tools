import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from pypdf import PdfReader
from test_editing import opened, pick, words  # noqa: F401  (opened is a fixture)
from test_label_tools import texts

from schematic_editor.labels import LabelFile
from schematic_ocr.glossary import WILLIAMS, Glossary
from schematic_ocr.pdfdata import read_pdf

williams = Glossary(WILLIAMS)


@pytest.mark.parametrize("text, meaning", [
    ("G-Y", "GREEN-YELLOW"), ("BLU-Y-W", "BLUE-YELLOW-WHITE"), ("-B-R-", "BLACK-RED"),
    ("GREY-BR", "GREY-BROWN"), ("0-BLU", "ORANGE-BLUE"), ("8R-G", "BROWN-GREEN"), ("-O-", "ORANGE"), ("BLU", "BLUE"),
    ("TO R-O @ 19C", "TO RED-ORANGE @ 19C"),
    ("GATE RE.", "GATE RELAY"), ("Gate Re", "Gate Relay"), ("TILT SWS", "TILT SWITCHES"),
    ("R.P. UNIT E.0.5. SW.", "REPLAY UNIT END OF STROKE SWITCH"),
    ("2nd PLAYER 10 PT. D. U. ZERO (BK)", "2ND PLAYER 10 POINT DRUM UNIT ZERO (BREAK)"),
    ("L. & R. FLIPPERS", "LEFT & RIGHT FLIPPERS"), ("R JET BUMPER", "RIGHT JET BUMPER"),
    ("No.1 RE.", "Number 1 Relay"), ("6V", "6 VOLT"), ("G.O. RE.", "GAME OVER RELAY"),
])
def test_reads(text, meaning):
    assert williams.expand(text) == [meaning]


@pytest.mark.parametrize("text", [
    "NO MATCH UNIT", "M-29-1100", "C 2A", "O", "B", "P.O", "GO TO", "GREY",
    "Re - Relay", "Blu - Blue", "RED", "RESET", "", "23 G", "COIL 5", "8-0", "M-8",
])
def test_leaves_alone(text):
    assert williams.expand(text) == []


def test_a_choice_of_meanings():
    assert williams.expand("LAMP (INS.)") == ["LAMP (INSERT)", "LAMP (BACKBOX)"]


def test_odd_entries_do_no_harm():
    odd = Glossary({"abbreviations": [["(", "x"], ["", "y"], ["A+", "Plus"]], "colors": [["-", "z"]]})
    assert odd.expand("A (B) -") == []
    assert not Glossary() and Glossary().expand("RE.") == []


# --- in the editor --------------------------------------------------------------


@pytest.fixture
def listed(opened):  # noqa: F811
    opened._add_williams()
    return opened


def glossary(window):
    return window.view.label_file.glossary


def write(table, row, column, text):
    table.item(row, column).setText(text)


def test_adding_the_list_spells_things_out(listed, labelled):
    before = words(labelled)
    pick(listed, 2)
    shown = listed.properties.reads_as
    assert not shown.isHidden() and "BLUE-YELLOW" in shown.text()
    assert listed.properties.also.toPlainText() == ""  # your own look-ups are yours
    listed._open_find()
    listed.find_bar.box.setText("yellow")
    assert listed.find_bar.count.text() == "1 of 1"
    assert listed.save()
    assert words(labelled) == before  # worked out, not written into the labels
    assert "BLUE-YELLOW" in PdfReader(labelled).pages[0].extract_text()
    assert LabelFile(labelled).glossary.records() == glossary(listed).records()
    assert "glossary" in read_pdf(labelled)[0]


def test_adding_twice_and_undo(listed):
    count = listed.view.undo_stack.count()
    listed._add_williams()
    assert listed.view.undo_stack.count() == count
    listed.undo_action.trigger()
    assert not glossary(listed)
    assert listed.glossary_button.isVisible()
    assert listed.glossary.lists["colors"].rowCount() == 1


def test_changing_an_entry_changes_every_label(listed, labelled):
    table = listed.glossary.lists["colors"]
    row = next(r for r in range(table.rowCount()) if table.typed(r, 0) == "Blu")
    assert table.item(row, 2).text() == "1"
    write(table, row, 1, "Navy")
    assert glossary(listed).expand("BLU-Y") == ["NAVY-YELLOW"]
    assert listed.save()
    assert "NAVY-YELLOW" in PdfReader(labelled).pages[0].extract_text()


def test_typing_a_new_entry(opened):  # noqa: F811
    table = opened.glossary.lists["abbreviations"]
    write(table, 0, 0, "Tilt")
    assert opened.view.undo_stack.isClean()  # only half of it yet
    write(table, 0, 1, "Cheat")
    assert glossary(opened).records()["abbreviations"] == [["Tilt", "Cheat"]]
    assert table.item(0, 2).text() == "1"
    assert table.rowCount() == 2 and table.typed(1, 0) == ""  # ready for the next


def test_delete_key_deletes_entries_not_labels(listed):
    listed.view.select_items(listed.view.label_items)
    listed.docks["Glossary"].raise_()
    table = listed.glossary.lists["abbreviations"]
    count = len(glossary(listed).abbreviations)
    table.selectRow(0)
    table.setFocus()
    QTest.keyClick(table, Qt.Key.Key_Backspace)
    assert len(glossary(listed).abbreviations) == count - 1
    assert len(texts(listed)) == 3
    listed.undo_action.trigger()
    assert len(glossary(listed).abbreviations) == count
    assert table.rowCount() == count + 1


def test_copy_from_another_pdf(listed, labelled, pdf, tmp_path):
    other = str(tmp_path / "other.pdf")
    write(listed.glossary.lists["colors"], 0, 1, "Crimson")
    assert listed._save_to(other)
    listed.open_path(labelled)
    assert not glossary(listed)
    table = listed.glossary.lists["colors"]
    write(table, 0, 0, "Y")
    write(table, 0, 1, "Canary")
    listed._copy_glossary(other)
    assert glossary(listed).expand("R-Y") == ["CRIMSON-CANARY"]  # kept what was there
    listed._copy_glossary(pdf)
    assert listed.errors == ["Could not copy the glossary"]


def test_component_names_use_it(listed):
    seen = []
    listed.ask_component = lambda name, labels, location: seen.append(name)
    listed.view.edit_label(listed.view.label_items[1], "L. FLIPPER SW.", [])
    pick(listed, 1)
    listed._new_component()
    assert seen == ["Left Flipper Switch"]


def test_switching_tabs(listed, pdf):
    listed.open_path(pdf)
    assert listed.glossary.lists["colors"].entries() == []
    assert not listed.glossary.tabs.isEnabled()
    listed.tabs.setCurrentIndex(0)
    assert len(listed.glossary.lists["colors"].entries()) == 10
    assert glossary(listed)


@pytest.mark.parametrize("text, said", [
    ("P-O", "P is not"), ("GREY-C", "C is not"), ("BLU-KA", "KA is not"), ("se-B", "se is not"),
    ("BR-", "missing"), ("-R", "missing"), ("8-0", "digits"), ("8-A", "A is not"),
])
def test_doubts_wire_colors_that_are_not_in_the_table(text, said):
    assert said in williams.wire_doubt(text)


@pytest.mark.parametrize("text", [
    "B-Y", "-YELLOW-", "-O-", "G-Y-W", "M-B", "IND.-D", "R - Red", "M-29-1100", "KICK-OFF",
    "10-PT", "7-A", "7-8", "23-G", "R-Red", "GATE RE.", "TO R-O @ 19C", "", "-",
])
def test_does_not_doubt_others(text):
    assert williams.wire_doubt(text) == ""


def test_no_doubts_without_a_color_table():
    assert Glossary().wire_doubt("P-O") == ""


def test_next_to_check_stops_at_an_odd_wire_color(opened):
    view, panel = opened.view, opened.properties
    view.label_file.glossary = williams
    for item in view.label_items:
        view.select_items([item])
        view.mark_checked()
    view.scene().clearSelection()
    assert not view.next_to_check()
    view.edit_label(view.label_items[2], "P-Y", [])
    view.scene().clearSelection()
    assert view.next_to_check() and view.selected_items() == [view.label_items[2]]
    assert "P is not in the color table" in panel.summary.text()
    panel.check_button.click()  # it is right
    view.scene().clearSelection()
    assert not view.next_to_check()
    view.edit_label(view.label_items[2], "P-G", [])
    assert view.next_to_check()


def test_grey_is_no_surprise_though_the_printed_table_leaves_it_out():
    table = Glossary({"colors": [["Y", "Yellow"], ["Blu", "Blue"]]})
    assert table.wire_doubt("GREY-Y") == "" and "P is" in table.wire_doubt("P-Y")


def test_a_color_that_is_spelled_out_needs_no_table():
    table = Glossary({"colors": [["Y", "Yellow"], ["G", "Green"]]})
    assert table.expand("GREY-G") == ["GREY-GREEN"] and table.expand("GREY - Y") == ["GREY-YELLOW"]
    assert table.expand("GRAY-Y") == ["GREY-YELLOW"] and table.expand("RED-Y") == ["RED-YELLOW"]
    assert table.expand("R-Y") == []  # the table doesn't say what R is
    assert not Glossary().expand("GREY-G")
