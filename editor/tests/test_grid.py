from types import SimpleNamespace

from PySide6.QtCore import QPointF
from test_editing import opened  # noqa: F401  (a fixture)

from schematic_editor.grid import Grid
from schematic_editor.pdf_view import ChangeLabels, LabelItem

WIDTH, HEIGHT = 1000, 3000


def mark(text, x, y, on_grid=None):
    return SimpleNamespace(text=text, box=(x - 5, y - 5, x + 5, y + 5), on_grid=on_grid, rotation=90,
                           is_note=False)


def side(numbers, step=120, x=10):
    return [mark(str(n), x, 50 + step * n) for n in numbers]


def top(letters, step=130, y=10):
    return [mark(c, 20 + step * (ord(c) - 64), y) for c in letters]


def at(x, y):
    return x - 15, y - 5, x + 15, y + 5


def test_numbers_down_and_letters_across():
    grid = Grid(side(range(1, 25)) + top("ABCDEFG"), WIDTH, HEIGHT)
    assert grid.place(at(20 + 130 * 7, 50 + 120 * 23)) == "G-23"
    assert grid.place(at(20 + 130 * 7 + 50, 50 + 120 * 23 - 50)) == "G-23"
    assert grid.place(at(150, 20)) == "A-1"  # above the first mark


def test_numbers_across_and_letters_down():
    marks = [mark(str(n), 100 * n, 10) for n in range(1, 9)]
    marks += [mark(c, 10, 300 * (ord(c) - 64)) for c in "ABCDE"]
    assert Grid(marks, WIDTH, HEIGHT).place(at(300, 600)) == "B-3"


def test_missed_and_misread_marks():
    marks = side([12, 14, 17, 21, 22, 23]) + [mark("81", 10, 50 + 120 * 18), mark("5", 12, 2000)]
    grid = Grid(marks + top("ACDG") + [mark("F", 500, 12)], WIDTH, HEIGHT)
    assert grid.place(at(20 + 130 * 6, 50 + 120 * 5)) == "F-5"


def test_only_what_is_known():
    assert Grid(side(range(3, 9)) + top("AB"), WIDTH, HEIGHT).place(at(500, 410)) == "Row 3"
    assert Grid(top("AB"), WIDTH, HEIGHT).place(at(500, 410)) == ""


def test_numbers_in_the_drawing_are_not_marks():
    inside = [mark(str(n), 500, 100 * n) for n in range(1, 9)]
    assert Grid(inside, WIDTH, HEIGHT).place(at(500, 400)) == ""


def test_shown_and_kept_up_to_date(opened):  # noqa: F811
    view = opened.view  # 720 x 1440 points
    opened._show_position(0, QPointF(300, 300))
    assert opened.position_label.text().startswith("Page 1")
    item = view.label_items[0]
    item.setSelected(True)
    assert "At " not in opened.properties.summary.text()
    for n in range(1, 6):
        box = (5, 200 * n - 5, 15, 200 * n + 5)
        label = view.label_file.new_label(0, box, str(n))
        view.put_items([*view.label_items, LabelItem(label, view.pages[0])])
    opened.properties.refresh()
    assert opened.properties.summary.text().endswith("At Row 1")
    opened._show_position(0, QPointF(300, 590))
    assert opened.position_label.text().startswith("Row 3   Page 1")
    view.put_items(view.label_items[:3])
    opened._show_position(0, QPointF(300, 590))
    assert opened.position_label.text().startswith("Page 1")


def test_marks_have_names():
    b, row = mark("B", 20 + 260, 10), mark("8", 10, 50 + 120 * 8)
    stray = mark("5", 10, 2000)
    grid = Grid([*side(range(1, 8)), row, *top("ACD"), b, stray], WIDTH, HEIGHT)
    assert (grid.name(b), grid.name(row), grid.name(stray)) == ("Column B", "Row 8", "")


def test_marks_that_somebody_pointed_out():
    # Two are enough, and they need not be at the edge.
    told = [mark("2", 200, 300, True), mark("8", 200, 900, True)]
    assert Grid(told, WIDTH, HEIGHT).place(at(500, 600)) == "Row 5"
    assert Grid(told[:1], WIDTH, HEIGHT).place(at(500, 600)) == ""
    # And one that they said is none leaves too few.
    marks = side(range(1, 5))
    assert Grid(marks, WIDTH, HEIGHT).place(at(500, 290)) == "Row 2"
    marks[0].on_grid = False
    assert Grid(marks, WIDTH, HEIGHT).place(at(500, 290)) == ""


def test_marking_one_in_properties(opened):  # noqa: F811
    view, box = opened.view, opened.properties.on_grid
    for n in (2, 8):
        view.add_label(0, (100, 100 * n - 5, 110, 100 * n + 5), str(n))
    two, eight = view.label_items[-2:]
    view.select_items([view.label_items[0]])
    assert not box.isVisibleTo(opened.properties)
    view.select_items([two])
    assert box.isVisibleTo(opened.properties) and not box.isChecked()
    box.click()
    assert "out of step" in opened.properties.summary.text()
    view.select_items([eight])
    box.click()
    assert box.isChecked() and "Grid mark: Row 8" in opened.properties.summary.text()
    assert not opened.properties.belongs.isVisibleTo(opened.properties)
    assert view.place_at(0, (300, 495, 310, 505)) == "Row 5"
    view.undo_stack.undo()
    assert view.place_at(0, (300, 495, 310, 505)) == "" and not box.isChecked()
    view.grab()  # draws the outlines


def test_two_that_were_pointed_out_outvote_strays():
    told = [mark("B", 280, 10, True), mark("G", 930, 10, True)]
    strays = [mark(c, x, 12) for c, x in (("C", 300), ("D", 460), ("E", 620), ("F", 780))]
    grid = Grid([*side(range(1, 9)), *told, *strays], WIDTH, HEIGHT)
    assert grid.place(at(540, 290)) == "D-2"


def test_ticking_a_misread_mark_corrects_it(opened):  # noqa: F811
    view, box = opened.view, opened.properties.on_grid
    def add(text, y, x=2):
        view.add_label(0, (x, y - 6, x + 8, y + 6), text)
        return view.label_items[-1]
    for n in (1, 2, 4, 5, 7):
        item = add(str(n), 100 * n)
        view.undo_stack.push(ChangeLabels(view, "", [(item, item.label.turned(90))]))
    wrong, symbol, between = add("t3", 304), add("9", 600), add("t3", 450)
    inside = add("t3", 300, x=300)
    view.select_items([symbol])
    view.make_symbols("other")
    for item in (between, inside):
        view.select_items([item])
        assert not box.isVisibleTo(opened.properties)
    view.select_items([wrong, symbol])
    assert box.isVisibleTo(opened.properties) and not box.isChecked()
    box.click()
    assert [(i.label.text, i.label.rotation, i.label.symbol) for i in (wrong, symbol)] == [
        ("3", 90, ""), ("6", 90, "")]
    assert view.grid_mark(wrong) == "Row 3" and box.isChecked()
    view.undo_stack.undo()
    assert wrong.label.text == "t3" and symbol.label.symbol == "other"
