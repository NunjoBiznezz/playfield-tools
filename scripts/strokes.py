"""
strokes.py - read a source SVG whose keylines are drawn as plain stroked lines

The art in stencils/ can draw a keyline (border) the normal way: ONE path along the
middle of the line, with a stroke colour and stroke-width (the painted line width), no
fill. Every stencil script opens its source with strokes.parse() instead of ET.parse().
In memory only (the source file is never changed) each such stroke becomes what the
generators have always used:

  - in its paint layer: the filled band = centre line +/- half the stroke width
    (joins as stroke-linejoin says: miter (default, with stroke-miterlimit), round
    or bevel; an open line gets flat (butt) ends), minus any noborder regions
  - in the centerline layer (made if there is none): the stroke's own path, with
    data-width = its stroke width in inches

Two kinds of stroke (by the path's label, or its id if it has no label):
  - KEYLINE: label/id starting "keyline" (e.g. "keyline", "keyline outer"). A border round
    an area: it gets both of the above, so the piece is a bordered piece (area stencil,
    area mask, border stencil - make_stencils.py).
  - LINE: any other stroke. Just paint in its colour: only the filled band is made (no
    centre line), so it is cut in that colour's stencil like any filled shape
    (make_layer_stencils.py). Use this for rings, outlines and other lines of one width.

So a piece can be drawn with strokes, with filled bands plus a centerline layer, or a
mix of both; the scripts see the same thing either way.

Not keylines (left alone): strokes in the holes, centerline, trim, pen and reference
(no cut) layers, paths with a fill as well as a stroke, and strokes of width 0.

shapely (and make_stencils) are only loaded when a file has keyline strokes, so a file
without any still opens with plain python3 (decals.sh, build_playfield.py).
"""
import re
import xml.etree.ElementTree as ET

U = 300.0
SVG_NS = 'http://www.w3.org/2000/svg'
INK = 'http://www.inkscape.org/namespaces/inkscape'
SKIP = ('reference', 'no cut', 'holes', 'centerline', 'trim', 'pen', 'photo', 'grid')
for _p, _u in (('', SVG_NS), ('inkscape', INK)):
    ET.register_namespace(_p, _u)

def _prop(e, name):
    """A presentation property from style="" first, then the attribute."""
    m = re.search(r'(?:^|;)\s*' + re.escape(name) + r'\s*:\s*([^;]+)', e.get('style', '') or '')
    return (m.group(1) if m else e.get(name, '')).strip()

def _set_style(e, **props):
    """Rewrite e's style with props (None removes one); fill/stroke attributes moved into it."""
    st = {}
    for part in (e.get('style', '') or '').split(';'):
        if ':' in part:
            k, v = part.split(':', 1); st[k.strip()] = v.strip()
    for k in ('fill', 'fill-rule', 'stroke', 'stroke-width', 'stroke-linejoin', 'stroke-linecap',
              'stroke-miterlimit', 'stroke-dasharray', 'stroke-opacity'):
        if k in e.attrib:
            st.setdefault(k, e.attrib.pop(k))
    for k, v in props.items():
        k = k.replace('_', '-')
        if v is None: st.pop(k, None)
        else: st[k] = v
    e.set('style', ';'.join(f'{k}:{v}' for k, v in st.items()))

def is_keyline_stroke(e):
    """A path drawn as a line: a stroke colour and width, no fill."""
    if e.tag != f'{{{SVG_NS}}}path' or not e.get('d'): return False
    stroke = _prop(e, 'stroke'); fill = _prop(e, 'fill')
    if not stroke or stroke == 'none' or fill not in ('none',): return False
    try: return float(re.match(r'[\d.]+', _prop(e, 'stroke-width') or '1').group()) > 0
    except AttributeError: return False

def is_border(e):
    """A KEYLINE stroke (borders an area): its label, or id, starts with "keyline"."""
    name = (e.get(f'{{{INK}}}label') or e.get('id') or '').strip().lower()
    return name.startswith('keyline')

def _layers(root):
    for g in root.iter(f'{{{SVG_NS}}}g'):
        if g.get(f'{{{INK}}}groupmode') == 'layer':
            yield (g.get(f'{{{INK}}}label') or g.get('id') or '').strip(), g

