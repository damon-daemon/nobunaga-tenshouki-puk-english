"""Column tables (officer lists, castle lists, ...) laid out in pixels (notes/phase6_emu.md).

The game has 6 copies of one list code (e.g. Dom. -> Cultiv. officer list 0x8009b620..). A row is
built cell by cell: cell(a0 column id, a1 width in bytes, a2 cell index, a3 row, stack arg) formats
the value (sprintf into 13-byte slots 0x8015e188 + 13 * cell), pads it with spaces to the cell
width (left- or right-aligned, by column id) in a stack buffer and memcpy's it to the row slot
0x801909d0 + 23 * row + column (a gp halfword per list copy: the bytes written so far); the row
box (0x8009b824: widget 0x53 + row, w = those bytes, text = the row slot) draws it. At 8 px a
byte this kept the columns; with the proportional font the space padding shrinks and the cells
drift left ("53 126   BDaimyo ---" under POL/PolT/PolL/Rank/Merit).

Here: the row slots move to free RAM with a 64-byte stride (the row * 23 multiply -> << 6, the
base address in both sites of each copy), and the cell memcpy calls cell_put(a0 dst, a1 padded
cell, a2 width): it takes the cell's whole text (its sprintf output, remembered by sprintf_rec:
the padded copy is cut at the Japanese width), strips the padding, measures the rest (VWF width table) and appends
CELL 0x1E, 0x40 + (px >> 6), 0x40 + (px & 63) + the text to the row (NUL-terminated; column 0
starts the row afresh): px = column * 8 (left-aligned) or (column + width) * 8 - text px
(right-aligned: leading padding, or a digit first). print_px and box_measure (tools/vwf.py) move
x to max(x + a space, line start + px) at a CELL (no space at the line start). The argument bytes
are never spaces, digits or lead bytes, so namedict's column guesses leave the row alone.
"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(__file__))
import asm, pixfont, vwf
from asm import hi, lo

EXE_BASE = 0x80010000 - 0x800
CELL, CELL_BASE = vwf.CELL, vwf.CELL_BASE
ROW_BASE = 0x801909d0
ROWS, STRIDE = 16, 64                    # 8 visible rows (y 5..19 step 2); room to spare
MEMCPY, SPRINTF = 0x800f4c48, 0x800e7ca4
SPRINTF_SITES = (0x8009b688, 0x800a04b0, 0x800a5668, 0x800ad9c0, 0x800b3354, 0x800bab90)  # "%s" -> cell
STRIDE23 = (0x00022040, 0x00822021, 0x000420c0, 0x00822023)   # a0 = v0 * 23
STRIDE23_ROW = (0x00111040, 0x00511021, 0x000210c0, 0x00511023)  # v0 = s1 * 23
LUI, ADDIU = 0x3c038019, 0x246309d0      # v1 = 0x801909d0
# (memcpy site = the addiu of the row base) per list copy; the row box site follows it
CELL_SITES = (0x8009b7dc, 0x800a0604, 0x800a57bc, 0x800adb30, 0x800b34a8, 0x800bace4)
ROW_SITES = (0x8009b89c, 0x800a06c4, 0x800a587c, 0x800adbf4, 0x800b3568, 0x800bada4)


def word(exe, va):
    return struct.unpack_from('<I', exe, va - EXE_BASE)[0]


def put_words(exe, va, *ws):
    struct.pack_into('<%dI' % len(ws), exe, va - EXE_BASE, *ws)


def sprintf_rec(at, last):
    """The cell's sprintf: remember its output (the whole text; the padded copy is cut at the
    Japanese width)."""
    return asm.assemble(at, [
        ('lui', 'at', hi(last)),
        ('j', SPRINTF),
        ('sw', 'a0', lo(last), 'at'),
    ])


def cell_put(at, base, widths, last):
    return asm.assemble(at, [
        ('lui', 't9', hi(base)),
        ('addiu', 't9', 't9', lo(base)),
        ('subu', 't0', 'a0', 't9'),
        ('sltiu', 'at', 't0', ROWS * STRIDE),
        ('beqz', 'at', 'ret'),
        ('andi', 't1', 't0', STRIDE - 1),     # (delay) column in bytes
        ('subu', 't0', 't0', 't1'),
        ('addu', 't0', 't0', 't9'),           # row slot
        ('bnez', 't1', 'find'),
        ('addu', 't2', 't0', 'zero'),         # p
        ('b', 'trim'),
        ('sb', 'zero', 0, 't0'),              # column 0: a new row
        'find:',                              # p = end of the row so far
        ('lbu', 't3', 0, 't2'),
        ('nop',),
        ('bnez', 't3', 'find'),
        ('addiu', 't2', 't2', 1),
        ('addiu', 't2', 't2', -1),
        'trim:',
        ('addu', 't3', 'a1', 'zero'),         # s
        ('addu', 't4', 'a1', 'a2'),           # e
        ('addiu', 't8', 'zero', 0x20),
        'lead:',
        ('beq', 't3', 't4', 'ret'),           # all padding: an empty cell
        ('nop',),
        ('lbu', 't5', 0, 't3'),
        ('nop',),
        ('bne', 't5', 't8', 'tail'),
        ('nop',),
        ('b', 'lead'),
        ('addiu', 't3', 't3', 1),
        'tail:',
        ('lbu', 't5', -1, 't4'),
        ('nop',),
        ('bne', 't5', 't8', 'trimmed'),
        ('nop',),
        ('b', 'tail'),
        ('addiu', 't4', 't4', -1),
        'trimmed:',
        ('subu', 't6', 't3', 'a1'),
        ('sltu', 't6', 'zero', 't6'),         # leading padding: right-aligned
        ('lbu', 't5', 0, 't3'),
        ('nop',),
        ('addiu', 't5', 't5', -0x30),
        ('sltiu', 't5', 't5', 10),
        ('or', 't6', 't6', 't5'),             # or a digit first (a number filling its cell)
        ('lui', 't3', hi(last)),              # the text: the whole sprintf output, trimmed
        ('lw', 't3', lo(last), 't3'),
        ('nop',),
        ('addu', 't4', 't3', 'zero'),
        'slen:',
        ('lbu', 't5', 0, 't4'),
        ('nop',),
        ('bnez', 't5', 'slen'),
        ('addiu', 't4', 't4', 1),
        ('addiu', 't4', 't4', -1),
        'lead2:',
        ('beq', 't3', 't4', 'ret'),
        ('nop',),
        ('lbu', 't5', 0, 't3'),
        ('nop',),
        ('bne', 't5', 't8', 'tail2'),
        ('nop',),
        ('b', 'lead2'),
        ('addiu', 't3', 't3', 1),
        'tail2:',
        ('lbu', 't5', -1, 't4'),
        ('nop',),
        ('bne', 't5', 't8', 'text'),
        ('nop',),
        ('b', 'tail2'),
        ('addiu', 't4', 't4', -1),
        'text:',
        ('lui', 't9', hi(widths)),
        ('addiu', 't9', 't9', lo(widths)),
        ('addu', 't7', 'zero', 'zero'),       # px
        ('addu', 't5', 't3', 'zero'),
        'meas:',
        ('sltu', 'at', 't5', 't4'),
        ('beqz', 'at', 'measd'),
        ('nop',),
        ('lbu', 'a3', 0, 't5'),
        ('nop',),
        ('addiu', 'at', 'a3', -0x81),
        ('sltiu', 'at', 'at', 0x1f),
        ('bnez', 'at', 'mlead'),
        ('addiu', 'at', 'a3', -0xe0),
        ('sltiu', 'at', 'at', 0x1d),
        ('bnez', 'at', 'mlead'),
        ('addu', 'at', 't9', 'a3'),
        ('lbu', 'at', 0, 'at'),
        ('addiu', 't5', 't5', 1),
        ('b', 'meas'),
        ('addu', 't7', 't7', 'at'),
        'mlead:',
        ('addiu', 't7', 't7', 16),
        ('b', 'meas'),
        ('addiu', 't5', 't5', 2),
        'measd:',
        ('beqz', 't6', 'room'),
        ('sll', 't5', 't1', 3),               # (delay) left: column * 8
        ('addu', 't5', 't1', 'a2'),
        ('sll', 't5', 't5', 3),
        ('subu', 't5', 't5', 't7'),
        ('addiu', 't5', 't5', -1),            # glyph ink ends on its advance (blank column left,
        ('bgez', 't5', 'room'),               # pixfont): 1 px gap to the next cell
        ('nop',),
        ('addu', 't5', 'zero', 'zero'),
        'room:',                              # p + 3 + n + 1 <= slot + STRIDE, else cut n
        ('addiu', 't7', 't0', STRIDE - 4),
        ('subu', 't7', 't7', 't2'),           # bytes of text that fit
        ('blez', 't7', 'ret'),
        ('subu', 'at', 't4', 't3'),
        ('slt', 'at', 't7', 'at'),
        ('beqz', 'at', 'emit'),
        ('nop',),
        ('addu', 't4', 't3', 't7'),
        'emit:',
        ('addiu', 'at', 'zero', CELL),
        ('sb', 'at', 0, 't2'),
        ('srl', 'at', 't5', 6),
        ('addiu', 'at', 'at', CELL_BASE),
        ('sb', 'at', 1, 't2'),
        ('andi', 'at', 't5', 63),
        ('addiu', 'at', 'at', CELL_BASE),
        ('sb', 'at', 2, 't2'),
        ('addiu', 't2', 't2', 3),
        'copy:',
        ('sltu', 'at', 't3', 't4'),
        ('beqz', 'at', 'end'),
        ('nop',),
        ('lbu', 'at', 0, 't3'),
        ('addiu', 't3', 't3', 1),
        ('sb', 'at', 0, 't2'),
        ('b', 'copy'),
        ('addiu', 't2', 't2', 1),
        'end:',
        ('sb', 'zero', 0, 't2'),
        'ret:',
        ('jr', 'ra'),
        ('nop',),
    ])


def apply(exe, heap):
    """After vwf.apply (heap.widths). Returns the number of patched sites."""
    base = heap.alloc(ROWS * STRIDE, align=STRIDE)
    exe[base - EXE_BASE:base - EXE_BASE + ROWS * STRIDE] = bytes(ROWS * STRIDE)
    last = heap.alloc(4)
    exe[last - EXE_BASE:last - EXE_BASE + 4] = bytes(4)
    fn = heap.code(cell_put, base, heap.widths, last)
    rec = heap.code(sprintf_rec, last)
    jal = lambda t: 0x0c000000 | (t >> 2) & 0x3ffffff
    newbase = asm.assemble(0, [('lui', 'v1', hi(base)), ('addiu', 'v1', 'v1', lo(base))])
    lui_new, addiu_new = struct.unpack('<2I', newbase)
    for site in CELL_SITES:
        assert tuple(word(exe, site - 0x18 + 4 * k) for k in range(4)) == STRIDE23, hex(site)
        assert word(exe, site - 4) == LUI and word(exe, site) == ADDIU and word(exe, site + 8) == jal(MEMCPY)
        put_words(exe, site - 0x18, 0x00022180, 0, 0, 0)          # sll a0, v0, 6
        put_words(exe, site - 4, lui_new, addiu_new)
        put_words(exe, site + 8, jal(fn))
    for site in SPRINTF_SITES:
        assert word(exe, site) == jal(SPRINTF), hex(site)
        put_words(exe, site, jal(rec))
    for site in ROW_SITES:
        assert tuple(word(exe, site - 0x14 + 4 * k) for k in range(4)) == STRIDE23_ROW, hex(site)
        assert word(exe, site - 4) == LUI and word(exe, site) == ADDIU
        put_words(exe, site - 0x14, 0x00111180, 0, 0, 0)          # sll v0, s1, 6
        put_words(exe, site - 4, lui_new, addiu_new)
    return len(CELL_SITES) + len(ROW_SITES)
