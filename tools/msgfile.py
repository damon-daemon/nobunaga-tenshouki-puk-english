"""MSG/MESSAGE.NB6 (14 blocks) and MSG/BFILE.NB6 (23 blocks, officer bios): Koei message script.

File layout: block b sits at the u32 file offset table OFF_TAB[b] (EXE) and is u32 SIZE_TAB[b] bytes long;
blocks are sector-aligned, the file is padded to a sector. Block = u16 block-relative offsets, count = first
offset / 2 (no count word), then the records. Message id = block * 1000 + index. Block 0 (grammar words,
identical in both files; the game reads MESSAGE's) is resident at 0x801b2000 in a fixed 0x1f40 slot (zero
padded); other blocks load at 0x801b3f40 (one at a time; gp+0xfb8 picks BFILE for blocks >= 1).

Record = segments, each ending in 05 05 05. Interpreter 0x80082ea4 (text loop 0x80082fa8, control 0x80082d38):
  01 'I' cond      if cond false skip to after the next "X 05 05", else print the segment and end
  01 'S' expr      skip expr segments
  01 'C' u16       call message id      01 'J' u16   jump to message id
  02 ...           expression printed as text (names, numbers)
  1b x             ESC: H = half-width kana shown as hiragana (default), K/k = katakana, C/W passed on
  0a               newline (08, 09 also passed to the renderer); other bytes < 0x20 ignored
  0xa6-0xdf        half-width kana -> full-width hira/kata; other bytes >= 0x20: SJIS (2 bytes) / ASCII
cond := cmp (06 op cmp)* ; cmp := expr [04 op expr] ; expr := term (03 op term)*
term := 02 v args(kind_of(v)) | digit{1,5}. One expanded message <= 254 bytes (buffer 0x8012b304).
Details: notes/survey/partB_text.md.
"""
import os, struct, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(ROOT, 'extract', 'SLPS_009.80')
EXE_BASE = 0x80010000 - 0x800             # va - file offset
# which: (ISO path, offset table, size table, blocks)
FILES = {'MESSAGE': ('MSG/MESSAGE.NB6', 0x8012b424, 0x8012b45c, 14),
         'BFILE': ('MSG/BFILE.NB6', 0x8012b494, 0x8012b4f0, 23)}
END = b'\x05\x05\x05'
ALIGN = 2048
BLOCK0_SLOT = 0x1f40                      # resident block 0 (fixed size, zero padded)


def path(which):
    return FILES[which][0]


def tables(exe, which):
    """(file offsets, sizes) of the blocks of one file, from the EXE image (bytes)."""
    _, ot, st, n = FILES[which]
    return (list(struct.unpack_from('<%dI' % n, exe, ot - EXE_BASE)),
            list(struct.unpack_from('<%dI' % n, exe, st - EXE_BASE)))


def blocks(data, exe, which):
    """Block bytes of one file."""
    offs, sizes = tables(exe, which)
    return [data[o:o + n] for o, n in zip(offs, sizes)]


def records(blk, b=None):
    """Record bytes of a block (block 0: without its zero padding)."""
    n = struct.unpack_from('<H', blk, 0)[0] // 2
    offs = struct.unpack_from('<%dH' % n, blk, 0)
    end = len(blk.rstrip(b'\0')) if b == 0 else len(blk)
    ends = list(offs[1:]) + [end]
    return [blk[a:e] for a, e in zip(offs, ends)]


def parse(data, exe, which):
    """File -> list of record lists."""
    return [records(blk, b) for b, blk in enumerate(blocks(data, exe, which))]


class ParseError(Exception):
    pass


def kind_of(v):
    """Operand kind after 02 v (term 0x800824a4): 'off' officer slot + field byte (+1 after 0x0e), 'f' field
    byte, 'num' digits, 'a'/'aa' one/two "02 nn" args, '' none."""
    if 1 <= v <= 0x0a:
        return 'off'
    if v <= 0x19:
        return 'f'                        # castle/other entity slots + field byte
    if v in (0x29, 0x2a):
        return 'num'
    if 0x2b <= v <= 0x2f:
        return 'aa'
    if v in (0x32, 0x33):
        return 'a'
    return ''                             # 1a-28 string/number params, callbacks; 30, 31


