"""Shrink the program's 16x16 kanji font and free its RAM (notes/survey/partA_program.md §4).

The program carries 2339 full-width glyphs (1bpp 16x16, 32 B each, at GLYPHS) with a sorted
u16 Shift-JIS code list (CODES) and no BIOS-font path. The English build keeps only the
glyphs the BIOS kanji ROM does not have (it holds only 0x8140-0x84BE and the level-1 kanji
0x889F-0x9872): NEC specials 0x87xx, level-2 kanji and the gaiji 0xEC8C- (rare name kanji),
copied from the original set (untranslated text), in a new table + code list. draw_char
(0x800bcee0) gets its glyph address from glyph_ptr: the kept set, else the BIOS ROM font
(Krom2RawAdd, B0:51, 16x15, blank last row), else a blank glyph.

The original code list stays where it is: the kanji name entry (0x800e5404/0x800e5448/
0x800e54f4) scans it as its character grid (every code in it is still drawable: kept or in
the ROM). The glyph area GLYPHS..HEAP_END is returned as free RAM (Heap); HEAP_END..
AREA_END holds the relocated message block tables (msgfile.TABLE_AT).
"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(__file__))
import asm, msgfile

EXE_BASE = 0x80010000 - 0x800
CODES, GLYPHS, OLD_N = 0x80117a64, 0x80118cac, 0x923
AREA_END = GLYPHS + 32 * OLD_N              # 0x8012b10c
HEAP_END = min(msgfile.TABLE_AT.values())    # 0x8012ac00
SEARCH = 0x800bd110                          # binary search(a0 = code) -> index (miss: 0)
SEARCH_N, SEARCH_HI, SEARCH_LO = 0x800bd114, 0x800bd118, 0x800bd11c
SEARCH_MISS = 0x800bd178                     # loop delay slot: move a1, zero (= miss result)
DRAW_KANJI = 0x800bcf1c                      # draw_char: jal search .. jal expand (5 words)
EXPAND_PTR = 0x800bcff4                      # expand_kanji after its address computation: a0 = glyph


def keep_original(code):
    return not (0x8140 <= code <= 0x84BE or 0x889F <= code <= 0x9872)


def glyph_ptr(at, glyphs, tmp, blank):
    """glyph_ptr(a0 = code) -> v0 = address of a 32-byte 1bpp 16x16 glyph: the kept set
    (search index i >= 1, glyph i - 1), else the BIOS ROM glyph (16x15) copied into tmp
    with a blank last row, else blank."""
    hi, lo = asm.hi, asm.lo
    return asm.assemble(at, [
        ('addiu', 'sp', 'sp', -0x18),
        ('sw', 'ra', 0x10, 'sp'),
        ('jal', SEARCH),
        ('sw', 'a0', 0x14, 'sp'),
        ('lw', 'a0', 0x14, 'sp'),
        ('bltz', 'v0', 'bios'),
        ('sll', 'v1', 'v0', 5),
        ('lui', 'v0', hi(glyphs - 32)),
        ('addiu', 'v0', 'v0', lo(glyphs - 32)),
        ('b', 'out'),
        ('addu', 'v0', 'v0', 'v1'),
        'bios:',
        ('addiu', 't2', 'zero', 0xB0),
        ('jalr', 't2'),
        ('addiu', 't1', 'zero', 0x51),       # Krom2RawAdd(a0) -> v0 (-1 = none)
        ('addiu', 'at', 'zero', -1),
        ('bne', 'v0', 'at', 'copy'),
        ('lui', 't0', hi(tmp)),
        ('lui', 'v0', hi(blank)),
        ('b', 'out'),
        ('addiu', 'v0', 'v0', lo(blank)),
        'copy:',
        ('addiu', 't0', 't0', lo(tmp)),
        ('addiu', 't3', 't0', 29),
        'loop:',
        ('lbu', 't1', 0, 'v0'),
        ('addiu', 'v0', 'v0', 1),
        ('sb', 't1', 0, 't0'),
        ('bne', 't0', 't3', 'loop'),
        ('addiu', 't0', 't0', 1),
        ('sb', 'zero', 1, 't3'),
        ('sb', 'zero', 2, 't3'),
        ('lui', 'v0', hi(tmp)),
        ('addiu', 'v0', 'v0', lo(tmp)),
        'out:',
        ('lw', 'ra', 0x10, 'sp'),
        ('addiu', 'sp', 'sp', 0x18),
        ('jr', 'ra'),
        ('nop',),
    ])


class Heap:
    """Free RAM in the program image: alloc() hands out addresses, put() writes."""
    def __init__(self, exe, lo, hi):
        self.exe, self.lo, self.hi, self.top, self.end = exe, lo, hi, lo, hi
        self.written = []                # (address, bytes) of put()/code(): verify() checks them

    def alloc_top(self, size, align=4):
        """Space at the end of the free RAM: its address does not move when the code grows."""
        a = (self.hi - size) & -align
        if a < self.top:
            raise ValueError('free RAM exhausted (%d bytes over)' % (self.top - a))
        self.hi = a
        return a

    def alloc(self, size, align=4):
        self.top += -self.top % align
        a = self.top
        self.top += size
        if self.top > self.hi:
            raise ValueError('free RAM exhausted (%d bytes over)' % (self.top - self.hi))
        return a

    def put(self, data, align=4):
        a = self.alloc(len(data), align)
        put(self.exe, a, data)
        self.written.append((a, bytes(data)))
        return a

    def code(self, fn, *args):
        """Place fn(address, *args) -> machine code (its length must not depend on the address)."""
        n = len(fn(self.top + -self.top % 4, *args))
        a = self.alloc(n)
        c = fn(a, *args)
        put(self.exe, a, c)
        self.written.append((a, bytes(c)))
        return a

    def verify(self):
        """Raise if a later build step overwrote code or data placed in the free RAM."""
        bad = [hex(a) for a, d in self.written
               if self.exe[a - EXE_BASE:a - EXE_BASE + len(d)] != d]
        if bad:
            raise ValueError('free RAM overwritten after placement at %s' % ' '.join(bad[:10]))

    def used(self):
        return self.top - self.lo + self.end - self.hi, self.end - self.lo


def word(exe, va):
    return struct.unpack_from('<I', exe, va - EXE_BASE)[0]


def put(exe, va, data):
    exe[va - EXE_BASE:va - EXE_BASE + len(data)] = data


def put_words(exe, va, *ws):
    put(exe, va, struct.pack('<%dI' % len(ws), *ws))


def apply(exe):
    """Patch the program (bytearray); returns a Heap over the freed area."""
    assert word(exe, SEARCH_N) == 0x24060000 | OLD_N and word(exe, SEARCH_HI) == 0x3c088011
    assert word(exe, SEARCH_LO) == 0x25087a64 and word(exe, SEARCH_MISS) == 0x00002821
    assert word(exe, DRAW_KANJI) == 0x0c000000 | SEARCH >> 2 & 0x3FFFFFF
    assert word(exe, EXPAND_PTR - 8) == 0x24428cac and word(exe, EXPAND_PTR) == 0x00003821
    codes = struct.unpack_from('<%dH' % OLD_N, exe, CODES - EXE_BASE)
    old = bytes(exe[GLYPHS - EXE_BASE:AREA_END - EXE_BASE])
    new = {c: old[32 * i:32 * i + 32] for i, c in enumerate(codes) if keep_original(c)}
    order = sorted(new)
    n = len(order)
    exe[GLYPHS - EXE_BASE:HEAP_END - EXE_BASE] = bytes(HEAP_END - GLYPHS)
    heap = Heap(exe, GLYPHS, HEAP_END)
    glyphs = heap.put(b''.join(new[c] for c in order))
    # the search treats u16 bounds inclusively and underflows below entry 0: 0x0000 and
    # 0xFFFF sentinels around the codes, glyph i - 1 for index i, bound n + 1
    tab = heap.put(struct.pack('<%dH' % (n + 2), *([0] + order + [0xFFFF])))
    tmp = heap.alloc(32)
    blank = heap.alloc(32)
    put_words(exe, SEARCH_N, 0x24060000 | n + 1, 0x3c080000 | asm.hi(tab), 0x25080000 | asm.lo(tab) & 0xFFFF)
    put_words(exe, SEARCH_MISS, 0x2405ffff)                      # addiu a1, zero, -1
    fn = heap.code(glyph_ptr, glyphs, tmp, blank)
    put(exe, DRAW_KANJI, asm.assemble(DRAW_KANJI, [
        ('jal', fn), ('nop',), ('addu', 'a0', 'v0', 'zero'),
        ('jal', EXPAND_PTR), ('addiu', 'a1', 'sp', 0x20)]))
    heap.kept = n
    return heap


if __name__ == '__main__':
    exe = bytearray(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                      'extract', 'SLPS_009.80'), 'rb').read())
    heap = apply(exe)
    print('kept glyphs: %d; heap 0x%08x-0x%08x, %d of %d bytes used' % (
        heap.kept, heap.lo, heap.end, *heap.used()))
