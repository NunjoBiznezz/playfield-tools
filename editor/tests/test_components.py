import json

import pikepdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from pypdf import PdfReader
from test_editing import opened, pick  # noqa: F401  (opened is a fixture)
from test_label_tools import texts

from schematic_editor import components
from schematic_editor.catalog import Catalog, by_name, guess_type, sounds_like_unit, suggest_name
from schematic_editor.component_panel import KEY, NewComponentDialog
from schematic_editor.labels import DATA_NAME, LabelFile
from schematic_ocr import editor as browser_editor
from schematic_ocr.pdfdata import DATA_VERSION, read_pdf


def catalog(window):
    return window.view.label_file.catalog


def entry(window, name):
    return catalog(window).entries[catalog(window).find(name)]


def belongs(window, number):
    return window.view.label_items[number].label.word.get("component")


def type_in(box, text):
    box.setFocus()
    box.lineEdit().selectAll()
    QTest.keyClicks(box.lineEdit(), text)
    QTest.keyClick(box.lineEdit(), Qt.Key.Key_Return)


def tree(window):
    """The list as nested (text, rows)."""
    def rows(parent):
        return [(parent.child(i).text(0), rows(parent.child(i))) for i in range(parent.childCount())]
    return rows(window.components.tree.invisibleRootItem())


@pytest.fixture
def linked(opened):  # noqa: F811
    """Tilt Relay, with the first label as its coil and the second as switch A."""
    pick(opened, 0)
    type_in(opened.properties.belongs, "Tilt Relay")
    type_in(opened.properties.part, "Coil")
    pick(opened, 1)
    type_in(opened.properties.belongs, "tilt relay")  # the same one, however it is typed
    type_in(opened.properties.part, "Switch A")
    return opened


# --- names --------------------------------------------------------------------


def test_guesses():
    assert [guess_type(n) for n in ("Gate Re.", "TILT SWITCH B", "Score Motor", "Knocker")] == [
        "Relay", "Switch", "Motor", ""]
    assert sounds_like_unit("BONUS UNIT") and not sounds_like_unit("Unit Reset Coil")
    names = [{"name": n} for n in ("No. 10 Bumper", "No. 2 Bumper", "Advance", "10 Point")]
    assert [e["name"] for e in sorted(names, key=by_name)] == [
        "Advance", "No. 2 Bumper", "No. 10 Bumper", "10 Point"]


def test_suggested_name(opened):  # noqa: F811
    assert suggest_name(opened.view.label_items[0].label) == "Tilt Relay"  # its look-up
    assert suggest_name(opened.view.label_items[2].label) == "BLU-Y"
    for text, name in (("COIN RE.", "Coin Relay"), ("Tilt Sw.", "Tilt Switch"), ("RE.", "Re")):
        opened.view.edit_label(opened.view.label_items[1], text, [])
        assert suggest_name(opened.view.label_items[1].label) == name


# --- linking labels -----------------------------------------------------------


def test_belongs_to_and_part(linked):
    assert entry(linked, "Tilt Relay") == {"id": "c1", "name": "Tilt Relay", "type": "Relay"}
    assert len(catalog(linked).entries) == 1
    assert [belongs(linked, n) for n in range(3)] == ["c1", "c1", None]
    pick(linked, 0)
    assert linked.properties.belongs.text() == "Tilt Relay"
    assert linked.properties.part.text() == "Coil"
    assert tree(linked) == [
        ("Relay (1)", [("Tilt Relay (2)", [("Coil: TILT RE.", []), ("Switch A: RE.", [])])])]
    # Looking changes nothing.
    count = linked.view.undo_stack.count()
    for number in (0, 1, 2, 0):
        pick(linked, number)
    linked.components.commit()
    assert linked.view.undo_stack.count() == count


def test_several_at_once_and_unlinking(linked):
    linked.view.select_items(linked.view.label_items)
    box = linked.properties.belongs
    assert box.text() == "" and box.lineEdit().placeholderText() == "Several"
    linked.properties.commit()
    assert belongs(linked, 2) is None  # blank because they differ is not "none"
    type_in(box, "Tilt Relay")
    assert belongs(linked, 2) == "c1"
    pick(linked, 0)
    type_in(box, " ")
    assert belongs(linked, 0) is None
    assert "part" not in linked.view.label_items[0].label.word
    linked.undo_action.trigger()
    assert linked.view.label_items[0].label.word["part"] == "Coil"


def test_part_needs_a_component(opened):  # noqa: F811
    pick(opened, 0)
    type_in(opened.properties.part, "Coil")
    assert opened.view.undo_stack.isClean()
    assert opened.properties.part.text() == ""


def test_typing_a_unit_makes_a_unit(opened):  # noqa: F811
    pick(opened, 0)
    type_in(opened.properties.belongs, "Bonus Unit")
    assert list(catalog(opened).units) == ["u1"]
    assert belongs(opened, 0) == "u1"
    assert tree(opened) == [("Unit (1)", [("Bonus Unit (1)", [("TILT RE.", [])])])]


