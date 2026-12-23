"""Redraw the Japanese text baked into the raw (headerless) graphics files.

Ported from the Reppuuden gfx.py (itself from S6/Soutenroku/Taiko 5). Lettering comes from the
stroke glyphs of tools/latinfont.py (original drawings, antialiased, mapped to the nearest
colour of the image's own palette) or, for tiny icons, the pixel glyphs of tools/tinyfont.py.
Images keep their size, depth and palette (the loaders hard-code offsets and sizes).

  plate(): light text with a dark shadow/outline on a textured plate: the old lettering is
    erased by inpainting from the plate around it, then the English is drawn in the measured
    fill and shadow colours.  pixel(): tiny icon lettering (tinyfont).

Images (survey notes/survey/partC_graphics.md, phase notes/phase6_emu.md):
  CELLX.n    GRP/CELLX.BF 16x16 button n (four 8x8 tiles of the 8 px wide column strips:
             strip n // 8, rows 32 * (n % 8) .. +31, order TL TR BR BL), 8bpp, program CLUT 2
             (VRAM row 482). 可/否 yes-no buttons, kanji numerals 一-八.
  SHOKI.menuN  GRP/SHOKI.BF5 title menu plates (N = item 0-4 normal, 5-9 highlighted), 16bpp.
  SHOKI.scenN  scenario bars (N = scenario 0-5 normal, 6-11 selected), 8bpp CLUT 9.
  INITSP.cross/tab24/tab32  GRP/INITSP.BIN main-map command cross and command tabs (spot = command:
             0 軍団 Corps, 1 城 Castle, 2 情報 Info, 3 機能 Options; cross spots = up right down left).

tl/gfx.txt: "IMAGE<TAB>English" ('|' = line break), IMAGE as in ITEMS below.
"""
import collections, os, random, struct, sys
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(__file__))
import latinfont, tinyfont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TL = os.path.join(ROOT, 'tl', 'gfx.txt')
SS = 4
EXE_BASE, EXE_FOFF = 0x80010000, 0x800
CLUTS = 0x801303a8                       # 10 x 256 colours in the program (CLUT k at + 512 k)


def colour(c):
    r, g, b = (c & 31) * 255 // 31, (c >> 5 & 31) * 255 // 31, (c >> 10 & 31) * 255 // 31
    return (r, g, b, 0 if c == 0 else 0x80)


def exe_clut(exe, k):
    return struct.unpack_from('<256H', exe, CLUTS - EXE_BASE + EXE_FOFF + 512 * k)


class Indexed:
    """8bpp pixels of a file; at(x, y) -> byte offset (layout of the image)."""
    def __init__(self, data, w, h, at, raw_pal):
        self.data, self.w, self.h, self.at = data, w, h, at
        self.raw_pal = raw_pal
        self.pal = [colour(c) for c in raw_pal]
        self.pix = [data[at(x, y)] for y in range(h) for x in range(w)]

    def get(self, x, y):
        return self.pal[self.pix[y * self.w + x]]

    def idx(self, x, y):
        return self.pix[y * self.w + x]

    def put(self, x, y, i):
        assert 0 <= i < len(self.pal)
        self.pix[y * self.w + x] = i

    def store(self, buf):
        for y in range(self.h):
            for x in range(self.w):
                buf[self.at(x, y)] = self.pix[y * self.w + x]

    def image(self):
        im = Image.new('RGBA', (self.w, self.h))
        im.putdata([c[:3] + (255 if c[3] else 0,) for c in (self.pal[i] for i in self.pix)])
        return im


class Direct:
    """16bpp pixels (15-bit colour + mask bit) of a file, rows of w px from off. idx() = the raw
    halfword, so the inpainting copies colours; Canvas.index() encodes a colour directly."""
    direct = True

    def __init__(self, data, off, w, h):
        self.data, self.off, self.w, self.h = data, off, w, h
        self.pix = list(struct.unpack_from('<%dH' % (w * h), data, off))
        self.pal = None

    def get(self, x, y):
        return colour(self.pix[y * self.w + x])

    def idx(self, x, y):
        return self.pix[y * self.w + x]

    def put(self, x, y, v):
        self.pix[y * self.w + x] = v

    def store(self, buf):
        struct.pack_into('<%dH' % len(self.pix), buf, self.off, *self.pix)

    def image(self):
        im = Image.new('RGBA', (self.w, self.h))
        im.putdata([colour(v)[:3] + (255,) for v in self.pix])
        return im


