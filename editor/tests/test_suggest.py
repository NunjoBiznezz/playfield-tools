from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from test_editing import opened  # noqa: F401  (a fixture)

from schematic_editor import components
from schematic_editor.catalog import Catalog, in_words, split_location
from schematic_editor.component_panel import NewComponentDialog
from schematic_editor.labels import Label
from schematic_editor.suggest import coil_number_in, suggest
from schematic_editor.suggest_dialog import NAME, NOTE, SuggestDialog
from schematic_editor.symbol_search import in_lettering
from schematic_ocr.glossary import WILLIAMS, Glossary, coil_number
from schematic_ocr.pdfdata import read_pdf

CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked


def label(text, x, y, width=60, ok=True, **more):
    """One at x, y in points, 8 high."""
    word = {"text": text, "conf": 60, "r": 0, "box": [x, y, x + width, y + 8], "ok": ok, **more}
    return SimpleNamespace(label=Label(word, 1))


def symbol(kind, x, y, **more):
    return label("", x, y, 30, symbol=kind, **more)


def names(items, catalog=None):
    found = suggest(items, catalog or Catalog(), Glossary(WILLIAMS))
    return [(s.name, s.part, s.sure) for s in found]


def test_coil_and_contacts_of_a_relay():
    assert names([
        label("GATE RE.", 300, 100), symbol("coil", 310, 110),
        label("GATE RE", 100, 120), symbol("switch-open", 110, 130),
        label("GATE RE", 100, 160), symbol("switch-closed", 110, 170),
    ]) == [("Gate Relay", "Coil", True), ("Gate Relay", "Switch A", True),
           ("Gate Relay", "Switch B", True)]


def test_words_of_a_name_that_are_separate_labels():
    assert names([
        label("No.2", 100, 100, 20), label("BUMPER", 124, 100, 40), label("RE.", 168, 101, 14),
        symbol("coil", 130, 112),
    ]) == [("Number 2 Bumper Relay", "Coil", True)]


def test_name_on_two_lines():
    assert names([
        label("TOP CENT. JET", 100, 100), label("BUMPER", 110, 110, 40), symbol("coil", 115, 120),
    ]) == [("Top Center Jet Bumper", "Coil", True)]


def test_the_name_above_of_something_else():
    assert names([
        label("COIN RE.", 100, 100), label("L. FLIPPER SW.", 100, 110), symbol("switch-open", 110, 120),
    ]) == [("Left Flipper Switch", "", True)]


def test_wire_colors_and_lettering_in_the_symbol_are_not_names():
    assert names([
        label("BLU-Y", 100, 100), label("Z 28 1200", 105, 113, 20), symbol("coil", 100, 112),
    ]) == []


def test_misread_name_is_corrected_by_the_others():
    found = names([
        *(label("OUTHOLE RE.", 100, y) for y in (100, 200)),
        *(symbol("switch-open", 110, y + 10) for y in (100, 200, 300)),
        label("OUTHDLE RE.", 100, 300, ok=False),
    ])
    assert {name for name, _, _ in found} == {"Outhole Relay"}


@pytest.mark.parametrize("a, b", [
    ("L. FLIPPER SW.", "R. FLIPPER SW."), ("No. 1 BUMPER RE.", "No. 2 BUMPER RE."),
    ("REPLAY RE.", "DELAY RE."),
])
def test_names_that_only_look_alike_stay_apart(a, b):
    found = names([
        label(a, 100, 100, ok=False), symbol("switch-open", 110, 110),
        label(b, 100, 200, ok=False), symbol("switch-open", 110, 210),
    ])
    assert found[0][0] != found[1][0]


def test_unchecked_lettering_is_not_sure_unless_repeated():
    def read(times):
        places = range(100, 100 + 50 * times, 50)
        return names([label("GATE RE", 100, y, ok=False) for y in places]
                     + [symbol("switch-open", 110, y + 10) for y in places])
    assert not any(sure for _, _, sure in read(2))
    assert all(sure for _, _, sure in read(3))


