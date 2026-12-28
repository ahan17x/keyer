"""The planted SDF files of report.md (from a copy of gds run 51012864700's
slow-corner SDF; the original is not changed).
  python3 make_sdf_plants.py ORIGINAL.sdf
writes plant_S1_all_iopath_unmatched.sdf, plant_S2_flop_iopath_unmatched.sdf,
plant_S3_slow_x1.2.sdf here."""
import re, sys
t = open(sys.argv[1]).read()
# S1: every CELL's INSTANCE name gets a suffix: no IOPATH entry names a netlist instance
open("plant_S1_all_iopath_unmatched.sdf", "w").write(
    re.sub(r"\(INSTANCE ([^)\s]+)\)", lambda m: "(INSTANCE %s_x)" % m.group(1), t))
# S2: only the 4,952 flops' CELL entries renamed: every clock-to-Q delay is lost
f = lambda m: m.group(0).replace("(INSTANCE ", "(INSTANCE zz", 1) if '"sg13cmos5l_dfrbpq' in m.group(0) else m.group(0)
open("plant_S2_flop_iopath_unmatched.sdf", "w").write(
    re.sub(r'\(CELL\s*\(CELLTYPE "\w+"\)\s*\(INSTANCE [^)]*\)', f, t))
# S3: every delay x 1.2 (a chip that misses 60 MHz at the slow corner)
tr = lambda m: "(" + ":".join("%.3f" % (float(v) * 1.2) if v else v for v in m.group(1).split(":")) + ")"
open("plant_S3_slow_x1.2.sdf", "w").write(re.sub(r"\(([-\d.]*:[-\d.]*:[-\d.]*)\)", tr, t))
