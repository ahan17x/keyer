"""Test of the second learner's choice between programs that all reproduce
the recordings (docs/LEARN2.md, round 13).

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn2 as k2                                            # noqa: E402


@pytest.mark.parametrize("off, taken", [
    ({30: 6, 31: 4, 32: 0, 33: 0}, 32),      # the closest, not the shortest, and the first of two as close
    ({30: 2, 31: 0, 32: 0, 33: 0}, 30),      # near enough: the shortest
    ({30: 6, 31: 6, 32: None, 33: 6}, 30),   # none closer; one that does not reproduce them is passed over
])
def test_the_closest_program_is_taken(monkeypatch, off, taken):
    class Ch(object):
        full, T, E, tol, pre = 1, 100, 1, 0, []

    class P(k2.Plan):
        checks = []

    plans = []
    for n in off:
        p = P()
        p.n = n
        plans.append((p, Ch(), "reading %d" % n))

    def build(case, make, *a, **kw):
        n = make(0, 0)
        if off[n] is None:
            raise k2.Late("does not reproduce them")
        return "text", [0] * n, off[n], []
    monkeypatch.setattr(k2, "program", lambda case, ch, p, how, full, *a, **kw: p.n)
    monkeypatch.setattr(k2, "words_in", lambda n: n)
    monkeypatch.setattr(k2, "build", build)
    monkeypatch.setattr(k2, "describe_chips", lambda case, best: "")
    monkeypatch.setattr(k2, "MORE", 40)
    k2._T0[0] = k2.time.time()
    r = k2.smallest(dict(pads=[21]), plans, [], [], lambda s: None, [])
    assert r["words"] == taken
