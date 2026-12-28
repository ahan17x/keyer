#!/usr/bin/env python3
"""rt.py CLONE WORKDIR [--official] [mutant ...]
Plants each mutant of mutants.py in a copy of the frozen RTL (tag keyer-s5)
with the project's own builder (formal/timing/run.py, property files
unchanged) and runs every task whose model contains the edited file, on both
tile kinds. Stops at the first task that does not pass (that catches it).
Core files: one model with core_old + Q_S + Q_C + Q_H + Q_R together
("core_ALL": passes iff those five tasks pass), then core_D, tile_F, tile_G.
--official: the eight tasks one by one through run.run_task instead.
Each engine call: bmc3 for 3 s (30 s for a task expected to catch it), then pdr with TMO (default 600 s)."""
import os, re, sys, time, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
clone, work = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(clone, "formal", "timing"), HERE]
import run, mutants
TMO = int(os.environ.get("TMO", "600"))
run.TMO = TMO
T = run.tasks()
for k, pre in (("core", "keyer_"), ("s0core", "keyer_s0_")):
    T[k + "_ALL"] = dict(kind="core", pre=pre, defs=["Q_S", "Q_C", "Q_H", "Q_R"], engine="pdr")

def check(name, bug, d, bmc=3):
    spec = T[name]; engine = spec.get("engine", "pdr")
    shutil.rmtree(d, ignore_errors=True)
    ys = run.build(name, spec, d, bug, engine)
    t0 = time.time()
    r = run.sh(["yosys", "-q", "-l", d + "/model.log", "-s", ys])
    out = d + ("/design.aig" if engine == "pdr" else "/design.smt2")
    if r.returncode or not os.path.exists(out):
        return "ERROR", time.time() - t0, " | ".join(r.stdout.strip().splitlines()[-3:])
    if engine == "kind":
        v, _, det = run.kind_proof(d)
        return v, time.time() - t0, det
    for cmd, tag in (("bmc3 -F 300 -T %d" % bmc, "BMC"), ("pdr -T %d" % TMO, "PDR")):
        r = run.sh(["yosys-abc", "-c", "read_aiger %s; fold; strash; %s" % (out, cmd)])
        open(d + "/%s.log" % tag.lower(), "w").write(r.stdout)
        m = re.search(r"was asserted in frame (\d+)", r.stdout)
        if m: return "FAIL", time.time() - t0, "%s counterexample in frame %s" % (tag, m.group(1))
    if "Property proved" in r.stdout: return "PASS", time.time() - t0, "PDR proved"
    return "UNKNOWN", time.time() - t0, "PDR undecided"

args = [a for a in sys.argv[3:] if not a.startswith("--")] or list(mutants.M)
official = "--official" in sys.argv
for b in args:
    suf, old, new, first, what = mutants.M[b]
    run.BUGS[b] = (suf, old, new, first, what)
    for s0 in ("", "s0"):
        if s0 and b in mutants.S5ONLY: continue
        if suf == "core":
            base = (["core_" + x for x in ("old", "S", "C", "D", "H", "R")] if official else ["core_ALL", "core_D"]) + ["tile_F", "tile_G"]
        elif suf == "pins": base = ["pins_P", "pins_X", "tile_F", "tile_G"]
        else: base = ["tile_F", "tile_G"]
        order = first + [t for t in base if t not in first]
        caught = None
        for t in order:
            v, el, det = check(s0 + t, b, os.path.join(work, b + "__" + s0 + t), 30 if t in first else 3)
            print("%-18s %-11s %-8s %6.1f s  %s" % (b, s0 + t, v, el, det), flush=True)
            if v != "PASS":
                caught = (s0 + t, v); break
        print("RESULT %-18s %-3s %s" % (b, s0 or "s5", "caught by %s (%s)" % caught if caught else "NOT CAUGHT by " + " ".join(s0 + t for t in order)), flush=True)
