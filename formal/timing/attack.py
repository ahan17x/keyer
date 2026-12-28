#!/usr/bin/env python3
"""The attack rounds of 2026-12-28 (docs/PROOFS.md): every bug of a round
against every timing task whose model holds the edited file, on both tile
kinds.

    python3 formal/timing/attack.py 1            # round 1
    python3 formal/timing/attack.py 1 name ...   # some bugs of it

A bug is caught when any task fails; the first one that does is named. It
passes only when every such task proves its properties on the edited RTL. It
is refused when a task's induction step fails on it and the bounded search
finds no counterexample from the reset: the suite is red, without a trace. The
tasks named with the bug (the ones expected to see it) are tried first.
Environment as for run.py; TMO defaults to 120 here."""
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

os.environ.setdefault("TMO", "120")
import run
from bugs_rounds import ROUNDS


def holds(spec, suffix):
    """Does the model of this task contain the file, and not a stand-in for it?"""
    if spec["kind"] == "chip":
        return suffix in ("tt_um_ahan17x_keyer", "keyer_front", "keyer_xbar")
    if spec["kind"] == "unit":
        return suffix == spec["unit"]
    if spec["kind"] == "tile":
        return suffix == "tile" or suffix in spec.get("real", run.TILE_FILES[1:])
    return suffix == spec["kind"]


def one(T, base, bug, pre, entry):
    suffix, want = entry[0], entry[3]
    if len(entry) > 5 and entry[5] != pre:
        return None
    first = [("s0" if pre == "keyer_s0_" else "") + t for t in want]
    names = [t for t in first if t in T] + [t for t in T if t not in first]
    seen, t0 = [], time.time()
    for t in names:
        spec = T[t]
        if spec["pre"] != pre or not holds(spec, suffix):
            continue
        v, _, _, detail = run.run_task(t, dict(spec, bmc=8), base, bug=bug)
        if v == "FAIL":
            return "caught", t, detail.split("; ")[-1], time.time() - t0
        if v == "REFUSED":
            return "refused", t, detail, time.time() - t0
        seen.append((t, v))
    odd = ["%s %s" % x for x in seen if x[1] != "PASS"]
    if odd:
        return "NO VERDICT", ", ".join(odd), "", time.time() - t0
    return "PASSES", " ".join(t for t, _ in seen), "", time.time() - t0


def main(argv):
    bugs = ROUNDS[int(argv[0])]
    run.BUGS.update(bugs)
    T = run.tasks()
    base = os.environ.get("BUILD") or tempfile.mkdtemp(prefix="keyer_attack_")
    jobs = [(b, pre) for b in (argv[1:] or bugs)
            for pre in (("",) if bugs[b][0].startswith(("tt_", "keyer_")) else ("keyer_", "keyer_s0_"))]
    missed = []
    with ThreadPoolExecutor(max_workers=run.JOBS) as ex:
        todo = {ex.submit(one, T, base, b, pre, bugs[b]): (b, pre) for b, pre in jobs}
        for f in as_completed(todo):
            (b, pre), res = todo[f], f.result()
            if res is None:
                continue
            v, where, detail, t = res
            if v not in ("caught", "refused"):
                missed.append(b)
            print("%-16s %-4s %-10s %5.0f s  %-12s %s | %s" % (
                b, {"keyer_": "s5", "keyer_s0_": "s0", "": "chip"}[pre], v, t, where, detail, bugs[b][4]), flush=True)
    names = sorted(set(b for b, _ in jobs))
    print("round %s: %d bugs planted, %d caught, %d not: %s" % (
        argv[0], len(names), len(names) - len(set(missed)), len(set(missed)), " ".join(sorted(set(missed))) or "-"))
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
