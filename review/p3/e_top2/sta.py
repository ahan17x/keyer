#!/usr/bin/env python3
"""review/p3/e_top2/sta.py JSON LIBERTY [--from REGEX] [--groups REGEX,...] [--path GROUP]

A small static timing analysis of a flat netlist mapped to the CMOS5L cells (yosys
write_json), so that the longest path to EVERY end point is known, not only the single
worst one that ABC's `stime -p` prints. Pre-layout: no wires, no clock tree.

  delay model   the liberty's own NLDM tables: cell_rise / cell_fall and the output
                transitions, bilinear in (input transition, output load), rise and fall
                kept apart, unateness from timing_sense
  load          the input capacitances of the pins a net drives; 6 fF on a top output
                (the load of the layout flow's ABC script)
  start points  flop Q (time 0 at the Q pin: no clock-to-Q), SRAM macro outputs and top
                inputs (time 0), all with a 50 ps transition
  end points    flop D, SRAM macro inputs, top outputs (no setup time)
  --from REGEX  only start points whose name matches (e.g. the instruction word)

Prints one line per end-point group (register name without its indices): the longest
arrival in ps, the number of cells on that path, how many of them are buffers or
inverters, and the start point. --path GROUP also lists the cells of that path.
--area 1 prints only the number of standard cells and their area."""
import json, re, sys, collections

def parse_liberty(path):
    txt = open(path).read().replace('\\\n', ' ')
    cells, stack = {}, []
    cell = pin = arc = None
    for line in txt.split('\n'):
        s = line.strip()
        if not s: continue
        m = re.match(r'([\w.]+)\s*\((.*?)\)\s*\{$', s)
        if m:
            kind, arg = m.group(1), m.group(2).strip().strip('"')
            stack.append(kind)
            if kind == 'cell': cell = cells[arg] = {'pins': {}, 'area': 0.0}
            elif kind == 'pin' and cell is not None: pin = cell['pins'][arg] = {'dir': None, 'cap': 0.0, 'arcs': []}
            elif kind == 'timing' and pin is not None: arc = {'tables': {}}; pin['arcs'].append(arc)
            elif arc is not None and kind in ('cell_rise', 'cell_fall', 'rise_transition', 'fall_transition'):
                arc['tables'][kind] = cur = {}
            continue
        if s.startswith('}'):
            k = stack.pop() if stack else None
            if k == 'cell': cell = pin = arc = None
            elif k == 'pin': pin = arc = None
            elif k == 'timing': arc = None
            continue
        top = stack[-1] if stack else None
        m = re.match(r'(\w+)\s*:\s*(.*?)\s*;', s)
        if m:
            a, v = m.group(1), m.group(2).strip('"')
            if top == 'cell' and a == 'area': cell['area'] = float(v)
            elif top == 'pin' and a == 'direction': pin['dir'] = v
            elif top == 'pin' and a == 'capacitance': pin['cap'] = float(v)
            elif top == 'timing' and a in ('related_pin', 'timing_sense', 'timing_type'): arc[a] = v
            continue
        m = re.match(r'(index_1|index_2|values)\s*\((.*)\)\s*;', s)
        if m and top in ('cell_rise', 'cell_fall', 'rise_transition', 'fall_transition') and arc is not None:
            rows = [[float(x) for x in r.split(',')] for r in re.findall(r'"(.*?)"', m.group(2))]
            arc['tables'][top][m.group(1)] = rows[0] if m.group(1) != 'values' else rows
    return cells

def interp(tab, slew, load):
    xs, ys, v = tab['index_1'], tab['index_2'], tab['values']
    def seg(a, x):
        i = 0
        while i < len(a) - 2 and x > a[i + 1]: i += 1
        return i, (x - a[i]) / (a[i + 1] - a[i])
    i, fx = seg(xs, slew); j, fy = seg(ys, load)
    a = v[i][j] + (v[i][j + 1] - v[i][j]) * fy
    b = v[i + 1][j] + (v[i + 1][j + 1] - v[i + 1][j]) * fy
    return a + (b - a) * fx

IS_FLOP = lambda t: bool(re.search(r'_s?df', t))
IS_MACRO = lambda t: t.startswith('RM_IHP')
NEG = float('-inf')

