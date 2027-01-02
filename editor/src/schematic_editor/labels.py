"""Labels stored inside a PDF by schematic-ocr, and saving changes to them.

schematic-ocr does the reading and writing (schematic_ocr.pdfdata, which also
describes the format), so both editors build the PDF in exactly the same way.
"""

import hashlib
import io
import math
import os
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
import pikepdf
from PIL import Image
from schematic_ocr.glossary import Glossary
from schematic_ocr.pdfdata import (
    DATA_NAME,
    NAVIGATION,
    component_terms,
    frame_size,
    read_pdf,
    strip_navigation,
    write_pdf,
)

from .catalog import Catalog
from .navigation import add_navigation

MAX_TEXT = 200  # the browser editor trims to these when it saves
MAX_ALSO = 10


class SaveError(Exception):
    """Saving was refused or failed. The file on disk is as it was."""


class Label:
    """One label. `word` is its record in the PDF's data.

    Records are replaced, never altered, so undo can simply put the old one back.
    """

    def __init__(self, word, scale):
        self.word = word
        self._scale = scale
        self.box, self.text  # raise now if either is missing or no good

    @property
    def text(self):
        return self.word["text"]

    @property
    def symbol(self):
        """What a drawn symbol shows, one of catalog.SYMBOLS; "" for lettering."""
        return self.word.get("symbol", "")

    @property
    def on_grid(self):
        """Whether somebody said that this is a mark of the sheet's grid, or that it is not.
        None if nobody did."""
        return self.word.get("grid")

    @property
    def mark(self):
        """What a symbol is marked with on the schematic, such as 20; often nothing."""
        return self.word.get("label", "")

    @property
    def box(self):
        """x0, y0, x1, y1 in points from the page's top left."""
        x0, y0, x1, y1 = (value * self._scale for value in self.word["box"])
        return x0, y0, x1, y1

    @property
    def rotation(self):
        """How far the page was turned to read it: 0, 90, 180 or 270."""
        return self.word.get("r", 0)

    @property
    def also(self):
        return self.word.get("also", [])

    @property
    def confidence(self):
        return self.word.get("conf", 100)

    @property
    def checked(self):
        return bool(self.word.get("ok")) or self.word.get("src") == "user"

    @property
    def state(self):
        """How sure the reading is, or that it is a symbol."""
        if self.symbol:
            return "symbol"
        if self.checked:
            return "checked"
        if self.confidence >= 85:
            return "sure"
        return "unsure" if self.confidence >= 65 else "doubtful"

    def edited(self, text, also):
        """The record with new wording. An edited label counts as checked."""
        word = {**self.word, "text": text, "also": list(also), "src": "user", "ok": True}
        word.pop("as_is", None)
        if not also:
            del word["also"]
        return word

    def turned(self, rotation):
        return {**self.word, "r": rotation, "src": "user", "ok": True}

    def marked_checked(self, as_is=False):
        """`as_is` is for one that looks odd: it is right all the same."""
        return {**self.word, "ok": True, **({"as_is": True} if as_is else {})}

    @property
    def is_note(self):
        """Whether it only informs, like the name of the game, and is no part of anything."""
        return bool(self.word.get("note"))

    def marking_note(self, yes):
        drop = ("note", "component", "part", "grid") if yes else ("note",)
        word = {k: v for k, v in self.word.items() if k not in drop}
        return {**word, "note": True} if yes else word

    def marking_grid(self, yes, expected=None):
        """`expected` is the (text, rotation) it should have, if that is known."""
        word = {**self.word, "grid": yes}
        if yes:
            word.pop("note", None)
        if yes and (expected or self.symbol):
            text, rotation = expected or (self.mark, self.rotation)
            for key in ("symbol", "label", "component", "part", "also", "h"):
                word.pop(key, None)
            word.update(text=text, r=rotation, src="user", ok=True)
        return word

    def with_mark(self, mark):
        """A symbol with what it is marked with on the schematic, or nothing."""
        return {**self.word, "label": mark}

    def as_symbol(self, kind, mark=""):
        """For a drawing that OCR took for lettering."""
        word = {**self.word, "text": "", "symbol": kind, "conf": 100, "ok": True}
        for key in ("also", "h", "note"):
            word.pop(key, None)
        if mark:
            word["label"] = mark
        return word


