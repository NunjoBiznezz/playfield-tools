"""Reading the ABBREVIATIONS USED and WIRE COLOR CODE tables printed on a schematic.

Works from the labels OCR found, which on a fresh scan are loose words, some misspelled and
some read upside down. So what comes out is a suggestion, for a person to check against the
picture of each row.
"""

import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

from schematic_ocr.glossary import WILLIAMS, letters

COLOR_NAMES = {
    "RED", "BLUE", "YELLOW", "GREEN", "WHITE", "BROWN", "ORANGE", "BLACK", "GREY", "GRAY",
    "PINK", "PURPLE", "VIOLET", "TAN", "SLATE", "MAROON", "JUMPER",
}
DASH = "[-\u2013\u2014=]"


@dataclass
class Row:
    """One entry of a table. `box` is in pixels of the page image, `rotation` as for a label."""

    printed: str
    meaning: str
    kind: str  # "abbreviations" or "colors"
    sure: bool
    box: tuple
    rotation: int


@dataclass
class _Piece:
    """A label seen the way the table reads: u runs along a line, v goes down the lines."""

    text: str
    u0: float
    u1: float
    v0: float
    v1: float
    box: tuple
    upright: bool  # read the same way up as the table

    @property
    def middle(self):
        return (self.v0 + self.v1) / 2

    @property
    def height(self):
        return self.v1 - self.v0


def _pieces(words, rotation):
    turned = []
    for word in words:
        x0, y0, x1, y1 = word["box"]
        u0, u1, v0, v1 = {
            0: (x0, x1, y0, y1),
            180: (-x1, -x0, -y1, -y0),
            90: (y0, y1, -x1, -x0),
            270: (-y1, -y0, x0, x1),
        }[rotation]
        upright = word.get("r", 0) == rotation
        turned.append(_Piece(word["text"], u0, u1, v0, v1, tuple(word["box"]), upright))
    return turned


