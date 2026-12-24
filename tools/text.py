"""MESSAGE.NB6 / BFILE.NB6 records <-> translation segments, English encoding and build-time word wrap.

A record (msgfile.Parser tokens) is a chain of structural codes (05 05 05 ends, 01 I/S/J) and segments:
maximal runs of text and inline codes (02 expressions = names/numbers, 01 C calls, ESC, 0a) that hold at
least one text token. The English replaces a whole segment; the structure is kept.

English syntax (tl/msg/*.txt, see tl.py):
  {C6}  {C6005}       call message id 6 (block 0) / 6005: must be in the Japanese segment
  {020164}            expression from the Japanese segment (hex as shown), e.g. a person's name
  %s %d               sprintf slots: exactly the Japanese segment's, in the same order (no other '%')
  \\n                  forced line break; \\p page break; \\s a space kept at a segment edge
  ~                   (whole segment) empty
The game does not wrap: the Japanese carries its own newlines (0a). The English is wrapped here with the
VWF advances (pixfont) at the box of its record (BOX overrides, else a guess from the Japanese lines).
"""
import os, re, struct, sys

sys.path.insert(0, os.path.dirname(__file__))
import msgfile, pixfont

STRUCT = (0x49, 0x53, 0x4a)            # 01 I / S / J: segment boundaries (with 05 05 05)
# measured boxes (filled in during the emulator pass): (file, block) -> (px, lines[, byte cap])
BOX = {}
PAGED = set()                          # (file, block) whose box pages (none known yet: the speech bubble
                                       # cuts lines past 3, so every box counts as one page until measured)
BIO_BOX = (240, 5)                     # BFILE odd records: 5 lines x 15 full-width chars (Japanese breaks
                                       # mid-word at 15, G: fixed frame, no paging)
SCREEN_PX = 272                        # widest guessed box: message windows (0x800854d0 callers) size
                                       # themselves from the longest line in BYTES (cols*8+16, centred);
                                       # vwf.py clamps that to 34 cols = 272 px inside (msg 4100: a 47-col
                                       # window at x < 0 crashed the game, session 14)
SPEECH_BOX = (160, 3)                  # officer speech bubble next to a portrait (measured, session 9)
INDENT = '\x7f'                        # one full-width space (16 px) at a line start, see encode
# guessed English widths / printed bytes of 02 expressions; officer/entity slot fields 0x64 full name,
# 0x65 family name, 0x66 given name (G); other terms are mostly numbers
NAME_PX = {0x64: 80, 0x65: 40, 0x66: 48}
NAME_B = {0x64: 16, 0x65: 8, 0x66: 10}
STR_PX, NUM_PX, CALL_PX = 64, 24, 24
STR_B, NUM_B, CALL_B = 12, 5, 8
EXPAND_MAX = 254                       # interpreter output buffer 0x8012b304 (overflow flag at 0xfe)
_TOK = re.compile(r'\{C(\d+)\}|\{(02[0-9a-f]+)\}')
_FMT = re.compile(r'%[sdu]')
_W = None


def is_struct(v):
    return v[:3] == msgfile.END or (v[:1] == b'\x01' and v[1] in STRUCT)


def items(rec):
    """Record -> [('code', bytes) | ('seg', [tokens])]; None if the record does not parse."""
    try:
        toks = msgfile.Parser(rec).tokens()
    except msgfile.ParseError:
        return None
    out, run = [], []

    def flush():
        if any(k == 't' for k, _ in run):
            out.append(('seg', list(run)))
        else:
            out.extend(('code', v) for _, v in run)
        run.clear()
    for k, v in toks:
        if k == 'c' and is_struct(v):
            flush()
            out.append(('code', v))
        else:
            run.append((k, v))
    flush()
    return out


def join(its):
    return b''.join(v if k == 'code' else b''.join(x for _, x in v) for k, v in its)


def inline(tokens):
    """The {C..}/{02..} tags a segment offers (list, with repeats)."""
    out = []
    for k, v in tokens:
        if k == 'c' and v[:2] == b'\x01\x43':
            out.append('{C%d}' % struct.unpack_from('<H', v, 2)[0])
        elif k == 'c' and v[:1] == b'\x02':
            out.append('{%s}' % v.hex())
    return out


def fmt_slots(tokens):
    return _FMT.findall(b''.join(v for k, v in tokens if k == 't').decode('cp932', 'replace'))


