"""pytest: the static timing check (`keyerasm.py --check-timing`,
tools/keytiming.py) against the golden model, through
tools/qa/timing_fuzz.py.

- a fixed-seed batch of random programs: no program the checker passes
  misses a deadline on the model (no BUG);
- the checker's abstract interpreter agrees with the model on single
  instructions wherever it keeps a value as a known constant;
- every saved reproducer bug_<seed>.s in this directory: the test fails
  while the checker still passes a program that misses a deadline.

Run: python3 -m pytest test/qa/timing -q   (about 20 s)
"""

import glob
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "tools", "qa"))
import timing_fuzz as tf  # noqa: E402


def test_fixed_seed_batch_has_no_bug():
    cls, bugs = tf.batch(1, 150, out=open(os.devnull, "w"))
    passed = cls["agree-pass"] + cls["BUG"] + cls["pass-doc-late"]
    assert passed >= 40, cls            # the generator must produce programs the checker passes
    assert not bugs, bugs


def test_constant_folding_matches_the_model():
    assert tf.fold(7, 20000) == []


# Open bugs (docs/QA.md, Hardware bugs, Open). While open the test is a
# strict expected failure, so test/qa/run_all.sh stays green and flags the
# fix (XPASS fails under strict): then remove the name here. T1
# (bug_5029.s) and T2 (bug_6019.s) were fixed by BUGS 162 and 163 (D-103)
# and pass at rtl-freeze.
OPEN = {}


def _param(p):
    b = os.path.basename(p)
    marks = [pytest.mark.xfail(strict=True, reason="open: " + OPEN[b])] if b in OPEN else []
    return pytest.param(p, id=b, marks=marks)


@pytest.mark.parametrize("path", [_param(p) for p in sorted(glob.glob(os.path.join(HERE, "bug_*.s")))])
def test_saved_bug_is_fixed(path):
    src, run = tf.load_run(path)
    res = tf.evaluate(src, run)
    late = [ev for k, ev, _ in res["notes"] if k in tf.BUG_KINDS]
    # Fails while the bug exists: the checker passes the program (exit 0)
    # and the model misses a deadline in it.
    assert res["cls"] != "BUG", "checker passes, model misses: %s\n%s" % (late[:1], res["text"])
