"""exctrap.py SECONDS [keys...]: stop at the exception vector 0x80000080 while pressing keys; print regs
and a stack dump (find the bad jump after a crash). Headless emulator must be running."""
import subprocess, sys, threading
sys.path.insert(0, 'tools/emu'); import gdbmem
secs, keys = float(sys.argv[1]), sys.argv[2:]
g = gdbmem.G()
if keys:
    threading.Timer(0.5, lambda: subprocess.run(['tools/emu/hpress.sh', '/dev/null'] + keys)).start()
import time
end = time.time() + secs
g.cmd('Z0,80000080,4')
while True:                                   # skip interrupts (exccode 0)
    g.s.settimeout(max(0.5, end - time.time())); g.s.sendall(b'$c#63'); pkt = g._recv()
    r = gdbmem.regs(g)
    if (r['cause'] >> 2) & 31 or time.time() > end:
        break
g.cmd('z0,80000080,4')
print(pkt, ' '.join('%s=%08x' % kv for kv in r.items()))
sp = r['r29']
if 0x80000000 <= sp < 0x80200000:
    d = g.read(sp, 0x100)
    for i in range(0, len(d), 16):
        print('%08x' % (sp + i), ' '.join('%08x' % int.from_bytes(d[j:j+4], 'little') for j in range(i, i + 16, 4)))
g.resume()
