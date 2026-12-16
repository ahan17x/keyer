"""tools/song.py and fw/song.s: plans run on the golden model with every pin
edge compared with the plan to the cycle; the capture path (decode,
compare, .mid) on the model's edges as the AD3 would sample them; the
host feed's worst-case bound against simulations of the loop; play()
itself against the model with a bridge-like delay per batch.

The sequences are made up (no song, D-058): a chord, Note-Offs between
Note-Ons, running status, a program change, a pitch bend, a Note-On of
velocity 0, a gap.

SPDX-License-Identifier: Apache-2.0
"""
import math
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ad3_capture as ad3  # noqa: E402
import bench  # noqa: E402
import keyerhost as kh  # noqa: E402
import keyersim  # noqa: E402
import melody  # noqa: E402
import protomodels as pm  # noqa: E402
import protomodels_ws2812 as ws  # noqa: E402
import song  # noqa: E402

WS_PIN, MIDI_PIN, BUZ_PIN = 18, 19, 20
CLK_NS = 1e9 / song.CLOCK_HZ
LEAD = 0.004

# (seconds, file tick, bytes): made up
MSGS = [(0.000, 0, [0xC0, 5]),
        (0.000, 0, [0x90, 60, 100]), (0.000, 0, [0x90, 64, 80]), (0.000, 0, [0x90, 67, 70]),
        (0.012, 12, [0x80, 60, 0]), (0.012, 12, [0x80, 64, 0]),
        (0.020, 19, [0x90, 72, 90]),
        (0.030, 29, [0x90, 79, 0]),
        (0.031, 30, [0xE0, 0, 0x40]),
        (0.040, 38, [0x80, 67, 0]), (0.045, 43, [0x80, 72, 0]),
        (0.090, 86, [0x90, 62, 96]), (0.090, 86, [0x90, 69, 96]),
        (0.120, 115, [0x80, 62, 0]), (0.120, 115, [0x80, 69, 0])]


def buzzer_part(msgs=MSGS):
    return song.top_line(song.notes_of(msgs), min_s=0.005)


def small_plan(monkeypatch, **kw):
    """The made-up song, with long waits and long rests made short so the
    filler events and the split rests run in a short simulation."""
    monkeypatch.setattr(song, "MAX_WAIT", 40)          # 1.28 ms: the 45 ms gap needs fillers
    monkeypatch.setattr(song, "LONG_REST", 100_000)    # 2 ms: the 45 ms rest is split
    return song.compile_song(MSGS, buzzer_part(), lead_s=LEAD, **kw)


def run_on_model(plan, cycles, feed0=None):
    """At the plan's clock (D-063)."""
    words, syms = bench._program("song.s", plan["clock_hz"])
    m = keyersim.Machine()
    m.load(words + [0] * (256 - len(words)))
    m.host_set_pc(1, syms["t1_init"])
    ev0 = [b for e in plan["ev0"] for b in e]
    ev1 = [b for e in plan["ev1"] for b in e]
    f0 = feed0 or pm.HostFeeder(0, ev0)
    f1 = pm.HostFeeder(1, ev1)
    chain = ws.Ws2812Chain(pin=WS_PIN, **ws.cycles_from_ns(1e9 / plan["clock_hz"]))
    edges = {MIDI_PIN: [(0, 0)], BUZ_PIN: [(0, 0)]}
    prev = [0]

    def oc(mm):
        f0.on_cycle(mm)
        f1.on_cycle(mm)
        chain.on_cycle(mm)
        p = mm.pad()
        if p != prev[0]:
            for pin in (MIDI_PIN, BUZ_PIN):
                v = (p >> pin) & 1
                if v != edges[pin][-1][1]:
                    edges[pin].append((mm.cycle, v))
            prev[0] = p
    m.host_run(0, True)
    m.host_run(1, True)
    m.run(cycles, oc)
    out = {tid: [] for tid in (0, 1)}
    for tid in (0, 1):
        while (b := m.host_outbox_pop(tid)) is not None:
            out[tid].append(b)
    return edges, chain, out, [t.halted for t in m.threads]


