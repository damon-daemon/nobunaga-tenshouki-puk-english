"""Coordinator helper: word replacements in finished tl/msg blocks, written back via tl.py apply (with its checks).
Usage: tlreplace.py OLD=NEW [OLD=NEW ...] [-- BLOCK ...]  (blocks like m12 b4; default: all files)."""
import sys, os, re, glob, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import tl
args = sys.argv[1:]
blocks = args[args.index('--') + 1:] if '--' in args else None
pairs = [a.split('=', 1) for a in (args[:args.index('--')] if '--' in args else args)]
root = os.path.join(os.path.dirname(__file__), '..', '..')
for p in sorted(glob.glob(os.path.join(root, 'tl/msg/*.txt'))):
    f, n = re.match(r'(MESSAGE|BFILE)_(\d+)', os.path.basename(p)).groups()
    blk = ('m' if f == 'MESSAGE' else 'b') + str(int(n))
    if blocks and blk not in blocks:
        continue
    out = []
    for (i, k), en in sorted(tl.parse_tl(p).items()):
        new = en
        for a, b in pairs:
            new = re.sub(r'\b%s\b' % re.escape(a), b, new)
        if new != en:
            out.append(('@%d.%d' % (i, k) if k else '@%d' % i) + '\n' + new + '\n')
    if out:
        tmp = os.path.join(root, 'notes/work/replace_%s.txt' % blk)
        open(tmp, 'w').write('\n'.join(out))
        r = subprocess.run([sys.executable, os.path.join(root, 'tools/tl.py'), 'apply', blk, tmp], capture_output=True, text=True)
        print(blk, len(out), (r.stdout + r.stderr).strip().splitlines()[-1:])
