"""Open a rarely seen screen in the running headless emulator: the Start button (help menu 0x80044128) is
replaced in RAM by a call of the game's own function. Run it on the player's turn, then press Start.

  showscreen.py pow OFFICER        prisoner screen 0x8008fa4c (officer index as the game counts them)
  showscreen.py yesno ID OFFICER   message ID (a0 = officer) in the Yes/No window 0x800b5060
  showscreen.py window ID OFFICER  message ID in an auto-sized news window 0x800b4f20
  showscreen.py confirm STRING     a literal string in the "Are you sure?" window 0x800b5118
  showscreen.py text STRING        a literal string in the news window (\\n = line break)
  showscreen.py header NAME        the turn header's corps name print (17 columns, black, NAME may be
                                   Japanese) and then a news window: the window's text must stay white
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'emu'))
import asm, gdbmem, pixfont

HOOK, STUB, DATA = 0x80044128, 0x80129000, 0x80129400      # STUB/DATA: unused end of the free RAM
MSG, YESNO, CONFIRM, NEWS = 0x800830e8, 0x800b5060, 0x800b5118, 0x800b4f20
POW, PRINT_AT = 0x8008fa4c, 0x800bc984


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
    elif mode in ('text', 'confirm'):
        data = b''.join(c.encode('cp932') if c > '\u2fff' else pixfont.encode(c)
                        for c in args[0].replace('\\n', '\n')) + b'\0'
        body = call(NEWS, DATA, 0xffff, 0xffff, 0xffff) if mode == 'text' else call(CONFIRM, DATA)
    elif mode == 'header':
        head = b'\x1bC0' + args[0].encode('cp932') + b' Corps  \x1bCF\0'
        data = head + b'The army attacked\nTakada Castle.\0'
        body = li('t0', 1) + [('sw', 't0', 0x10, 'sp')] + call(PRINT_AT, DATA, 16, 2, 17)
        body += call(NEWS, DATA + len(head), 0xffff, 0xffff, 0xffff)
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
