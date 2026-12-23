#!/usr/bin/env python3
"""review/p3/e_top2/timesum.py T TOP CORNER [SUFFIX]: collate timing.sh's results.
One row per end-point group, one column per variant (frozen, A, B, AB): the longest
path from the instruction word (SRAM A_DOUT) to that group, in ps, with the number of
cells on it; last rows: the worst end point from the instruction word and from any
start point. SUFFIX: '' (the recipe's mapping) or '_lm' (the layout flow's ABC script)."""
import re, sys
T, top, corner = sys.argv[1:4]
suf = sys.argv[4] if len(sys.argv) > 4 else ''
GROUPS = [('core registers', r'u_core\.regs$'), ('Z', r'u_core\.fz$'), ('C', r'u_core\.fc$'),
          ('PC', r'core_pc[01]$|u_core\.pc$'), ('DEADLINE', r'u_core\.deadline$'),
          ('blocked', r'blocked$|core_blocked$'), ('DELAY count', r'u_core\.delay$'),
          ('uio_out', r'^uio_out$|u_pins\.uio_out$'), ('uio_oe', r'^uio_oe$|u_pins\.uio_oe$'),
          ('od_mask', r'od_mask$'), ('uo_out (firmware)', r'uo_fw$|u_pins\.uo_out$')]
def read(v, kind):
    rows = []
    for line in open('%s/time_%s_%s_%s%s.%s' % (T, top, v, corner, suf, kind)):
        m = re.match(r'\s*(\d+) ps\s+(\d+) cells \(\s*(\d+) buf/inv\)\s+(\S+)', line)
        if m: rows.append((int(m.group(1)), int(m.group(2)), re.sub(r'\[\d+\]', '', m.group(4))))
    return rows
V = ['frozen', 'A', 'B', 'AB']
data = {v: read(v, 'ir') for v in V}
print('%s, %s corner%s: longest path from the instruction word, ps (cells)' % (top, corner, ', layout mapping' if suf else ''))
print('%-20s' % 'end point' + ''.join('%14s' % v for v in V))
for name, pat in GROUPS + [('worst, from the word', r'.')]:
    out = '%-20s' % name
    for v in V:
        hit = [r for r in data[v] if re.search(pat, r[2])]
        out += '%14s' % ('%d (%d)' % max(hit)[:2] if hit else '-')
    print(out)
out = '%-20s' % 'worst, any start'
for v in V:
    r = max(read(v, 'all')); out += '%14s' % ('%d (%d)' % r[:2])
print(out)
