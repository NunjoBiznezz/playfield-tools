import shutil

import pytest
from PySide6.QtCore import QBuffer, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu
from test_editing import opened, pick, words  # noqa: F401  (opened is a fixture)
from test_label_tools import drag

from schematic_editor import components
from schematic_editor.labels import LabelFile
from schematic_editor.symbol_search import SymbolReview, search
from schematic_ocr import editor as browser_editor
from schematic_ocr.pdfdata import read_pdf, write_pdf


def contact(painter, x, y, closed):
    """Two short bars in a wire, with a stroke through them when closed."""
    painter.setPen(QPen(QColor("black"), 3))
    painter.drawLine(x - 30, y, x - 5, y)
    painter.drawLine(x + 5, y, x + 30, y)
    painter.drawLine(x - 5, y - 11, x - 5, y + 11)
    painter.drawLine(x + 5, y - 11, x + 5, y + 11)
    if closed:
        painter.drawLine(x - 13, y + 11, x + 13, y - 11)


def around(x, y):
    return [x - 20, y - 15, x + 20, y + 15]


@pytest.fixture(scope="module")
def drawn(app, tmp_path_factory):
    """A page of contacts among wires, circles and lettering, and where they are."""
    image = QImage(1600, 2000, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    places = {}
    for row in range(16):
        y = 90 + row * 118
        painter.setPen(QPen(QColor("black"), 3))
        painter.drawLine(40, y, 1560, y)
        for column in range(6):
            x = 140 + column * 250 + (row * 37) % 60
            painter.fillRect(x - 30, y - 15, 60, 30, QColor("white"))
            places[x, y] = (row + column) % 3 == 0
            contact(painter, x, y, places[x, y])
            painter.drawText(x - 25, y - 22, "GATE RE")
            painter.drawEllipse(x + 90, y - 14, 28, 28)
            painter.drawLine(x + 150, y, x + 150, y + 60)
    painter.end()
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPG", 95)
    page = {"jpeg": bytes(buffer.data()), "width": 1600, "height": 2000, "words": []}
    path = tmp_path_factory.mktemp("drawn") / "drawn.pdf"
    write_pdf(str(path), [page], 200, {})
    return str(path), places


def symbols(window):
    return [item for item in window.view.label_items if item.label.symbol]


def add(window, start, end, kind):
    """Draw with the Symbol tool and choose from its menu."""
    window.tool_actions["Symbol"].trigger()
    drag(window.view, start, end)
    menu = window.symbol_menu()
    next(a for a in menu.actions() if a.text() == kind).trigger()
    for widget in window.app_popups():
        widget.close()


@pytest.fixture
def popups(window):
    """Lets `add` close the real menu, which a drag has opened."""
    window.app_popups = lambda: [
        w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu) and w.isVisible()
    ]


def test_draw_undo_and_save(opened, popups, labelled):
    add(opened, (300, 200), (330, 220), "Coil")
    item, = symbols(opened)
    assert item.label.symbol == "coil" and item.isSelected() and item.toolTip() == "Coil"
    assert not opened.properties.text.isVisible() and opened.properties.similar_button.isVisible()
    opened.undo_group.undo()
    assert not symbols(opened)
    opened.undo_group.redo()
    assert opened.save()
    data = read_pdf(labelled)[0]
    assert data["version"] == 3
    stored = data["pages"][0]["words"][-1]
    assert stored["symbol"] == "coil" and stored["text"] == ""
    again = LabelFile(labelled).pages[0][-1]
    assert again.symbol == "coil" and again.state == "symbol"


def test_dismissing_the_menu_adds_nothing(opened, popups, app):
    opened.tool_actions["Symbol"].trigger()
    drag(opened.view, (300, 200), (330, 220))
    menu, = opened.app_popups()
    menu.close()
    QTest.qWait(30)
    assert not symbols(opened) and opened.view._draft is None
    assert opened.view.undo_stack.isClean()


def test_choosing_from_the_real_menu(opened, popups):
    opened.tool_actions["Symbol"].trigger()
    drag(opened.view, (300, 200), (330, 220))
    menu, = opened.app_popups()
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton,
                     pos=menu.actionGeometry(menu.actions()[5]).center())
    QTest.qWait(30)
    assert [item.label.symbol for item in symbols(opened)] == ["lamp"]


def test_a_symbol_is_not_lettering(opened, popups):
    add(opened, (300, 200), (330, 220), "Lamp")
    view = opened.view
    for item in view.label_items[:1] + symbols(opened):
        item.setSelected(True)
    assert "can't be joined" in view.join_problem()
    assert not opened.properties.join_button.isVisible()


def test_change_what_it_is(opened, popups):
    add(opened, (300, 200), (330, 220), "Lamp")
    box = opened.properties.symbol
    box.activated.emit(box.findData("fuse"))
    assert symbols(opened)[0].label.symbol == "fuse"
    opened.undo_group.undo()
    assert symbols(opened)[0].label.symbol == "lamp"


