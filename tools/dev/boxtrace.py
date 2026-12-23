"""boxtrace.py SECONDS [keys...]: log the text box widget's measure results (after 0x800c27b8):
box struct x y w h flags, measured columns, line text. Headless emulator must be running."""
import socket, struct, subprocess, sys, threading, time
sys.path.insert(0, 'tools/emu'); import gdbmem
ADDR = 0x800c27c0
secs, keys = float(sys.argv[1]), sys.argv[2:]
g = gdbmem.G()
g.cmd('Z0,%x,4' % ADDR)
if keys:
    threading.Timer(0.5, lambda: subprocess.run(['tools/emu/hpress.sh', '/dev/null'] + keys)).start()
end = time.time() + secs
try:
    while time.time() < end:
        g.s.settimeout(max(0.5, end - time.time()))
        g.s.sendall(b'$c#63')
        try:
            g._recv()
        except socket.timeout:
            g.s.sendall(b'\x03'); g._recv(); break
        r = gdbmem.regs(g)
        b = g.read(r['r16'], 16)
        cols = struct.unpack('<H', g.read(r['r29'] + 0x11c, 2))[0]
        nxt = struct.unpack('<I', g.read(r['r29'] + 0x120, 4))[0]
        txt = g.read(r['r17'], max(0, min(80, nxt - r['r17']))) if 0x80000000 <= nxt < 0x80200000 else b'?'
        print('s0=%08x ra=%08x box x=%d y=%d w=%d h=%d fl=%x cols=%d v0=%d %r' % (r['r16'], r['r31'], *struct.unpack('<bbbb', b[:4]), b[0xe], cols, r['r2'], txt))
finally:
    g.s.settimeout(5)
    g.cmd('z0,%x,4' % ADDR)
    g.resume()
