"""Tests of the second learner's characters with a pause that depends on
them (docs/LEARN2.md) on formats made up here.

SPDX-License-Identifier: Apache-2.0
"""
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn2 as k2                                            # noqa: E402
from test_keyerlearn2 import BYTE, bits, chips_wave, learn_and_check  # noqa: E402


def chars(T, idle, msb, parity, pause):
    def wave(m):
        out, t = [(4, 1)] if idle else [], 100          # the line goes to rest once, at the start
        for v in m:
            t += pause(v)
            row = [0] + bits(v, msb=msb) + ([bin(v).count("1") + parity & 1] if parity is not None else []) + [1]
            out += chips_wave([b if idle else 1 - b for b in row], T, t0=t, idle=idle)
            t += T * (len(row) - 1)
        return [out]
    return wave


@pytest.mark.parametrize("T, idle, msb, parity, d", [(104, 1, False, None, 2), (200, 1, False, 1, 6), (208, 0, True, 0, 4), (160, 0, False, None, -4)])
def test_a_pause_longer_for_every_one(T, idle, msb, parity, d):
    r = learn_and_check(chars(T, idle, msb, parity, lambda v: 2 * T + 60 + d * bin(v).count("1")), [BYTE] * 4, reading=k2.learn_paced)
    assert "%d cycles %s" % (abs(d), "longer" if d > 0 else "shorter") in r["description"]


def test_a_pause_with_no_rule_is_refused():
    rng = random.Random(5)
    with pytest.raises(k2.Decline):
        learn_and_check(chars(104, 1, False, None, lambda v: 260 + 2 * rng.randint(0, 9)), [BYTE] * 4, reading=k2.learn_paced)
