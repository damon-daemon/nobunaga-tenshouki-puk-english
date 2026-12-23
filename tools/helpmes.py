"""MSG/HELPMES.BIN (help texts): show, apply, check; used by setup.py / build.py.

File: 206 NUL-terminated SJIS entries, '\\n' (0a) line breaks; u16 offsets INDEX[207] in the EXE (last = end
of the text). The rest of the original file (99,248 B) is leftover C source, unused; the rebuilt file keeps
the original size (zero padded; loaded whole to 0x801b8000 by 0x80044128). u16 offsets -> text < 64 KB.
Viewer (session 6): on the map / in a command menu press Start -> help menu; its middle item (command help)
opens viewer 0x80042ec4 (window widget 0x1d, box 24,24 272x192; a topic = a run of entries = pages,
0x80112c94/5). Formatter 0x80042844 (topic -> entry via 0x80112c94; topics >= 0x8b use in-program strings
0x80112f78) copies the entry into a 1,026-byte stack buffer (it inserts NO line breaks; the Japanese has
explicit '\n'), keeps a column t1 (+1 per byte) and line t2 (+2 per '\n', and at t1 >= 35) only for the
keyword records: '@NNN@' = keyword NNN (decimal; id remap -1 at >= 0x36, -2 at >= 0x6f), word from the u32
pointer table 0x80112d28 (EXE strings, progstr's job) wrapped in ESC C3 .. ESC CF; record (10 B) id, x, y,
len, in 8-px cells (x = t1 + 3, y = t2 + 5); <= 33 per entry; a last record = the top right button (x 0x20,
y 3, len 4). Records are used only by the cursor frame 0x80042b78 (rect 0x800bf24c(x*8, y*8, len*8, 16));
keyword navigation is by index (0x80042d20).
patch(): **x and len in pixels** (t1 += width of each byte from the VWF width table; the 35 limit off;
x = t1 + 24; the frame drawn at even x - 2, width len + 4; the button record 256 / 32 px). Japanese text
measures as before (SJIS bytes are 8 px each). English is wrapped here in pixels (LINE_PX; keywords measured
with their English from progstr), so the English may hold only ASCII, macron letters and '●' (an SJIS trail
byte in ASCII range would be measured as its ASCII width).

tl/help.txt: '@<entry>' (0-205) then the English (lines joined with spaces), as tl.py. Syntax: '@NNN@'
keywords (only ones the Japanese entry uses; drawn in colour with a cursor frame 2 px around the word, so
write them inside the sentence or as a comma list, without brackets), '\\n' forced break, '\\p' blank
line, '●' bullet (16 px), ASCII + macron letters. Wrapped in pixels at LINE_PX, up to LINES lines.

usage:
    helpmes.py show [from] [to] [--todo]
    helpmes.py apply batch.txt
    helpmes.py check
"""
import os, re, struct, sys

sys.path.insert(0, os.path.dirname(__file__))
import msgfile, pixfont, setup, tl

NAME = 'MSG/HELPMES.BIN'
INDEX, COUNT = 0x801132cc, 206
WORDS = 0x80112d28                    # u32 pointers to keyword strings
WORDS_N = (0x80112f78 - WORDS) // 4   # up to the next table
FILE_SIZE = 99248                     # original size, kept
LINE_PX = 268                         # text from x 24 in the 272-px box
LINES = 11
BUF_MAX = 1000                        # formatter buffer 1,026 B (keyword prefix/suffix strings included)
REF_PX = 64                           # keyword width when nothing better is known
EXTRA = {'●': b'\x81\x9c'}            # non-ASCII allowed in the English
TL = os.path.join(setup.TL, 'help.txt')
_REF = re.compile(r'@(\d{3})@')


def entries(data, exe):
    """File -> list of entry bytes (without NUL)."""
    idx = struct.unpack_from('<%dH' % (COUNT + 1), exe, INDEX - msgfile.EXE_BASE)
    return [data[a:b - 1] for a, b in zip(idx, idx[1:])]


def build(ents):
    """Entry bytes -> (file bytes, index)."""
    data, idx = bytearray(), []
    for e in ents:
        if b'\0' in e:
            raise ValueError('NUL inside a help entry')
        idx.append(len(data)); data += e + b'\0'
    idx.append(len(data))
    if len(data) > 0xffff:
        raise ValueError('help text %d bytes > 64 KB (u16 offsets)' % len(data))
    return bytes(data).ljust(FILE_SIZE, b'\0'), idx


