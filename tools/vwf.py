"""Proportional Latin font in the text renderer (notes/survey/partA_program.md §4, notes/phase3_render.md).

putc 0x800bccc8 keeps a pixel cursor (gp+0x2504 x, gp+0x2506 y) and draws through draw_char
0x800bcee0: a 2-byte code expands a 16x16 kanji, a single byte the 8x16 1bpp glyph
HALF_FONT + 16 * byte (direct lookup, 256 entries) into an 8bpp buffer, which is blitted to
the text layer in VRAM (8bpp, x = 0x2A0 + x/2) by 0x800bf7c8 (opaque LoadImage) or, in draw
mode 3 (gp+0x1b7c), 0x800bfa7c (StoreImage, merge non-zero bytes, LoadImage). Both skip odd
x or odd width (8bpp: 2 pixels per VRAM halfword). The single-byte advance is 8 px. This patch
  - replaces glyphs ' '..'~' with tools/pixfont.py, and puts its macron letters (pixfont.EXTRA:
    0x80, 0xA0-0xA3, 0xA5, 0xFD, 0xFE) in their slots (kana and the rest keep their glyphs);
  - adds a width table (WIDTHS in the heap: ASCII its advance, every other byte 8);
  - putc's single-byte draw (PUTC_HALF .. PUTC_STORE) calls half_char: draw, then
    v0 = x + width (stored by putc's common sh at PUTC_STORE);
  - draw_char's two blit calls go through vblit: even x and width -> the original blit;
    else merge the glyph into the halfword-aligned rectangle that covers it and LoadImage that:
    its left edge comes from the letter drawn before (opaque), or the rectangle is read back
    (StoreImage: first letter of a string at an odd x, and mode 3 as in the original);
  - print_str 0x800bca18 (print_at's drawing loop; width >= 0 cut the string after `width`
    BYTES) jumps to print_px: the cut is in pixels (x0 + width * 8), checked before each
    character with its own width (2-byte code 16 px; control bytes and bytes inside an
    escape / 2-byte code are not checked); the escapes after the cut are still sent to putc
    (a lost closing ESC CF left the pen black for every later text: issue #3);
  - the text box widget 0x800c2728 (x, y, w, h in 8-px cells; flags +0xe & 3: 1 right, 2 centre)
    measures each line with 0x800bcae0 (columns = bytes, cut at w); its call goes to
    box_measure: pixels (width table), word wrap at the last space, columns = ceil(px / 8).
    A space at a wrap ends the line and is skipped at the start of the next one (the caller's
    s1 = copy source is moved past it: only one call site, checked);
  - the box then blanks the rest of the line from the cursor cell (0x800bc914, x >> 3, its only
    caller): rounded up instead (CURSOR_CELL_ROUND), else the last, partly filled cell is erased.
"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(__file__))
import asm, pixfont

EXE_BASE = 0x80010000 - 0x800
HALF_FONT = 0x80133408
ASCII = range(0x20, 0x7F)
DEFAULT_W = 8
GP_X, GP_Y, GP_MODE = 0x2504, 0x2506, 0x1b7c
PUTC_HALF, PUTC_STORE = 0x800bceb0, 0x800bcecc     # lh a0, x .. sh v0, x (common store)
DRAW_CHAR = 0x800bcee0
CALL_T, CALL_O = 0x800bcf8c, 0x800bcfc0           # jal blit_t / jal blit_o in draw_char
BLIT_O, BLIT_T = 0x800bf7c8, 0x800bfa7c
LOAD_IMAGE, STORE_IMAGE, DRAW_SYNC = 0x800f165c, 0x800f16c0, 0x800f1398
LAYER_X, LAYER_W = 0x2A0, 320
TMP_SIZE = 18 * 16                                 # widest merge: 16 + 2 px, 16 rows
GP_BG = 0x1b82                                     # background colour (draw_char's 8bpp expansion)
PUTC, GP_STATE = 0x800bccc8, 0x1b7e                # putc state: lead byte / escape
PRINT_STR = 0x800bca18
BOX_MEASURE_CALL, MEASURE = 0x800c27b8, 0x800bcae0
CURSOR_CELL_ROUND = 0x800bc91c                     # bgez v0 (skip +7 for x >= 0) -> nop
BOX_COPY_CALL, MEMCPY = 0x800c27d0, 0x800f4c88     # the box's line copy (dst, src, n)
BOX_TERM = 0x800c27e8                              # its terminator store (sb zero, (v0))
LINE_END = 0x8008549c                              # window line measure: "end at 0x0A" (5 words)
LINE_END_ORIG = (0x92040000, 0x2402000a, 0x308300ff, 0x1462ffe2, 0x00000000)
WIN_RET, WIN_COLS = 0x80085554, 34                # window size (0x800854d0, max line cols): move v0, s0
                                                   # -> clamped (centred windows of cols*8+16 px); 34 =
                                                   # 288 px = the map area x 16-304: a 304-px window left
                                                   # garbage on the screen border when it closed (issue #1)
WIN_SIZE = 0x800854d0
WIN_CALLS = (0x800654cc, 0x80065600, 0x800657ac, 0x800b5874)
CELL, CELL_BASE = 0x1E, 0x40                       # table cell position (tools/cells.py)
SOFT = 0x0d                                        # soft line break (tools/text.py wraps with it)
EXPAND_CTRL, EXPAND_EMIT, EXPAND_DROP = 0x80018e64, 0x80082da4, 0x80082e88  # message expander:
                                                   # jump table of control bytes 1..0x1B (0x0D dropped)


def word(exe, va):
    return struct.unpack_from('<I', exe, va - EXE_BASE)[0]


def put(exe, va, data):
    exe[va - EXE_BASE:va - EXE_BASE + len(data)] = data


def jal(target):
    return 0x0c000000 | target >> 2 & 0x3FFFFFF


def half_char(at, widths):
    """half_char(a0 x, a1 y, a2 byte) -> v0 = gp x + width(byte)."""
    hi, lo = asm.hi, asm.lo
    return asm.assemble(at, [
        ('addiu', 'sp', 'sp', -0x18),
        ('sw', 'ra', 0x10, 'sp'),
        ('jal', DRAW_CHAR),
        ('sw', 'a2', 0x14, 'sp'),
        ('lw', 'a2', 0x14, 'sp'),
        ('lui', 'at', hi(widths)),
        ('addu', 'at', 'at', 'a2'),
        ('lbu', 'v1', lo(widths), 'at'),
        ('lhu', 'v0', GP_X, 'gp'),
        ('lw', 'ra', 0x10, 'sp'),
        ('addu', 'v0', 'v0', 'v1'),
        ('jr', 'ra'),
        ('addiu', 'sp', 'sp', 0x18),
    ])


def vblit(at, tmp, cache):
    """Two entries (opaque at +0, mode 3 at +8) with blit's arguments:
    a0 8bpp buffer, a1 x, a2 y, a3 width, 0x10(sp) height.
    cache = the last opaque glyph (s16 x, y, w, -; its pixels at +8): at an odd x the pixel column left of
    the glyph is taken from it, so a string needs no VRAM readback per letter (StoreImage + 2 DrawSync
    each: slow, and in an emulator every one stalls the GPU thread -> audio crackle, issue #8); the
    column right of the glyph becomes background (the next letter covers it)."""
    hi, lo = asm.hi, asm.lo

    def remember(tag):                        # cache = this glyph (t0-t3, t8)
        return [
            ('lui', 't0', hi(cache)),
            ('addiu', 't0', 't0', lo(cache)),
            ('sh', 'a1', 0, 't0'),
            ('sh', 'a2', 2, 't0'),
            ('sh', 'a3', 4, 't0'),
            ('sll', 't1', 'a3', 4),           # w * 16 rows
            ('addu', 't2', 'a0', 'zero'),
            tag + ':',
            ('lw', 't3', 0, 't2'),
            ('addiu', 't2', 't2', 4),
            ('sw', 't3', 8, 't0'),
            ('addiu', 't1', 't1', -4),
            ('bgtz', 't1', tag),
            ('addiu', 't0', 't0', 4),
        ]
    return asm.assemble(at, [
        ('b', 'opaque'),
        ('nop',),
        # +8: mode 3 (transparent)
        ('lui', 'at', hi(cache)),
        ('sh', 'zero', lo(cache) + 4, 'at'),  # what is on screen is no longer the cached glyph
        ('or', 'at', 'a1', 'a3'),
        ('andi', 'at', 'at', 1),
        ('bnez', 'at', 'slow'),
        ('addiu', 't9', 'zero', 1),
        ('j', BLIT_T),
        ('nop',),
        'opaque:',
        ('or', 'at', 'a1', 'a3'),
        ('andi', 'at', 'at', 1),
        ('bnez', 'at', 'odd'),
        ('nop',),
    ] + remember('evcopy') + [
        ('j', BLIT_O),
        ('nop',),
        'odd:',
        ('lui', 't0', hi(cache)),
        ('addiu', 't0', 't0', lo(cache)),
        ('lh', 't1', 0, 't0'),
        ('lh', 't2', 2, 't0'),
        ('lh', 't3', 4, 't0'),
        ('bne', 't2', 'a2', 'miss'),
        ('subu', 't1', 'a1', 't1'),
        ('addiu', 't1', 't1', -1),            # column of x - 1 in the cached glyph
        ('sltu', 'at', 't1', 't3'),
        ('beqz', 'at', 'miss'),
        ('addu', 't2', 'a1', 'a3'),
        ('slti', 'at', 't2', LAYER_W),
        ('beqz', 'at', 'miss'),               # (the slow path skips what passes the layer)
        ('addu', 't0', 't0', 't1'),           # -> cache + 8 + column + row * w
        ('lui', 't4', hi(tmp)),
        ('addiu', 't4', 't4', lo(tmp)),
        ('addu', 't5', 'a0', 'zero'),
        ('addiu', 't6', 'zero', 16),
        'frow:',
        ('lbu', 't7', 8, 't0'),
        ('addu', 't0', 't0', 't3'),
        ('sb', 't7', 0, 't4'),
        ('addu', 't8', 'a3', 'zero'),
        'fcol:',
        ('lbu', 't7', 0, 't5'),
        ('addiu', 't5', 't5', 1),
        ('addiu', 't8', 't8', -1),
        ('sb', 't7', 1, 't4'),
        ('bnez', 't8', 'fcol'),
        ('addiu', 't4', 't4', 1),
        ('lbu', 't7', GP_BG, 'gp'),
        ('addiu', 't6', 't6', -1),
        ('sb', 't7', 1, 't4'),
        ('bnez', 't6', 'frow'),
        ('addiu', 't4', 't4', 2),
    ] + remember('odcopy') + [
        ('addiu', 'sp', 'sp', -0x20),
        ('sw', 'ra', 0x18, 'sp'),
        ('sra', 't0', 'a1', 1),               # x is odd: (x - 1) / 2
        ('addiu', 't0', 't0', LAYER_X),
        ('sh', 't0', 0x10, 'sp'),
        ('sh', 'a2', 0x12, 'sp'),
        ('addiu', 't0', 'a3', 2),
        ('sra', 't0', 't0', 1),
        ('sh', 't0', 0x14, 'sp'),
        ('addiu', 't0', 'zero', 16),
        ('sh', 't0', 0x16, 'sp'),
        ('addiu', 'a0', 'sp', 0x10),
        ('lui', 'a1', hi(tmp)),
        ('jal', LOAD_IMAGE),
        ('addiu', 'a1', 'a1', lo(tmp)),
        ('jal', DRAW_SYNC),
        ('addu', 'a0', 'zero', 'zero'),
        ('lw', 'ra', 0x18, 'sp'),
        ('nop',),
        ('jr', 'ra'),
        ('addiu', 'sp', 'sp', 0x20),
        'miss:',
    ] + remember('mscopy') + [
        ('addiu', 't9', 'zero', 0),
        'slow:',
        ('lw', 't8', 0x10, 'sp'),             # height
        ('addiu', 'sp', 'sp', -0x38),
        ('sw', 'ra', 0x30, 'sp'),
        ('sw', 's0', 0x18, 'sp'),
        ('sw', 's1', 0x1c, 'sp'),
        ('sw', 's2', 0x20, 'sp'),
        ('sw', 's3', 0x24, 'sp'),
        ('sw', 's4', 0x28, 'sp'),
        ('sw', 's5', 0x2c, 'sp'),
        ('addu', 's0', 'a0', 'zero'),         # src
        ('addu', 's3', 'a3', 'zero'),         # w
        ('addu', 's4', 't8', 'zero'),         # h
        ('addu', 's5', 't9', 'zero'),         # transparent
        ('addiu', 't0', 'zero', -2),
        ('and', 't0', 'a1', 't0'),            # x0
        ('addu', 't1', 'a1', 'a3'),
        ('addiu', 't1', 't1', 1),
        ('addiu', 't2', 'zero', -2),
        ('and', 't1', 't1', 't2'),            # x1
        ('slti', 'at', 't1', LAYER_W + 1),
        ('beqz', 'at', 'out'),
        ('subu', 's2', 't1', 't0'),           # W
        ('subu', 't2', 'a1', 't0'),           # 0 or 1
        ('lui', 's1', hi(tmp)),
        ('addiu', 's1', 's1', lo(tmp)),
        ('addu', 's1', 's1', 't2'),           # dst of the glyph's first column
        ('sra', 't0', 't0', 1),
        ('addiu', 't0', 't0', LAYER_X),
        ('sh', 't0', 0x10, 'sp'),
        ('sh', 'a2', 0x12, 'sp'),
        ('sra', 't0', 's2', 1),
        ('sh', 't0', 0x14, 'sp'),
        ('sh', 's4', 0x16, 'sp'),
        ('addiu', 'a0', 'sp', 0x10),
        ('lui', 'a1', hi(tmp)),
        ('jal', STORE_IMAGE),
        ('addiu', 'a1', 'a1', lo(tmp)),
        ('jal', DRAW_SYNC),
        ('addu', 'a0', 'zero', 'zero'),
        ('addu', 't0', 's4', 'zero'),
        ('addu', 't1', 's0', 'zero'),
        ('addu', 't2', 's1', 'zero'),
        'row:',
        ('addu', 't3', 'zero', 'zero'),
        'col:',
        ('addu', 't4', 't1', 't3'),
        ('lbu', 't5', 0, 't4'),
        ('addu', 't6', 't2', 't3'),
        ('bnez', 't5', 'store'),
        ('nop',),
        ('bnez', 's5', 'skip'),
        ('nop',),
        'store:',
        ('sb', 't5', 0, 't6'),
        'skip:',
        ('addiu', 't3', 't3', 1),
        ('bne', 't3', 's3', 'col'),
        ('nop',),
        ('addu', 't1', 't1', 's3'),
        ('addiu', 't0', 't0', -1),
        ('bnez', 't0', 'row'),
        ('addu', 't2', 't2', 's2'),
        ('addiu', 'a0', 'sp', 0x10),
        ('lui', 'a1', hi(tmp)),
        ('jal', LOAD_IMAGE),
        ('addiu', 'a1', 'a1', lo(tmp)),
        ('jal', DRAW_SYNC),
        ('addu', 'a0', 'zero', 'zero'),
        'out:',
        ('lw', 'ra', 0x30, 'sp'),
        ('lw', 's0', 0x18, 'sp'),
        ('lw', 's1', 0x1c, 'sp'),
        ('lw', 's2', 0x20, 'sp'),
        ('lw', 's3', 0x24, 'sp'),
        ('lw', 's4', 0x28, 'sp'),
        ('lw', 's5', 0x2c, 'sp'),
        ('jr', 'ra'),
        ('addiu', 'sp', 'sp', 0x38),
    ])


PAD_SLOTS = 8                            # print_px: remembered right edges of padded fields


def fill_px(at, tmp, cache):
    """fill(a0 x, a1 x end): background from x to x end on the pen's text row (nothing in mode 3, where a
    space paints nothing either). Exact to the pixel pair: 8-px space glyphs stopped up to 7 px short of the
    limit and left the end of a longer text there. Remembered as the last glyph (vblit)."""
    hi, lo = asm.hi, asm.lo
    return asm.assemble(at, [
        ('lhu', 't0', GP_MODE, 'gp'),
        ('addiu', 't1', 'zero', 3),
        ('beq', 't0', 't1', 'none'),
        ('addiu', 'a0', 'a0', 1),
        ('addiu', 'a1', 'a1', 1),
        ('sra', 'a0', 'a0', 1),               # pairs of pixels (VRAM halfwords), rounded up
        ('sra', 'a1', 'a1', 1),
        ('slti', 'at', 'a1', LAYER_W // 2 + 1),
        ('bnez', 'at', 'clip'),
        ('slt', 'at', 'a0', 'a1'),
        ('addiu', 'a1', 'zero', LAYER_W // 2),
        ('slt', 'at', 'a0', 'a1'),
        'clip:',
        ('beqz', 'at', 'none'),
        ('lbu', 't0', GP_BG, 'gp'),
        ('addiu', 'sp', 'sp', -0x28),
        ('sw', 'ra', 0x20, 'sp'),
        ('sw', 's0', 0x18, 'sp'),
        ('sw', 's1', 0x1c, 'sp'),
        ('addu', 's0', 'a0', 'zero'),
        ('addu', 's1', 'a1', 'zero'),
        ('sll', 't1', 't0', 8),
        ('or', 't0', 't0', 't1'),
        ('sll', 't1', 't0', 16),
        ('or', 't0', 't0', 't1'),
        ('lui', 't2', hi(tmp)),
        ('addiu', 't2', 't2', lo(tmp)),
        ('lui', 't3', hi(cache)),
        ('addiu', 't3', 't3', lo(cache)),
        ('sll', 't4', 's1', 1),
        ('addiu', 't4', 't4', -16),
        ('sh', 't4', 0, 't3'),
        ('lhu', 't5', GP_Y, 'gp'),
        ('addiu', 't4', 'zero', 16),
        ('sh', 't4', 4, 't3'),
        ('sh', 't5', 2, 't3'),
        ('addiu', 't4', 'zero', 64),
        'words:',
        ('sw', 't0', 0, 't2'),
        ('sw', 't0', 8, 't3'),
        ('addiu', 't4', 't4', -1),
        ('addiu', 't2', 't2', 4),
        ('bnez', 't4', 'words'),
        ('addiu', 't3', 't3', 4),
        'chunk:',                             # 16 px at a time
        ('subu', 't0', 's1', 's0'),
        ('slti', 'at', 't0', 9),
        ('bnez', 'at', 'width'),
        ('addiu', 't1', 's0', LAYER_X),
        ('addiu', 't0', 'zero', 8),
        'width:',
        ('sh', 't1', 0x10, 'sp'),
        ('lhu', 't1', GP_Y, 'gp'),
        ('sh', 't0', 0x14, 'sp'),
        ('sh', 't1', 0x12, 'sp'),
        ('addiu', 't1', 'zero', 16),
        ('sh', 't1', 0x16, 'sp'),
        ('addu', 's0', 's0', 't0'),
        ('addiu', 'a0', 'sp', 0x10),
        ('lui', 'a1', hi(tmp)),
        ('jal', LOAD_IMAGE),
        ('addiu', 'a1', 'a1', lo(tmp)),
        ('jal', DRAW_SYNC),
        ('addu', 'a0', 'zero', 'zero'),
        ('bne', 's0', 's1', 'chunk'),
        ('nop',),
        ('lw', 'ra', 0x20, 'sp'),
        ('lw', 's0', 0x18, 'sp'),
        ('lw', 's1', 0x1c, 'sp'),
        ('addiu', 'sp', 'sp', 0x28),
        'none:',
        ('jr', 'ra'),
        ('nop',),
    ])


def print_px(at, widths, names, pads, cache, fill):
    """print_str(a0 str, a1 width in 8-px units, < 0 = no limit), cut in pixels.
    names = (expand, buffer, size) of tools/namedict.py: the string is expanded first (names
    in English, column TABs); TAB 0x1F hi lo: x = max(x + space, line start + px), the line
    start being x at the call or after a newline.
    Padded fields (pads = PAD_SLOTS x 8 bytes (x, y, right, -) + a u32 counter): a one-line string
    whose last visible byte is a space (the Japanese "%-16s" padding, e.g. the turn header's
    "name Corps  ") is blanked up to x0 + 8 px a visible byte (its Japanese field) and up to the
    right edge of the text drawn last at the same x0/y (a longer English name spilled past the
    field and the proportional padding no longer covers it), within the width limit."""
    hi, lo = asm.hi, asm.lo
    if names:
        expand, buf, cap = names
        head = [('lui', 'a1', hi(buf)),
                ('addiu', 'a1', 'a1', lo(buf)),
                ('addiu', 'a2', 'a1', cap),
                ('jal', expand),
                ('addu', 'a3', 'zero', 'zero'),
                ('addu', 's1', 'v0', 'zero')]
    else:
        head = [('addu', 's1', 'a0', 'zero')]
    if pads is None:
        count, pad = [('sw', 'zero', 0x2c, 'sp')], []
    else:
        count = [                             # 0x2c(sp) = field px (8 a visible byte) if padded, else 0
            ('addu', 't0', 'a0', 'zero'),
            ('addu', 't1', 'zero', 'zero'),   # visible bytes
            ('addu', 't2', 'zero', 'zero'),   # last visible byte was a space
            'cl:',
            ('lbu', 't3', 0, 't0'),
            ('nop',),
            ('beqz', 't3', 'cend'),
            ('addiu', 't4', 'zero', 0x1b),
            ('beq', 't3', 't4', 'cesc'),
            ('sltiu', 't4', 't3', 0x20),
            ('bnez', 't4', 'cnone'),          # newline / TAB / other control: not a field
            ('addiu', 't1', 't1', 1),
            ('xori', 't2', 't3', 0x20),
            ('sltiu', 't2', 't2', 1),
            ('b', 'cl'),
            ('addiu', 't0', 't0', 1),
            'cesc:',                          # ESC + letter (+ 1 argument byte for C/B/M)
            ('lbu', 't3', 1, 't0'),
            ('addiu', 't0', 't0', 2),
            ('beqz', 't3', 'cend'),
            ('addiu', 't4', 'zero', 0x43),
            ('beq', 't3', 't4', 'carg'),
            ('addiu', 't4', 'zero', 0x42),
            ('beq', 't3', 't4', 'carg'),
            ('addiu', 't4', 'zero', 0x4d),
            ('bne', 't3', 't4', 'cl'),
            ('nop',),
            'carg:',
            ('lbu', 't3', 0, 't0'),
            ('nop',),
            ('beqz', 't3', 'cend'),
            ('nop',),
            ('b', 'cl'),
            ('addiu', 't0', 't0', 1),
            'cnone:',
            ('addu', 't2', 'zero', 'zero'),
            'cend:',
            ('bnez', 't2', 'cpad'),
            ('sll', 't1', 't1', 3),           # (delay) padded: 8 px a visible byte
            ('addu', 't1', 'zero', 'zero'),   # not padded: 0
            'cpad:',
            ('sw', 't1', 0x2c, 'sp'),
        ]
        pad = [
            ('lw', 't0', 0x2c, 'sp'),
            ('lw', 't1', 0x30, 'sp'),         # x0
            ('beqz', 't0', 'ret'),
            ('lh', 't5', GP_Y, 'gp'),
            ('addu', 't0', 't0', 't1'),       # target = x0 + field
            ('lui', 't6', hi(pads)),
            ('addiu', 't6', 't6', lo(pads)),
            ('addiu', 't7', 't6', 8 * PAD_SLOTS),
            'pfind:',                         # a slot with the same x0, y: its right edge counts
            ('lh', 't2', 0, 't6'),
            ('lh', 't3', 2, 't6'),
            ('bne', 't2', 't1', 'pnext'),
            ('nop',),
            ('bne', 't3', 't5', 'pnext'),
            ('nop',),
            ('lh', 't3', 4, 't6'),
            ('nop',),
            ('slt', 'at', 't0', 't3'),
            ('beqz', 'at', 'pfound'),
            ('nop',),
            ('b', 'pfound'),
            ('addu', 't0', 't3', 'zero'),
            'pnext:',
            ('addiu', 't6', 't6', 8),
            ('bne', 't6', 't7', 'pfind'),
            ('nop',),
            ('lw', 't2', 0, 't7'),            # not found: the next slot round robin
            ('nop',),                         # (t7 = pads + 8 * PAD_SLOTS = the counter)
            ('addiu', 't3', 't2', 1),
            ('sw', 't3', 0, 't7'),
            ('andi', 't2', 't2', PAD_SLOTS - 1),
            ('sll', 't2', 't2', 3),
            ('lui', 't6', hi(pads)),
            ('addiu', 't6', 't6', lo(pads)),
            ('addu', 't6', 't6', 't2'),
            'pfound:',
            ('lh', 't2', GP_X, 'gp'),         # text end (may pass the field)
            ('slt', 'at', 's2', 't0'),        # target within the width limit
            ('beqz', 'at', 'plim'),
            ('nop',),
            ('addu', 't0', 's2', 'zero'),
            'plim:',
            ('slt', 'at', 't2', 't0'),        # remembered right edge = max(text end, target)
            ('addu', 't3', 't0', 'zero'),
            ('bnez', 'at', 'pkeep'),
            ('nop',),
            ('addu', 't3', 't2', 'zero'),
            'pkeep:',
            ('sh', 't1', 0, 't6'),
            ('sh', 't5', 2, 't6'),
            ('sh', 't3', 4, 't6'),
            ('sw', 't0', 0x28, 'sp'),         # target
            ('slt', 'at', 't2', 't0'),
            ('beqz', 'at', 'ret'),
            ('addu', 'a0', 't2', 'zero'),
            ('jal', fill),
            ('addu', 'a1', 't0', 'zero'),
            ('lw', 't0', 0x28, 'sp'),
            ('b', 'ret'),
            ('sh', 't0', GP_X, 'gp'),
        ]
    return asm.assemble(at, [
        ('addiu', 'sp', 'sp', -0x40),
        ('sw', 'ra', 0x24, 'sp'),
        ('sw', 's3', 0x20, 'sp'),
        ('sw', 's2', 0x1c, 'sp'),
        ('sw', 's1', 0x18, 'sp'),
        ('sw', 's0', 0x14, 'sp'),
        ('addu', 's0', 'a1', 'zero'),
    ] + [('lui', 'at', hi(cache)), ('sh', 'zero', lo(cache) + 4, 'at')] + count + head + [
        ('lh', 's3', GP_X, 'gp'),             # line start
        ('nop',),
        ('sw', 's3', 0x30, 'sp'),             # x0
        ('bltz', 's0', 'loop'),
        ('lui', 's2', 0x7fff),                # no limit
        ('sll', 't1', 's0', 3),
        ('addu', 's2', 's3', 't1'),
        'loop:',
        ('lbu', 'a0', 0, 's1'),
        ('lh', 't0', GP_STATE, 'gp'),
        ('beqz', 'a0', 'done'),
        ('sltiu', 't1', 'a0', 0x20),
        ('bnez', 't0', 'put'),                # inside a 2-byte code / escape
        ('nop',),
        ('bnez', 't1', 'ctrl'),               # control byte
        ('addiu', 't2', 'a0', -0x81),
        ('sltiu', 't1', 't2', 0x1f),
        ('bnez', 't1', 'lead'),
        ('addiu', 't2', 'a0', -0xe0),
        ('sltiu', 't1', 't2', 0x1d),
        ('bnez', 't1', 'lead'),
        ('lui', 't3', hi(widths)),
        ('addu', 't3', 't3', 'a0'),
        ('lbu', 't4', lo(widths), 't3'),
        ('b', 'check'),
        ('nop',),
        'lead:',
        ('addiu', 't4', 'zero', 16),
        'check:',
        ('lh', 't0', GP_X, 'gp'),
        ('nop',),
        ('addu', 't0', 't0', 't4'),
        ('slt', 't1', 's2', 't0'),
        ('bnez', 't1', 'cut'),
        ('nop',),
        'put:',
        ('jal', PUTC),
        ('addiu', 's1', 's1', 1),
        ('b', 'loop'),
        ('nop',),
        'ctrl:',
        ('addiu', 'at', 'zero', SOFT),        # a soft break outside a text box: a line break
        ('bne', 'a0', 'at', 'ctrl2'),
        ('nop',),
        ('addiu', 'a0', 'zero', 0x0a),
        'ctrl2:',
        ('addiu', 'at', 'zero', CELL),
        ('beq', 'a0', 'at', 'cell'),
        ('addiu', 'at', 'zero', 0x1f),
        ('beq', 'a0', 'at', 'tab'),
        ('addiu', 'at', 'zero', 0x0a),
        ('bne', 'a0', 'at', 'put'),
        ('nop',),
        ('jal', PUTC),                        # newline: the next line starts where putc puts x
        ('addiu', 's1', 's1', 1),
        ('lh', 's3', GP_X, 'gp'),
        ('b', 'loop'),
        ('nop',),
        'tab:',                               # x = max(x + space, start + px); the skipped
        ('lbu', 't0', 1, 's1'),               # pixels are painted with spaces (the Japanese
        ('lbu', 't1', 2, 's1'),               # padding did: else old text shows through)
        ('addiu', 's1', 's1', 3),
        ('addiu', 't0', 't0', -0x20),
        ('sll', 't0', 't0', 6),
        ('addiu', 't1', 't1', -0x20),
        ('or', 't0', 't0', 't1'),
        ('lh', 't2', GP_X, 'gp'),
        ('addu', 't0', 't0', 's3'),
        ('addiu', 't2', 't2', pixfont.SPACE_ADV),
        'tcmp:',
        ('slt', 'at', 't2', 't0'),
        ('beqz', 'at', 'tmax'),
        ('nop',),
        ('addu', 't2', 't0', 'zero'),
        'tmax:',
        ('sw', 't2', 0x28, 'sp'),             # the x after the tab
        ('lh', 'a0', GP_X, 'gp'),
        ('slt', 'at', 's2', 't2'),            # painted up to the limit
        ('beqz', 'at', 'tfill'),
        ('addu', 'a1', 't2', 'zero'),
        ('addu', 'a1', 's2', 'zero'),
        'tfill:',
        ('jal', fill),
        ('nop',),
        'tset:',
        ('lw', 't0', 0x28, 'sp'),
        ('b', 'loop'),
        ('sh', 't0', GP_X, 'gp'),
        'cell:',                              # table cell (tools/cells.py): as a TAB, args - 0x40,
        ('lbu', 't0', 1, 's1'),               # no space at the line start
        ('lbu', 't1', 2, 's1'),
        ('addiu', 's1', 's1', 3),
        ('addiu', 't0', 't0', -CELL_BASE),
        ('sll', 't0', 't0', 6),
        ('addiu', 't1', 't1', -CELL_BASE),
        ('or', 't0', 't0', 't1'),
        ('lh', 't2', GP_X, 'gp'),
        ('addu', 't0', 't0', 's3'),
        ('beq', 't2', 's3', 'tcmp'),
        ('nop',),
        ('b', 'tcmp'),
        ('addiu', 't2', 't2', pixfont.SPACE_ADV),
        'cut:',                               # past the limit: only the escapes still count (colours)
        ('lbu', 'a0', 0, 's1'),
        ('addiu', 't0', 'zero', 0x1b),
        ('beqz', 'a0', 'done'),
        ('nop',),
        ('beq', 'a0', 't0', 'cesc2'),
        ('addiu', 't2', 'a0', -0x81),
        ('sltiu', 't1', 't2', 0x1f),
        ('bnez', 't1', 'clead'),
        ('addiu', 't2', 'a0', -0xe0),
        ('sltiu', 't1', 't2', 0x1d),
        ('bnez', 't1', 'clead'),
        ('nop',),
        ('b', 'cut'),
        ('addiu', 's1', 's1', 1),
        'clead:',
        ('lbu', 't0', 1, 's1'),
        ('nop',),
        ('beqz', 't0', 'done'),
        ('nop',),
        ('b', 'cut'),
        ('addiu', 's1', 's1', 2),
        'cesc2:',                             # ESC and its arguments: until putc's state is 0 again
        ('jal', PUTC),
        ('addiu', 's1', 's1', 1),
        ('lh', 't0', GP_STATE, 'gp'),
        ('lbu', 'a0', 0, 's1'),
        ('beqz', 't0', 'cut'),
        ('nop',),
        ('bnez', 'a0', 'cesc2'),
        ('nop',),
        'done:',
    ] + pad + [
        'ret:',
        ('lw', 'ra', 0x24, 'sp'),
        ('lw', 's3', 0x20, 'sp'),
        ('lw', 's2', 0x1c, 'sp'),
        ('lw', 's1', 0x18, 'sp'),
        ('lw', 's0', 0x14, 'sp'),
        ('jr', 'ra'),
        ('addiu', 'sp', 'sp', 0x40),
    ])


def win_clamp(at):
    """Tail of the window size routine 0x800854d0 (entered by j from WIN_RET; its delay slot lw ra ran):
    the widest line in columns (bytes), at most WIN_COLS. The windows (0x800b583c, 0x800b4f60,
    0x800655xx) are cols*8+16 px wide, centred: English lines are longer in bytes than in px/8, a line
    over 38 bytes put the window at x < 0 (msg 4100 crashed). The box widget wraps in px at run time."""
    return asm.assemble(at, [
        ('addu', 'v0', 's0', 'zero'),
        ('sltiu', 't0', 'v0', WIN_COLS + 1),
        ('bnez', 't0', 'out'),
        ('nop',),
        ('addiu', 'v0', 'zero', WIN_COLS),
        'out:',
        ('lw', 's2', 0x20, 'sp'),
        ('lw', 's1', 0x1c, 'sp'),
        ('lw', 's0', 0x18, 'sp'),
        ('jr', 'ra'),
        ('addiu', 'sp', 'sp', 0x28),
    ])


def win_size(at, expand, buf, size, measure, fake):
    """win_size(a0 text, a1 &u16 lines, a2) -> columns: the size routine 0x800854d0 counts bytes, and a
    Japanese name (2 bytes a kanji) is wider in English: "%s was captured" lost its last word (issue #7).
    Returns the wider of its count and the text's px (names expanded, wrapped as the box will at WIN_COLS
    columns), lines the larger of both. fake = a box struct (+8 text) and a u16 + pointer for box_measure."""
    hi, lo = asm.hi, asm.lo
    return asm.assemble(at, [
        ('addiu', 'sp', 'sp', -0x30),
        ('sw', 'ra', 0x28, 'sp'),
        ('sw', 's0', 0x10, 'sp'),
        ('sw', 's1', 0x14, 'sp'),
        ('sw', 's2', 0x18, 'sp'),
        ('sw', 's3', 0x1c, 'sp'),
        ('sw', 's4', 0x20, 'sp'),
        ('addu', 's4', 'a0', 'zero'),
        ('jal', WIN_SIZE),
        ('addu', 's2', 'a1', 'zero'),
        ('andi', 's3', 'v0', 0xffff),         # columns
        ('lbu', 't0', 0, 's4'),
        ('addu', 'a0', 's4', 'zero'),
        ('beqz', 't0', 'out'),
        ('addu', 's4', 'zero', 'zero'),       # lines
        ('lui', 'a1', hi(buf)),
        ('addiu', 'a1', 'a1', lo(buf)),
        ('addiu', 'a2', 'a1', size),
        ('jal', expand),
        ('addiu', 'a3', 'zero', 1),
        ('lui', 's0', hi(fake)),
        ('addiu', 's0', 's0', lo(fake)),
        ('sw', 'v0', 8, 's0'),
        ('addu', 'a0', 'v0', 'zero'),
        'line:',
        ('addu', 's1', 'a0', 'zero'),
        ('addiu', 'a1', 's0', 12),
        ('addiu', 'a2', 's0', 16),
        ('jal', measure),
        ('addiu', 'a3', 'zero', WIN_COLS),
        ('lhu', 't0', 12, 's0'),
        ('addiu', 's4', 's4', 1),
        ('slt', 'at', 's3', 't0'),
        ('beqz', 'at', 'next'),
        ('lw', 'a0', 16, 's0'),
        ('addu', 's3', 't0', 'zero'),
        'next:',
        ('lbu', 't0', 0, 'a0'),
        ('beqz', 'v0', 'end'),
        ('nop',),
        ('bnez', 't0', 'line'),
        ('nop',),
        'end:',
        ('lhu', 't0', 0, 's2'),
        ('nop',),
        ('slt', 'at', 't0', 's4'),
        ('beqz', 'at', 'out'),
        ('nop',),
        ('sh', 's4', 0, 's2'),
        'out:',
        ('addu', 'v0', 's3', 'zero'),
        ('lw', 'ra', 0x28, 'sp'),
        ('lw', 's0', 0x10, 'sp'),
        ('lw', 's1', 0x14, 'sp'),
        ('lw', 's2', 0x18, 'sp'),
        ('lw', 's3', 0x1c, 'sp'),
        ('lw', 's4', 0x20, 'sp'),
        ('jr', 'ra'),
        ('addiu', 'sp', 'sp', 0x30),
    ])


def box_measure(at, widths, reflow, lastpx):
    """measure(a0 line, a1 &u16 columns, a2 &next, a3 width in columns) -> v0 1 = more lines.
    Caller (text box) registers: s0 box struct (+8 text), s1 copy source = a0.
    Soft breaks (SOFT, tools/text.py's build-time wrap): a line break until a line of the paragraph
    had to be wrapped here (a name or number longer than text.py guessed), then a space (the rest of
    the paragraph reflows: no orphan words). reflow = the flag word (reset at the text start and after
    a 0x0A)."""
    hi, lo = asm.hi, asm.lo
    return asm.assemble(at, [
        ('lw', 't0', 8, 's0'),
        ('lbu', 't1', 0, 'a0'),
        ('lbu', 't2', -1, 'a0'),
        ('lui', 't8', hi(reflow)),
        ('beq', 't0', 'a0', 'first'),         # first line
        ('addiu', 't9', 'zero', 0x20),
        ('beqz', 't2', 'first'),              # first line of the namedict buffer (a NUL before it)
        ('nop',),
        ('addiu', 't0', 'zero', 0x0a),
        ('beq', 't2', 't0', 'first'),         # after a newline: keep, new paragraph
        ('addiu', 't0', 'zero', SOFT),
        ('beq', 't1', 't0', 'skip'),
        ('nop',),
        ('bne', 't1', 't9', 'start'),
        ('nop',),
        'skip:',
        ('addiu', 'a0', 'a0', 1),             # wrapped at this space: skip it
        ('b', 'start'),
        ('addu', 's1', 'a0', 'zero'),
        'first:',
        ('sw', 'zero', lo(reflow), 't8'),
        'start:',
        ('lui', 't8', hi(widths)),
        ('addiu', 't8', 't8', lo(widths)),
        ('sll', 'a3', 'a3', 3),               # limit px
        ('addu', 't0', 'a0', 'zero'),         # p
        ('addu', 't1', 'zero', 'zero'),       # x
        ('addu', 't2', 'zero', 'zero'),       # last space (0 = none)
        ('addu', 't3', 'zero', 'zero'),       # x at it
        'loop:',
        ('lbu', 't4', 0, 't0'),
        ('nop',),
        ('beqz', 't4', 'end'),
        ('addiu', 't5', 'zero', 0x0a),
        ('beq', 't4', 't5', 'newline'),
        ('addiu', 't5', 'zero', 0x1b),
        ('beq', 't4', 't5', 'esc'),
        ('addiu', 't5', 'zero', 0x09),
        ('beq', 't4', 't5', 'tab'),
        ('addiu', 't5', 'zero', CELL),
        ('beq', 't4', 't5', 'cell'),
        ('addiu', 't5', 'zero', SOFT),
        ('beq', 't4', 't5', 'soft'),
        'char:',
        ('addiu', 't6', 't4', -0x81),
        ('sltiu', 't6', 't6', 0x1f),
        ('bnez', 't6', 'lead'),
        ('addiu', 't6', 't4', -0xe0),
        ('sltiu', 't6', 't6', 0x1d),
        ('bnez', 't6', 'lead'),
        ('addu', 't6', 't8', 't4'),
        ('lbu', 't7', 0, 't6'),
        ('b', 'fit'),
        ('addiu', 't5', 'zero', 1),
        'lead:',
        ('addiu', 't7', 'zero', 16),
        ('addiu', 't5', 'zero', 2),
        'fit:',
        ('addu', 't6', 't1', 't7'),
        ('slt', 't6', 'a3', 't6'),
        ('bnez', 't6', 'over'),
        ('nop',),
        ('bne', 't4', 't9', 'adv'),
        ('nop',),
        ('addu', 't2', 't0', 'zero'),
        ('addu', 't3', 't1', 'zero'),
        'adv:',
        ('addu', 't1', 't1', 't7'),
        ('b', 'loop'),
        ('addu', 't0', 't0', 't5'),
        'soft:',                              # reflowing: a space, else a line break
        ('lui', 't5', hi(reflow)),
        ('lw', 't5', lo(reflow), 't5'),
        ('nop',),
        ('beqz', 't5', 'newline'),
        ('nop',),
        ('b', 'char'),
        ('addiu', 't4', 'zero', 0x20),
        'tab:',
        ('addiu', 't1', 't1', 64),
        ('addiu', 't6', 'zero', -64),
        ('and', 't1', 't1', 't6'),
        ('b', 'loop'),
        ('addiu', 't0', 't0', 1),
        'cell:',                              # table cell: x = max(x + space, px) (x = 0: px)
        ('lbu', 't5', 1, 't0'),
        ('lbu', 't6', 2, 't0'),
        ('addiu', 't0', 't0', 3),
        ('addiu', 't5', 't5', -CELL_BASE),
        ('sll', 't5', 't5', 6),
        ('addiu', 't6', 't6', -CELL_BASE),
        ('or', 't5', 't5', 't6'),
        ('beqz', 't1', 'cmax'),
        ('nop',),
        ('addiu', 't1', 't1', pixfont.SPACE_ADV),
        'cmax:',
        ('slt', 't6', 't1', 't5'),
        ('beqz', 't6', 'loop'),
        ('nop',),
        ('b', 'loop'),
        ('addu', 't1', 't5', 'zero'),
        'esc:',                               # ESC .. C/B/M + 1 argument byte (as putc)
        ('addiu', 't0', 't0', 1),
        ('lbu', 't4', 0, 't0'),
        ('nop',),
        ('beqz', 't4', 'end'),
        ('addiu', 't6', 'zero', 0x43),
        ('beq', 't4', 't6', 'escarg'),
        ('addiu', 't6', 'zero', 0x42),
        ('beq', 't4', 't6', 'escarg'),
        ('addiu', 't6', 'zero', 0x4d),
        ('bne', 't4', 't6', 'esc'),
        ('nop',),
        'escarg:',
        ('lbu', 't4', 1, 't0'),
        ('nop',),
        ('beqz', 't4', 'end'),
        ('addiu', 't0', 't0', 1),
        ('b', 'loop'),
        ('addiu', 't0', 't0', 1),
        'over:',
        ('lui', 't5', hi(reflow)),            # wrapped here: soft breaks are spaces from now on
        ('addiu', 't6', 'zero', 1),
        ('sw', 't6', lo(reflow), 't5'),
        ('beq', 't4', 't9', 'ret1'),          # the space itself does not fit: break here
        ('nop',),
        ('beqz', 't2', 'ret1'),               # no space: break before this character
        ('nop',),
        ('addu', 't0', 't2', 'zero'),
        ('b', 'ret1'),
        ('addu', 't1', 't3', 'zero'),
        'newline:',
        ('addiu', 't0', 't0', 1),
        'ret1:',
        ('b', 'out'),
        ('addiu', 'v0', 'zero', 1),
        'end:',
        ('addu', 'v0', 'zero', 'zero'),
        'out:',
        ('lui', 't5', hi(lastpx)),            # the line's px for box_copy's alignment
        ('sw', 't1', lo(lastpx), 't5'),
        ('addiu', 't1', 't1', 7),
        ('srl', 't1', 't1', 3),
        ('sh', 't1', 0, 'a1'),
        ('jr', 'ra'),
        ('sw', 't0', 0, 'a2'),
    ])


def box_copy(at, lastpx, wtab):
    """The box's line copy (a0 dst, a1 src, a2 n; caller: s0 box struct, its cols u16 at 0x11c(sp)):
    a soft break inside the line (reflowed) -> space, one ending it -> 0x0A (as the hard breaks:
    print_px moves to the next line). Right / centred boxes (flags +0xe & 3 = 1 / 2) align in px, not
    in 8-px cells: a CELL code (x0 + (w*8 - px) [/ 2]) starts the line and the caller's cols = w (its
    cell padding 0). Writes the terminator (the caller's sb zero at dst + n is a nop: BOX_TERM)."""
    hi, lo = asm.hi, asm.lo
    return asm.assemble(at, [
        ('lbu', 't0', 0xe, 's0'),
        ('lb', 't1', 2, 's0'),                # w (cells)
        ('andi', 't0', 't0', 3),
        ('beqz', 't0', 'loop'),
        ('addiu', 't2', 'zero', 3),
        ('beq', 't0', 't2', 'loop'),
        ('lui', 't3', hi(lastpx)),
        ('lw', 't3', lo(lastpx), 't3'),
        ('sll', 't4', 't1', 3),
        ('subu', 't4', 't4', 't3'),           # w*8 - px
        ('addiu', 't2', 'zero', 2),
        ('bne', 't0', 't2', 'right'),
        ('nop',),
        ('b', 'place'),
        ('sra', 't4', 't4', 1),
        'right:',                             # a glyph blit fills 8 px: keep the last glyph's
        ('blez', 'a2', 'place'),              # blank tail inside the box (a digit's 2 px erased
        ('addu', 't5', 'a1', 'a2'),           # the "/" right of a list footer's "Pg. 2/ 6"
        ('lbu', 't5', -1, 't5'),              # page number)
        ('nop',),
        ('addiu', 't6', 't5', -0x20),         # ASCII 0x20-0x7f only
        ('sltiu', 't6', 't6', 0x60),
        ('beqz', 't6', 'place'),
        ('lui', 't6', hi(wtab)),
        ('addu', 't6', 't6', 't5'),
        ('lbu', 't6', lo(wtab), 't6'),
        ('nop',),
        ('addiu', 't6', 't6', -8),            # width - 8 (< 0: the blank tail)
        ('blez', 't6', 'tail'),
        ('nop',),
        ('addu', 't6', 'zero', 'zero'),
        'tail:',
        ('addu', 't4', 't4', 't6'),
        'place:',
        ('blez', 't4', 'loop'),
        ('addiu', 't2', 'zero', CELL),
        ('sb', 't2', 0, 'a0'),
        ('srl', 't2', 't4', 6),
        ('addiu', 't2', 't2', CELL_BASE),
        ('sb', 't2', 1, 'a0'),
        ('andi', 't2', 't4', 63),
        ('addiu', 't2', 't2', CELL_BASE),
        ('sb', 't2', 2, 'a0'),
        ('addiu', 'a0', 'a0', 3),
        ('sh', 't1', 0x11c, 'sp'),            # caller's cols = w: no cell padding
        'loop:',
        ('blez', 'a2', 'out'),
        ('addiu', 'a2', 'a2', -1),
        ('lbu', 't0', 0, 'a1'),
        ('addiu', 'a1', 'a1', 1),
        ('addiu', 't1', 'zero', SOFT),
        ('bne', 't0', 't1', 'put'),
        ('nop',),
        ('bnez', 'a2', 'put'),                # inside the line: a space
        ('addiu', 't0', 'zero', 0x20),
        ('addiu', 't0', 'zero', 0x0a),        # its last byte: a line break
        'put:',
        ('sb', 't0', 0, 'a0'),
        ('b', 'loop'),
        ('addiu', 'a0', 'a0', 1),
        'out:',                               # single-line left-aligned box (header, label):
        ('lbu', 't0', 0xe, 's0'),             # a CELL to its right edge - 8 px paints blanks
        ('lb', 't1', 3, 's0'),                # after the text (a longer text drawn there
        ('andi', 't0', 't0', 3),              # before left its tail: "Tactics s")
        ('bnez', 't0', 'term'),
        ('addiu', 't2', 'zero', 2),
        ('bne', 't1', 't2', 'term'),
        ('lbu', 't3', -1, 'a0'),
        ('addiu', 't2', 'zero', 0x0a),
        ('beq', 't3', 't2', 'term'),
        ('lb', 't1', 2, 's0'),                # w (cells)
        ('nop',),
        ('sll', 't1', 't1', 3),
        ('addiu', 't1', 't1', -8),
        ('blez', 't1', 'term'),
        ('addiu', 't2', 'zero', CELL),
        ('sb', 't2', 0, 'a0'),
        ('srl', 't2', 't1', 6),
        ('addiu', 't2', 't2', CELL_BASE),
        ('sb', 't2', 1, 'a0'),
        ('andi', 't2', 't1', 63),
        ('addiu', 't2', 't2', CELL_BASE),
        ('sb', 't2', 2, 'a0'),
        ('addiu', 'a0', 'a0', 3),
        'term:',
        ('jr', 'ra'),
        ('sb', 'zero', 0, 'a0'),
    ])


def widths():
    g = pixfont.glyphs()
    w = bytearray(g[chr(c)][1] if c in ASCII else DEFAULT_W for c in range(256))
    for ch, c in pixfont.EXTRA.items():
        w[c] = g[ch][1]
    return bytes(w)


def apply(exe, heap, names=None):
    """Patch the program (bytearray) in place, code and tables in the kanji.Heap.
    names: (expand, buffer, size) of tools/namedict.apply for print_px."""
    assert word(exe, PUTC_HALF) == 0x87842504 and word(exe, PUTC_STORE) == 0xa7822504
    assert word(exe, PUTC_HALF + 8) == jal(DRAW_CHAR)
    assert word(exe, CALL_T) == jal(BLIT_T) and word(exe, CALL_O) == jal(BLIT_O)
    assert word(exe, PRINT_STR) == 0x27bdffe0 and word(exe, BOX_MEASURE_CALL) == jal(MEASURE)
    assert word(exe, 0x800c27c4) == 0x02202821     # move a1, s1 (copy source) after the call
    assert word(exe, CURSOR_CELL_ROUND) == 0x04410002 and word(exe, CURSOR_CELL_ROUND + 8) == 0x24420007
    g = pixfont.glyphs()
    for c in ASCII:
        put(exe, HALF_FONT + 16 * c, g[chr(c)][0])
    for ch, c in pixfont.EXTRA.items():
        put(exe, HALF_FONT + 16 * c, g[ch][0])
    wtab = heap.put(widths())
    tmp = heap.alloc(TMP_SIZE)
    half = heap.code(half_char, wtab)
    cache = heap.alloc(8 + 16 * 16)
    put(exe, cache, bytes(8))
    blit = heap.code(vblit, tmp, cache)
    code = asm.assemble(PUTC_HALF, [
        ('lh', 'a0', GP_X, 'gp'),
        ('lh', 'a1', GP_Y, 'gp'),
        ('jal', half),
        ('andi', 'a2', 'a3', 0xff),
    ])
    put(exe, PUTC_HALF, code + bytes(PUTC_STORE - PUTC_HALF - len(code)))
    put(exe, CALL_O, struct.pack('<I', jal(blit)))
    put(exe, CALL_T, struct.pack('<I', jal(blit + 8)))
    pads = heap.alloc(8 * PAD_SLOTS + 4)
    put(exe, pads, bytes(8 * PAD_SLOTS + 4))
    pstr = heap.code(print_px, wtab, names, pads, cache, heap.code(fill_px, tmp, cache))
    put(exe, PRINT_STR, asm.assemble(PRINT_STR, [('j', pstr), ('nop',)]))
    reflow = heap.alloc(4)
    put(exe, reflow, bytes(4))
    lastpx = heap.alloc(4)
    put(exe, lastpx, bytes(4))
    measure = heap.code(box_measure, wtab, reflow, lastpx)
    put(exe, BOX_MEASURE_CALL, struct.pack('<I', jal(measure)))
    soft_slot = EXPAND_CTRL + 4 * (SOFT - 1)       # the expander copies soft breaks (as 08-0A)
    assert word(exe, soft_slot) == EXPAND_DROP and word(exe, soft_slot - 4 * 3) == EXPAND_EMIT
    put(exe, soft_slot, struct.pack('<I', EXPAND_EMIT))
    assert word(exe, BOX_COPY_CALL) == jal(MEMCPY)
    put(exe, BOX_COPY_CALL, struct.pack('<I', jal(heap.code(box_copy, lastpx, wtab))))
    assert word(exe, BOX_TERM) == 0xa0400000        # sb zero, (v0): box_copy terminates the line
    put(exe, BOX_TERM, bytes(4))
    assert tuple(word(exe, LINE_END + 4 * i) for i in range(5)) == LINE_END_ORIG
    put(exe, LINE_END, asm.assemble(LINE_END, [     # window line measure: a line ends at 0x0A-0x0D
        ('lbu', 'a0', 0, 's0'),                    # (0x0B/0x0C never occur); the loop reads v1;
        ('lbu', 'v1', 0, 's0'),                    # the delay slot is the exit's first instruction
        ('addiu', 'v0', 'a0', -0x0a),              # (move v0, s0)
        ('sltiu', 'v0', 'v0', 4),
        ('beqz', 'v0', 0x80085434),
    ]))
    assert [word(exe, WIN_RET + 4 * i) for i in range(7)] == [
        0x02001021, 0x8fbf0024, 0x8fb20020, 0x8fb1001c, 0x8fb00018, 0x27bd0028, 0x03e00008]
    put(exe, WIN_RET, asm.assemble(WIN_RET, [('j', heap.code(win_clamp))]))
    if names:
        stub = heap.code(win_size, *names, measure, heap.alloc(20))
        for va in WIN_CALLS:
            assert word(exe, va) == jal(WIN_SIZE)
            put(exe, va, struct.pack('<I', jal(stub)))
    put(exe, CURSOR_CELL_ROUND, bytes(4))
    heap.widths = wtab


if __name__ == '__main__':
    import kanji
    exe = bytearray(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                      'extract', 'SLPS_009.80'), 'rb').read())
    heap = kanji.apply(exe)
    apply(exe, heap)
    print('heap: %d of %d bytes used' % heap.used())
