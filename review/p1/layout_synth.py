"""review/p1/layout_synth.py FLAT.json  (env RUN, LIB)
Compare the layout run's own synthesis (06-yosys-synthesis/reports/stat.json, before any
repair) with the local flat synthesis, and the flop lists of the two by register name."""
import os, re, sys, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netlist import *
from layout_nl import load_layout, qnet
RUN = os.environ['RUN']; A = liberty_areas(os.environ['LIB'])
st = json.load(open(RUN + '/GDS_logs/runs/wokwi/06-yosys-synthesis/reports/stat.json'))
mod = st['modules']['\\tt_um_ahan17x_keyer'] if 'modules' in st else st['design']
byc = mod.get('num_cells_by_type', {})
cls = collections.Counter(); ar = collections.Counter()
for t, n in byc.items():
    n = int(n)
    k = ('macros' if 'RM_IHP' in t else 'flops' if 'dfrbp' in t else 'tie cells' if 'tie' in t
         else 'buffers (ABC buffer -N 10)' if 'buf_' in t or 'dlygate' in t else 'logic')
    cls[k] += n; ar[k] += n * A.get(t.lstrip('\\'), 0.0)
print('layout run, step 06 synthesis (LibreLane: synth -flatten, ABC DELAY_4 script, hilomap):')
for k in ('flops', 'logic', 'buffers (ABC buffer -N 10)', 'tie cells', 'macros'):
    print('  %-28s %6d cells %10.0f um^2' % (k, cls[k], ar[k]))
print('  %-28s %6d cells %10.0f um^2' % ('total', sum(cls.values()) - cls['macros'], sum(ar.values())))
J = load(sys.argv[1]); M = Mod(J, 'tt_um_ahan17x_keyer')
lc = collections.Counter(); la = collections.Counter()
for c, v in M.cells.items():
    t = v['type']; k = 'macros' if 'RM_IHP' in t else 'flops' if is_flop(t) else 'logic'
    lc[k] += 1; la[k] += A.get(t, 0.0)
print('local flat synthesis (synth/run_sram.ys recipe):')
for k in ('flops', 'logic'): print('  %-28s %6d cells %10.0f um^2' % (k, lc[k], la[k]))
print('  %-28s %6d cells %10.0f um^2' % ('total', lc['flops'] + lc['logic'], la['flops'] + la['logic']))
# flop names: layout (final netlist; the flops are those of step 06) vs local
cells = load_layout(RUN)
lay = set(qnet(cells, n) for n, (t, p) in cells.items() if 'dfrbp' in t)
loc = {}
for c in M.flops():
    for n in M.allnames[M.cells[c]['connections']['Q'][0]]: loc[n] = c
only_lay = sorted(n for n in lay if n not in loc)
matched = set(loc[n] for n in lay if n in loc)
only_loc = sorted(M.qname(c) for c in M.flops() if c not in matched)
g = lambda l: dict(collections.Counter(re.sub(r'^tile\d\.u_tile', 'tile*', re.sub(r'\[\d+\]', '', n)) for n in l))
print('flops: layout %d, local %d; in the layout only %d: %s' % (len(lay), lc['flops'], len(only_lay), g(only_lay)))
print('in the local netlist only %d: %s' % (len(only_loc), g(only_loc)))