def as_capture(edges, sample_ns=None, clk_ns=CLK_NS):
    sigs = {}
    for pin, name in ((MIDI_PIN, "DIO  0"), (BUZ_PIN, "DIO  1")):
        e = [(c * clk_ns, v) for c, v in edges[pin]]
        if sample_ns:
            e = [(math.ceil(t / sample_ns) * sample_ns, v) for t, v in e]
        sigs[name] = e
    return sigs


@pytest.fixture(scope="module", params=[50_000_000, 60_000_000], ids=["50MHz", "60MHz"])
def run(request):
    """The small plan made and run on the model at each of D-063's clocks.
    The clock is set only while the plan is made: the tests read it from
    plan["clock_hz"] (clk(plan))."""
    mp = pytest.MonkeyPatch()
    try:
        song.set_clock(request.param)
        plan = small_plan(mp)
    finally:
        mp.undo()
        song.set_clock(song.DEFAULT_CLOCK_HZ)
    assert plan["clock_hz"] == request.param
    end = plan["end"] + 50_000
    edges, chain, out, halted = run_on_model(plan, end)
    return plan, edges, chain, out, halted, end


def clk(plan):
    """(ns per cycle, MIDI_DIV) at the plan's clock."""
    return 1e9 / plan["clock_hz"], plan["clock_hz"] // 31250


def test_the_firmware_fits():
    """In program memory (its timing: test_keytiming checks every fw/*.s)."""
    words, _ = bench._program("song.s")
    assert len(words) <= 256


def test_the_plan_uses_running_status_fillers_and_split_rests(run):
    plan = run[0]
    wires = [m["wire"] for m in plan["midi"]]
    assert wires[1] == [0x90, 60, 100] and wires[2] == [64, 80] and wires[3] == [67, 70]
    assert wires[4] == [0x80, 60, 0] and wires[5] == [64, 0]
    assert any(e[0] & 0xC0 == 0 and e != [0] for e in plan["ev0"])      # a filler
    assert plan["ev0"][-1] == [0]
    rests = [e for e in plan["ev1"] if e[0] == 0]
    assert any(e[3] == 1 and (e[4] | e[5] << 8) == 1 for e in rests)    # the exact short piece
    assert all(len(e) <= song.PIPE for e in plan["ev0"] + plan["ev1"])
    assert plan["late"] == []


def test_every_edge_on_the_model(run):
    plan, edges, chain, out, halted, end = run
    CLK_NS, MIDI_DIV = clk(plan)
    assert out == {0: [0], 1: [0]} and halted == [True, True]
    # MIDI: every message, in order, each first start bit on its planned cycle
    sigs = as_capture(edges, clk_ns=CLK_NS)
    got = [(t, b) for t, b, ok in ad3.uart_decode(sigs["DIO  0"], end * CLK_NS, 31250)]
    assert all(ok for _, _, ok in ad3.uart_decode(sigs["DIO  0"], end * CLK_NS, 31250))
    msgs, other = song.wire_messages(got)
    assert other == []
    assert [b for _, b in msgs] == [m["bytes"] for m in plan["midi"]] == [b for _, _, b in MSGS]
    assert [round(t / CLK_NS) for t, _ in msgs] == [m["cycle"] for m in plan["midi"]]
    # every planned start within 16 us of the file's time, or later only
    # because the wire was busy with the message before
    for i, m in enumerate(plan["midi"]):
        if m["error"] > MIDI_DIV // 2:
            prev = plan["midi"][i - 1]
            assert m["cycle"] <= prev["cycle"] + MIDI_DIV * (song.BIT_TICKS * len(prev["wire"]) + 1)
    # buzzer: every edge
    want = [t["first_edge"] + j * t["half"] for t in plan["tones"] for j in range(t["half_periods"])]
    assert [c for c, _ in edges[BUZ_PIN][1:]] == want
    assert max(abs(t["error"]) for t in plan["tones"]) <= 2
    # LEDs: a dark frame, one bar per buzzer note, a dark frame
    assert chain.errors == []
    part = buzzer_part()
    lo, hi = min(n.note for n in part), max(n.note for n in part)
    frames = [[(0, 0, 0)] * 8]
    for n in part:
        k = round(7 * (n.note - lo) / (hi - lo))
        c = tuple(min(15, x) for x in melody.colour(n.note))
        frames.append([c] * (k + 1) + [(0, 0, 0)] * (7 - k))
    frames.append([(0, 0, 0)] * 8)
    assert chain.pixels == frames


