"""tools/melody.py and tools/ad3_report.py: a plan run on the golden model
with fw/melody.s, every pin edge compared with the plan to the cycle, the
same edges resampled as the AD3 records them, the MIDI turned into a .mid
and read back, and sigrok's MIDI decoder as an independent reader.

The notes are a short made-up sequence (no song).

SPDX-License-Identifier: Apache-2.0
"""
import math
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ad3_capture as ad3  # noqa: E402
import ad3_report  # noqa: E402
import bench  # noqa: E402
import keyersim  # noqa: E402
import melody  # noqa: E402
import protomodels as pm  # noqa: E402
import protomodels_ws2812 as ws  # noqa: E402
import tapmelody  # noqa: E402

N = tapmelody.Note
# made up: a leap up, a near-legato pair (5 ms apart), a repeated pitch, a low note
TINY = [N(0.000, 0.030, 76, 100), N(0.035, 0.020, 81, 90), N(0.060, 0.012, 81, 60),
        N(0.080, 0.025, 64, 110)]
LEAD = 0.004
WS_PIN, MIDI_PIN, BUZ_PIN = 18, 19, 20
CLK_NS = 1e9 / melody.CLOCK_HZ


@pytest.fixture(scope="module", params=[50_000_000, 60_000_000], ids=["50MHz", "60MHz"])
def run(request):
    """The plan for TINY, run on the model: per-pin edges in cycles, the
    UART and WS2812 models' records, and the outboxes. At both of D-063's
    clocks: the plan and the firmware at that clock, the WS2812 windows in
    its cycles."""
    clk = request.param
    melody.set_clock(clk)
    try:
        plan = melody.compile_notes(TINY, lead_s=LEAD)
    finally:
        melody.set_clock(melody.DEFAULT_CLOCK_HZ)
    assert plan["clock_hz"] == clk
    words, syms = bench._program("melody.s", clk)
    m = keyersim.Machine()
    m.load(words + [0] * (256 - len(words)))
    m.host_set_pc(1, syms["t1_init"])
    f0, f1 = pm.HostFeeder(0, plan["ev0"]), pm.HostFeeder(1, plan["ev1"])
    chain = ws.Ws2812Chain(pin=WS_PIN, **ws.cycles_from_ns(1e9 / clk))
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
    end = int((LEAD + 0.110) * clk)
    m.run(end, oc)
    out = {tid: [] for tid in (0, 1)}
    for tid in (0, 1):
        while (b := m.host_outbox_pop(tid)) is not None:
            out[tid].append(b)
    return plan, edges, chain, out, end, [t.halted for t in m.threads]


def as_capture(edges, end, sample_ns=None, plan=None):
    """The model's edges as a capture: {name: [(t_ns, v)]}, optionally
    moved to the sample grid the AD3 would see (a change shows at the
    first sample at or after it). The clock is the plan's."""
    clk_ns = 1e9 / plan["clock_hz"] if plan else CLK_NS
    sigs = {}
    for pin, name in ((MIDI_PIN, "dio0"), (BUZ_PIN, "dio1")):
        e = [(c * clk_ns, v) for c, v in edges[pin]]
        if sample_ns:
            e = [(math.ceil(t / sample_ns) * sample_ns, v) for t, v in e]
        sigs[name] = e
    return end * clk_ns, sigs


def rest_rounding(ev1):
    """Per tone, the most its first edge can be off: the rest before it is
    n k p cycles with p even, so it is within n k of the length wanted (0
    with no rest). One segment per tone (TINY's notes are short)."""
    out, slack, i = [], 0, 0
    while ev1[i] != 0x80:
        e = ev1[i:i + 6]
        if e[0] == 0:
            slack = (e[4] | e[5] << 8) * e[3]
        else:
            out.append(slack)
            slack = 0
        i += 6
    return out


@pytest.mark.parametrize("clk", [50_000_000, 60_000_000], ids=["50MHz", "60MHz"])
def test_plan_is_tight(clk):
    melody.set_clock(clk)
    try:
        plan = melody.compile_notes(TINY, lead_s=LEAD)
        div = melody.MIDI_DIV
    finally:
        melody.set_clock(melody.DEFAULT_CLOCK_HZ)
    assert plan["clock_hz"] == clk and plan["late"] == []
    ons = [m for m in plan["midi"] if m["kind"] == "on"]
    assert max(abs(m["error"]) for m in ons) <= div // 2
    bound = rest_rounding(plan["ev1"])
    assert len(bound) == len(plan["tones"])
    assert all(abs(t["error"]) <= b for t, b in zip(plan["tones"], bound)), (plan["tones"], bound)
    assert max(abs(t["error"]) for t in plan["tones"]) <= {50_000_000: 4, 60_000_000: 6}[clk]   # as measured
    for t in plan["tones"]:
        assert t["p"] % 2 == 0 and t["half_periods"] % 2 == 0
        assert abs(1200 * math.log2(t["hz"] / t["target_hz"])) < 1731.0 / t["half"] + 1e-9
    big = melody.compile_notes(melody.test_notes())
    assert big["late"] == []


