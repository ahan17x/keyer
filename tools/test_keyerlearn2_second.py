"""Tests of the second learner's second look at an answer of the first
(docs/LEARN2.md) on formats made up here.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn as k1                                             # noqa: E402
import keyerlearn2 as k2                                            # noqa: E402
from test_keyerlearn2 import BYTE, bits, chips_wave, make_case      # noqa: E402


def wave(start):
    """Two bytes on a line and a parity bit over all bits from one on."""
    def w(m):
        row = bits(m[0]) + bits(m[1])
        return [chips_wave([1, 0] + row + [sum(row[start:]) & 1, 1, 0], 400, t0=300)]
    return w


def learned(start):
    case, _ = make_case(wave(start), [BYTE, BYTE])
    k2._T0[0] = k1._T0[0] = k2.time.time()
    return case, k2.learn_chips(case, lambda s: None)["text"]


def longer(text):
    return text + "        nop\n" * 40


def test_a_longer_answer_that_sends_other_messages_differently_is_replaced():
    case, right = learned(0)
    _, wrong = learned(1)
    assert k2.differ(case, wrong, right) > 0
    assert k2.second_look(case, longer(wrong), lambda s: None)["text"] == right


def test_an_answer_that_sends_the_same_is_kept_however_long():
    case, right = learned(0)
    assert k2.differ(case, longer(right), right) == 0
    assert k2.second_look(case, longer(right), lambda s: None) is None