def test_undo_goes_all_the_way_back(linked):
    while linked.undo_action.isEnabled():
        linked.undo_action.trigger()
    assert not catalog(linked).entries and tree(linked) == []
    assert all("component" not in i.label.word for i in linked.view.label_items)
    while linked.redo_action.isEnabled():
        linked.redo_action.trigger()
    assert [belongs(linked, n) for n in range(3)] == ["c1", "c1", None]


def test_joining_keeps_the_link(linked):
    linked.view.select_items([linked.view.label_items[0], linked.view.label_items[2]])
    linked.join_action.trigger()
    assert texts(linked)[0] == "TILT RE. BLU-Y"
    assert linked.view.label_items[0].label.word["component"] == "c1"


# --- the panel ----------------------------------------------------------------


def test_details(linked):
    panel, details = linked.components, linked.components.details
    panel.choose("c1")
    details.location.setCurrentIndex(details.location.findData("Backbox"))
    details.location.activated.emit(0)
    details.aliases.setPlainText("TR, Tilt\nTR")
    details.notes.setPlainText("Sticks\nwhen cold")
    type_in(details.unit, "Bonus Unit")
    assert entry(linked, "Tilt Relay") == {
        "id": "c1", "name": "Tilt Relay", "type": "Relay", "unit": "u1", "location": "Backbox",
        "aliases": ["TR", "Tilt"], "notes": "Sticks\nwhen cold"}
    type_in(details.type, "Gizmo")
    assert tree(linked)[0][0] == "Gizmo (1)"
    details.name.setText("Tilt Relay 2")
    assert linked.save()  # applies what was typed
    assert read_pdf(linked.view.path)[0]["components"][0]["name"] == "Tilt Relay 2"


def test_location_comes_from_the_unit(linked):
    components.change(linked.view, "c1", unit_name="Bonus Unit")
    components.change(linked.view, "u1", location="Bottom panel")
    cat = catalog(linked)
    assert cat.location(cat.components["c1"]) == "Bottom panel"
    linked.components.choose("c1")
    box = linked.components.details.location
    assert (box.currentText(), box.currentData()) == ("Same as unit (Bottom panel)", "")
    components.change(linked.view, "c1", location="Backbox")
    cat = catalog(linked)
    assert cat.location(cat.components["c1"]) == "Backbox"


def test_by_unit(linked):
    components.change(linked.view, "c1", unit_name="Bonus Unit")
    components.create(linked.view, "Knocker")
    linked.components.grouping.setCurrentIndex(1)
    assert tree(linked) == [
        ("Bonus Unit (1)", [
            ("Tilt Relay (2)", [("Coil: TILT RE.", []), ("Switch A: RE.", [])])]),
        ("Not in a unit (1)", [("Knocker", [])])]
    linked.components.filter.setText("tilt")
    assert [text for text, _ in tree(linked)] == ["Bonus Unit (1)"]


def test_renaming_to_a_name_in_use_offers_to_merge(linked):
    components.change(linked.view, "c1", aliases=["TR"], notes="one", location="Backbox")
    pick(linked, 2)
    type_in(linked.properties.belongs, "Tilt Re 2")
    components.change(linked.view, "c2", notes="two")
    panel = linked.components
    panel.choose("c1")
    panel.details.ask_merge = lambda old, kept: False
    panel.details.name.setText("TILT RE 2")
    panel.commit()
    assert panel.details.name.text() == "Tilt Relay" and len(catalog(linked).entries) == 2
    panel.details.ask_merge = lambda old, kept: True
    panel.details.name.setText("TILT RE 2")
    panel.commit()
    assert entry(linked, "Tilt Re 2") == {
        "id": "c2", "name": "Tilt Re 2", "type": "Relay", "location": "Backbox",
        "aliases": ["Tilt Relay", "TR"], "notes": "two\none"}
    assert [belongs(linked, n) for n in range(3)] == ["c2"] * 3
    assert panel._current == "c2"
    linked.undo_action.trigger()
    assert [belongs(linked, n) for n in range(3)] == ["c1", "c1", "c2"]


def test_delete_key_in_the_list_deletes_the_component_not_the_labels(linked):
    linked.view.select_items(linked.view.label_items)
    linked.docks["Components"].raise_()
    linked.components.choose("c1")
    linked.components.tree.setFocus()
    QTest.keyClick(linked.components.tree, Qt.Key.Key_Backspace)
    assert len(texts(linked)) == 3
    assert not catalog(linked).entries
    assert belongs(linked, 0) is None


def test_deleting_a_unit_keeps_its_components(linked):
    components.change(linked.view, "c1", unit_name="Bonus Unit")
    components.remove(linked.view, "u1")
    assert entry(linked, "Tilt Relay") == {"id": "c1", "name": "Tilt Relay", "type": "Relay"}


def test_choosing_marks_places_and_clicking_one_goes_there(linked):
    panel = linked.components
    row = panel._rows["c1"]
    panel.tree.setCurrentItem(row)
    assert [item.linked for item in linked.view.label_items] == [True, True, False]
    panel.tree.itemClicked.emit(row.child(1), 0)
    assert linked.properties.text.text() == "RE."
    assert panel._current == "c1"


