"""review/p1/netlist.py: helpers over a yosys write_json netlist (mapped to the CMOS5L library)."""
import json, re, sys, collections

def liberty_areas(lib):
    areas, cell = {}, None
    for line in open(lib):
        m = re.match(r'\s*cell\s*\(\s*"?([\w$]+)"?\s*\)', line)
        if m: cell = m.group(1); continue
        m = re.match(r'\s*area\s*:\s*([\d.]+)', line)
        if m and cell and cell not in areas: areas[cell] = float(m.group(1))
    return areas

OUT_PINS = {'Q', 'Q_N', 'X', 'Y', 'L_HI', 'L_LO', 'A_DOUT', 'GCLK', 'Z'}
def is_flop(t): return 'dfrbp' in t or 'sdfrbp' in t or 'sdfbbp' in t

class Mod:
    """One module of the netlist: cells, the driver of each net bit, the readers of each bit."""
    def __init__(self, j, name):
        m = j['modules'][name]
        self.name = name
        self.cells = {c: v for c, v in m['cells'].items() if v['type'] != '$scopeinfo'}
        self.ports = m['ports']
        self.bitname = {}                       # bit -> best public name
        for n, v in m['netnames'].items():
            for i, b in enumerate(v['bits']):
                if isinstance(b, int):
                    nm = n if len(v['bits']) == 1 else '%s[%d]' % (n, i)
                    old = self.bitname.get(b)
                    # prefer public names, then the deepest hierarchical one (the flop's own module)
                    key = (v.get('hide_name', 0), -nm.count('.'), len(nm))
                    if old is None or key < old[0]: self.bitname[b] = (key, nm)
        self.bitname = {b: v[1] for b, v in self.bitname.items()}
        self.allnames = collections.defaultdict(list)      # bit -> every name of it
        for n, v in m['netnames'].items():
            for i, b in enumerate(v['bits']):
                if isinstance(b, int):
                    self.allnames[b].append(n if len(v['bits']) == 1 else '%s[%d]' % (n, i))
        self.driver, self.readers = {}, collections.defaultdict(list)
        for c, v in self.cells.items():
            dirs = v.get('port_directions', {})
            for p, bits in v['connections'].items():
                out = dirs.get(p) == 'output' if dirs else p in OUT_PINS
                for b in bits:
                    if not isinstance(b, int): continue
                    if out: self.driver[b] = c
                    else: self.readers[b].append((c, p))
        self.outbits = {}
        for p, v in self.ports.items():
            if v['direction'] == 'output':
                for i, b in enumerate(v['bits']):
                    if isinstance(b, int): self.outbits.setdefault(b, '%s[%d]' % (p, i))
    def flops(self):
        return {c: v for c, v in self.cells.items() if is_flop(v['type'])}
    def qname(self, c):
        return self.bitname.get(self.cells[c]['connections']['Q'][0], c)

def load(path): return json.load(open(path))
