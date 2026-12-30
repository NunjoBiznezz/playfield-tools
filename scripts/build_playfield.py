#!/usr/bin/env python3
"""
build_playfield.py - assemble the whole playfield from the piece SVGs
=====================================================================

Run it from the game folder (Lady Luck, Tropic Isle ...). Reads that folder's
"playfield.json" (see playfield_config.py) and "playfield placements.csv", and writes
       "<game> playfield.svg"   - the whole board at true scale (300 units/in).

The piece files stay the source of truth. Change a piece, then rerun this script:

    python3 scripts/build_playfield.py

No extra packages needed (plain Python 3).

placements.csv columns
----------------------
  file            piece SVG in the game folder (or its stencils/ folder)
  origin_x_in     X of the piece's top-left corner (its 0,0) on the board, inches
  origin_y_in     Y of that corner, inches (board coordinates: origin = lower-left
                  corner of the wood, Y up toward the arch)
  rotation_deg    rotation of the piece about that corner, degrees, clockwise as
                  seen from above (small: the source photos were slightly tilted)
  include         yes / no
  recolour        optional, "<from>:<to>" - paint that piece's <from> layer as colour <to>
                  (its fills take <to>'s hex from the game's palette.json). One piece file used
                  in two colours, e.g. Tropic Isle's white and yellow pop bumpers: "white:yellow"
  (other columns are notes and are ignored)

Output layers (bottom to top)
-----------------------------
  photo (underlay)        straightened photo, linked (images/playfield aligned 150ppi.png);
                          hidden (eye off) when playfield.json has "underlay_hidden": true
  wood (preview - no cut) the whole board in the wood colour, if playfield.json has "wood_preview",
                          plus the paths of its "wood_preview_file" (e.g. stained wood), as drawn
  grid (reference)        board outline, 3x3 grid, artwork centre line (art_centre_x_in)
  background <colour>     the background file's colours (rays, rings), below all pieces
  cream (preview - no cut) the base coat where the pieces leave it showing, from
                          "playfield cream preview.svg" (locked; for looking only); with
                          "area_preview": <palette colour>, also every bordered piece's
                          centre-line area filled with that colour
  yellow, green, teal, blue, red, black   one layer per paint colour; each piece is a
                          group named after its file
  inserts (preview - no cut)  insert / rollover plastics, from the cream preview file
  holes (registration)    every piece's holes/posts, one group per piece
  centerlines (reference) centre lines of the pieces that have them (hidden)
  controls (reference)    control points from "playfield controls.csv" (+ the hole list if
                          "<game> hole list.csv" is in the folder)

Pieces are copied in as plain paths with their coordinates moved/rotated into place
(no clones, no transforms), so the file opens cleanly in Inkscape and Silhouette.
Node counts are unchanged: lines stay lines, curves stay curves, arcs stay arcs.
"""
import csv, math, os, re, sys
import xml.etree.ElementTree as ET
import strokes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import playfield_config
FOLDER = os.getcwd()                       # the game folder you run it from
CFG = playfield_config.load(FOLDER)
PLACEMENTS = os.path.join(FOLDER, CFG["placements"])
OUT = os.path.join(FOLDER, CFG["master_svg"])
HOLE_LIST = os.path.join(FOLDER, CFG["hole_list"])
CONTROLS_CSV = os.path.join(FOLDER, CFG["controls"])
PIECE_DIRS = ["", "stencils"]   # where pieces are looked for, in order (main folder, then stencils/)

def find_piece(fn):
    """path of a piece named in placements.csv: main folder first, then stencils/"""
    for d in PIECE_DIRS:
        p = os.path.join(FOLDER, d, fn)
        if os.path.exists(p): return p
    return os.path.join(FOLDER, fn)
UNDERLAY = CFG["underlay"]

U = 300.0                     # units per inch
BOARD_W, BOARD_H = float(CFG["board_w_in"]), float(CFG["board_h_in"])
SVG = "http://www.w3.org/2000/svg"
INK = "http://www.inkscape.org/namespaces/inkscape"
SOD = "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd"
XL = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG); ET.register_namespace("inkscape", INK)
ET.register_namespace("sodipodi", SOD); ET.register_namespace("xlink", XL)

COLOUR_ORDER = list(CFG["colour_order"])

# fallback control points if the controls csv is missing: "fallback_controls" in playfield.json,
# as [["name", x_in, y_in], ...] (board inches)
CONTROLS = [tuple(c) for c in CFG.get("fallback_controls", [])]

# ---------------------------------------------------------------- path transform
TOK = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
NARGS = dict(M=2, L=2, H=1, V=1, C=6, S=4, Q=4, T=2, A=7, Z=0)

