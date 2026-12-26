"""Tests of the second learner's "events" reading (docs/LEARN2.md, round 3)
on formats made up here: codes in which a bit sets how long a pause or a
burst lasts, carriers, and bits that count the messages.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn2 as k2                                            # noqa: E402
from test_keyerlearn2 import BYTE, bits, learn_and_check, make_case, recording  # noqa: E402
import keyerlearn as k1                                             # noqa: E402


def burst(t, n, on, per):
    return [x for i in range(n) for x in ((t + i * per, 1), (t + i * per + on, 0))]


def test_a_bit_sets_the_pause_between_bursts():
    # header burst, then bursts of 12 pulses; the pause is 14 or 40 periods; a parity bit at the end
    per, on = 26, 8

    def wave(m):
        t = 300
        e = burst(t, 90, on, per)
        t += 90 * per + 60 * per
        row = [b for x in m for b in bits(x)]
        for b in row + [sum(row) & 1]:
            e += burst(t, 12, on, per)
            t += (12 + (40 if b else 14)) * per
        return [e + burst(t, 12, on, per)]
    r = learn_and_check(wave, [BYTE] * 2, reading=k2.learn_events)
    assert r["chips"].cars and any(c.w == 1 for c in r["plan"].checks)


def test_a_bit_sets_the_length_of_a_burst_and_a_second_pin_follows_it():
    per, on = 40, 14

    def wave(m):
        t, line, led = 400, [], []
        for n in [48] + [18 if b else 6 for x in m for b in bits(x, msb=True)]:
            line.append((t, 1))
            led += burst(t + 2, n, on, per)
            t += n * per
            line.append((t, 0))
            t += 10 * per
        return [line, led]
    r = learn_and_check(wave, [BYTE] * 3, pads=(20, 21), idle=(0, 0), reading=k2.learn_events)
    assert len(r["chips"].cars) == 1


def test_gaps_in_a_carrier_that_never_stops():
    per, on = 64, 32

    def wave(m):
        t = 200
        e = burst(t, 300, on, per)
        t += 300 * per + 20 * per
        for b in bits(m[0], 5) + [1]:
            n = 50 if b else 18
            e += burst(t, n, on, per)
            t += (n + 12) * per
        return [e + burst(t, (60000 - t) // per, on, per)]

    case, draw = make_case(wave, [range(32)])
    for r in case["recs"]:
        r.end = 60000
    k2._T0[0] = k1._T0[0] = k2.time.time()
    r = k2.learn_events(case, lambda s: None)
    assert r["chips"].tail == 0
    words = k1.assemble(r["text"], case["clk"])
    for v in range(32):
        want = recording(wave([v]), [[v]], (0,))
        want.end = 60000
        ok, worst, why = k1.compare(want, k2.run(case, words, want), 64, 0, 0, True)
        assert ok and worst <= 3, (v, worst, why)


def test_two_bits_that_count_the_messages():
    # pulse distance, no carrier; the first two bits are the number of messages sent before
    def frame(m, count):
        t, e = 0, [(0, 1), (1200, 0)]
        t = 1800
        for b in bits(count & 3, 2) + bits(m[0]):
            e += [(t, 1), (t + 200, 0)]
            t += 800 if b else 400
        return e + [(t, 1), (t + 200, 0)]

    def row(ms):
        t, out = 500, []
        for j, m in enumerate(ms):
            out += [(t + x, v) for x, v in frame(m, j)]
            t = out[-1][0] + 9000
        return [out]

    case, draw = make_case(lambda m: row([m]), [BYTE])
    for k in range(4):
        ms = [draw() for _ in range(5)]
        case["recs"].append(recording(row(ms), ms, (0,)))
    k2._T0[0] = k1._T0[0] = k2.time.time()
    r = k2.learn_events(case, lambda s: None)
    words = k1.assemble(r["text"], case["clk"])
    ms = [draw() for _ in range(7)]
    want = recording(row(ms), ms, (0,))
    ok, worst, why = k1.compare(want, k2.run(case, words, want), 64, 0, 0, True)
    assert ok and worst <= 3, (worst, why)
