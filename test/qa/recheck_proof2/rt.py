#!/usr/bin/env python3
"""QA's red team of the timing proofs on branch proof2 (2026-12-28).

    P2=<checkout of proof2> python3 test/qa/recheck_proof2/rt.py p1b|r1|r2 [bug ...]

Plants each bug in a copy of the frozen RTL (keyer-s5) with proof2's own
builder (formal/timing/run.py, unchanged) and runs every task whose model
holds the edited file, on each tile kind that has the code, the likely ones
first. `caught`: a task gives a counterexample. `refused`: an induction step
fails, no trace. `NOT CAUGHT`: every such task proves its properties on the
edited RTL. JOBS bugs at a time (default 3); TMO seconds per PDR (default 120).

SPDX-License-Identifier: Apache-2.0
"""
import os, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
HERE = os.path.dirname(os.path.abspath(__file__))
P2 = os.environ["P2"]
sys.path[:0] = [os.path.join(P2, "formal", "timing"), HERE]
os.environ.setdefault("TMO", "120")
import run, attack


_loc, _frozen, _holds = threading.local(), run.frozen, attack.holds
def frozen(name):
    """The frozen text; with the thread's own edit when the bug is in the header."""
    t = _frozen(name); e = getattr(_loc, "isa", None)
    if e and name.endswith("isa.vh"):
        olds, news = [x if isinstance(x, tuple) else (x,) for x in e[1:3]]
        s0 = (lambda x: x.replace("KEYER_", "KEYER_S0_")) if name.startswith("keyer_s0_") else (lambda x: x)
        for i, o in enumerate(olds):
            if t.count(s0(o)) != 1:
                sys.exit("header text occurs %d times" % t.count(s0(o)))
            t = t.replace(s0(o), "@%d@" % i)
        for i, n in enumerate(news):
            t = t.replace("@%d@" % i, s0(n))
    return t
run.frozen = frozen
attack.holds = lambda spec, suffix: spec["kind"] != "chip" if suffix == "isa" else _holds(spec, suffix)

def p1b():
    sys.path.insert(0, os.path.join(HERE, "..", "recheck_110", "p1b"))
    import plant
    first = {"tile": ["tile_P", "tile_U", "tile_R"], "core": ["core_V"], "host": ["tile_H"], "fifo": ["tile_W"]}
    return {b: (s, o, n, first[s], w) for b, (s, o, n, w) in plant.M.items()}

def main(a):
    which = a.pop(0)
    if which == "p1b":
        bugs = p1b()
    else:
        import bugs as B
        bugs = B.R[which]
    run.BUGS.update(bugs)
    T = run.tasks(); base = tempfile.mkdtemp(prefix="qa_p2_"); jobs = []
    for b in a or bugs:
        kinds = [""] if bugs[b][0].startswith(("tt_", "keyer_")) else ["keyer_", "keyer_s0_"]
        jobs += [(b, k) for k in kinds if len(bugs[b]) < 6 or bugs[b][5] == k]
    def one(b, k):
        _loc.isa = bugs[b] if bugs[b][0] == "isa" else None
        try:
            return attack.one(T, base, b, k, bugs[b])
        except SystemExit as e:
            return "NOT PLANTED", "", str(e)[:150], 0
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as ex:
        todo = {ex.submit(one, b, k): (b, k) for b, k in jobs}
        for f in as_completed(todo):
            (b, k), (v, where, det, el) = todo[f], f.result()
            v = {"PASSES": "NOT CAUGHT"}.get(v, v)
            print("%-15s %-4s %-11s %4.0f s  %s %s | %s" % (b, {"keyer_": "s5", "keyer_s0_": "s0", "": "chip"}[k], v, el, where, det, bugs[b][4]), flush=True)

if __name__ == "__main__":
    main(sys.argv[1:])