class Parser:
    """Splits a record into tokens: ('t', bytes) text, ('c', bytes) code (kept verbatim)."""

    def __init__(self, b):
        self.b, self.i = b, 0

    def peek(self, k=0):
        return self.b[self.i + k] if self.i + k < len(self.b) else None

    def take(self, n=1):
        s = self.b[self.i:self.i + n]
        if len(s) < n:
            raise ParseError('eof at %#x' % self.i)
        self.i += n
        return s

    def digits(self):
        k = 0
        while k < 4 and self.peek() is not None and 0x30 <= self.peek() <= 0x39:
            self.take(); k += 1

    def term(self):
        c = self.peek()
        if c == 2:
            v = self.take(2)[1]
            k = kind_of(v)
            if k == 'off':
                if self.take()[0] == 0x0e:
                    self.take()
            elif k == 'f':
                self.take()
            elif k == 'num':
                if self.peek() is None or not 0x30 <= self.peek() <= 0x39:
                    raise ParseError('num at %#x' % self.i)
                self.take(); self.digits()
            elif k in ('a', 'aa'):
                for _ in k:
                    if self.peek() != 2:
                        raise ParseError('arg at %#x' % self.i)
                    self.take(2)
        elif c is not None and 0x30 <= c <= 0x39:
            self.take(); self.digits()
        else:
            raise ParseError('term %r at %#x' % (c, self.i))

    def expr(self):
        self.term()
        while self.peek() == 3:
            self.take(2); self.term()

    def cmp(self):
        self.expr()
        if self.peek() == 4:
            self.take(2); self.expr()

    def cond(self):
        self.cmp()
        while self.peek() == 6:
            self.take(2); self.cmp()

    def tokens(self):
        out, txt = [], bytearray()

        def code(s):
            if txt:
                out.append(('t', bytes(txt))); txt.clear()
            out.append(('c', self.b[s:self.i]))

        while self.i < len(self.b):
            s, c = self.i, self.b[self.i]
            if c == 5 and self.b[s:s + 3] == END:
                self.i += 3; code(s)
            elif c == 1:
                op = self.take(2)[1]
                if op == 0x49:
                    self.cond()
                elif op == 0x53:
                    self.expr()
                elif op in (0x43, 0x4a):
                    self.take(2)
                code(s)
            elif c == 2:
                self.expr(); code(s)
            elif c == 0x1b:
                self.take(2); code(s)
            elif c < 0x20:
                self.i += 1; code(s)
            elif 0x81 <= c <= 0x9f or 0xe0 <= c <= 0xfc:
                txt += self.take(2)
            else:
                txt += self.take()
        if txt:
            out.append(('t', bytes(txt)))
        return out


# ---- build path -------------------------------------------------------------------------------------------
def build_block(recs, b=None):
    """Records -> block bytes: u16 offsets, records (block 0 padded to its fixed slot)."""
    head = 2 * len(recs)
    offs, pos = [], head
    for r in recs:
        offs.append(pos); pos += len(r)
    if pos > 0xffff:
        raise ValueError('block too big for u16 offsets: %d' % pos)
    blk = struct.pack('<%dH' % len(recs), *offs) + b''.join(recs)
    if b == 0:
        if len(blk) > BLOCK0_SLOT:
            raise ValueError('block 0: %d > %d bytes' % (len(blk), BLOCK0_SLOT))
        blk = blk.ljust(BLOCK0_SLOT, b'\0')
    return blk


