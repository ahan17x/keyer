"""Tests of the second learner (tools/keyerlearn2.py, docs/LEARN2.md) on
made-up wave formats: each is a Python function from a message to pin
changes, so nothing here is a practice protocol. The learner sees
recordings of it; its program must then send messages it has not seen,
to the cycle, on the chip's single-tile simulator.

SPDX-License-Identifier: Apache-2.0
"""
import hashlib
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn as k1     # noqa: E402
import keyerlearn2 as k2    # noqa: E402

FROZEN = "5eef85449c4dedab53a0bdc6a24f30db921948a85ff24736b3cde884c47d7a29"


def test_the_frozen_learner_is_untouched():
    with open(os.path.join(HERE, "keyerlearn.py"), "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == FROZEN


def chips_wave(chips, T, t0=200, idle=0):
    """[(t, level)] of a list of chips, from the idle level."""
    out, lvl = [], idle
    for i, c in enumerate(chips):
        if c != lvl:
            out.append((t0 + i * T, c))
            lvl = c
    return out


def recording(wave, msgs, idle):
    r = k1.Rec()
    r.msgs, r.complete, r.init = [list(m) for m in msgs], True, list(idle)
    r.edges = wave
    r.end = max(e[-1][0] for e in wave if e)
    return r


def make_case(wave_of, values, pads=(21,), idle=(0,), n_random=16, seed=1, period=None):
    """Recordings as the rig makes them: a message, its one-bit changes,
    random ones and (with a period) runs of three messages."""
    rng = random.Random(seed)

    def draw():
        return [rng.choice(v) for v in values]
    base = draw()
    msgs = [base]
    for i in range(len(base)):
        for b in range(8):
            m = list(base)
            m[i] ^= 1 << b
            if m[i] in values[i]:
                msgs.append(m)
    msgs += [draw() for _ in range(n_random)]
    recs = [recording(wave_of(m), [m], idle) for m in msgs]
    if period:
        for _ in range(4):
            ms = [draw() for _ in range(3)]
            w = [[] for _ in pads]
            for k, m in enumerate(ms):
                for ch, e in enumerate(wave_of(m)):
                    w[ch] += [(t + k * period, v) for t, v in e]
            recs.append(recording(w, ms, idle))
    return dict(clk=1000000, pads=list(pads), nbytes=len(values), recs=recs, origin=None, cap=511 * 8), draw


def learn_and_check(wave_of, values, trials=5, reading=k2.learn_chips, near=3, **kw):
    case, draw = make_case(wave_of, values, **kw)
    k2._T0[0] = k1._T0[0] = k2.time.time()
    log = []
    r = reading(case, log.append)
    words = k1.assemble(r["text"], case["clk"])
    assert len(words) <= 256
    for _ in range(trials):
        m = draw()
        want = recording(wave_of(m), [m], case["recs"][0].init)
        ok, worst, why = k1.compare(want, k2.run(case, words, want), 64, 0, 0, True)
        assert ok and worst <= near, (m, worst, why, r["text"])
    return r


BYTE = range(256)


def bits(v, n=8, msb=False):
    out = [(v >> i) & 1 for i in range(n)]
    return out[::-1] if msb else out


def test_values_packed_across_framed_bytes():
    # five 11-bit values, low bit first, packed into bytes with start, odd parity and two stop bits
    def wave(m):
        payload = bits(0x5A)
        for k in range(5):
            payload += bits(m[2 * k] | m[2 * k + 1] << 8, 11)
        payload += [0] * (-len(payload) % 8)
        chips = [1, 1]
        for i in range(0, len(payload), 8):
            b = payload[i:i + 8]
            chips += [0] + b + [1 ^ sum(b) & 1, 1, 1]
        return [[(37, 1)] + chips_wave(chips, 80, idle=1)]        # the line is raised once, off the grid
    r = learn_and_check(wave, [BYTE, range(8)] * 5, near=5)       # the first change comes a little early
    assert r["plan"].frame[1] == 8 and ("p", 1) in r["plan"].frame[2]     # where a frame begins is a matter of reading


def test_two_bit_symbols_sent_three_times():
    code = {0: [1, 0, 0, 0, 1, 0, 0, 0], 1: [1, 1, 1, 0, 1, 1, 1, 0], 2: [1, 0, 0, 0, 1, 1, 1, 0]}

    def wave(m):
        frame = []
        for v in m:
            for s in (6, 4, 2, 0):
                frame += code[v >> s & 3]
        return [chips_wave((frame + [1] + [0] * 31) * 3, 60)]
    sym = [v for v in BYTE if all(v >> s & 3 != 3 for s in (0, 2, 4, 6))]
    learn_and_check(wave, [sym] * 2)


def test_parities_over_stretches():
    # pulse width code, high bit first, each byte followed by its even parity, all by an odd one
    def wave(m):
        payload = []
        for v in m:
            b = bits(v, msb=True)
            payload += b + [sum(b) & 1]
        chips = [1, 1, 1, 1, 0]
        for b in payload:
            chips += [1, b, 0]
        return [chips_wave(chips, 40)]
    r = learn_and_check(wave, [BYTE] * 4)
    assert len(r["plan"].checks) == 4 and all(c.w == 1 for c in r["plan"].checks)


@pytest.mark.parametrize("w,poly,init,msb", [(16, 0x1021, 0xFFFF, True), (16, 0x8005, 0, False), (8, 0x07, 0x5A, True),
                                             (12, 0x80F, 0, False), (5, 0x05, 0x1F, False)])
def test_a_remainder_at_the_end(w, poly, init, msb):
    def wave(m):
        payload = bits(0xA7, msb=msb)
        for v in m:
            payload += bits(v, msb=msb)
        reg = init
        for b in payload:
            f = reg >> (w - 1) & 1 ^ b
            reg = (reg << 1 & (1 << w) - 1) ^ (poly if f else 0)
        payload += bits(reg ^ 1, w, msb=True)
        chips = [1, 0]
        for b in payload:
            chips += [b, 1 - b]
        return [chips_wave(chips, 50)]
    r = learn_and_check(wave, [BYTE] * 6)
    assert [c.poly for c in r["plan"].checks] == [poly]


def test_messages_one_after_the_other():
    def wave(m):
        chips = [1, 0]
        for v in m:
            for b in bits(v, msb=True):
                chips += [1, b, b, 0]
        return [chips_wave(chips + [1, 0], 44)]
    r = learn_and_check(wave, [BYTE] * 2, period=5000)
    words = k1.assemble(r["text"], 1000000)
    ms = [[1, 2], [250, 3], [77, 0]]
    w = [(t + k * 5000, v) for k, m in enumerate(ms) for t, v in wave(m)[0]]
    want = recording([w], ms, (0,))
    case = dict(pads=[21])
    ok, worst, why = k1.compare(want, k2.run(case, words, want), 64, 0, 0, True)
    assert ok and worst <= 3, (worst, why)


def test_wrong_labels_are_declined():
    def wave(m):
        chips = [1, 0]
        for v in m:
            for b in bits(v):
                chips += [1, b, 0]
        return [chips_wave(chips, 40)]
    case, _ = make_case(wave, [BYTE] * 3)
    labels = [r.msgs for r in case["recs"]]
    for r, x in zip(case["recs"], labels[1:] + labels[:1]):
        r.msgs = x
    k2._T0[0] = k2.time.time()
    with pytest.raises(k1.Decline):
        k2.learn_chips(case, lambda s: None)


def remainder(payload, w, poly, init):
    reg = init
    for b in payload:
        f = reg >> (w - 1) & 1 ^ b
        reg = (reg << 1 & (1 << w) - 1) ^ (poly if f else 0)
    return bits(reg, w, msb=True)


def steps_wave(steps, t0=200, idle=0):
    """[(t, level)] of a list of (level, cycles)."""
    out, lvl, t = [], idle, t0
    for v, d in steps:
        if v != lvl:
            out.append((t, v))
            lvl = v
        t += d
    return out


def test_steps_of_unequal_length_and_two_remainders():
    # each byte behind a long mark and a short space; an 8-bit check after two bytes, a 32-bit one
    # at the end with its bytes the other way round
    def wave(m):
        p = bits(m[0]) + bits(0x3C)
        p += remainder(p, 8, 0x07, 0)
        for v in m[1:]:
            p += bits(v)
        c = remainder(p, 32, 0x04C11DB7, 0xFFFFFFFF)
        p += c[24:] + c[16:24] + c[8:16] + c[:8]
        steps = [(1, 530), (0, 200)]
        for i in range(0, len(p), 8):
            steps += [(1, 530), (0, 200)] + [(b, 200) for b in p[i:i + 8]]
        return [steps_wave(steps + [(1, 200), (0, 200)])]
    r = learn_and_check(wave, [BYTE] * 5)
    assert sorted((c.w, c.poly, c.order) for c in r["plan"].checks) == [(8, 0x07, 0), (32, 0x04C11DB7, 1)]


@pytest.mark.parametrize("w,poly,order,msb", [(32, 0x04C11DB7, 0, False), (24, 0x5D6DCB, 0, True), (16, 0x1021, 1, True),
                                              (16, 0x8005, 3, True), (8, 0x31, 2, False), (32, 0x1EDC6F41, 2, True)])
def test_a_remainder_sent_in_another_order(w, poly, order, msb):
    def wave(m):
        p = []
        for v in m:
            p += bits(v, msb=msb)
        c = remainder(p, w, poly, 5)
        out = [0] * w
        for i, k in enumerate(k2.natural(w, order)):
            out[k] = c[i]
        chips = [1, 0]
        for b in p + out:
            chips += [b, 1 - b]
        return [chips_wave(chips, 70)]
    r = learn_and_check(wave, [BYTE] * 5, trials=3)
    assert [(c.poly, c.order) for c in r["plan"].checks] == [(poly, order)]
