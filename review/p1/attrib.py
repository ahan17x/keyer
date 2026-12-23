"""review/p1/attrib.py FLAT.json [--depth N]
Attribute every cell of the flat mapped netlist (run flopdiff.py first: it writes FLAT.flops).
  flop           -> its register (owner name from FLAT.flops, bit index dropped)
  combinational  -> the set of registers / top outputs / SRAM pins its output can reach
                    without passing a flop ("sinks"). One sink register: that register's
                    own next-state logic. Several: shared logic, keyed by the module
                    instances of the sinks.
Prints three tables: by module instance (flops; logic private to one instance; logic shared
between instances, charged to the instance that holds the cell's nearest source flops),
by register group, and the shared buckets."""
import sys, re, collections
from netlist import *
import os
path = sys.argv[1]
J = load(path); M = Mod(J, 'tt_um_ahan17x_keyer')
A = liberty_areas(os.environ['LIB'])
owner = {}
for line in open(path.replace('.json', '.flops')):
    n, c = line.rstrip('\n').split('\t'); owner[c] = n
def reg(n):
    n = re.sub(r'\[\d+\]$', '', n)
    n = re.sub(r'^\$\\(.*)\.mem\$rdreg\[0\]\$q$', r'\1.rd_ptr(copy)', n)
    return n
def inst(r):
    r = re.sub(r'\[\d+\]', '', r) if False else r
    p = r.rsplit('.', 1)[0] if '.' in r else '(top)'
    return p
area = lambda c: A.get(M.cells[c]['type'], 0.0)
# sinks of each net bit, memoised over the combinational DAG
sink_of_cell = {}
def cell_out_bits(c):
    v = M.cells[c]; d = v.get('port_directions', {})
    return [b for p, bits in v['connections'].items() if (d.get(p) == 'output' if d else p in OUT_PINS) for b in bits if isinstance(b, int)]
sys.setrecursionlimit(100000)
memo = {}
def sinks(c):
    if c in memo: return memo[c]
    s = set()
    for b in cell_out_bits(c):
        if b in M.outbits: s.add('pad:' + re.sub(r'\[\d+\]$', '', M.outbits[b]))
        for (r, p) in M.readers.get(b, []):
            t = M.cells[r]['type']
            if is_flop(t): s.add(reg(owner[r]))
            elif t.startswith('RM_IHP'): s.add(r + ':' + p)
            else: s |= sinks(r)
    memo[c] = frozenset(s); return memo[c]
smemo = {}
def sources(c):          # registers / pads / SRAM outputs feeding the cell
    if c in smemo: return smemo[c]
    s = set(); v = M.cells[c]; d = v.get('port_directions', {})
    for p, bits in v['connections'].items():
        if (d.get(p) == 'output' if d else p in OUT_PINS): continue
        for b in bits:
            if not isinstance(b, int): continue
            dr = M.driver.get(b)
            if dr is None: s.add('pad:in')
            elif is_flop(M.cells[dr]['type']): s.add(reg(owner[dr]))
            elif M.cells[dr]['type'].startswith('RM_IHP'): s.add(dr + ':A_DOUT')
            else: s |= sources(dr)
    smemo[c] = frozenset(s); return smemo[c]
def iof(x):
    if x.startswith('pad:'): return '(pads)'
    if ':' in x: return x.split(':')[0].rsplit('.', 1)[0]       # SRAM pin -> u_imem
    return inst(x)
ff_by_reg, ff_by_inst = collections.Counter(), collections.Counter()
excl = collections.Counter(); excl_n = collections.Counter()
priv = collections.Counter(); shared = collections.Counter(); shared_by = collections.Counter()
buckets = collections.Counter()
tot = collections.Counter()
for c, v in M.cells.items():
    t = v['type']
    if t.startswith('RM_IHP'): continue
    a = area(c)
    if is_flop(t):
        r = reg(owner[c]); ff_by_reg[r] += 1; ff_by_inst[inst(r)] += 1; tot['flops'] += a; continue
    s = sinks(c)
    if not s: tot['dangling'] += a; continue
    insts = set(iof(x) for x in s)
    if len(s) == 1:
        x = next(iter(s)); excl[x] += a; excl_n[x] += 1; priv[iof(x)] += a; tot['own next-state logic of one register'] += a
    elif len(insts) == 1:
        i = next(iter(insts)); priv[i] += a; tot['shared inside one instance'] += a
        buckets[(i, tuple(sorted(x.rsplit('.', 1)[-1] for x in s)))] += a
    else:
        # charged to the instance holding most of its source registers
        src = collections.Counter(iof(x) for x in sources(c))
        i = min(src, key=lambda k: (-src[k], k)) if src else '(pads)'     # ties: by name
        shared[i] += a; tot['reaches several instances'] += a
        shared_by[(i, tuple(sorted(insts))[:5])] += a