def fmt(v):
    """Number -> text with 2 decimals for the SVG (never '-0.00')."""
    s = "%.2f" % v
    return "0.00" if s == "-0.00" else s

def transform_d(d, ox, oy, deg):
    """Move/rotate a path: p' = R(deg) p + (ox, oy). Output absolute commands."""
    a = math.radians(deg); c, s = math.cos(a), math.sin(a)
    # Rotate point (x, y) by `deg` about the piece's 0,0, then move it to (ox, oy).
    def P(x, y): return (c * x - s * y + ox, s * x + c * y + oy)
    toks = TOK.findall(d); i = 0; out = []
    cx = cy = sx = sy = 0.0; cmd = None
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t; i += 1
            if cmd in "Zz":
                out.append("Z"); cx, cy = sx, sy; continue
        n = NARGS[cmd.upper()]
        v = [float(x) for x in toks[i:i + n]]; i += n
        rel = cmd.islower(); C = cmd.upper()
        if C == "M":
            x, y = (cx + v[0], cy + v[1]) if rel else (v[0], v[1])
            out.append("M%s,%s" % tuple(map(fmt, P(x, y)))); cx, cy = sx, sy = x, y
            cmd = "l" if rel else "L"; continue
        if C == "L" or C == "T":
            x, y = (cx + v[0], cy + v[1]) if rel else (v[0], v[1])
            out.append("%s%s,%s" % ((C,) + tuple(map(fmt, P(x, y))))); cx, cy = x, y
        elif C == "H":
            x = cx + v[0] if rel else v[0]
            out.append("L%s,%s" % tuple(map(fmt, P(x, cy)))); cx = x
        elif C == "V":
            y = cy + v[0] if rel else v[0]
            out.append("L%s,%s" % tuple(map(fmt, P(cx, y)))); cy = y
        elif C in "CSQ":
            pts = [(v[k] + (cx if rel else 0), v[k + 1] + (cy if rel else 0)) for k in range(0, n, 2)]
            out.append(C + " ".join("%s,%s" % tuple(map(fmt, P(*p))) for p in pts)); cx, cy = pts[-1]
        elif C == "A":
            rx, ry, rot, laf, sf, x, y = v
            if rel: x, y = cx + x, cy + y
            X, Y = P(x, y)
            out.append("A%s,%s %s %d,%d %s,%s" % (fmt(rx), fmt(ry), fmt(rot + deg), int(laf), int(sf), fmt(X), fmt(Y)))
            cx, cy = x, y
    return "".join(out)

# ---------------------------------------------------------------- piece reading
# An element's Inkscape layer name, or its id if it has none.
def label(e): return e.get("{%s}label" % INK) or e.get("id") or ""
# True if the element is an Inkscape layer (a <g> with groupmode="layer").
def is_layer(e): return e.tag == "{%s}g" % SVG and e.get("{%s}groupmode" % INK) == "layer"

def layer_kind(lab):
    """Which master-file layer a piece's layer belongs in, from its name: 'holes',
    'centerlines', 'cream', 'inserts', a paint colour from colour_order, or None
    (reference/photo layers etc. are not copied)."""
    l = lab.lower()
    if "hole" in l: return "holes"
    if "centerline" in l or "centre" in l: return "centerlines"
    # a paint colour listed in colour_order wins (Tropic Isle paints cream; Lady Luck's cream is
    # the base coat and is not in its colour_order, so it still goes to the preview layer)
    for c in COLOUR_ORDER:
        if l.startswith(c): return c
    if l.startswith("cream"): return "cream"
    if l.startswith("inserts"): return "inserts"
    return None

def copy_moved(e, ox, oy, deg, prefix):
    """Deep-copy an element, transforming every path; ids get a prefix."""
    n = ET.Element(e.tag, dict(e.attrib))
    if n.get("id"): n.set("id", prefix + n.get("id"))
    if n.tag == "{%s}path" % SVG:
        n.set("d", transform_d(n.get("d"), ox, oy, deg))
    for k in e: n.append(copy_moved(k, ox, oy, deg, prefix))
    return n

def read_piece(path):
    """Read a piece SVG -> {layer kind: [its layer elements]} (see layer_kind)."""
    root = strokes.parse(path).getroot()
    layers = {}
    for lay in [e for e in root.iter() if is_layer(e)]:
        k = layer_kind(label(lay))
        if k: layers.setdefault(k, []).append(lay)
    return layers

