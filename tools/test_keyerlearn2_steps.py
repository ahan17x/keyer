"""Tests of the second learner's bytes that are a number of steps
(docs/LEARN2.md) on formats made up here.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn2 as k2                                            # noqa: E402
from test_keyerlearn2 import learn_and_check                        # noqa: E402


def turning(count, T, first):
    """Two lines that change in turn; `first` leads when the count is
    positive."""
    ring = [(0, 0), (1, 0), (1, 1), (0, 1)]

    def wave(m):
        out, pos, t = [[], []], 0, 300
        for c in [count(v) for v in m]:
            for _ in range(abs(c)):
                was, pos = ring[pos], (pos + (1 if c > 0 else -1)) % 4
                for ch in (0, 1):
                    if ring[pos][ch] != was[ch]:
                        out[ch ^ first].append((t, ring[pos][ch]))
                t += T
        return out
    return wave


@pytest.mark.parametrize("count, first", [(lambda v: v - 256 if v > 127 else v, 1), (lambda v: 128 - v if v > 127 else v, 0)])
def test_two_lines_that_change_in_turn(count, first):
    vals = [1, 2, 3, 7, 12, 129, 130, 135, 250, 255]
    vals = [v for v in vals if abs(count(v)) < 30]
    learn_and_check(turning(count, 500, first), [vals] * 4, pads=(21, 22), idle=(0, 0), reading=k2.learn_steps)


def pulses(m):
    out, t = [], 300
    for n in m:
        for _ in range(n):
            out += [(t, 1), (t + 400, 0)]
            t += 1200
        t += 2400
    return [out]


def test_pulses_counted_out_with_a_pause_after_each_number():
    learn_and_check(pulses, [range(1, 11)] * 3, reading=k2.learn_steps)


def test_a_wrong_number_of_pulses_is_refused():
    with pytest.raises(k2.Decline):
        learn_and_check(lambda m: pulses([m[0], m[1] % 9 + 1, m[2]]), [range(1, 11)] * 3, reading=k2.learn_steps)