def seg_str(tokens):
    """Readable Japanese of a segment (kana as in setup.readable; calls as {C..}; ESC k = reading)."""
    import setup
    s, kata = '', False
    for k, v in tokens:
        if k == 't':
            s += setup.kana(v.decode('cp932', 'replace'), kata)
        elif v == b'\n':
            s += '\\n'
        elif v[:2] == b'\x01\x43':
            s += '{C%d}' % struct.unpack_from('<H', v, 2)[0]
        elif v[:1] == b'\x1b':
            kata = v[1:2] in (b'K', b'k') or (kata and v[1:2] != b'H')
            if v[1:2] == b'k':
                s += '{reading:}'
        else:
            s += '{%s}' % v.hex()
    return s


def segments(rec):
    """[tokens] of every segment of a record ([] if unparseable)."""
    return [v for k, v in items(rec) or [] if k == 'seg']


# ---------------------------------------------------------------- Japanese layout (box guesses)
def _jp_px(v):
    """Width in px of Japanese text bytes (SJIS / kana 16, ASCII 8)."""
    n, i = 0, 0
    while i < len(v):
        c = v[i]
        if 0x81 <= c <= 0x9f or 0xe0 <= c <= 0xfc:
            n += 16; i += 2
        else:
            n += 16 if 0xa6 <= c <= 0xdf else 8; i += 1
    return n


def jp_lines(tokens):
    """Widths (px) of the Japanese lines of a segment (names counted as 4 kanji, family/given 2)."""
    out, x = [], 0
    for k, v in tokens:
        if k == 't':
            x += _jp_px(v)
        elif v == b'\n':
            out.append(x); x = 0
        elif v[:1] == b'\x02' and len(v) >= 3 and 1 <= v[1] <= 0x19:
            x += 64 if v[2] == 0x64 else 32
        elif v[:1] == b'\x02':
            x += 24
    return out + [x]


_GUESS = {}


def guess_box(which, b, recs):
    """(px per record index, lines per record index) guessed from the Japanese of one block: a record's box
    is as wide as its widest line and as tall as its tallest segment, at least SPEECH_BOX (the portrait
    speech bubble, measured: 160 px x 3 lines, runtime word wrap, lines past 3 are lost, no paging)."""
    key = (which, b)
    if key not in _GUESS:
        widths, lines = [], []
        for r in recs:
            w, n = 0, 1
            for seg in segments(r):
                ls = jp_lines(seg)
                w, n = max(w, max(ls)), max(n, len(ls))
            widths.append(min(max(w, SPEECH_BOX[0]), SCREEN_PX))
            lines.append(max(n, SPEECH_BOX[1]))
        _GUESS[key] = (widths, lines)
    return _GUESS[key]