def main():
    args = sys.argv[1:]
    jpath, lpath = args[0], args[1]
    opt = dict(zip(args[2::2], args[3::2]))
    src_re = re.compile(opt['--from']) if '--from' in opt else None
    lib = parse_liberty(lpath)
    J = json.load(open(jpath))
    top = [k for k, v in J['modules'].items() if v.get('attributes', {}).get('top')] or list(J['modules'])
    M = J['modules'][top[0]]
    name = {}
    for n, v in M['netnames'].items():
        for i, b in enumerate(v['bits']):
            if isinstance(b, int):
                nm = n if len(v['bits']) == 1 else '%s[%d]' % (n, i)
                key = (v.get('hide_name', 0), len(nm))
                if b not in name or key < name[b][0]: name[b] = (key, nm)
    name = {b: v[1] for b, v in name.items()}
    cells = {c: v for c, v in M['cells'].items() if v['type'] in lib or IS_MACRO(v['type'])}
    if '--area' in opt:
        std = [v['type'] for v in cells.values() if not IS_MACRO(v['type'])]
        print('%d cells %.1f um^2' % (len(std), sum(lib[t]['area'] for t in std)))
        return
    load = collections.Counter(); readers = collections.defaultdict(list); driver = {}
    arr = {}                                   # bit -> [rise, fall] arrival; slw likewise
    slw = {}; prev = {}                        # prev[bit][edge] = (cell, in bit, in edge)
    def source(b, nm):
        ok = src_re is None or src_re.search(nm)
        arr[b] = [0.0, 0.0] if ok else [NEG, NEG]; slw[b] = [0.05, 0.05]; prev[b] = [None, None]
    for p, v in M['ports'].items():
        for i, b in enumerate(v['bits']):
            if not isinstance(b, int): continue
            if v['direction'] == 'input': source(b, '%s[%d]' % (p, i))
            else: load[b] += 0.006
    ends = []                                  # (name, bit)
    comb = []
    for c, v in cells.items():
        t = v['type']
        if IS_MACRO(t):
            for p, bits in v['connections'].items():
                for i, b in enumerate(bits):
                    if not isinstance(b, int): continue
                    if p.endswith('DOUT'): source(b, '%s/%s[%d]' % (c, p, i))
                    elif 'CLK' not in p: ends.append(('%s/%s' % (c, p), b))
            continue
        pins = lib[t]['pins']
        for p, bits in v['connections'].items():
            b = bits[0]
            if not isinstance(b, int): continue
            if pins[p]['dir'] == 'output':
                driver[b] = c
                if IS_FLOP(t): source(b, name.get(b, c))
            else:
                load[b] += pins[p]['cap']
                if IS_FLOP(t):
                    if p == 'D':
                        q = v['connections'].get('Q', v['connections'].get('Q_N'))[0]
                        ends.append((name.get(q, c), b))
                else: readers[b].append(c)
        if not IS_FLOP(t): comb.append(c)
    for p, v in M['ports'].items():
        if v['direction'] == 'output':
            for i, b in enumerate(v['bits']):
                if isinstance(b, int): ends.append(('%s[%d]' % (p, i), b))
    # topological order over the combinational cells
    need = {}
    for c in comb:
        v = cells[c]; pins = lib[v['type']]['pins']
        need[c] = sum(1 for p, bits in v['connections'].items()
                      if pins[p]['dir'] != 'output' and isinstance(bits[0], int) and bits[0] not in arr)
    ready = [c for c in comb if need[c] == 0]; done = 0
    while ready:
        c = ready.pop(); done += 1
        v = cells[c]; pins = lib[v['type']]['pins']
        for p, bits in v['connections'].items():
            if pins[p]['dir'] != 'output' or not isinstance(bits[0], int): continue
            ob = bits[0]; a = [NEG, NEG]; s = [0.05, 0.05]; pv = [None, None]
            for arc in pins[p]['arcs']:
                ib = v['connections'].get(arc.get('related_pin'), [None])[0]
                if not isinstance(ib, int) or ib not in arr: continue
                sense = arc.get('timing_sense', 'non_unate')
                for oe, (dt, tt) in enumerate((('cell_rise', 'rise_transition'), ('cell_fall', 'fall_transition'))):
                    if dt not in arc['tables']: continue
                    ies = [oe] if sense == 'positive_unate' else [1 - oe] if sense == 'negative_unate' else [0, 1]
                    for ie in ies:
                        if arr[ib][ie] == NEG: continue
                        d = arr[ib][ie] + interp(arc['tables'][dt], slw[ib][ie], load[ob])
                        if d > a[oe]:
                            a[oe] = d; s[oe] = interp(arc['tables'][tt], slw[ib][ie], load[ob]); pv[oe] = (c, ib, ie)
            arr[ob] = a; slw[ob] = s; prev[ob] = pv
            for r in readers[ob]:
                need[r] -= 1
                if need[r] == 0: ready.append(r)
    if done != len(comb): print('warning: %d of %d cells not reached (loop or undriven input)' % (len(comb) - done, len(comb)))
    def trace(b):
        e = 0 if arr[b][0] >= arr[b][1] else 1; path = []
        while prev.get(b) and prev[b][e]:
            c, ib, ie = prev[b][e]; path.append((c, cells[c]['type'].replace('sg13cmos5l_', ''), arr[b][e])); b, e = ib, ie
        return path[::-1], name.get(b, '?')
    groups = {}
    for nm, b in ends:
        if b not in arr: continue
        g = re.sub(r'\[\d+\]', '', nm)
        t = max(arr[b])
        if g not in groups or t > groups[g][0]: groups[g] = (t, b, nm)
    want = [re.compile(x) for x in opt['--groups'].split(',')] if '--groups' in opt else None
    rows = sorted(groups.items(), key=lambda kv: -kv[1][0])
    worst = rows[0] if rows else None
    for g, (t, b, nm) in rows:
        if t == NEG or (want and not any(w.search(g) for w in want)): continue
        path, st = trace(b)
        nb = sum(1 for _, ty, _ in path if ty.startswith('buf_') or ty.startswith('inv_'))
        print('%8.0f ps %3d cells (%2d buf/inv)  %-34s <- %s' % (t * 1000, len(path), nb, nm, st))
        if opt.get('--path') == g:
            for c, ty, at in path: print('            %8.0f  %s' % (at * 1000, ty))
    if worst: print('worst end point: %s %.0f ps' % (worst[1][2], worst[1][0] * 1000))

if __name__ == '__main__':
    main()
