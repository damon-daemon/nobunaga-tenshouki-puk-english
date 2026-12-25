"""Rebuild track 1 of the disc with the translation and produce a patch.

Output: build/nobunaga_tenshouki_puk_en_track01.bin, a .cue next to it that pairs it with the
clean audio tracks 02-13 in the project folder (boots in an emulator), and
build/nobunaga_tenshouki_puk_en.xdelta (clean track 1 -> English track 1; tracks 2-13 are not changed).

usage: .venv/bin/python tools/build.py [clean_track01.bin] [out_track01.bin]
"""
import os, subprocess, sys

sys.path.insert(0, os.path.dirname(__file__))
import cells, gfx, helpmes, iso, kanji, msgfile, nameentry, namedict, progstr, setup, tl, uipatch, vwf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'build', setup.STEM + '_en_track01.bin')
PATCH = os.path.join(ROOT, 'build', setup.STEM + '_en.xdelta')
FIXED = (iso.EXE_NAME,)                  # must keep their place


def build_files(disc, recs):
    """{iso path: bytes} of every rebuilt file."""
    exe = bytearray(disc.file(iso.EXE_NAME, recs))
    heap = kanji.apply(exe)
    try:
        d = namedict.dictionary(disc, recs)
    except ValueError as e:
        sys.exit('tl/names (tools/names.py check):\n%s' % e)
    print('names: %d dictionary entries' % len(d.ent))
    expander = namedict.apply(exe, heap, d)
    vwf.apply(exe, heap, expander)
    print('uipatch: %d layout pokes' % uipatch.apply(exe, heap, expander))
    print('cells: %d list sites' % cells.apply(exe, heap))
    print('nameentry: %d grid rows (Latin)' % nameentry.apply(exe, heap))
    try:
        n, moved = progstr.apply({'PROG': exe}, progstr.disc_files(disc, recs), heap)
    except ValueError as e:
        sys.exit('tl/progstr:\n%s' % e)
    print('progstr: %d strings (%d moved to free RAM)' % (n, moved))
    out = {}
    for which in msgfile.FILES:
        blks, done, errs = tl.english_blocks(which)
        if errs:
            sys.exit('\n'.join(errs) + '\n%d errors in tl/msg (tools/tl.py check)' % len(errs))
        if done:
            blks = msgfile.split_blocks(blks)
        print('%s: %d segments in English, %d blocks' % (which, done, len(blks)))
        data, offs, sizes = msgfile.build(blks)
        msgfile.set_tables(exe, which, offs, sizes)
        out[msgfile.path(which)] = data
    helpmes.patch(exe, heap.widths)
    helpmes.menus(exe, heap)
    ents, done, errs = helpmes.english(helpmes.entries(disc.file(helpmes.NAME, recs), exe),
                                       kw=helpmes.kw_exe(exe))
    if errs:
        sys.exit('\n'.join(errs) + '\n%d errors in tl/help.txt (tools/helpmes.py check)' % len(errs))
    if done:                             # untouched: keep the original file (identity build)
        data, idx = helpmes.build(ents)
        helpmes.set_index(exe, idx)
        out[helpmes.NAME] = data
    print('help: %d entries in English' % done)
    try:
        g = gfx.apply(exe, lambda path: disc.file(path, recs))
    except ValueError as e:
        sys.exit('tl/gfx.txt: %s' % e)
    out.update(g)
    print('gfx: %s' % (', '.join(sorted(g)) or 'none'))
    print('free RAM: %d of %d bytes used' % heap.used())
    heap.verify()
    out[iso.EXE_NAME] = bytes(exe)
    return out


def write(clean, out, files):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    moved = iso.write_image(clean, out, files)
    print('rebuilt %s%s' % (out, ' (moved: %s)' % ', '.join(moved) if moved else ''))
    if set(moved) & set(FIXED):
        sys.exit('%s moved on the disc' % ', '.join(set(moved) & set(FIXED)))
    iso.verify(out, files)
    iso.write_cue(out.replace('_track01.bin', '.cue'), out, setup.AUDIO)
    try:
        subprocess.run(['xdelta3', '-e', '-f', '-9', '-S', 'djw', '-B', str(1 << 28), '-s', clean, out, PATCH],
                       check=True)
        print('patch %s (%d bytes)' % (PATCH, os.path.getsize(PATCH)))
    except FileNotFoundError:
        print('xdelta3 not installed; skipped patch')
    return moved


def main():
    clean = sys.argv[1] if len(sys.argv) > 1 else setup.CLEAN
    out = sys.argv[2] if len(sys.argv) > 2 else OUT
    disc = iso.Disc(clean)
    files = build_files(disc, disc.records())
    write(clean, out, files)


if __name__ == '__main__':
    main()