class LabelFile:
    """The labels of one PDF: `pages` is a list of labels for each page."""

    def __init__(self, path):
        """Raises ValueError if the PDF has no label data, or it can't be used."""
        self.path = str(path)
        try:
            self._digest = _digest(self.path)
            data, self._jpegs = read_pdf(self.path)
            self.extras = _extras(self.path)
            self._dpi = data["dpi"]
            self._sizes = [(page["width"], page["height"]) for page in data["pages"]]
            self.pages = [[self._label(word) for word in page["words"]] for page in data["pages"]]
            self.catalog = Catalog(data.get("components", ()), data.get("units", ()))
            self.glossary = Glossary(data.get("glossary"))
            kept_apart = ("version", "pages", "dpi", "components", "units", "glossary")
            self._meta = {k: v for k, v in data.items() if k not in kept_apart}
        except pikepdf.PasswordError as error:
            raise ValueError("Labels in password-protected PDFs are not supported.") from error
        except (
            pikepdf.PdfError, OSError, AttributeError, KeyError, TypeError, ZeroDivisionError,
        ) as error:
            raise ValueError(f"The label data could not be read ({error!r}).") from error

    @property
    def dpi(self):
        """Pixels per inch of the page images, which is what a label's record is in."""
        return self._dpi

    def terms(self, label):
        """Everything a label can be found by."""
        extra = component_terms(label.word, self.catalog.entries)
        return [label.text or label.mark, *label.also, *self.glossary.expand(label.text), *extra]

    def new_label(self, page, box, text):
        """A label for `box`, in points on page number `page`. Doesn't add it."""
        x0, y0, x1, y1 = self._pixels(page, box)
        rotation = 0
        if y1 - y0 > 1.5 * (x1 - x0):
            # Sideways: assume it reads the way most sideways labels here do.
            turned = Counter(label.word.get("r") for label in self.pages[page])
            rotation = 90 if turned[90] > turned[270] else 270
        return self._label(
            {"text": text, "conf": 100, "r": rotation, "box": [x0, y0, x1, y1],
             "src": "user", "ok": True}
        )

    def new_symbol(self, page, box, kind, turned=False):
        """A symbol in `box`, in points on page number `page`. Doesn't add it."""
        return self._label(
            {"text": "", "symbol": kind, "conf": 100, "r": 90 if turned else 0,
             "box": self._pixels(page, box), "src": "user", "ok": True}
        )

    def page_image(self, page):
        """The scan of a page in grey, as an array."""
        return np.asarray(Image.open(io.BytesIO(self._jpegs[page])).convert("L"))

    def reboxed(self, label, page, box, redrawn=False):
        """The record for `label` with a new box, in points on page number `page`."""
        word = {**label.word, "box": self._pixels(page, box), "src": "user", "ok": True}
        if redrawn:
            # A box drawn by hand fits the text, so it needs no separate letter height.
            word.pop("h", None)
        return word

    def _pixels(self, page, box):
        """`box` as whole pixels of the page image, kept inside it."""
        width, height = self._sizes[page]
        x0, y0, x1, y1 = (round(value * self._dpi / 72) for value in box)
        return [max(0, x0), max(0, y0), min(width, x1), min(height, y1)]

    def joined_label(self, labels):
        """One label holding the phrase the labels make, in reading order. Doesn't add it.

        Orders the words as joinSelected in the browser editor does.
        """
        words = [label.word for label in labels]
        counts = Counter(word["r"] for word in words)
        rotation = min(counts, key=lambda r: (-counts[r], r))
        height = _middle(frame_size(word)[1] for word in words)

        def reading_order(word):
            x0, y0, x1, y1 = word["box"]
            x, y = (x0 + x1) / 2, (y0 + y1) / 2
            along, across = {0: (x, y), 180: (-x, -y), 90: (y, -x), 270: (-y, x)}[rotation]
            return math.floor(across / (height * 0.7) + 0.5), along

        words.sort(key=reading_order)
        boxes = list(zip(*(word["box"] for word in words)))
        joined = {
            "text": " ".join(word["text"] for word in words),
            "conf": min(word.get("conf", 100) for word in words),
            "r": rotation,
            "box": [min(boxes[0]), min(boxes[1]), max(boxes[2]), max(boxes[3])],
            "src": "user",
            "ok": True,
            # A label that is itself two lines tall knows its own letter height.
            "h": round(_middle(word.get("h") or frame_size(word)[1] for word in words)),
        }
        also = list(dict.fromkeys(term for word in words for term in word.get("also", [])))
        if also:
            joined["also"] = also[:MAX_ALSO]
        if all(label.is_note for label in labels):
            joined["note"] = True
        for field in ("component", "part"):  # kept where the words agree
            values = {word[field] for word in words if word.get(field)}
            if len(values) == 1:
                joined[field] = values.pop()
        if "component" not in joined:
            joined.pop("part", None)
        return self._label(joined)

    def _label(self, word):
        return Label(word, 72 / self._dpi)

    def changed_on_disk(self):
        try:
            return _digest(self.path) != self._digest
        except OSError:
            return True

    def additions(self):
        """Things other programs added to the PDF, which rebuilding it would lose."""
        found = []
        with pikepdf.open(self.path) as pdf:
            strip_navigation(pdf, len(self.pages))
            if len(pdf.pages) > len(self.pages):
                found.append("more pages")
            if any(len(page.get("/Annots", [])) for page in pdf.pages):
                found.append("notes, highlights or links")
            if len(pdf.open_outline().root):
                found.append("bookmarks")
            if set(pdf.attachments) - {DATA_NAME}:
                found.append("other attached files")
        return found

    def save(self, path=None, extras=(False, False)):
        """Rebuild the PDF with the current labels. `extras` is whether to add the bookmarks,
        links and index of navigation.py, and whether to add outlines on the sheet too. Returns
        what went wrong with those, or "": the labels matter more, and are saved all the same.

        The new file is built and read back beside the old one before it takes
        its place, so a failed save leaves the old one alone.
        """
        target = str(path or self.path)
        if target == self.path and self.changed_on_disk():
            raise SaveError(
                "The PDF has changed, moved or been deleted since you opened it, so it was not "
                "overwritten. Use Save As to keep your edits in another file."
            )
        # Replacing a file works even if it is marked read-only, so check first.
        if os.path.exists(target) and not os.stat(target).st_mode & 0o200:
            raise SaveError("The file is read-only. Use Save As to save under another name.")
        pages = [
            {"jpeg": jpeg, "width": w, "height": h, "words": [label.word for label in labels]}
            for jpeg, (w, h), labels in zip(self._jpegs, self._sizes, self.pages)
        ]
        try:
            # Its own folder, so nothing already there can be overwritten.
            with tempfile.TemporaryDirectory(
                prefix=".schematic-editor-", dir=os.path.dirname(target) or "."
            ) as folder:
                draft = os.path.join(folder, os.path.basename(target))
                records = self.catalog.records()
                if self.glossary:
                    records["glossary"] = self.glossary.records()
                write_pdf(draft, pages, self._dpi, {**self._meta, **records})
                problem = self._navigate(draft, extras) if extras[0] else ""
                data, jpegs = read_pdf(draft)
                extras = ("components", "units", "glossary")
                same_words = [p["words"] for p in data["pages"]] == [p["words"] for p in pages]
                same_records = {k: data[k] for k in extras if k in data} == records
                if jpegs != self._jpegs or not same_words or not same_records:
                    raise SaveError("The new file did not read back correctly.")
                digest = _digest(draft)
                if os.path.exists(target):
                    os.chmod(draft, os.stat(target).st_mode & 0o777)
                os.replace(draft, target)
        except SaveError:
            raise
        except Exception as error:  # whatever went wrong, it wasn't saved: say so
            raise SaveError(f"The file could not be written ({error}).") from error
        self.path, self._digest = target, digest
        self.extras = (False, False) if problem else (extras[0], extras[0] and extras[1])
        return problem

    def _navigate(self, draft, extras):
        """Returns what went wrong, if anything. The draft is as it was then."""
        try:
            made = io.BytesIO()
            with pikepdf.open(draft) as pdf:
                add_navigation(pdf, self, outlines=extras[1])
                pdf.save(made)
            Path(draft).write_bytes(made.getvalue())
        except Exception as error:
            return f"{type(error).__name__}: {error}"
        return ""


def _extras(path):
    with pikepdf.open(path) as pdf:
        made = pdf.Root.get(NAVIGATION)
        return made is not None, made is not None and bool(made.get("/Outlines"))


def to_show(content):
    """A PDF file, as bytes, without what save added for other viewers."""
    try:
        with pikepdf.open(io.BytesIO(content)) as pdf:
            if NAVIGATION not in pdf.Root:
                return content
            strip_navigation(pdf)
            shown = io.BytesIO()
            pdf.save(shown)
            return shown.getvalue()
    except (pikepdf.PdfError, KeyError, ValueError, TypeError):
        return content  # whatever is wrong with it, opening it will tell


def _middle(values):
    values = sorted(values)
    return values[len(values) // 2]


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
