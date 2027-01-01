import json

import pytest
from PySide6.QtCore import QBuffer, Qt
from PySide6.QtGui import QColor, QImage
from test_editing import opened  # noqa: F401  (a fixture)

from schematic_editor.printed_tables import find_tables, read_selected
from schematic_editor.review_dialog import KIND, MEANS, NOTE, PICTURE, PRINTED, ReviewDialog
from schematic_ocr.pdfdata import write_pdf

WIDTH = 2000


def word(text, x, y, width=None, height=20, r=0):
    return {"text": text, "conf": 95, "r": r, "src": "ocr",
            "box": [x, y, x + (width or 12 * len(text)), y + height]}


def table():
    """Two tables as OCR leaves them: loose words, misspellings, one cell upside down."""
    return [
        word("ABBREVIATIONS", 300, 100, 400, 40), word("USED", 720, 100, 130, 40),
        word("Adj-Adjustment", 250, 160), word("No.-", 600, 160), word("Mmber", 660, 160),
        word("Bk.", 250, 190), word("Break", 300, 190), word("R.", 600, 190),
        word("P-Reploy", 630, 190),
        word("M-8-Moke", 250, 220), word("Break", 360, 220), word("Kx", 600, 220),
        word("-", 635, 220), word("Kicker", 660, 220),
        word("wng", 250, 250, r=180), word("'0", 300, 250, r=180),
        word("WIRE", 300, 400, 130, 40), word("COLOR", 450, 400, 150, 40),
        word("CODE", 620, 400, 120, 40),
        word("Blu-Blue", 250, 460), word("0-", 600, 460), word("Orange", 640, 460),
        word("P", 250, 490, 15), word("-", 275, 490), word("Pink", 300, 490),
        word("TILT RE.", 250, 900), word("Re - Relay", 1500, 1500),
    ]


def said(rows):
    return [(row.printed, row.meaning, row.sure) for row in rows]


ABBREVIATIONS = [("Adj", "Adjustment", True), ("Bk", "Break", True), ("M-B", "Make Break", True),
                 ("", "", False), ("No.", "Number", True), ("R.P.", "Replay", True),
                 ("Kx", "Kicker", False)]
COLORS = [("Blu", "Blue", True), ("P", "Pink", True), ("O", "Orange", True)]


def turned(words, r):
    """The same page printed sideways or upside down."""
    result = []
    for w in words:
        x0, y0, x1, y1 = w["box"]
        box = {90: [WIDTH - y1, x0, WIDTH - y0, x1], 180: [WIDTH - x1, WIDTH - y1, WIDTH - x0, WIDTH - y0],
               270: [y0, WIDTH - x1, y1, WIDTH - x0]}[r]
        result.append({**w, "box": box, "r": (w["r"] + r) % 360})
    return result


@pytest.mark.parametrize("r", [0, 90, 180, 270])
def test_finds_both_tables_whichever_way_they_run(r):
    words = turned(table(), r) if r else table()
    rows = find_tables(words)
    abbreviations = [row for row in rows if row.kind == "abbreviations"]
    assert sorted(said(abbreviations)) == sorted(ABBREVIATIONS)
    assert sorted(said(row for row in rows if row.kind == "colors")) == sorted(COLORS)
    assert {row.rotation for row in rows} == {r}


def test_selected_labels_are_enough_without_a_heading():
    chosen = [w for w in table() if w["text"] in ("Blu-Blue", "0-", "Orange", "Adj-Adjustment")]
    rows = read_selected(chosen)
    assert {(row.printed, row.meaning, row.kind) for row in rows} == {
        ("Blu", "Blue", "colors"), ("O", "Orange", "colors"),
        ("Adj", "Adjustment", "abbreviations")}
    assert read_selected([]) == [] and find_tables([]) == []


def test_ordinary_labels_are_not_a_table():
    assert find_tables([word("TILT RE.", 10, 10), word("B-R", 90, 90), word("COLOR", 9, 300)]) == []


# --- in the editor --------------------------------------------------------------


@pytest.fixture
def with_tables(window, tmp_path):
    image = QImage(WIDTH, WIDTH, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPG")
    page = {"jpeg": bytes(buffer.data()), "width": WIDTH, "height": WIDTH,
            "words": json.loads(json.dumps(turned(table(), 90)))}
    path = str(tmp_path / "tables.pdf")
    write_pdf(path, [page], 200, {})
    window.open_path(path)
    return window


def test_reading_into_the_glossary(with_tables):
    window, seen = with_tables, []

    def review(found, now):
        dialog = ReviewDialog(found, now)
        seen.extend(image for _, image in found)
        # Type in the one it could not read; leave Kx unticked.
        row = next(n for n in range(dialog.table.rowCount())
                   if not dialog.table.item(n, MEANS).text())
        assert dialog.table.item(row, NOTE).text() == "Could not read"
        dialog.table.item(row, PRINTED).setText("D.U.")
        assert dialog.table.item(row, PICTURE).checkState() == Qt.CheckState.Unchecked
        dialog.table.item(row, MEANS).setText("Drum Unit")
        assert dialog.table.item(row, PICTURE).checkState() == Qt.CheckState.Checked
        return dialog.records()

    window.glossary.ask_review = review
    window.tables_button.click()
    records = window.view.label_file.glossary.records()
    assert ["D.U.", "Drum Unit"] in records["abbreviations"]
    assert ["P", "Pink"] in records["colors"]
    assert "Kx" not in dict(records["abbreviations"])
    assert all(image.width() > image.height() for image in seen)  # turned to read upright
    window.undo_action.trigger()  # all one step
    assert not window.view.label_file.glossary


def test_only_what_is_new_or_different_is_asked(with_tables):
    window, asked = with_tables, []
    window._add_williams()
    table = window.glossary.lists["abbreviations"]
    row = next(r for r in range(table.rowCount()) if table.typed(r, 0) == "Bk")
    table.item(row, 1).setText("Brake")

    def review(found, now):
        dialog = ReviewDialog(found, now)
        for n in range(dialog.table.rowCount()):
            asked.append((dialog.table.item(n, PRINTED).text(), dialog.table.item(n, NOTE).text()))
            if asked[-1][0] == "Bk":
                # Not ticked, as it would change what is there.
                assert dialog.table.item(n, PICTURE).checkState() == Qt.CheckState.Unchecked
                dialog.table.item(n, PICTURE).setCheckState(Qt.CheckState.Checked)
        return dialog.records()

    window.glossary.ask_review = review
    window._read_tables()
    assert sorted(asked) == [("", "Could not read"), ("Bk", "Now says Brake"), ("Kx", ""), ("P", "")]
    assert ("Bk", "Break") in window.view.label_file.glossary.abbreviations


def test_kind_can_be_changed(app):
    rows = [(row, QImageless()) for row in read_selected([word("J-Jumper", 0, 0), word("Y-Yellow", 0, 40)])]
    dialog = ReviewDialog(rows, {"abbreviations": {}, "colors": {}})
    dialog.table.cellWidget(0, KIND).setCurrentIndex(0)
    assert dialog.records() == {"abbreviations": [["J", "Jumper"]], "colors": [["Y", "Yellow"]]}


def QImageless():
    from PySide6.QtGui import QPixmap
    return QPixmap(60, 20)


def test_no_table(opened):  # noqa: F811
    told = []
    opened.glossary.show_problem = told.append
    opened._read_tables()
    assert "Select the labels" in told[0]
