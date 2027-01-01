# schematic-ocr

Makes old scanned schematic PDFs searchable, so you can press Cmd-F / Ctrl-F and
jump to a part number, wire colour, coil or switch name.

It was written for pinball schematics, but it works on any large scanned drawing.
Ordinary OCR tools assume all text reads left to right. On a schematic many labels
run sideways along the wires, so those tools either miss them or put the hidden
text in the wrong place. `schematic-ocr` reads every page four times (as-is and
turned 90, 180 and 270 degrees), keeps the best reading for each spot, and puts
the invisible text back at the right place and angle. The page still looks
exactly like the scan.

It can read the page with either of two open-source OCR engines:

| Engine | Good for | Install size |
|---|---|---|
| **docTR** (recommended) | Hand-lettered schematics, like most 1960s-70s electromechanical games. On a Williams Lady Luck schematic it found about twice as many words as Tesseract. | Large (about 1 GB, as it uses PyTorch) |
| **Tesseract** | Printed lettering (e.g. later Gottlieb and Bally schematics) | Small |

By default it uses docTR when it's installed. Otherwise it uses Tesseract and prints a
warning saying how to add docTR.

To help with hand lettering it also:
- **erases long straight wires** from the copy it reads (so they don't run through the
  letters), and
- **adds common schematic words for near-misses**: a word read as `TRANSFORRER` also
  gets `TRANSFORMER` at the same spot, so a search finds it. The word as read is kept too.

Neither changes how the page looks: the output page is always the original scan.

