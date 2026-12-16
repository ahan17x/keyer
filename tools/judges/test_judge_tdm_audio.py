"""Judge of catalogue protocol 4, `tdm_audio` (time division multiplex
audio). TASK.md is the writer's sheet; facts.md holds the sources (K4.n).

Keyer is a TDM bus master that transmits: it drives BCLK (uo5, pin 21),
FSYNC (uo6, pin 22) and DATA (uo7, pin 23). A frame is 4 slots of 16 bits
(BCLK = 64 x fs, fs = 8 kHz, BCLK = 512 kHz), FSYNC is a one-bit pulse that
rises low to high and is captured on the rising edge of BCLK one bit before
slot 0's MSB (offset 1), data change while BCLK is low and are captured on
its rising edge. The host writes 8 bytes per frame (slot 0 high byte first);
a frame with no data in the inbox is silence (four 0x0000 slots) and the
clock never stops.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's tdm_audio (bps=16, edge=rising) reads the frames sent,
  in order, each message's frames back to back, everything else silence;
  so does the judge's own receiver (protomodels_tdm_audio.py);
- timing: what the decoder does not check (rate, duty, setup, FSYNC every
  64 bit clocks, clock never stops);
- broken: one inverted data bit is seen;
- self-checks with no firmware.
"""

import bisect
import math
import os
import random
import re
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, ".."), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import proto_judge as pj  # noqa: E402
import protomodels_tdm_audio as pm  # noqa: E402

FW = "tdm_audio.s"
PINS = {"bclk": 21, "fsync": 22, "data": 23}        # uo5, uo6, uo7 (bench set, F-007)
FS_HZ = 8000              # K4.6: 8 kHz is a supported FSYNC rate
SLOTS, BITS = 4, 16       # K4.6, K4.7: 4 slots of 16 bits, BCLK/FSYNC = 64
RATIO = SLOTS * BITS
BENCH_FS_HZ = 2000        # rtl_case only: BCLK 128 kHz for the AD3's 1 MS/s (not a standard rate)
RATE_TOL = 0.01           # judge's tolerance on every BCLK period (no source gives one)
DUTY_MIN = 0.40           # judge's minimum high and low share of a BCLK period
SETUP_NS = 10             # K4.10: FSYNC/DATA setup to the capturing BCLK edge (8 ns TAS2562, 10 ns PCM1690)
SPACING = 4               # frames between the starts of two messages
SEED = 4
STACK = ["tdm_audio:clock=bclk:frame=fsync:data=data:bps=%d:edge=rising" % BITS]


def fw():
    p = pj.fw_path(FW)
    if not os.path.exists(p):
        raise AssertionError("%s does not exist: the firmware %s has not been handed in" % (p, FW))
    return p


def bit_cycles(clk_hz, fs_hz=FS_HZ):
    return clk_hz / (fs_hz * RATIO)


def frame_cycles(clk_hz, fs_hz=FS_HZ):
    return clk_hz / fs_hz


def frames_of(data):
    """The frames a message's bytes make: 4 slots, each two bytes, high first."""
    data = bytes(data)
    assert len(data) % (2 * SLOTS) == 0
    return [tuple((data[i + 2 * s] << 8) | data[i + 2 * s + 1] for s in range(SLOTS))
            for i in range(0, len(data), 2 * SLOTS)]


def messages():
    """Four messages of 1 to 3 frames of random bytes, none of them silence."""
    rng = random.Random(SEED)
    out = []
    for _ in range(4):
        n = rng.randrange(1, 4)
        m = b""
        while len(m) < 8 * n:
            fr = bytes(rng.randrange(256) for _ in range(8))
            if any(fr):
                m += fr
        out.append(m)
    return out


# ---------------------------------------------------------------- comparing

