#!/usr/bin/env python3
"""extra.py CLONE WORKDIR: the red team's own two property files (props/) on
the frozen RTL (must pass) and on uncaught mutants
(must fail; tile mutants that need a long SPI set-up are left to sim.py)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv; sys.argv = [argv[0], argv[1], argv[2], "none"]
clone, work = map(os.path.abspath, argv[1:3])
src = open(HERE + "/rt.py").read().split("\nargs = [a for")[0]
exec(compile(src, "rt.py", "exec"))
run.HERE = HERE + "/props"
s0n = run.s0name
run.s0name = lambda t: ("`define RT_S0\n" + s0n(t)) if "RT_S0" in t else s0n(t)
for k, pre in (("core", "keyer_"), ("s0core", "keyer_s0_")):
    T[k + "_E"] = dict(kind="core", pre=pre, defs=["Q_E"], engine="pdr")
def go(t, b):
    if b: run.BUGS[b] = mutants.M[b]
    v, el, det = check(t, b, os.path.join(work, "extra_%s_%s" % (b or "frozen", t)))
    print("EXTRA %-18s %-9s %-7s %6.1f s  %s" % (b or "frozen", t, v, el, det), flush=True)
CORE = ["c01_wait_twice", "c02_rst_pc", "c03_halt_starts", "c05_bp_level2", "c06_bdr_late", "c07_reset_run1", "c08_reset_vals"]
for s0 in ("", "s0") if "--mutants" not in argv else ():
    go(s0 + "tile_G", None); go(s0 + "tile_G", "t10_cmd_ser"); go(s0 + "core_E", None)
for b in CORE: go("core_E", b)              # 512-word kind only