def build(blks):
    """Record lists -> (file bytes, offsets, sizes)."""
    data, offs, sizes = bytearray(), [], []
    for b, recs in enumerate(blks):
        blk = build_block(recs, b)
        data += bytes(-len(data) % ALIGN)
        offs.append(len(data)); sizes.append(len(blk))
        data += blk
    data += bytes(-len(data) % ALIGN)
    return bytes(data), offs, sizes


BLOCK_MAX = 0x40c0                        # current-block slot 0x801b3f40..0x801b8000 (next fixed user: the
                                          # generic load buffer 0x801b8000; G: may be live at the same time)
MAX_BLOCKS = 65                           # ids are u16: block * 1000 + index
# relocated tables (more blocks than the EXE tables hold): end of the kanji font, which kanji.py frees
# (phase 3; until then the rarest glyphs there are overwritten). kanji.py must keep this range.
TABLE_AT = {'MESSAGE': 0x8012ac00, 'BFILE': 0x8012ae88}
TABLE_END = 0x8012b10c
# loader 0x80081d60, block != 0 path: (lui, lw) pairs that read the offset / size tables
LOADER = {'MESSAGE': ((0x80081e34, 0x80081e3c), (0x80081e58, 0x80081e60)),
          'BFILE': ((0x80081dbc, 0x80081dc4), (0x80081de0, 0x80081de8))}


def refs(rec):
    """[(op, id)] of the C (0x43) / J (0x4a) commands in a record ([] for unparseable records)."""
    try:
        toks = Parser(rec).tokens()
    except ParseError:
        return []
    return [(v[1], struct.unpack_from('<H', v, 2)[0]) for k, v in toks if k == 'c' and v[:1] == b'\x01'
            and v[1] in (0x43, 0x4a)]


def retarget(rec, new_id):
    """Rewrite C/J operands through new_id {old id: new id}."""
    try:
        toks = Parser(rec).tokens()
    except ParseError:
        return rec
    out = []
    for k, v in toks:
        if k == 'c' and v[:1] == b'\x01' and v[1] in (0x43, 0x4a):
            t = struct.unpack_from('<H', v, 2)[0]
            v = v[:2] + struct.pack('<H', new_id.get(t, t))
        out.append(v)
    return b''.join(out)


def stub(i):
    return b'\x01J' + struct.pack('<H', i) + END


def _callees(b, recs, i):
    """Same-block C targets of record i, transitively (indexes)."""
    seen, todo = set(), [i]
    while todo:
        for op, t in refs(recs[todo.pop()]):
            if op == 0x43 and t // 1000 == b and t % 1000 not in seen and t % 1000 < len(recs):
                seen.add(t % 1000); todo.append(t % 1000)
    seen.discard(i)
    return seen


