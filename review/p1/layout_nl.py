"""review/p1/layout_nl.py: the final layout netlist of the run as a graph (shared by the layout_* scripts)."""
import os, re, collections
def load_layout(run):
    txt = open(run + '/GDS_logs/runs/wokwi/final/nl/tt_um_ahan17x_keyer.nl.v').read()
    cells = {}
    for t, n, body in re.findall(r'^\s*(sg13cmos5l_\w+|RM_IHP\w+)\s+(\\?\S+)\s*\((.*?)\);', txt, re.S | re.M):
        if 'FILLER' in n or t.startswith('sg13cmos5l_fill') or t.startswith('sg13cmos5l_decap'): continue
        pins = {}
        for p, net in re.findall(r'\.(\w+)\(\s*([^()]*?)\s*\)', body):
            pins[p] = net.strip()
        # bus pins of the macros: .A_DOUT({a, b, ...})
        for p, lst in re.findall(r'\.(\w+)\(\s*\{(.*?)\}\s*\)', body, re.S):
            pins[p] = [x.strip() for x in lst.split(',')]
        cells[n.lstrip('\\')] = (t, pins)
    return cells
OUT = ('Q', 'Q_N', 'X', 'Y', 'L_HI', 'L_LO', 'A_DOUT', 'Z')
def graph(cells):
    driver, readers = {}, collections.defaultdict(list)
    for n, (t, pins) in cells.items():
        for p, net in pins.items():
            for x in (net if isinstance(net, list) else [net]):
                x = x.lstrip('\\').strip()
                if p in OUT: driver[x] = n
                else: readers[x].append((n, p))
    return driver, readers
def qnet(cells, n):
    q = cells[n][1].get('Q'); return q.lstrip('\\').strip() if q else n
def fold(x):
    x = re.sub(r'^tile\d\.u_tile', 'tile*', x)
    x = re.sub(r'fifos\[\d\]\.u_(inbox|outbox)', 'fifo*', x)
    return re.sub(r'\[\d+\]', '', x)
