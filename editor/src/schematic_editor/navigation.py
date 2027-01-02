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
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from schematic_ocr.pdfdata import NAVIGATION, count_bookmarks

from .catalog import SYMBOLS, by_name
from .grid import Grid
from .suggest import coil_number_in

LEAD = 150, 110  # points of the sheet shown left of and above what a jump goes to
REACH = 2  # points that a link is larger than its symbol
PAPER = 612, 792
MARGIN = 54
SIZE = 9.5
TAG = 6  # size of the letters of switches on the sheet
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


TILE = 120, 58  # of a picture in the index
SHOWN = 168  # points of the sheet across one
GAP = 8
DOTS = 2.2  # of a picture, to a point of the index
TINT = 0.1, 0.3, 0.7


@dataclass
class Tile:
    """A picture in the index: one place, or a row of wiper contacts."""

    place: Place  # where a click goes
    title: str
    boxes: list


def _tiles(one):
    """The places of a component as pictures. Wiper contacts share one for each row."""
    tiles, rows = [], {}
    for place in one.places:
        row = re.fullmatch(r"(Contact [A-Z]+)(\d+)(?: \(.*\))?", place.title)
        if place.kind != "contact" or not row:
            tiles.append(Tile(place, place.title, [place.box]))
        elif row[1] in rows:
            tile = rows[row[1]]
            tile.boxes.append(place.box)
            tile.title = f"{tile.title.split(chr(8211))[0]}{chr(8211)}{row[2]}"
        else:
            rows[row[1]] = Tile(place, f"{row[1]}{row[2]}", [place.box])
            tiles.append(rows[row[1]])
    return tiles


def _cut(images, file, tile):
    """(picture, [boxes in it, as parts of its width and height]) for a tile."""
    page = tile.place.page
    if page not in images:
        images[page] = Image.fromarray(file.page_image(page))
    sheet, scale = images[page], file.dpi / 72
    x0, y0, x1, y1 = zip(*tile.boxes)
    x0, y0, x1, y1 = min(x0), min(y0), max(x1), max(y1)
    across = max(SHOWN, x1 - x0 + 30, (y1 - y0 + 24) * TILE[0] / TILE[1])
    down = across * TILE[1] / TILE[0]
    left, top = (x0 + x1 - across) / 2, (y0 + y1 - down) / 2 - min(8, down / 12)
    part = [round(v * scale) for v in (left, top, left + across, top + down)]
    cut = Image.new("L", (part[2] - part[0], part[3] - part[1]), 255)
    inside = (max(part[0], 0), max(part[1], 0), min(part[2], sheet.width), min(part[3], sheet.height))
    cut.paste(sheet.crop(inside), (inside[0] - part[0], inside[1] - part[1]))
    cut = cut.resize((round(TILE[0] * DOTS), round(TILE[1] * DOTS)), Image.LANCZOS)
    boxes = [((a - left) / across, (b - top) / down, (c - left) / across, (d - top) / down)
             for a, b, c, d in tile.boxes]
    return cut, boxes


def _jpeg(image):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=55)
    out.seek(0)
    return ImageReader(out)


