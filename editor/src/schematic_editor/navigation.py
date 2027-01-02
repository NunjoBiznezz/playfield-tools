"""Finding one's way in the saved PDF with any viewer: bookmarks for the components, links on
the drawing, and an index at the end.

Clicking a contact on the drawing goes to the coil that works it. Clicking a coil goes to its
component in the index, which has links to all of its places.
"""

import io
import re
from dataclasses import dataclass, field

import pikepdf
from pikepdf import Array, Dictionary, Name, OutlineItem
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from .catalog import SYMBOLS, by_name
from .grid import Grid
from .suggest import coil_number_in

LEAD = 150, 110  # points of the sheet shown left of and above what a jump goes to
REACH = 2  # points that a link is larger than its symbol
PAPER = 612, 792
MARGIN = 54
SIZE, LINE = 9.5, 13
PLURALS = {"Switch": "Switches", "Fuse": "Fuses"}


@dataclass
class Place:
    page: int
    box: tuple  # in points from the top left
    title: str  # Coil, Switch A
    where: str  # G-23
    kind: str  # of symbol, "" for lettering
    number: str = ""  # of a coil


@dataclass
class Listed:
    """A component or unit, with where it is."""

    entry: dict
    unit: bool
    places: list = field(default_factory=list)

    @property
    def name(self):
        return self.entry["name"]

    @property
    def coil(self):
        return next((place for place in self.places if place.kind == "coil"), None)

    @property
    def heading(self):
        kind = self.entry.get("type", "")
        if self.unit:
            return "Units"
        return PLURALS.get(kind, kind + "s") if kind else "Other"


def listing(file):
    """Everything in the catalog that is somewhere on the sheet, by name."""
    found = {
        id: Listed(entry, id in file.catalog.units) for id, entry in file.catalog.entries.items()
    }
    for number, labels in enumerate(file.pages):
        height, width = file.page_image(number).shape
        grid = Grid(labels, width * 72 / file.dpi, height * 72 / file.dpi)
        for label in labels:
            owner = found.get(label.word.get("component"))
            if owner is None:
                continue
            title = label.word.get("part") or SYMBOLS.get(label.symbol, "Label").split(",")[0]
            if label.mark:
                title += f" ({label.mark})"
            coil = label.symbol == "coil"
            owner.places.append(Place(
                number, tuple(label.box), title, grid.place(label.box), label.symbol,
                coil_number_in(label.box, labels)[0] if coil else ""))
    for one in found.values():
        one.places.sort(key=_order)
        drawn = [place for place in one.places if place.kind]
        one.places = drawn or one.places  # its name alone is only worth a line without them
    return sorted((one for one in found.values() if one.places), key=lambda one: by_name(one.entry))


