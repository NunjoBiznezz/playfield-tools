import pikepdf
import pytest
from pikepdf import Dictionary, Name, OutlineItem
from test_editing import opened  # noqa: F401  (a fixture)

from schematic_editor import components
from schematic_editor.labels import LabelFile, to_show
from schematic_editor.navigation import _tiles, listing
from schematic_ocr.pdfdata import NAVIGATION, read_pdf


@pytest.fixture
def made(opened):  # noqa: F811
    """A relay with a coil and two switches, and a unit with a row of wiper contacts."""
    view, file = opened.view, opened.view.label_file
    kinds = ["coil", "switch-open", "switch-both", *["contact"] * 5]
    boxes = [(600, 300, 640, 320), (200, 700, 212, 710), (200, 900, 212, 920)]
    boxes += [(300 + 16 * n, 1200, 308 + 16 * n, 1208) for n in range(5)]
    view.add_symbols([file.new_symbol(0, b, k) for b, k in zip(boxes, kinds)], [0] * 8)
    coil, a, b, *row = [item for item in view.label_items if item.label.symbol]
    components.assign(view, [
        ("Gate Relay", "Relay", [(coil, "Coil", ""), (a, "Switch A", ""), (b, "Switch B", "")],
         "Backbox"),
        ("Match Unit \u03a9", "", [(c, f"Contact A{n}", str(n)) for n, c in enumerate(row, 1)]),
    ])
    return opened


def titles(items):
    return [(item.title, titles(item.children)) for item in items]


def links(page):
    return [link for link in page.get("/Annots", []) if NAVIGATION in link]


def test_bookmarks_links_and_index(made, labelled):
    sheets = len(made.view.pages)
    assert made.save() and not made.errors
    with pikepdf.open(labelled) as pdf:
        assert len(pdf.pages) > sheets
        with pdf.open_outline() as outline:
            assert titles(outline.root) == [
                ("Relays (1)", [("Gate Relay", [("Coil", []), ("Switch A", []), ("Switch B", [])])]),
                ("Units (1)", [("Match Unit \u03a9", [(f"Contact A{n} ({n})", [])
                                                     for n in range(1, 6)])]),
                ("Index of components", []),
            ]
        sheet, index = pdf.pages[0], pdf.pages[sheets]
        # Both switches go to the coil, and the rest to the index.
        to_sheet = [link for link in links(sheet) if link.Dest[0].objgen == sheet.obj.objgen]
        assert len(links(sheet)) == 8 and len(to_sheet) == 2
        assert all(link.Dest[0].objgen == sheet.obj.objgen for link in links(index))
        assert len(links(index)) == 4  # one picture for the whole row of contacts
        assert pdf.Root[NAVIGATION].Outlines


def test_opening_it_again_shows_only_the_schematic(made, labelled):
    sheets = len(made.view.pages)
    made.view.select_items([])
    made.show_labels.trigger()
    plain = made.view.grab().toImage()
    made.save()
    made.close_tab()
    assert made.open_path(labelled) and not made.errors
    view = made.view
    assert len(view.pages) == sheets and view.label_file.extras == (True, True)
    view.select_items([])
    assert view.grab().toImage() == plain  # no outlines
    assert view.label_file.additions() == []
    made.show_labels.trigger()
    words = read_pdf(labelled)[0]["pages"][0]["words"]
    view.label_items[0].setSelected(True)
    view.delete_selected()
    made.save()
    made.close_tab()
    made.open_path(labelled)
    with pikepdf.open(labelled) as pdf:
        with pdf.open_outline() as outline:
            assert len(outline.root) == 3  # made anew, not added to
        assert len(links(pdf.pages[0])) == 8
    assert len(read_pdf(labelled)[0]["pages"][0]["words"]) == len(words) - 1


def test_turned_off(made, labelled):
    sheets = len(made.view.pages)
    navigation, outlines = made.extras_actions
    made.save()
    outlines.setChecked(False)
    assert made.save()  # nothing else changed, but this did
    with pikepdf.open(labelled) as pdf:
        assert NAVIGATION not in pdf.pages[0] and len(pdf.pages) > sheets
    navigation.setChecked(False)
    assert not outlines.isEnabled()
    made.save()
    with pikepdf.open(labelled) as pdf:
        assert len(pdf.pages) == sheets and NAVIGATION not in pdf.Root
        assert "/Annots" not in pdf.pages[0] and "/Outlines" not in pdf.Root
    assert made.settings.value("saved pdf/navigation", type=bool) is False


def test_what_others_added_is_still_noticed(made, labelled):
    made.save()
    with pikepdf.open(labelled, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Annots.append(pdf.make_indirect(
            Dictionary(Type=Name.Annot, Subtype=Name.Text, Rect=[0, 0, 9, 9], Contents="Mine")))
        with pdf.open_outline() as outline:
            outline.root.append(OutlineItem("Mine", 0))
        pdf.save(labelled)
    assert LabelFile(labelled).additions() == ["notes, highlights or links", "bookmarks"]


def test_labels_are_saved_even_if_it_fails(made, labelled, monkeypatch):
    def fail(*_args, **_more):
        raise RuntimeError("no luck")
    monkeypatch.setattr("schematic_editor.labels.add_navigation", fail)
    assert made.save() and "no luck" in made.output.toPlainText()
    assert LabelFile(labelled).extras == (False, False)
    assert len(LabelFile(labelled).catalog.components) == 1


def test_no_components_no_index(opened, labelled):  # noqa: F811
    opened.save()
    with pikepdf.open(labelled) as pdf:
        assert len(pdf.pages) == len(opened.view.pages) and "/Outlines" not in pdf.Root
    assert LabelFile(labelled).extras == (True, True)  # so it isn't saved again and again


def test_long_lists_go_over_several_pages(made):
    file = made.view.label_file
    many = [file.new_symbol(0, (100, 50 + 12 * n, 110, 60 + 12 * n), "switch-open")
            for n in range(60)]
    made.view.add_symbols(many, [0] * 60)
    new = [item for item in made.view.label_items if item.label.symbol][-60:]
    components.assign(made.view, [("Big Relay", "Relay", [(i, "", "") for i in new])])
    big = next(one for one in listing(file) if one.name == "Big Relay")
    assert len(_tiles(big)) == 60 and made.save()
    with pikepdf.open(file.path) as pdf:
        assert sum(len(links(page)) for page in list(pdf.pages)[len(file.pages):]) == 64


def test_to_show_leaves_other_files_alone(pdf):
    with open(pdf, "rb") as file:
        content = file.read()
    assert to_show(content) is content and to_show(b"no pdf") == b"no pdf"
