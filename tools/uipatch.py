"""Byte pokes into the program's Japanese screen layouts (checked against the clean program).
build.py applies them to the EXE image.

Layout records (16 bytes, e.g. the castle panel table 0x80142380..): u32 kind (0 = field, 1 = text
box), u8 x, y, w, h (8-px cells, relative to the panel), u32 style, u32 text pointer. A text record
is drawn by the box widget 0x800c2728, which word-wraps (tools/vwf.py box_measure) at w cells: a
label wider than its box loses its tail ("Gold" in a 2-cell box -> "Gol"). Widen only into room
seen free in the emulator.
"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(__file__))
import asm, pixfont

EXE_BASE = 0x80010000 - 0x800

# (va, clean bytes, new bytes, why)
LAYOUT = [
    # clan panel (own turn, under the map; table 0x80142e40.., the panel origin (2, 16) is added at
    # run time): 金/米 labels in 2-cell boxes centred in 4-cell buttons -> the whole button
    (0x80142e64, bytes([10, 4, 2, 2]), bytes([9, 4, 4, 2]), 'clan panel Gold'),
    (0x80142ec4, bytes([20, 4, 2, 2]), bytes([19, 4, 4, 2]), 'clan panel Rice'),
    # Info -> Clans list: name cell "  %s" left 2 bytes (16 px) for the crest; 2 VWF spaces are
    # 6 px -> a full-width space (16 px, same 4 bytes)
    (0x8015c688, b'  %s\0', b'\x81\x40%s\0', 'clan list crest gap'),
    # turn header: corps name "%s Corps  " printed at col 16 unlimited (addiu a3, zero, -1); long
    # English names ran under the AP field (col 33) and its AI-turn blank left an "s" stub (":")
    # -> cut at 17 cols (x 264)
    (0x8007f544, struct.pack('<I', 0x2407ffff), struct.pack('<I', 0x24070011), 'turn header corps name'),
    (0x8007f5b8, struct.pack('<I', 0x2407ffff), struct.pack('<I', 0x24070011), 'turn header corps name 2'),
    # officer directory rows: name (12 bytes, padded) + its reading in half-width katakana -> the name only
    (0x800162e8, b'%s        \0\0', b'%.12s      \0', 'directory row without the kana reading'),
    # its format: "風魔小太郎 Corps" fills %-16s, no trailing space = print_px saw no padded field and left
    # the tail of the longer name before it ("Fūma Kotarō Corps j Corps", issue #7); 32-byte buffer
    (0x80018db4, b'\x1bC0%-16s\x1bCF\0', b'\x1bC0%-23s\x1bCF\0', 'turn header corps name padding'),
] + [
    # command menu (the cross's 4 menus share these 7 text records, texts set at run time): 2-kanji
    # words in 4-cell buttons -> centred (flags +0xe = 2; the box centres in px, tools/vwf.py box_copy)
    (0x801427b4 + 16 * i + 0xe, b'\0\0', b'\2\0', 'command menu item %d centred' % i) for i in range(7)
] + [
    # Princess edit screen: the relation line ("%sの娘" / "%sの%s" sister / "%sの妻", one print
    # 0x800e4b8c shared by the branches) at col 22 of row 7, right of her family name (col 13) ->
    # under it (col 13, row 9: free), so "Chōsokabe Motochika's daughter" fits
    (0x800e4b94, struct.pack('<I', 0x24050016), struct.pack('<I', 0x2405000d), 'princess relation col'),
    (0x800e4b98, struct.pack('<I', 0x24060007), struct.pack('<I', 0x24060009), 'princess relation row'),
]


# Person name function 0x80020924 (a0 person -> name in a buffer): a woman's name is given name + 姫
# ("渚姫", strcat with the 姫 string 0x8015afd4, which progstr makes "Pr.") -> the stub appends a
# Japanese 姫 of its own, so the name stays short in the game's buffers and the draw-time
# dictionary makes "渚姫" -> "Princess Nagisa" (tools/names.py princess_pairs; a one-kanji given
# name alone never matches). Its woman branch (0x80020960, after the name record pointer came
# back in v0) jumps to princess_name; the old lui/addiu of 姫 (0x8002096c/70) stay as they were
# (dead code: progstr may repoint them). A given name typed in Latin (tools/nameentry.py) is not
# in the dictionary -> "Princess " + name directly (9 + 6 + NUL fits the 17-byte name buffer).
NAME_WOMAN = 0x80020960
NAME_WOMAN_ORIG = (0x02202021, 0x0c039b5f)          # move a0, s1; jal strcpy
NAME_DONE = 0x800209a8
STRCPY, STRCAT = 0x800e6d7c, 0x800e6dac
HIME, PRINCESS = '姫', 'Princess '


def princess_name(at, title, latin):
    return asm.assemble(at, [
        ('addu', 's0', 'v0', 'zero'),         # name record: given name at +7
        ('lbu', 't0', 7, 's0'),
        ('addu', 'a0', 's1', 'zero'),
        ('sltiu', 't0', 't0', 0x80),
        ('bnez', 't0', 'latin'),
        ('nop',),
        ('jal', STRCPY),
        ('addiu', 'a1', 's0', 7),
        ('addu', 'a0', 's1', 'zero'),
        ('lui', 'a1', asm.hi(title)),
        ('jal', STRCAT),
        ('addiu', 'a1', 'a1', asm.lo(title)),
        ('j', NAME_DONE),
        ('nop',),
        'latin:',
        ('lui', 'a1', asm.hi(latin)),
        ('jal', STRCPY),
        ('addiu', 'a1', 'a1', asm.lo(latin)),
        ('addu', 'a0', 's1', 'zero'),
        ('jal', STRCAT),
        ('addiu', 'a1', 's0', 7),
        ('j', NAME_DONE),
        ('nop',),
    ])


# Yes/No prompt 0x800c5b00 (x, y, buttons below?; text pointer 0x8015c838): its label width and the
# place of the buttons right of it are strlen(text) cells: "Take this person into your service?"
# (35 letters, 171 px) put them outside the screen (issue #5). The strlen call goes to prompt_cells:
# the width of the widest line in px, names expanded, as cells.
PROMPT_STRLEN, STRLEN = 0x800c5cac, 0x800e6d4c


def prompt_cells(at, widths, expand, buf, size):
    """prompt_cells(a0 text) -> v0 = 8-px cells of its widest line (at least 4)"""
    return asm.assemble(at, [
        ('addiu', 'sp', 'sp', -0x18),
        ('sw', 'ra', 0x10, 'sp'),
        ('lui', 'a1', asm.hi(buf)),
        ('addiu', 'a1', 'a1', asm.lo(buf)),
        ('addiu', 'a2', 'a1', size),
        ('jal', expand),
        ('addiu', 'a3', 'zero', 1),
        ('lui', 't8', asm.hi(widths)),
        ('addiu', 't8', 't8', asm.lo(widths)),
        ('addiu', 't1', 'zero', 25),          # widest px so far (>= 4 cells)
        'line:',
        ('addu', 't0', 'zero', 'zero'),
        'loop:',
        ('lbu', 't2', 0, 'v0'),
        ('nop',),
        ('beqz', 't2', 'done'),
        ('addiu', 'v0', 'v0', 1),
        ('addiu', 't3', 't2', -0x0a),
        ('beqz', 't3', 'line'),
        ('addiu', 't3', 't2', -0x1b),         # ESC C/B/M x: no width
        ('beqz', 't3', 'skip2'),
        ('addiu', 't3', 't2', -0x81),
        ('sltiu', 't3', 't3', 0x1f),
        ('bnez', 't3', 'kanji'),
        ('addiu', 't3', 't2', -0xe0),
        ('sltiu', 't3', 't3', 0x1d),
        ('bnez', 't3', 'kanji'),
        ('addu', 't3', 't8', 't2'),
        ('lbu', 't3', 0, 't3'),
        ('b', 'add'),
        ('nop',),
        'kanji:',
        ('addiu', 'v0', 'v0', 1),
        ('addiu', 't3', 'zero', 16),
        'add:',
        ('addu', 't0', 't0', 't3'),
        ('slt', 't3', 't1', 't0'),
        ('beqz', 't3', 'loop'),
        ('nop',),
        ('b', 'loop'),
        ('addu', 't1', 't0', 'zero'),
        'skip2:',
        ('b', 'loop'),
        ('addiu', 'v0', 'v0', 2),
        'done:',
        ('lw', 'ra', 0x10, 'sp'),
        ('addiu', 'v0', 't1', 7),
        ('srl', 'v0', 'v0', 3),
        ('jr', 'ra'),
        ('addiu', 'sp', 'sp', 0x18),
    ])


# Officer directory, "Search by which item?" 0x8001eb74: two of its three label rows lie before the
# strings progstr scans (0x80016180): 48-px columns (progstr's CELL tag), lui/addiu pairs repointed
SEARCH_ROWS = (
    (0x8001eb88, 0x80016144, 'POL{@48}WAR{@96}INT{@144}CHA{@192}AMB{@240}Inf.'),
    (0x8001eb94, 0x80016168, 'Cav.{@48}Gun{@96}Navy{@144}Rally{@192}Kill{@240}Lure'),
)


def word(exe, va):
    return struct.unpack_from('<I', exe, va - EXE_BASE)[0]


def apply(exe, heap, expander):
    """expander: (expand, buffer, size) of tools/namedict.apply"""
    for va, old, new, why in LAYOUT:
        o = va - EXE_BASE
        if exe[o:o + len(old)] != old:
            raise ValueError('uipatch %x (%s): not the clean bytes' % (va, why))
        exe[o:o + len(new)] = new
    assert (word(exe, NAME_WOMAN), word(exe, NAME_WOMAN + 4)) == NAME_WOMAN_ORIG
    import progstr
    for va, old, text in SEARCH_ROWS:
        assert (word(exe, va), word(exe, va + 4)) == (0x3c020000 | asm.hi(old), 0x24420000 | asm.lo(old) & 0xFFFF)
        new = heap.put(progstr.encode(text) + b'\0')
        exe[va - EXE_BASE:va - EXE_BASE + 8] = asm.assemble(va, [
            ('lui', 'v0', asm.hi(new)), ('addiu', 'v0', 'v0', asm.lo(new))])
    title = heap.put(HIME.encode('cp932') + b'\0')
    latin = heap.put(PRINCESS.encode() + b'\0')
    stub = heap.code(princess_name, title, latin)
    exe[NAME_WOMAN - EXE_BASE:NAME_WOMAN - EXE_BASE + 8] = asm.assemble(NAME_WOMAN, [('j', stub), ('nop',)])
    assert word(exe, PROMPT_STRLEN) == 0x0c000000 | STRLEN >> 2 & 0x3FFFFFF
    stub = heap.code(prompt_cells, heap.widths, *expander)
    exe[PROMPT_STRLEN - EXE_BASE:PROMPT_STRLEN - EXE_BASE + 4] = asm.assemble(PROMPT_STRLEN, [('jal', stub)])
    return len(LAYOUT) + 2 + len(SEARCH_ROWS)
