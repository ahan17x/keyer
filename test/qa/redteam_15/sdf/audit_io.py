"""Count the SDF's IOPATH entries that test/sdf_delays.py uses and the ones
it drops without a word (no netlist output with that instance and pin)."""
import sys, collections
sys.path.insert(0, sys.argv[1])
import sdf_delays as sd
nl, sdf = sys.argv[2], sys.argv[3]
cells = sys.argv[4:]
outs = sd.cell_outputs(cells)
head, insts = sd.parse_netlist(open(nl).read())
ic, io, ncell = sd.parse_sdf(open(sdf).read())
drv = set()
ctype = {}
for cell, name, conns in insts:
    ctype[name] = cell
    o = outs[cell]
    for pin, bits in conns:
        for j, t in enumerate(bits):
            if sd.is_const(t) or pin not in o: continue
            bit = len(bits) - 1 - j if len(bits) > 1 or o.get(pin, 0) > 1 else None
            drv.add((name, pin if bit is None else "%s[%d]" % (pin, bit)))
used = [k for k in io if k in drv]
dropped = [k for k in io if k not in drv]
print("IOPATH (instance, output) keys in the SDF: %d; matched to a netlist driver: %d; dropped silently: %d"
      % (len(io), len(used), len(dropped)))
c = collections.Counter(ctype.get(k[0], "<no such instance>") for k in dropped)
for k, v in c.most_common(10): print("   dropped by cell type:", k, v)
for k in dropped[:5]: print("   e.g.", k)
