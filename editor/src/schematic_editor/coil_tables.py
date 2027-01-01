"""Reading the RELAY COIL LOCATIONS and MISCELLANEOUS COIL LOCATIONS tables printed on a
schematic, and comparing them with the coils that are marked on it.

An entry says which square of the sheet's grid a coil is drawn in: Gate Re. 23 G. That makes
the tables a list of what should be there, and a check on what was marked.
"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from types import SimpleNamespace

from schematic_ocr.glossary import letters

from .catalog import suggest_name

WIDTH = 2.2  # of the heading, from its middle, how far its table can reach either way
APART = 1.2  # times the height of the lettering, between a name and its location
BETWEEN = 3.5  # the same, from one row to the next, before the table has ended
NEAR = 0.65  # of a square, how far out of it a coil may be. Some are right on the line
ALIKE = 0.8
PLACE = re.compile(
    r"(\d{1,2})[\s.-]*([A-SU-Z])?(?:\s*TO\s*(\d{1,2})[\s.-]*([A-SU-Z])?)?[\s.]*")
OVER = str.maketrans("69", "96")  # what these look like upside down


@dataclass
class Entry:
    """One line of a table."""

    printed: str
    name: str  # spelled out, as a component would be called
    rows: tuple  # first and last, usually the same
    column: str  # a letter, or "" if it can't be read
    labels: list  # the lettering it was read from

    @property
    def place(self):
        first, last = (f"{self.column}-{row}" if self.column else f"Row {row}"
                       for row in self.rows)
        return first if first == last else f"{first} to {last}"


@dataclass
class Check:
    entry: Entry
    coils: list  # items on the page with that name
    note: str  # what is wrong, or ""
    nearby: list  # coils in that square that belong to nothing yet, if there is none


@dataclass
class _Piece:
    label: object
    text: str
    u0: float
    u1: float
    v0: float
    v1: float

    @property
    def middle(self):
        return (self.v0 + self.v1) / 2


def _pieces(labels, rotation):
    """Labels seen the way a table turned by `rotation` reads: u along a line, v down."""
    result = []
    for label in labels:
        x0, y0, x1, y1 = label.box
        u0, u1, v0, v1 = {0: (x0, x1, y0, y1), 180: (-x1, -x0, -y1, -y0),
                          90: (y0, y1, -x1, -x0), 270: (-y1, -y0, x0, x1)}[rotation]
        text = label.text.strip()
        if label.rotation == (rotation + 180) % 360 and re.fullmatch(r"[0-9]{1,3}", text):
            text = text[::-1].translate(OVER)  # OCR read 18 as 81, and 19 as 61
        result.append(_Piece(label, text, u0, u1, v0, v1))
    return result


def _headings(pieces):
    """[(whether it is a table of coils, u of its middle, width, bottom, height)]"""
    found = []
    for run in _runs(pieces):
        text = letters(" ".join(piece.text for piece in run))
        coils = bool(re.search("COIL.?LOC", text))
        if coils or re.search("ABBREV|WIRECOL|COLORCODE|SWITCHSYM", text):
            left, right = run[0].u0, max(piece.u1 for piece in run)
            height = min(piece.v1 - piece.v0 for piece in run)
            bottom = max(piece.v1 for piece in run)
            found.append((coils, (left + right) / 2, right - left, bottom, height))
    return found


def _runs(pieces):
    """Pieces that follow one another on a line, as the words of a heading do."""
    runs = []
    for piece in sorted(pieces, key=lambda p: p.u0):
        size = piece.v1 - piece.v0
        for run in runs:
            last = run[-1]
            if abs(last.middle - piece.middle) < size / 2 and -size < piece.u0 - last.u1 < 2 * size:
                run.append(piece)
                break
        else:
            runs.append([piece])
    return runs


def _place(text):
    text = text.upper()
    if re.fullmatch(r"\d{2}6", text):  # 16 G run together
        text = text[:2] + "G"
    if " TO " in text:  # 86 TO 96 is 8G TO 9G
        text = re.sub(r"\b(\d)6\b", r"\1G", text)
    match = PLACE.match(text)
    if not match:
        return None
    first, column, last, last_column = match.groups()
    rows = int(first), int(last or first)
    if not 0 < rows[0] <= rows[1]:
        return None
    return rows, column or last_column or ""


def _read_line(line, size, glossary):
    """The entries on one line: a name, a gap, and a place, perhaps twice."""
    cells = [[line[0]]]
    for piece in line[1:]:
        if piece.u0 - cells[-1][-1].u1 > APART * size:
            cells.append([])
        cells[-1].append(piece)
    entries, name = [], []
    for cell in cells:
        text = " ".join(piece.text for piece in cell)
        place = _place(text) if name else None
        words = sum(c.isalpha() for c in text)
        if place and (words <= 2 or PLACE.fullmatch(text.upper())):
            printed = " ".join(piece.text for piece in name)
            whole = SimpleNamespace(text=printed, also=[])
            entries.append(Entry(printed, suggest_name(whole, glossary.expand(printed)), *place,
                                 [piece.label for piece in [*name, *cell]]))
            name = []
        elif any(c.isalpha() for c in text) and words > 1:
            name = [*name, *cell] if name and len(name) < 4 else cell
        elif name and not place:
            name = []  # its place can't be read
    return entries


def read_tables(labels, glossary):
    """The entries of all coil location tables on a page."""
    labels = [label for label in labels if label.text and not label.symbol]
    entries = []
    for rotation in (0, 90, 180, 270):
        pieces = _pieces(labels, rotation)
        headings = _headings([p for p in pieces if p.label.rotation == rotation])
        for heading in headings:
            coils, middle, width, bottom, size = heading
            if not coils:
                continue
            inside = []
            for piece in sorted(pieces, key=lambda p: p.middle):
                at = (piece.u0 + piece.u1) / 2
                below = [h for h in headings if h[3] < piece.middle]
                if (piece.middle > bottom and abs(at - middle) < WIDTH * width
                        and min(below, key=lambda h: abs(h[1] - at)) is heading):
                    inside.append(piece)
            lines, end = [], bottom
            for piece in inside:
                if piece.middle - end > BETWEEN * size:
                    break
                if lines and piece.middle - lines[-1][0].middle < 0.6 * size:
                    lines[-1].append(piece)
                else:
                    lines.append([piece])
                end = max(end, piece.middle)
            for line in lines:
                entries += _read_line(sorted(line, key=lambda p: p.u0), size, glossary)
    return entries


def _core(name):
    """What matters of a name: not No. or Number, nor how many there are."""
    name = re.sub(r"\(\d+\)|\b(number|no|coils?|relays?)\b", " ", name, flags=re.IGNORECASE)
    return letters(name)


def _wanted(name):
    """(core, whether several things can go by it). Left & Right Flippers are two."""
    several = bool(re.search(r"\(\d+\)|&", name)) or bool(
        re.search(r"\bL(eft)?\b.*\bR(ight)?\b", name, re.IGNORECASE))
    if several:
        name = re.sub(r"\b(left|right|l|r)\b|&", " ", name, flags=re.IGNORECASE)
    core = _core(name)
    return (core[:-1] if several and core.endswith("S") else core), several


def _same(wanted, several, kind, name):
    other = _core(name)
    if kind != ("RELAY" in letters(name)):
        return False
    if re.findall(r"\d+", wanted) != re.findall(r"\d+", other) and not several:
        return False
    if several:
        return wanted.removeprefix("SCORE") in other
    if len(wanted) > 7 and wanted in other:
        return True  # Playmeter, and Total Playmeter
    return wanted == other or SequenceMatcher(None, wanted, other).ratio() >= ALIKE


def component_for(entry, catalog):
    """The name of the component that an entry is, if there is one already."""
    wanted, several = _wanted(entry.name)
    relay = "RELAY" in letters(entry.name)
    names = [item["name"] for item in catalog.entries.values()]
    names = [name for name in names if not several and _same(wanted, False, relay, name)]
    return max(
        names, key=lambda name: SequenceMatcher(None, wanted, _core(name)).ratio(), default="")


def check(entries, items, catalog, position):
    """A Check for each entry. `items` are all labels and symbols of the page; `position` gives
    (column, row) as numbers for one, with None for what isn't known."""
    coils = [item for item in items if item.label.symbol == "coil"]
    names = {
        id(item): catalog.entries[item.label.word["component"]]["name"]
        for item in coils if item.label.word.get("component") in catalog.entries
    }

    def in_square(item, entry):
        column, row = position(item)
        rows = row is None or entry.rows[0] - NEAR <= row <= entry.rows[1] + NEAR
        wanted = ord(entry.column) - ord("A") + 1 if entry.column else None
        return rows and (column is None or wanted is None or abs(column - wanted) <= NEAR)

    result = []
    for entry in entries:
        wanted, several = _wanted(entry.name)
        relay = "RELAY" in letters(entry.name)
        there = [item for item in coils if in_square(item, entry)]
        named = [
            item for item in coils
            if id(item) in names and _same(wanted, several, relay, names[id(item)])
        ]
        exact = [item for item in named if _core(names[id(item)]) == wanted]
        named = exact or named
        right = [item for item in named if item in there]
        loose = [item for item in there if id(item) not in names]
        if right:
            result.append(Check(entry, right, "", []))
        elif named:
            result.append(Check(entry, named, "somewhere else", loose))
        else:
            result.append(Check(entry, [], "not marked", loose))
    return result