def palette_hex(colour):
    """Hex of a colour from the game's palette.json ({"colors": {name: {"hex": ...}}}), or None."""
    p = os.path.join(FOLDER, "palette.json")
    if not os.path.exists(p): return None
    import json
    return (json.load(open(p, encoding="utf-8")).get("colors", {}).get(colour) or {}).get("hex")

def recoloured(lay, old, new):
    """Copy of a layer with fills of colour `old` changed to colour `new` (palette.json hex)."""
    a, b = palette_hex(old), palette_hex(new)
    c = copy_moved(lay, 0, 0, 0, "")
    if a and b:
        for e in c.iter():
            for k in ("fill", "style"):
                v = e.get(k)
                if v and a.lower() in v.lower():
                    e.set(k, re.sub(re.escape(a), b, v, flags=re.I))
    return c

# ---------------------------------------------------------------- build
def layer(parent, lid, lab, **kw):
    """Add a new Inkscape layer (id `lid`, name `lab`) to `parent`; extra keyword args become
    attributes."""
    g = ET.SubElement(parent, "{%s}g" % SVG, {"id": lid, "{%s}groupmode" % INK: "layer", "{%s}label" % INK: lab})
    for k, v in kw.items(): g.set(k, v)
    return g

def path(parent, d, style, **kw):
    """Add a <path> with path data `d` and CSS `style` to `parent`; extra keyword args become
    attributes."""
    p = ET.SubElement(parent, "{%s}path" % SVG, {"d": d, "style": style}); [p.set(k, v) for k, v in kw.items()]; return p

# Make text safe for an SVG id: runs of anything but letters/digits become '-'.
def slug(s): return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")

