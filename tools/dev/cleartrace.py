"""cleartrace.py SECONDS [keys...]: log every call of the text clear routine 0x800bfbb8
(x, y, w, h, sel = 5th arg on the stack) with its return address while pressing keys (hpress.sh).
Run from the project root with the headless emulator running."""
import socket, struct, subprocess, sys, threading, time
sys.path.insert(0, 'tools/emu'); import gdbmem
ADDR = 0x800bfbb8
secs, keys = float(sys.argv[1]), sys.argv[2:]
g = gdbmem.G()
g.cmd('Z0,%x,4' % ADDR)
if keys:
    threading.Timer(0.5, lambda: subprocess.run(['tools/emu/hpress.sh', '/dev/null'] + keys)).start()
end = time.time() + secs
s16 = lambda v: (v & 0xffff) - 0x10000 if v & 0x8000 else v & 0xffff
try:
    while time.time() < end:
        g.s.settimeout(max(0.5, end - time.time()))
        g.s.sendall(b'$c#63')
        try:
            g._recv()
        except socket.timeout:
            g.s.sendall(b'\x03'); g._recv(); break
        r = gdbmem.regs(g)
        sel = struct.unpack('<i', g.read(r['r29'] + 0x10, 4))[0]
        print('ra=%08x x=%d y=%d w=%d h=%d sel=%d' % (r['r31'], s16(r['r4']), s16(r['r5']), s16(r['r6']), s16(r['r7']), s16(sel)))
finally:
    g.s.settimeout(5)
    g.cmd('z0,%x,4' % ADDR)
    g.resume()