def test_known_components_come_first():
    catalog, id = Catalog().add("Gate Relay", type="Relay")
    assert names([
        label("GATE RE", 100, 100, component=id), symbol("switch-open", 110, 110),
        symbol("switch-open", 200, 300, component=id, part="Switch A"),
    ], catalog) == [("Gate Relay", "Switch B", True)]


def test_names_are_written_as_words():
    assert in_words("1ST PLAYER 10-PT. D.U.") == "1st Player 10 Pt. D.U"
    assert in_words("KICK-OFF SWITCH") == "Kick-Off Switch"
    assert in_words("BLU-Y") == "BLU-Y"


def test_from_menu_to_saved_file(opened, labelled):  # noqa: F811
    view = opened.view
    # Under TILT RE., which is at 72, 144 to 216, 180 in points.
    boxes = [(120, 185, 160, 200), (400, 600, 430, 620)]
    view.add_symbols([view.label_file.new_symbol(0, box, "coil") for box in boxes], [0, 0])
    dialogs = []

    def ask(found):
        dialogs.append(SuggestDialog(found, view.label_file.catalog, opened))
        return dialogs[0].chosen()

    opened.ask_suggestions = ask
    opened.properties.suggest_wanted.emit()
    group = dialogs[0].tree.topLevelItem(0)
    assert (group.text(NAME), group.text(NOTE)) == ("Tilt Relay", "New relay")
    coil, other = (item for item in view.label_items if item.label.symbol)
    assert view.label_file.catalog.entries[coil.label.word["component"]]["type"] == "Relay"
    assert coil.label.word["part"] == "Coil" and "component" not in other.label.word
    opened.save()
    stored = read_pdf(labelled)[0]
    assert stored["components"][0]["name"] == "Tilt Relay"
    view.undo_stack.undo()
    assert not view.label_file.catalog.entries and "component" not in coil.label.word


def test_correcting_in_the_dialog(opened):  # noqa: F811
    view = opened.view
    boxes = [(80, 185, 100, 200), (120, 185, 160, 200)]
    view.add_symbols([view.label_file.new_symbol(0, box, "switch-open") for box in boxes], [0, 0])
    made = {}
    opened.ask_suggestions = lambda found: made.setdefault(
        "dialog", SuggestDialog(found, view.label_file.catalog, opened)) and None
    opened._suggest_components()
    dialog = made["dialog"]
    group = dialog.tree.topLevelItem(0)
    assert group.childCount() == 2
    group.child(0).setCheckState(NAME, UNCHECKED)
    assert group.checkState(NAME) == Qt.CheckState.PartiallyChecked
    assert dialog.add_button.text() == "Add 1"
    group.setText(NAME, "Slam Unit")
    assert group.text(NOTE) == "New unit"
    components.assign(view, dialog.chosen())
    assert [e["name"] for e in view.label_file.catalog.units.values()] == ["Slam Unit"]


def test_coil_numbers():
    for printed in ("M 29 1100", "M-29-1100", " M-29 1100."):
        assert coil_number(printed) == "M-29-1100"
    assert coil_number("FL 28 375 28 400") == "FL-28-375/28-400"
    assert coil_number("A2-23-750") == "A2-23-750"
    for other in ("BLU-Y", "GATE RE.", "No. 1 10 100 PT", "15 AMP", "23 G", "0210s00"):
        assert coil_number(other) == ""
    assert Glossary().expand("M 29 1100") == ["M-29-1100"] and not Glossary().expand("M-29-1100")


