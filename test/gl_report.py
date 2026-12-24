#!/usr/bin/env python3
"""Count cocotb results files (the gate-level suite in shards, D-104 2).

    python3 test/gl_report.py [--expect-modules] [--expect-all] [--markdown] results.xml ...

Prints one line per test (module, test, passed / failed / skipped, the skip
reason, simulated cycles at the clock the file says) and the totals. With
--expect-modules every module in test/Makefile's COCOTB_TEST_MODULES must
appear in the files; with --expect-all every test test/gl_shards.py finds
must have exactly one result (a shard list that leaves a test out fails),
except the tests gl_shards.NOT_AT_GATE_LEVEL names, which are listed with
their reason and must have none.
Exits 1 if a test failed, a file has no test, or one of those is missing.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))


def makefile_modules():
    text = open(os.path.join(HERE, "Makefile")).read()
    m = re.search(r"^COCOTB_TEST_MODULES\s*=\s*(\S+)", text, re.M)
    return m.group(1).split(",")


def read(path):
    rows = []
    for tc in ET.parse(path).iter("testcase"):
        props = {p.get("name"): p.get("value") for p in tc.iter("property")}
        sk, fl = tc.find("skipped"), tc.find("failure")
        if fl is not None:
            state, why = "failed", (fl.get("message") or "")[:200]
        elif sk is not None:
            state, why = "skipped", sk.get("message") or (sk.text or "").strip()
        else:
            state, why = "passed", ""
        ns = float(props.get("sim_time_duration", 0) or 0)
        rows.append((tc.get("classname"), tc.get("name"), state, why, ns, float(tc.get("time") or 0)))
    return rows


def main(argv):
    expect = "--expect-modules" in argv
    expect_all = "--expect-all" in argv
    md = "--markdown" in argv
    files = [a for a in argv if not a.startswith("--")]
    rows, bad = [], False
    for f in files:
        r = read(f)
        if not r:
            print("no test in %s" % f)
            bad = True
        rows += r
    rows.sort()
    if md:
        print("| Module | Test | Result | Reason | Sim time (us) | Wall (s) |")
        print("|---|---|---|---|---|---|")
    for mod, name, state, why, ns, wall in rows:
        if md:
            print("| %s | %s | %s | %s | %.0f | %.0f |" % (mod, name, state, why.replace("|", "/"), ns / 1000, wall))
        else:
            print("%-8s %-18s %-62s %10.0f us %7.0f s  %s" % (state, mod, name, ns / 1000, wall, why))
    n = {s: sum(1 for r in rows if r[2] == s) for s in ("passed", "failed", "skipped")}
    print("\n%d tests: %d passed, %d failed, %d skipped" % (len(rows), n["passed"], n["failed"], n["skipped"]))
    if expect:
        missing = sorted(set(makefile_modules()) - {r[0] for r in rows})
        if missing:
            print("modules of test/Makefile with no result: %s" % ", ".join(missing))
            bad = True
    if expect_all:
        sys.path.insert(0, HERE)
        import gl_shards
        want = gl_shards.tests()
        got = ["%s.%s" % (r[0], r[1]) for r in rows]
        out = gl_shards.NOT_AT_GATE_LEVEL
        for t in sorted(out):
            print("not run  %-81s %s" % (t, out[t]))
        ran = sorted(set(got) & set(out))
        if ran:
            print("listed as not run at gate level but has a result: %s" % ", ".join(ran))
            bad = True
        unknown = sorted(set(out) - set(want))
        if unknown:
            print("listed as not run at gate level but not in the suite: %s" % ", ".join(unknown))
            bad = True
        want = [t for t in want if t not in out]
        missing = sorted(set(want) - set(got))
        extra = sorted(set(got) - set(want))
        twice = sorted({t for t in got if got.count(t) > 1})
        print("suite: %d tests (test/gl_shards.py), %d run at gate level; results: %d"
              % (len(want) + len(out), len(want), len(got)))
        for what, ts in (("no result", missing), ("not in the suite", extra), ("more than one result", twice)):
            if ts:
                print("%s: %s" % (what, ", ".join(ts)))
                bad = True
    return 1 if bad or n["failed"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
