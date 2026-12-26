"""Tests of the second learner's arithmetic sums (docs/LEARN2.md) on formats
made up here.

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


def framed(values):
    """Characters with a start bit, odd parity and a stop bit."""
    out = []
    for v in values:
        b = bits(v)
        out += [0] + b + [1 ^ sum(b) & 1, 1]
    return out


@pytest.mark.parametrize("last", [
    lambda m: [sum(m) + 0x5A & 255],                                # a sum with a constant
    lambda m: [-sum(m[1:]) & 255],                                  # what brings the total to 0
    lambda m: [sum(m) + 7 >> 8 & 255, sum(m) + 7 & 255],            # sixteen bits, high byte first
])
def test_a_sum_in_framed_characters(last):
    def wave(m):
        return [chips_wave([1] + framed([0xA5] + m + last(m)) + [1], 200, t0=300, idle=0)]
    r = learn_and_check(wave, [BYTE] * 5, n_random=20)
    assert len(r["plan"].sums) == 1 and "the sum of message bytes" in r["description"]


def test_a_sum_high_bit_first_in_a_code_of_two_chips():
    def wave(m):
        row = [b for v in m + [sum(m) & 255] for b in bits(v, msb=True)]
        return [chips_wave([1, 1, 1, 0, 0] + [x for b in row for x in (b, 1 - b)] + [0], 300, t0=300)]
    learn_and_check(wave, [BYTE] * 4, n_random=20)


def test_bits_that_are_no_sum_are_refused():
    rng = random.Random(2)
    table = [rng.randrange(256) for _ in range(256)]

    def wave(m):
        return [chips_wave([1, 0] + [b for v in m + [table[m[0]]] for b in bits(v)] + [1, 0], 300, t0=300)]
    with pytest.raises(k2.Decline):
        learn_and_check(wave, [BYTE] * 3, n_random=20)
