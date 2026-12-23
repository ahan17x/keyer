"""review/p1/statsplit.py STAT...: a yosys `stat -liberty` report of a flat netlist split
into flops, buffers (sg13cmos5l_buf_*, what ABC's `buffer` adds) and other logic."""
import re, sys
for p in sys.argv[1:]:
    g = {'flops': [0, 0.0], 'buffers': [0, 0.0], 'logic': [0, 0.0]}
    for n, a, t in re.findall(r'^\s*(\d+)\s+([\d.E+]+)\s+(sg13cmos5l_\w+)$', open(p).read(), re.M):
        k = 'flops' if re.match(r'sg13cmos5l_s?df', t) else 'buffers' if t.startswith('sg13cmos5l_buf_') else 'logic'
        g[k][0] += int(n); g[k][1] += float(a)
    tot = sum(v[1] for v in g.values())
    print('%s: flops %d %.0f, logic %d %.0f, buffers %d %.0f, total %.0f um^2' % (
        p.split('/')[-1], g['flops'][0], g['flops'][1], g['logic'][0], g['logic'][1], g['buffers'][0], g['buffers'][1], tot))
