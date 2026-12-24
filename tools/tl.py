"""Translation files for MSG/MESSAGE.NB6 and MSG/BFILE.NB6: show, apply, check, stats; used by build.py.

tl/msg/<FILE>_NN.txt (FILE = MESSAGE or BFILE) holds the English (no Japanese) of block NN, one entry per
segment (text.py):

    # comment (a line starting with #)
    @<id>            segment 0 of message <id> (= block * 1000 + index)
    @<id>.<n>        segment n (a record holds alternatives / switch cases, one segment each)
    English text, possibly over several physical lines (joined with spaces).

Inline syntax: see text.py ({C6} calls, {020164} names/numbers, %s/%d, \\n, \\p, \\s, ~ = empty).
The game wraps nothing by itself: the build wraps every block but block 0 (words inserted into other
sentences) and the BFILE name headers at the record's box (text.box_of). BFILE block 0 is MESSAGE's copy.

Translation memory: a segment without English takes the English of a segment with the same Japanese in
the same file (explicit English always wins).

Blocks are named m3 / MESSAGE_03 / b12 / BFILE_12.
usage:
    tl.py show  m3 [from] [to] [--todo]   # Japanese segments (from/to = record indexes)
    tl.py apply m3 batch.txt              # validate a batch, merge it into tl/msg/MESSAGE_03.txt
    tl.py check [m3]                      # validate everything in tl/ (and the block sizes)
    tl.py stats
"""
import os, re, sys

sys.path.insert(0, os.path.dirname(__file__))
import msgfile, setup, text

TL_MSG = os.path.join(setup.TL, 'msg')
_REC = re.compile(r'@(\d+)(?:\.(\d+))?\s*$')
_JP = {}


def load(which):
    """Japanese record lists of one file (from extract/ or the clean disc)."""
    if which not in _JP:
        jp = os.path.join(setup.ROOT, 'extract', msgfile.path(which))
        if os.path.exists(jp) and os.path.exists(msgfile.EXE):
            data, exe = open(jp, 'rb').read(), open(msgfile.EXE, 'rb').read()
        else:
            import iso
            disc = iso.Disc(setup.CLEAN)
            recs = disc.records()
            data, exe = disc.file(msgfile.path(which), recs), disc.file(iso.EXE_NAME, recs)
        _JP[which] = msgfile.parse(data, exe, which)
    return _JP[which]


def blocks_of(which):
    """Block numbers that hold translatable text (BFILE 0 = MESSAGE 0)."""
    n = msgfile.FILES[which][3]
    return range(1 if which == 'BFILE' else 0, n)


def key(s):
    """'m3' / 'MESSAGE_03' / 'b12' -> ('MESSAGE', 3)"""
    m = re.match(r'(?i)(m|message|b|bfile)_?(\d+)$', s)
    if not m:
        sys.exit('block name: m3 / MESSAGE_03 / b12 / BFILE_12, not %r' % s)
    which = 'MESSAGE' if m.group(1).lower().startswith('m') else 'BFILE'
    b = int(m.group(2))
    if b not in blocks_of(which):
        sys.exit('%s has no translatable block %d' % (which, b))
    return which, b


def jp_block(which, b):
    """{(id, n): segment tokens} of block b."""
    out = {}
    for i, r in enumerate(load(which)[b]):
        for n, seg in enumerate(text.segments(r)):
            out[(b * 1000 + i, n)] = seg
    return out


def box(which, b, i=0):
    return text.box_of(which, b, i, load(which)[b])


# ---------------------------------------------------------------- tl files
def tl_path(which, b):
    return os.path.join(TL_MSG, '%s_%02d.txt' % (which, b))


def parse_tl(path):
    """-> {(id, n): English}"""
    out, k, buf = {}, None, []

    def flush():
        if k is not None:
            out[k] = ' '.join(x.strip() for x in buf if x.strip())
    if not os.path.exists(path):
        return out
    for ln in open(path, encoding='utf-8'):
        ln = ln.rstrip('\n')
        if ln.startswith('#'):
            continue
        m = _REC.match(ln)
        if m:
            flush()
            k, buf = (int(m.group(1)), int(m.group(2) or 0)), []
            if k in out:
                raise ValueError('%s: @%d.%d twice' % (path, *k))
        elif k is not None:
            buf.append(ln)
        elif ln.strip():
            raise ValueError('%s: text before the first @ line: %r' % (path, ln))
    flush()
    return out


