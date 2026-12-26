"""Tests of the second learner's programs for lines that leave little time
(docs/LEARN2.md, round 5) on formats made up here.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn as k1                                             # noqa: E402
import keyerlearn2 as k2                                            # noqa: E402
from test_keyerlearn2 import BYTE, bits, chips_wave, learn_and_check, make_case, recording  # noqa: E402
from test_keyerlearn2_stuffed import crc                            # noqa: E402


def test_a_remainder_worked_out_before_the_first_bit():
    # 12 cycles a bit: six slots
    def wave(m):
        row = [0, 0, 1, 1] + bits(m[0], msb=True) + [0] * 9 + [1] + [b for x in m[1:] for b in bits(x, msb=True)]
        return [chips_wave([1, 0, 1, 0, 1, 1, 0] + row + crc(row, 16, 0x1021, 0xFFFF) + [1, 0], 12, t0=400)]
    r = learn_and_check(wave, [BYTE] * 6, n_random=20)
    assert [c.poly for c in r["plan"].checks] == [0x1021]


def test_a_first_bit_that_is_always_zero_and_a_line_left_at_the_last_bit():
    # clock, data, latch; data is set up a chip before each clock and stays where the last bit left it
    def frame(m, t, last):
        clk, dat, lat = [], [], []
        for b in [0] + bits(m[0], 7, msb=True) + bits(m[1], msb=True):
            if b != last:
                dat.append((t, b))
                last = b
            clk += [(t + 100, 1), (t + 200, 0)]
            t += 200
        lat += [(t + 100, 1), (t + 200, 0)]
        return [clk, dat, lat], t + 240, last

    def wave(m):
        return frame(m, 100, 0)[0]

    case, draw = make_case(wave, [range(128), BYTE], pads=(21, 22, 23), idle=(0, 0, 0))
    for _ in range(4):
        ms, t, last, w = [draw() for _ in range(3)], 100, 0, [[], [], []]
        for m in ms:
            e, t, last = frame(m, t, last)
            for a, b in zip(w, e):
                a += b
        case["recs"].append(recording(w, ms, (0, 0, 0)))
    k2._T0[0] = k1._T0[0] = k2.time.time()
    r = k2.learn_chips(case, lambda s: None)
    words = k1.assemble(r["text"], case["clk"])
    for x in case["recs"][-4:]:
        assert k2.by_message(case, words, x, k2.run(case, words, x, 400), 3)[0]
