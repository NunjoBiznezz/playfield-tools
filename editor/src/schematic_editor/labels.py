"""Labels stored inside a PDF by schematic-ocr, and saving changes to them.

schematic-ocr does the reading and writing (schematic_ocr.pdfdata, which also
describes the format), so both editors build the PDF in exactly the same way.
"""

import hashlib
import os
import tempfile
from pathlib import Path

import pikepdf
from schematic_ocr.pdfdata import DATA_NAME, read_pdf, write_pdf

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
        x0, y0, x1, y1 = (value * scale for value in word["box"])
        self.box = (x0, y0, x1, y1)  # points from the page's top left
        word["text"]  # raise now if it is missing

    @property
    def text(self):
        return self.word["text"]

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
        """Same four states as the browser editor."""
        if self.checked:
            return "checked"
        if self.confidence >= 85:
            return "sure"
        return "unsure" if self.confidence >= 65 else "doubtful"

    def edited(self, text, also):
        """The record with new wording. An edited label counts as checked."""
        word = {**self.word, "text": text, "also": list(also), "src": "user", "ok": True}
        if not also:
            del word["also"]
        return word

    def marked_checked(self):
        return {**self.word, "ok": True}


class LabelFile:
    """The labels of one PDF: `pages` is a list of labels for each page."""

    def __init__(self, path):
        """Raises ValueError if the PDF has no label data, or it can't be used."""
        self.path = str(path)
        try:
            self._digest = _digest(self.path)
            data, self._jpegs = read_pdf(self.path)
            self._dpi = data["dpi"]
            scale = 72 / self._dpi
            self._sizes = [(page["width"], page["height"]) for page in data["pages"]]
            self.pages = [[Label(word, scale) for word in page["words"]] for page in data["pages"]]
            self._meta = {k: v for k, v in data.items() if k not in ("pages", "dpi")}
        except pikepdf.PasswordError as error:
            raise ValueError("Labels in password-protected PDFs are not supported.") from error
        except (
            pikepdf.PdfError, OSError, AttributeError, KeyError, TypeError, ZeroDivisionError,
        ) as error:
            raise ValueError(f"The label data could not be read ({error!r}).") from error

    def changed_on_disk(self):
        try:
            return _digest(self.path) != self._digest
        except OSError:
            return True

    def additions(self):
        """Things other programs added to the PDF, which rebuilding it would lose."""
        found = []
        with pikepdf.open(self.path) as pdf:
            if any(len(page.get("/Annots", [])) for page in pdf.pages):
                found.append("notes, highlights or links")
            if len(pdf.open_outline().root):
                found.append("bookmarks")
            if set(pdf.attachments) - {DATA_NAME}:
                found.append("other attached files")
        return found

    def save(self, path=None):
        """Rebuild the PDF with the current labels.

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
                write_pdf(draft, pages, self._dpi, self._meta)
                data, jpegs = read_pdf(draft)
                if jpegs != self._jpegs or [p["words"] for p in data["pages"]] != [
                    p["words"] for p in pages
                ]:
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


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
