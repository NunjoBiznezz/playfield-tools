import pikepdf
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from schematic_editor.labels import DATA_NAME, LabelFile


def attach(source, path, data):
    with pikepdf.open(source) as document:
        document.attachments[DATA_NAME] = pikepdf.AttachedFileSpec(document, data)
        document.save(path)
    return str(path)


def click(view, x, y, move=QPoint(0, 0)):
    """Click at a position in points on page 1, or drag from it by `move`."""
    spot = view.mapFromScene(view.pages[0].mapToScene(x, y))
    left = Qt.MouseButton.LeftButton
    QTest.mousePress(view.viewport(), left, pos=spot)
    if not move.isNull():
        QTest.mouseMove(view.viewport(), spot + move)
    QTest.mouseRelease(view.viewport(), left, pos=spot + move)


def test_read_labels(labelled, pdf):
    (labels,) = LabelFile(labelled).pages
    assert labels[0].box == pytest.approx((72, 144, 216, 180))
    assert [label.state for label in labels] == ["checked", "doubtful", "sure"]
    with pytest.raises(ValueError, match="no schematic-ocr words"):
        LabelFile(pdf)


@pytest.mark.parametrize("tool", ["Pan", "Select"])
def test_click_shows_properties(window, labelled, tool):
    window.open_path(labelled)
    window.tool_actions[tool].trigger()
    view, panel = window.view, window.properties
    view.set_zoom(1)
    view.centerOn(view.pages[0].mapToScene(144, 160))
    click(view, 100, 160)
    assert panel.text.text() == "TILT RE."
    assert panel.also.toPlainText() == "TILT RELAY"
    click(view, 194, 162)  # the small box inside the large one
    assert panel.text.text() == "RE."
    click(view, 300, 300)
    assert panel.text.text() == ""


def test_dragging_from_a_label_pans(window, labelled):
    window.open_path(labelled)
    view = window.view
    view.set_zoom(2)
    view.centerOn(view.pages[0].mapToScene(400, 400))
    before = view.verticalScrollBar().value()
    click(view, 215, 179, QPoint(0, -60))
    assert view.verticalScrollBar().value() > before
    assert view.selected_items() == []


def test_selection_follows_the_tab(window, labelled, pdf):
    window.open_path(labelled)
    window.view.label_items[0].setSelected(True)
    window.open_path(pdf)
    assert window.properties.text.text() == ""
    window.tabs.setCurrentIndex(0)
    assert window.properties.text.text() == "TILT RE."
    window.close_tab()
    assert window.properties.text.text() == ""


def test_hidden_labels_are_not_clickable(window, labelled):
    window.open_path(labelled)
    window.show_labels.trigger()
    click(window.view, 100, 160)
    assert window.view.selected_items() == []


def test_bad_label_data_still_opens(window, labelled, tmp_path):
    bad = [b"not json", b"[]", b'{"dpi": 200, "pages": []}']
    for number, data in enumerate(bad):
        assert window.open_path(attach(labelled, tmp_path / f"bad{number}.pdf", data))
        assert window.view.label_items == []
    assert window.output.toPlainText().count("Labels not shown") == 3