def _index_pages(listed, file):
    """The index as a PDF, [(page, box, place)] for its links, and {id(one): (page, top)}."""
    buffer, images = io.BytesIO(), {}
    paper = canvas.Canvas(buffer, pagesize=PAPER)
    links, entries = [], {}
    page, y = 0, MARGIN
    each = (PAPER[0] - 2 * MARGIN + GAP) // (TILE[0] + GAP)

    def write(x, y, text, font="Helvetica", size=SIZE, color=(0.1, 0.1, 0.1)):
        paper.setFont(font, size)
        paper.setFillColorRGB(*color)
        paper.drawString(x, PAPER[1] - y, text)
        return stringWidth(text, font, size)

    def heading(one, more=False):
        width = write(MARGIN, y, one.name + (" (continued)" if more else ""), "Helvetica-Bold", 10.5)
        kind = "Unit" if one.unit else one.entry.get("type", "")
        number = one.coil.number if one.coil else ""
        write(MARGIN + width + 10, y,
              "  ·  ".join(filter(None, [kind, one.entry.get("location", ""), number])),
              size=8.5, color=(0.4, 0.4, 0.4))

    write(MARGIN, y + 8, "Components", "Helvetica-Bold", 18)
    write(MARGIN, y + 26, "Click a picture to go there on the schematic. Made by Schematic Editor.",
          size=8.5, color=(0.4, 0.4, 0.4))
    y += 50
    high = TILE[1] + 13
    for one in listed:
        tiles = _tiles(one)
        if y + 8 + high > PAPER[1] - MARGIN:
            paper.showPage()
            page, y = page + 1, MARGIN
        entries[id(one)] = page, y - 12
        heading(one)
        y += 7
        for n in range(0, len(tiles), int(each)):
            if y + high > PAPER[1] - MARGIN + 6:
                paper.showPage()
                page, y = page + 1, MARGIN
                heading(one, more=True)
                y += 7
            for at, tile in enumerate(tiles[n:n + int(each)]):
                x = MARGIN + at * (TILE[0] + GAP)
                cut, boxes = _cut(images, file, tile)
                paper.drawImage(_jpeg(cut), x, PAPER[1] - y - TILE[1], *TILE)
                paper.setLineWidth(0.4)
                paper.setStrokeColorRGB(0.75, 0.75, 0.75)
                paper.rect(x, PAPER[1] - y - TILE[1], *TILE)
                paper.setLineWidth(0.9)
                paper.setStrokeColorRGB(*TINT)
                for a, b, c, d in boxes:
                    paper.rect(x + a * TILE[0], PAPER[1] - y - d * TILE[1],
                               (c - a) * TILE[0], (d - b) * TILE[1])
                write(x, y + TILE[1] + 9, f"{tile.title}  {tile.place.where}".strip(),
                      size=8, color=TINT)
                links.append((page, (x, y, x + TILE[0], y + high - 2), tile.place))
            y += high
        y += 14
    paper.save()
    return buffer.getvalue(), links, entries


def _tags(page, listed, number):
    """Outlines round what belongs to a component, and the letter of each switch, as a PDF page to lay over the sheet."""
    left, bottom, right, top = (float(v) for v in page.mediabox)
    buffer = io.BytesIO()
    paper = canvas.Canvas(buffer, pagesize=(right - left, top - bottom))
    paper.setLineWidth(0.5)
    for one in listed:
        for place in one.places:
            if place.page != number:
                continue
            x0, y0, x1, y1 = place.box
            paper.setStrokeColorRGB(*TINT)
            paper.setFillColorRGB(*TINT)
            paper.rect(x0 - 1, top - bottom - y1 - 1, x1 - x0 + 2, y1 - y0 + 2)
            letter = re.fullmatch(r"Switch ([A-Z]{1,2})", place.title)
            if letter:  # the rest is printed beside it
                paper.setFont("Helvetica-Bold", TAG)
                paper.drawString(x1 + 2.5, top - bottom - y1 - 1, letter[1])
    paper.showPage()
    paper.save()
    return buffer.getvalue()


def add_navigation(pdf, file, outlines=True):
    """Add bookmarks, links and an index to an open pikepdf `pdf` of the labels in `file`, and
    `outlines` on the sheet. strip_navigation takes them out again."""
    listed = listing(file)
    pdf.Root[NAVIGATION] = Dictionary(Outlines=bool(outlines), Bookmarks=0)
    if not listed:
        return
    sheets = len(pdf.pages)
    index, index_links, entries = _index_pages(listed, file)
    for number in range(sheets if outlines else 0):
        page = pdf.pages[number]
        own = page.Contents
        page.obj[NAVIGATION] = Array(own) if isinstance(own, Array) else Array([own])
        with pikepdf.open(io.BytesIO(_tags(page, listed, number))) as made:
            page.add_overlay(made.pages[0])
    with pikepdf.open(io.BytesIO(index)) as made:
        pdf.pages.extend(made.pages)

    def point(number, x, y):
        page = pdf.pages[number]
        left, _bottom, _right, top = (float(v) for v in page.mediabox)
        return Array([page.obj, Name.XYZ, left + max(x, 0), top - max(y, 0), 0])  # 0 leaves the zoom

    def to(place):
        return point(place.page, place.box[0] - LEAD[0], place.box[1] - LEAD[1])

    def to_entry(one):
        page, top = entries[id(one)]
        return point(sheets + page, 0, top)

    def link(number, box, target, hint):
        page = pdf.pages[number]
        left, _bottom, _right, top = (float(v) for v in page.mediabox)
        annotation = pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Link, Border=[0, 0, 0], F=4, Contents=hint, Dest=target,
            Rect=[left + box[0], top - box[3], left + box[2], top - box[1]]))
        annotation[NAVIGATION] = True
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
        pdf.Root[NAVIGATION].Bookmarks = count_bookmarks(outline.root)
    pdf.Root.PageMode = Name.UseOutlines