def test_frames_start_where_the_plan_says(run):
    """The first rise of each WS2812 frame, from the plan's FRAME_OFF."""
    plan = run[0]
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(song, "MAX_WAIT", 40)
        mp.setattr(song, "LONG_REST", 100_000)
        words, syms = bench._program("song.s", plan["clock_hz"])
        m = keyersim.Machine()
        m.load(words + [0] * (256 - len(words)))
        m.host_set_pc(1, syms["t1_init"])
        f1 = pm.HostFeeder(1, [b for e in plan["ev1"] for b in e])
        rises, prev = [], [0]

        def oc(mm):
            f1.on_cycle(mm)
            v = (mm.pad() >> WS_PIN) & 1
            if v and not prev[0]:
                rises.append(mm.cycle)
            prev[0] = v
        m.host_run(1, True)
        m.run(plan["end"] + 50_000, oc)
    finally:
        mp.undo()
    per = 8 * 24
    assert len(rises) == per * len(plan["frames"])
    assert rises[::per] == [f["cycle"] for f in plan["frames"]]


def test_capture_check_and_mid_at_250k(run, tmp_path):
    """The same edges sampled every 4 us, as the AD3 at 250 kHz: the check
    passes, and the .mid it writes holds the file's messages, each at the
    plan's time to within a file tick."""
    plan, edges, chain, out, halted, end = run
    CLK_NS, MIDI_DIV = clk(plan)
    sigs = as_capture(edges, sample_ns=4000, clk_ns=CLK_NS)
    rep = song.check_capture(sigs, end * CLK_NS, plan, "0", "1", sample_ns=4000)
    assert rep["ok"], {k: v for k, v in rep.items() if k not in ("captured", "buzzer_chip_edges")}
    assert rep["midi_max_error_ns"] <= 4000 and rep["buzzer_max_error_ns"] <= 4000
    mid = tmp_path / "out.mid"
    song.write_mid(str(mid), rep["captured"], 480, 500000)
    back = song.read_messages(mid.read_bytes())
    assert [b for _, _, b in back["messages"]] == [b for _, _, b in MSGS]
    tick_s = 0.5 / 480
    for (t, _, _), m in zip(back["messages"], plan["midi"]):
        planned = (m["cycle"] - plan["lead"]) / plan["clock_hz"]
        assert abs(t - planned) <= tick_s / 2 + 4e-6 + 1e-9
    # a wrong byte is found
    bad = dict(plan, midi=[dict(m) for m in plan["midi"]])
    bad["midi"][3]["bytes"] = [0x90, 67, 71]
    assert not song.check_capture(sigs, end * CLK_NS, bad, "0", "1", sample_ns=4000)["ok"]


def test_a_late_event_goes_out_whole_and_is_flagged():
    """Thread 0 given its first event after its tick: 0xE0 on outbox 0,
    and the message goes out intact one tick after it arrives."""
    plan = song.compile_song([(0.0, 0, [0x90, 60, 100]), (0.002, 2, [0x80, 60, 0])], [], lead_s=0.0005)
    ev0 = [b for e in plan["ev0"] for b in e]
    late_at = plan["midi"][0]["cycle"] + 5 * song.MIDI_DIV

    class Late:
        def __init__(self):
            self.pending = list(ev0)

        def on_cycle(self, m):
            if m.cycle >= late_at:
                while self.pending and m.host_inbox_push(0, self.pending[0]):
                    self.pending.pop(0)
    edges, chain, out, halted = run_on_model(plan, late_at + 200_000, feed0=Late())
    assert out[0] == [0xE0, 0]
    sigs = as_capture(edges)
    dec = list(ad3.uart_decode(sigs["DIO  0"], (late_at + 200_000) * CLK_NS, 31250))
    assert all(ok for _, _, ok in dec)
    msgs, other = song.wire_messages([(t, b) for t, b, _ in dec])
    assert [b for _, b in msgs] == [[0x90, 60, 100], [0x80, 60, 0]] and other == []
    first = round(msgs[0][0] / CLK_NS)
    assert late_at < first <= late_at + 2 * song.MIDI_DIV


