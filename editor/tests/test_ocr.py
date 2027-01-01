import os
import shutil
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QColor, QFont, QImage, QPageSize, QPainter, QPdfWriter
from PySide6.QtTest import QTest
from test_editing import words

from schematic_editor import main_window, ocr

needs_tesseract = pytest.mark.skipif(
    not (shutil.which("tesseract") and shutil.which("pdftoppm")), reason="needs Tesseract, Poppler"
)

# Stands in for schematic-ocr: says what it says, then does as it is told.
FAKE = """
import sys, time, shutil
print("Engine: fake", flush=True)
print("Page 1/1: page-1.png", flush=True)
for turn in (0, 90):
    print(f"    OCR pass at {turn} degrees...", flush=True)
    for n in (4, 8):
        print(f"\\r      {n}/8 tiles", end="", flush=True)
        time.sleep(0.05)
    print(flush=True)
"""


@pytest.fixture
def scan(app, tmp_path):
    """A picture of two words on a 6 x 3 in page, with no text in it."""
    image = QImage(1200, 600, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    font = QFont()
    font.setPixelSize(70)
    painter.setFont(font)
    painter.drawText(100, 200, "RELAY")
    painter.drawText(600, 450, "MOTOR")
    painter.end()
    path = tmp_path / "scan.pdf"
    writer = QPdfWriter(str(path))
    writer.setResolution(200)
    writer.setPageSize(QPageSize(QSizeF(6, 3), QPageSize.Unit.Inch))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    painter = QPainter(writer)
    painter.drawImage(0, 0, image)
    painter.end()
    return str(path)


@pytest.fixture
def fake(window, scan, tmp_path, monkeypatch):
    """Opens the scan, and runs the given ending in place of schematic-ocr."""
    window.open_path(scan)
    target = str(tmp_path / "scan searchable.pdf")
    window.ask_ocr = lambda source, has_labels: {"target": target, "engine": "fake", "dpi": 200}
    monkeypatch.setattr(main_window, "missing_tools", lambda: None)

    def start(ending):
        folder = tmp_path / "fake" / "schematic_ocr"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "__init__.py").write_text("")
        (folder / "__main__.py").write_text(FAKE + ending)
        monkeypatch.setenv("PYTHONPATH", str(folder.parent))
        window.make_searchable()
        return target

    return start


def wait(window, seconds=60):
    for _ in range(seconds * 20):
        if window.ocr_job is None:
            return
        QTest.qWait(50)
    pytest.fail("the scan was never finished")


@needs_tesseract
def test_reads_a_scan_from_start_to_finish(window, scan, tmp_path):
    before = Path(scan).read_bytes()
    window.open_path(scan)
    assert window.notice.isVisible()
    window.ask_ocr = lambda source, has_labels: {
        "target": ocr.free_name(source), "engine": "tesseract", "dpi": 200}
    window.make_searchable()
    assert window.ocr_bar.isVisible() and not window.ocr_action.isEnabled()
    wait(window)
    assert window.errors == []
    assert window.tabs.count() == 2
    assert window.view.path == os.path.realpath(tmp_path / "scan searchable.pdf")
    assert window.notice_button.isHidden() and not window.ocr_bar.isVisible()
    assert {"RELAY", "MOTOR"} <= {word["text"] for word in words(window.view.path)}
    # Then it can be edited like any other.
    item = next(i for i in window.view.label_items if i.label.text == "RELAY")
    window.view.edit_label(item, "RELAY 2", [])
    assert window.save()
    assert Path(scan).read_bytes() == before


def test_progress_and_result(fake, window, labelled):
    seen = []
    target = fake(f"shutil.copy({labelled!r}, sys.argv[2])")
    window.ocr_job.progress.connect(lambda part, doing: seen.append((part, doing)))
    wait(window)
    assert os.path.exists(target)
    assert (0.125, "Reading pass 1 of 4") in seen
    assert (0.5, "Reading pass 2 of 4") in seen
    assert [part for part, _ in seen] == sorted(part for part, _ in seen)
    assert "tiles" not in window.output.toPlainText()
    assert len(window.view.label_items) == 3


def test_failure_is_explained_and_leaves_nothing(fake, window, tmp_path):
    target = fake("sys.exit('Error: no lettering today')")
    folder = window.ocr_job._folder.name
    wait(window)
    assert window.errors == ["Could not read scan.pdf"]
    assert "no lettering today" in window.output.toPlainText()
    assert not os.path.exists(target) and not os.path.exists(folder)
    assert window.ocr_action.isEnabled()


def test_no_internet_for_the_models(fake, window):
    fake("raise OSError('<urlopen error [Errno 8] nodename nor servname provided>')")
    wait(window)
    assert "needs the internet" in window.output.toPlainText()


@pytest.mark.skipif(os.name != "posix", reason="process groups")
def test_cancel_stops_everything(fake, window, tmp_path):
    # It starts a program of its own, as the real one starts Tesseract.
    note = tmp_path / "pid"
    target = fake(
        "import subprocess\n"
        f"p = subprocess.Popen([{sys.executable!r}, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(note)!r}, 'w').write(str(p.pid)); time.sleep(60)"
    )
    folder = window.ocr_job._folder.name
    for _ in range(100):
        if note.exists() and note.read_text():
            break
        QTest.qWait(50)
    window.ocr_cancel.click()
    wait(window, 5)
    assert window.errors == []
    assert not os.path.exists(target) and not os.path.exists(folder)
    state = Path(f"/proc/{note.read_text()}/stat")
    assert not state.exists() or state.read_text().split()[2] == "Z"


def test_quitting_while_reading(fake, window):
    fake("time.sleep(60)")
    window.ask_stop_ocr = lambda: False
    assert not window.close()
    assert window.ocr_job is not None
    window.ask_stop_ocr = lambda: True
    assert window.close()


def test_notice(window, scan, labelled):
    window.open_path(scan)
    assert window.notice.isVisible()
    window._dismiss_notice()
    assert not window.notice.isVisible()
    window.open_path(labelled)  # has labels, so what it lacks is a glossary
    assert window.notice_button.isHidden() and window.glossary_button.isVisible()
    window.glossary_button.click()
    assert not window.notice.isVisible()
    window.close_tab()
    window.close_tab()
    assert window.tabs.count() == 0
    assert not window.notice.isVisible() and not window.ocr_action.isEnabled()


def test_dialog_choices(app, scan, tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "engines", lambda: [("doctr", "docTR"), ("tesseract", "Tesseract")])
    (tmp_path / "scan searchable.pdf").write_text("taken")
    choices = ocr.OcrDialog(scan, False).choices()
    assert choices == {
        "target": str(tmp_path / "scan searchable 2.pdf"), "engine": "doctr", "dpi": 200}
    assert ocr.scan_resolution(scan) == pytest.approx(200, abs=2)


def test_missing_tools_are_named(monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda *args, **kwargs: None)
    assert "Poppler" in ocr.missing_tools()


def test_checking_starts_with_the_doubtful_ones(window, labelled):
    window.open_path(labelled)
    view = window.view
    view.select_items([view.label_items[1]])  # past it: the sure one comes next on the page
    assert view.next_to_check()
    assert window.properties.text.text() == "RE."
    window.check_action.trigger()
    assert view.next_to_check()
    assert window.properties.text.text() == "BLU-Y"
