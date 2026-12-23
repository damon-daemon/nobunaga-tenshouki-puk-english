"""brkra.py SECONDS ADDR[,ADDR...] [keys...]: log every hit of the breakpoints (pc, ra, a0-a3, sp) while
pressing keys. Headless emulator must be running."""
import socket, subprocess, sys, threading, time
sys.path.insert(0, 'tools/emu'); import gdbmem
secs, addrs, keys = float(sys.argv[1]), [int(a, 16) for a in sys.argv[2].split(',')], sys.argv[3:]
g = gdbmem.G()
for a in addrs:
    g.cmd('Z0,%x,4' % a)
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
        print('pc=%08x ra=%08x a0=%08x a1=%08x a2=%08x a3=%08x sp=%08x' % (r['pc'], r['r31'], r['r4'], r['r5'], r['r6'], r['r7'], r['r29']), flush=True)
finally:
    g.s.settimeout(5)
    for a in addrs:
        g.cmd('z0,%x,4' % a)
    g.resume()
