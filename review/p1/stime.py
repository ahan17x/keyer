"""review/p1/stime.py LOG CORNER [JSON] [-v]: summarise ABC's last `stime -p` critical path
in a yosys log; with the netlist JSON the end point is resolved to the register it feeds."""
import re, sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
log = open(sys.argv[1]).read(); corner = sys.argv[2]
last = log[log.rfind('ABC: WireLoad'):]
m = re.search(r'Delay =\s*([\d.]+) ps', last)
rows = re.findall(r'ABC: Path\s+\d+ --\s+\d+ : \d+\s+\d+\s+(\S+)\s+A =\s*([\d.]+)\s+Df =\s*([\d.]+)', last)
se = re.search(r'ABC: Start-point = pi\d+ \((.*?)\)\.\s+End-point = po\d+ \((.*?)\)\.', last)
gates = [r[0].replace('sg13cmos5l_', '') for r in rows if r[0] != 'pi']
start, end = (se.group(1), se.group(2)) if se else ('?', '?')
if len(sys.argv) > 3 and sys.argv[3].endswith('.json'):
    from netlist import Mod, is_flop
    J = json.load(open(sys.argv[3])); top = [k for k, v in J['modules'].items() if v.get('attributes', {}).get('top')][0]
    M = Mod(J, top)
    nn = J['modules'][top]['netnames']
    def bits_of(name):
        n = name.lstrip('\\'); mm = re.match(r'(.*) \[(\d+)\]$', n)
        base, idx = (mm.group(1), int(mm.group(2))) if mm else (n, 0)
        if base not in nn:
            cand = [k for k in nn if k.endswith(base)]
            if len(cand) != 1: return None
            base = cand[0]
        return nn[base]['bits'][idx]
    b = bits_of(end)
    if b is not None:
        rd = [(c, p) for c, p in M.readers.get(b, [])]
        names = []
        for c, p in rd:
            t = M.cells[c]['type']
            if is_flop(t): names.append(sorted(M.allnames[M.cells[c]['connections']['Q'][0]], key=lambda n: (n.count('$'), len(n)))[0])
            elif t.startswith('RM_IHP'): names.append(c + '/' + p)
        if names: end = names[0]
        elif b in M.outbits: end = 'pad ' + M.outbits[b]
    start = start.lstrip('\\').replace(' [', '[')
nbuf = sum(1 for g in gates if g.startswith('buf_'))
area = re.search(r"Chip area for (?:top )?module.*?: ([\d.]+)", log)
print('%-4s longest path %6.0f ps, %2d gates (%d buffers), %s -> %s' % (
    corner, float(m.group(1)) if m else -1, len(gates), nbuf, start, end))
if '-v' in sys.argv: print('     ' + ' '.join(gates))