def write_tl(which, b, recs):
    os.makedirs(TL_MSG, exist_ok=True)
    with open(tl_path(which, b), 'w', encoding='utf-8') as f:
        for (mid, n) in sorted(recs):
            f.write('@%d%s\n%s\n\n' % (mid, '.%d' % n if n else '', recs[(mid, n)]))


def load_tls(which, only=None):
    return {b: parse_tl(tl_path(which, b)) for b in blocks_of(which) if only is None or b == only}


def memory(which, tls):
    """{Japanese string: English} from every explicit segment of one file."""
    tm = {}
    for b, recs in tls.items():
        jp = jp_block(which, b) if recs else {}
        for k, en in recs.items():
            if k in jp:
                tm.setdefault(text.seg_str(jp[k]), en)
    return tm


def warn(which, b, k, toks, en):
    out = []
    if en == '~':
        return out
    bx = box(which, b, k[0] % 1000)
    if bx:
        lines, pages = text.count(en, bx)
        jl = len(text.jp_lines(toks))
        if text.nopage(which, b) and lines > bx[1]:
            out.append('%d lines > %d (box does not page)' % (lines, bx[1]))
        elif pages > -(-jl // bx[1]) + 1:
            out.append('%d pages (Japanese %d lines)' % (pages, jl))
    if text.expanded(en, bx) > text.EXPAND_MAX:
        out.append('~%d bytes printed > %d' % (text.expanded(en, bx), text.EXPAND_MAX))
    return ['%s @%d.%d: %s' % (which, *k, w) for w in out]


# ---------------------------------------------------------------- build
def english_blocks(which, tls=None):
    """-> (record lists of one file with the English segments, translated count, errors)."""
    blocks = load(which)
    tls = tls if tls is not None else load_tls(which)
    tm = memory(which, tls)
    out, errs, done = [], [], 0
    for b, recs in enumerate(blocks):
        if b not in blocks_of(which):
            out.append(list(recs)); continue
        jp = jp_block(which, b)
        en_b = tls.get(b, {})
        errs += ['%s @%d.%d: no such segment' % (which, *k) for k in en_b if k not in jp]
        new = []
        for i, r in enumerate(recs):
            its = text.items(r)
            if its is None:
                new.append(r); continue
            n = 0
            for j, (kind, v) in enumerate(its):
                if kind != 'seg':
                    continue
                k = (b * 1000 + i, n)
                n += 1
                en = en_b.get(k, tm.get(text.seg_str(v)))
                if en is None:
                    continue
                es = text.check(v, en)
                if es:
                    errs += ['%s @%d.%d: %s' % (which, *k, e) for e in es]
                    continue
                its[j] = ('code', text.encode(en, box(which, b, i)) + (b'\n ' if text.button_line(v) else b''))
                done += 1
            new.append(text.join(its))
        out.append(new)
    return out, done, errs


# ---------------------------------------------------------------- commands
def show(which, b, a=0, z=None, todo=False):
    jp = jp_block(which, b)
    tls = load_tls(which)
    recs = tls[b]
    tm = memory(which, tls)
    calls = set()
    for (mid, n), toks in sorted(jp.items()):
        i = mid % 1000
        if i < a or (z is not None and i > z):
            continue
        s = text.seg_str(toks)
        if todo and ((mid, n) in recs or s in tm):
            continue
        print('@%d%s\n%s\n' % (mid, '.%d' % n if n else '', s))
        calls.update(int(m.group(1)) for m in re.finditer(r'\{C(\d+)\}', s))
    if calls:
        print('# calls:')
        for c in sorted(calls):
            print('#   {C%d} = %s' % (c, legend(which, c, tm=tm)[:240]))


def legend(which, c, depth=0, tm=None):
    """What call c prints: its alternatives (English if translated, else Japanese); a record without
    text of its own shows where it branches (-> C4 = ...). Block 0 is read from MESSAGE."""
    which = 'MESSAGE' if c < 1000 else which
    b, blocks = c // 1000, load(which)
    if b >= len(blocks) or c % 1000 >= len(blocks[b]):
        return '?'
    segs = jp_block(which, b)
    en = parse_tl(tl_path(which, b))
    if tm is None:
        tm = memory(which, load_tls(which))
    alts = [en.get(k) or tm.get(text.seg_str(t), text.seg_str(t)) for k, t in sorted(segs.items()) if k[0] == c]
    if alts:
        return ' | '.join(alts)
    if depth > 1:
        return '?'
    toks = msgfile.Parser(blocks[b][c % 1000]).tokens()
    outs = []
    for kind, v in toks:
        if kind == 'c' and v[:1] == b'\x01' and v[1] in (0x43, 0x4a):
            t = int.from_bytes(v[2:4], 'little')
            if 'C%d' % t not in outs:
                outs.append('C%d' % t)
    if not outs:
        ex = sorted(set('{%s}' % v.hex() for kind, v in toks if kind == 'c' and v[:1] == b'\x02'))
        return 'a name/value: ' + ' | '.join(ex) if ex else '(nothing)'
    return 'branches to ' + ', '.join('%s = %s' % (o, legend(which, int(o[1:]), depth + 1, tm)[:60])
                                      for o in outs)


def apply(which, b, batch):
    jp = jp_block(which, b)
    new = parse_tl(batch)
    errs = []
    for k, en in new.items():
        if k not in jp:
            errs.append('@%d.%d: no such segment in %s block %d' % (*k, which, b))
        else:
            errs += ['@%d.%d: %s' % (*k, x) for x in text.check(jp[k], en)]
    if errs:
        sys.exit('\n'.join(errs) + '\n%d errors, nothing written' % len(errs))
    for k, en in new.items():
        for w in warn(which, b, k, jp[k], en):
            print('warning ' + w)
    recs = parse_tl(tl_path(which, b))
    recs.update(new)
    write_tl(which, b, recs)
    print('%s block %d: %d segments merged (%d in file)' % (which, b, len(new), len(recs)))


def check(only=None):
    errs, done = [], 0
    for which in msgfile.FILES:
        if only and only[0] != which:
            continue
        tls = load_tls(which, only[1] if only else None)
        out, d, e = english_blocks(which, tls)
        done += d; errs += e
        for b, recs in tls.items():
            jp = jp_block(which, b) if recs else {}
            for k, en in sorted(recs.items()):
                if k in jp:
                    for w in warn(which, b, k, jp[k], en):
                        print('warning ' + w)
        try:
            sp = msgfile.split_blocks(out)
            print('%s: %d blocks after the split' % (which, len(sp)))
        except ValueError as ex:
            errs.append('%s: %s' % (which, ex))
    print('\n'.join(errs))
    print('%d segments translated, %d errors' % (done, len(errs)))
    return not errs


def stats():
    tot = done = 0
    for which in msgfile.FILES:
        tls = load_tls(which)
        tm = memory(which, tls)
        for b in blocks_of(which):
            jp = jp_block(which, b)
            n = len(jp)
            d = sum(1 for k, t in jp.items() if k in tls[b] or text.seg_str(t) in tm)
            tot, done = tot + n, done + d
            print('%-7s %02d: %5d / %5d' % (which, b, d, n))
    print('total     : %5d / %5d (%.1f%%)' % (done, tot, 100.0 * done / max(tot, 1)))


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == 'show':
        nums = [int(x) for x in a[2:] if not x.startswith('--')]
        show(*key(a[1]), *(nums + [0, None])[:2], todo='--todo' in a)
    elif a[0] == 'apply':
        apply(*key(a[1]), a[2])
    elif a[0] == 'check':
        sys.exit(0 if check(key(a[1]) if len(a) > 1 else None) else 1)
    elif a[0] == 'stats':
        stats()
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
