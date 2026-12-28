#!/usr/bin/env python3
"""Simulate bugs of bugs.py in the frozen chip (harm_tb.v).  P2=... python3 harm.py [bug ...]
SPDX-License-Identifier: Apache-2.0"""
import glob, os, shutil, subprocess, sys, tempfile
os.environ.setdefault("TMO", "120")
import rt, bugs
run = rt.run; allb = {**bugs.R["r1"], **bugs.R["r2"]}; mac = glob.glob(rt.P2 + "/macro/RM*/*.v")
names = subprocess.check_output(["git", "-C", rt.P2, "ls-tree", "--name-only", "keyer-s5:src"], text=True).split()
seen, mods = set(), []
for m in sorted(mac):                      # both macros bring the same core file
    if os.path.basename(m) not in seen and "bb" not in os.path.basename(m):
        seen.add(os.path.basename(m)); mods.append(m)
for b in ["frozen"] + sys.argv[1:]:
    d = tempfile.mkdtemp(prefix="harm_"); rt._loc.isa = None
    for n in names:
        if n.endswith((".v", ".vh")) and not n.startswith("RM_"):
            open(os.path.join(d, n), "w").write(run.frozen(n))
    if b != "frozen":
        run.BUGS[b] = allb[b]
        for pre in ([""] if allb[b][0].startswith(("tt_", "keyer_")) else ["keyer_", "keyer_s0_"]):
            run.plant(d, pre, b)
    e = subprocess.run(["iverilog", "-g2012", "-DSYNTHESIS", "-I", d, "-o", d + "/a", os.path.join(rt.HERE, "harm_tb.v")]
                       + glob.glob(d + "/*.v") + mods, capture_output=True, text=True)
    o = subprocess.run(["vvp", "-n", d + "/a"], capture_output=True, text=True).stdout.split("\n/")[0].strip() if not e.returncode else e.stderr[-600:]
    print("%-13s %s" % (b, o), flush=True); shutil.rmtree(d)
