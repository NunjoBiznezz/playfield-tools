# Schematic Editor

Desktop editor for scanned pinball schematics. It reads the text on
a scan, shows it as labels, and lets you correct them.

## Run it

    python3 -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -e ../ocr -e ".[dev,doctr]"
    schematic-editor                 # or: schematic-editor some.pdf

Install `../ocr` in the same command as shown: the editor uses its code to
read scans, read and write the PDF, and it is not on PyPI.

`doctr` is the OCR engine that copes with hand lettering. It is a large download;
leave it out to read scans with Tesseract. Reading scans also needs Poppler, and
Tesseract if you use it: `brew install poppler tesseract`.

In PyCharm, open this folder, choose `.venv` as the interpreter, and run the
module `schematic_editor`.

Tests: `pytest`

## What works

- File > Open, Open Recent, drag and drop, and a PDF named on the command line
- Several PDFs at once, in tabs; password-protected PDFs
- Zoom (Cmd +/-, pinch, or Cmd + scroll), Fit Width, Fit Page, pan
- Schematic > Make Scan Searchable reads a scan with schematic-ocr and opens the
  result. It runs in the background; the original is not changed
- Labels from PDFs made by schematic-ocr 1.2 or later: click one to see it in
  Properties. Boxes are blue for checked, green for sure, amber for unsure and
  red for doubtful. View > Show Labels hides them
- Editing: change a label's text or its also-searchable words in Properties.
  Enter or clicking away applies it. Undo and redo cover every change
- Adding: with the Label tool (L), drag a box round text OCR missed, type it, and press Enter
- Deleting and joining: Delete removes the selected labels; J joins them into one
  phrase, in reading order. Select several with Shift-click, or with the Select
  tool (V) drag round them
- Boxes: drag the edges or corners of the selected box to resize it. With the
  Select tool (V), drag inside it to move it. B redraws it: drag a new box
- Direction: Text runs in Properties sets which way a label reads; R turns it
- Finding: Cmd+F looks through the labels' text and look-ups, ignoring case, spaces
  and full stops. Enter goes to the next match, Shift+Enter to the one before
- Components: a relay, coil, switch or lamp is defined once, with a type, unit,
  machine location, other names and notes. Select labels and press K, or type a
  name under Belongs to in Properties. Part says which bit a label is, such as
  Coil or Switch A. The Components panel lists them by type or by unit with every
  place each appears; click one to go there. Giving one the name of another offers
  to merge them
- Glossary: what the abbreviations and wire colors on this schematic mean, kept in
  the PDF. G-Y is then also found as GREEN-YELLOW, and GATE RE. as GATE RELAY. Read
  it from the tables printed on the schematic, checking each row against its picture,
  add the Williams list, copy another PDF's, or type your own. They are worked out from
  the list, so changing an entry changes every label, and your own look-ups are
  never touched. A meaning can offer a choice: Insert / Backbox
- Properties shows what is selected close up and turned to read the right way up
- Symbols: with the Symbol tool (S), drag a box round a coil, switch or lamp on the
  drawing and say which it is. Find Similar (F) then looks for the others like it on
  the page, tells open from closed contacts, and shows pictures to check before it
  adds them. Symbols can belong to components just as labels do
- Schematic > Suggest Components names every symbol by the label above it, makes the
  components, and gives each its part: Gate Relay, Coil; Gate Relay, Switch A. Check
  them against the pictures first. It works best once the labels have been checked
- A make-break (M-B) is drawn as an open and a closed switch with one long leaf. Mark it as
  one symbol, with the box round both halves. It replaces halves that were marked singly
- Wiper contacts (the little circles of a match, ball count or drum unit) are linked to
  the unit named beside their row and numbered along it: Ball Count Unit, Contact A3. To find them, draw the box round just
  the circle. Each gets the number or letter printed beside it as its label, which can be
  changed or left blank in Properties
- Note, in Properties and on the right-click menu, is for what only informs: the name and
  number of the game, the maker's address. Notes have a grey outline once checked, can be
  searched for, and are never taken for the name of a component