def set_index(exe, idx):
    struct.pack_into('<%dH' % (COUNT + 1), exe, INDEX - msgfile.EXE_BASE, *idx)


def word(exe, n):
    """Japanese keyword n (bytes) as the formatter looks it up."""
    v = n - 1 if n >= 0x36 else n
    v = n - 2 if v >= 0x6f else v
    p = struct.unpack_from('<I', exe, WORDS + 4 * v - msgfile.EXE_BASE)[0]
    o = p - msgfile.EXE_BASE
    return exe[o:exe.index(b'\0', o)]


def load():
    jp = os.path.join(setup.ROOT, 'extract', NAME)
    if os.path.exists(jp) and os.path.exists(msgfile.EXE):
        return entries(open(jp, 'rb').read(), open(msgfile.EXE, 'rb').read())
    import iso
    disc = iso.Disc(setup.CLEAN)
    recs = disc.records()
    return entries(disc.file(NAME, recs), disc.file(iso.EXE_NAME, recs))


def jp_str(e):
    return e.decode('cp932').replace('\r', '').replace('\n', '\\n')


# ---------------------------------------------------------------- program patch
KW_X = 0x800428fc                     # addiu v0, t1, 3      (record x = column + 3 cells)
KW_LOOP = 0x80042a04                  # keyword copy loop (len += 1 per byte) .. 0x80042a3c
KW_FULL = 0x80042a58                  # slti v0, v0, 0x23    (line full after a keyword)
CH_ADV = 0x80042acc                   # addiu v0, t1, 1 .. 35 check .. 0x80042ae4
BTN_X = (0x80042b08, 0x80042b34)      # addiu v0, zero, 0x20 (button record x)
BTN_LEN = 0x80042b48                  # addiu v0, zero, 4
FRAME = 0x80042bc4                    # sll a0, a0, 3 .. andi a2, a2, 0xfff8 (0x80042bdc)


def _w(exe, va):
    return struct.unpack_from('<I', exe, va - msgfile.EXE_BASE)[0]


def _put(exe, va, code):
    exe[va - msgfile.EXE_BASE:va - msgfile.EXE_BASE + len(code)] = code


def patch(exe, widths):
    """Keyword records in pixels (see the module doc). widths = VWF width table address (heap)."""
    import asm
    hi, lo = asm.hi(widths), asm.lo(widths)
    assert _w(exe, KW_X) == 0x25220003 and _w(exe, KW_FULL) == 0x28420023
    assert _w(exe, KW_LOOP + 0x10) == 0x90620000 and _w(exe, KW_LOOP + 0x34) == 0x1440fff6
    assert _w(exe, CH_ADV) == 0x25220001 and _w(exe, CH_ADV + 0x24) == 0x24a50001
    assert all(_w(exe, a) == 0x24020020 for a in BTN_X) and _w(exe, BTN_LEN) == 0x24020004
    assert _w(exe, FRAME) == 0x000420c0 and _w(exe, FRAME + 0x14) == 0x0c02fc93
    _put(exe, KW_X, asm.assemble(KW_X, [('addiu', 'v0', 't1', 24)]))
    _put(exe, KW_LOOP, asm.assemble(KW_LOOP, [
        ('lbu', 't5', 0, 'v1'),
        ('nop',),
        ('beqz', 't5', KW_LOOP + 0x3c),
        ('nop',),
        'loop:',
        ('lui', 't6', hi),
        ('addu', 't6', 't6', 't5'),
        ('lbu', 't6', lo, 't6'),
        ('sb', 't5', 0, 'a2'),
        ('lhu', 'v0', 0, 't0'),
        ('addiu', 'v1', 'v1', 1),
        ('addu', 'v0', 'v0', 't6'),
        ('sh', 'v0', 0, 't0'),
        ('lbu', 't5', 0, 'v1'),
        ('addiu', 'a2', 'a2', 1),
        ('bnez', 't5', 'loop'),        # delay slot = 0x80042a40 lhu v0, (t0): harmless either way
    ]))
    _put(exe, KW_FULL, asm.assemble(KW_FULL, [('addiu', 'v0', 'zero', 1)]))
    _put(exe, CH_ADV, asm.assemble(CH_ADV, [   # v1 = the byte just copied; t1 += its width
        ('lui', 't6', hi),
        ('addu', 't6', 't6', 'v1'),
        ('lbu', 't6', lo, 't6'),
        ('nop',),
        ('addu', 't1', 't1', 't6'),
        ('beq', 'zero', 'zero', CH_ADV + 0x24),
        ('nop',),
    ]))
    for a in BTN_X:
        _put(exe, a, asm.assemble(a, [('addiu', 'v0', 'zero', 0x100)]))
    _put(exe, BTN_LEN, asm.assemble(BTN_LEN, [('addiu', 'v0', 'zero', 32)]))
    _put(exe, FRAME, asm.assemble(FRAME, [
        ('addiu', 'a0', 'a0', -2),
        ('andi', 'a0', 'a0', 0xfffe),
        ('sll', 'a1', 'a1', 3),
        ('andi', 'a1', 'a1', 0xfff8),
        ('addiu', 'a2', 'a2', 4),
        ('jal', 0x800bf24c),
        ('andi', 'a2', 'a2', 0xfffe),
    ]))


