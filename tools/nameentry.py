"""Latin letters in the name entry screen (notes/phase6_emu.md "Session 17").

One screen (0x800e6054, name buffer 0x801602e8, length gp+0x2598, max bytes gp+0x259c) is used by
Rename Castle, Edit/Create Officer and Edit Princess. Modes (gp+0x2584): 0 = kanji reading index
(the opening mode), 1 = hiragana, 2 = katakana, 3 = kanji list. A grid page is 5 rows of 10 cells
copied from row tables (katakana rows: pointer table 0x80140724, 10 rows = 2 pages, 20 bytes each)
into a display buffer 0x801602fc ("XX " per cell, 31 bytes a row); append 0x800e5bc4 (a0 = col,
a1 = row 1-5) copies the cell's 2 bytes from there; blank cells are two ASCII spaces.

  - the katakana grid becomes full-width A-Z ' - . _ (= space) and 0-9 (Shift-JIS cells, drawn by the
    BIOS kanji path at the grid's 16 px), one page; the tab reads "ABC" (tl/progstr), the screen
    opens on it (mode 2 instead of 0);
  - append goes through nm_append: a Latin cell is stored as one ASCII byte, upper case at the
    start and after a space, lower case otherwise ("Tokuyama"); other cells keep the original
    2-byte append but only when both bytes fit (the caller checked len < max only); blank cells
    are refused (they appended two spaces);
  - the person name function 0x80020924 (family + given, strcat into a 17-byte buffer) puts a space
    between the parts when either starts with an ASCII byte (player-typed Latin names: "Mori Ken";
    the game's own names are Shift-JIS, the dictionary spaces them);
  - backspace goes through nm_bs: a last 1-byte character is cut alone, otherwise the original
    routine (2 bytes, or 6 for its 0xEC gaiji case).
"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(__file__))
import asm
from asm import hi, lo

EXE_BASE = 0x80010000 - 0x800
NAME, CELLS = 0x801602e8, 0x801602fc
LEN, MAX = 0x2598, 0x259c                       # gp offsets (u16)
APPEND, BS, REDRAW = 0x800e5bc4, 0x800e5c6c, 0x800e5320
APPEND_CALL, BS_CALL = 0x800e64a8, 0x800e6410
INIT_MODE = 0x800e60f0                          # move a0, zero -> addiu a0, zero, 2
KATA_DRAW, DRAW_GRID, DRAW_DONE = 0x800e5970, 0x800e5604, 0x800e59ac
KATA_ROWS = 0x80140724
NAME_MAN, NAME_REC, NAME_CAT = 0x80020990, 0x800207b8, 0x800209a0   # jal rec; move a0, s0 / jal strcat
STRCAT = 0x800e6dac
ROW_TABLES = ((0x801406e8, 5), (0x801406fc, 10), (KATA_ROWS, 10))   # reading index, hiragana, katakana
# The display rows are "XX " per cell, blank cells "  ": the VWF draws ASCII spaces narrow, so the
# cells drifted off the cursor's 24-px pitch. Byte 0x7F (blank glyph, 8-px advance in the vwf width
# table) -> separator and blank cells: the grid drawer, the kanji list drawer and the cursor's
# three blank-cell tests.
BLANK = 0x7f
BLANK_IMM = {0x800e5624: 0x240a0020, 0x800e5564: 0x24070020, 0x800e5e40: 0x24060020,
             0x800e5eb8: 0x24060020, 0x800e6034: 0x38420020}
GRID = ['ＡＢＣＤＥＦＧＨＩＪ', 'ＫＬＭＮＯＰＱＲＳＴ', 'ＵＶＷＸＹＺ’－．＿', '', '０１２３４５６７８９']
PUNCT = {0x51: 0x20, 0x66: 0x27, 0x7c: 0x2d, 0x44: 0x2e}      # 81xx: ＿ ’ － ．
ORIG = {NAME_MAN: 0x0c0081ee, NAME_MAN + 4: 0x02002021, INIT_MODE: 0x00002021, KATA_DRAW: 0x3c048014, KATA_DRAW + 4: 0x24840724,
        APPEND_CALL: 0x0c0396f1, BS_CALL: 0x0c03971b}


def nm_append(at):
    return asm.assemble(at, [
        ('addiu', 't0', 'a1', -1),
        ('sll', 't1', 't0', 5),
        ('subu', 't1', 't1', 't0'),           # (row - 1) * 31
        ('sll', 't2', 'a0', 1),
        ('addu', 't2', 't2', 'a0'),           # col * 3
        ('addu', 't1', 't1', 't2'),
        ('lui', 't0', hi(CELLS)),
        ('addiu', 't0', 't0', lo(CELLS)),
        ('addu', 't0', 't0', 't1'),
        ('lbu', 't2', 0, 't0'),
        ('lbu', 't3', 1, 't0'),
        ('lhu', 't4', LEN, 'gp'),
        ('lhu', 't5', MAX, 'gp'),
        ('addiu', 'at', 'zero', BLANK),
        ('beq', 't2', 'at', 'done'),          # blank cell
        ('addiu', 't6', 'zero', 99),          # t6 = letter index (99: not a letter)
        ('addiu', 'at', 'zero', 0x82),
        ('bne', 't2', 'at', 'sym'),
        ('addiu', 't7', 't3', -0x60),         # Ａ-Ｚ 8260-8279
        ('sltiu', 'at', 't7', 26),
        ('beqz', 'at', 'digit'),
        ('nop',),
        ('addu', 't6', 't7', 'zero'),
        ('b', 'one'),
        ('addiu', 't2', 't7', 0x41),
        'digit:',
        ('addiu', 't7', 't3', -0x4f),         # ０-９ 824f-8258
        ('sltiu', 'at', 't7', 10),
        ('beqz', 'at', 'two'),
        ('nop',),
        ('b', 'one'),
        ('addiu', 't2', 't7', 0x30),
        'sym:',
        ('addiu', 'at', 'zero', 0x81),
        ('bne', 't2', 'at', 'two'),
    ] + [x for k, v in PUNCT.items() for x in [
        ('addiu', 'at', 'zero', k),
        ('beq', 't3', 'at', 'one'),
        ('addiu', 't2', 'zero', v)]] + [
        'two:',                               # other 2-byte cell: the original append if both fit
        ('addiu', 't6', 't4', 2),
        ('slt', 'at', 't5', 't6'),
        ('bnez', 'at', 'done'),
        ('nop',),
        ('j', APPEND),
        ('nop',),
        'one:',
        ('sltiu', 'at', 't6', 26),
        ('beqz', 'at', 'put'),
        ('lui', 't7', hi(NAME)),
        ('beqz', 't4', 'put'),                # upper case first and after a space
        ('addiu', 't7', 't7', lo(NAME)),
        ('addu', 't7', 't7', 't4'),
        ('lbu', 't7', -1, 't7'),
        ('addiu', 'at', 'zero', 0x20),
        ('beq', 't7', 'at', 'put'),
        ('nop',),
        ('ori', 't2', 't2', 0x20),
        'put:',
        ('slt', 'at', 't4', 't5'),
        ('beqz', 'at', 'done'),
        ('lui', 't7', hi(NAME)),
        ('addiu', 't7', 't7', lo(NAME)),
        ('addu', 't7', 't7', 't4'),
        ('sb', 't2', 0, 't7'),
        ('sb', 'zero', 1, 't7'),
        ('addiu', 't4', 't4', 1),
        ('j', REDRAW),
        ('sh', 't4', LEN, 'gp'),
        'done:',
        ('jr', 'ra'),
        ('nop',),
    ])


def nm_bs(at):
    return asm.assemble(at, [
        ('lhu', 't4', LEN, 'gp'),
        ('lui', 'a1', hi(NAME)),
        ('addiu', 'a1', 'a1', lo(NAME)),
        ('addu', 't0', 'zero', 'zero'),
        'loop:',
        ('addu', 't1', 't0', 'zero'),         # start of the last character
        ('addu', 't2', 'a1', 't0'),
        ('lbu', 't2', 0, 't2'),
        ('addiu', 't0', 't0', 1),
        ('addiu', 't3', 't2', -0x81),         # Shift-JIS lead byte: 81-9f, e0-fc
        ('sltiu', 'at', 't3', 0x1f),
        ('bnez', 'at', 'lead'),
        ('addiu', 't3', 't2', -0xe0),
        ('sltiu', 'at', 't3', 0x1d),
        ('beqz', 'at', 'next'),
        ('nop',),
        'lead:',
        ('addiu', 't0', 't0', 1),
        'next:',
        ('slt', 'at', 't0', 't4'),
        ('bnez', 'at', 'loop'),
        ('subu', 't3', 't4', 't1'),
        ('addiu', 'at', 'zero', 1),
        ('bne', 't3', 'at', 'orig'),
        ('addu', 't2', 'a1', 't1'),
        ('sb', 'zero', 0, 't2'),
        ('j', REDRAW),
        ('sh', 't1', LEN, 'gp'),
        'orig:',
        ('j', BS),
        ('nop',),
    ])


def kata_draw(at):
    """The katakana branch of the mode switch: page 1 of 1."""
    return asm.assemble(at, [
        ('lui', 'a0', hi(KATA_ROWS)),
        ('addiu', 'a0', 'a0', lo(KATA_ROWS)),
        ('addiu', 'a1', 'zero', 1),
        ('jal', DRAW_GRID),
        ('addiu', 'a2', 'zero', 1),
        ('j', DRAW_DONE),
        ('nop',),
    ])


def name_space(at, space):
    """Man branch of the name function: v0 = name record (family [7], given [7]), s1 = buffer
    holding the family name; s0 (person id) is free here."""
    return asm.assemble(at, [
        ('jal', NAME_REC),
        ('addu', 'a0', 's0', 'zero'),
        ('addu', 's0', 'v0', 'zero'),
        ('lbu', 't0', 0, 'v0'),
        ('lbu', 't1', 7, 'v0'),
        ('beqz', 't0', 'cat'),
        ('nop',),
        ('beqz', 't1', 'cat'),
        ('sltiu', 't0', 't0', 0x80),
        ('sltiu', 't1', 't1', 0x80),
        ('or', 't0', 't0', 't1'),
        ('beqz', 't0', 'cat'),
        ('addu', 'a0', 's1', 'zero'),
        ('lui', 'a1', hi(space)),
        ('jal', STRCAT),
        ('addiu', 'a1', 'a1', lo(space)),
        'cat:',
        ('addu', 'a0', 's1', 'zero'),
        ('j', NAME_CAT),
        ('addiu', 'a1', 's0', 7),
    ])


def _word(exe, va):
    return struct.unpack_from('<I', exe, va - EXE_BASE)[0]


def _put(exe, va, data):
    exe[va - EXE_BASE:va - EXE_BASE + len(data)] = data


def apply(exe, heap):
    """Patch the program (bytearray) in place; code in the free RAM (kanji.Heap)."""
    for va, w in list(ORIG.items()) + list(BLANK_IMM.items()):
        assert _word(exe, va) == w, 'nameentry %08x' % va
    for i, row in enumerate(GRID):
        b = row.encode('cp932')
        assert len(b) % 2 == 0 and len(b) <= 20
        _put(exe, _word(exe, KATA_ROWS + 4 * i), b.ljust(20, b' '))
    for table, n in ROW_TABLES:
        for i in range(n):
            va = _word(exe, table + 4 * i)
            o = va - EXE_BASE
            row = bytearray(exe[o:o + 20])
            for c in range(0, 20, 2):
                if row[c:c + 2] == b'  ':
                    row[c:c + 2] = bytes([BLANK, BLANK])
            _put(exe, va, bytes(row))
    for va, w in BLANK_IMM.items():
        _put(exe, va, struct.pack('<I', (w & ~0xffff) | BLANK))
    app, bs, kd = heap.code(nm_append), heap.code(nm_bs), heap.code(kata_draw)
    ns = heap.code(name_space, heap.put(b' \0'))
    _put(exe, NAME_MAN, asm.assemble(NAME_MAN, [('j', ns), ('nop',)]))
    _put(exe, APPEND_CALL, asm.assemble(APPEND_CALL, [('jal', app)]))
    _put(exe, BS_CALL, asm.assemble(BS_CALL, [('jal', bs)]))
    _put(exe, KATA_DRAW, asm.assemble(KATA_DRAW, [('j', kd), ('nop',)]))
    _put(exe, INIT_MODE, asm.assemble(INIT_MODE, [('addiu', 'a0', 'zero', 2)]))
    return len(GRID)
