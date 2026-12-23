"""Create the working folder script/ from your own disc image.

script/ holds the Japanese text extracted from the disc next to the English, so it is
generated on each machine and never distributed. Run this once after cloning (and
again after editing tl/), then tools/build.py.

usage: .venv/bin/python tools/setup.py [track01.bin]
"""
import hashlib, json, os, sys, unicodedata

sys.path.insert(0, os.path.dirname(__file__))
import iso, msgfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'script')
TL = os.path.join(ROOT, 'tl')
STEM = 'nobunaga_tenshouki_puk'
CLEAN = os.path.join(ROOT, STEM + '_track01.bin')
CLEAN_SHA1 = '61d3630f3f4576dd315b9daba3fc7e250b2e81f7'
# CD audio tracks 02-13: never patched, the built .cue points at them
AUDIO = [os.path.join(ROOT, '%s_track%02d.bin' % (STEM, n)) for n in range(2, 14)]
AUDIO_SHA1 = ['226c8e7f23b6142b7c5647c1e3da00fa67884676', '2e2dae1948658fba1244dada8602982ac4aa647c',
              'b28043ef3e84e79e27c29e0006a71b2b3d1976aa', '0c8461637397efa8f65af0cac12dceeed94bc1d7',
              'd89e1f00d26d614294e70cca588246c47cb86d66', '2e2a20888c1ccddf24e486b6f7f399b82c8337b7',
              '598f9d5861ed396918503f54d5e89d78fe641473', '1ca5c0b37351ce9d81d3caa3b049ef6988f4d1c4',
              'c77805230456ee1132e0a72ccfc78ca0e1eb891c', 'a6e111bab914b087416c54ec6a29b093713b4d9c',
              '022d12e8486d52a9e6ce8de9704ac8d1f48497c6', 'e3b676291c6906fc31e56ef69d18463ab80a4f82']


def sha1(path):
    h = hashlib.sha1()
    with open(path, 'rb') as f:
        while chunk := f.read(1 << 24):
            h.update(chunk)
    return h.hexdigest()


def check_clean(path, want=CLEAN_SHA1):
    digest = sha1(path)
    if digest != want:
        sys.exit('%s: SHA-1 %s does not match the clean dump (%s)' % (path, digest, want))


def kana(s, kata):
    """Half-width kana -> full-width hiragana (game default) or katakana (after ESC K/k)."""
    out = ''
    for ch in s:
        if 'ｦ' <= ch <= 'ﾟ':
            ch = unicodedata.normalize('NFKC', ch)
            if not kata and 'ァ' <= ch <= 'ヶ':
                ch = chr(ord(ch) - 0x60)
        out += ch
    # NFKC leaves dakuten as separate marks after kana: compose them
    return unicodedata.normalize('NFC', out.replace('゛', '゙').replace('゜', '゚'))


def readable(tokens):
    """Record tokens -> one readable string: text as Japanese, codes as {hex}, newline as \\n."""
    s, kata = '', False
    for k, v in tokens:
        if k == 't':
            s += kana(v.decode('cp932', 'replace'), kata)
        elif v == b'\n':
            s += '\\n'
        else:
            if v[:1] == b'\x1b' and len(v) > 1:
                kata = v[1:2] in b'Kk' or (kata and v[1:2] not in b'H')
            s += '{' + v.hex() + '}'
    return s


def export_messages(disc, recs):
    """script/msg/<FILE>_NN.json = [{'id', 'jp'}] (records with text only; BFILE block 0 is MESSAGE's copy)."""
    os.makedirs(os.path.join(SCRIPT, 'msg'), exist_ok=True)
    exe = disc.file(iso.EXE_NAME, recs)
    total = 0
    for which in msgfile.FILES:
        for b, rs in enumerate(msgfile.parse(disc.file(msgfile.path(which), recs), exe, which)):
            if which == 'BFILE' and b == 0:
                continue
            rows = []
            for i, r in enumerate(rs):
                t = msgfile.Parser(r).tokens()
                if any(k == 't' for k, _ in t):
                    rows.append({'id': b * 1000 + i, 'jp': readable(t)})
            total += len(rows)
            with open(os.path.join(SCRIPT, 'msg', '%s_%02d.json' % (which, b)), 'w', encoding='utf-8') as f:
                json.dump(rows, f, ensure_ascii=False, indent=0)
    return total


def export_help(disc, recs):
    """script/help.json = [{'id', 'jp'}] (HELPMES.BIN entries)."""
    import helpmes                       # here: helpmes imports tl, which imports setup
    ents = helpmes.entries(disc.file(helpmes.NAME, recs), disc.file(iso.EXE_NAME, recs))
    with open(os.path.join(SCRIPT, 'help.json'), 'w', encoding='utf-8') as f:
        json.dump([{'id': i, 'jp': helpmes.jp_str(e)} for i, e in enumerate(ents)], f, ensure_ascii=False, indent=0)
    return len(ents)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else CLEAN
    check_clean(path)
    if path == CLEAN:
        for p, want in zip(AUDIO, AUDIO_SHA1):
            check_clean(p, want)
    disc = iso.Disc(path)
    recs = disc.records()
    os.makedirs(SCRIPT, exist_ok=True)
    print('messages: %d records' % export_messages(disc, recs))
    print('help: %d entries' % export_help(disc, recs))
    print('script/ ready; now run tools/build.py')


if __name__ == '__main__':
    main()
