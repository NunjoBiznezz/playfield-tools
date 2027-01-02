"""
Writing the searchable PDF, and keeping the words inside it so they can be corrected later.

Each page is the scan (one JPEG) with every word drawn on top as invisible text. The list of
words - text, position, angle, confidence, and anything added for searching - is also
attached to the PDF as a small JSON file (schematic-ocr.json). `schematic-ocr edit` reads that
back, and saving corrections rebuilds the PDF from it and the page JPEGs, which are reused
byte for byte (no re-compression, no re-reading the page).

A word:  {"text": "FUSE", "conf": 97, "r": 0, "box": [x0, y0, x1, y1],
          "also": ["SLO-BLO"], "src": "ocr" | "user", "ok": true, "h": 14}
    box   - pixels in the page image, which is `dpi` pixels per inch
    r     - how far the page was turned (0/90/180/270, counter-clockwise) to read it upright
    also  - more words searchable at the same spot (from word fixing, or added by hand)
    src   - "user" once corrected or added in the editor; ok - looked at and accepted
    h     - (optional) letter height, for a phrase joined from words on more than one line
    component - (optional) id of the component or unit the label belongs to
    part  - (optional) which part of it this is, such as "Coil" or "Switch A"
    symbol - (optional) this is not lettering but a drawn symbol, and what it shows: "coil",
            "switch-open" (normally open), "switch-closed", "lamp" and so on. Its text is "".
            A symbol can have a "label", what it is marked with on the schematic, such as 20.
            Since data version 3, which is only used for a PDF that has any.

    as_is - (optional) true if it looks like a misread wire color, and somebody has looked
            and said that it is right
    note  - (optional) true if it only informs, like the name of the game or its maker's
            address, and is no part of the machine
    grid  - (optional) whether this is one of the letters and numbers along the edge of the
            sheet, which places are given by (G-23). Only where somebody has said so; the
            editor works out the rest

Since data version 2 there can also be, beside the pages:
    components: [{"id": "c1", "name": "Gate Relay", "type": "Relay", "unit": "u1",
                  "location": "Bottom panel", "aliases": [...], "notes": "..."}, ...]
    units:      [{"id": "u1", "name": "Bonus Unit", "location": ..., "aliases", "notes"}, ...]
Only id and name are always there. A unit is an assembly that components are part of; its
location is also theirs unless they have their own. The name, part and aliases are searchable
at each label that belongs to one, and are worked out on every save, never stored in `also`.
There can be a "glossary" too, which works the same way: see glossary.py.
"""

import base64
import io
import json
import os

import pikepdf
from reportlab import rl_config
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as canvaslib

from .glossary import Glossary

DATA_NAME = "schematic-ocr.json"
DATA_VERSION = 3  # 1 had no "version", components or units; 2 had no symbols

# For a word read after turning the page r degrees counter-clockwise: the angle to draw its
# invisible text at on the real page, and which corner of its box is the start of its baseline.
ANGLE_FOR_ROTATION = {0: 0, 90: 270, 180: 180, 270: 90}
ANCHOR_FOR_ROTATION = {
    0: lambda x0, y0, x1, y1: (x0, y1),
    90: lambda x0, y0, x1, y1: (x0, y0),
    180: lambda x0, y0, x1, y1: (x1, y0),
    270: lambda x0, y0, x1, y1: (x1, y1),
}


def frame_size(word):
    """Width and height of a word's box measured along its own text (so a sideways word's
    'width' is its height on the page)."""
    x0, y0, x1, y1 = word["box"]
    bw, bh = x1 - x0, y1 - y0
    return (bw, bh) if word["r"] in (0, 180) else (bh, bw)


def component_terms(word, entries):
    """What a word can be searched by because of the component it belongs to.
    entries: every component and unit by id."""
    entry = entries.get(word.get("component"))
    if not entry:
        return []
    full = " ".join(filter(None, [entry["name"], word.get("part"), word.get("label")]))
    return [full, *entry.get("aliases", [])]


def _draw_text(c, text, word, dpi, page_h_pt):
    """One invisible word, stretched to fill its box along the text direction."""
    x0, y0, x1, y1 = word["box"]
    r = word["r"]
    rw, rh = frame_size(word)
    px, py = ANCHOR_FOR_ROTATION[r](x0, y0, x1, y1)
    if word.get("h"):  # a phrase joined from words on several lines: their letter height
        rh = min(rh, word["h"])
    fontsize = max(3.0, (rh / dpi * 72.0) * 0.85)
    target_width_pt = rw / dpi * 72.0

    c.saveState()
    c.translate(px / dpi * 72.0, page_h_pt - py / dpi * 72.0)
    c.rotate(ANGLE_FOR_ROTATION[r])
    natural = c.stringWidth(text, "Helvetica", fontsize)
    scale = max(20.0, min(400.0, 100.0 * target_width_pt / natural)) if natural > 0.01 else 100.0
    to = c.beginText(0, 0)
    to.setTextRenderMode(3)  # invisible
    to.setFont("Helvetica", fontsize)
    to.setHorizScale(scale)
    to.textOut(text)
    c.drawText(to)
    c.restoreState()