def _middle(values):
    values = sorted(values)
    return values[len(values) // 2] if values else 0


def _lines(pieces):
    """Pieces grouped into lines, top to bottom, each in reading order."""
    lines = []
    for piece in sorted(pieces, key=lambda p: p.middle):
        size = _middle(p.height for p in lines[-1]) if lines else 0
        if lines and piece.middle - _middle(p.middle for p in lines[-1]) < size * 0.6:
            lines[-1].append(piece)
        else:
            lines.append([piece])
    return [sorted(line, key=lambda p: p.u0) for line in lines]


def _cells(line, size):
    """A line cut where there is a wide gap: the columns of the table."""
    cells = [[line[0]]]
    for piece in line[1:]:
        if piece.u0 - max(p.u1 for p in cells[-1]) > size * 1.2:
            cells.append([piece])
        else:
            cells[-1].append(piece)
    return cells


def _alike(a, b):
    return SequenceMatcher(None, letters(a), letters(b), autojunk=False).ratio()


def _fits(printed, meaning):
    """Whether an abbreviation could stand for this: its letters come in order in it."""
    short, long = letters(printed), iter(letters(meaning))
    return bool(short) and short[0] == letters(meaning)[:1] and all(c in long for c in short)


def _known(kind):
    return [(p, m.split("/")[0].strip()) for p, m in WILLIAMS[kind]]


def _neat(printed):
    """R. P -> R.P."""
    parts = re.findall(r"[A-Za-z0-9]+", printed)
    if len(parts) > 1 and all(len(part) == 1 for part in parts):
        if re.search(DASH, printed):
            return "-".join(parts)
        return "".join(f"{part}." for part in parts)
    return printed.strip(" ,;:'\"")


def _parse(cell, kind):
    """(printed, meaning, sure) from the pieces of one cell."""
    good = " ".join(piece.text for piece in cell if piece.upright)
    garbled = any(not piece.upright for piece in cell)
    backwards = not good  # all read the wrong way up, which only now and then makes sense
    if backwards:
        good = " ".join(piece.text for piece in cell)
    printed, meaning = "", ""
    # The last dash with a whole word after it: M-B - Make Break.
    for match in re.finditer(DASH + r"+\s*(?=[^\W\d_]{3})", good):
        if len(letters(good[:match.start()])) <= 5:
            printed, meaning = good[:match.start()], good[match.end():]
    if not meaning:
        first, _, rest = good.partition(" ")
        if rest and len(letters(first)) <= 5 and not garbled:
            printed, meaning = first, rest.lstrip(" -")
        else:
            meaning = good.lstrip(" -")
    printed, meaning = _neat(printed), meaning.strip(" .,;:-")
    if printed.startswith("0") and meaning[:1] in "Oo":
        printed = "O" + printed[1:]

    # Put right what OCR misread, where it is clearly one of the usual terms.
    best, score = None, 0
    for known_printed, known_meaning in _known(kind):
        like = _alike(meaning, known_meaning)
        if letters(good).endswith(letters(known_meaning)):
            # The longest, if several do. Not if much else comes before it.
            extra = len(letters(good)) - len(letters(known_meaning))
            like = max(like, 1 + len(known_meaning) / 100 if extra <= 5 else 0.72)
        elif printed and letters(printed) == letters(known_printed):
            like += 0.15
        if like > score:
            best, score = (known_printed, known_meaning), like
    if best and score >= (0.9 if backwards else 0.7):
        meaning = best[1]
        if not _fits(printed, meaning) or _alike(printed, best[0]) >= 0.6:
            printed = best[0]
        return printed, meaning, True
    if backwards:
        return "", "", False
    return printed, meaning, _fits(printed, meaning) and not garbled


def _headers(pieces):
    """[(kind, pieces of the heading)] for each table found."""
    found = []
    for line in _lines(pieces):
        size = _middle(p.height for p in line)
        for cell in _joined(line, size * 3):
            text = letters(" ".join(piece.text for piece in cell))
            if "ABBREV" in text:
                found.append(("abbreviations", cell))
            elif re.search("COLOU?RCODE|COLOU?RSCODE|WIRECOLOU?R", text):
                found.append(("colors", cell))
    return found


def _joined(line, gap):
    cells = [[line[0]]]
    for piece in line[1:]:
        (cells[-1].append(piece) if piece.u0 - cells[-1][-1].u1 <= gap else cells.append([piece]))
    return cells


def _rows(pieces, kind, rotation):
    """The entries among these pieces. `kind` None means tell by the meanings."""
    size = _middle(piece.height for piece in pieces)
    cells = [cell for line in _lines(pieces) for cell in _cells(line, size)]
    read = []
    for cell in cells:
        text = letters(" ".join(piece.text for piece in cell if piece.upright))
        cell_kind = kind
        if kind is None:
            cell_kind = "colors" if any(text.endswith(c) for c in COLOR_NAMES) else "abbreviations"
        printed, meaning, sure = _parse(cell, cell_kind)
        read.append((cell, cell_kind, printed, meaning, sure))
    # Columns are where cells that could be read begin; what begins elsewhere isn't an entry.
    starts = [cell[0].u0 for cell, _, printed, meaning, sure in read if sure]
    rows = []
    for cell, cell_kind, printed, meaning, sure in read:
        if not sure:
            near = sum(abs(cell[0].u0 - start) < size for start in starts)
            if near < 2:
                continue
        boxes = list(zip(*(piece.box for piece in cell)))
        box = (min(boxes[0]), min(boxes[1]), max(boxes[2]), max(boxes[3]))
        rows.append((cell[0].u0, Row(printed, meaning, cell_kind, sure, box, rotation)))
    # Down each column in turn, as a person reads it.
    columns = sorted({round(u / (size * 4 or 1)) for u, _ in rows})
    order = {column: n for n, column in enumerate(columns)}
    rows.sort(key=lambda r: order[round(r[0] / (size * 4 or 1))])
    return [row for _, row in rows]


def _way_up(words):
    counts = Counter(word.get("r", 0) for word in words)
    return max(counts, key=counts.get)


def read_selected(words):
    """The entries among some labels, chosen by a person."""
    if not words:
        return []
    rotation = _way_up(words)
    pieces = _pieces(words, rotation)
    headings = [piece for _, cell in _headers(pieces) for piece in cell]
    return _rows([p for p in pieces if p not in headings], None, rotation)


def find_tables(words):
    """The entries of every table on a page that can be found by its heading."""
    rows = []
    for rotation in (0, 90, 180, 270):
        pieces = _pieces(words, rotation)
        headers = _headers([piece for piece in pieces if piece.upright])
        for kind, heading in headers:
            left, right = heading[0].u0, heading[-1].u1
            bottom = max(piece.v1 for piece in heading)
            tall = max(piece.height for piece in heading)
            width = right - left
            inside = [
                piece for piece in pieces
                if left - width * 0.4 < piece.u0 and piece.u1 < right + width * 0.4
                and piece.v0 >= bottom - 2
            ]
            table, last = [], bottom
            for line in _lines(inside):
                upright = [piece for piece in line if piece.upright]
                size = _middle(piece.height for piece in line)
                # Ends at the next heading, or after a stretch of nothing.
                if upright and min(p.height for p in upright) > tall * 0.8:
                    break
                if min(piece.v0 for piece in line) - last > max(tall, size) * 4:
                    break
                table += line
                last = max(piece.v1 for piece in line)
            if table:
                rows += _rows(table, kind, rotation)
    return rows
