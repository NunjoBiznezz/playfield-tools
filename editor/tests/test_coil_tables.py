import pytest
from test_editing import opened  # noqa: F401  (a fixture)
from test_suggest import label, symbol

from schematic_editor.catalog import Catalog
from schematic_editor.coil_tables import check, component_for, read_tables
from schematic_ocr.glossary import WILLIAMS, Glossary

williams = Glossary(WILLIAMS)
LINES = [("Gate Re", "23 G"), ("No. 1 Re", "15G"), ("L. & R. Flippers", "24 G"),
         ("Score Drum Units (8)", "7G To 8G")]


def table(lines=LINES, x=100, y=100):
    items = [label("RELAY COIL LOCATIONS", x + 20, y, 80)]
    for n, (name, place) in enumerate(lines, 1):
        items += [label(name, x, y + 12 * n, 60), label(place, x + 130, y + 12 * n, 20)]
    return [item.label for item in items]


def read(labels):
    return [(entry.name, entry.place) for entry in read_tables(labels, williams)]


def test_reads_lines():
    assert read(table()) == [
        ("Gate Relay", "G-23"), ("Number 1 Relay", "G-15"), ("Left & Right Flippers", "G-24"),
        ("Score Drum Units (8)", "G-7 to G-8")]


def test_two_columns_loose_words_and_text_below():
    items = [label("RELAY", 130, 100, 24), label("COIL", 158, 100, 20),
             label("LOCATIONS", 182, 100, 40)]
    for n, words in enumerate((("Coin", "Re", "2", "10", "Re", "1"),
                               ("Lock", "Re", "3", "Tilt", "Re", "10")), 1):
        xs = (90, 112, 150, 190, 212, 250)
        items += [label(word, x, 100 + 12 * n, 16) for word, x in zip(words, xs)]
    items += [label("SCORE MOTOR", 100, 300), label("5 G", 200, 300, 15)]
    found = read([item.label for item in items])
    assert ("Coin Relay", "Row 2") in found and ("Lock Relay", "Row 3") in found
    assert ("Tilt Relay", "Row 10") in found and not any("Score" in name for name, _ in found)


def test_sideways_with_numbers_read_upside_down():
    def turn(one):  # the page turned so that the table reads down it
        x0, y0, x1, y1 = one.word["box"]
        one.word.update(box=[500 - y1, x0, 500 - y0, x1], r=90)
        return one
    labels = [turn(one) for one in table([("Gate Re", "19"), ("Tilt Re", "18 G")])]
    wrong = next(one for one in labels if one.text == "19")
    wrong.word.update(text="61", r=270)
    assert read(labels) == [("Gate Relay", "Row 19"), ("Tilt Relay", "G-18")]


def test_no_table():
    assert read([label("GATE RE.", 100, 100).label, label("23 G", 200, 100).label]) == []


def position(item):
    """Squares of 10 points, so that x = 70, y = 230 is G-23."""
    x0, y0, x1, y1 = item.label.box
    return (x0 + x1) / 20, (y0 + y1) / 20


def coil(column, row, **more):
    return symbol("coil", column * 10 - 15, row * 10 - 4, **more)


def test_checks_against_the_marked_coils():
    catalog = Catalog()
    ids = {}
    for name in ("Gate Relay", "No. 1 Relay", "Left Flipper", "Right Flipper", "No. 2 Relay"):
        catalog, ids[name] = catalog.add(name, type="")
    items = [
        coil(7, 23.5, component=ids["Gate Relay"]), coil(7, 13, component=ids["No. 1 Relay"]),
        coil(7, 15), coil(7, 15, component=ids["No. 2 Relay"]),
        coil(7, 24, component=ids["Left Flipper"]), coil(7, 24, component=ids["Right Flipper"]),
    ]
    entries = read_tables(table(), williams)
    gate, one, flippers, drums = check(entries, items, catalog, position)
    assert (gate.coils, gate.note) == ([items[0]], "")
    assert (one.coils, one.note, one.nearby) == ([items[1]], "somewhere else", [items[2]])
    assert (flippers.coils, flippers.note) == (items[4:], "")
    assert (drums.coils, drums.note, drums.nearby) == ([], "not marked", [])
    assert component_for(entries[1], catalog) == "No. 1 Relay"
    assert component_for(entries[3], catalog) == ""


def test_what_is_not_known_of_the_grid_is_no_trouble():
    catalog, gate = Catalog().add("Gate Relay", type="Relay")
    items = [coil(3, 23, component=gate)]
    entry = read_tables(table(LINES[:1]), williams)
    assert check(entry, items, catalog, lambda _item: (None, 23.0))[0].note == ""
    assert check(entry, items, catalog, lambda _item: (None, None))[0].note == ""


@pytest.fixture
def panel(opened):  # noqa: F811
    view, file = opened.view, opened.view.label_file
    file.glossary = williams
    marks = [("A", 100, 5), ("B", 200, 5), ("C", 300, 5), ("D", 400, 5)]
    marks += [(str(n), 5, 100 * n) for n in range(1, 8)]
    for text, x, y in marks:
        view.add_label(0, (x - 4, y - 4, x + 4, y + 4), text)
    for one in table([("Gate Re", "5 C"), ("Tilt Re", "6 C")], 500, 900):
        view.add_label(0, one.box, one.text)
    view.add_symbols([file.new_symbol(0, (280, 490, 320, 510), "coil")], [0])
    opened.docks["Coils"].raise_()
    opened.coils.read()
    return opened.coils


def rows(panel):
    found = [panel.tree.topLevelItem(n) for n in range(panel.tree.topLevelItemCount())]
    return [tuple(row.text(n) for n in range(3)) for row in found]


def test_panel_lists_goes_and_names(panel, opened):  # noqa: F811
    assert rows(panel) == [("Gate Relay", "C-5", "not marked"), ("Tilt Relay", "C-6", "not marked")]
    gate, tilt = panel.tree.topLevelItem(0), panel.tree.topLevelItem(1)
    panel.tree.setCurrentItem(tilt)
    panel.go(tilt)  # nothing there, so just to the square
    middle = opened.view.mapToScene(opened.view.viewport().rect().center())
    page = opened.view.pages[0]
    assert abs(page.mapFromScene(middle).y() - 600) < 3
    assert not panel.name_button.isEnabled()
    panel.tree.setCurrentItem(gate)
    panel.go(gate)
    coil_item, = opened.view.selected_items()
    assert coil_item.label.symbol == "coil" and panel.name_button.isEnabled()
    panel.name_button.click()
    assert rows(panel)[0] == ("Gate Relay", "C-5", "C-5")
    entry = opened.view.label_file.catalog.entries[coil_item.label.word["component"]]
    assert (entry["name"], entry["type"]) == ("Gate Relay", "Relay")
    panel.only.setChecked(True)
    assert [row[0] for row in rows(panel)] == ["Tilt Relay"]
    opened.view.undo_stack.undo()
    panel.read()
    assert len(rows(panel)) == 2


def test_show_in_table(panel, opened):  # noqa: F811
    panel.tree.setCurrentItem(panel.tree.topLevelItem(0))
    panel.entry_button.click()
    assert {item.label.text for item in opened.view.selected_items()} == {"Gate Re", "5 C"}


def test_closing_the_file_empties_it(panel, opened):  # noqa: F811
    opened.coils.show_view(None)
    assert rows(panel) == []
