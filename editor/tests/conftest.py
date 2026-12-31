import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QEvent, QMarginsF, QSettings, QSizeF
from PySide6.QtGui import QColor, QImage, QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import QApplication, QMessageBox

from schematic_editor.main_window import MainWindow
from schematic_ocr.pdfdata import write_pdf


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MainWindow(settings)
    window.errors = []
    window.show_error = lambda title, text: window.errors.append(title)
    window.ask_unsaved = lambda name: QMessageBox.StandardButton.Discard
    window.show()
    yield window
    window.close()
    window.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def pdf(app, tmp_path):
    """Two 24 x 60 in pages, each with a red square 10 in across and 40 in down."""
    path = tmp_path / "Tall & wide.pdf"
    writer = QPdfWriter(str(path))
    writer.setResolution(72)
    writer.setPageSize(QPageSize(QSizeF(24, 60), QPageSize.Unit.Inch))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    painter = QPainter(writer)
    painter.fillRect(720, 2880, 72, 72, QColor("red"))
    writer.newPage()
    painter.fillRect(720, 2880, 72, 72, QColor("red"))
    painter.end()
    return str(path)


# At 200 dpi, 200 pixels is 72 points.
WORDS = [
    {"text": "TILT RE.", "conf": 97, "r": 0, "box": [200, 400, 600, 500], "src": "ocr",
     "also": ["TILT RELAY"], "ok": True, "h": 60},
    {"text": "RE.", "conf": 50, "r": 90, "box": [500, 420, 580, 480], "src": "ocr"},
    {"text": "BLU-Y", "conf": 90, "r": 0, "box": [200, 900, 400, 950], "src": "ocr"},
]


@pytest.fixture
def labelled(app, tmp_path):
    """One 10 x 20 in page with labels, built by schematic-ocr itself."""
    image = QImage(2000, 4000, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPG")
    page = {"jpeg": bytes(buffer.data()), "width": 2000, "height": 4000, "words": WORDS}
    path = tmp_path / "labelled.pdf"
    write_pdf(str(path), [page], 200, {"tool": "schematic-ocr 1.2.0", "engine": "test"})
    return str(path)