def _geometry():
    """shapely + make_stencils, loaded only when a keyline stroke needs expanding."""
    try:
        import make_stencils as MS
        from shapely.geometry import Polygon, LineString
        from shapely.ops import unary_union
    except ImportError as e:
        raise SystemExit(f'This file has keylines drawn as strokes, which needs the shared Python '
                         f'environment ({e}). Run: bash scripts/setup.sh, or use bash scripts/stencils.sh')
    return MS, Polygon, LineString, unary_union

def stroke_band(d, width, join='miter', miterlimit=4.0, cap='butt'):
    """(band polygon, centre geometry) for a stroke of `width` units along path d."""
    MS, Polygon, LineString, unary_union = _geometry()
    h = width / 2
    js = {'round': 1, 'bevel': 3}.get(join, 2)
    cs = {'round': 1, 'square': 3}.get(cap, 2)
    band = Polygon(); centre = []
    for r, shut in MS.path_to_rings(d, with_closed=True, lines=True):
        if shut:
            pg = Polygon(r).buffer(0)
            b = pg.buffer(h, join_style=js, mitre_limit=miterlimit).difference(
                pg.buffer(-h, join_style=js, mitre_limit=miterlimit))
        else:
            pg = LineString([tuple(p) for p in r])
            b = pg.buffer(h, cap_style=cs, join_style=js, mitre_limit=miterlimit)
        band = band.union(b); centre.append((pg, shut))
    return band, centre

def expand(root):
    """Turn every stroke in root's paint layers into a filled band, and give each KEYLINE
    stroke a centre line too (in place, in memory). Returns the number of strokes expanded."""
    found = [(lab, g, e) for lab, g in list(_layers(root))
             if not (lab.lower().startswith(('area', 'trim')) or any(w in lab.lower() for w in SKIP))
             for e in list(g.iter(f'{{{SVG_NS}}}path')) if is_keyline_stroke(e)]
    if not found: return 0
    MS, Polygon, LineString, unary_union = _geometry()
    cl = MS.find_layer(root, 'centerline')
    noborder = []
    if cl is not None:
        for p in cl.iter(f'{{{SVG_NS}}}path'):
            if (p.get('id') or '').lower().startswith('noborder'):
                noborder += [Polygon(r).buffer(0) for r, _ in MS.path_to_rings(p.get('d', ''), with_closed=True)]
    nob = unary_union(noborder) if noborder else None
    n = 0
    for lab, g, e in found:
        if e.get('transform'):
            raise ValueError(f'{e.get("id")}: a keyline stroke with a transform - apply it in Inkscape first')
        sw = float(re.match(r'[\d.]+', _prop(e, 'stroke-width') or '1').group())
        ml = _prop(e, 'stroke-miterlimit'); ml = float(ml) if ml else 4.0
        band, _centre = stroke_band(e.get('d'), sw, _prop(e, 'stroke-linejoin') or 'miter', ml,
                                    _prop(e, 'stroke-linecap') or 'butt')
        if nob is not None: band = band.difference(nob)
        centre_d = e.get('d'); colour = _prop(e, 'stroke')
        dd, _k = MS.geom_to_d(band)
        e.set('d', dd)
        _set_style(e, fill=colour, fill_rule='evenodd', stroke='none', stroke_width=None,
                   stroke_linejoin=None, stroke_miterlimit=None, stroke_linecap=None)
        n += 1
        if not is_border(e): continue          # a plain LINE: the band is all it needs
        if cl is None:
            cl = ET.SubElement(root, f'{{{SVG_NS}}}g', {f'{{{INK}}}groupmode': 'layer', 'id': 'centerline',
                               f'{{{INK}}}label': 'centerline (reference - no cut)',
                               'data-width': f'{sw / U:.4f}in', 'style': 'display:none'})
        ET.SubElement(cl, f'{{{SVG_NS}}}path', {'id': 'centerline-' + (e.get('id') or f'stroke{n + 1}'),
                      'fill': 'none', 'stroke': '#00a000', 'stroke-width': '1',
                      'data-width': f'{sw / U:.4f}in', 'd': centre_d})
    return n

def parse(path):
    """ET.parse(path), with keyline strokes expanded (see expand). The file is not changed."""
    tree = ET.parse(path)
    expand(tree.getroot())
    return tree
