# Stencil scripts (Lady Luck)

## One command: make_all_stencils.py (run with stencils.sh)
```
cd <game folder>            # e.g. Williams-Lady-Luck
bash scripts/stencils.sh                               # every source SVG in stencils/
bash scripts/stencils.sh "stencils/UL pop bumper.svg"  # just this one
bash scripts/stencils.sh --dry-run                     # list what would be made, make nothing
```
It looks at the layers of each source SVG and calls the right generator. Each kind of
stencil keeps its own script (below); make_all_stencils.py only decides and calls them:

| The SVG has | Generator | Makes |
|---|---|---|
| a `centerline` layer | make_stencils.py | area stencil, area mask, border stencil (named by its colour: `border (blue) stencil`) |
| paint layers (red, blue, black ...) | make_layer_stencils.py | one stencil per paint layer (black last); `1 area mask` if there is an `area` layer; trim lines from a `trim` layer |
| both | both | the bordered set **and** a numbered stencil for each colour (see below) |
| an `area` layer + paint layers, **and** named under `cream_stencils` in playfield.json | make_cream_stencils.py | `cream base stencil` and `cream touch-up stencil` (same marks as the colour sheets) |
| (whole folder only) | make_green_rings.py | LC green rings sheets, from Lady Luck playfield.svg |

**Pieces with a centerline and colours** (e.g. UC pop bumper with 100 rollover, UL queen lane, the
saucer jokers, card fan): the colour stencils are run with `--except-keyline`. Any filled piece of a
paint layer that lies inside the keyline band (centre line +/- half its width) is left out, with the
subpaths that outline it, because the border stencil paints it; a layer that is only keyline (the
blue on the lamp strips and slingshots) gets no colour stencil. Colour areas whose edges run under a
keyline are kept whole. Subpaths are kept or dropped whole, never booleaned, so the nodes stay as
drawn. Where black outlines are joined to other black shapes (e.g. card outlines and their shadows
in the card fan) they stay in the black stencil too - same colour, so painting them twice is harmless.
**Border and contents on one stencil.** When the keyline is drawn in a colour that also paints
other things (a black border round black lettering: ace, advance card hex and rollovers, saucer
jokers, card fan, UC pop bumper, queen lane), there is no separate border file. That colour's
stencil (`<name> - N black stencil.svg`) has two cut layers:
- `border` - the keyline band, exactly the cut the border stencil had (centre line +/- half the
  line + overlap, with its hole windows)
- `contents` - the rest of that colour (lettering, suits, lines)
plus the usual `cut` layer (mark windows, trim lines) and the pen layer. Cut both layers to paint
border and lettering together, or pick one by layer in Silhouette Studio. Nothing is listed: the
scripts find the keyline's colour layer and check that it still has paint once the keyline is
left out (`merged_border_layers` in make_layer_stencils.py). A colour that is only keyline (the
blue slingshot and lamp-strip borders) keeps its own `border (<colour>) stencil` file.

Suggested order: area stencil (base colour), colour stencils 1, 2, 3 ..., border stencil (or the
colour stencil with the `border` layer) last.

Layers that are never stencils: anything labelled reference / no cut, holes, centerline,
photo, grid, pen; `area` only makes the mask; `trim` only adds cut lines.
Not sources (skipped, list at the top of make_all_stencils.py): the old `* suits.svg` copies,
`insert masks letter.svg` and `UL slingshot white mask.svg` (already cut sheets), and the green
rings pieces file (made by make_green_rings.py). A file with neither a centerline nor paint
layers is reported as skipped.

Before a piece is made, its old sheets in `_generated` (`<name> - *.svg`) are removed, so
nothing stale is left from an earlier numbering (`--keep-old` keeps them).
Generator options can go on the same line; each generator only gets the ones it knows
(`--overlap` -> make_stencils.py, `--mark-offset` -> make_layer_stencils.py, `--mask-grow` -> both).
At the end it prints what was made, what was skipped and why, and anything that failed.
`layer_stencils.sh` still works (same as stencils.sh). The individual scripts can still be run
on their own, e.g. `python3 scripts/make_stencils.py "stencils/UL slingshot.svg"`.

### Covers (area masks) with alignment windows
A piece with a hidden `area (reference - no cut)` layer gets `<name> - 1 area mask.svg`: the
cover you stick on the element while you spray the background. If the piece has a
`holes (registration)` layer, every hole inside the cover (posts never, holes at least 0.15in
across) is cut out of it as a window 0.02in smaller all round, same shape (the pop bumpers get
their saturn centre hole and the two big round holes): centre each window over its hole.
The mask sheet carries no trim lines. Options: `--window-margin 0.02`, `--min-window 0.15`,
`--windows none`. The UL/UR/CC pop bumper covers end on the middle of the outer black line.