def test_a_file_without_symbols_stays_version_2(opened, labelled):
    pick(opened, 0)
    opened.properties.check_button.click()
    opened.view.undo_stack.resetClean()
    opened.save()
    assert read_pdf(labelled)[0]["version"] == 2


def test_browser_editor_refuses_symbols(opened, popups, labelled):
    add(opened, (300, 200), (330, 220), "Coil")
    opened.save()
    with pytest.raises(SystemExit, match="symbols"):
        browser_editor.main([labelled, "--no-browser"])


def test_finds_all_and_tells_open_from_closed(drawn):
    path, places = drawn
    image = LabelFile(path).page_image(0)
    for closed, kind in ((False, "switch-open"), (True, "switch-closed")):
        sample = next(place for place, is_closed in places.items() if is_closed == closed)
        found = search(image, [around(*sample)], kind, [around(*sample)])
        sure = {}
        for box, what, score, _turned in found:
            if score >= 0.5:
                middle = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                near = min(places, key=lambda p: abs(p[0] - middle[0]) + abs(p[1] - middle[1]))
                assert abs(near[0] - middle[0]) + abs(near[1] - middle[1]) < 12, middle
                sure[near] = what == "switch-closed"
        assert sample not in sure
        # On so clean a drawing the plain ones teach it that a stroke is wrong, but the struck
        # ones teach it both. It must at least not call any of them what they are not.
        others = {p: c for p, c in places.items() if p != sample and (closed or not c)}
        assert len(sure) >= 0.95 * len(others)
        assert all(others[place] == c for place, c in sure.items())


def test_blank_or_tiny_sample_finds_nothing(drawn):
    image = LabelFile(drawn[0]).page_image(0)
    assert search(image, [[1, 1, 30, 30]], "coil", []) == []


def test_find_similar_adds_the_ticked_ones(window, popups, drawn, tmp_path, app):
    path, places = drawn
    copy = str(tmp_path / "copy.pdf")
    shutil.copy(path, copy)
    window.open_path(copy)
    x, y = next(place for place, closed in places.items() if closed)
    box = [v * 72 / 200 for v in around(x, y)]
    view = window.view
    view.add_symbols([view.label_file.new_symbol(0, box, "switch-closed")], [0], select=True)
    seen = []

    def review(image, found):
        dialog = SymbolReview(image, found, window)
        seen.append(dialog)
        first = dialog.lists["switch-open"].item(0)
        first.setCheckState(Qt.CheckState.Unchecked)
        return dialog.chosen()

    window.ask_symbols = review
    window._find_similar()
    assert window.search.wait(60000)
    app.processEvents()
    assert not window.errors and window.search is None
    added = len(symbols(window)) - 1
    assert added == len(seen[0].chosen()) > 80
    assert {item.label.symbol for item in symbols(window)} == {"switch-open", "switch-closed"}
    view.undo_stack.undo()
    assert len(symbols(window)) == 1


def test_review_moves_between_kinds(app, drawn):
    image = LabelFile(drawn[0]).page_image(0)
    found = [((100, 100, 140, 130), "switch-open", 0.9, False),
             ((1590, 1990, 1600, 2000), "switch-open", 0.4, False)]
    dialog = SymbolReview(image, found)
    assert dialog.chosen() == [((100, 100, 140, 130), "switch-open", False)]
    grid = dialog.lists["switch-open"]
    assert grid.item(0).checkState() == Qt.CheckState.Unchecked  # the least certain first
    grid.item(1).setSelected(True)
    dialog.move_selected()
    assert dialog.chosen() == [((100, 100, 140, 130), "switch-closed", False)]
    assert "1 of 1" in dialog.tabs.tabText(1)


def test_change_labels_to_symbols(opened):
    view = opened.view
    before = [item.label.word for item in view.label_items]
    view.select_items(view.label_items[1:3])
    opened.properties.symbol_button.menu().actions()[4].trigger()
    assert [item.label.symbol for item in view.label_items] == ["", "contact", "contact"]
    assert view.label_items[1].label.word["box"] == before[1]["box"]
    assert opened.properties.symbol.isVisibleTo(opened.properties)
    assert not opened.properties.symbol_button.isVisibleTo(opened.properties)
    view.undo_stack.undo()
    assert [item.label.word for item in view.label_items] == before


def test_change_to_symbol_from_the_right_click_menu(opened):
    pick(opened, 0)
    menu = opened.label_menu()
    kinds = next(a.menu() for a in menu.actions() if a.text() == "Change to Symbol")
    next(a for a in kinds.actions() if a.text() == "Lamp").trigger()
    assert opened.view.label_items[0].label.symbol == "lamp"
    assert "Change to Symbol" not in [a.text() for a in opened.label_menu().actions()]


def test_contact_takes_the_place_of_the_o_it_was_read_as(opened):
    view, file = opened.view, opened.view.label_file
    view.add_label(0, (301, 301, 309, 309), "O")
    view.add_label(0, (310, 305, 318, 313), "2")
    view.add_symbols([file.new_symbol(0, (300, 300, 310, 310), "contact")], [0])
    texts = [item.label.text for item in view.label_items]
    assert "O" not in texts and "2" in texts and len(symbols(opened)) == 1
    view.undo_stack.undo()
    assert "O" in [item.label.text for item in view.label_items] and not symbols(opened)


