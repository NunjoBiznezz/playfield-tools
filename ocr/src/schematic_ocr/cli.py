#!/usr/bin/env python3
"""
schematic-ocr
=============
Turn a large-format scanned PDF (schematics, wiring diagrams, engineering
drawings, etc.) into a searchable PDF, even when the labels on the page run
in multiple directions (horizontal AND sideways/upside-down).

Standard OCR tools (including ocrmypdf's default mode) assume all text reads
left-to-right. On a schematic where component labels are rotated 90 degrees
to run alongside vertical wires, that assumption causes the invisible text
layer to end up misaligned with what's actually printed on the page. This
script works around that by running OCR FOUR times per page -- once with the
page as-is, and once with it rotated 90, 180, and 270 degrees -- keeping only
the highest-confidence reading for each spot on the page, and placing the
invisible, searchable text back at the correct position AND angle.

It also fixes a common scanner quirk where a PDF's visible page (CropBox) is
smaller than its full underlying canvas (MediaBox); left alone, that mismatch
can make some OCR tools rasterize the wrong region and produce a blank or
squashed-looking result.

It can read the page with either of two open-source OCR engines:

    docTR      much better on hand-lettered schematics (an optional extra;
               a large install, as it uses PyTorch)
    Tesseract  small and quick to install; fine for printed lettering

By default it uses docTR when it is installed, and otherwise Tesseract with a
warning saying how to add docTR.

--------------------------------------------------------------------------
SETUP
--------------------------------------------------------------------------
Needs Poppler (and Tesseract, for the Tesseract engine) besides Python:

    macOS (Homebrew):   brew install tesseract poppler
    Debian / Ubuntu:    sudo apt install tesseract-ocr poppler-utils

Then install this tool (see README.md), e.g. with pipx, and add docTR:

    pipx install "git+https://github.com/NunjoBiznezz/playfield-tools#subdirectory=ocr"
    pipx inject schematic-ocr "python-doctr[torch]"

--------------------------------------------------------------------------
USAGE
--------------------------------------------------------------------------
    schematic-ocr input.pdf output.pdf

Common options:

    --engine auto           auto (default), doctr or tesseract.
    --dpi 300               Resolution to render/OCR at (default 300).
    --min-conf N            Minimum OCR confidence (0-100) to keep a word.
                            Default 50 for docTR, 55 for Tesseract. Lower
                            catches more text but also more garbage.
    --keep-wires            Don't erase long straight lines (wires) from the
                            copy that is read. Erasing them helps the letters
                            they run through; the output page is never changed.
    --no-word-fix           Don't add common schematic words for near-misses
                            (e.g. TRANSFORMER for a word read as TRANSFORRER).
    --words FILE            More words for that, one per line.
    --single-orientation    Read the page only the normal way up. About 4x
                            faster; fine for ordinary documents.
    --jpeg-quality 82       Quality (1-100) of the page image (default 82).
    --lang eng              Tesseract language (default eng).

Example:

    schematic-ocr "Schematic.pdf" "Schematic_OCR.pdf"

The output is a normal, searchable PDF you can open in Preview, Acrobat, or
any other PDF viewer, and Cmd-F / Ctrl-F to find text on it.
"""

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

from PIL import Image

Image.MAX_IMAGE_PIXELS = None  # these are large, legitimate scans, not bombs

import pikepdf
from pypdf import PdfReader, PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as canvaslib

from .engines import pick_engine, remove_wires
from .vocab import WordFixer

# ---------------------------------------------------------------------------
# Geometry helpers for the 4-orientation OCR pass
# ---------------------------------------------------------------------------

# For a word found after rotating the page image by `r` degrees
# counter-clockwise (via PIL's exact 90-degree transpose ops), these tables
# say: (a) what angle to draw the invisible text at on the ORIGINAL page so
# it lines up with the real, physically-rotated glyphs, and (b) which corner
# of the word's rotated-frame bounding box is the "start of the baseline" in
# original-page pixel coordinates (used as the text's anchor point).
ANGLE_FOR_ROTATION = {0: 0, 90: 270, 180: 180, 270: 90}
ANCHOR_FOR_ROTATION = {
    0: lambda w: (w["x0"], w["y1"]),
    90: lambda w: (w["x0"], w["y0"]),
    180: lambda w: (w["x1"], w["y0"]),
    270: lambda w: (w["x1"], w["y1"]),
}


def inverse_map(px, py, r, W, H):
    """Map a point from the `r`-degrees-rotated image back to the pixel
    coordinates of the original (0-degree) image, where W,H are the
    ORIGINAL image's width/height in pixels."""
    if r == 0:
        return px, py
    elif r == 90:
        return W - 1 - py, px
    elif r == 180:
        return W - 1 - px, H - 1 - py
    elif r == 270:
        return py, H - 1 - px
    raise ValueError(r)


def rotate_image(im, r):
    """The image turned by r degrees (0, 90, 180 or 270, counter-clockwise; exact, no
    resampling)."""
    if r == 0:
        return im
    elif r == 90:
        return im.transpose(Image.ROTATE_90)
    elif r == 180:
        return im.transpose(Image.ROTATE_180)
    elif r == 270:
        return im.transpose(Image.ROTATE_270)
    raise ValueError(r)