### Cream stencils (make_cream_stencils.py)
Cream is the base coat, so the art has no cream layer. For the pieces listed under
`"cream_stencils"` in playfield.json (file patterns) the master also writes two unnumbered sheets:

| Sheet | Use |
|---|---|
| `<name> - cream base stencil.svg` | Cream coat for the whole piece **before** its colours and black (they cover it). One opening = the area outline, less anything marked as never painted. |
| `<name> - cream touch-up stencil.svg` | Fixing cream **after** the colours and black are on: openings = the area minus every paint layer, ending at the black's edge. Cream narrower than 0.02in is left closed (brush it). Loose bits of film (letters, dots) stay on transfer tape; usually cut just the part you need. |

Never painted: a layer labelled `no paint (reference - no cut)` (or `wood ...`) in the source -
e.g. the lane inside the CARD VALUE oval and the card's 3/4in insert - and the holes in the
`holes (registration)` layer (not posts). A paint layer with "cream" in its name counts as cream.
Only list a piece once any bare wood inside its area is marked (the pop bumpers' wood rings are
not yet, so they are not listed). Options: `--trap 0.013` runs the touch-up openings under the
black (if the black will be repainted), `--min 0.02` narrowest opening.
Run on its own: `python3 scripts/make_cream_stencils.py "stencils/LC lady luck girl.svg"`.

## make_stencils.py
Makes the three cut files for a painted area with a keyline (border) around it.
They are written to a `_generated` folder in the directory you run the script from
(run it from the project root, so they land in `_generated/` beside `scripts/`),
which is in `.gitignore`: they are outputs, not assets - remake them from the source SVG
rather than editing them.

| Output | Use |
|---|---|
| `<name> - area stencil.svg` | Paint the area colour (e.g. cream). Keep the piece that drops out: it is the area mask. |
| `<name> - area mask.svg` | A separate copy of the mask, if you need to recut it. |
| `<name> - border (<colour>) stencil.svg` | Paint the keyline (border) colour last. `<colour>` is the paint layer the keyline is drawn in (see "Border colour in the file name"). |

The source SVG needs a layer with id `centerline` (one closed path along the middle
of the keyline, `data-width="0.06in"` = line width) and, optionally, a `holes` layer
with the registration marks (`postN` groups and `holeN` paths).

### Lines drawn as strokes (strokes.py)
Any line of one width - a keyline round an area, a ring, an outline - is best drawn the normal
way: ONE path along the middle of the line, in the paint layer of its colour, with
- stroke = the paint colour, `stroke-width` = the line width in units (0.03in = 9),
- fill none, `stroke-linejoin:miter;stroke-miterlimit:10` (round or bevel joins also work;
  an open line gets flat ends, or set `stroke-linecap`).
Move the line in Inkscape and the cut follows; there are no edges to keep parallel by hand.

Two kinds, told apart by the path's label (Objects panel), or its id if it has no label:
- **keyline** - label starting `keyline` (e.g. `keyline frame (0.030in)`): a border round an
  area. The piece becomes a bordered piece (area stencil, area mask, border stencil or a
  `border` layer on its colour stencil - see make_stencils.py), exactly as a centerline layer did.
- **line** - any other label (e.g. `ring 1`, `saucer ring`, `panel outline`): just paint in its
  colour. It is cut in that colour's stencil like any filled shape (no area/border stencils).

Every script opens its source with `strokes.parse()`. In memory only (the file is never
changed) each stroke becomes the filled band (centre line +/- half the stroke width, less any
`noborder` regions) in its paint layer, and a keyline's path is also added to the centerline
layer (made if there is none) with `data-width` = the stroke width. Everything after that is as
described here, so the cut files are the same either way. Filled bands with a centerline layer
still work, and a piece can mix both. A stroke must have no transform. Strokes in the holes,
centerline, trim, pen and reference layers are not paint. `noborder` paths stay in the
centerline layer. A single straight line (a 2-point path, e.g. a divider) works both as a stroke
and as an open path in the centerline layer, with its own `data-width`.

Converted (2026-12-05, cut files checked against the old ones: identical, or within 0.0025in -
the drawing tolerance of the cut outlines):
- Lady Luck keylines: the four slingshots, UL/UR/CL/CR lamp strips, CC advance card hex,
  CC ace 1 card point, CL/CR advance card rollovers, LC green ring keylines (inner, outer left,
  outer right). Lines: UL/UR/CC pop bumper rings (UR's outer ring stays filled - it is broken by
  the banner notch), the king and queen lane slot outlines.
- Tropic Isle keylines: CL C / CR D 10 points, CL On purple, LL/LR sling, LC Gottlieb logo (frame,
  dividers, fold, tab). Lines: UL A / UR B panel outline and saucer ring, pop bumper rings,
  UC outlanes (fan outline, slot rings, lamp rings), UC yellow arch borders, CC 50 points rings.