def burst_messages():
    """Made up: 14 messages 0.4 ms apart, Note-Offs and Note-Ons
    alternating (no running status), after a quiet start."""
    out = []
    for i in range(7):
        t = 0.050 + i * 0.0008
        out.append((t, 0, [0x80, 50 + i, 0]))
        out.append((t + 0.0004, 0, [0x90, 60 + i, 90]))
    return out


def test_the_bound_holds_back_a_burst_and_simulation_agrees():
    msgs = burst_messages()
    raw = song.compile_song(msgs, [], lead_s=0.01)
    assert song.feed_bound(raw)                       # this burst cannot be fed as it is
    plan = song.plan_safe(msgs, [], lead_s=0.01)
    assert song.feed_bound(plan) == []
    assert any(m["held"] for m in plan["midi"])
    for tx in [x / 10000 for x in range(30, 81, 5)]:  # 3.0 .. 8.0 ms
        for ph in [i / 8 for i in range(8)]:
            _, late = song.feed_model(plan, tx, ph)
            assert late == [], (tx, ph, late)


def test_feed_respects_the_inbox_and_the_batch():
    plan = song.plan_safe(burst_messages(), buzzer_part(), lead_s=0.01)
    q = song._queues(plan)
    sent = {0: 0, 1: 0}
    w = song._loop_writes(q, sent, {0: 16, 1: 16})
    size = sum(4 + sum(len(e) for e, _ in q[t][:j]) for t, j in w.items())
    assert size <= song.BATCH_MAX - song.READ_LEVELS_BYTES
    for t, j in w.items():
        assert sum(len(e) for e, _ in q[t][:j]) <= 16


class ModelHost:
    """The KeyerHost calls song.play makes, on the golden model. Each batch
    (one round trip of the serial link) lets the chip run `latency` cycles
    first; the writes then land, and the reads see the chip after them."""

    def __init__(self, latency):
        self.latency = latency
        self.m = keyersim.Machine()
        self.u = pm.UartDecoder(MIDI_PIN, song.MIDI_DIV)
        self.running = False
        self.batches = 0

    def _go(self):
        if self.running:
            self.m.run(self.latency, self.u.on_cycle)

    async def reset(self):
        self.m = keyersim.Machine()

    async def stop(self):
        self.m.host_run(0, False)
        self.m.host_run(1, False)
        self.running = False

    async def load_program(self, words):
        self.m.load(words + [0] * (256 - len(words)))

    async def set_pc(self, tid, pc):
        assert self.m.host_set_pc(tid, pc)

    async def run(self, mask):
        for tid in (0, 1):
            self.m.host_run(tid, bool(mask >> tid & 1))
        self.running = True

    def _write(self, reg, data):
        tid = (reg - kh.R_INBOX0) // 2
        for b in data:
            assert self.m.host_inbox_push(tid, b), "pushed into a full inbox"

    def _read(self, reg, n):
        if reg == kh.R_LEVELS:
            t = self.m.threads
            return [len(t[0].inbox), len(t[0].outbox), len(t[1].inbox), len(t[1].outbox)]
        tid = (reg - kh.R_OUTBOX0) // 2
        return [self.m.host_outbox_pop(tid) for _ in range(n)]

    async def write(self, reg, data):
        self._go()
        self._write(reg, data)

    async def levels(self):
        self._go()
        return self._read(kh.R_LEVELS, 4)

    async def batch(self, ops):
        self.batches += 1
        size = sum(4 + (len(a) if op == "w" else a) for op, _, a in ops)
        assert size <= song.BATCH_MAX
        self._go()
        out = []
        for op, reg, a in ops:
            if op == "w":
                self._write(reg, a)
                out.append(None)
            else:
                out.append(self._read(reg, a))
        return out