def main():
    """Build the master playfield SVG: board outline and grid, then every piece from
    placements.csv moved into place layer by layer, then control points and the hole list."""
    W, H = BOARD_W * U, BOARD_H * U
    svg = ET.Element("{%s}svg" % SVG, {"width": "%.4fin" % BOARD_W, "height": "%.4fin" % BOARD_H,
                                       "viewBox": "0 0 %s %s" % (fmt(W), fmt(H)), "version": "1.1"})
    ET.SubElement(svg, "{%s}title" % SVG).text = "%s playfield (assembled - do not cut)" % CFG["name"]

    under = layer(svg, "photo", "photo (underlay)", style=("display:none;" if CFG.get("underlay_hidden") else "") + "opacity:0.6")
    under.set("{%s}insensitive" % SOD, "true")
    if os.path.exists(os.path.join(FOLDER, UNDERLAY)):
        ET.SubElement(under, "{%s}image" % SVG, {"x": "0", "y": "0", "width": fmt(W), "height": fmt(H),
                      "preserveAspectRatio": "none", "{%s}href" % XL: UNDERLAY})

    if CFG.get("wood_preview"):
        wood = layer(svg, "wood", "wood (preview - no cut)")
        wood.set("{%s}insensitive" % SOD, "true")
        path(wood, "M0,0H%sV%sH0Z" % (fmt(W), fmt(H)), "fill:%s;stroke:none" % CFG["wood_preview"], id="wood-board")
        wf = CFG.get("wood_preview_file")
        if wf and os.path.exists(os.path.join(FOLDER, wf)):
            for k in ET.parse(os.path.join(FOLDER, wf)).getroot().iter("{%s}path" % SVG):
                wood.append(copy_moved(k, 0, 0, 0, "wood-"))
    area_fill = palette_hex(CFG["area_preview"]) if CFG.get("area_preview") else None

    grid = layer(svg, "grid", "grid (reference)")
    grid.set("{%s}insensitive" % SOD, "true")
    gs = "fill:none;stroke:#7a7a7a;stroke-width:3"
    path(grid, "M0,0H%sV%sH0Z" % (fmt(W), fmt(H)), "fill:none;stroke:#000000;stroke-width:4", id="board-outline")
    for x in (round(BOARD_W / 3, 3), round(BOARD_W * 2 / 3, 3)):
        path(grid, "M%s,0V%s" % (fmt(x * U), fmt(H)), gs + ";stroke-dasharray:30,20")
    for y in (BOARD_H / 3, BOARD_H * 2 / 3):
        path(grid, "M0,%sH%s" % (fmt((BOARD_H - y) * U), fmt(W)), gs + ";stroke-dasharray:30,20")
    path(grid, "M%s,0V%s" % (fmt(float(CFG["art_centre_x_in"]) * U), fmt(H)), "fill:none;stroke:#3060c0;stroke-width:2;stroke-dasharray:8,12", id="art-centre-line")

    bg_layers = {c: layer(svg, "bg-" + c, "background " + c) for c in COLOUR_ORDER}
    cream = layer(svg, "cream", "cream (preview - no cut)")
    cream.set("{%s}insensitive" % SOD, "true")
    colour_layers = {c: layer(svg, c, c) for c in COLOUR_ORDER}
    inserts = layer(svg, "inserts", "inserts (preview - no cut)")
    inserts.set("{%s}insensitive" % SOD, "true")
    holes = layer(svg, "holes", "holes (registration)")
    cl = layer(svg, "centerlines", "centerlines (reference)", style="display:none")

    rows = list(csv.DictReader(open(PLACEMENTS, newline="")))
    placed = 0
    for r in rows:
        if r.get("include", "yes").strip().lower() not in ("yes", "y", "1", "true"): continue
        fn = r["file"].strip(); src = find_piece(fn)
        if not os.path.exists(src): print("  missing:", fn); continue
        ox = float(r["origin_x_in"]) * U
        oy = (BOARD_H - float(r["origin_y_in"])) * U
        deg = float(r["rotation_deg"])
        name = fn[:-4] if fn.lower().endswith(".svg") else fn
        pre = slug(name) + "_"
        rec = (r.get("recolour") or "").strip()
        rec_from, rec_to = (rec.split(":", 1) + [""])[:2] if rec else ("", "")
        for kind, lays in read_piece(src).items():
            if rec and kind == rec_from:
                kind = rec_to
                lays = [recoloured(lay, rec_from, rec_to) for lay in lays]
            dest = holes if kind == "holes" else cl if kind == "centerlines" else \
                (bg_layers if "background" in name.lower() else colour_layers)[kind] if kind in COLOUR_ORDER else \
                cream if kind == "cream" else inserts
            g = ET.SubElement(dest, "{%s}g" % SVG, {"id": pre + kind, "{%s}label" % INK: name})
            for lay in lays:
                for k in lay: g.append(copy_moved(k, ox, oy, deg, pre))
            if kind == "centerlines" and area_fill:
                # the area base coat (no layer of its own): fill the centre-line shapes
                a = ET.SubElement(cream, "{%s}g" % SVG, {"id": pre + "area", "{%s}label" % INK: name + " (area)"})
                for k in g.iter("{%s}path" % SVG):
                    path(a, k.get("d"), "fill:%s;fill-rule:evenodd;stroke:none" % area_fill)
        placed += 1
        print("  placed: %s" % name)

    ctl = layer(svg, "controls", "controls (reference)")
    def cross(g, x, y, name, colour, size=0.12):
        """Draw a small + at board position (x, y) inches (Y measured up from the bottom of the
        wood)."""
        X, Y = x * U, (BOARD_H - y) * U; s = size * U
        path(g, "M%s,%sH%sM%s,%sV%s" % (fmt(X - s), fmt(Y), fmt(X + s), fmt(X), fmt(Y - s), fmt(Y + s)),
             "fill:none;stroke:%s;stroke-width:2" % colour, **{"{%s}label" % INK: name})
    tape = ET.SubElement(ctl, "{%s}g" % SVG, {"id": "tape-controls", "{%s}label" % INK: "tape controls"})
    controls = CONTROLS
    if os.path.exists(CONTROLS_CSV):
        controls = [(r["name"], float(r["x_in"]), float(r["y_in"])) for r in csv.DictReader(open(CONTROLS_CSV, newline=""))
                    if r.get("x_in") and r.get("y_in")]
    for n, x, y in controls: cross(tape, x, y, n, "#00b000", 0.15)
    if os.path.exists(HOLE_LIST):
        hl = ET.SubElement(ctl, "{%s}g" % SVG, {"id": "hole-list", "{%s}label" % INK: "hole list"})
        k = 0
        for r in csv.DictReader(open(HOLE_LIST, newline="")):
            low = {kk.lower().strip(): vv for kk, vv in r.items()}
            hid = low.get("id") or low.get("hole id") or low.get("hole") or ""
            xs = low.get("x") or low.get("x_in") or low.get("x (in)")
            ys = low.get("y") or low.get("y_in") or low.get("y (in)")
            try: cross(hl, float(xs), float(ys), hid, "#d000d0", 0.06); k += 1
            except (TypeError, ValueError): pass
        print("  hole list: %d points" % k)

    # drop colour layers no piece used, then save (removing them after saving left them in the file)
    for g in list(bg_layers.values()) + list(colour_layers.values()) + [cream, inserts]:
        if len(g) == 0: svg.remove(g)
    ET.ElementTree(svg).write(OUT, encoding="utf-8", xml_declaration=True)
    print("wrote %s (%d pieces)" % (os.path.basename(OUT), placed))

if __name__ == "__main__":
    main()