def encode(rgb):
    """RGB -> opaque 15-bit colour (never 0x0000, the transparent value)."""
    r, g, b = (min(31, max(0, int(round(c * 31 / 255)))) for c in rgb[:3])
    return (r | g << 5 | b << 10) or 0x8000


def cellx_at(n):
    """Byte offset of pixel (x, y) of CELLX button n (16x16 = tiles TL TR BR BL down a strip)."""
    base = (n // 8) * 2048 + (n % 8) * 32 * 8
    tile = {(0, 0): 0, (1, 0): 1, (1, 1): 2, (0, 1): 3}
    return lambda x, y: base + (tile[x // 8, y // 8] * 8 + y % 8) * 8 + x % 8


def luma(c):
    return (c[0] * 299 + c[1] * 587 + c[2] * 114) // 1000

class Canvas:
    """Palette helpers around a texture (Indexed)."""
    def __init__(self, tex):
        self.t = tex
        self.w, self.h, self.pal = tex.w, tex.h, tex.pal
        self.cache = {}

    def get(self, x, y):
        return self.t.get(x, y)

    def idx(self, x, y):
        return self.t.idx(x, y)

    def put(self, x, y, i):
        self.t.put(x, y, i)

    def index(self, rgb, alpha=0x80):
        """Nearest palette entry to an RGB colour (alpha 0 = the transparent colour)."""
        if getattr(self.t, 'direct', False):
            return encode(rgb) if alpha else 0
        key = tuple(int(round(v)) for v in rgb[:3]) + (int(round(alpha)),)
        if key not in self.cache:
            self.cache[key] = min(range(len(self.pal)), key=lambda i: sum((a - b) ** 2 for a, b in zip(self.pal[i][:3], key[:3]))
                                  + 6 * (self.pal[i][3] - key[3]) ** 2)
        return self.cache[key]

# ---------------------------------------------------------------- lettering

def text_masks(text, cap, widths, condense=1.0, spacing=None, descender=None):
    """Coverage images (PIL 'L', SS times the final size) of text drawn with each
    stroke width in widths (px, final scale): wider strokes give the outline layers.
    Returns (images, (w, h), (left, top) of the cap box) at final scale."""
    stroke = widths[0]
    s = (cap - stroke) / latinfont.C
    spacing = stroke * 0.45 if spacing is None else spacing
    pad = max(widths) / 2 + 1
    xs, x = [], pad
    for c in text:
        w, _ = latinfont.GLYPHS[c]
        xs.append(x)
        x += (w * s * condense + stroke + spacing) if c != ' ' else cap * 0.32
    width = x - spacing + pad
    if descender is None:
        descender = any(c in 'gjpqy,;' for c in text)
    height = cap + stroke + 2 * pad + (3 * s if descender else 0)
    base = pad + cap - stroke / 2
    out = []
    for sw in widths:
        im = Image.new('L', (int(width * SS) + 1, int(height * SS) + 1), 0)
        dr = ImageDraw.Draw(im)
        r = sw * SS / 2
        for c, x0 in zip(text, xs):
            for st in latinfont.GLYPHS[c][1]:
                pts = [((x0 + stroke / 2 + px * s * condense) * SS, (base - py * s) * SS) for px, py in st]
                for a, b in zip(pts, pts[1:]):
                    dr.line([a, b], fill=255, width=max(1, round(sw * SS)))
                for px, py in pts:
                    dr.ellipse((px - r, py - r, px + r, py + r), fill=255)
        out.append(im)
    return out, (width, height), (pad, pad)

def fit(lines, cap, box_w, box_h, widths_of, min_cap=5.0, min_condense=0.7):
    """Shrink (condense first, then cap) until every line fits box_w and all lines box_h.
    -> (cap, condense, [(masks, (w, h), (px, py))])"""
    condense = 1.0
    while True:
        r = [text_masks(l, cap, widths_of(cap), condense, descender=False) for l in lines]
        lh = cap + widths_of(cap)[-1]
        tw = max(m[1][0] for m in r) - 2 * (max(widths_of(cap)) / 2 + 1)
        if (tw <= box_w and lh * len(lines) + (len(lines) - 1) * 1 <= box_h + 1) or cap <= min_cap:
            if tw > box_w + 0.5 or lh * len(lines) > box_h + 3:
                raise ValueError('%r does not fit %dx%d' % ('|'.join(lines), box_w, box_h))
            return cap, condense, r
        if condense > min_condense and lh * len(lines) + (len(lines) - 1) * 1 <= box_h + 1:
            condense *= 0.96            # too wide: condense first
        else:
            cap *= 0.95

# ---------------------------------------------------------------- plates

def plate_style(cv, box, mode='light', grow=2, sens=(24, 0.4), amin=0x40, th=None):
    """-> (text mask set, fill rgb, outline rgb, text alpha) for light text with a dark
    shadow (mode 'light') or dark text on a light plate ('dark'). th = fixed luma threshold
    of the lettering (when it covers too much of the box for the median to be the plate)."""
    x0, y0, x1, y1 = box
    px = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    L = {p: luma(cv.get(*p)) for p in px}
    A = {p: cv.get(*p)[3] for p in px}
    vals = sorted(L[p] for p in px if A[p] > amin)
    med = vals[len(vals) // 2]
    spread = max(6, vals[len(vals) * 2 // 3] - vals[len(vals) // 3])
    if th is not None:
        core = {p for p in px if (L[p] >= th if mode == 'light' else L[p] <= th) and A[p] > amin}
        med = sorted(L[p] for p in px if p not in core)[(len(px) - len(core)) // 2]
    elif mode == 'light':
        hi = vals[int(len(vals) * 0.97)]
        th = med + max(sens[0], (hi - med) * sens[1])
        core = {p for p in px if L[p] >= th and A[p] > amin}
    else:
        lo = vals[int(len(vals) * 0.03)]
        th = med - max(sens[0], (med - lo) * sens[1])
        core = {p for p in px if L[p] <= th and A[p] > amin}
    if not core:
        raise ValueError('no lettering found in %r' % (box,))
    ring = collections.Counter()
    for (x, y) in core:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                q = (x + dx, y + dy)
                if q in L and q not in core and ((L[q] < med) if mode == 'light' else (L[q] > med)):
                    ring[q] += 1
    fillc = sorted((cv.get(*p) for p in core), key=luma)
    fill = fillc[int(len(fillc) * 0.8)] if mode == 'light' else fillc[len(fillc) // 5]
    outc = sorted((cv.get(*p) for p in ring), key=luma)
    outline = (outc[len(outc) // 10] if mode == 'light' else outc[len(outc) * 3 // 4]) if outc else None
    mask = set(core) | set(ring)
    for _ in range(grow):
        mask |= {(x + dx, y + dy) for (x, y) in mask for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                 if (x + dx, y + dy) in L and abs(L[x + dx, y + dy] - med) > spread}
    mask |= {(x + dx, y + dy) for (x, y) in mask for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (x + dx, y + dy) in L}
    return mask, fill[:3], outline[:3] if outline else None, fill[3]

def erase(cv, box, mask, seed=0, sample=False):
    """Inpaint masked pixels from the outside in (onion peel): each pass fills the pixels
    with the most known neighbours by copying a random known pixel within 2 px, so the
    background's local colours and grain continue under the text. sample: copy random
    unmasked pixels from anywhere in the box instead (plain noisy stone under big lettering)."""
    x0, y0, x1, y1 = box
    rnd = random.Random(seed)
    todo = {p for p in mask if x0 <= p[0] <= x1 and y0 <= p[1] <= y1}
    if sample:
        src = [cv.idx(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if (x, y) not in todo]
        for p in sorted(todo):
            cv.put(p[0], p[1], rnd.choice(src))
        return
    near = [(dx, dy) for dx in range(-2, 3) for dy in range(-2, 3) if dx or dy]
    def known(x, y):
        return [(x + dx, y + dy) for dx, dy in near
                if x0 <= x + dx <= x1 and y0 <= y + dy <= y1 and (x + dx, y + dy) not in todo]
    while todo:
        cand = {p: known(*p) for p in sorted(todo)}
        best = max(len(v) for v in cand.values())
        if best == 0:
            break
        need = max(1, min(best, 8))
        layer = [p for p, v in cand.items() if len(v) >= need]
        for p in layer:
            cv.put(p[0], p[1], cv.idx(*rnd.choice(cand[p])))
        todo -= set(layer)

def draw(cv, box, text, fill, outline, alpha=0x80, cap=None, align='center', bold=0.14, lw=1.0,
         vshift=0, hshift=0, shadow=None, min_cap=5.0, sharp=0.0):
    """English (lines split on '|') in box, fill + outline colours. shadow=(dx, dy): the
    outline colour is a drop shadow of the letters instead of a ring round them. sharp
    (0-1) pushes antialiased edges towards ink or background (crisper small text)."""
    x0, y0, x1, y1 = box
    lines = text.split('|')
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    ring = outline is not None and not shadow
    widths_of = lambda c: [max(1.0, c * bold)] + ([max(1.0, c * bold) + 2 * lw] if ring else [])
    cap = cap or min(bh / len(lines) * 0.62, 22)
    cap = min(cap, bh / len(lines) * 0.75)
    sx, sy = shadow or (0, 0)
    cap, condense, rs = fit(lines, cap, bw - 2 - sx, bh - sy, widths_of, min_cap)
    lh = cap + widths_of(cap)[-1] + (1 if len(lines) > 1 else 0)
    total = lh * len(lines) - (1 if len(lines) > 1 else 0)
    top = y0 + (bh - sy - total) / 2 + vshift
    def cover(v):
        if sharp:
            v = min(1.0, max(0.0, (v - 0.5) * (1 + 3 * sharp) + 0.5))
        return v
    for k, (masks, (tw, th), (px, py)) in enumerate(rs):
        size = (int(tw) + 1, int(th) + 1)
        layers = [m.resize(size, Image.BOX) for m in masks]
        inkw = tw - 2 * px
        ox = {'center': x0 + (bw - sx - inkw) / 2, 'left': x0 + 1, 'right': x1 - sx - inkw}[align] - px + hshift
        oy = top + k * lh - py + (widths_of(cap)[-1] - widths_of(cap)[0]) / 2
        ox, oy = int(round(ox)), int(round(oy))
        get = lambda l, x, y: cover(l.getpixel((x, y)) / 255) if 0 <= x < size[0] and 0 <= y < size[1] else 0
        for y in range(-1, size[1] + sy + 1):
            for x in range(-1, size[0] + sx + 1):
                tx, ty = ox + x, oy + y
                if not (x0 <= tx <= x1 and y0 <= ty <= y1):
                    continue
                c = get(layers[0], x, y)
                if shadow:
                    e = get(layers[0], x - sx, y - sy) if outline else 0
                else:
                    e = get(layers[1], x, y) if ring else 0
                if c <= 0.04 and e <= 0.08:
                    continue
                base = cv.get(tx, ty)
                col = base[:3]
                if e > 0:
                    col = tuple(p + (q - p) * min(1, e * 1.3) for p, q in zip(col, outline))
                if c > 0:
                    col = tuple(p + (q - p) * min(1, c * 1.15) for p, q in zip(col, fill))
                a = base[3] + (max(alpha, base[3]) - base[3]) * max(c, e)
                cv.put(tx, ty, cv.index(col, a))

def clear(cv, box, text, dark=False, amin=0x60, outline=True, colours=None, **kw):
    """Text on transparency: fill/outline = bright/dark opaque colours of the box (or
    colours=(fill, outline) rgb), which is cleared to the transparent colour and redrawn."""
    x0, y0, x1, y1 = box
    inside = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    if colours:
        fill, line = colours
    else:
        opq = sorted((cv.get(x, y) for x, y in inside if cv.get(x, y)[3] >= amin), key=luma)
        fill, line = opq[len(opq) * 19 // 20], opq[len(opq) // 10]
        if dark:
            fill, line = opq[len(opq) // 20], opq[len(opq) * 9 // 10]
    t = min(range(len(cv.pal)), key=lambda i: cv.pal[i][3])
    if cv.pal[t][3]:
        t = cv.index((0, 0, 0))         # no transparent colour (opaque full-screen image): black
    for x, y in inside:
        cv.put(x, y, t)
    if text:
        draw(cv, box, text, fill[:3], line[:3] if outline else None, 0x80, **kw)

def plate(cv, text, box=None, mode='light', erase_box=None, style=None, colours=None, sample=False, flat=False, **kw):
    """colours = (fill rgb, outline rgb): override the measured ones (e.g. a tile whose
    lettering is too thin to measure well). flat: erase by filling the box with its commonest
    colour (plain plates)."""
    box = box or (1, 1, cv.w - 2, cv.h - 2)
    if mode == 'clear':
        return clear(cv, box, text, colours=colours, **kw)
    boxes = erase_box if isinstance(erase_box, list) else [erase_box or box]
    mask, fill, outline, alpha = plate_style(cv, boxes[0], mode, **(style or {}))
    for b in boxes[1:]:
        mask |= plate_style(cv, b, mode, **(style or {}))[0]
    if colours:
        fill, outline = colours
    for b in boxes:
        if flat:
            bx = [(x, y) for y in range(b[1], b[3] + 1) for x in range(b[0], b[2] + 1)]
            c = collections.Counter(cv.idx(*p) for p in bx).most_common(1)[0][0]
            for p in bx:
                cv.put(p[0], p[1], c)
        else:
            erase(cv, b, mask, sample=sample)
    if text and '^' in text:
        # date column: left part in the first col px, the rest left-aligned after it
        col = kw.pop('col', 50)
        left, right = text.split('^')
        kw['align'] = 'left'
        draw(cv, (box[0] + 2, box[1], box[0] + col - 1, box[3]), left, fill, outline, alpha, **kw)
        draw(cv, (box[0] + col + 2, box[1], box[2], box[3]), right, fill, outline, alpha, **kw)
    elif text:
        kw.pop('col', None)
        draw(cv, box, text, fill, outline, alpha, **kw)

# ---------------------------------------------------------------- pixel icons

def pixel(cv, text, box, mode='dark', font=None, ink=None, shadow=None, grow=0, vshift=0, hshift=0, also=(), th=None, grey=False, outline=None, flat=None,
          hue=None, shade=None, rows=False, bold=False, fillmask=False, erase_box=None):
    """Tiny icon lettering (tinyfont): the old glyph = pixels of the ink palette index (the
    darkest colour in the box, or the brightest for mode 'light'; ink= forces it) plus those
    of the shadow index; they are inpainted, then text is drawn in the same index, centred.
    shadow = (palette index, dx, dy) drop shadow. font: 'mid' / 'small' (default: mid when
    it fits). also = more palette indexes to erase; th = erase every pixel darker (mode
    'dark') or brighter than this luma; grey = erase every grey pixel (lettering and its
    outline on a coloured plate); outline = palette index of a 1 px ring round the text;
    flat = fill the whole box with this palette index instead of inpainting.
    hue = also erase every warm pixel (red - blue >= hue: orange lettering); bold = 2 px wide strokes; erase_box = where to find and erase the old lettering (default box); fillmask = fill the mask with the box's commonest unmasked colour (a number: of those with luma <= it); shade = then also
    erase the neighbours of the mask darker than this luma (the lettering's drop shadow);
    rows = erase by filling each masked pixel with the commonest unmasked colour of its row
    (plates with a vertical gradient; the lettering must be a minority of each row). ink/shadow may be rgb tuples (nearest palette colour)."""
    x0, y0, x1, y1 = erase_box or box
    px = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    if isinstance(ink, tuple):
        ink = cv.index(ink)
    if shadow and isinstance(shadow[0], tuple):
        shadow = (cv.index(shadow[0]),) + tuple(shadow[1:])
    if ink is None:
        used = collections.Counter(cv.idx(*p) for p in px)
        key = lambda i: luma(cv.pal[i])
        ink = (min if mode == 'dark' else max)((i for i in used if cv.pal[i][3]), key=key)
    kill = {ink} | ({shadow[0]} if shadow else set()) | set(also)
    mask = {p for p in px if cv.idx(*p) in kill}
    if grey:
        mask |= {p for p in px if max(cv.get(*p)[:3]) - min(cv.get(*p)[:3]) < 24}
    if th is not None:
        mask |= {p for p in px if (luma(cv.get(*p)) <= th if mode == 'dark' else luma(cv.get(*p)) >= th)}
    if hue is not None:
        mask |= {p for p in px if cv.get(*p)[0] - cv.get(*p)[2] >= hue}
    if shade is not None:
        mask |= {(x + dx, y + dy) for (x, y) in mask for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                 if x0 <= x + dx <= x1 and y0 <= y + dy <= y1 and luma(cv.get(x + dx, y + dy)) <= shade}
    for _ in range(grow):
        mask |= {(x + dx, y + dy) for (x, y) in mask for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                 if x0 <= x + dx <= x1 and y0 <= y + dy <= y1}
    if fillmask:
        dark = fillmask if fillmask is not True else 255
        c = collections.Counter(cv.idx(*p) for p in px if p not in mask and luma(cv.get(*p)) <= dark).most_common(1)[0][0]
        for p in mask:
            cv.put(p[0], p[1], c)
        mask = set()
    if rows:
        for y in range(y0, y1 + 1):
            keep = collections.Counter(cv.idx(x, y) for x in range(x0, x1 + 1))
            fill = keep.most_common(1)[0][0]
            for x in range(x0, x1 + 1):
                if (x, y) in mask:
                    cv.put(x, y, fill)
        mask = set()
    if isinstance(flat, tuple):
        flat = cv.index(flat[:3], *flat[3:])
    if flat is not None:
        for p in px:
            cv.put(p[0], p[1], flat)
    else:
        erase(cv, (x0, y0, x1, y1), mask)
    x0, y0, x1, y1 = box
    if not text:
        return
    lines = text.split('|')
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    sx, sy = (shadow[1], shadow[2]) if shadow else (0, 0)
    if outline is not None:
        bw, bh, x0, y0 = bw - 2, bh - 2, x0 + 1, y0 + 1
    fonts = {'mid': tinyfont.MID, 'small': tinyfont.SMALL}
    for name in ([font] if font else ['mid', 'small']):
        f = fonts[name]
        rs = [tinyfont.render(l, f) for l in lines]
        # lowercase descenders hang below the cap height (7): count them only when present
        hs = [h for _, h, _ in rs]
        total = sum(hs) + len(lines) - 1
        if max(w for w, _, _ in rs) + sx <= bw and total + sy <= bh + (2 if name == 'mid' else 0):
            break
    else:
        raise ValueError('%r does not fit %dx%d' % (text, bw, bh))
    cap = 7 if f is tinyfont.MID else 5
    lh = cap + 1
    top = y0 + (bh - sy - (lh * len(lines) - 1)) // 2 + vshift
    for k, (w, h, ink_px) in enumerate(rs):
        if bold:
            ink_px = ink_px | {(x + 1, y) for (x, y) in ink_px}
            w += 1
        ox = x0 + (bw - sx - w + 1) // 2 + hshift
        oy = top + k * lh
        if outline is not None:
            ring = {(x + dx, y + dy) for (x, y) in ink_px for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
            for (x, y) in ring:
                tx, ty = ox + x, oy + y
                if box[0] <= tx <= x1 and box[1] <= ty <= y1:
                    cv.put(tx, ty, outline)
        if shadow:
            for (x, y) in ink_px:
                tx, ty = ox + x + sx, oy + y + sy
                if x0 <= tx <= x1 and y0 <= ty <= y1:
                    cv.put(tx, ty, shadow[0])
        for (x, y) in ink_px:
            tx, ty = ox + x, oy + y
            if x0 <= tx <= x1 and y0 <= ty <= y1 + 1:
                cv.put(tx, ty, ink)

def icons(n, w=16, h=16, inset=2, **kw):
    """A strip of n icons of w x h (frame inset px)."""
    return [dict(kw, kind='pixel', box=(k * w + inset, inset, k * w + w - 1 - inset, h - 1 - inset)) for k in range(n)]

# ---------------------------------------------------------------- engraved banners

def engrave(cv, text, cap=20, bold=0.18, bevel=1.6, rim=1.0, edge=1.0, colours=None, min_cap=10):
    """Big lettering on transparency in the HEX/SSLG.S6 style (crisp, no antialiasing): dark
    stroke, light bevel (bright up-left, grey down-right), green rim, black edge. The whole
    image is cleared first. colours = (core, bevel light, bevel dark, rim, edge) rgb."""
    core_c, hi_c, lo_c, rim_c, edge_c = colours or ((8, 8, 8), (230, 230, 230), (164, 172, 156), (82, 115, 82), (8, 8, 8))
    t = min(range(len(cv.pal)), key=lambda i: cv.pal[i][3])
    for y in range(cv.h):
        for x in range(cv.w):
            cv.put(x, y, t)
    condense = 1.0
    while True:
        sw = max(2.0, cap * bold)
        widths = [sw, sw + 2 * bevel, sw + 2 * (bevel + rim), sw + 2 * (bevel + rim + edge)]
        masks, (tw, th), _ = text_masks(text, cap, widths, condense, descender=False)
        if tw <= cv.w - 2 or cap <= min_cap:
            break
        if condense > 0.8:
            condense *= 0.97
        else:
            cap *= 0.96
    if tw > cv.w:
        raise ValueError('%r: %d px wide, image %d' % (text, tw, cv.w))
    size = (int(tw) + 1, int(th) + 1)
    layers = [m.resize(size, Image.BOX) for m in masks]
    on = [[[layers[k].getpixel((x, y)) >= 128 for x in range(size[0])] for y in range(size[1])] for k in range(4)]
    ox, oy = (cv.w - size[0]) // 2, (cv.h - size[1]) // 2
    idx = [cv.index(c) for c in (core_c, hi_c, lo_c, rim_c, edge_c)]
    for y in range(size[1]):
        for x in range(size[0]):
            tx, ty = ox + x, oy + y
            if not (0 <= tx < cv.w and 0 <= ty < cv.h):
                continue
            if on[0][y][x]:
                i = idx[0]
            elif on[1][y][x]:
                # bevel: lit when the stroke lies down-right of it
                lit = any(on[0][y + d][x + d] for d in (1, 2) if y + d < size[1] and x + d < size[0])
                i = idx[1] if lit else idx[2]
            elif on[2][y][x]:
                i = idx[3]
            elif on[3][y][x]:
                i = idx[4]
            else:
                continue
            cv.put(tx, ty, i)

# ---------------------------------------------------------------- items

# (file, tim): [box options per spot]; a spot's options go to plate() ('kind': 'banner' etc.)
MENU = {'shadow': (1, 1), 'cap': 11, 'bold': 0.12, 'sharp': 0.5, 'style': {'grow': 1}}

# ---------------------------------------------------------------- items

def cellx(exe, n):
    return lambda data: Indexed(data, 16, 16, cellx_at(n), exe_clut(exe, 2))


# image key: (disc path, texture factory(exe) -> (data -> texture), [box options per spot])
ITEMS = {}
# corps numerals: orange on grey (odd), white on the corps colour (even); yes/no: engraved
_NUM_O = dict(kind='pixel', box=(2, 2, 13, 13), hue=70, shade=70, bold=True, ink=(200, 72, 32), shadow=((0, 0, 0), 1, 1))
_NUM_W = dict(kind='pixel', box=(2, 2, 13, 13), mode='light', th=150, shade=90, grow=1, bold=True, ink=(248, 248, 248),
              shadow=((0, 0, 0), 1, 1))
_YESNO = dict(kind='pixel', box=(2, 2, 13, 13), th=255, rows=True, ink=(0, 0, 0), shadow=((216, 216, 216), 1, 0))
for _n in range(141, 161):
    if _n == 148:                        # 四 fills the box: flat dark plate
        ITEMS['CELLX.148'] = ('GRP/CELLX.BF', lambda exe: cellx(exe, 148), [dict(_NUM_W, flat=(24, 24, 24))])
        continue
    ITEMS['CELLX.%d' % _n] = ('GRP/CELLX.BF', lambda exe, n=_n: cellx(exe, n),
                              [_YESNO if _n >= 157 else _NUM_O if _n % 2 else _NUM_W])


def initsp(exe):
    """GRP/INITSP.BIN = VRAM page (320,256) 128 hw x 256 rows: 8bpp rows of 256 px (labels in the top 80
    rows; the 16bpp sprites below are not touched), program CLUT 8 (VRAM row 511)."""
    return lambda data: Indexed(data, 256, 80, lambda x, y: y * 256 + x, exe_clut(exe, 8))


# command cross 軍 城 情 機 (up, right, down, left arms of the 48x48 pad at 0,0)
_ARM = dict(kind='pixel', mode='light', th=200, grow=1, fillmask=80, ink=(240, 240, 240), shadow=((16, 16, 16), 1, 1), font='small')
ITEMS['INITSP.cross'] = ('GRP/INITSP.BIN', initsp, [dict(_ARM, box=b, vshift=v, hshift=h) for b, v, h in
                         (((16, 6, 30, 15), -1, 1), ((33, 16, 44, 30), 0, 0), ((16, 32, 30, 41), 1, 1),
                          ((2, 17, 18, 30), 0, 0))])
for _o, _e in zip(ITEMS['INITSP.cross'][2], ((14, 4, 33, 17), (30, 14, 45, 33), (14, 29, 33, 43), (2, 14, 18, 33))):
    _o['erase_box'] = _e
# command tabs 軍団 城 情報 機能: small (24x24 at 48 + 24k, 24) and large (32x32 at 32k, 48)
_TAB = dict(mode='light', shadow=(1, 1), bold=0.16, sharp=0.6, flat=True)
ITEMS['INITSP.tab24'] = ('GRP/INITSP.BIN', initsp, [dict(_TAB, box=(49 + 24 * k, 25, 70 + 24 * k, 46), cap=7)
                                                    for k in range(4)])
ITEMS['INITSP.tab32'] = ('GRP/INITSP.BIN', initsp, [dict(_TAB, box=(1 + 32 * k, 49, 30 + 32 * k, 78), cap=9)
                                                    for k in range(4)])


# title screen (SHOKI.BF5): 5 menu plates x 2 states (normal, highlighted), 216x24 16bpp; 6 scenario
# bars x 2 states (normal, selected), 216x24 8bpp, program CLUT 9
def shoki_menu(n):
    return lambda exe: (lambda data: Direct(data, n * 0x2880, 216, 24))


def shoki_scen(n):
    return lambda exe: (lambda data: Indexed(data, 216, 24, lambda x, y: 0x19500 + n * 0x1440 + y * 216 + x,
                                             exe_clut(exe, 9)))


_MENU = dict(mode='light', shadow=(1, 1), bold=0.15, sharp=0.5, cap=13, box=(4, 2, 211, 21))
_SCEN = dict(mode='light', shadow=(1, 1), bold=0.15, sharp=0.5, cap=12, box=(6, 2, 211, 21), col=152)   # title^(year)
for _n in range(10):
    ITEMS['SHOKI.menu%d' % _n] = ('GRP/SHOKI.BF5', shoki_menu(_n), [_MENU])
for _n in range(12):
    ITEMS['SHOKI.scen%d' % _n] = ('GRP/SHOKI.BF5', shoki_scen(_n), [_SCEN])


def load_tl():
    """-> {image key: {spot: text}}"""
    out = collections.defaultdict(dict)
    if os.path.exists(TL):
        for line in open(TL, encoding='utf-8').read().splitlines():
            if line.strip() and not line.startswith('#'):
                k, _, v = line.partition('\t')
                key, _, spot = k.partition('/')
                if key not in ITEMS:
                    raise ValueError('tl/gfx.txt: unknown image %s' % key)
                out[key][int(spot or 0)] = v
    return out


def redraw(exe, data, key, spots):
    """-> (edited texture, clean texture) for one image."""
    path, make, boxes = ITEMS[key]
    tex = make(exe)(data)
    cv = Canvas(tex)
    for spot, text in sorted(spots.items()):
        if spot >= len(boxes):
            raise ValueError('no spot %d' % spot)
        o = dict(boxes[spot])
        kind = o.pop('kind', 'plate')
        if kind == 'plate':
            plate(cv, text, **o)
        elif kind == 'pixel':
            pixel(cv, text, **o)
        elif kind == 'engrave':
            engrave(cv, text, **o)
        else:
            raise ValueError(kind)
    return tex, make(exe)(data)


def apply(exe, file_fn):
    """-> {disc path: new bytes}; file_fn(path) = clean file bytes; exe = program (palettes)."""
    by_file = collections.defaultdict(dict)
    for key, spots in load_tl().items():
        by_file[ITEMS[key][0]][key] = spots
    out = {}
    for path, images in sorted(by_file.items()):
        clean = file_fn(path)
        buf = bytearray(clean)
        for key, spots in sorted(images.items()):
            try:
                redraw(exe, bytes(buf), key, spots)[0].store(buf)   # images may share pixels rows
            except ValueError as err:
                raise ValueError('gfx %s: %s' % (key, err))
        assert len(buf) == len(clean)
        out[path] = bytes(buf)
    return out


def preview(out, prefixes=None, scale=4, root=os.path.join(ROOT, 'extract')):
    """Before/after sheet of the tl/gfx.txt items (dev; Koei data, keep out of git)."""
    exe = open(os.path.join(root, 'SLPS_009.80'), 'rb').read()
    cells = []
    for key, spots in sorted(load_tl().items(), key=lambda kv: (kv[0].split('.')[0], kv[0].split('.')[1].zfill(4))):
        if prefixes and not any(key.startswith(p) for p in prefixes):
            continue
        d = open(os.path.join(root, ITEMS[key][0]), 'rb').read()
        try:
            b, a = redraw(exe, d, key, spots)
        except ValueError as err:
            print('%s: %s' % (key, err))
            continue
        cells.append((key, [x.image().resize((x.w * scale, x.h * scale), Image.NEAREST) for x in (a, b)]))
    W = max([800] + [a.width * 2 + 8 for _, (a, b) in cells])
    x = y = rowh = 0
    pos = []
    for lab, (a, b) in cells:
        cw = a.width + b.width + 8
        if x + cw > W:
            x, y, rowh = 0, y + rowh + 16, 0
        pos.append((x, y))
        x += cw + 10
        rowh = max(rowh, a.height)
    sheet = Image.new('RGBA', (W, y + rowh + 16), (60, 0, 60, 255))
    dr = ImageDraw.Draw(sheet)
    for (lab, (a, b)), (px, py) in zip(cells, pos):
        dr.text((px, py), lab, fill=(255, 255, 0, 255))
        sheet.paste(a, (px, py + 12))
        sheet.paste(b, (px + a.width + 8, py + 12))
    sheet.save(out)
    print('%s: %d images' % (out, len(cells)))


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'preview':
        preview(sys.argv[2], sys.argv[3:] or None)
    else:
        print(__doc__)
