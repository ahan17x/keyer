"""tools/bench.py: its byte streams run through the real firmware on the
golden model, with the protocol models listening on the pins (the same
pins the Dock wiring of docs/BENCH.md uses).

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bench  # noqa: E402
import keyersim  # noqa: E402
import protomodels as pm  # noqa: E402
import protomodels_ws2812 as ws  # noqa: E402

WS_PIN, BUZ_PIN = 18, 20


def machine(fw, tid=0, pc=None):
    words, syms = bench._program(fw)
    m = keyersim.Machine()
    m.load(words + [0] * (256 - len(words)))
    if pc:
        m.host_set_pc(tid, syms[pc])
    m.host_run(tid, True)
    return m


def outbox(m, tid):
    out = []
    while True:
        b = m.host_outbox_pop(tid)
        if b is None:
            return out
        out.append(b)


def test_font_and_frame():
    assert bench.glyph_columns("I") == [0, 0x41, 0x7F, 0x41, 0]
    assert bench.glyph_columns("a") == bench.glyph_columns("A")
    assert bench.glyph_columns("~") == bench.glyph_columns("?")
    f = bench.oled_frame("HI\nX", 32)
    assert len(f) == 512
    assert f[0:6] == bench.glyph_columns("H") + [0]
    assert f[128:133] == bench.glyph_columns("X")
    assert bench.oled_frame("A" * 22, 32)[128:133] == bench.glyph_columns("A")   # wrapped
    with pytest.raises(ValueError):
        bench.i2c_write(0x3C, [0] * 255)


def test_oled_stream_on_the_i2c_firmware():
    """fw/i2c_master.s sends the bytecode as SSD1306 writes: every byte
    reaches a device ACKing at 0x3C, one status byte (0) per write."""
    stream, n = bench.oled_stream("KEYER", height=32)
    m = machine("i2c_master.s")
    slave = pm.I2cSlaveModel(scl=2, sda=3, address=bench.OLED_ADDR)
    dec = pm.I2cDecoder(scl=2, sda=3)
    feed = pm.HostFeeder(0, stream)

    def oc(mm):
        feed.on_cycle(mm)
        slave.on_cycle(mm)
        dec.on_cycle(mm)
    for _ in range(80):
        m.run(50_000, oc)
        if not feed.pending and len(dec.transfers) == n and dec.transfers[-1][5] == "stop":
            break
    assert outbox(m, 0) == [0] * n
    assert not dec.errors and not slave.errors
    got = [[b for b, ack in t[4]] for t in dec.transfers]
    assert all(t[1] == bench.OLED_ADDR and t[2] == 0 and t[3] == 0 for t in dec.transfers)
    assert got[0] == [bench.CTRL_CMD] + bench.oled_init_cmds(32)
    assert got[1] == [bench.CTRL_CMD, 0x21, 0, 127, 0x22, 0, 3]
    frame = bench.oled_frame("KEYER", 32)
    assert got[2:] == [[bench.CTRL_DATA] + frame[p * 128:(p + 1) * 128] for p in range(4)]


def test_leds_stream_on_the_melody_firmware():
    m = machine("melody.s")
    chain = ws.Ws2812Chain(pin=WS_PIN, **ws.cycles_from_ns(1e9 / bench.CLOCK_HZ))
    feed = pm.HostFeeder(0, bench.leds_stream(5, (1, 2, 3)))

    def oc(mm):
        feed.on_cycle(mm)
        chain.on_cycle(mm)
    m.run(30_000, oc)
    assert chain.errors == []
    assert chain.pixels == [[(1, 2, 3)] * 5 + [(0, 0, 0)] * 3]
    assert outbox(m, 0) == [0]
    with pytest.raises(ValueError):
        bench.leds_stream(9)


@pytest.mark.parametrize("hz,seconds", [(440.0, 0.02), (262.0, 0.02)])
def test_tone_stream_on_the_melody_firmware(hz, seconds):
    """Thread 1 toggles the buzzer pin with the computed half-period: every
    half-period is exactly k * p cycles, the count is the one asked for, and
    the frequency is what tone_stream reports, within a cent of the one asked."""
    stream, f = bench.tone_stream(hz, seconds)
    segs, _ = bench.tone_segments(hz, seconds)
    half = segs[0][3] * (segs[0][1] | segs[0][2] << 8)
    m = machine("melody.s", 1, "t1_init")
    feed = pm.HostFeeder(1, stream)
    edges, prev = [], [0]

    def oc(mm):
        feed.on_cycle(mm)
        lvl = (mm.pad() >> BUZ_PIN) & 1
        if lvl != prev[0]:
            edges.append(mm.cycle)
            prev[0] = lvl
    m.run(int(seconds * bench.CLOCK_HZ) + 4 * half, oc)
    assert len(edges) == 2 * round(hz * seconds)
    assert {b - a for a, b in zip(edges, edges[1:])} == {half}
    assert abs(f - bench.CLOCK_HZ / (2 * half)) < 1e-9
    assert abs(1200 * __import__("math").log2(f / hz)) < 1.0
    assert outbox(m, 1) == [0]
    assert prev[0] == 0                      # ends low


class _Recorder:
    """A host that records the calls run_on_chip makes."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        async def call(*args, **kw):
            self.calls.append((name,) + args)
            return [0]
        return call


@pytest.mark.parametrize("n", [7, 16, 40])
def test_run_on_chip_fills_the_inbox_before_the_start(n):
    """BUGS 83: the thread starts only once the inbox holds the start of the
    stream (all of it, if it fits), so over the serial link the first tone
    segment is not late."""
    import keyerhost as kh
    h = _Recorder()
    stream = list(range(n))
    kh.run_sync(bench.run_on_chip(h, "melody.s", 1, stream, 1, pc="t1_init"))
    names = [c[0] for c in h.calls]
    pushes = [c for c in h.calls if c[0] == "push"]
    assert names.index("push") < names.index("run")
    assert pushes[0][2] == stream[:min(n, kh.FIFO_DEPTH)]
    assert sum((c[2] for c in pushes), []) == stream

