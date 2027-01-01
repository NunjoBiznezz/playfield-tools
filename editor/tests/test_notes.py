from test_editing import opened, pick  # noqa: F401  (opened is a fixture)
from test_suggest import label, names, symbol

from schematic_editor import components
from schematic_ocr.pdfdata import read_pdf


def test_mark_notes_and_save(opened, labelled):  # noqa: F811
    view, panel = opened.view, opened.properties
    items = view.label_items[:2]
    components.link(view, items[:1], "Tilt Relay")
    view.select_items(items)
    assert panel.note.isVisibleTo(panel) and not panel.note.isChecked()
    panel.note.click()
    assert all(item.label.is_note for item in items) and panel.note.isChecked()
    assert "component" not in items[0].label.word
    assert not panel.belongs.isVisibleTo(panel) and not panel.symbol_button.isVisibleTo(panel)
    opened.save()
    assert [bool(w.get("note")) for w in read_pdf(labelled)[0]["pages"][0]["words"]] == [
        True, True, False]
    view.undo_stack.undo()
    assert not items[1].label.is_note and "component" in items[0].label.word


def test_from_the_right_click_menu(opened):  # noqa: F811
    pick(opened, 0)
    def note():
        menu = opened.label_menu()
        return next(a for a in menu.actions() if a.text() == "Note"), menu
    action, _menu = note()
    action.trigger()
    assert opened.view.label_items[0].label.is_note
    action, _menu = note()
    assert action.isChecked()
    action.trigger()
    assert not opened.view.label_items[0].label.is_note
    opened.view.grab()


def test_linking_a_note_makes_it_a_label_again(opened):  # noqa: F811
    view, item = opened.view, opened.view.label_items[0]
    view.set_note([item], True)
    components.link(view, [item], "Tilt Relay")
    assert not item.label.is_note and "component" in item.label.word


def test_joined_notes_are_a_note(opened):  # noqa: F811
    view = opened.view
    view.set_note(view.label_items[:2], True)
    join = view.label_file.joined_label
    labels = [item.label for item in view.label_items]
    assert join(labels[:2]).is_note and not join(labels).is_note


def test_a_note_names_nothing():
    above = label("GATE RE.", 100, 100, note=True)
    assert names([above, symbol("coil", 110, 110)]) == []
