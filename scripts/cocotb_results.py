#!/usr/bin/env python3
"""Verdict on a cocotb results file for scripts/check_all.sh.

    python3 scripts/cocotb_results.py RESULTS.xml --skips N [--modules M1,M2,...]

Passes only if every test of the modules ran (a testcase for each top-level
`async def test_*` in test/<module>.py), nothing else ran, no testcase has a
failure or an error, and exactly N were skipped. The modules default to
test/Makefile's COCOTB_TEST_MODULES. On a failure it prints why: the tests
missing or unexpected by name, the failures, the skipped tests.

The expected set comes from the test files themselves, so adding a test
needs no edit here (BUGS 61 and 131: a hard-coded total in check_all.sh
was left behind twice, and the step failed without saying why). The skip
count stays per build: which build skips what is a fact to check.
"""

import argparse
import ast
import os
import re
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST = os.path.join(ROOT, "test")


def makefile_modules():
    text = open(os.path.join(TEST, "Makefile")).read()
    m = re.search(r"^COCOTB_TEST_MODULES\s*[:?]?=\s*(\S+)", text, re.M)
    assert m, "no COCOTB_TEST_MODULES in test/Makefile"
    return m.group(1).split(",")


def tests_in(module):
    tree = ast.parse(open(os.path.join(TEST, module + ".py")).read())
    return {n.name for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name.startswith("test_")}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("results")
    ap.add_argument("--skips", type=int, required=True, help="the number of tests this build skips")
    ap.add_argument("--modules", help="comma-separated test modules (default: test/Makefile's)")
    args = ap.parse_args(argv)
    modules = args.modules.split(",") if args.modules else makefile_modules()
    want = {(m, t) for m in modules for t in tests_in(m)}
    got, failed, skipped = set(), [], []
    for tc in ET.parse(args.results).getroot().iter("testcase"):
        key = (tc.get("classname"), tc.get("name"))
        got.add(key)
        if tc.find("failure") is not None or tc.find("error") is not None:
            failed.append(key)
        if tc.find("skipped") is not None:
            skipped.append(key)
    problems = []
    if want - got:
        problems.append("did not run: " + ", ".join("%s.%s" % k for k in sorted(want - got)))
    if got - want:
        problems.append("ran but not expected: " + ", ".join("%s.%s" % k for k in sorted(got - want)))
    if failed:
        problems.append("failed: " + ", ".join("%s.%s" % k for k in sorted(failed)))
    if len(skipped) != args.skips:
        problems.append("%d skipped, expected %d: %s" % (len(skipped), args.skips,
                                                         ", ".join("%s.%s" % k for k in sorted(skipped)) or "none"))
    print("%s: %d tests of %d modules, %d ran, %d failed, %d skipped (expected %d)"
          % (os.path.basename(args.results), len(want), len(modules), len(got), len(failed), len(skipped), args.skips))
    for p in problems:
        print("  " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