def test_box_round_the_name_and_the_coil():
    # 25¢ RE. above, M 29 1100 below, and all of it in the box; the next coil is just under it.
    def coil(y, name, *number):
        big = symbol("coil", 100, y).label.word | {"box": [100, y, 160, y + 28]}
        return [SimpleNamespace(label=Label(big, 1)), label(name, 115, y + 1, 40), *number]
    items = [
        *coil(100, "25c RE.", label("M 29 1100", 105, 118, 50)),
        *coil(130, "10c RE.", *(label(t, 105 + 17 * n, 148, 15)
                                for n, t in enumerate(("M", "29", "1000")))),
    ]
    assert names(items) == [("25c Relay", "Coil", True), ("10c Relay", "Coil", True)]
    labels = [item.label for item in items]
    assert coil_number_in(items[0].label.box, labels)[0] == "M-29-1100"
    assert coil_number_in(items[3].label.box, labels)[0] == "M-29-1000"


def test_number_of_the_coil_above_is_not_a_name():
    assert names([
        label("Z 27 1000", 100, 90), label("REPLAY RE.", 100, 100), symbol("coil", 110, 110),
    ]) == [("Replay Relay", "Coil", True)]


def test_coil_number_is_shown_and_follows_its_label(opened):  # noqa: F811
    view = opened.view
    view.add_symbols([view.label_file.new_symbol(0, (300, 300, 380, 330), "coil")], [0], select=True)
    assert opened.properties.number.text() == "No label in the box"
    coil = view.selected_items()[0]
    view.add_label(0, (305, 318, 375, 328), "8 29 1100")
    view.select_items([coil])
    assert "Can't make it out" in opened.properties.number.text()
    text = next(item for item in view.label_items if item.label.text == "8 29 1100")
    view.edit_label(text, "M 29 1100", [])
    view.select_items([coil])
    assert opened.properties.number.text() == "M-29-1100"
    components.assign(view, [("25c Relay", "Relay", [(coil, "Coil", "")])])
    row = opened.components._rows[coil.label.word["component"]]
    assert row.child(0).text(0) == "Coil: M-29-1100"


def contacts(places):
    return [label("", x - 3, y - 4, 6, symbol="contact") for x, y in places]


def test_wiper_contacts_belong_to_the_unit_beside_them():
    row = [(100 + 16 * n, 100) for n in range(10) if n != 4]  # one was missed
    found = names([label("BALL COUNT UNIT", 130, 80, 80), label("RESET RE.", 100, 85),
                   *contacts(row)])
    assert [part for _, part, _ in found] == [f"Contact A{n}" for n in (1, 2, 3, 4, 6, 7, 8, 9, 10)]
    assert {name for name, _, _ in found} == {"Ball Count Unit"}


def test_columns_side_by_side_and_end_to_end():
    def down(x, y):
        return contacts([(x, y + 10 * n) for n in range(8)])
    def unit(text, x, y):
        return label(text, x, y, 8, r=90, h=8)
    for item in (names_ := [unit("No. MATCH UNIT", 112, 105), unit("ADVANCE UNIT", 128, 105),
                            unit("BALL COUNT UNIT", 112, 190)]):
        x0, y0, x1, _ = item.label.word["box"]
        item.label.word["box"] = [x0, y0, x1, y0 + 55]
    # The second column is 16 from the first, and the third begins 15 below the first.
    found = names([*names_, *down(105, 100), *down(140, 100), *down(105, 185)])
    count = {(name, part[:9]): 0 for name, part, _ in found}
    for name, part, _ in found:
        count[name, part[:9]] += 1
    assert count == {("No. Match Unit", "Contact A"): 8, ("Advance Unit", "Contact A"): 8,
                     ("Ball Count Unit", "Contact A"): 8}


def test_second_row_of_a_unit_and_stray_circles():
    rows = [(100 + 16 * n, y) for y in (100, 300) for n in range(5)]
    found = names([
        label("ADVANCE UNIT", 110, 85), label("ADVANCE UNIT", 110, 285),
        *contacts([*rows, (400, 92), (420, 92)]),
    ])
    assert sorted({part[:9] for _, part, _ in found}) == ["Contact A", "Contact B"]
    assert len(found) == 10


