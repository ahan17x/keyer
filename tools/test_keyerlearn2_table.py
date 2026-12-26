"""Tests of the second learner's table of signs (docs/LEARN2.md) on formats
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
from test_keyerlearn2 import chips_wave, learn_and_check            # noqa: E402

LETTERS = list(range(65, 81))


def signs(seed, marks, longest):
    """A made-up sign for each letter: 1 to `longest` marks, no two alike."""
    rng, out = random.Random(seed), []
    while len(out) < len(LETTERS):
        s = tuple(rng.choice(marks) for _ in range(rng.randint(1, longest)))
        if s not in out:
            out.append(s)
    return dict(zip(LETTERS, out))


def marks_wave(table, inner, between):
    def wave(m):
        row = []
        for x in m:
            for n in table[x]:
                row += [1] * n + [0] * inner
            row += [0] * (between - inner)
        while row[-1] == 0:
            row.pop()
        return [chips_wave(row + [0], 400, t0=300)]
    return wave


@pytest.mark.parametrize("seed, marks, inner, between", [(1, (1, 3), 1, 3), (2, (2, 5), 2, 6)])
def test_signs_of_two_mark_lengths(seed, marks, inner, between):
    table = signs(seed, marks, 4)
    r = learn_and_check(marks_wave(table, inner, between), [LETTERS] * 4, n_random=20, reading=k2.learn_table)
    assert "0" in r["description"]


def test_signs_that_no_rule_ties_to_the_message_are_refused():
    table = signs(3, (1, 3), 4)
    rng = random.Random(4)

    def wave(m):
        return marks_wave(dict((x, table[rng.choice(LETTERS)]) for x in LETTERS), 1, 3)(m)
    with pytest.raises(k2.Decline):
        learn_and_check(wave, [LETTERS] * 4, n_random=20, reading=k2.learn_table)
