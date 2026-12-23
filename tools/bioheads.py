"""English for the officer-file name headers (even records of BFILE blocks 1-22:
"NAME {ESC k}READING{ESC H}\\nBORN～DIED") from the name dictionary (tools/names.py pairs), so they
always match the names drawn in game: "Oda Nobunaga\\n1534-1582".

Writes the records into tl/msg/BFILE_NN.txt (an existing record that differs from the generated one
is replaced only with --force). Headers whose name the dictionary does not know are listed: translate
those by hand (tl.py apply). Re-run after changing tl/names/officers.json.

usage: .venv/bin/python tools/bioheads.py [--force]
"""
import os, re, sys

sys.path.insert(0, os.path.dirname(__file__))
import iso, names, setup, text, tl

YEARS = re.compile(r'\s*(\S+?)～(\S+?)\s*$')
# header spellings that differ from the scenario files (which use gaiji for 宗我部)
ALIAS = {'長宗我部': '[ec8c][ec8d][ec8e]', '香宗我部': '[ec8f][ec8d][ec8e]', '安部元真': '安倍元真'}


def years(a, b):
    q = lambda y: '?' if set(y) <= set('?？') else y
    return '%s-%s' % (q(a), q(b))


def english(name, p):
    if name in p:
        return p[name]
    for k in range(1, len(name)):
        if name[:k] in p and name[k:] in p:
            return p[name[:k]] + ' ' + p[name[k:]]
    return None


def split(tokens):
    """header tokens -> (Japanese name, born, died) or None"""
    name, reading, tail, state = b'', b'', b'', 0
    for k, v in tokens:
        if v[:1] == b'\x1b':
            state = 1 if v[1:2] == b'k' else state
            continue
        if v == b'\n':
            state = 2
            continue
        if k != 't':
            return None
        if state == 0:
            name += v
        elif state == 1:
            reading += v
        elif state == 2:
            tail += v
    m = YEARS.match(names.jp(tail)) or YEARS.search(names.jp(reading))   # 21010: years on the reading line
    if not m:
        return None
    name = names.jp(name).strip().replace('　', '')
    for a, b in ALIAS.items():
        name = name.replace(a, b)
    return name, m.group(1), m.group(2)


def main():
    force = '--force' in sys.argv
    disc = iso.Disc(setup.CLEAN)
    p = names.pairs(disc, disc.records())
    written, kept, unknown = 0, 0, []
    for b in tl.blocks_of('BFILE'):
        recs = tl.parse_tl(tl.tl_path('BFILE', b))
        for (mid, n), tokens in sorted(tl.jp_block('BFILE', b).items()):
            if mid % 2 or n:
                continue
            h = split(tokens)
            en = h and english(h[0], p)
            if not en:
                unknown.append('@%d %s' % (mid, text.seg_str(tokens)))
                continue
            en = '%s\\n%s' % (en, years(h[1], h[2]))
            k = (mid, 0)
            if k in recs and recs[k] != en and not force:
                kept += 1
                continue
            written += recs.get(k) != en
            recs[k] = en
        tl.write_tl('BFILE', b, recs)
    print('%d name headers written, %d hand-edited kept, %d unknown:' % (written, kept, len(unknown)))
    print('\n'.join(unknown))


if __name__ == '__main__':
    main()
