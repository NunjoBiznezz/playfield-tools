"""
OCR engines for schematic-ocr.

Each engine reads one upright page image and returns the words it found:
    {"text": str, "conf": 0-100, "x0", "y0", "x1", "y1"}   (pixels in that image)

- DoctrEngine: docTR (open source, Apache 2.0) with its "parseq" reader. Much better
  on hand-lettered schematics. Needs the optional extra:  pip install "schematic-ocr[doctr]"
- TesseractEngine: Tesseract. Small and fast to install; fine for printed lettering.

pick_engine("auto") uses docTR when it is installed, otherwise Tesseract with a warning.
"""

import shutil
import sys

import numpy as np
from PIL import Image

DOCTR_HINT = (
    'pipx inject schematic-ocr "python-doctr[torch]"\n'
    '    (or, with pip:  pip install "schematic-ocr[doctr]")'
)


class TesseractEngine:
    """Tesseract in sparse-text mode (finds scattered labels, not just paragraphs)."""

    name = "tesseract"
    default_min_conf = 55

    def __init__(self):
        if shutil.which("tesseract") is None:
            raise RuntimeError(
                "'tesseract' not found. Install it with: brew install tesseract (macOS) "
                "or sudo apt install tesseract-ocr (Linux)")
        import pytesseract
        self._pt = pytesseract

    def read(self, im, lang="eng"):
        """Words in a grayscale PIL image."""
        d = self._pt.image_to_data(im, lang=lang, output_type=self._pt.Output.DICT,
                                   config="--psm 11", timeout=280)
        words = []
        for i, txt in enumerate(d["text"]):
            try:
                conf = float(d["conf"][i])
            except (ValueError, TypeError):
                conf = -1
            x, y, w, h = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
            words.append({"text": txt.strip(), "conf": conf,
                          "x0": x, "y0": y, "x1": x + w, "y1": y + h})
        return words


class DoctrEngine:
    """docTR: a text detector plus the parseq reader, run over the page in overlapping tiles.

    docTR shrinks whatever it is given to about 1024 pixels, which would make the small
    labels on a big schematic unreadable, so the page is cut into tiles near that size.
    Tiles overlap by more than the longest label, and a word touching a tile's inner edge
    is dropped (the next tile sees it whole)."""

    name = "doctr"
    default_min_conf = 50
    TILE = 1280
    OVERLAP = 400
    BATCH = 4

    def __init__(self):
        from doctr.models import ocr_predictor  # ImportError if not installed
        print("Loading docTR models (the first run downloads about 200 MB)...", flush=True)
        self.model = ocr_predictor(det_arch="db_resnet50", reco_arch="parseq",
                                   pretrained=True, assume_straight_pages=True)

    def _tiles(self, W, H):
        """(x, y, w, h) of the tiles covering a W x H image."""
        step = self.TILE - self.OVERLAP
        xs = list(range(0, max(1, W - self.OVERLAP), step)) if W > self.TILE else [0]
        ys = list(range(0, max(1, H - self.OVERLAP), step)) if H > self.TILE else [0]
        return [(x, y, min(self.TILE, W - x), min(self.TILE, H - y)) for y in ys for x in xs]

    def read(self, im, lang="eng"):
        """Words in a grayscale PIL image (lang is ignored: docTR reads Latin script)."""
        gray = np.asarray(im.convert("L"))
        H, W = gray.shape
        todo = []
        for (x, y, w, h) in self._tiles(W, H):
            t = gray[y:y + h, x:x + w]
            if (t < 128).mean() < 0.0005:  # blank paper: nothing to read
                continue
            todo.append(((x, y, w, h), np.repeat(t[:, :, None], 3, axis=2)))

        words = []
        edge = 3  # pixels: a box this close to a tile's inner edge was cut off
        for i in range(0, len(todo), self.BATCH):
            batch = todo[i:i + self.BATCH]
            result = self.model([a for _, a in batch])
            for ((tx, ty, tw, th), _), page in zip(batch, result.pages):
                for block in page.blocks:
                    for line in block.lines:
                        for wd in line.words:
                            (gx0, gy0), (gx1, gy1) = wd.geometry
                            x0, x1 = gx0 * tw, gx1 * tw
                            y0, y1 = gy0 * th, gy1 * th
                            if ((tx > 0 and x0 < edge) or (ty > 0 and y0 < edge)
                                    or (tx + tw < W and x1 > tw - edge)
                                    or (ty + th < H and y1 > th - edge)):
                                continue
                            words.append({"text": wd.value.strip(), "conf": 100.0 * wd.confidence,
                                          "x0": tx + x0, "y0": ty + y0,
                                          "x1": tx + x1, "y1": ty + y1})
            done = min(i + self.BATCH, len(todo))
            print(f"\r      {done}/{len(todo)} tiles", end="", flush=True)
        if todo:
            print(flush=True)
        return words


def doctr_available():
    """True if the docTR engine can be imported (without loading its models)."""
    try:
        import doctr.models  # noqa: F401
        return True
    except Exception:
        return False


def pick_engine(choice):
    """The engine to use for --engine auto / doctr / tesseract."""
    if choice == "doctr":
        if not doctr_available():
            sys.exit("Error: the docTR engine isn't installed. Add it with:\n    " + DOCTR_HINT)
        return DoctrEngine()
    if choice == "tesseract":
        return TesseractEngine()
    # auto
    if doctr_available():
        return DoctrEngine()
    print("WARNING: using the Tesseract engine, because docTR isn't installed. docTR reads\n"
          "hand-lettered schematics much better (Tesseract misses most of that lettering).\n"
          "To add it:\n    " + DOCTR_HINT + "\n", file=sys.stderr, flush=True)
    return TesseractEngine()


# ---------------------------------------------------------------------------
# Wire removal (on the copy that is read, never on the output image)
# ---------------------------------------------------------------------------

def _long_runs(dark, min_len):
    """Mask of dark pixels that lie in a horizontal run at least min_len long."""
    H, W = dark.shape
    out = np.zeros_like(dark)
    if W < min_len:
        return out
    for r0 in range(0, H, 512):  # in bands, to keep memory down on big pages
        b = dark[r0:r0 + 512].astype(np.int32)
        c = np.concatenate([np.zeros((b.shape[0], 1), np.int32), np.cumsum(b, axis=1)], axis=1)
        full = (c[:, min_len:] - c[:, :-min_len]) == min_len  # run of min_len starts here
        f = np.concatenate([np.zeros((b.shape[0], 1), np.int32),
                            np.cumsum(full, axis=1, dtype=np.int32)], axis=1)
        j = np.arange(W)
        hi = np.minimum(j + 1, full.shape[1])
        lo = np.clip(j - min_len + 1, 0, full.shape[1])
        out[r0:r0 + 512] = (f[:, hi] - f[:, lo]) > 0
    return out


def remove_wires(im, dpi):
    """A copy of a grayscale image with long straight horizontal and vertical lines
    (wires, borders) erased, so they don't run through the letters being read.
    Lines shorter than 0.3 inch - letter strokes - are kept."""
    from PIL import ImageFilter
    min_len = max(20, int(0.3 * dpi))
    a = np.asarray(im.convert("L"))
    dark = a < 128
    lines = _long_runs(dark, min_len) | _long_runs(dark.T, min_len).T
    mask = Image.fromarray((lines * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3))
    out = a.copy()
    out[np.asarray(mask) > 0] = 255
    return Image.fromarray(out)
