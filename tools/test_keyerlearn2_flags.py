"""Tests of the second learner's pulses that are there or not
(docs/LEARN2.md) on formats made up here.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn as k1                                             # noqa: E402
import keyerlearn2 as k2                                            # noqa: E402
from test_keyerlearn2 import BYTE, bits, chips_wave, learn_and_check, make_case, recording  # noqa: E402


def rows(m, ends_early):
    """Clock, data and a select line around them, then a pulse on the fourth
    line if bit 6 of the first byte is set."""
    data = bits(m[0], 5, msb=True) + bits(m[1], msb=True)
    clk = [x for _ in data for x in (0, 1)] + [0, 0]
    dat = [x for b in data for x in (b, b)] + [0, 0]
    pulse = m[0] >> 6 & 1
    n = 0 if ends_early and not pulse else 2
    return [clk + [0] * n, dat + [0] * n, [1] * (len(clk) - 1) + [0] * (n + 1), [0] * len(clk) + [pulse, 0][:n]]


def test_a_pulse_one_bit_decides():
    def wave(m):
        return [chips_wave(r, 240, t0=300 + 2 * c) for c, r in enumerate(rows(m, False))]      # one pin after the other
    r = learn_and_check(wave, [range(128), BYTE], pads=(20, 21, 22, 23), idle=(0, 0, 0, 0), n_random=20)
    assert any(x[0] == "flag" for x in r["plan"].parts)


def test_the_next_message_comes_sooner_without_the_pulse():
    def wave(m):
        return [chips_wave(r, 240, t0=300 + 2 * c) for c, r in enumerate(rows(m, True))]
    case, draw = make_case(wave, [range(128), BYTE], pads=(20, 21, 22, 23), idle=(0, 0, 0, 0), n_random=20)
    for _ in range(6):
        ms, t, w = [draw() for _ in range(3)], 300, [[], [], [], []]
        for m in ms:
            r = rows(m, True)
            for c, row in enumerate(r):
                w[c] += chips_wave(row, 240, t0=t + 2 * c)
            t += (len(r[0]) + 6) * 240
        case["recs"].append(recording(w, ms, (0, 0, 0, 0)))
    k2._T0[0] = k1._T0[0] = k2.time.time()
    r = k2.learn_chips(case, lambda s: None)
    assert r["plan"].skips is not None
