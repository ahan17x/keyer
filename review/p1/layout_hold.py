"""review/p1/layout_hold.py  (env RUN, LIB): which registers the hold-repair cells of the
layout serve. Each hold* cell is followed forward through other added buffers to the pins
it finally drives; a chain that ends at one flop's D is charged to that flop's register."""
import os, re, sys, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netlist import liberty_areas
from layout_nl import *
A = liberty_areas(os.environ['LIB'])
cells = load_layout(os.environ['RUN']); driver, readers = graph(cells)
isbuf = lambda n: ('buf' in cells[n][0] or 'dlygate' in cells[n][0])
def ends(n, seen=None):
    out = set()
    t, pins = cells[n]
    for (r, p) in readers.get(pins.get('X', '').lstrip('\\'), []):
        if isbuf(r): out |= ends(r)
        else: out.add((r, p))
    return out
def roots(n):
    d = driver.get(cells[n][1].get('A', '').lstrip('\\'))
    while d and isbuf(d): d = driver.get(cells[d][1].get('A', '').lstrip('\\'))
    return d
by, area_by = collections.Counter(), collections.Counter()
tot = 0
for n, (t, pins) in cells.items():
    if not n.startswith('hold'): continue
    tot += 1
    r = roots(n)
    e = ends(n)
    if r is not None and 'dfrbp' in cells[r][0]:
        k = 'on the Q of ' + fold(qnet(cells, r))
    elif len(e) == 1 and cells[next(iter(e))[0]][0].startswith('RM_IHP'): k = 'before SRAM pin ' + re.sub(r'\[.*', '', next(iter(e))[1])
    elif len(e) == 1 and 'dfrbp' in cells[next(iter(e))[0]][0]: k = 'before the D of ' + fold(qnet(cells, next(iter(e))[0]))
    else: k = 'inside logic (several loads)'
    by[k] += 1; area_by[k] += A.get(t, 0.0)
T = sum(area_by.values())
onq = sum(n for k, n in by.items() if k.startswith('on the Q')); aq = sum(a for k, a in area_by.items() if k.startswith('on the Q'))
print('hold cells: %d, %.0f um^2; directly behind a flop output: %d, %.0f um^2' % (tot, T, onq, aq))
print('%-46s %6s %9s' % ('where (tiles folded)', 'cells', 'um^2'))
for k, n in by.most_common(int(sys.argv[1]) if len(sys.argv) > 1 else 25): print('%-46s %6d %9.0f' % (k, n, area_by[k]))
