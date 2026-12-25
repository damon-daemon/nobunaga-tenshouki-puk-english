"""Japanese -> English name dictionary in free RAM, applied while drawing (tools/names.py).

(Port of the Reppuuden tool, without its table cells and line breakers.) Every string reaches
the screen through print_str (tools/vwf.py print_px; print_at and the text box widget call
it) and the box widget measures and cuts its text line by line before that. So:

  expand(a0 = source, a1 = destination, a2 = destination end, a3 = 1: no columns) -> v0 = a1
    at every 2-byte character, look up the longest dictionary key; a hit is replaced by its
    English. When the hit is a family name (S) and a given name (G) follows directly, that is
    looked up too and joined with a space ("織田信長" = 織田 S + 信長 G -> "Oda Nobunaga"),
    so full names are not stored. No hit -> the character is copied (drawn in Japanese).
  print_px expands its string first (BUF_P, columns on); the box widget expands its text
  where it loads it (BOX_TEXT: lw s1, 8(s0)) into BUF_B (no columns: prose), so its
  measure/word wrap (vwf.box_measure) sees the English.

  Columns: the Japanese lays tables out in padded strings at 8 px a byte (list rows like
  "織田信長    23", sprintf "%-12s%3d"). With proportional English the source column (bytes
  since the line start) is kept where the padding says so:
     - a run of >= 2 spaces before digits: the number is right-aligned on the Japanese end
       column of its digits (digits are tabular, tools/pixfont.py);
     - a run of >= 2 spaces before anything else: left-aligned on the column after the run;
     - right after a name hit, one space is enough (before digits or Japanese);
     - spaces at the start of a line before a name (Japanese centring of short names in a
       column) become a one-column (8 px) indent.
  ESC sequences (ESC C/B/M + 1 byte, no width) move the line's column origin 3 bytes on; box
  text keeps plain spaces. The tab in the expanded text:
  TAB 0x1F, 0x20 + (px >> 6), 0x20 + (px & 63) (never a control or lead byte); print_px sets
  x = max(x + space, line start + px).

Dictionary (built from {japanese: english} pairs, tools/names.py):
  IDX:  u32 n, then n x (u16 first character (lead << 8 | trail), u16 offset into BLOB),
        sorted by character
  BLOB: per first character, entries longest key first: u8 header = 0x20 | S 0x80 |
        G 0x40 | length of the rest of the key (< 32), the rest of the key, the English,
        NUL; a 0 byte ends the group.
build() checks every pair with expand() (a model of the MIPS code) and stores a pair
literally (no S/G flags) when the composition would give another English.
"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(__file__))
import asm, names, pixfont
from asm import hi, lo

CAP_P = 768                              # print_px: one print_at string (Japanese <= ~256 bytes)
CAP_B = 1024                             # box text (messages <= 254 bytes before names)
BOX_TEXT = 0x800c2794                    # lw s1, 8(s0): the box widget's text
F_ANY, F_G, F_S = 0x20, 0x40, 0x80
F_ALL = F_ANY | F_G | F_S
FWSPACE = b'\x81\x40'                    # full-width space
TAB, TAB_BASE = 0x1F, 0x20
DIGIT_ADV = pixfont.DIGIT_W + pixfont.SPACING


def is_lead(c):
    return 0x81 <= c <= 0x9F or 0xE0 <= c <= 0xFC


class Dict:
    """entries: {key bytes: (english bytes, flags)}"""
    def __init__(self):
        self.ent = {}

    def lookup(self, s, i, mask):
        for n in range(len(s) - i, 1, -1):
            e = self.ent.get(s[i:i + n])
            if e and e[1] & mask:
                return e[0], n, e[1]
        return None

    def expand(self, s, nocol=False, cap=CAP_P):
        out, i, start, esc = bytearray(), 0, 0, nocol
        glued = -1                                      # end of the last 2-byte unit (kanji / name)

        def tab(px):
            out.extend([TAB, TAB_BASE + (px >> 6), TAB_BASE + (px & 63)])

        def spaces(i, after_name):
            """at a space: (new i, True) when a column tab was emitted"""
            if esc or len(out) >= cap - 4:
                return i, False
            j = i
            while j < len(s) and s[j] == 0x20:
                j += 1
            if i == start and j + 1 < len(s) and is_lead(s[j]) and self.lookup(s, j, F_ANY):
                tab(8)                                  # centring before a name: one column
                return j, True
            n, k = j - i, j
            while k < len(s) and 0x30 <= s[k] <= 0x39:
                k += 1
            if k > j:                                   # digits: right-align
                if n >= 2 or after_name:
                    tab((k - start) * 8 - (k - j) * DIGIT_ADV)
                    return j, True
            elif n >= 2 or (after_name and j < len(s) and s[j] >= 0x80):
                tab((j - start) * 8)
                return j, True
            return i, False

        while i < len(s) and len(out) < cap - 4:
            c = s[i]
            if not is_lead(c) or i + 1 >= len(s):
                if c == 0x0A:
                    start = i + 1
                elif c == 0x1B:                         # ESC C/B/M x: no width
                    start += 3
                elif c == 0x20:
                    i, done = spaces(i, False)
                    if done:
                        continue
                out.append(c)
                i += 1
                continue
            hit = self.lookup(s, i, F_ANY)
            if not hit and i != glued and (i + 2 == len(s) or s[i + 2] < 0x80 or s[i + 2:i + 4] == FWSPACE):
                hit = self.lookup(s, i, F_ALL)          # one kanji alone in English text: any name
            if not hit:
                out += s[i:i + 2]
                i += 2
                if s[i - 2:i] != FWSPACE:           # "　陶" (clan list crest gap): still alone
                    glued = i
                continue
            out += hit[0]
            i += hit[1]
            if hit[2] & F_S:
                g = self.lookup(s, i, F_G)
                if g:
                    out += b' ' + g[0]
                    i += g[1]
            glued = i
            if i < len(s) and s[i] == 0x20:
                i, _ = spaces(i, True)
        return bytes(out[:cap - 4])


def build(pairs, surnames, givens, not_alone=(), alone_ok=()):
    """pairs {jp str: en str}; surnames/givens: sets of jp keys that compose; not_alone:
    name parts that are also common words: matched only in a full name; alone_ok: one-kanji
    names that match anywhere."""
    d = Dict()
    enc = {names.jb(j): pixfont.encode(e) for j, e in pairs.items()}
    # a one-kanji name (family 陶 北, given 市 松) never matches next to other kanji: there it is far more
    # often part of a Japanese word (alone in English text expand takes it: "The 陶 army", issue #3); full names with such a part are stored whole (the check
    # below), a one-kanji given name still composes after a family name
    after_only = {k for k in enc if (len(names.jp(k)) == 1 and names.jp(k) not in alone_ok)
                  or names.jp(k) in not_alone}
    for k, e in enc.items():
        j = names.jp(k)
        f = (0 if k in after_only else F_ANY) | (F_S if j in surnames else 0) | (F_G if j in givens else 0)
        f = f or F_G                            # a one-kanji place name: a whole line only
        if f != F_ANY:
            d.ent[k] = (e, f)
    enc = {k: e for k, e in enc.items() if k not in after_only}
    for _ in range(3):                    # literal entries for what does not compose
        bad = [k for k, e in enc.items() if d.expand(k) != e]
        for k in bad:
            d.ent[k] = (enc[k], d.ent[k][1] if k in d.ent else F_ANY)
        if not bad:
            break
    bad = [names.jp(k) for k, e in enc.items() if d.expand(k) != e]
    if bad:
        raise ValueError('names do not expand to their English: %s' % bad[:10])
    return d


def pack(d):
    """(idx bytes, blob bytes)"""
    groups = {}
    for k, (e, f) in d.ent.items():
        if len(k) - 2 >= 32:
            raise ValueError('name key too long: %s' % names.jp(k))
        groups.setdefault(k[:2], []).append((k, e, f))
    blob, idx = bytearray(), []
    for first in sorted(groups):
        idx.append((first[0] << 8 | first[1], len(blob)))
        for k, e, f in sorted(groups[first], key=lambda x: -len(x[0])):
            blob += bytes([f | (len(k) - 2)]) + k[2:] + e + b'\0'
        blob.append(0)
    if len(blob) > 0xFFFF:
        raise ValueError('name dictionary too large')
    head = struct.pack('<I', len(idx)) + b''.join(struct.pack('<HH', c, o) for c, o in idx)
    return head, bytes(blob)


def lines(idx, blob):
    """expand (see the module doc); lookup(a0 = text, a1 = flag mask) -> v0 English (0: none),
    v1 key length, t7 header (uses t0-t9, at)."""
    return [
        'expand:',
        ('addiu', 'sp', 'sp', -48),
        ('sw', 'ra', 16, 'sp'),
        ('sw', 's0', 20, 'sp'),
        ('sw', 's1', 24, 'sp'),
        ('sw', 's2', 28, 'sp'),
        ('sw', 's3', 32, 'sp'),
        ('sw', 's4', 36, 'sp'),
        ('sw', 'a1', 40, 'sp'),
        ('sw', 'zero', 44, 'sp'),             # end of the last 2-byte unit (kanji / name)
        ('addu', 's0', 'a0', 'zero'),
        ('addu', 's3', 'a0', 'zero'),         # start of the source line
        ('addu', 's4', 'a3', 'zero'),         # 1: no columns (box text)
        ('addu', 's1', 'a1', 'zero'),
        ('addiu', 's2', 'a2', -4),            # room for a tab (3 bytes) + NUL
        'exp:',
        ('lbu', 't0', 0, 's0'),
        ('sltu', 'at', 's1', 's2'),
        ('beqz', 't0', 'expdone'),
        ('nop',),
        ('beqz', 'at', 'expdone'),
        ('addiu', 't1', 't0', -0x81),
        ('sltiu', 'at', 't1', 0x1F),
        ('bnez', 'at', 'lead'),
        ('addiu', 't1', 't0', -0xE0),
        ('sltiu', 'at', 't1', 0x1D),
        ('bnez', 'at', 'lead'),
        ('addiu', 'at', 'zero', 0x0A),
        ('bne', 't0', 'at', 'notnl'),
        ('addiu', 'at', 'zero', 0x1B),
        ('b', 'single'),
        ('addiu', 's3', 's0', 1),
        'notnl:',
        ('bne', 't0', 'at', 'notesc'),
        ('addiu', 'at', 'zero', 0x20),
        ('b', 'single'),                      # ESC x y has no width: the columns start 3 later
        ('addiu', 's3', 's3', 3),
        'notesc:',
        ('bne', 't0', 'at', 'single'),
        ('nop',),
        ('b', 'spaces'),
        ('addu', 't8', 'zero', 'zero'),       # not after a name
        'single1:',
        ('addiu', 't0', 'zero', 0x20),
        'single:',
        ('sb', 't0', 0, 's1'),
        ('addiu', 's0', 's0', 1),
        ('b', 'exp'),
        ('addiu', 's1', 's1', 1),
        'lead:',
        ('addu', 'a0', 's0', 'zero'),
        ('jal', 'lookup'),
        ('addiu', 'a1', 'zero', F_ANY),
        ('bnez', 'v0', 'hit'),
        ('nop',),
        ('lw', 't1', 44, 'sp'),               # one kanji alone (no kanji before it, ASCII / control /
        ('lbu', 't0', 2, 's0'),               # NUL after it: "The 陶 army", "ESC C8 福 ESC CF"): any flag
        ('beq', 's0', 't1', 'raw2'),
        ('sltiu', 'at', 't0', 0x80),
        ('bnez', 'at', 'alone'),
        ('addiu', 't0', 't0', -FWSPACE[0]),   # or a full-width space after it
        ('bnez', 't0', 'raw2'),
        ('lbu', 't0', 3, 's0'),
        ('addiu', 'at', 'zero', FWSPACE[1]),
        ('bne', 't0', 'at', 'raw2'),
        ('nop',),
        'alone:',
        ('addu', 'a0', 's0', 'zero'),
        ('jal', 'lookup'),
        ('addiu', 'a1', 'zero', F_ALL),
        ('beqz', 'v0', 'raw2'),
        ('nop',),
        'hit:',
        ('addu', 's0', 's0', 'v1'),
        ('addu', 'a3', 't7', 'zero'),        # header of the hit
        'copy:',
        ('lbu', 't0', 0, 'v0'),
        ('addiu', 'v0', 'v0', 1),
        ('beqz', 't0', 'copied'),
        ('sltu', 'at', 's1', 's2'),
        ('beqz', 'at', 'expdone'),
        ('nop',),
        ('sb', 't0', 0, 's1'),
        ('b', 'copy'),
        ('addiu', 's1', 's1', 1),
        'copied:',
        ('andi', 'at', 'a3', F_S),
        ('beqz', 'at', 'after'),
        ('addu', 'a0', 's0', 'zero'),
        ('jal', 'lookup'),
        ('addiu', 'a1', 'zero', F_G),
        ('beqz', 'v0', 'after'),
        ('addu', 'a3', 'zero', 'zero'),
        ('addu', 's0', 's0', 'v1'),
        ('addiu', 't0', 'zero', 0x20),
        ('sb', 't0', 0, 's1'),
        ('b', 'copy'),
        ('addiu', 's1', 's1', 1),
        'after:',                             # a name ends here
        ('sw', 's0', 44, 'sp'),
        ('lbu', 't0', 0, 's0'),
        ('addiu', 'at', 'zero', 0x20),
        ('bne', 't0', 'at', 'exp'),
        ('nop',),
        ('addiu', 't8', 'zero', 1),
        'spaces:',                            # s0 at a space (t8 = 1: right after a name)
        ('bnez', 's4', 'single1'),            # box text: no columns
        ('addu', 't1', 's0', 'zero'),
        'sp:',
        ('addiu', 't1', 't1', 1),
        ('lbu', 't0', 0, 't1'),
        ('addiu', 'at', 'zero', 0x20),
        ('beq', 't0', 'at', 'sp'),
        ('subu', 't2', 't1', 's0'),           # spaces in the run
        ('bne', 's0', 's3', 'notlead'),       # at the line start, before a name: one column
        ('addiu', 'at', 't0', -0x81),
        ('sltiu', 'at', 'at', 0x1F),
        ('bnez', 'at', 'lsp'),
        ('addiu', 'at', 't0', -0xE0),
        ('sltiu', 'at', 'at', 0x1D),
        ('beqz', 'at', 'notlead'),
        ('nop',),
        'lsp:',
        ('lbu', 'at', 1, 't1'),               # (the model: a trail byte must follow)
        ('nop',),
        ('beqz', 'at', 'notlead'),
        ('addu', 'a3', 't1', 'zero'),
        ('addu', 'a0', 't1', 'zero'),
        ('jal', 'lookup'),
        ('addiu', 'a1', 'zero', F_ANY),
        ('addu', 't1', 'a3', 'zero'),
        ('beqz', 'v0', 'spre'),
        ('addu', 't8', 'zero', 'zero'),
        ('b', 'emit'),
        ('addiu', 't6', 'zero', 8),
        'spre:',                              # no name: back to the run
        ('lbu', 't0', 0, 't1'),
        ('subu', 't2', 't1', 's0'),
        'notlead:',
        ('addiu', 't3', 't0', -0x30),
        ('sltiu', 't3', 't3', 10),
        ('beqz', 't3', 'word'),
        ('addu', 't4', 't1', 'zero'),
        'dg:',                                # digits follow: t4 = their end, t5 = count
        ('addiu', 't4', 't4', 1),
        ('lbu', 't0', 0, 't4'),
        ('nop',),
        ('addiu', 't0', 't0', -0x30),
        ('sltiu', 't0', 't0', 10),
        ('bnez', 't0', 'dg'),
        ('subu', 't5', 't4', 't1'),
        ('sltiu', 'at', 't2', 2),
        ('beqz', 'at', 'rtab'),
        ('nop',),
        ('beqz', 't8', 'single1'),            # one space, not after a name: a plain space
        ('nop',),
        'rtab:',                              # right-align the number on its Japanese end column
        ('subu', 't6', 't4', 's3'),
        ('sll', 't6', 't6', 3),
        ('addiu', 't7', 'zero', DIGIT_ADV),
        ('multu', 't5', 't7'),
        ('mflo', 't7'),
        ('b', 'emit'),
        ('subu', 't6', 't6', 't7'),
        'word:',
        ('sltiu', 'at', 't2', 2),
        ('beqz', 'at', 'ltab'),
        ('nop',),
        ('beqz', 't8', 'single1'),
        ('sltiu', 'at', 't0', 0x80),          # name + one space: a column only before Japanese
        ('bnez', 'at', 'single1'),
        ('nop',),
        'ltab:',                              # left-align on the Japanese column after the spaces
        ('subu', 't6', 't1', 's3'),
        ('sll', 't6', 't6', 3),
        'emit:',                              # TAB, 0x20 + px >> 6, 0x20 + (px & 63)
        ('sltu', 'at', 's1', 's2'),
        ('beqz', 'at', 'single1'),
        ('srl', 't7', 't6', 6),
        ('addiu', 't7', 't7', TAB_BASE),
        ('andi', 't6', 't6', 63),
        ('addiu', 't6', 't6', TAB_BASE),
        ('addiu', 't0', 'zero', TAB),
        ('sb', 't0', 0, 's1'),
        ('sb', 't7', 1, 's1'),
        ('sb', 't6', 2, 's1'),
        ('addiu', 's1', 's1', 3),
        ('b', 'exp'),
        ('addu', 's0', 't1', 'zero'),
        'raw2:',
        ('lbu', 't0', 0, 's0'),
        ('lbu', 't1', 1, 's0'),
        ('sb', 't0', 0, 's1'),
        ('beqz', 't1', 'expdone'),
        ('addiu', 's1', 's1', 1),
        ('sb', 't1', 0, 's1'),
        ('addiu', 's1', 's1', 1),
        ('addiu', 's0', 's0', 2),
        ('addiu', 't0', 't0', -FWSPACE[0]),
        ('addiu', 't1', 't1', -FWSPACE[1]),
        ('or', 't0', 't0', 't1'),
        ('beqz', 't0', 'exp'),                # a full-width space: the next kanji may be a name alone
        ('nop',),
        ('b', 'exp'),
        ('sw', 's0', 44, 'sp'),
        'expdone:',
        ('sb', 'zero', 0, 's1'),
        ('lw', 'v0', 40, 'sp'),
        ('lw', 'ra', 16, 'sp'),
        ('lw', 's0', 20, 'sp'),
        ('lw', 's1', 24, 'sp'),
        ('lw', 's2', 28, 'sp'),
        ('lw', 's3', 32, 'sp'),
        ('lw', 's4', 36, 'sp'),
        ('jr', 'ra'),
        ('addiu', 'sp', 'sp', 48),

        'lookup:',
        ('lbu', 't0', 0, 'a0'),
        ('lbu', 't1', 1, 'a0'),
        ('sll', 't0', 't0', 8),
        ('or', 't0', 't0', 't1'),
        ('lui', 't2', hi(idx)),
        ('addiu', 't2', 't2', lo(idx)),
        ('lw', 't3', 0, 't2'),                # hi = n
        ('addiu', 't2', 't2', 4),
        ('addu', 't4', 'zero', 'zero'),       # lo
        'bs:',
        ('sltu', 'at', 't4', 't3'),
        ('beqz', 'at', 'none'),
        ('addu', 't5', 't4', 't3'),
        ('srl', 't5', 't5', 1),
        ('sll', 't6', 't5', 2),
        ('addu', 't6', 't2', 't6'),
        ('lhu', 't7', 0, 't6'),
        ('nop',),
        ('beq', 't7', 't0', 'found'),
        ('sltu', 'at', 't7', 't0'),
        ('beqz', 'at', 'lower'),
        ('nop',),
        ('b', 'bs'),
        ('addiu', 't4', 't5', 1),
        'lower:',
        ('b', 'bs'),
        ('addu', 't3', 't5', 'zero'),
        'found:',
        ('lhu', 't6', 2, 't6'),
        ('lui', 't7', hi(blob)),
        ('addiu', 't7', 't7', lo(blob)),
        ('addu', 't6', 't7', 't6'),
        'ent:',
        ('lbu', 't7', 0, 't6'),
        ('nop',),
        ('beqz', 't7', 'none'),
        ('addiu', 't6', 't6', 1),
        ('andi', 't8', 't7', 0x1F),
        ('addu', 't9', 'zero', 'zero'),
        'cmp:',
        ('beq', 't9', 't8', 'match'),
        ('addu', 'at', 'a0', 't9'),
        ('lbu', 'v0', 2, 'at'),
        ('addu', 'at', 't6', 't9'),
        ('lbu', 'v1', 0, 'at'),
        ('addiu', 't9', 't9', 1),
        ('bne', 'v0', 'v1', 'skip'),
        ('nop',),
        ('b', 'cmp'),
        ('nop',),
        'match:',
        ('and', 'at', 't7', 'a1'),
        ('beqz', 'at', 'skip'),
        ('nop',),
        ('addu', 'v0', 't6', 't8'),
        ('jr', 'ra'),
        ('addiu', 'v1', 't8', 2),
        'skip:',
        ('addu', 't6', 't6', 't8'),
        'sk2:',
        ('lbu', 'at', 0, 't6'),
        ('addiu', 't6', 't6', 1),
        ('bnez', 'at', 'sk2'),
        ('nop',),
        ('b', 'ent'),
        ('nop',),
        'none:',
        ('jr', 'ra'),
        ('addu', 'v0', 'zero', 'zero'),
    ]


def box_lines(expand, buf):
    """BOX_TEXT: s1 = expand(*(s0 + 8)) (v0 is live: the delay slot of the jal set it)"""
    return [
        ('addiu', 'sp', 'sp', -24),
        ('sw', 'ra', 16, 'sp'),
        ('sw', 'v0', 20, 'sp'),
        ('lw', 'a0', 8, 's0'),
        ('lui', 'a1', hi(buf)),
        ('addiu', 'a1', 'a1', lo(buf)),
        ('addiu', 'a2', 'a1', CAP_B),
        ('jal', expand),
        ('addiu', 'a3', 'zero', 1),
        ('addu', 's1', 'v0', 'zero'),
        ('lw', 'ra', 16, 'sp'),
        ('lw', 'v0', 20, 'sp'),
        ('jr', 'ra'),
        ('addiu', 'sp', 'sp', 24),
    ]


def word(exe, va):
    return struct.unpack_from('<I', exe, va - names.EXE_BASE)[0]


def put(exe, va, data):
    o = va - names.EXE_BASE
    exe[o:o + len(data)] = data


def apply(exe, heap, d):
    """Put the dictionary + expand into the heap, hook the box widget's text.
    Returns (expand address, print_px buffer, its size) for vwf.print_px."""
    assert word(exe, BOX_TEXT) == 0x8e110008, 'box widget: lw s1, 8(s0)'
    head, blob = pack(d)
    idx = heap.put(head)
    blob_at = heap.put(blob)
    lst = lines(idx, blob_at)
    at = heap.alloc(len(asm.assemble(0x80000000, lst)))
    put(exe, at, asm.assemble(at, lst))
    expand = asm.labels(at, lst)['expand']
    nul = heap.put(b'\0' * 4)              # the byte before the box text buffer is a NUL: vwf box_measure
    buf_b = heap.alloc(CAP_B)               # knows its first line by it (a leading space is kept)
    assert buf_b == nul + 4
    box = heap.alloc(len(box_lines(expand, buf_b)) * 4)
    put(exe, box, asm.assemble(box, box_lines(expand, buf_b)))
    put(exe, BOX_TEXT, asm.assemble(BOX_TEXT, [('jal', box)]))
    buf_p = heap.alloc(CAP_P)
    return expand, buf_p, CAP_P


def dictionary(disc, recs=None):
    """the Dict of tl/names (raises ValueError on errors there)"""
    p = names.pairs(disc, recs)
    fam, giv = names.compose_sets(disc, recs)
    return build(p, fam, giv, names.NOT_ALONE, names.ALONE_OK)


if __name__ == '__main__':
    import iso, setup
    disc = iso.Disc(setup.CLEAN)
    recs = disc.records()
    d = dictionary(disc, recs)
    head, blob = pack(d)
    print('%d entries, %d first characters, %d + %d bytes' % (len(d.ent), len(head) // 4 - 1, len(head), len(blob)))
    for s in sys.argv[1:]:
        print(d.expand(names.jb(s)))