# The cursor frame 0x80042b78 is shared with two menus that build their records in cells: the Controls
# Help list (0x80043a.., 2 columns of 6 at col 3 / 21) and the Command Help index (0x80043730.., 2
# columns of 11 keywords from 0x80112d28 at col s3*18+3, each line = a 2-byte kana group heading from
# the table 0x80016874 (kept by progstr) + a space + the keyword). patch() made the frame take x and
# len in px -> menus(): the records in px too (copy_px returns the keyword's px in t2), and the kana
# headings (Japanese reading order, meaningless for English labels) become 2 spaces: every line then
# starts with 3 spaces, which print_px's column rule (tools/namedict.py) turns into 3 columns (24 px).
COPY = 0x800436f4                     # copy(a0 dst, a1 src) -> v0 bytes
CTRL_COPY, CTRL_X, CTRL_LEN = 0x80043afc, (0x80043b34, 0x80043b38), 0x80043b70
IDX_COPY, IDX_X, IDX_LEN = 0x80043970, 0x800439a4, 0x800439c4
HEADINGS = 0x80016874


def copy_px(at, widths):
    import asm
    return asm.assemble(at, [
        ('addu', 'v0', 'zero', 'zero'),
        ('addu', 't2', 'zero', 'zero'),
        'loop:',
        ('lbu', 'v1', 0, 'a1'),
        ('addiu', 'a1', 'a1', 1),
        ('beqz', 'v1', 'done'),
        ('lui', 't3', asm.hi(widths)),
        ('addu', 't3', 't3', 'v1'),
        ('lbu', 't3', asm.lo(widths), 't3'),
        ('sb', 'v1', 0, 'a0'),
        ('addiu', 'a0', 'a0', 1),
        ('addiu', 'v0', 'v0', 1),
        ('b', 'loop'),
        ('addu', 't2', 't2', 't3'),
        'done:',
        ('jr', 'ra'),
        ('sb', 'zero', 0, 'a0'),
    ])


def menus(exe, heap):
    """Controls Help + Command Help index cursor records in px (see above)."""
    import asm
    jal = lambda va, t: asm.assemble(va, [('jal', t)])
    for va in (CTRL_COPY, IDX_COPY):
        assert exe[va - msgfile.EXE_BASE:va - msgfile.EXE_BASE + 4] == jal(va, COPY)
    assert _w(exe, CTRL_X[0]) == 0x24020003 and _w(exe, CTRL_X[1]) == 0x24020015
    assert _w(exe, CTRL_LEN) == 0xa6660000 and _w(exe, IDX_LEN) == 0xa6220000
    assert _w(exe, IDX_X + 12) == 0x24630006
    stub = heap.code(copy_px, heap.widths)
    for va in (CTRL_COPY, IDX_COPY):
        _put(exe, va, jal(va, stub))
    _put(exe, CTRL_X[0], asm.assemble(CTRL_X[0], [('addiu', 'v0', 'zero', 3 * 8)]))
    _put(exe, CTRL_X[1], asm.assemble(CTRL_X[1], [('addiu', 'v0', 'zero', 21 * 8)]))
    _put(exe, CTRL_LEN, asm.assemble(CTRL_LEN, [('sh', 't2', 0, 's3')]))
    _put(exe, IDX_LEN, asm.assemble(IDX_LEN, [('sh', 't2', 0, 's1')]))
    lead = 3 * 8 + 3 * 8                           # col 3 + 3 spaces = 3 columns
    _put(exe, IDX_X, asm.assemble(IDX_X, [         # v1 = s3 * 144 + lead
        ('sll', 'v1', 's3', 3),
        ('addu', 'v1', 'v1', 's3'),
        ('sll', 'v1', 'v1', 4),
        ('addiu', 'v1', 'v1', lead),
    ]))
    o = HEADINGS - msgfile.EXE_BASE
    n = exe.index(b'\0', o) - o
    assert n % 2 == 0 and exe[o:o + 2] == b'  ', n
    exe[o:o + n] = b' ' * n