def ocr_one_orientation(engine, im, r, lang, min_conf):
    """Read `im` turned by r degrees and return its words, with bounding boxes mapped
    back into the ORIGINAL image's pixel coordinates."""
    W, H = im.size  # original (0-degree) size
    rim = rotate_image(im, r)

    words = []
    for w in engine.read(rim, lang=lang):
        txt, conf = w["text"], w["conf"]
        if not txt or conf < min_conf or len(txt) < 2 or not any(ch.isalnum() for ch in txt):
            continue
        rx0, ry0, rx1, ry1 = w["x0"], w["y0"], w["x1"], w["y1"]
        if len(txt) >= 3 and (ry1 - ry0) > (rx1 - rx0):
            continue  # taller than wide in its own frame: sideways text misread this way up
        corners = [
            inverse_map(rx0, ry0, r, W, H),
            inverse_map(rx1, ry0, r, W, H),
            inverse_map(rx1, ry1, r, W, H),
            inverse_map(rx0, ry1, r, W, H),
        ]
        xs = [c[0] for c in corners]
        ys = [c[1] for c in corners]
        words.append({
            "text": txt, "conf": conf, "r": r,
            "x0": min(xs), "y0": min(ys), "x1": max(xs), "y1": max(ys),
            "rw": rx1 - rx0, "rh": ry1 - ry0,
        })
    return words


