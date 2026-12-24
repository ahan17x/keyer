"""Write a stub of the stdcell models with only module names and output
ports (what test/sdf_delays.py cell_outputs() reads), derived from the SDF's
IOPATH outputs per CELLTYPE, the netlist's tie-cell pins, and empty modules
for every other cell type in the netlist. Used only because the PDK is not
installed locally; validated by reproducing the CI run's printed counts."""
import re, sys
nl, sdf, out = sys.argv[1:4]
outs = {}
text = open(sdf).read()
for m in re.finditer(r'\(CELL\s*\(CELLTYPE "(\w+)"\)\s*\(INSTANCE [^)]*\)(.*?)(?=\(CELL\s*\(CELLTYPE|\Z)', text, re.S):
    ct = m.group(1)
    if ct.startswith("RM_") or ct == "tt_um_ahan17x_keyer":
        continue
    for p in re.finditer(r"\(IOPATH (?:\(\w+ \S+\)|\S+) (\S+) ", m.group(2)):
        outs.setdefault(ct, set()).add(p.group(1))
cells = set(re.findall(r"^ (sg13cmos5l_\w+) ", open(nl).read(), re.M))
outs.setdefault("sg13cmos5l_tiehi", set()).add("L_HI")
outs.setdefault("sg13cmos5l_tielo", set()).add("L_LO")
with open(out, "w") as f:
    for c in sorted(cells):
        f.write("module %s ();\n" % c)
        for o in sorted(outs.get(c, ())):
            f.write("  output %s;\n" % o)
        f.write("endmodule\n")
print(len(cells), "cell types;", sum(1 for c in cells if outs.get(c)), "with outputs")