OCR on old hand lettering is never perfect, so there's also an **editor** for checking
and correcting the words afterwards (see [Correcting the words](#correcting-the-words)).

It also fixes a common scanner quirk where the visible page (CropBox) is smaller
than the full page (MediaBox), which otherwise gives blank or squashed results.

## What you need

- **Python 3.10 or newer** (3.9 works for the Tesseract engine only)
- **Poppler** (for its `pdftoppm` tool) and **Tesseract** (the fallback engine), which
  pip can't install for you:

| System | Command |
|---|---|
| macOS ([Homebrew](https://brew.sh)) | `brew install tesseract poppler` |
| Debian / Ubuntu / Raspberry Pi OS | `sudo apt install tesseract-ocr poppler-utils` |
| Fedora | `sudo dnf install tesseract poppler-utils` |
| Windows | Tesseract from the [UB Mannheim installer](https://github.com/UB-Mannheim/tesseract/wiki), Poppler from [poppler-windows](https://github.com/oschwartz10612/poppler-windows/releases); add both `bin` folders to your PATH |

Check they're found: `tesseract --version` and `pdftoppm -v`.

## Install

The easiest way is [pipx](https://pipx.pypa.io), which gives the tool its own
Python environment and puts the `schematic-ocr` command on your path:

```bash
brew install pipx        # or: sudo apt install pipx   /   python3 -m pip install --user pipx
pipx ensurepath          # once; then open a new terminal
pipx install "git+https://github.com/NunjoBiznezz/playfield-tools#subdirectory=ocr"
pipx inject schematic-ocr "python-doctr[torch]"      # the docTR engine (recommended)
```

The last line is optional but strongly recommended for hand-lettered schematics. The
first time docTR runs it downloads its models (about 200 MB).

**From a downloaded release:** on the
[Releases page](https://github.com/NunjoBiznezz/playfield-tools/releases), download the
`schematic_ocr-<version>-py3-none-any.whl` file from the latest `ocr-v...` release, then:

```bash
pipx install ./schematic_ocr-1.2.0-py3-none-any.whl
pipx inject schematic-ocr "python-doctr[torch]"
```

**With plain pip** (in a virtual environment):

```bash
python3 -m venv ~/.venvs/schematic-ocr
~/.venvs/schematic-ocr/bin/pip install "schematic-ocr[doctr] @ git+https://github.com/NunjoBiznezz/playfield-tools#subdirectory=ocr"
~/.venvs/schematic-ocr/bin/schematic-ocr --help
```

**Without installing** (from a copy of this folder):
`pip install -r requirements.txt` (plus `pip install "python-doctr[torch]"`), then run `python3 -m schematic_ocr` from inside `src/`.

To upgrade later: `pipx upgrade schematic-ocr` (or `pipx install --force ...` with a newer wheel).

## Use

```bash
schematic-ocr "Lady Luck schematic.pdf" "Lady Luck schematic OCR.pdf"
```

Open the new PDF in Preview, Acrobat or any PDF viewer and search it.

| Option | Default | What it does |
|---|---|---|
| `--engine` | `auto` | `auto` (docTR if installed, else Tesseract), `doctr` or `tesseract` |
| `--dpi` | 300 | Resolution the pages are read at. Higher can help with tiny print, but is slower and makes a bigger file. Going above the scan's own resolution doesn't add detail. |
| `--min-conf` | 50 docTR, 55 Tesseract | Lowest confidence (0-100) for a word to be kept. Lower finds more text but also more junk. |
| `--keep-wires` | off | Don't erase long straight lines from the copy that is read |
| `--no-word-fix` | off | Don't add common schematic words for near-misses |
| `--words FILE` | | More words for that (one per line), e.g. the feature names of one game |
| `--single-orientation` | off | Only read the page the normal way up. About 4x faster; fine for manuals and other ordinary documents. |
| `--jpeg-quality` | 82 | Quality of the page image in the output (1-100). Lower makes a smaller file. |
| `--lang` | `eng` | Tesseract language (e.g. `deu`; that language's data must be installed) |
| `--version` | | Show the version |

### Tips

- Large schematics take a while: each page is read four times. With docTR a big
  schematic can take several minutes or more per page; progress is printed as it goes.
- If a schematic was scanned at 200 dpi, `--dpi 200` is faster and reads just as well.
- The output page image is a re-compressed JPEG of the scan. If you need the
  original quality, raise `--jpeg-quality` to 90-95.
- Part numbers and short codes are harder than words: they can't be fixed from the
  word list, so try a couple of spellings when searching (e.g. `15AG771` or `AG77`).
- Word fixing can occasionally add a word that isn't really there. Use `--no-word-fix`
  if that bothers you.

## Correcting the words

```bash
schematic-ocr edit "Lady Luck schematic OCR.pdf"
```

This opens an editor in your web browser with a box around every word that was read:
green for confident readings, amber and red for doubtful ones, blue for ones you've checked.
Hover over a box to see what it was read as (or press L to see every reading at once). The
selected word is shown enlarged in the side panel - turned upright, even for sideways labels -
next to its text, so you can compare the two without squinting at the page.

- **Next to check** (or Tab) jumps to the next doubtful word in reading order. Type the
  right text and press Enter (or Tab, to keep going); press Delete if it isn't a word at all.
- **Shift-drag** draws a box round a label that was missed, then type what it says. Use the
  direction buttons (or R) for sideways labels.
- **Alt-drag** selects everything in an area, e.g. junk read from a drawing, to delete at once.
- **Join as one phrase** (select several words, then press J) makes them one box holding the
  whole phrase, e.g. `INSERT DISPLAY LITES`. A search for the whole phrase then works in every
  PDF viewer; without it, some viewers only find the words one at a time. Each word on its
  own is still found.
- **Fixing a box:** drag the selected box's corners or edges to resize it, or drag inside it
  to move it. Or press B (**Redraw box**) and drag a new box round the word or phrase - handy
  after joining words, so the box fits the phrase.
- **Also searchable as** adds other words at the same spot - handy for abbreviations
  (`BLU` also as `BLUE`) or for alternative part numbers.
- **Find on page** shows what a search in a PDF viewer would find.
- **Save** (Cmd-S / Ctrl-S) rebuilds the PDF with your corrections in a few seconds. The page
  isn't read again and the scan isn't re-compressed.

The words are kept inside the PDF itself (as a small attached file), so you can close the
editor and carry on another day, or send the PDF to someone else to carry on. The editor runs
only on your computer; press Ctrl-C in the terminal to stop it. It only works on PDFs made by
schematic-ocr 1.2 or later.

A PDF with components in it, made in the desktop editor (`editor/`), can't be opened
here, because saving would lose their links to the labels. Use the desktop editor.

## Troubleshooting

- **"WARNING: using the Tesseract engine"** - docTR isn't installed in the tool's
  environment. Run `pipx inject schematic-ocr "python-doctr[torch]"`.
- **docTR won't install** - it needs Python 3.10 or newer. Reinstall with a newer Python:
  `pipx reinstall --python python3.12 schematic-ocr`, then inject docTR again.
- **`'tesseract' not found` / `'pdftoppm' not found`** - install them (see above), then
  open a new terminal.
- **`schematic-ocr: command not found`** after pipx - run `pipx ensurepath` and open a
  new terminal.
- **"has no schematic-ocr words in it"** from `schematic-ocr edit` - the PDF was made by an
  older version (or another tool). Run schematic-ocr on the original scan again.
- **Blank or empty output pages** - make sure the input really is a scan (an image).
  PDFs that already have text don't need this tool.

## For maintainers: making a release

The version is in `src/schematic_ocr/__init__.py`. To publish a new one:

1. Change `__version__` (e.g. to `1.3.0`) and commit.
2. Tag and push: `git tag ocr-v1.3.0 && git push origin ocr-v1.3.0`

GitHub Actions (`.github/workflows/release-ocr.yml`) then builds the wheel and source
archive and attaches them to a GitHub Release named for the tag. To build locally:
`python3 -m pip install build && python3 -m build ocr` (files land in `ocr/dist/`).

## License

MIT - see `LICENSE`. Free to use, change and share.
