#!/usr/bin/env python3
"""sim.py CLONE WORKDIR: for each uncaught mutant, the directed Icarus check
(tb_core.v, tb_pins.v, tb_tile.v) on the frozen RTL and on the mutant."""
import os, sys, subprocess
HERE = os.path.dirname(os.path.abspath(__file__)); clone, work = map(os.path.abspath, sys.argv[1:3])
sys.dont_write_bytecode = True; sys.path[:0] = [clone + "/formal/timing", HERE]
import run, mutants
CHECK = {"c01_wait_twice": ("core", 1), "c02_rst_pc": ("core", 2), "c03_halt_starts": ("core", 3), "c05_bp_level2": ("core", 5),
  "c06_bdr_late": ("core", 6), "c07_reset_run1": ("core", 4), "c08_reset_vals": ("core", 7), "c15_push1_lost": ("core", 8),
  "p01_pinmode_drop": ("pins", 1), "p02_ser_sel_drop": ("pins", 2), "p03_ser_wout_drop": ("pins", 3), "p04_od_defer": ("pins", 4),
  "p05_set_releases": ("pins", 5), "p06_uo16": ("pins", 6), "p07_pin24": ("pins", 7), "p10_reset_oe": ("pins", 8), "p11_outb_prev": ("pins", 9),
  "t01_run_swap": ("tile", 1), "t02_rst_swap": ("tile", 2), "t03_pcwe_swap": ("tile", 3), "t04_push_swap": ("tile", 4),
  "t09_cmd_rep": ("tile", 5), "h01_clr_then_rst": ("tile", 6), "h02_ctrl_again": ("tile", 7), "f01_full15": ("tile", 9)}
for b, (tb, t) in CHECK.items():
    suf, old, new, first, what = mutants.M[b]; run.BUGS[b] = (suf, old, new, first, what)
    for pre in ("keyer_", "keyer_s0_"):
        if pre == "keyer_s0_" and b in mutants.S5ONLY: continue
        for who in ("frozen", "mutant"):
            d = os.path.join(work, "sim_%s_%s%s" % (b, pre, who)); os.makedirs(d, exist_ok=True)
            open(d + "/" + pre + "isa.vh", "w").write(run.frozen(pre + "isa.vh"))
            files = [tb] if tb != "tile" else run.TILE_FILES
            for f in files: open(d + "/" + pre + f + ".v", "w").write(run.frozen(pre + f + ".v"))
            if who == "mutant": run.plant(d, pre, b)
            cmd = ["iverilog", "-g2012", "-I", d, "-o", d + "/a.out", "-DT=%d" % t, "-D%s=%s%s" % (tb.upper(), pre, tb),
                   "-DKEYER_IMEM_FLOPS", "-DKEYER_S0_IMEM_FLOPS", "-DPCW=%d" % (9 if pre == "keyer_" else 8)]
            if pre == "keyer_": cmd.append("-DHAS_HI")
            r = run.sh(cmd + [HERE + "/tb_%s.v" % tb] + [d + "/" + pre + f + ".v" for f in files])
            if r.returncode: print(b, who, "BUILD", r.stdout[-600:]); continue
            r = subprocess.run(["perl", "-e", "alarm 60; exec @ARGV", "vvp", "-n", d + "/a.out"], stdout=subprocess.PIPE, universal_newlines=True)
            L = r.stdout.strip().splitlines() or ["no output"]
            print("SIM %-18s %-9s %-7s %s" % (b, pre, who, L[-1])); [print("    " + x.strip()) for x in L[:-1]]