FA = A['sg13cmos5l_dfrbpq_1']
def kind(x):                 # fold the three tiles, the FIFOs and array elements together
    x = re.sub(r'^tile\d\.u_tile', 'tile*', x)
    x = re.sub(r'fifos\[\d\]\.u_(inbox|outbox)', 'fifo*', x)
    x = re.sub(r'\[\d+\]', '', x)
    return x
kf, kl, ks = collections.Counter(), collections.Counter(), collections.Counter()
for r, n in ff_by_reg.items(): kf[kind(r)] += n
for r, a in excl.items(): kl[kind(r)] += a
for (i, s), a in buckets.items(): ks[(kind(i), tuple(sorted(set(kind(x) for x in s))))] += a
print('== totals =='); T = sum(tot.values())
for k, a in tot.most_common(): print('  %-40s %10.0f  %5.1f%%' % (k, a, 100 * a / T))
print('  %-40s %10.0f' % ('total', T))
print('== by module instance: flops, flop area, private logic, logic reaching other instances (charged by source), total ==')
rows = []
for i in set(list(ff_by_inst) + list(priv) + list(shared)):
    rows.append((ff_by_inst[i] * FA + priv[i] + shared[i], i))
for a, i in sorted(rows, reverse=True):
    print('  %-34s %5d %9.0f %9.0f %9.0f %9.0f  %5.1f%%' % (i, ff_by_inst[i], ff_by_inst[i] * FA, priv[i], shared[i], a, 100 * a / T))
print('== by module, the three tiles folded: instances, flops, flop area, logic, total ==')
mk = collections.defaultdict(lambda: [0, 0, 0.0, 0.0])
for a, i in rows:
    k = kind(i + '.x').rsplit('.', 1)[0]
    mk[k][0] += 1; mk[k][1] += ff_by_inst[i]; mk[k][2] += ff_by_inst[i] * FA; mk[k][3] += priv[i] + shared[i]
for k, v in sorted(mk.items(), key=lambda kv: -(kv[1][2] + kv[1][3])):
    print('  %-22s %3d %5d %9.0f %9.0f %9.0f  %5.1f%%' % (k, v[0], v[1], v[2], v[3], v[2] + v[3], 100 * (v[2] + v[3]) / T))
print('== by register (flops + its own next-state logic), top 60 ==')
rows = sorted(((ff_by_reg[r] * FA + excl[r], r) for r in set(list(ff_by_reg) + list(excl))), reverse=True)
for a, r in rows[:60]:
    print('  %-46s %4d flops %8.0f + logic %8.0f (%4d cells) = %8.0f  %5.2f%%' % (r, ff_by_reg[r], ff_by_reg[r] * FA, excl[r], excl_n[r], a, 100 * a / T))
print('== by register kind, the three tiles and the FIFOs folded, top 45 ==')
rows = sorted(((kf[r] * FA + kl[r], r) for r in set(list(kf) + list(kl))), reverse=True)
for a, r in rows[:45]:
    print('  %-34s %4d flops %8.0f + own logic %8.0f = %8.0f  %5.2f%%' % (r, kf[r], kf[r] * FA, kl[r], a, 100 * a / T))