def compare(frames, partial, msgs):
    """Problems with a decoded frame list (silence included) against the
    messages sent; [] when it matches. `partial` is what the recording ended
    inside (values or bits): it must be silence."""
    out = []
    want = [f for m in msgs for f in frames_of(m)]
    data = [(i, f) for i, f in enumerate(frames) if any(f)]
    got = [f for _, f in data]
    if got != want:
        out.append("data frames read %s; sent %s" % (fmt(got), fmt(want)))
        return out
    k = 0
    for j, m in enumerate(msgs):
        idx = [data[k + i][0] for i in range(len(m) // (2 * SLOTS))]
        if idx != list(range(idx[0], idx[0] + len(idx))):
            out.append("message %d split by silence: frames %s" % (j, idx))
        k += len(idx)
    if any(partial):
        out.append("the recording ends inside a frame that is not silence: %s" % list(partial))
    return out


def fmt(frames):
    return " ".join("[" + ",".join("%04x" % v for v in f) + "]" for f in frames[:12]) + \
        (" ..." if len(frames) > 12 else "")


def sigrok_frames(vcd):
    """(frames, partial, problems) as sigrok's tdm_audio reads a VCD with
    signals bclk, fsync and data."""
    anns = pj.decode(vcd, STACK)
    frames, cur, problems = [], [], []
    for a in anns:
        m = re.match(r"Channel (\d+): ([0-9a-f]+)$", a.text)
        if not m or "arning" in a.row or "rror" in a.text:
            problems.append(a)
            continue
        ch, v = int(m.group(1)), int(m.group(2), 16)
        if ch != len(cur) + 1:
            problems.append("slot %d where slot %d was due at %.0f ns: %s" % (ch, len(cur) + 1, a.start, a.text))
            cur = [v] if ch == 1 else []
            continue
        cur.append(v)
        if len(cur) == SLOTS:
            frames.append(tuple(cur))
            cur = []
    return frames, cur, problems


def receiver_frames(edges):
    """(frames, partial, errors) as the judge's receiver reads the edges."""
    rx = pm.receive(edges["bclk"], edges["fsync"], edges["data"], SLOTS, BITS, offset=1)
    return [f for _, f in rx.frames], rx.partial, rx.errors


# ---------------------------------------------------------------- timing

def timing_problems(edges, clk_hz, fs_hz, t_end):
    """What the decoder does not check, measured in cycles on the edges."""
    out = []
    T = bit_cycles(clk_hz, fs_hz)
    b, f, d = edges["bclk"], edges["fsync"], edges["data"]
    for n, e in edges.items():
        if e[0][1] != 0:
            out.append("%s is not low at reset" % n)
    rises = pm.rising_edges(b)
    if len(rises) < 2 * RATIO:
        return out + ["BCLK has %d rising edges" % len(rises)]

    fc = [c for c, _ in f]

    def lv(e, cs, c):
        return e[max(bisect.bisect_left(cs, c) - 1, 0)][1]
    # every BCLK period within RATE_TOL of 1/(64 fs)
    for r0, r1 in zip(rises, rises[1:]):
        if abs((r1 - r0) - T) > RATE_TOL * T:
            out.append("BCLK period of %d cycles at %d; %.2f +- %.0f%%" % (r1 - r0, r0, T, 100 * RATE_TOL))
            break
    # high and low phases
    for c, n, v in pj.pulses(b):
        if c >= rises[0] and n < DUTY_MIN * T:
            out.append("BCLK %s for %d cycles at %d; at least %.1f" % ("high" if v else "low", n, c, DUTY_MIN * T))
            break
    # the clock never stops
    if t_end - b[-1][0] > (1 - DUTY_MIN) * T + 1:
        out.append("BCLK stopped at cycle %d (recording ends at %d)" % (b[-1][0], t_end))
    # FSYNC at the first rising edge and at every 64th after it, nowhere else
    fs = [i for i, r in enumerate(rises) if lv(f, fc, r)]
    want = list(range(0, len(rises), RATIO))
    if fs != want:
        out.append("FSYNC high at BCLK rising edges %s; due at %s" % (fs[:8], want[:8]))
    # FSYNC and DATA change only while BCLK is low, at least SETUP_NS before it rises
    su = max(1, math.ceil(SETUP_NS * clk_hz / 1e9))
    bc = [c for c, _ in b]
    for n, e in (("fsync", f), ("data", d)):
        for c, _ in e[1:]:
            i = bisect.bisect_right(bc, c) - 1
            if i >= 1 and b[i][1] == 1:
                out.append("%s changes at %d while BCLK is high (rose at %d)" % (n, c, b[i][0]))
                break
            j = bisect.bisect_right(rises, c - 1)
            if j < len(rises) and rises[j] - c < su:
                out.append("%s changes at %d, %d cycles before BCLK rises; at least %d" % (n, c, rises[j] - c, su))
                break
    return out


# ---------------------------------------------------------------- the judge's own transmitter

def schedule(msgs):
    """The frames the judge expects on the line, silence included, when
    message i is written at the start of frame SPACING*i: a silence frame,
    the message, silence to the next message."""
    seq = []
    for m in msgs:
        fr = frames_of(m)
        seq += [(0,) * SLOTS] + fr + [(0,) * SLOTS] * (SPACING - 1 - len(fr))
    return seq + [(0,) * SLOTS]


def model_edges(seq, clk_hz, fs_hz=FS_HZ, start=8, lag=2):
    """A transmitter written from the sheet: BCLK low first, FSYNC high for
    the bit before each frame, DATA and FSYNC change `lag` cycles after BCLK
    falls. Returns ({name: edges}, t_end)."""
    T = bit_cycles(clk_hz, fs_hz)
    bits = [(1, 0)]
    for fr in seq:
        for s in range(SLOTS):
            for k in range(BITS - 1, -1, -1):
                bits.append((0, (fr[s] >> k) & 1))
        bits[-1] = (1, bits[-1][1])
    sig = {"bclk": [(0, 0)], "fsync": [(0, 0)], "data": [(0, 0)]}

    def put(n, c, v):
        if sig[n][-1][1] != v:
            sig[n].append((c, v))
    for k, (fsv, dv) in enumerate(bits):
        t0 = start + round(k * T)
        put("fsync", t0 + lag, fsv)
        put("data", t0 + lag, dv)
        put("bclk", start + round((k + 0.5) * T), 1)
        put("bclk", start + round((k + 1) * T), 0)
    return sig, start + round(len(bits) * T) + 1


# ---------------------------------------------------------------- running the firmware

_RUNS = {}


def run_fw(clk_hz, path=None):
    """The firmware with message i written at the start of frame SPACING*i.
    One run per clock is kept for the tests that share it."""
    key = (clk_hz, path)
    if key in _RUNS:
        return _RUNS[key]
    rig = pj.Rig(path or fw(), clk_hz)
    msgs = messages()
    F = frame_cycles(clk_hz)
    for i, m in enumerate(msgs):
        rig.run(cycles=max(0, int(i * SPACING * F) - rig.cycle))
        rig.send(m)
    rig.run(cycles=int((SPACING * len(msgs) + 1) * F) - rig.cycle)
    edges = {n: rig.edges(p) for n, p in PINS.items()}
    _RUNS[key] = (rig, msgs, edges)
    return _RUNS[key]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tdm_audio_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tdm_audio_decodes(clk_hz, tmp_path):
    rig, msgs, edges = run_fw(clk_hz)
    frames, partial, problems = sigrok_frames(rig.vcd(tmp_path / "tdm.vcd", PINS))
    assert not problems, problems[:5]
    bad = compare(frames, partial, msgs)
    assert not bad, "sigrok: " + "; ".join(bad)
    frames, partial, errors = receiver_frames(edges)
    assert not errors, errors[:3]
    bad = compare(frames, partial, msgs)
    assert not bad, "the judge's receiver: " + "; ".join(bad)
    assert rig.out[0] == [], "the outbox should stay empty: %s" % rig.out[0][:8]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tdm_audio_timing(clk_hz):
    rig, msgs, edges = run_fw(clk_hz)
    bad = timing_problems(edges, clk_hz, FS_HZ, rig.cycle)
    assert not bad, "; ".join(bad)
    frames, partial, errors = receiver_frames(edges)
    assert not errors, errors[:3]
    bad = compare(frames, partial, msgs)
    assert not bad, "the judge's receiver: " + "; ".join(bad)


def _break(edges, clk_hz, fs_hz=FS_HZ):
    """DATA inverted around the capturing edge of bit 3 of slot 0 of the
    first frame that is not silence."""
    rx = pm.receive(edges["bclk"], edges["fsync"], edges["data"], SLOTS, BITS)
    start = next(s for s, f in rx.frames if any(f))
    r = rx.rises[rx.rises.index(start) + 1 + 3]
    T = bit_cycles(clk_hz, fs_hz)
    return dict(edges, data=pj.invert(edges["data"], int(r - T / 4), int(r + T / 4)))


@pj.need_sigrok()
def test_tdm_audio_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, msgs, edges = run_fw(clk)
    broken = _break(edges, clk)
    frames, partial, _ = sigrok_frames(rig.vcd(tmp_path / "b.vcd", PINS, edges=broken))
    assert compare(frames, partial, msgs), "an inverted data bit still decodes to the messages"


# ---------------------------------------------------------------- self-checks (no firmware)

@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tdm_audio_selfcheck_model(clk_hz, tmp_path):
    msgs = messages()
    edges, t_end = model_edges(schedule(msgs), clk_hz)
    frames, partial, problems = sigrok_frames(pj.write_vcd(tmp_path / "m.vcd", clk_hz, edges, t_end))
    assert not problems, problems[:5]
    assert compare(frames, partial, msgs) == []
    assert timing_problems(edges, clk_hz, FS_HZ, t_end) == []
    broken = _break(edges, clk_hz)
    frames, partial, _ = sigrok_frames(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, broken, t_end))
    assert compare(frames, partial, msgs)


def test_tdm_audio_selfcheck_receiver():
    """The judge's receiver and timing check on the judge's transmitter, and
    on copies broken in the ways the checks are there for."""
    clk = pj.CLOCKS[0]
    msgs = messages()
    seq = schedule(msgs)
    edges, t_end = model_edges(seq, clk)
    assert compare(*receiver_frames(edges)[:2], msgs) == []
    assert receiver_frames(edges)[2] == []
    assert timing_problems(edges, clk, FS_HZ, t_end) == []
    assert compare(*receiver_frames(_break(edges, clk))[:2], msgs)
    # the decoder's limits, which the sheet passes on
    for what, kw in (("rate 2% fast", dict(fs_hz=FS_HZ * 1.02)),
                     ("data change at the rising edge", dict(lag=round(bit_cycles(clk) / 2)))):
        e, t = model_edges(seq, clk, **kw)
        assert timing_problems(e, clk, FS_HZ, t), what
    e, t = model_edges(seq[:3], clk)
    assert timing_problems(e, clk, FS_HZ, t + 4 * round(bit_cycles(clk))), "a stopped clock"
    # a message split by a silence frame
    m = [msgs[0] + msgs[1]]
    fr = frames_of(m[0])
    e, _ = model_edges([(0,) * SLOTS] + fr[:1] + [(0,) * SLOTS] + fr[1:], clk)
    assert compare(*receiver_frames(e)[:2], m)


@pj.need_sigrok()
def test_tdm_audio_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs, edges = run_fw(pj.CLOCKS[0], str(null))
    frames, partial, _ = sigrok_frames(rig.vcd(tmp_path / "n.vcd", PINS))
    assert compare(frames, partial, msgs)
    assert timing_problems(edges, pj.CLOCKS[0], FS_HZ, rig.cycle)


@pj.need_sigrok()
def test_tdm_audio_selfcheck_bench(tmp_path):
    """rtl_case's check on the judge's transmitter at the bench rate, with
    the edges on the AD3's 1 us sample grid."""
    clk = 50_000_000
    case = rtl_case(clk)
    seq = [(0,) * SLOTS] + frames_of(case["inbox"]) + [(0,) * SLOTS] * 3
    edges, t_end = model_edges(seq, clk, BENCH_FS_HZ)
    step = clk // 1_000_000
    grid = {PINS[n]: [(c - c % step, v) for c, v in e] for n, e in edges.items()}

    class Rec:
        clk_hz = clk
        ns = pj.Rig.ns
        cycles = pj.Rig.cycles

        def edges(self, pin):
            return grid[pin]

        def vcd(self, path, pins):
            return pj.write_vcd(path, clk, {n: grid[p] for n, p in pins.items()}, t_end)
    case["check"](Rec())


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's 50 MHz): one message of two
    frames at fs = 2 kHz (FS_HZ=2000, BCLK 128 kHz), slow enough for the
    AD3's 1 MS/s recording. The decoder takes any clock."""
    clk = int(clk_hz)
    msg = b"Keyer TDM audio!"                  # 16 bytes: two frames
    F = frame_cycles(clk, BENCH_FS_HZ)

    def check(rig):
        edges = {n: rig.edges(p) for n, p in PINS.items()}
        frames, partial, errors = receiver_frames(edges)
        assert not errors, errors[:3]
        bad = compare(frames, partial, [msg])
        assert not bad, "the judge's receiver: " + "; ".join(bad)
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            frames, partial, problems = sigrok_frames(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        bad = compare(frames, partial, [msg])
        assert not bad, "sigrok: " + "; ".join(bad)

    return dict(fw=FW, clk_hz=clk, symbols={"FS_HZ": BENCH_FS_HZ}, inbox=list(msg), models=[],
                cycles=int(3 * F + 4 * bit_cycles(clk, BENCH_FS_HZ)), pins=dict(PINS), check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tdm_audio_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(clk_hz)
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
