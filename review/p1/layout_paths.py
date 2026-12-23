"""review/p1/layout_paths.py [max|min] [CORNER] [N]   (env RUN)
The worst paths of the layout run's sign-off STA (58-openroad-stapostpnr/<corner>/max.rpt
or min.rpt, 1000 paths each), with flop instance names resolved to register names through
the final netlist. Prints the N worst, then the paths grouped by (start register, end
register) with the three tiles folded, worst of each group first."""
import os, re, sys, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from layout_nl import *
kind = sys.argv[1] if len(sys.argv) > 1 else 'max'
corner = sys.argv[2] if len(sys.argv) > 2 else 'nom_slow_1p08V_125C'
N = int(sys.argv[3]) if len(sys.argv) > 3 else 10
RUN = os.environ['RUN']
cells = load_layout(RUN)
def name(x):
    x = x.strip()
    if x in cells and 'dfrbp' in cells[x][0]: return qnet(cells, x)
    return x
txt = open('%s/GDS_logs/runs/wokwi/58-openroad-stapostpnr/%s/%s.rpt' % (RUN, corner, kind)).read()
paths = []
for blk in txt.split('\nStartpoint: ')[1:]:
    sp = blk.split()[0]
    ep = re.search(r'\nEndpoint: (\S+)', blk).group(1)
    sl = float(re.search(r'([-\d.]+)\s+slack', blk).group(1))
    body = blk.split('data arrival time')[0]
    rows = re.findall(r'^\s*(?:\d+\s+[\d.]+\s+)?[\d.]+\s+([\d.]+)\s+([\d.]+)\s+([v^])\s+(\S+?)/(\S+)\s+\((\S+)\)', body, re.M)
    # rows: delay, time, edge, instance, pin, cell
    arr = float(re.search(r'([-\d.]+)\s+data arrival time', blk).group(1))
    launch_i = None
    for i, r in enumerate(rows):
        if r[3] == sp or (sp in ('ui_in', 'uio_in', 'rst_n', 'ena')): launch_i = i
        if r[3] == sp and r[4] in ('Q', 'A_DOUT[0]') or r[3] == sp and r[4].startswith('A_DOUT'): break
    data = [r for r in rows if not (r[3].startswith('clkbuf') or r[3].startswith('delaybuf') or r[3].startswith('clkload'))]
    # split the data path: launch cell, logic cells, added buffers
    outs = [r for r in data if r[4] in ('X', 'Y', 'Q') or r[4].startswith('A_DOUT')]
    launch = [r for r in outs if r[3] == sp]
    after = outs[outs.index(launch[-1]) + 1:] if launch else outs
    isadd = lambda r: not re.match(r'_\d+_$', r[3])
    nlogic = sum(1 for r in after if not isadd(r)); nbuf = sum(1 for r in after if isadd(r))
    dbuf = 0.0; dlogic = 0.0
    # delay of each stage = time at its output - time at the previous output (cell + wire in)
    prev = float(launch[-1][1]) if launch else 0.0
    for r in after:
        d = float(r[1]) - prev; prev = float(r[1])
        if isadd(r): dbuf += d
        else: dlogic += d
    clk2q = float(launch[-1][0]) if launch else 0.0
    tlaunch = float(launch[-1][1]) if launch else 0.0
    nets = re.findall(r'^\s+((?:tile\d|u_front|u_xbar)\S+) \(net\)', body, re.M)
    paths.append(dict(sp=name(sp), ep=name(ep), slack=sl, arr=arr, nlogic=nlogic, nbuf=nbuf, dlogic=dlogic,
                      dbuf=dbuf, clk2q=clk2q, tlaunch=tlaunch, nets=nets, epi=ep))
paths.sort(key=lambda p: p['slack'])
def show(p):
    return '%+7.3f  %-40s -> %-40s logic %2d cells %5.2f ns, added buffers %2d %5.2f ns, launch (clk->out) %5.2f ns' % (
        p['slack'], p['sp'], p['ep'], p['nlogic'], p['dlogic'], p['nbuf'], p['dbuf'], p['clk2q'])
print('%d paths in %s.rpt of %s; slack %.3f to %.3f ns' % (len(paths), kind, corner, paths[0]['slack'], paths[-1]['slack']))
print('== the %d worst ==' % N)
for p in paths[:N]: print(show(p))
g = collections.OrderedDict()
for p in paths:
    k = (fold(p['sp']), fold(p['ep']))
    g.setdefault(k, []).append(p)
print('== grouped by (start, end) register, tiles folded: %d groups; worst path of each of the first %d ==' % (len(g), 3 * N))
for k, ps in list(g.items())[:3 * N]:
    p = ps[0]
    tiles = collections.Counter(re.match(r'(tile\d|u_\w+|\w+)', q['ep']).group(1) for q in ps)
    print('%+7.3f  %-28s -> %-28s %4d paths %s | logic %2d cells %5.2f ns, buffers %2d %5.2f ns, launch %5.2f ns | via %s' % (
        p['slack'], k[0], k[1], len(ps), dict(tiles), p['nlogic'], p['dlogic'], p['nbuf'], p['dbuf'], p['clk2q'],
        ' '.join(collections.OrderedDict((fold(n), 1) for n in p['nets'][1:]).keys())[:300]))
st = collections.Counter(fold(p['sp']) for p in paths)
print('== start points of the %d paths ==' % len(paths)); print(' ', st.most_common(12))
en = collections.Counter(fold(p['ep']) for p in paths)
print('== end points =='); print(' ', en.most_common(25))
