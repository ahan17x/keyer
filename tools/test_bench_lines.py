"""tools/bench_lines.py and fw/lines.s: the line check, on the golden model
(the pads carry the tick count's bits) and on made-up recordings (a right
bench passes; a swapped, a loose and a driven input wire each fail).

SPDX-License-Identifier: Apache-2.0
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bench_lines as bl  # noqa: E402

TICK = 64                     # cycles a tick on the model: CLK_HZ = 40000 * 64


def test_the_pads_carry_the_tick_count():
    import bench
    import keyerhost as kh
    from keyersim_n import KeyerN, ModelTransport
    k = KeyerN(3)
    t = ModelTransport(k)
    host = kh.KeyerHost(t, poll_limit=200000)
    words, syms = bench._program("lines.s", 40000 * TICK)
    kh.run_sync(bl.start(host, words, syms))
    seen = {}
    prev = None
    for _ in range(300 * TICK):
        k.step()
        v = (k.uio_level(), (k.pad_uo >> 2) & 0x3F)
        if v != prev:
            seen[v] = seen.get(v, 0) + 1
            prev = v
    counts = sorted(u | o << 8 for u, o in seen)
    run = [c for c in counts if c]
    assert run == list(range(run[0], run[0] + len(run))), "every count in order, none skipped"
    assert max(run) >= 0x100, "uo2 (bit 8) changed too"
    assert len(run) > 250


def edges(bit, t_end, tick_ns=bl.TICK_NS, start=0):
    h = bl.half_ns(bit, tick_ns)
    e, v, t = [(0, 0)], 0, start + h
    while t < t_end:
        v ^= 1
        e.append((t, v))
        t += h
    return e


def bench(swap=None, loose=None, driven=None, t_end=3_000_000_000):
    sigs = {}
    for dio, (_, _, bit) in bl.EXPECT.items():
        sigs["DIO %d" % dio] = [(0, 0)] if bit is None else edges(bit, t_end)
    if swap:
        a, b = swap
        sigs["DIO %d" % a], sigs["DIO %d" % b] = sigs["DIO %d" % b], sigs["DIO %d" % a]
    if loose is not None:
        sigs["DIO %d" % loose] = [(0, 0)]
    if driven is not None:
        sigs["DIO %d" % driven] = edges(4, t_end)
    return bl.judge(t_end, sigs)


def test_a_right_bench_passes():
    rows, ok = bench()
    assert ok and len(rows) == 16


def test_swapped_wires_name_the_other_pin():
    rows, ok = bench(swap=(7, 8))
    assert not ok
    r7 = [r for r in rows if r[0] == 7][0]
    assert not r7[3] and "uo7, not uo6" in r7[4]


def test_a_loose_wire_fails():
    rows, ok = bench(loose=9)
    assert not ok and "loose" in [r for r in rows if r[0] == 9][0][4]


def test_a_driven_input_fails():
    rows, ok = bench(driven=14)
    assert not ok and "drives an input" in [r for r in rows if r[0] == 14][0][4]


def test_a_wire_that_drops_out_fails():
    """QA F14: a line that toggles at its own rate for part of the
    recording and then sits still (or starts late, or misses a stretch in
    the middle) is a loose wire, not a pass."""
    t_end = 3_000_000_000
    dio, (_, _, bit) = next((d, v) for d, v in bl.EXPECT.items() if v[2] is not None)
    h = bl.half_ns(bit)
    for name, keep in (("stops a third of the way", lambda t: t < t_end / 3),
                       ("starts a third of the way in", lambda t: t > t_end / 3),
                       ("a stretch missing in the middle", lambda t: not t_end / 3 < t < t_end / 3 + 6 * h)):
        sigs = {}
        for d, (_, _, b) in bl.EXPECT.items():
            sigs["DIO %d" % d] = [(0, 0)] if b is None else edges(b, t_end)
        full = sigs["DIO %d" % dio]
        cut, v = [full[0]], full[0][1]
        for t, _ in full[1:]:
            if keep(t):
                v ^= 1
                cut.append((t, v))
        sigs["DIO %d" % dio] = cut
        rows, ok = bl.judge(t_end, sigs)
        r = [x for x in rows if x[0] == dio][0]
        assert not ok and not r[3] and "drops out" in r[4], (name, r)
        assert all(x[3] for x in rows if x[0] != dio), name


def test_one_sample_of_jitter_is_not_a_drop_out():
    t_end = 3_000_000_000
    sigs = {}
    for d, (_, _, b) in bl.EXPECT.items():
        e = [(0, 0)] if b is None else edges(b, t_end)
        sigs["DIO %d" % d] = [e[0]] + [(t + (1000 if i % 3 == 0 else 0), v) for i, (t, v) in enumerate(e[1:])]
    rows, ok = bl.judge(t_end, sigs)
    assert ok, [r for r in rows if not r[3]]
