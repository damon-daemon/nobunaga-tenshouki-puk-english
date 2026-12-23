"""Stress labels for every progstr UI string: writes OUT (a tl/progstr-format file) with
English = the string's address & 0xfffff in hex + its printf conversions (debug strings '-').
Copy it into tl/progstr/ for one build, then remove it.
usage: .venv/bin/python tools/dev/progstress.py OUT.txt"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import progstr

SKIP = {'PROG:80019270', 'PROG:80114304'}     # labels longer than the sprintf buffer check allows
out = []
for r in progstr.rows():
    if not r['ui']:
        continue
    cv = [c.decode() for c in progstr.FMT.findall(r['jp'].encode('cp932'))]
    en = '-' if r['debug'] or r['key'] in SKIP else '%x' % (r['va'] & 0xfffff) + ''.join(' ' + c for c in cv)
    out.append('%s\t%s' % (r['key'], en))
open(sys.argv[1], 'w').write('\n'.join(out) + '\n')
print(len(out), 'labels ->', sys.argv[1])
