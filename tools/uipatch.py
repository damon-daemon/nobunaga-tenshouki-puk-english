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


def word(exe, va):
    return struct.unpack_from('<I', exe, va - EXE_BASE)[0]


def apply(exe, heap):
    for va, old, new, why in LAYOUT:
        o = va - EXE_BASE
        if exe[o:o + len(old)] != old:
            raise ValueError('uipatch %x (%s): not the clean bytes' % (va, why))
        exe[o:o + len(new)] = new
    assert (word(exe, NAME_WOMAN), word(exe, NAME_WOMAN + 4)) == NAME_WOMAN_ORIG
    title = heap.put(HIME.encode('cp932') + b'\0')
    latin = heap.put(PRINCESS.encode() + b'\0')
    stub = heap.code(princess_name, title, latin)
    exe[NAME_WOMAN - EXE_BASE:NAME_WOMAN - EXE_BASE + 8] = asm.assemble(NAME_WOMAN, [('j', stub), ('nop',)])
    return len(LAYOUT) + 1