# ---------------------------------------------------------------- English
_W = None


def char_px(c):
    global _W
    if _W is None:
        import vwf
        _W = vwf.widths()
    return sum(_W[b] for b in (EXTRA.get(c) or pixfont.encode(c)))


def kw_exe(exe):
    """{keyword n: px} measured from a (patched) program: its word as the formatter reads it."""
    import vwf
    w = vwf.widths()
    return {n: sum(w[b] for b in word(exe, n)) for n in range(1, WORDS_N + 2) if _word_ok(exe, n)}


def _word_ok(exe, n):
    try:
        word(exe, n); return True
    except (struct.error, ValueError, IndexError):
        return False


def kw_tool():
    """{keyword n: px} from tl/progstr (keywords are program strings) for the tool commands."""
    import json, progstr
    exe = open(msgfile.EXE, 'rb').read()
    rows = json.load(open(progstr.SCRIPT, encoding='utf-8')) if os.path.exists(progstr.SCRIPT) else []
    en = progstr.resolved(progstr.load_tl(), rows)
    out = {}
    for n in range(1, WORDS_N + 2):
        if not _word_ok(exe, n):
            continue
        v = n - 1 if n >= 0x36 else n
        v = n - 2 if v >= 0x6f else v
        p = struct.unpack_from('<I', exe, WORDS + 4 * v - msgfile.EXE_BASE)[0]
        e = en.get('PROG:%08x' % p)
        out[n] = sum(char_px(c) for c in e) if e is not None else REF_PX
    return out


def word_px(w, kw):
    return sum(kw.get(int(m.group(1)), REF_PX) for m in _REF.finditer(w)) + \
        sum(char_px(c) for c in _REF.sub('', w))


def wrap(en, kw):
    """English -> lines (words wrapped at LINE_PX pixels, keywords measured as their word)."""
    lines, sp = [], char_px(' ')
    for para in en.replace('\\p', '\\n\\n').split('\\n'):
        cur, npx = [], 0
        for w in para.strip(' ').split(' '):
            add = word_px(w, kw) + (sp if cur else 0)
            if cur and npx + add > LINE_PX:
                lines.append(' '.join(cur)); cur, npx = [w], word_px(w, kw)
            else:
                cur.append(w); npx += add
        lines.append(' '.join(cur))
    return lines


def encode(en, kw):
    s = '\n'.join(wrap(en, kw))
    return b''.join(EXTRA.get(c) or pixfont.encode(c) for c in s)


def check(jp, en):
    errs = []
    plain = _REF.sub('', en).replace('\\n', '').replace('\\p', '')
    bad = sorted(set(c for c in plain if not (' ' <= c <= '~' or c in EXTRA or c in pixfont.EXTRA) or c in '\\@'))
    if bad:
        errs.append('characters not allowed: %s' % ''.join(bad))
    have = set(_REF.findall(jp.decode('cp932')))
    extra = sorted(set(_REF.findall(en)) - have)
    if extra:
        errs.append('keywords not in the Japanese: %s' % ' '.join('@%s@' % x for x in extra))
    if len(_REF.findall(en)) > 33:
        errs.append('more than 33 keywords')
    return errs