print('== shared inside one instance, folded, top 25 ==')
for (i, s), a in ks.most_common(25): print('  %8.0f  %5.2f%%  %-14s %s' % (a, 100 * a / T, i, ' '.join(s)))
print('== shared inside one instance, top 40 (instance, sink registers) ==')
for (i, s), a in buckets.most_common(40): print('  %8.0f  %-28s %s' % (a, i, ' '.join(s[:6])))
print('== reaching several instances, top 25 (charged instance <- sink instances) ==')
for (i, s), a in shared_by.most_common(25): print('  %8.0f  %-28s %s' % (a, i, ' '.join(s)))

# ---- designer-level groups: every flop, its own logic and every shared bucket falls in one
RULES = [  # (group, regex on the folded register kind)
    ('FIFO storage: 12 FIFOs x 16 bytes, flops and write-enable muxes', r'tile\*\.fifo\*\.mem$'),
    ('FIFO pointers, yosys read-pointer copies, flags', r'tile\*\.fifo\*\.'),
    ('register files: 3 x 2 threads x 8 x 16 bits, flops and write enables', r'tile\*\.u_core\.regs$'),
    ('timers: period, prescale, NOW, DEADLINE per thread', r'tile\*\.u_core\.(period|prescale|now|deadline)$'),
    ('PC, LR, branch targets, fetch address', r'tile\*\.u_core\.(pc|lr)$|u_sram:A_ADDR'),
    ('core: flags, DELAY, cyc, run state, thread selects', r'tile\*\.u_core\.'),
    ('host SPI read-back: tx_shift / MISO and the read mux in front of it', r'tile\*\.u_host\.(tx_shift|miso)$'),
    ('host SPI: receive side, write decode, IMEM port registers', r'tile\*\.u_host\.|u_sram:A_(DIN|WEN|REN)'),
    ('capture/replay: entry queue and prefetch (q0 q1 pf0 pf1)', r'tile\*\.u_cr\.(q0|q1|pf0|pf1)$'),
    ('capture/replay: configuration, counters, control', r'tile\*\.u_cr\.'),
    ('serializer: receive bit timer rx_cnt and its reload arithmetic', r'tile\*\.u_ser\.rx_cnt$'),
    ('serializer: CRC register crc_m (CRC-16/32) and crc5', r'tile\*\.u_ser\.crc'),
    ('serializer: the rest (shifters, state, flags)', r'tile\*\.u_ser\.'),
    ('pin unit: drive registers and command decode', r'tile\*\.u_pins\.(uio_oe|uio_out|uo_out|od_mask)$'),
    ('pin unit: synchronisers and level history', r'tile\*\.u_pins\.'),
    ('front end: PASS, OWN, LOOP, SEL registers', r'u_front\.(pass|own|loop|sel)$'),
    ('front end: its SPI slave', r'u_front\.'),
    ('crossbar and pad outputs', r'u_xbar\.|pad:'),
    ('tile glue (fetch_ok)', r'tile\*\.'),
]
def group_of(k):
    for g, rx in RULES:
        if re.search(rx, k): return g
    return 'other: ' + k
G = collections.Counter(); GF = collections.Counter()
for r, n in ff_by_reg.items(): G[group_of(kind(r))] += n * FA; GF[group_of(kind(r))] += n
for r, a in excl.items(): G[group_of(kind(r))] += a
EXE = 'core execute datapath: register reads, ALU, result mux (logic shared by regs / flags / PC)'
for (i, s), a in buckets.items():
    ks = sorted(set(kind(i + '.' + x) for x in s))
    gs = set(group_of(k) for k in ks)
    if kind(i) == 'tile*.u_core' and 'tile*.u_core.regs' in ks: G[EXE] += a   # the write-data bus and what feeds it
    elif len(gs) == 1: G[next(iter(gs))] += a
    elif kind(i) == 'tile*.u_core': G['core: decode and wait/commit logic shared by PC, flags, timers'] += a
    else: G[sorted(gs)[0].split(':')[0] + ': logic shared between its register groups'] += a
for (i, s), a in shared_by.items(): G['logic that reaches several module instances (decode and data buses between modules)'] += a
print('== designer-level groups (sum = total) ==')
for g, a in G.most_common(): print('  %9.0f %5.1f%% %5d flops  %s' % (a, 100 * a / T, GF[g], g))
print('  %9.0f' % sum(G.values()))
