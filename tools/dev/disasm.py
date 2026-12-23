"""dis.py ADDR COUNT: disassemble RAM of the running headless emulator (R3000, capstone)."""
import sys
import capstone
sys.path.insert(0, 'tools/emu'); import gdbmem
a, n = int(sys.argv[1], 16), int(sys.argv[2])
g = gdbmem.G(); d = g.read(a, 4 * n); g.resume()
md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
for i in md.disasm(d, a):
    print('%08x  %s %s' % (i.address, i.mnemonic, i.op_str))