def box_of(which, b, i=0, recs=None):
    """Box (px, lines[, byte cap]) of record i of block b; None = no wrap (block 0 words, bio headers)."""
    if b == 0:
        return None
    if which == 'BFILE':
        return BIO_BOX if i % 2 else None
    if (which, b) in BOX:
        return BOX[(which, b)]
    if recs is None:
        return (256, 3)
    px, lines = guess_box(which, b, recs)
    return (min(-(-px[i] // 16) * 16, SCREEN_PX), lines[i])


def nopage(which, b):
    return (which, b) not in PAGED


# ---------------------------------------------------------------- English
def widths():
    global _W
    if _W is None:
        _W = {c: w for c, (_, w) in pixfont.glyphs().items()}
    return _W


def tag_px(t):
    if t.startswith('{C'):
        return CALL_PX
    v = bytes.fromhex(t[1:-1])
    if 1 <= v[1] <= 0x19 and len(v) > 2:
        return NAME_PX.get(v[2], NUM_PX)
    return STR_PX if 0x1a <= v[1] <= 0x1e else NUM_PX


def tag_b(t):
    if t.startswith('{C'):
        return CALL_B
    v = bytes.fromhex(t[1:-1])
    if 1 <= v[1] <= 0x19 and len(v) > 2:
        return NAME_B.get(v[2], NUM_B)
    return STR_B if 0x1a <= v[1] <= 0x1e else NUM_B


def word_px(w):
    """Width of a word in px; sprintf slots guessed (%s = a name, %d/%u = a number)."""
    W = widths()
    return sum(tag_px(t) if t[0] == '{' else (STR_PX if t == '%s' else NUM_PX) if len(t) == 2 else W.get(t, 8)
               for t in re.findall(r'\{[^}]*\}|%[sdu]|.', w))


def word_b(w):
    """Printed bytes of a word (names etc. guessed)."""
    n = sum(tag_b(m.group()) for m in _TOK.finditer(w))
    w = _TOK.sub('', w)
    return n + sum(STR_B if f == '%s' else NUM_B for f in _FMT.findall(w)) + len(_FMT.sub('', w))


def wrap(en, px=256, maxb=999, ind_n=0, ind_px=0, soft=False):
    """English -> list of pages, each a list of lines (words wrapped at px; \\n and \\p kept).
    The first ind_n lines of a page are ind_px narrower and start with INDENT marks.
    soft: a line this wrap ended (not the paragraph's last) ends with SOFT ('\\r')."""
    pages = []
    for p in en.split('\\p'):
        lines = []
        for para in p.strip(' ').split('\\n'):
            cur, x, nb = [], 0, 0
            for w in para.split(' '):
                add = word_px(w) + (widths()[' '] if cur else 0)
                addb = word_b(w) + (1 if cur else 0)
                lim = px - ind_px if len(lines) < ind_n else px
                if cur and (x + add > lim or nb + addb > maxb):
                    lines.append(' '.join(cur) + SOFT * soft); cur, x, nb = [w], word_px(w), word_b(w)
                else:
                    cur.append(w); x += add; nb += addb
            lines.append(' '.join(cur))
        pages.append([INDENT * (ind_px // 16) + ln if i < ind_n else ln for i, ln in enumerate(lines)])
    return pages


SOFT = '\r'          # soft line break (0x0D): the text box reflows from it once a line had to be
                     # wrapped at run time (a name/number longer than guessed; tools/vwf.py box_measure)


def layout(en, box=(256, 3)):
    """Wrapped English as the game string: lines joined by \\n (soft breaks inside a paragraph);
    \\p pads the page with empty lines."""
    pages = wrap(en, box[0], *box[2:], soft=True)
    for p in pages[:-1]:
        p += [''] * (-len(p) % box[1])
    return '\n'.join(ln for p in pages for ln in p).replace(SOFT + '\n', SOFT)


def count(en, box=(256, 3)):
    """(lines, pages) the box shows."""
    pg = wrap(en, box[0], *box[2:])
    return sum(map(len, pg)), sum(-(-len(p) // box[1]) for p in pg)


def encode(en, box=(256, 3)):
    """English segment -> segment bytes (after the check); box None = no wrap."""
    if en == '~':
        return b''
    s = en.replace('\\s', '\x00')
    s = layout(s, box) if box else s.replace('\\p', '\n\n').replace('\\n', '\n')
    s = s.replace('\x00', ' ')
    out, pos = bytearray(), 0
    for m in _TOK.finditer(s):
        out += pixfont.encode(s[pos:m.start()])
        if m.group(1):
            out += b'\x01\x43' + struct.pack('<H', int(m.group(1)))
        else:
            out += bytes.fromhex(m.group(2))
        pos = m.end()
    out += pixfont.encode(s[pos:])
    out = bytes(out).replace(INDENT.encode(), b'\x81\x40')
    return out


def button_line(tokens):
    """True when the Japanese ends with an empty line ("...?\\n "): the Yes/No windows (0x800b5060,
    0x800b5118) draw their buttons on it (window height = its line count)."""
    v = b''.join(v for _, v in tokens)
    s = v.replace(b'\x81\x40', b' ').rstrip(b' ')
    return s.endswith(b'\n') and not v.endswith(b'\n')


def check(tokens, en):
    """Errors of one English segment against its Japanese tokens."""
    if en == '~':
        return [] if not fmt_slots(tokens) else ['empty, but the Japanese has %s slots' % ''.join(fmt_slots(tokens))]
    errs = []
    plain = _TOK.sub('', en).replace('\\n', '').replace('\\p', '').replace('\\s', '')
    bad = sorted(set(c for c in plain if not (' ' <= c <= '~' or c in pixfont.EXTRA) or c in '{}\\'))
    if bad:
        errs.append('characters not allowed: %s' % ''.join(bad))
    have = inline(tokens)
    for t in set(m.group() for m in _TOK.finditer(en)):
        n = len(re.findall(re.escape(t), en))
        if n > have.count(t):
            errs.append('%s used %d times, Japanese has %d' % (t, n, have.count(t)))
    if _FMT.findall(plain) != fmt_slots(tokens) or plain.count('%') != len(fmt_slots(tokens)):
        errs.append('sprintf slots %s, Japanese has %s' % (''.join(_FMT.findall(plain)) or 'none',
                                                          ''.join(fmt_slots(tokens)) or 'none'))
    if '\n' in en or '\\n\\n' in en:
        errs.append('use \\p for a page break')
    return errs


def expanded(en, box=(256, 3)):
    """Rough printed size in bytes (names expanded)."""
    s = layout(en, box) if box else en
    n = sum(tag_b(m.group()) for m in _TOK.finditer(s))
    return n + len(_TOK.sub('', s))