def iou(a, b):
    """How much two word boxes overlap: overlap area / the smaller box's area (0 = apart, 1 =
    one inside the other)."""
    ax0, ay0, ax1, ay1 = a["x0"], a["y0"], a["x1"], a["y1"]
    bx0, by0, bx1, by1 = b["x0"], b["y0"], b["x1"], b["y1"]
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    iw, ih = max(0, ix1 - ix0), max(0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = (ax1 - ax0) * (ay1 - ay0)
    area_b = (bx1 - bx0) * (by1 - by0)
    return inter / max(1e-6, min(area_a, area_b))


UPRIGHT_BONUS = 8


def dedupe_words(words):
    """Keep the highest-confidence reading for each spot on the page,
    discarding lower-confidence overlapping guesses from the "wrong"
    orientation passes."""
    # Upright text read upside down can look just as convincing ("FUSE" -> "asnd"), so the
    # normal way up wins unless another reading is clearly more confident.
    words = sorted(words, key=lambda w: -(w["conf"] + (UPRIGHT_BONUS if w["r"] == 0 else 0)))
    accepted = []
    for w in words:
        if not any(iou(w, a) > 0.25 for a in accepted):
            accepted.append(w)
    return accepted


# ---------------------------------------------------------------------------
# PDF box normalization (fixes the CropBox/MediaBox mismatch pitfall)
# ---------------------------------------------------------------------------

def normalize_boxes(input_pdf, normalized_pdf):
    """Copy the PDF with each page's MediaBox set to its CropBox (and Trim/Bleed/Art boxes
    removed), so the page is rasterised exactly as it is seen."""
    pdf = pikepdf.open(input_pdf)
    for page in pdf.pages:
        crop = page.get("/CropBox")
        media = page.get("/MediaBox")
        if crop is not None and list(crop) != list(media):
            page.MediaBox = crop
        for box in ("/TrimBox", "/BleedBox", "/ArtBox"):
            if box in page:
                del page[box]
    pdf.save(normalized_pdf)


# ---------------------------------------------------------------------------
# Main per-page pipeline
# ---------------------------------------------------------------------------

def process_page(engine, png_path, dpi, lang, min_conf, jpeg_quality, single_orientation,
                 keep_wires, fixer, page_pdf_path):
    """OCR one page image and write it as a one-page PDF: the scan as a JPEG background, plus
    every word found as invisible text at the right place, size and angle."""
    im = Image.open(png_path).convert("L")  # grayscale for OCR: lighter/faster
    W, H = im.size
    if not keep_wires:
        im = remove_wires(im, dpi)  # only the copy that is read; the page image is untouched

    orientations = [0] if single_orientation else [0, 90, 180, 270]
    all_words = []
    for r in orientations:
        print(f"    OCR pass at {r} degrees...", flush=True)
        all_words.extend(ocr_one_orientation(engine, im, r, lang, min_conf))

    accepted = dedupe_words(all_words)
    print(f"    kept {len(accepted)} words after de-duplication", flush=True)

    if fixer:
        extra = []
        for w in accepted:
            fixed = fixer.fix(w["text"])
            if fixed:
                extra.append(dict(w, text=fixed))
        accepted += extra
        print(f"    added {len(extra)} common words for near-misses", flush=True)

    # Background image, recompressed to keep file size reasonable
    bg_im = Image.open(png_path).convert("RGB")
    bg_path = png_path + ".bg.jpg"
    bg_im.save(bg_path, "JPEG", quality=jpeg_quality)

    page_w_pt = W / dpi * 72.0
    page_h_pt = H / dpi * 72.0

    c = canvaslib.Canvas(page_pdf_path, pagesize=(page_w_pt, page_h_pt))
    c.drawImage(ImageReader(bg_path), 0, 0, width=page_w_pt, height=page_h_pt)

    for w in accepted:
        text = w["text"]
        r = w["r"]
        px, py = ANCHOR_FOR_ROTATION[r](w)
        x_pt = px / dpi * 72.0
        y_pt = page_h_pt - (py / dpi * 72.0)
        fontsize = max(3.0, (w["rh"] / dpi * 72.0) * 0.85)
        target_width_pt = w["rw"] / dpi * 72.0

        c.saveState()
        c.translate(x_pt, y_pt)
        c.rotate(ANGLE_FOR_ROTATION[r])
        try:
            natural_width = c.stringWidth(text, "Helvetica", fontsize)
        except Exception:
            natural_width = 0
        scale = 100.0
        if natural_width > 0.01:
            scale = max(20.0, min(400.0, 100.0 * target_width_pt / natural_width))

        to = c.beginText(0, 0)
        to.setTextRenderMode(3)  # invisible
        to.setFont("Helvetica", fontsize)
        to.setHorizScale(scale)
        to.textOut(text)
        c.drawText(to)
        c.restoreState()

    c.showPage()
    c.save()
    os.remove(bg_path)


def natural_page_number(path):
    """Page number from a pdftoppm file name like 'page-12.png' (so page 10 sorts after page 9)."""
    m = re.search(r"-(\d+)\.png$", path)
    return int(m.group(1)) if m else 0


def main():
    """Command line: normalise the PDF, rasterise every page with pdftoppm, OCR each page, then
    join the pages into the output PDF."""
    ap = argparse.ArgumentParser(prog="schematic-ocr", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    from . import __version__
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("input_pdf")
    ap.add_argument("output_pdf")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--lang", default="eng")
    ap.add_argument("--engine", choices=["auto", "doctr", "tesseract"], default="auto",
                    help="OCR engine (default auto: docTR if installed, else Tesseract).")
    ap.add_argument("--min-conf", type=float, default=None,
                    help="Lowest confidence (0-100) to keep a word (default 50 docTR, 55 Tesseract).")
    ap.add_argument("--keep-wires", action="store_true",
                    help="Don't erase long straight lines from the copy that is read.")
    ap.add_argument("--no-word-fix", action="store_true",
                    help="Don't add common schematic words for near-misses.")
    ap.add_argument("--words", metavar="FILE",
                    help="Extra words for word fixing, one per line.")
    ap.add_argument("--jpeg-quality", type=int, default=82)
    ap.add_argument("--single-orientation", action="store_true",
                     help="Skip the 90/180/270 passes (faster; use for normal upright text).")
    args = ap.parse_args()

    if shutil.which("pdftoppm") is None:
        sys.exit("Error: 'pdftoppm' not found. Install it with: brew install poppler (macOS) "
                 "or sudo apt install poppler-utils (Linux)")
    try:
        engine = pick_engine(args.engine)
    except RuntimeError as e:
        sys.exit(f"Error: {e}")
    print(f"Engine: {engine.name}", flush=True)
    min_conf = engine.default_min_conf if args.min_conf is None else args.min_conf
    fixer = None
    if not args.no_word_fix:
        extra = open(args.words).read().split("\n") if args.words else ()
        fixer = WordFixer(extra)

    with tempfile.TemporaryDirectory() as tmp:
        normalized_pdf = os.path.join(tmp, "normalized.pdf")
        print("Normalizing page boxes...", flush=True)
        normalize_boxes(args.input_pdf, normalized_pdf)

        print(f"Rasterizing at {args.dpi} dpi...", flush=True)
        prefix = os.path.join(tmp, "page")
        subprocess.run(["pdftoppm", "-png", "-r", str(args.dpi), normalized_pdf, prefix], check=True)

        png_files = sorted(glob.glob(prefix + "-*.png"), key=natural_page_number)
        if not png_files:
            # single-page PDFs sometimes get named without a page suffix
            png_files = sorted(glob.glob(prefix + "*.png"))
        if not png_files:
            sys.exit("Error: rasterization produced no page images.")

        page_pdfs = []
        for i, png in enumerate(png_files, start=1):
            print(f"Page {i}/{len(png_files)}: {os.path.basename(png)}", flush=True)
            page_pdf = os.path.join(tmp, f"page_{i}.pdf")
            process_page(engine, png, args.dpi, args.lang, min_conf, args.jpeg_quality,
                         args.single_orientation, args.keep_wires, fixer, page_pdf)
            page_pdfs.append(page_pdf)

        print("Assembling final PDF...", flush=True)
        writer = PdfWriter()
        for p in page_pdfs:
            reader = PdfReader(p)
            for page in reader.pages:
                writer.add_page(page)
        with open(args.output_pdf, "wb") as f:
            writer.write(f)

    print(f"Done: {args.output_pdf}")


if __name__ == "__main__":
    main()
