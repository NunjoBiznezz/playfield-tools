import pytest
from PySide6.QtCore import QBuffer
from PySide6.QtGui import QColor, QImage, QPainter

from schematic_ocr.pdfdata import write_pdf

# Lettering 200 x 40, or 40 x 200 if sideways, with a black block where it starts.
BOXES = {
    0: ([300, 300, 500, 340], (300, 300)),
    90: ([300, 500, 340, 700], (300, 500)),  # down the page, so it starts at the top
    180: ([300, 900, 500, 940], (460, 900)),
    270: ([300, 1100, 340, 1300], (300, 1260)),
}


@pytest.fixture
def turned(window, tmp_path):
    image = QImage(1000, 1600, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    for _box, (x, y) in BOXES.values():
        painter.fillRect(x, y, 40, 40, QColor("black"))
    painter.end()
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPG", 95)
    words = [{"text": str(r), "conf": 90, "r": r, "box": box, "src": "ocr"}
             for r, (box, _) in BOXES.items()]
    path = str(tmp_path / "turned.pdf")
    write_pdf(path, [{"jpeg": bytes(buffer.data()), "width": 1000, "height": 1600,
                      "words": words}], 200, {})
    window.open_path(path)
    return window


@pytest.mark.parametrize("rotation", BOXES)
def test_reads_the_right_way_up(turned, rotation):
    item = next(i for i in turned.view.label_items if i.label.rotation == rotation)
    turned.view.select_items([item])
    preview = turned.properties.preview
    assert preview.isVisibleTo(turned.properties)
    image = preview.picture().toImage()
    width, height = image.width(), image.height()
    assert width > 3 * height
    # With a quarter of 40 round it, the block is from 10 to 50 of 220 across, 10 to 50 of 60 down.
    dark = [image.pixelColor(int(width * x), height // 2).lightness() < 100
            for x in (0.02, 0.07, 0.2, 0.3, 0.9)]
    assert dark == [False, True, True, False, False]
    shown = preview.grab().toImage()
    assert shown.pixelColor(1, 1).lightness() > 250


def test_follows_a_turn_and_hides_for_none_or_many(turned):
    view, properties = turned.view, turned.properties
    view.select_items([view.label_items[0]])
    wide = properties.preview.picture().size()
    view.turn_selected()
    tall = properties.preview.picture().size()
    assert wide.width() > wide.height() and tall.width() < tall.height()
    view.select_items(view.label_items[:2])
    assert not properties.preview.isVisibleTo(properties)
    view.scene().clearSelection()
    assert not properties.preview.isVisibleTo(properties)