def test_play_on_the_model_with_8ms_round_trips():
    """song.play, its batches costing 8 ms each (the plan's limit), feeds a
    burst and the buzzer with no late flag; every MIDI byte arrives."""
    plan = song.plan_safe(burst_messages(), buzzer_part(burst_messages() + MSGS), lead_s=0.01)
    host = ModelHost(latency=int(song.FEED_TX_MAX * song.CLOCK_HZ))
    flags = kh.run_sync(song.play(host, plan, log=lambda *a: None,
                                  clock=lambda: host.m.cycle / song.CLOCK_HZ))
    assert flags == {0: [0], 1: [0]}
    assert host.u.bytes == [b for m in plan["midi"] for b in m["wire"]]
    assert host.u.errors == []


def test_wire_messages_expand_running_status():
    stream = [(0, 0x90), (1, 60), (2, 100), (3, 62), (4, 90), (5, 0xF8), (6, 0x80), (7, 60), (8, 0),
              (9, 0xC0), (10, 7), (11, 8), (12, 0x40)]
    msgs, other = song.wire_messages(stream)
    # a real-time byte (0xF8) neither ends nor breaks the running status
    assert msgs == [(0, [0x90, 60, 100]), (3, [0x90, 62, 90]), (6, [0x80, 60, 0]),
                    (9, [0xC0, 7]), (11, [0xC0, 8]), (12, [0xC0, 0x40])]
    assert other == [(5, [0xF8])]
    msgs, other = song.wire_messages([(0, 0x90), (1, 60), (2, 0xFE), (3, 100)])   # inside a message
    assert msgs == [(0, [0x90, 60, 100])] and other == [(2, [0xFE])]
    msgs, other = song.wire_messages([(0, 0x3C), (1, 0x90), (2, 60)])   # no status yet; cut short
    assert msgs == [] and other == [(0, [0x3C]), (1, [0x90, 60])]


def test_read_messages_of_a_format_1_file():
    """Two tracks, running status, Note-On velocity 0, a tempo change."""
    def trk(body):
        return b"MTrk" + struct.pack(">I", len(body)) + body
    t0 = (b"\x00\xff\x51\x03\x07\xa1\x20"            # 120 bpm
          b"\x83\x60\xff\x51\x03\x0f\x42\x40"        # at tick 480: 60 bpm
          b"\x00\xff\x2f\x00")
    t1 = (b"\x00\xc0\x05" b"\x00\x90\x3c\x64" b"\x00\x40\x50"   # running status
          b"\x83\x60\x3c\x00"                                     # tick 480: velocity 0
          b"\x83\x60\x80\x40\x00" b"\x00\xff\x2f\x00")            # tick 960
    data = b"MThd" + struct.pack(">IHHH", 6, 1, 2, 480) + trk(t0) + trk(t1)
    r = song.read_messages(data)
    assert [b for _, _, b in r["messages"]] == [[0xC0, 5], [0x90, 60, 100], [0x90, 64, 80],
                                                [0x90, 60, 0], [0x80, 64, 0]]
    assert [round(t, 6) for t, _, _ in r["messages"]] == [0, 0, 0, 0.5, 1.5]
    notes = song.notes_of(r["messages"])
    assert [(n.note, n.onset, n.duration) for n in notes] == [(60, 0, 0.5), (64, 0, 1.5)]


def test_top_line_takes_the_highest_of_each_chord():
    N = song.tapmelody.Note
    notes = [N(0.0, 0.5, 60, 90), N(0.01, 0.5, 67, 80), N(0.02, 0.2, 90, 99),   # 90 is out of range
             N(0.3, 0.2, 64, 70), N(0.6, 0.02, 70, 70), N(0.7, 0.1, 50, 60)]
    top = song.top_line(notes)
    assert [(n.note, n.onset) for n in top] == [(67, 0.01), (64, 0.3)]
    assert top[0].duration == pytest.approx(0.3 - 0.002 - 0.01)