def split_blocks(blocks, limit=BLOCK_MAX):
    """blocks: record lists of one file. Blocks over the limit move records (from the end) to overflow blocks
    after the last one and keep a J stub at the old index (old ids stay valid). C targets never move (a C
    return may not reload the block): every overflow block gets its own copies of the callees its records
    need. Returns the new record lists."""
    blocks = [list(r) for r in blocks]
    build_block(blocks[0], 0)                 # raises if block 0 outgrows its slot
    over, new_id = [], {}                     # over: [[(source block, moved idx)], {callee ids}] first-fit
    for b in range(1, len(blocks)):
        recs = blocks[b]
        size = len(build_block(recs))
        if size <= limit:
            continue
        called = set()
        for i in range(len(recs)):
            called |= _callees(b, recs, i)
        for i in reversed(range(len(recs))):
            if size <= limit:
                break
            if i in called or len(recs[i]) <= len(stub(0)):
                continue
            need = {b * 1000 + j for j in _callees(b, recs, i)}
            for ob in over:
                if len(build_block([blocks[c][j] for c, j in ob[0] + [(b, i)]] +
                                   [blocks[x // 1000][x % 1000] for x in ob[1] | need])) <= limit:
                    break
            else:
                ob = [[], set()]; over.append(ob)
            ob[0].append((b, i)); ob[1] |= need
            new_id[b * 1000 + i] = None
            size -= len(recs[i]) - len(stub(0))
    if len(blocks) + len(over) > MAX_BLOCKS:
        raise ValueError('%d blocks > %d' % (len(blocks) + len(over), MAX_BLOCKS))
    local = []
    for n, (moved, need) in enumerate(over):
        nb = (len(blocks) + n) * 1000
        new_id.update((b * 1000 + i, nb + k) for k, (b, i) in enumerate(moved))
        local.append({x: nb + len(moved) + k for k, x in enumerate(sorted(need))})
    out = [[retarget(stub(new_id[b * 1000 + i]) if b * 1000 + i in new_id else r, new_id)
            for i, r in enumerate(recs)] for b, recs in enumerate(blocks)]
    for (moved, need), loc in zip(over, local):
        ids = {**new_id, **loc}
        out.append([retarget(blocks[x // 1000][x % 1000], ids) for x in
                    [b * 1000 + i for b, i in moved] + sorted(need)])
    for b, recs in enumerate(out[1:], 1):
        n = len(build_block(recs))
        if n > limit:
            raise ValueError('block %d still %d bytes' % (b, n))
    return out


def _set_hilo(exe, at, va):
    """Patch a lui + addiu/lw pair (register fields kept) to address va."""
    hi, lo = (va + 0x8000) >> 16, va & 0xffff
    for a, v in zip(at, (hi, lo)):
        w = struct.unpack_from('<I', exe, a - EXE_BASE)[0]
        struct.pack_into('<I', exe, a - EXE_BASE, (w & 0xffff0000) | v)


def set_tables(exe, which, offs, sizes):
    """Write the block tables of one file into the EXE (bytearray). More blocks than the EXE tables hold ->
    tables at TABLE_AT[which] and the loader repointed (its block-0 path keeps reading entry 0 of the old
    MESSAGE table, which stays written)."""
    _, ot, st, n = FILES[which]
    k = len(offs)
    if k <= n:
        offs = offs + [0] * (n - k); sizes = sizes + [0] * (n - k)
        struct.pack_into('<%dI' % n, exe, ot - EXE_BASE, *offs)
        struct.pack_into('<%dI' % n, exe, st - EXE_BASE, *sizes)
        return
    struct.pack_into('<%dI' % n, exe, ot - EXE_BASE, *offs[:n])
    struct.pack_into('<%dI' % n, exe, st - EXE_BASE, *sizes[:n])
    at = TABLE_AT[which]
    lim = min([TABLE_END] + [a for a in TABLE_AT.values() if a > at])
    if at + 8 * k > lim:
        raise ValueError('%s: %d block tables do not fit at %#x' % (which, k, at))
    struct.pack_into('<%dI' % k, exe, at - EXE_BASE, *offs)
    struct.pack_into('<%dI' % k, exe, at + 4 * k - EXE_BASE, *sizes)
    _set_hilo(exe, LOADER[which][0], at)
    _set_hilo(exe, LOADER[which][1], at + 4 * k)


def main():
    """Self test on extract/: every record parses and round-trips, both files rebuild byte-identically."""
    exe = open(EXE, 'rb').read()
    for which in FILES:
        data = open(os.path.join(ROOT, 'extract', path(which)), 'rb').read()
        blks = parse(data, exe, which)
        bad = total = 0
        for b, recs in enumerate(blks):
            for i, r in enumerate(recs):
                total += 1
                try:
                    assert b''.join(v for _, v in Parser(r).tokens()) == r
                except (ParseError, AssertionError) as e:
                    bad += 1
                    print(which, b * 1000 + i, e, r[:40].hex(' '))
        new, offs, sizes = build(blks)
        same = new == data and (offs, sizes) == tables(exe, which)
        print('%s: %d records, %d bad, rebuild %s' % (which, total, bad, 'identical' if same else 'DIFFERS'))
        if bad or not same:
            sys.exit(1)


if __name__ == '__main__':
    main()
