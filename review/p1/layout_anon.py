#!/usr/bin/env python3
"""review/p1/layout_anon.py (env RUN): the flops of the layout netlist whose Q net has no RTL
name. For each: the named flops in its D cone (through combinational cells only) and the
named flops its Q reaches the D of. Shows that the 48 are per-FIFO copies of rd_ptr[3:0]
(yosys memory_dff read-address registers)."""
import os, re, collections
from layout_nl import load_layout, graph, qnet, fold
cells = load_layout(os.environ['RUN'])
driver, readers = graph(cells)
isff = lambda n: 'dfrbp' in cells[n][0]
ffs = [n for n in cells if isff(n)]
anon = [n for n in ffs if '.' not in qnet(cells, n) and '[' not in qnet(cells, n)]
def back(net, seen, out, depth=0):
    d = driver.get(net)
    if d is None or d in seen: return
    seen.add(d)
    if isff(d): out.add(qnet(cells, d)); return
    if cells[d][0].startswith('RM_'): out.add('SRAM'); return
    for p, x in cells[d][1].items():
        if p not in ('Q', 'Q_N', 'X', 'Y', 'L_HI', 'L_LO', 'Z') and not isinstance(x, list): back(x.lstrip('\\').strip(), seen, out)
def fwd(net, seen, out):
    for n, p in readers.get(net, []):
        if n in seen: continue
        seen.add(n)
        if isff(n): out.add(qnet(cells, n)); continue
        if cells[n][0].startswith('RM_'): continue
        for q in ('X', 'Y', 'Z'):
            if q in cells[n][1]: fwd(cells[n][1][q].lstrip('\\').strip(), seen, out)
print('flops with an unnamed Q net: %d of %d' % (len(anon), len(ffs)))
pat = collections.Counter(); per = collections.Counter()
for n in anon:
    src, dst = set(), set()
    back(cells[n][1]['D'].lstrip('\\').strip(), set(), src)
    fwd(qnet(cells, n), set(), dst)
    named = sorted(s for s in src if '.' in s)
    inst = {s.rsplit('.', 1)[0] for s in named}
    pat[(' '.join(sorted({fold(s) for s in named})), ' '.join(sorted({fold(s) for s in dst if '.' in s})))] += 1
    for i in inst: per[i] += 1
for (s, d), c in pat.most_common(): print('%3d  D cone from: %s\n     Q reaches: %s' % (c, s[:300], d[:300]))
print('instances their D cones start in: %d, flops per instance: %s' % (len(per), sorted(set(per.values()))))