def _order(place):
    natural = [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", place.title.casefold())]
    return place.kind != "coil", [(isinstance(t, str), t) for t in natural], place.page, place.box[1]


def _index_pages(listed):
    """The index as a PDF, [(page, box, place)] for its links, and {id(one): (page, top)}."""
    buffer = io.BytesIO()
    paper = canvas.Canvas(buffer, pagesize=PAPER)
    links, entries = [], {}
    page, y = 0, MARGIN
    right = PAPER[0] - MARGIN

    def write(x, y, text, font="Helvetica", size=SIZE, color=(0.1, 0.1, 0.1)):
        paper.setFont(font, size)
        paper.setFillColorRGB(*color)
        paper.drawString(x, PAPER[1] - y, text)
        return stringWidth(text, font, size)

    write(MARGIN, y + 8, "Components", "Helvetica-Bold", 18)
    write(MARGIN, y + 26, "Click a place to go there on the schematic. Made by Schematic Editor.",
          size=8.5, color=(0.4, 0.4, 0.4))
    y += 54
    for one in listed:
        chips, x, rows = [], MARGIN + 12, 0
        for place in one.places:
            text = f"{place.title}  {place.where}".strip()
            width = stringWidth(text, "Helvetica", SIZE)
            if x + width > right:
                x, rows = MARGIN + 12, rows + 1
            chips.append((x, rows, width, text, place))
            x += width + 16
        needed = LINE * (rows + 2) + 5
        if y + min(needed, 300) > PAPER[1] - MARGIN:
            paper.showPage()
            page, y = page + 1, MARGIN
        entries[id(one)] = page, y - 10
        width = write(MARGIN, y, one.name, "Helvetica-Bold", 10.5)
        kind = "Unit" if one.unit else one.entry.get("type", "")
        number = one.coil.number if one.coil else ""
        write(MARGIN + width + 10, y,
              "  \u00b7  ".join(filter(None, [kind, one.entry.get("location", ""), number])),
              size=8.5, color=(0.4, 0.4, 0.4))
        y += LINE
        last = 0
        for x, row, width, text, place in chips:
            y += LINE * (row - last)
            last = row
            if y > PAPER[1] - MARGIN:
                paper.showPage()
                page, y = page + 1, MARGIN
            write(x, y, text, color=(0.1, 0.3, 0.7))
            links.append((page, (x - 2, y - 9, x + width + 2, y + 3), place))
        y += LINE + 5
    paper.save()
    return buffer.getvalue(), links, entries


def add_navigation(pdf, file, zoom=None):
    """Add bookmarks, links and an index to an open pikepdf `pdf` of the labels in `file`.
    `zoom` is how large a jump shows the sheet, if the viewer goes by that; None leaves it."""
    listed = listing(file)
    if not listed:
        return
    sheets = len(pdf.pages)
    index, index_links, entries = _index_pages(listed)
    with pikepdf.open(io.BytesIO(index)) as made:
        pdf.pages.extend(made.pages)

    def point(number, x, y, zoom=None):
        page = pdf.pages[number]
        left, _bottom, _right, top = (float(v) for v in page.mediabox)
        return Array([page.obj, Name.XYZ, left + max(x, 0), top - max(y, 0), zoom or 0])

    def to(place):
        return point(place.page, place.box[0] - LEAD[0], place.box[1] - LEAD[1], zoom)

    def to_entry(one):
        page, top = entries[id(one)]
        return point(sheets + page, 0, top)

    def link(number, box, target, hint):
        page = pdf.pages[number]
        left, _bottom, _right, top = (float(v) for v in page.mediabox)
        annotation = pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Link, Border=[0, 0, 0], F=4, Contents=hint, Dest=target,
            Rect=[left + box[0], top - box[3], left + box[2], top - box[1]]))
        if Name.Annots not in page:
            page.Annots = Array()
        page.Annots.append(annotation)

    for number, box, place in index_links:
        link(sheets + number, box, to(place), f"{place.title} {place.where}".strip())
    for one in listed:
        for place in one.places:
            box = (place.box[0] - REACH, place.box[1] - REACH,
                   place.box[2] + REACH, place.box[3] + REACH)
            if one.coil and place.kind != "coil":
                link(place.page, box, to(one.coil), f"{one.name}: go to its coil")
            else:
                link(place.page, box, to_entry(one), f"{one.name}: all places")
    with pdf.open_outline() as outline:
        groups = {}
        for one in listed:
            groups.setdefault(one.heading, []).append(one)
        for heading in sorted(groups, key=lambda name: (name == "Other", name)):
            group = OutlineItem(f"{heading} ({len(groups[heading])})", to_entry(groups[heading][0]))
            group.is_closed = True
            for one in groups[heading]:
                item = OutlineItem(one.name, to(one.coil or one.places[0]))
                item.is_closed = True
                if len(one.places) > 1:
                    for place in one.places:
                        item.children.append(
                            OutlineItem(f"{place.title}  {place.where}".strip(), to(place)))
                group.children.append(item)
            outline.root.append(group)
        outline.root.append(OutlineItem("Index of components", point(sheets, 0, 0)))
    pdf.Root.PageMode = Name.UseOutlines
