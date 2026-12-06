---
name: playfield-stencil-svg
description: Use when creating or editing SVG stencils, masks, decals or registration layers for any of Doug's pinball playfield restorations, including Lady Luck and Tropic Isle (Silhouette Cameo / Inkscape, playfield-tools scripts).
---

# Playfield stencil SVGs

Doug cuts these on a Silhouette Cameo 5α (clear stencil film, Oramask 813) and edits them in Inkscape and Silhouette Studio. Files must be simple and easy to edit by hand. These rules apply to every game (Lady Luck, Tropic Isle and any later one); game-specific facts (palette, fonts, line widths, base colour, art quirks) live in that game's folder.

**Simplify every image you create or edit, every time, without being asked.** Fewest nodes that hold the shape: geometric parts built from exact lines, arcs and 4-node circles; lettering from the font's own outline (never booleaned, traced or polygon-offset); traced art refitted. If a file's outlines came out of boolean operations, rebuild them from the underlying shapes (the stroked centre lines, or a centerline layer, are the best source) before saving.

## Where things are
- Shared scripts and fonts: the playfield-tools repo (this repo). Each game is its own git repo cloned beside it (sibling folders, wherever Doug keeps them). A game folder links `scripts -> ../playfield-tools/scripts` and has its own `playfield.json`, `stencils/`, `images/`, `game_scripts/`.
- Never hard-code directory names (absolute paths, home folders, the parent folder's name) in skills, docs or scripts: these are git repos and can live anywhere. Refer to files relative to the game folder or to playfield-tools, and have scripts find paths from their own location.
- Read the game's project notes (e.g. `<Game> project notes.md`, in the folder and the claude.ai project) and its `playfield.json` first: pieces, fonts, palette, line widths, base colour, lessons.
- Before changing a file, check if Doug edited it since the last save (newer modification date) and build on his version.
- After saving, confirm the saved copy matches. Update the game's project notes in the folder and the project.

## File rules
- True scale: 300 units = 1 inch.
- File names start with the 3x3 grid code (UL UC UR / CL CC CR / LL LC LR); reusable assets have none.
- One layer per paint colour. No layer for the base coat colour (it's the base, so those areas are left open). Wood left open.
- Colours run slightly under black line art (trap ~0.013in).
- Rebuild geometric parts from measured shapes and real fonts; trace only freehand art.
- Cards and similar framed elements: rounded rectangle, same outline width all round.
- Write plain paths, not SVG clones/<use> (Silhouette imports them unreliably).
- Before measuring, check each photo for tilt or squashing (`scripts/stencil_rectify.py`).

## Geometry rules (Doug's decisions - apply without being asked)
- Every circle is a true 4-node circle (4 cubic curves): holes, inserts, alignment windows, pop bumper rings. Never polygons.
- Every rounded corner is ONE arc (1-2 cubic curves). Straight edges are single lines. Long curved sides are one arc.
- Line art: colours enclosed by thick black lines of constant width, curving smoothly and consistently. First work out which shapes the art is made of (e.g. two overlapping stars, nested parallel bands) and rebuild those; don't trace pixel edges.
- Sharp tips stay sharp.
- Lettering: regenerate from the font (fit each glyph to the measured letter box); thin with a node-preserving offset of the control polygon, never a polygon buffer.

## Registration layer "holes (registration)"
- Each mark is its own path, no fill, thin coloured stroke.
- A post (circle with centre screw hole) is a group "post N": 11/32in outline + screw circle. Photo holes can look bigger because of dowel repairs - ignore that.
- Other holes: "hole N", exact measured size.

## Masks for already-painted areas
- Cover the painted area, enlarged 0.03in into the surrounding keyline (keylines are painted last).
- Clear film can't be printed: cut alignment windows 0.02in smaller than real through-holes inside the area.

## Stencil workflow (cut files come from scripts)
- Paint order for an area with a keyline: base -> area colour through the AREA STENCIL -> cover with the AREA MASK -> surrounding colour -> BORDER STENCIL last.
- Lines of one width (keylines, rings, outlines) are drawn as STROKES on their centre line in the paint layer of their colour (stroke-width = line width, fill none, miter joins, limit 10), not as filled bands. Label a stroke `keyline ...` when it borders an area (makes area/border stencils); any other label is a plain line in its colour's stencil. Colours still run 0.013in under the line's edge. Only lettering outlines and traced figure lines (uneven width) stay filled shapes. Older pieces may still have a `centerline` layer (data-width, no cut) plus filled bands; both work. Doug runs `bash scripts/stencils.sh` himself in the game folder; don't hand-make cut files, keep the scripts working (see `scripts/README-stencils.md`). Nothing hard-coded: per-game settings go in `playfield.json`, game-only steps in `game_scripts/`.

## Check before saving every SVG
1. Count nodes per layer and per subpath; they must be small and sensible (circle 4, rounded rectangle ~8, a letter about the font's own count). If any outline has more nodes than its shapes need, simplify before saving.
2. No circle or corner made of many short segments; no stray mid-edge nodes on straight lines.
3. Size in inches correct.
4. For new artwork or when Doug asks: render and look at it, and compare with the previous version (overlay diff). For small changes just report node counts; Doug checks in Inkscape.