def warn(jp, en, kw):
    out = []
    n = len(wrap(en, kw))
    if n > LINES:
        out.append('%d lines > %d' % (n, LINES))
    b = len(encode(en, kw)) + 8 * len(_REF.findall(en))
    if b > BUF_MAX:
        out.append('~%d bytes > %d' % (b, BUF_MAX))
    dropped = sorted(set(_REF.findall(jp.decode('cp932'))) - set(_REF.findall(en)))
    if dropped:
        out.append('keywords dropped: %s' % ' '.join('@%s@' % x for x in dropped))
    return out


def english(ents, tls=None, kw=None):
    """-> (entry bytes with the English, translated count, errors). kw: {keyword: px} (kw_exe)."""
    tls = tls if tls is not None else load_tl()
    kw = kw if kw is not None else kw_tool()
    out, errs, done = list(ents), [], 0
    for (i, _), en in sorted(tls.items()):
        if i >= len(ents):
            errs.append('help @%d: no such entry' % i); continue
        es = check(ents[i], en)
        if es:
            errs += ['help @%d: %s' % (i, e) for e in es]; continue
        out[i] = encode(en, kw); done += 1
    return out, done, errs


def load_tl():
    return tl.parse_tl(TL)


# ---------------------------------------------------------------- commands
def show(a=0, z=None, todo=False):
    ents, tls = load(), load_tl()
    for i, e in enumerate(ents):
        if i < a or (z is not None and i > z) or (todo and (i, 0) in tls):
            continue
        print('@%d\n%s' % (i, jp_str(e)))
        refs = sorted(set(_REF.findall(e.decode('cp932'))))
        if refs:
            exe = open(msgfile.EXE, 'rb').read() if os.path.exists(msgfile.EXE) else None
            if exe:
                print('# ' + ', '.join('@%s@ = %s' % (r, word(exe, int(r)).decode('cp932', 'replace'))
                                       for r in refs))
        print()


def apply(batch):
    ents = load()
    new = tl.parse_tl(batch)
    errs = []
    for (i, n), en in new.items():
        if n or i >= len(ents):
            errs.append('@%d.%d: no such entry' % (i, n))
        else:
            errs += ['@%d: %s' % (i, x) for x in check(ents[i], en)]
    if errs:
        sys.exit('\n'.join(errs) + '\n%d errors, nothing written' % len(errs))
    kw = kw_tool()
    for (i, _), en in new.items():
        for w in warn(ents[i], en, kw):
            print('warning @%d: %s' % (i, w))
    import fcntl
    os.makedirs(os.path.dirname(TL), exist_ok=True)
    with open(TL + '.lock', 'w') as lk:   # parallel workers share tl/help.txt
        fcntl.flock(lk, fcntl.LOCK_EX)
        recs = load_tl()
        recs.update(new)
        tmp = TL + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            for (i, _) in sorted(recs):
                f.write('@%d\n%s\n\n' % (i, recs[(i, 0)]))
        os.replace(tmp, TL)
    print('help: %d entries merged (%d in file)' % (len(new), len(recs)))


def check_all():
    ents, tls, kw = load(), load_tl(), kw_tool()
    out, done, errs = english(ents, tls, kw)
    for (i, _), en in sorted(tls.items()):
        if i < len(ents):
            for w in warn(ents[i], en, kw):
                print('warning @%d: %s' % (i, w))
    try:
        build(out)
    except ValueError as e:
        errs.append(str(e))
    print('\n'.join(errs))
    print('help: %d / %d entries translated, %d errors' % (done, len(ents), len(errs)))
    return not errs


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == 'show':
        nums = [int(x) for x in a[1:] if not x.startswith('--')]
        show(*(nums + [0, None])[:2], todo='--todo' in a)
    elif a[0] == 'apply':
        apply(a[1])
    elif a[0] == 'check':
        sys.exit(0 if check_all() else 1)
    elif a[0] == 'selftest':
        exe = open(msgfile.EXE, 'rb').read()
        data = open(os.path.join(setup.ROOT, 'extract', NAME), 'rb').read()
        ents = entries(data, exe)
        new, idx = build(ents)
        old_idx = list(struct.unpack_from('<%dH' % (COUNT + 1), exe, INDEX - msgfile.EXE_BASE))
        print('%d entries, index %s, text %s' % (len(ents), 'same' if idx == old_idx else 'DIFFERS',
                                                 'same' if new[:idx[-1]] == data[:idx[-1]] else 'DIFFERS'))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