def test_bridge_batch_is_one_stream():
    """keyerhost: a batch through the fake bridge returns each transaction's
    bytes and never has more than BRIDGE_WINDOW request bytes unanswered."""
    import test_keyerhost as tk
    chip, bridge, host = tk.make_bridged()
    res = kh.run_sync(host.batch([("r", kh.R_ID, 2), ("w", kh.R_CTRL, [0]), ("r", kh.R_ID, 40),
                                  ("r", kh.R_LEVELS, 4)]))
    assert res[0] == [kh.ID_BYTE, 2] and res[1] is None and len(res[2]) == 40 and len(res[3]) == 4
    assert bridge.max_unanswered <= kh.BRIDGE_WINDOW + 3
    assert len(bridge.log) >= 2 and bridge.state == "idle" and not bridge.out


@pytest.mark.parametrize("ppm, ok", [(9.4, True), (-60, True), (300, False)])
def test_capture_check_fits_the_clock_ratio(run, ppm, ok):
    """The AD3's clock and the board's differ (+9.4 ppm on the bench,
    BUGS 87): the check fits the ratio, reports it and compares after it;
    a ratio past MAX_CLOCK_PPM fails. A reset glitch on the MIDI pin before
    the run is listed apart, not as an error."""
    plan, edges, chain, out, halted, end = run
    CLK_NS, MIDI_DIV = clk(plan)
    k = 1 + ppm * 1e-6
    shift = 100e6                       # the capture starts 100 ms before the run
    sigs = {}
    for name, e in as_capture(edges, clk_ns=CLK_NS).items():
        e = [(shift + t * k, v) for t, v in e]
        sigs[name] = [(0.0, 1 if name == "DIO  0" else 0)] + e[1:]
    m = sigs["DIO  0"]                  # the reset: low for 78 ms (as on the bench), and a stray byte
    stray = [(1e6, 0), (1e6 + 3 * 32000, 1)]
    sigs["DIO  0"] = [m[0]] + stray + [(10e6, 0), (88e6, 1)] + m[1:]
    sigs = {n: [(math.ceil(t / 4000) * 4000, v) for t, v in e] for n, e in sigs.items()}
    rep = song.check_capture(sigs, shift + end * CLK_NS * k, plan, "0", "1")
    assert rep["sample_ns"] == 4000
    span = (plan["midi"][-1]["cycle"] - plan["midi"][0]["cycle"]) * CLK_NS
    assert rep["clock_ppm"] == pytest.approx(ppm, abs=2 * 4000 / span * 1e6)   # the sampling's resolution
    assert rep["framing_errors"] == 0 and rep["framing_errors_before_run"] == 1
    assert rep["bytes_before_run"] == 1 and rep["other"] == []
    assert rep["ok"] == ok
    if ok:
        assert rep["midi_max_error_ns"] <= 4000 + CLK_NS and rep["buzzer_max_error_ns"] <= 4000 + CLK_NS


def _warped(edges, end, warp, clk_ns):
    """The model's edges as the AD3 would sample them at 4 us, with the
    capture's clock given by warp(chip ns) -> capture ns."""
    sigs = {}
    for name, e in as_capture(edges, clk_ns=clk_ns).items():
        e = [(warp(t), v) for t, v in e]
        sigs[name] = [(0.0, 1 if name == "DIO  0" else 0)] + e[1:]
    sigs = {n: [(math.ceil(t / 4000) * 4000, v) for t, v in e] for n, e in sigs.items()}
    return sigs, warp(end * clk_ns)


