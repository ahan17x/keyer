"""Tests of the second learner's "stuffed" reading (docs/LEARN2.md, round 4)
on formats made up here: bits put in after a run, with a check under them.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn2 as k2                                            # noqa: E402
from test_keyerlearn2 import BYTE, bits, chips_wave, learn_and_check, make_case  # noqa: E402


def crc(row, w, poly, reg=0):
    for b in row:
        f = (reg >> (w - 1) & 1) ^ b
        reg = (reg << 1 & (1 << w) - 1) ^ (poly if f else 0)
    return bits(reg, w, msb=True)


def stuffed(row, n, one=None):
    out, run, last = [], 0, None
    for b in row:
        out.append(b)
        run = (run + 1 if b == last else 1) if one is None else (run + 1 if b == one else 0)
        last = b
        if run == n:
            last, run = 1 - b, 1 if one is None else 0
            out.append(last)
    return out


def test_after_five_equal_levels_with_a_remainder_under_them():
    def wave(m):
        row = [0] + bits(m[0], msb=True) + bits(m[1], msb=True) + bits(m[2], msb=True)
        row += crc(row, 15, 0x4599)
        return [chips_wave(stuffed(row, 5) + [1, 0, 1] + [1] * 7 + [0, 1], 60, idle=1)]
    r = learn_and_check(wave, [BYTE] * 3, pads=(4,), idle=(1,), reading=k2.learn_stuffed, n_random=24)
    f = r["plan"].stuff
    assert f.one is None and f.n == 5 and [c.poly for c in r["plan"].checks] == [0x4599]


def test_after_five_ones_between_two_flags():
    flag = [0, 1, 1, 1, 1, 1, 1, 0]

    def wave(m):
        row = bits(0x7F) + bits(m[0]) + bits(m[1])
        return [chips_wave(flag + stuffed(row + crc(row, 8, 0x07), 5, 1) + flag + [1], 80, idle=1)]
    r = learn_and_check(wave, [BYTE] * 2, pads=(4,), idle=(1,), reading=k2.learn_stuffed, n_random=24)
    assert r["plan"].stuff.one == 1 and r["plan"].stuff.n == 5


def test_a_bit_that_turns_the_level_on_two_lines():
    # 0 turns the level, 1 leaves it; after six ones a turn is put in; the second line is the complement
    def wave(m):
        row, out, lvl = [0] * 7 + [1] + bits(m[0]) + bits(m[1]), [], 1
        for b in stuffed(row, 6, 1):
            lvl ^= 1 - b
            out.append(lvl)
        out += [0, 0, 1]
        return [chips_wave(out, 50, idle=1), chips_wave([1 - x for x in out], 50, idle=0)]
    r = learn_and_check(wave, [BYTE] * 2, pads=(4, 21), idle=(1, 0), reading=k2.learn_stuffed, n_random=40, near=4)   # two lines, written one after the other
    assert r["plan"].stuff.diff and r["plan"].stuff.n == 7


def test_a_message_whose_last_bits_leave_the_line_at_rest():
    # nothing follows the last bit, so ones at the end cannot be seen as changes
    def wave(m):
        return [chips_wave(stuffed([0] + bits(m[0]) + bits(m[1]), 5) + [1], 140, idle=1)]
    case, _ = make_case(wave, [BYTE] * 2, pads=(4,), idle=(1,), n_random=30)
    assert any(r.msgs[0][1] >> 6 == 3 for r in case["recs"])
    learn_and_check(wave, [BYTE] * 2, pads=(4,), idle=(1,), reading=k2.learn_stuffed, n_random=30)
