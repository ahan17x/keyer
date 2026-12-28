#!/usr/bin/env python3
"""Count cocotb results files (the gate-level suite in shards, D-104 2).

    python3 test/gl_report.py [--expect-modules] [--expect-all] [--expect-timing CORNER]
                              [--markdown] results.xml ...

Prints one line per test (module, test, passed / failed / errored /
skipped, the reason, simulated time) and the totals. With
--expect-modules every module in test/Makefile's COCOTB_TEST_MODULES must
appear in the files; with --expect-all every test test/gl_shards.py finds
must have exactly one result (a shard list that leaves a test out fails),
except the tests gl_shards.NOT_AT_GATE_LEVEL names, which are listed with
their reason and must have none. With --expect-timing CORNER the files
are gl_full's timing results of that corner, timing_<CORNER>_<group>.xml:
every group of gl_shards.TIMING_GROUPS must have its file, and each file
exactly its group's tests, once.

Exits 1 if a test failed or errored (cocotb writes a test that could not
start as <error>), a test skipped that gl_shards.NOT_AT_GATE_LEVEL does
not list, a file has no test or cannot be read, or one of the checks
above finds a test or group missing. Before red team 15 (G5) an <error>
counted as passed, a skip did not fail and the timing groups had no
completeness check.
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


STATES = ("passed", "failed", "errored", "skipped")


def read(path):
    rows = []
    for tc in ET.parse(path).iter("testcase"):
        props = {p.get("name"): p.get("value") for p in tc.iter("property")}
        sk, fl, er = tc.find("skipped"), tc.find("failure"), tc.find("error")
        if fl is not None:
            state, why = "failed", (fl.get("message") or "")[:200]
        elif er is not None:
            state, why = "errored", (er.get("message") or (er.text or "").strip())[:200]
        elif sk is not None:
            state, why = "skipped", sk.get("message") or (sk.text or "").strip()
        else:
            state, why = "passed", ""
        ns = float(props.get("sim_time_duration", 0) or 0)
        rows.append((tc.get("classname"), tc.get("name"), state, why, ns, float(tc.get("time") or 0)))
    return rows


def main(argv):
    argv = list(argv)
    corner = None
    if "--expect-timing" in argv:
        k = argv.index("--expect-timing")
        corner = argv[k + 1]
        del argv[k:k + 2]
    expect = "--expect-modules" in argv
    expect_all = "--expect-all" in argv
    md = "--markdown" in argv
    files = [a for a in argv if not a.startswith("--")]
    sys.path.insert(0, HERE)
    import gl_shards
    rows, bad = [], False
    per_file = {}
    for f in files:
        try:
            r = read(f)
        except (ET.ParseError, OSError) as e:
            print("cannot read %s: %s" % (f, e))
            bad, r = True, []
        else:
            if not r:
                print("no test in %s" % f)
                bad = True
        per_file[f] = r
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
    n = {s: sum(1 for r in rows if r[2] == s) for s in STATES}
    print("\n%d tests: %d passed, %d failed, %d errored, %d skipped"
          % (len(rows), n["passed"], n["failed"], n["errored"], n["skipped"]))
    out = gl_shards.NOT_AT_GATE_LEVEL
    sk = sorted("%s.%s" % (r[0], r[1]) for r in rows if r[2] == "skipped" and "%s.%s" % (r[0], r[1]) not in out)
    if sk:
        print("skipped, and not listed in gl_shards.NOT_AT_GATE_LEVEL: %s" % ", ".join(sk))
        bad = True
    if expect:
        missing = sorted(set(makefile_modules()) - {r[0] for r in rows})
        if missing:
            print("modules of test/Makefile with no result: %s" % ", ".join(missing))
            bad = True
    if expect_all:
        want = gl_shards.tests()
        got = ["%s.%s" % (r[0], r[1]) for r in rows]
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
    if corner is not None:
        bad |= check_timing(corner, per_file, gl_shards)
    return 1 if bad or n["failed"] or n["errored"] else 0


def check_timing(corner, per_file, gl_shards):
    """--expect-timing: every group has its file and each file exactly its
    group's tests, once. Returns True if something is wrong."""
    bad = False
    groups = gl_shards.TIMING_GROUPS
    seen = {}
    for f, r in per_file.items():
        m = re.match(r"timing_(\w+?)_(\w+)\.xml$", os.path.basename(f))
        if not m or m.group(1) != corner or m.group(2) not in groups:
            print("not a timing results file of corner %s and a group of gl_shards.TIMING_GROUPS: %s" % (corner, f))
            bad = True
            continue
        g = m.group(2)
        if g in seen:
            print("group %s has two files: %s, %s" % (g, seen[g], f))
            bad = True
        seen[g] = f
        got = ["%s.%s" % (x[0], x[1]) for x in r]
        want = groups[g]
        for what, ts in (("no result", sorted(set(want) - set(got))),
                         ("not in the group", sorted(set(got) - set(want))),
                         ("more than one result", sorted({t for t in got if got.count(t) > 1}))):
            if ts:
                print("timing %s %s: %s: %s" % (corner, g, what, ", ".join(ts)))
                bad = True
    missing = [g for g in groups if g not in seen]
    if missing:
        print("timing %s: no results file for group %s" % (corner, ", ".join(missing)))
        bad = True
    print("timing %s: %d of %d groups, %d of %d tests with a result"
          % (corner, len(seen), len(groups),
             sum(len(per_file[f]) for f in seen.values()), sum(len(v) for v in groups.values())))
    return bad


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