def test_clicking_a_label_shows_its_component(linked):
    panel = linked.components
    pick(linked, 2)
    assert panel._current is None
    pick(linked, 0)
    assert panel._current == "c1" and panel.details.name.text() == "Tilt Relay"
    pick(linked, 2)  # belongs to nothing
    assert panel._current is None and not any(i.linked for i in linked.view.label_items)
    # Chosen in the list, it stays, so that labels can be added to it.
    panel.tree.setCurrentItem(panel._rows["c1"])
    pick(linked, 2)
    assert panel._current == "c1"
    panel.add_button.click()
    assert belongs(linked, 2) == "c1"
    assert not panel.add_button.isEnabled()


def test_rows_stay_open_after_a_change(linked):
    panel = linked.components
    panel.tree.expandItem(panel._rows["c1"])
    group = panel._rows["c1"].parent()
    assert group.isExpanded()
    linked._mark_checked()
    pick(linked, 2)
    linked._mark_checked()
    assert panel._rows["c1"].isExpanded()
    panel.tree.collapseItem(panel._rows["c1"].parent())
    linked.undo_action.trigger()
    assert not panel._rows["c1"].parent().isExpanded()
    assert panel.tree.topLevelItem(0).data(0, KEY) == "group Relay"


def test_new_component(opened):  # noqa: F811
    seen = []
    answer = {"name": "Tilt Relay", "unit": False, "type": "Relay", "unit_name": "Relay Bank Unit",
              "location": "Bottom panel"}
    opened.ask_component = lambda name, labels, location: seen.append((name, labels)) or answer
    opened.view.select_items(opened.view.label_items[:2])
    opened.new_component_action.trigger()
    assert seen[0][1] == 2
    assert entry(opened, "Tilt Relay")["unit"] == "u1"
    assert [belongs(opened, n) for n in range(3)] == ["c1", "c1", None]
    assert opened.components._current == "c1"
    opened.undo_action.trigger()  # all one step
    assert not catalog(opened).entries
    opened.redo_action.trigger()
    pick(opened, 2)
    opened.new_component_action.trigger()  # exists: the label is added to it
    assert belongs(opened, 2) == "c1" and len(catalog(opened).components) == 1


def test_new_component_dialog(app):
    cat = Catalog([{"id": "c1", "name": "Gate Relay"}])
    dialog = NewComponentDialog(cat, "Tilt Switch", 1)
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    assert dialog.choices()["type"] == "Switch"
    dialog.name.setText("Credit Unit")
    assert dialog.choices()["unit"] is True and not dialog.type.isEnabled()
    dialog.name.setText("gate relay")
    assert "already exists" in dialog.hint.text() and ok.isEnabled()
    dialog.name.setText(" ")
    assert not ok.isEnabled()


def test_switching_tabs(linked, pdf):
    linked.components.choose("c1")
    linked.open_path(pdf)
    assert tree(linked) == [] and not linked.components.new_button.isEnabled()
    linked.tabs.setCurrentIndex(0)
    assert len(tree(linked)) == 1


# --- the file -----------------------------------------------------------------


def test_saved_reopened_and_searchable(linked, labelled):
    components.change(linked.view, "c1", aliases=["Slam"], unit_name="Bonus Unit")
    assert linked.save()
    again = LabelFile(labelled)
    assert again.catalog.entries == catalog(linked).entries
    data = read_pdf(labelled)[0]
    assert data["version"] == 2 and data["tool"] == "schematic-ocr 1.2.0"
    assert data["pages"][0]["words"][0]["also"] == ["TILT RELAY"]  # the name is not put there
    found = PdfReader(labelled).pages[0].extract_text()
    assert "Tilt Relay Coil" in found and "Tilt Relay Switch A" in found and "Slam" in found
    # Rename once, and every label follows.
    components.change(linked.view, "c1", name="Slam Relay")
    assert linked.save()
    found = PdfReader(labelled).pages[0].extract_text()
    assert "Slam Relay Coil" in found and "Tilt Relay Coil" not in found


def test_find_uses_components(linked):
    linked._open_find()
    linked.find_bar.box.setText("tilt relay switch a")
    assert linked.find_bar.count.text() == "1 of 1"
    linked.find_bar.box.setText("tiltrelay")
    assert linked.find_bar.count.text().endswith("of 2")


def test_browser_editor_refuses_components(linked, labelled):
    assert linked.save()
    with pytest.raises(SystemExit, match="Schematic Editor"):
        browser_editor.main([labelled, "--no-browser"])


def test_newer_file_is_refused_plainly(window, labelled, tmp_path):
    data = {**read_pdf(labelled)[0], "version": DATA_VERSION + 1}
    path = str(tmp_path / "newer.pdf")
    with pikepdf.open(labelled) as document:
        document.attachments[DATA_NAME] = pikepdf.AttachedFileSpec(
            document, json.dumps(data).encode())
        document.save(path)
    window.open_path(path)
    assert "newer version" in window.output.toPlainText()
    assert window.view.label_items == []