def test_what_is_printed_beside_a_contact_is_kept():
    places = [(100 + 16 * n, 100) for n in range(5)]
    beside = [label(t, x + 1, 105, 7, ok=True) for t, (x, _) in zip(("20", "19", "B", "0"), places)]
    marked = contacts(places)
    marked[1].label.word["label"] = ""  # left blank by hand
    found = suggest([label("BALL COUNT UNIT", 110, 80, 80), *beside, *marked], Catalog(),
                    Glossary(WILLIAMS))
    assert [(s.part, s.mark) for s in found] == [
        ("Contact A1", "20"), ("Contact A2", ""), ("Contact A3", "B"), ("Contact A4", "0"),
        ("Contact A5", "")]


def test_an_o_in_a_name_is_no_contact():
    box = (110, 101, 116, 107)
    assert in_lettering(box, [label("DOOR", 100, 100, 30).label])
    assert in_lettering(box, [label("9", 109, 100, 8).label])  # the number in a lamp
    assert not in_lettering(box, [label("O", 108, 100, 10).label])
    assert not in_lettering(box, [label("2", 112, 103, 8).label])  # printed against it
    assert not in_lettering(box, [label("DOOR", 200, 100).label])


def test_where_it_is_is_not_part_of_the_name():
    assert split_location("Trough Switch (Playfield)") == ("Trough Switch", "Playfield")
    assert split_location("2nd Coin Relay (Latch)") == ("2nd Coin Relay (Latch)", "")
    found, = suggest([label("TROUGH SW. (P.F.)", 100, 100), symbol("switch-open", 110, 110)],
                     Catalog(), Glossary(WILLIAMS))
    assert (found.name, found.part, found.location) == ("Trough Switch", "", "Playfield")


def test_component_from_a_label_and_its_symbol(opened):  # noqa: F811
    view, file = opened.view, opened.view.label_file
    file.glossary = Glossary(WILLIAMS)
    view.add_label(0, (300, 300, 400, 312), "TROUGH SW. (P.F.)")
    printed = view.label_items[-1]
    view.add_symbols([file.new_symbol(0, (340, 312, 360, 322), "switch-open")], [0])
    drawn = view.label_items[-1]
    for chosen in ([printed, drawn], [drawn]):  # the symbol alone finds its name too
        view.select_items(chosen)
        seen = []

        def ask(name, labels, location, seen=seen):
            dialog = NewComponentDialog(file.catalog, name, labels, None, location)
            seen.append(dialog.choices())
            return seen[0]

        opened.ask_component = ask
        opened._new_component()
        made = view.label_file.catalog.entries[drawn.label.word["component"]]
        assert (made["name"], made["type"], made["location"]) == (
            "Trough Switch", "Switch", "Playfield")
        assert ("component" in printed.label.word) == (printed in chosen)
        view.undo_stack.undo()
    opened.ask_suggestions = lambda found: SuggestDialog(
        found, view.label_file.catalog, opened).chosen()
    opened._suggest_components()
    made = view.label_file.catalog.entries[drawn.label.word["component"]]
    assert (made["name"], made["location"]) == ("Trough Switch", "Playfield")


def test_double_click_to_rename(opened):  # noqa: F811
    view, panel = opened.view, opened.components
    id = components.create(view, "Piryer Relay", items=view.label_items[:1])
    opened.docks["Components"].raise_()
    panel.choose(id)
    panel.tree.itemDoubleClicked.emit(panel._rows[id], 0)
    assert panel.details.name.selectedText() == "Piryer Relay"
    panel.details.name.setText("Player Relay")
    panel.details.name.editingFinished.emit()
    assert view.label_file.catalog.entries[id]["name"] == "Player Relay"


def test_make_break_is_one_switch_of_its_relay():
    assert names([label("CHANGE RE", 100, 100), symbol("switch-both", 110, 110)]) == [
        ("Change Relay", "Switch A", True)]