def test_every_edge_on_the_model(run):
    plan, edges, chain, out, end, halted = run
    assert out == {0: [0], 1: [0]} and halted == [True, True]
    # MIDI: every start bit and every byte where the plan puts it
    t_end, sigs = as_capture(edges, end, plan=plan)
    msgs, other, errors = ad3_report.midi_messages(sigs["dio0"], t_end)
    assert not other and not errors
    assert [b for _, b in msgs] == [m["bytes"] for m in plan["midi"]]
    assert [round(t * plan["clock_hz"] / 1e9) for t, _ in msgs] == [m["cycle"] for m in plan["midi"]]
    # buzzer: every edge
    want = []
    for t in plan["tones"]:
        want += [t["first_edge"] + j * t["half"] for j in range(t["half_periods"])]
    assert [c for c, _ in edges[BUZ_PIN][1:]] == want
    # LEDs: a dark frame, one frame per Note-On (LEDs 0..k), a dark frame
    assert chain.errors == []
    frames = [[(0, 0, 0)] * 8]
    for i, n in enumerate(TINY):
        k = round(7 * (n.note - 64) / (81 - 64))
        frames.append([melody.colour(n.note)] * (k + 1) + [(0, 0, 0)] * (7 - k))
    frames.append([(0, 0, 0)] * 8)
    assert chain.pixels == frames
    # the report agrees, with no error at all
    rep = ad3_report.analyse(sigs, t_end, plan)
    assert rep["ok"] and rep["midi_max_error_ns"] == 0 and rep["tone_max_onset_error_ns"] == 0
    assert all(abs(r["cents_vs_plan"]) < 1e-6 for r in rep["tones"])
    assert rep["tone_max_cents_vs_note"] < 0.1


def test_report_on_an_ad3_capture_at_500k(run, tmp_path):
    plan, edges, chain, out, end, _ = run
    t_end, sigs = as_capture(edges, end, sample_ns=2000, plan=plan)
    rep = ad3_report.analyse(sigs, t_end, plan)
    assert rep["ok"] and rep["midi_framing_errors"] == 0
    assert rep["midi_max_error_ns"] <= 2000 and rep["tone_max_onset_error_ns"] <= 2000
    # a few periods per tone in this short test: 2 us on a 12 ms tone
    assert rep["tone_max_cents_vs_note"] < 1.0
    # the same through a VCD file and the command line, and the .mid
    vcd = tmp_path / "m.vcd"
    ad3.write_vcd(str(vcd), int(as_capture(edges, end, plan=plan)[0]),
                  {0: sigs["dio0"], 1: sigs["dio1"]})
    pj = tmp_path / "plan.json"
    pj.write_text(__import__("json").dumps(plan))
    mid = tmp_path / "out.mid"
    assert ad3_report.main([str(vcd), "--plan", str(pj), "--mid", str(mid)]) == 0
    back = tapmelody.read_midi(str(mid))
    assert [n.note for n in back] == [n.note for n in TINY]
    assert [n.velocity for n in back] == [n.velocity for n in TINY]
    for b, n in zip(back, TINY):          # the plan's 32 us grid, the file's 1/1920 s rounding
        assert abs(b.onset - n.onset) < 16e-6 + 1 / 1920 + 2e-6


@pytest.mark.skipif(not shutil.which("sigrok-cli") and not os.environ.get("KEYER_REQUIRE_SIGROK"),
                    reason="sigrok-cli not installed")
def test_sigrok_decodes_the_midi(run, tmp_path):
    """sigrok's own UART and MIDI decoders (independent of ours) read the
    same Note-On and Note-Off messages from the model's MIDI pin."""
    plan, edges, chain, out, end, _ = run
    t_end, sigs = as_capture(edges, end, plan=plan)
    vcd = tmp_path / "midi.vcd"
    ad3.write_vcd(str(vcd), int(t_end), {0: sigs["dio0"]}, {0: "midi"})
    res = subprocess.run(["sigrok-cli", "-i", str(vcd), "-P", "uart:rx=midi:baudrate=31250,midi",
                          "-A", "midi"], capture_output=True, text=True, check=True).stdout
    lines = [ln for ln in res.splitlines() if "Note" in ln or "note" in ln]
    want = sum(1 for m in plan["midi"])
    assert len(lines) == want, res
    for ln, m in zip(lines, plan["midi"]):
        assert ("on" if m["kind"] == "on" else "off") in ln.lower()


class ModelHost:
    """The KeyerHost calls melody.play makes, on the golden model; each
    call lets the chip run `latency` cycles first (a bridge transaction
    takes about a millisecond)."""

    def __init__(self, latency=50_000):
        import keyerhost as kh
        self.kh, self.latency = kh, latency
        self.m = keyersim.Machine()
        self.u = pm.UartDecoder(MIDI_PIN, melody.MIDI_DIV)
        self.running = False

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

    async def write(self, reg, data):
        self._go()
        tid = (reg - self.kh.R_INBOX0) // 2
        for b in data:
            assert self.m.host_inbox_push(tid, b), "pushed into a full inbox"

    async def levels(self):
        self._go()
        t = self.m.threads
        return [len(t[0].inbox), len(t[0].outbox), len(t[1].inbox), len(t[1].outbox)]

    async def read(self, reg, n):
        self._go()
        tid = (reg - self.kh.R_OUTBOX0) // 2
        return [self.m.host_outbox_pop(tid) for _ in range(n)]


def test_play_streams_in_time():
    """melody.play over a 1 ms-per-transaction host keeps both inboxes
    ahead of the threads: no late flag, every MIDI byte sent."""
    import keyerhost as kh
    plan = melody.compile_notes(TINY, lead_s=0.02)
    host = ModelHost()
    flags = kh.run_sync(melody.play(host, plan, clock=lambda: host.m.cycle / plan["clock_hz"]))
    assert flags == {0: [0], 1: [0]}
    assert host.u.bytes == [b for m in plan["midi"] for b in m["bytes"]]


def test_events_split_whole():
    plan = melody.compile_notes(melody.test_notes())
    for tid, key in ((0, "ev0"), (1, "ev1")):
        ev = melody.events(plan[key], tid)
        assert [b for e in ev for b in e] == plan[key]
        assert all(len(e) <= melody.PIPE for e in ev)
        assert ev[-1] == [0xFF if tid == 0 else 0x80]
    with pytest.raises(ValueError):
        melody.events([7, 0, 0], 0)
