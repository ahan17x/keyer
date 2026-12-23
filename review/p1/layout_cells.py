"""review/p1/layout_cells.py  (env RUN, LIB)
Break the final layout netlist of run 51012864700 down by what each cell is for.
Reads $RUN/GDS_logs/runs/wokwi/final/nl/tt_um_ahan17x_keyer.nl.v (no fill, no taps)."""
import os, re, sys, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netlist import liberty_areas
RUN = os.environ['RUN'] + '/GDS_logs/runs/wokwi'
A = liberty_areas(os.environ['LIB'])
txt = open(RUN + '/final/nl/tt_um_ahan17x_keyer.nl.v').read()
inst = re.findall(r'^\s*(sg13cmos5l_\w+|RM_IHP\w+)\s+(\\?\S+)\s*\((.*?)\);', txt, re.S | re.M)
def cls(t, n):
    if 'dfrbp' in t: return 'flops'
    if 'tiehi' in t or 'tielo' in t: return 'tie cells (one per flop reset pin / constant)'
    if t.startswith('RM_IHP'): return 'SRAM macros'
    if 'antenna' in t: return 'antenna diodes'
    m = re.match(r'\\?([A-Za-z_]+?)_?\d', n)
    p = m.group(1) if m else n
    if n.startswith('clkbuf') or n.startswith('clkload') or n.startswith('delaybuf'): return 'clock tree (clkbuf, clkload, delaybuf)'
    if n.startswith('hold'): return 'hold-repair cells (hold*)'
    if 'buf' in t or 'dlygate' in t:
        if re.match(r'_\d+_$', n): return 'buffers from synthesis (_N_)'
        return 'repair buffers: ' + p.rstrip('_')
    if 'inv' in t and not re.match(r'_\d+_', n): return 'repair inverters: ' + p.rstrip('_')
    if not re.match(r'_\d+_', n): return 'other added cells: ' + p.rstrip('_')
    return 'logic from synthesis'
cnt, area = collections.Counter(), collections.Counter()
for t, n, _ in inst:
    c = cls(t, n); cnt[c] += 1; area[c] += A.get(t, 0.0)
T = sum(area.values()); N = sum(cnt.values())
print('%-52s %7s %10s %6s' % ('class', 'cells', 'um^2', 'share'))
for c, a in area.most_common(): print('%-52s %7d %10.0f %5.1f%%' % (c, cnt[c], a, 100 * a / T))
print('%-52s %7d %10.0f' % ('total (std cells, macros excluded from area)', N, T))
rep = sum(a for c, a in area.items() if c.startswith('repair') or c.startswith('hold'))
nrep = sum(n for c, n in cnt.items() if c.startswith('repair') or c.startswith('hold'))
print('repair + hold cells together: %d cells, %.0f um^2 (%.1f%%)' % (nrep, rep, 100 * rep / T))