- The Coils panel reads the coil location tables printed on the schematic and checks each
  line against the coils that are marked: whether there is one by that name, and whether
  it is in the square that the table says. It can also name a coil from the table
- Schematic > Correct Misreadings finds likely OCR mistakes in all labels that aren't
  checked yet, such as PESET for RESET, and shows each with its picture to approve. Edit >
  Replace does the same for one text of your own. Either is one undo step
- The saved PDF is made to be used in any viewer, such as Preview: bookmarks for the
  components, links from each switch to its coil and from each coil to an index with
  pictures at the end, and thin outlines with the letters of switches on the sheet. File >
  In the Saved PDF turns them off. The editor itself doesn't show them
- Next Label to Check (N) also stops at what looks like a wire color but isn't in the
  color table, such as P-O for R-O, even if it is marked checked. Mark Checked says it is
  right as it is
- Change to Symbol, in Properties and on the right-click menu, is for a drawing that was
  read as text, such as a circle taken for an O. It works on several labels at once
- The number printed in a coil (M-29-1100) is shown in Properties and the Components
  panel, and every coil can be searched for by it, however it was printed
- Where things are on the schematic, as in the printed coil tables (G-23), is shown in
  the Components panel, in Properties and for the mouse in the status bar. It is worked
  out from the grid marks, the letters and numbers along the edges, which have a brown
  outline. Tick or untick Grid mark in Properties where one was missed or taken wrongly. Ticking it
  for one that was misread also corrects its text, once enough others are right
- A component is best made from its label and its symbol together: select both, then
  Schematic > New Component. TROUGH SW. (P.F.) gives a Trough Switch on the playfield.
  Double-click a component in the list to rename it
- Names, parts and other names are searchable in the saved PDF, in any viewer
- Right-click a label for the things you can do with it
- Checking: N goes to the next unchecked label, the unsure and doubtful ones
  first; C marks it checked
- Save and Save As. Save refuses if the PDF changed since you opened it, and asks
  first if it holds notes or bookmarks from other programs, which are not kept
- Pages panel with thumbnails; panels can be moved, hidden and reset

Greyed-out menu items and tools are placeholders for features not built yet.

## Where things are

| File | Holds |
|---|---|
| `app.py` | Start-up, command line, files opened from Finder |
| `main_window.py` | Menus, toolbar, tabs, open and close |
| `pdf_view.py` | The page canvas: drawing, zoom, pan |
| `labels.py` | The labels in the PDF, and saving them |
| `catalog.py` | What components and units are |
| `components.py` | Every change to them, each one undo step |
| `component_panel.py` | The Components panel and New Component |
| `glossary_panel.py` | The Glossary panel |
| `printed_tables.py` | Reading the abbreviation and wire color tables |
| `find_symbols.py` | Finding what looks like a marked symbol (no Qt in it) |
| `symbol_search.py` | Find Similar: running that, and checking the finds |
| `grid.py` | The grid printed round the edge (no Qt in it) |
| `misreadings.py` | Spotting words that OCR got wrong (no Qt in it) |
| `replace.py` | Replace, and the list to approve changes in |
| `navigation.py` | Bookmarks, links, index and outlines for other viewers (no Qt) |
| `coil_tables.py` | Reading the coil location tables and checking them (no Qt in it) |
| `coil_panel.py` | The Coils panel |
| `suggest.py` | Working out what each symbol belongs to (no Qt in it) |
| `suggest_dialog.py` | Checking that |
| `review_dialog.py` | Checking what was read against the scan |
| `fields.py` | Form fields the panels share |
| `find.py` | The Find bar, and what counts as a match |
| `ocr.py` | Running schematic-ocr on a scan |
| `panels.py` | The panels around the canvas |

The canvas uses PDF points (1/72 inch), measured from the top left of each
page. Label, symbol and wire overlays should be children of a `PageItem`, so
they share its coordinates and follow zoom without extra work.