def write_pdf(out_path, pages, dpi, meta):
    """Write the searchable PDF.

    pages: [{"jpeg": bytes, "width": px, "height": px, "words": [word, ...]}, ...]
    meta:  anything else to keep in the attached data (tool version, engine, source file,
           components, units, glossary)."""
    glossary = Glossary(meta.get("glossary"))
    entries = {e["id"]: e for e in [*meta.get("components", []), *meta.get("units", [])]}
    rl_config.useA85 = 0  # store the JPEG as plain binary, not ASCII-encoded (smaller, simpler)
    tmp_draw = out_path + ".drawing.tmp"
    tmp_out = out_path + ".tmp"
    c = canvaslib.Canvas(tmp_draw)
    for p in pages:
        W, H = p["width"], p["height"]
        w_pt, h_pt = W / dpi * 72.0, H / dpi * 72.0
        c.setPageSize((w_pt, h_pt))
        c.drawImage(ImageReader(io.BytesIO(p["jpeg"])), 0, 0, width=w_pt, height=h_pt)
        for word in p["words"]:
            texts = [word["text"]] + [a for a in word.get("also", []) if a and a != word["text"]]
            for t in [*glossary.expand(word["text"]), *component_terms(word, entries)]:
                # Not if it is already there, or one search would hit the same spot twice.
                if not any(t.casefold() in known.casefold() for known in texts):
                    texts.append(t)
            for t in texts:
                if t.strip():
                    _draw_text(c, t, word, dpi, h_pt)
        c.showPage()
    c.save()

    symbols = any(word.get("symbol") for p in pages for word in p["words"])
    data = dict(meta, version=3 if symbols else 2, dpi=dpi,
                pages=[{"width": p["width"], "height": p["height"], "words": p["words"]}
                       for p in pages])
    try:
        with pikepdf.open(tmp_draw) as pdf:
            spec = pikepdf.AttachedFileSpec(pdf, json.dumps(data, separators=(",", ":")).encode(),
                                            mime_type="application/json",
                                            description="schematic-ocr words, for schematic-ocr edit")
            pdf.attachments[DATA_NAME] = spec
            pdf.save(tmp_out)
        os.replace(tmp_out, out_path)  # in one step, so a failed save never leaves half a file
    finally:
        for t in (tmp_draw, tmp_out):
            if os.path.exists(t):
                os.remove(t)


# What the Schematic Editor adds to a saved PDF for finding one's way in any viewer: an index at
# the end, bookmarks, links and outlines on the sheet. All of it is made anew on each save. This
# key, on the document, says that it is there: {Bookmarks: how many, Outlines: true or false}.
# On a page it holds the page's own contents, and on a link it says whose that is.
NAVIGATION = "/SchematicEditor"


def count_bookmarks(items):
    return sum(1 + count_bookmarks(item.children) for item in items)


def strip_navigation(pdf, sheets=None):
    """Take what the Schematic Editor added for navigation out of an open pikepdf `pdf`, and
    leave what anybody else did. `sheets` is how many pages were there before."""
    made = pdf.Root.get(NAVIGATION)
    if made is None:
        return
    if sheets is None:
        sheets = len(json.loads(pdf.attachments[DATA_NAME].get_file().read_bytes())["pages"])
    for number in range(sheets, len(pdf.pages)):
        del pdf.pages[sheets]
    for page in pdf.pages:
        if NAVIGATION in page:
            page.Contents = page.obj[NAVIGATION]
            del page.obj[NAVIGATION]
        others = [link for link in page.get("/Annots", []) if NAVIGATION not in link]
        if others:
            page.Annots = pikepdf.Array(others)
        elif "/Annots" in page:
            del page.obj["/Annots"]
    with pdf.open_outline() as outline:
        count = count_bookmarks(outline.root)
    if count == int(made.get("/Bookmarks", -1)) and "/Outlines" in pdf.Root:
        del pdf.Root["/Outlines"]
    if "/PageMode" in pdf.Root:
        del pdf.Root["/PageMode"]
    del pdf.Root[NAVIGATION]


def read_pdf(path):
    """The attached words data and each page's JPEG from a PDF made by schematic-ocr.
    Raises ValueError for a PDF without the data (not made by schematic-ocr 1.2 or later)."""
    with pikepdf.open(path) as pdf:
        if DATA_NAME not in pdf.attachments:
            raise ValueError(
                f"{os.path.basename(path)} has no schematic-ocr words in it. Only PDFs made by "
                "schematic-ocr 1.2 or later can be corrected - run schematic-ocr on the original "
                "scan again to make one.")
        data = json.loads(pdf.attachments[DATA_NAME].get_file().read_bytes())
        if data.get("version", 1) > DATA_VERSION:
            raise ValueError(
                f"{os.path.basename(path)} was saved by a newer version of this program. "
                "Update schematic-ocr to open it.")
        jpegs = []
        # There can be more pages: the editor's index, or what another program added.
        for page in list(pdf.pages)[:len(data["pages"])]:
            imgs = list((page.get_images() if hasattr(page, "get_images") else page.images).values())
            filt = imgs[0].get("/Filter") if imgs else None
            filters = list(filt) if isinstance(filt, pikepdf.Array) else [filt]
            if not filters or filters[-1] != pikepdf.Name.DCTDecode:
                raise ValueError("Unexpected page image in this PDF (expected one JPEG per page).")
            raw = bytes(imgs[0].read_raw_bytes())
            if filters[:-1] == [pikepdf.Name.ASCII85Decode]:  # older files: JPEG text-encoded
                raw = base64.a85decode(raw.strip().removesuffix(b"~>"))
            elif filters[:-1]:
                raise ValueError("Unexpected page image encoding in this PDF.")
            jpegs.append(raw)
    if not jpegs or len(jpegs) != len(data["pages"]):
        raise ValueError("The page count doesn't match the attached words data.")
    return data, jpegs
