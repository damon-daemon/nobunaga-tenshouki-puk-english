"""Open a rarely seen screen in the running headless emulator: the Start button (help menu 0x80044128) is
replaced in RAM by a call of the game's own function. Run it on the player's turn, then press Start.

  showscreen.py pow OFFICER        prisoner screen 0x8008fa4c (officer index as the game counts them)
  showscreen.py yesno ID OFFICER   message ID (a0 = officer) in the Yes/No window 0x800b5060
  showscreen.py prompt ID OFFICER X Y BELOW   message ID in the bare Yes/No prompt 0x800c5b00 (issue #5:
                                   5044 40 160 0 = the ronin's request)
  showscreen.py window ID OFFICER  message ID in an auto-sized news window 0x800b4f20
  showscreen.py confirm STRING     a literal string in the "Are you sure?" window 0x800b5118
  showscreen.py warpanel           header row of the battle's troop panel (window 0x24, records 1-6: its
                                   buttons and labels, drawn on the map)
  showscreen.py text STRING        a literal string in the news window (\\n = line break)
  showscreen.py header NAME...     the turn header's corps name print (17 columns, black, NAME may be
                                   Japanese; several: one over the other, no rest of the one before may
                                   stay) and then a news window: the window's text must stay white
"""
import os, struct, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'emu'))
import asm, gdbmem, pixfont

HOOK, STUB, DATA = 0x80044128, 0x80129000, 0x80129400      # STUB/DATA: unused end of the free RAM
MSG, YESNO, CONFIRM, NEWS = 0x800830e8, 0x800b5060, 0x800b5118, 0x800b4f20
POW, PRINT_AT = 0x8008fa4c, 0x800bc984
WINDOW, WAR_PANEL = 0x800c3dcc, 0x24          # draw records of a window: (id, {first, count, 0})
WAR_RECS, PEN = 0x80140824, 0x800bc8ec          # its records (x, y, w, h, ..); text colour
SPRINTF, HEAD_FMT, BUF = 0x800e7ca4, 0x80018db4, 0x80129800
PROMPT, PROMPT_TEXT = 0x800c5b00, 0x8015c838


def li(r, v):
    return [('lui', r, asm.hi(v)), ('addiu', r, r, asm.lo(v))]


def call(fn, *a):
    out = []
    for r, v in zip(('a0', 'a1', 'a2', 'a3'), a):
        out += [('addu', 'a0', 'v0', 'zero')] if v == 'v0' else li(r, v)
    return out + [('jal', fn), ('nop',)]


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    data = b''
    if mode == 'pow':
        body = call(POW, 0, int(args[0]), 0)
    elif mode in ('yesno', 'window'):
        body = call(MSG, int(args[0]), int(args[1]))
        body += call(YESNO, 'v0') if mode == 'yesno' else call(NEWS, 'v0', 0xffff, 0xffff, 0xffff)
    elif mode == 'warpanel':
        data = struct.pack('<4h', 1, 6, 0, 0)
        body = []
        for i in range(6):                      # row 14: free map under the clan panel
            body += li('t0', WAR_RECS + 16 * i + 1) + [('addiu', 't1', 'zero', 14), ('sb', 't1', 0, 't0')]
        body += call(PEN, 1, 0) + call(WINDOW, WAR_PANEL, DATA) + call(PEN, 15, 0)
    elif mode == 'prompt':
        body = call(MSG, int(args[0]), int(args[1])) + li('t0', PROMPT_TEXT) + [('sw', 'v0', 0, 't0')]
        body += call(PROMPT, *[int(a) for a in args[2:5]])
    elif mode in ('text', 'confirm'):
        data = b''.join(c.encode('cp932') if c > '\u2fff' else pixfont.encode(c)
                        for c in args[0].replace('\\n', '\n')) + b'\0'
        body = call(NEWS, DATA, 0xffff, 0xffff, 0xffff) if mode == 'text' else call(CONFIRM, DATA)
    elif mode == 'header':
        body, news = [], b'The army attacked\nTakada Castle.\0'
        for n in args:                          # one after the other, as the turns do (game's own format)
            s = n.encode('cp932') + b' Corps\0'
            body += call(SPRINTF, BUF, HEAD_FMT, DATA + len(data)) + li('t0', 1) + [('sw', 't0', 0x10, 'sp')]
            body += call(PRINT_AT, BUF, 16, 2, 17)
            data += s
        body += call(NEWS, DATA + len(data), 0xffff, 0xffff, 0xffff)
        data += news
    else:
        sys.exit(__doc__)
    code = asm.assemble(STUB, [('addiu', 'sp', 'sp', -32), ('sw', 'ra', 28, 'sp')] + body +
                        [('lw', 'ra', 28, 'sp'), ('addu', 'v0', 'zero', 'zero'), ('jr', 'ra'),
                         ('addiu', 'sp', 'sp', 32)])
    g = gdbmem.G()
    for at, b in ((DATA, data), (STUB, code), (HOOK, asm.assemble(HOOK, [('j', STUB), ('nop',)]))):
        if b:
            assert g.cmd('M%x,%x:%s' % (at, len(b), b.hex())) == 'OK'
    g.resume()


if __name__ == '__main__':
    main()