def test_a_contact_has_a_label_that_can_be_changed_or_blank(opened, labelled):
    view, file, properties = opened.view, opened.view.label_file, opened.properties
    view.add_label(0, (309, 309, 320, 317), "20")
    places = [(300, 300, 310, 310), (340, 300, 350, 310)]
    view.add_symbols([file.new_symbol(0, box, "contact") for box in places], [0, 0])
    first, second = symbols(opened)
    assert (first.label.mark, second.label.mark) == ("20", "")
    assert first.toolTip() == "Wiper contact: 20"
    view.select_items([second])
    assert properties.mark.isVisibleTo(properties) and properties.mark.text() == ""
    properties.mark.setText("B")
    properties.mark.editingFinished.emit()
    assert second.label.mark == "B"
    view.undo_stack.undo()
    assert second.label.mark == ""
    view.undo_stack.redo()
    components.assign(view, [("Match Unit", "", [(second, "Contact A2", "B")])])
    assert "Match Unit Contact A2 B" in file.terms(second.label)
    unit = second.label.word["component"]
    assert opened.components._rows[unit].child(0).text(0) == "Contact A2: B"
    view.select_items([first])
    properties.mark.setText("")
    opened.save()  # keeps what was being typed
    saved = LabelFile(labelled)
    assert [label.mark for label in saved.pages[0] if label.symbol] == ["", "B"]


def test_labels_made_into_contacts_keep_or_find_their_label(opened):
    view = opened.view
    view.add_label(0, (300, 300, 310, 310), "O")
    view.add_label(0, (309, 309, 320, 317), "18")
    view.add_label(0, (400, 300, 410, 310), "7")
    circle, number, seven = view.label_items[-3:]
    view.select_items([circle, seven])
    view.make_symbols("contact")
    assert (circle.label.mark, seven.label.mark) == ("18", "7") and number.label.text == "18"


def test_make_break_replaces_its_halves(opened):
    view, file = opened.view, opened.view.label_file
    halves = [((300, 300, 312, 310), "switch-open"), ((300, 312, 312, 322), "switch-closed"),
              ((300, 340, 312, 350), "switch-open")]
    view.add_symbols([file.new_symbol(0, box, kind) for box, kind in halves], [0] * 3)
    id = components.create(view, "Change Relay", type="Relay", items=symbols(opened)[:1])
    components.set_part(view, symbols(opened)[:1], "Switch B")
    view.add_symbols([file.new_symbol(0, (298, 298, 314, 324), "switch-both")], [0])
    other, both = symbols(opened)
    assert (other.label.symbol, both.label.symbol) == ("switch-open", "switch-both")
    assert both.label.word["component"] == id and both.label.word["part"] == "Switch B"
    assert both.toolTip().startswith("Switch, make-break")
    view.undo_stack.undo()
    assert len(symbols(opened)) == 3


def test_a_symbol_can_be_turned(opened):
    """Its own label may run down the page: TILT in a lamp."""
    view, panel = opened.view, opened.properties
    label = view.label_items[0]
    view.select_items([label])
    view.turn_selected(90)
    view.make_symbols("lamp")
    assert label.label.rotation == 90 and label.label.mark
    assert panel.direction.isVisibleTo(panel) and panel.direction.currentData() == 90
    view.turn_selected(0)
    assert label.label.rotation == 0


def test_handles_with_the_symbol_tool_after_a_click(opened, popups):
    view = opened.view
    add(opened, (300, 200), (330, 220), "Lamp")
    lamp, = symbols(opened)
    corner = view._on_screen(lamp).bottomRight().toPoint()
    # Just drawn: another one can start right at its corner.
    assert lamp.isSelected() and view._side_at(corner) is None
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                     pos=view._on_screen(lamp).center().toPoint())
    QTest.qWait(20)
    assert view._side_at(corner) == "se" and len(symbols(opened)) == 1
    before = lamp.rect.width()
    view.grab()  # draws the handles
    view.mousePressEvent(mouse("MouseButtonPress", corner))
    view.mouseMoveEvent(mouse("MouseMove", corner + QPoint(20, 10)))
    view.mouseReleaseEvent(mouse("MouseButtonRelease", corner + QPoint(20, 10)))
    assert lamp.rect.width() > before and len(symbols(opened)) == 1
    assert not opened.app_popups()
    opened.tool_actions["Select"].trigger()
    view.select_items([])
    view.select_items([lamp])
    assert view._side_at(view._on_screen(lamp).bottomRight().toPoint()) == "se"


def mouse(kind, at):
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    return QMouseEvent(
        getattr(QEvent.Type, kind), QPointF(at), none if kind == "MouseMove" else left,
        none if kind == "MouseButtonRelease" else left, Qt.KeyboardModifier.NoModifier)