- Left filled: lines that run behind another piece or stop partway, so the art does not paint the
  whole line (card fan, UC pop bumper with 100 rollover, queen lane outline, saucer jokers); lines
  of uneven width (hand-lettering outlines, the figures' outlines); CR On green (its black line sits
  off its centre line); fan card and lane card (centre line only, no paint layer).

### Run it (Terminal, on either Mac)
```
cd <game folder>            # e.g. Williams-Lady-Luck
bash scripts/stencils.sh "stencils/UL slingshot.svg"
```
(stencils.sh runs make_all_stencils.py, which sends a centerline file here.) The first run sets up the shared Python environment in `~/.venvs/playfield-tools` (scripts/setup.sh)
(needs internet once, takes a minute). After that it runs offline. Each Mac gets its
own copy, so it doesn't matter that the project folder syncs between them.
(The project's `.venv` folder was made on the Mac mini and points at that Mac's paths,
so it isn't used for this.)

Output: `_generated/UL slingshot - border (blue) stencil.svg` etc. (`--outdir` to put them elsewhere).


Options go after the file name, e.g. `bash scripts/stencils.sh "UL slingshot.svg" --overlap 0.01`

### Useful options (inches)
- `--overlap 0.01`     border stencil goes 0.01in past each side of the line (default 0.005)
- `--area-grow 0.01`   area stencil reaches 0.01in past the centre line (default 0)
- `--mask-grow -0.005` make the mask a hair smaller
- `--width 0.052`      override the keyline width
- `--windows none`     no alignment windows; or `--windows hole1,hole3`
- `--only border`      make just one file (area | mask | border)

Each run prints the node count of every file so you can see it stayed simple.
### Keyline that stops under something (noborder)
If the keyline must stop where another piece sits on top (e.g. the saucer ring on the CL/CR
lamp strips), add a closed path to the centerline layer with an id starting `noborder`
(e.g. `noborder-saucer`, a 4-node circle). It is not an area: the border stencil band is
simply left out inside it. The area outlines are closed with an arc just inside it, so their
band disappears completely.

In Silhouette: cut the "cut" layer only; the "holes (reference - no cut)" layer is for lining up.

In the output files every registration mark is its own group ("post N" = outline + screw, "hole N" = the hole outline),
so each one can be selected and shown/hidden on its own in Silhouette Studio. The source SVG is never changed.

### Open centre lines
A centre line does not have to be closed. An open path (e.g. UL queen lane's `path4`, the lower half
of the QUEEN card's border, which starts and ends on the card's sides) is a line only: it gets a band
along it with square-cut ends and is never joined up end to end, and it adds nothing to the area.
A path is closed when it ends with `z` or comes back to its start (within 0.5 units).

### Lines that pass behind another piece
Centre lines may be drawn in full where they run on under something in front (the UC pop bumper's
back star under the front star). The script works out from the art which parts are hidden: for each
centre line and each OTHER closed centre line, it measures the line's own paint colour inside that
outline and outside it. Painted outside (60% or more) but hardly inside (under 25%) = the line goes
behind that piece, so its band stops at the piece's painted edge (`hidden_parts` in make_stencils.py,
used by the border cut and by the colour stencils' keyline test). Nothing to mark in the file.
`noborder` paths still work for anything the art can't show (e.g. a hole cut through the art).

### Several keylines in one piece (per-line widths)
Every closed path in the centerline layer gets its own border band, so nested keylines
(a card outline inside an arrow, a ring inside a banner) all appear in the border stencil.
A path can have its own `data-width="0.03in"`; otherwise it uses the layer's data-width.
`--width` on the command line overrides all of them.

### Border colour in the file name
The border file is named after the paint layer its keyline is drawn in: `UL slingshot - border (blue)
stencil.svg`, `CL saucer joker - border (black) stencil.svg`. Nothing is typed in or listed anywhere -
the script matches each centre line against the file's paint layers and takes the layer's own name
(and its fill colour for the preview). A layer draws the keyline when it is a *line* there: its paint
lies in the band and stops at the band's edges. A colour area that runs under the line, or a piece in
front that covers part of it, carries on past the edges, so it is not taken for the keyline.
- Keylines in two colours in one piece: one border file per colour (`border (blue)`, `border (black)`).
- A centre line with no paint drawn on it (a file with only a centerline layer, e.g. fan card,
  lane card): plain `border stencil`.
Each run prints which layer it found (`keyline drawn in layer "blue"`).

### Sharp tips
Border bands are offset with mitre joins, so a sharp tip (banner swallowtail, arrow wing)
stays sharp and covers the painted point. Rounded corners come out the same as before.

### Banner behind a card / line ending at a ring (saucer jokers)
`noborder` paths are used for: the card face (the banner line runs behind the card), the
saucer face inside the ring, and two small caps where the banner line meets the ring with a
square end (so no round bump sticks out past the ring).

## make_layer_stencils.py - flat-colour artwork (the girls)
For art drawn with one layer per paint colour (e.g. `stencils/CL dancing girl.svg`: green, blue,
red, black + the hidden "area (reference - no cut)" outline). No centerline layer needed.

```
cd <game folder>            # e.g. Williams-Lady-Luck
bash scripts/stencils.sh "stencils/CL dancing girl.svg"
```
(stencils.sh sends a file with paint layers and no centerline here)

Writes to `_generated/`, numbered in paint order:

| File | Use |
|---|---|
| `<name> - 1 area mask.svg` | Cut out the figure outline; the piece that drops out is the mask. Stick it on the figure (over the cream base), paint the background, peel it off. Shrunk 0.005in so the background tucks under the black outline. |
| `<name> - 2 green stencil.svg` ... | One per colour layer, in the file's layer order. Openings copied exactly from the source (same nodes). |
| `<name> - N black stencil.svg` | Black is always last. |

Every file has the same 3 registration marks outside the art (top-left, top-right, bottom-left -
not symmetric, so a sheet can't go on flipped):
- layer **cut**: the openings + a small round window (1/16in) at each mark
- layer **pen (Tool 2) - registration**: a cross at each mark, for the pen in Tool 2
- layer **outline (reference - no cut)**: the figure outline, just for orientation

Lining up: put a small piece of masking tape under each mark, lay the first sheet (area mask) in
place, dot each tape through its window with a fine pencil. Every later sheet goes on with its
windows over the dots. The script reports "loose film islands" (e.g. the face inside the black
stencil): those pieces of film are inside an opening, so lift the stencil with transfer tape to
keep them in place.

Options (inches): `--mask-grow -0.005`, `--mark-offset 0.20`, `--mark-size 0.25`,
`--window 0.0625` (0 = no window), `--outdir DIR`. The source SVG is never changed.

## Trim lines (layer "trim (cut only)" in the source)
Cut-only lines for trimming the film where a piece meets a neighbour. Draw them in the source SVG in a layer whose label starts with "trim", one path per line. A trim line can be straight, a polyline (e.g. the two edges of the ADVANCE CARD banner notch on the UL/UR pop bumpers) or curved (e.g. the arc of the CC pop bumper circle on UL/UR); lines, curves and arcs, absolute or relative coordinates, as Inkscape writes them. make_layer_stencils.py cuts each path exactly as drawn, runs its two open ends on to the sheet edges in the same shape (a straight end carries on straight; a curved end carries on round the circle it lies on, so the CC bumper arc becomes one smooth circle edge to edge), adds it to the "cut" layer of every sheet as `trim-line-N` (blue stroke, never painted), and reports whether it crosses any artwork (running along an art edge is fine). The 3 registration marks stay on the artwork side of every trim line: the corners are used when they are clear, otherwise the marks move along the sheet edges (as far apart as possible, triangle kept lopsided so a sheet can't go on flipped) and the script prints where they went. build_playfield.py ignores the trim layer. make_stencils.py (bordered pieces) also reads the trim layer: each path is copied exactly as drawn (no run-out to the sheet edge) into the "cut" layer of the area stencil and the border stencil(s) as `trim-line-N`; the area mask gets none. Used for the film outline of a piece split to fit the 12in roll (LC green ring keylines inner / outer left / outer right). If you move a trim line in Inkscape, keep it free of transforms (no transform on the layer or path).

## make_black_decal.py (run with decals.sh) - black-only waterslide decals
```
cd <game folder>            # e.g. Williams-Lady-Luck
bash scripts/decals.sh                                # every piece in stencils/ with a black layer
bash scripts/decals.sh "stencils/UL queen lane.svg"   # just one; --margin 0.08 for a wider film edge
```
For printing the black line art and lettering on clear laser decal film (Koala Laser Clear,
Brother HL-4150CDN), to go on top of colours painted through the stencils. Writes
`_generated/<name> - black decal.svg` with two layers:
- `black (print)`: the piece's black layer only, recoloured **pure #000000** (the art uses
  #12160d, which the laser builds from all four toners, giving halftone dots and a brown edge).
- `decal cut`: one rounded rectangle round the black art, margin and corner radius 1/16in
  (`--margin`), 8 nodes. In Silhouette Studio: cut line = cut, no line colour; black art = no cut.
Colour, holes, centerline and reference layers are left out. Standard library only, except for a
piece with keylines drawn as strokes (needs the shared environment, which decals.sh uses when it is there).
Skips files whose black layer has transforms or non-path shapes (none do at present).