def test_capture_check_follows_a_slow_drift_but_not_a_step(run):
    """On the bench the clock ratio moved by about 0.4 ppm over the song
    (BUGS 88). Here it moves by 150 ppm over the made-up song's 0.13 s,
    a bend of about 9 us that a straight line cannot follow; the
    quadratic does. One MIDI message 32 us (a tick) late is still found."""
    plan, edges, chain, out, halted, end = run
    CLK_NS, MIDI_DIV = clk(plan)
    T = end * CLK_NS

    def drift(t):
        return 5e6 + t * (1 + 5e-6) + 1.5e-4 * t * t / T / 2
    sigs, t_end = _warped(edges, end, drift, CLK_NS)
    rep = song.check_capture(sigs, t_end, plan, "0", "1")
    assert rep["ok"], {k: v for k, v in rep.items() if k not in ("captured", "buzzer_chip_edges")}
    assert rep["midi_max_error_ns"] <= 4000 + CLK_NS
    # one message (the 8th) moved a tick later on the wire
    i = 7
    c0 = plan["midi"][i]["cycle"]
    c1 = c0 + MIDI_DIV * song.BIT_TICKS * len(plan["midi"][i]["wire"])
    moved = {MIDI_PIN: [(c + MIDI_DIV if c0 <= c < c1 else c, v) for c, v in edges[MIDI_PIN]],
             BUZ_PIN: edges[BUZ_PIN]}
    sigs, t_end = _warped(moved, end, drift, CLK_NS)
    rep = song.check_capture(sigs, t_end, plan, "0", "1")
    assert not rep["ok"] and rep["midi_max_error_ns"] > 20000


def test_trim_keeps_what_plays():
    """D-059: notes of no length, controllers 2, 91, 93 and 121, and the
    drum channel's Note-Offs go; every other message stays, in order."""
    D = 0x90 | song.DRUM_CH
    msgs = [(0.0, 0, [0xC1, 7]), (0.0, 0, [0xB1, 7, 100]), (0.0, 0, [0xB1, 121, 0]),
            (0.0, 0, [0xB1, 91, 40]),
            (0.1, 96, [0x91, 60, 80]), (0.1, 96, [0x91, 60, 0]), (0.1, 96, [0x91, 60, 80]),  # no length, then held
            (0.1, 96, [D, 36, 100]), (0.15, 144, [0xB1, 2, 90]),
            (0.2, 192, [D, 36, 0]), (0.2, 192, [0x81, 60, 0]), (0.2, 192, [0xB2, 93, 10])]
    kept = song.trim_messages(msgs)
    assert [b for _, _, b in kept] == [[0xC1, 7], [0xB1, 7, 100], [0x91, 60, 80], [D, 36, 100], [0x81, 60, 0]]
    assert kept[2] is msgs[6]                         # the note that sounds is the last On
    notes = song.notes_of(kept)
    assert [(n.note, n.onset, n.duration) for n in notes if n.note == 60] == [(60, 0.1, 0.1)]


def test_setup_goes_in_the_lead_in():
    msgs = [(0.0, 0, [0xC0, 1]), (0.0, 0, [0x90, 60, 90]), (0.0, 0, [0xB1, 7, 90]), (0.0, 0, [0xC1, 2]),
            (0.5, 480, [0x80, 60, 0])]
    out, n = song.setup_in_lead(msgs, lead_s=0.1, step_s=0.004)
    assert n == 3
    assert [b for _, _, b in out] == [[0xC0, 1], [0xB1, 7, 90], [0xC1, 2], [0x90, 60, 90], [0x80, 60, 0]]
    assert [round(t, 3) for t, _, _ in out[:3]] == [-0.08, -0.076, -0.072]
    with pytest.raises(ValueError):
        song.setup_in_lead(msgs, lead_s=0.025, step_s=0.004)
    plan = song.compile_song(out, [], lead_s=0.1)
    starts = [m["cycle"] for m in plan["midi"]]
    assert starts == sorted(starts) and starts[3] - plan["lead"] <= song.MIDI_DIV


def test_plan_file_leaves_the_drums_off_the_buzzer(tmp_path):
    D = 0x90 | song.DRUM_CH
    msgs = [(0.0, [0x90, 62, 90]), (0.0, [D, 80, 100]), (0.2, [0x80, 62, 0]), (0.2, [D, 80, 0])]
    f = tmp_path / "s.mid"
    song.write_mid(str(f), msgs, 480, 500000)
    plan = song.plan_file(str(f))
    assert [n[2] for n in plan["buzzer"]] == [62]     # [onset, duration, note, velocity]
