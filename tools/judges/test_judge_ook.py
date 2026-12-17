"""Judge for catalogue protocol 36, `ook` (on-off keying baseband data).

Keyer plays the baseband side of an Oregon Scientific version 3.0 sensor
(TASK.md, facts K36.*): the data line that keys a 433.92 MHz OOK
transmitter, high = carrier on. A frame is 24 one bits of preamble, the
sync bits 0101, then the host's payload bytes, each least significant bit
first, Manchester coded at 1024 bit/s with a 1 sent as high then low.

sigrok's `ook` decoder (decodeas=Manchester, preamble=1111) reads the bits
of each frame; the judge compares them with what was sent. The decoder
measures pulses against the preamble and is loose about time, so
test_ook_timing checks the rate, the pulse lengths and the gap between
frames on the edges.

The golden model runs at 60 and 50 MHz (a frame is about 0.1 s, some
six million cycles at 60 MHz). rtl_case runs at RTL_CLK_HZ (250 kHz), where
the wire timing is the same and a two-byte frame is about 11,000 cycles.
"""

import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ook.s"
PIN = 21                   # uo5: the data line (bench pin 21)
BIT_HZ = 1024              # K36.3
HALF_HZ = 2 * BIT_HZ       # Manchester: two half-bits a bit
PREAMBLE = [1] * 24        # K36.5
SYNC = [0, 1, 0, 1]        # K36.6, in the order of transmission
GAP_S = 0.010              # the low between frames (TASK.md; K36.11 for scale)
RATE_TOL = 0.001           # frame rate, first to last edge (K36.4)
PULSE_TOL = 0.005          # each pulse, of a half-bit
RTL_CLK_HZ = 250_000       # nightly RTL and FPGA bench clock (analyser at 1 MS/s)
STACK = ["ook:data=data:decodeas=Manchester:preamble=1111:invert=no"]
MAN_ROW = "Man 1111"


def need_fw(path=None):
    p = path or pj.fw_path(FW)
    assert os.path.exists(p), "%s does not exist: the firmware for protocol 36 (ook) is not written yet" % p
    return p


def messages():
    """Three payloads: 8 bytes, 1 byte and 2 to 7 bytes, random, fixed seed
    (chosen so that one frame ends in a 0 bit and two in a 1 bit)."""
    rng = random.Random(43)
    lens = [8, 1, rng.randrange(2, 8)]
    return [bytes(rng.randrange(256) for _ in range(n)) for n in lens]


def host_bytes(msgs):
    out = []
    for m in msgs:
        out += [len(m)] + list(m)
    return out


def frame_bits(payload):
    bits = PREAMBLE + SYNC
    for b in payload:
        bits += [(b >> i) & 1 for i in range(8)]
    return bits


def half_cycles(clk_hz):
    """The nominal half-bit, in cycles (not rounded)."""
    return clk_hz / HALF_HZ


def gap_cycles(clk_hz):
    return int(round(GAP_S * clk_hz))


def model_edges(msgs, clk_hz, lead=1000, gap=None, half=None, jitter=0.0):
    """The judge's own waveform: low from reset, `lead` cycles, then each
    frame (a 1 is high then low), `gap` cycles of low between frames and
    after the last. `half` overrides the half-bit (a rate error); `jitter`
    moves every other edge by that fraction of a half-bit."""
    h = half if half is not None else round(half_cycles(clk_hz))
    g = gap if gap is not None else gap_cycles(clk_hz)
    edges = [(0, 0)]
    t = float(lead)
    for m in msgs:
        k = 0
        for bit in frame_bits(m):
            for v in (bit, 1 - bit):
                c = int(round(t + (jitter * h if k % 2 else 0)))
                if edges[-1][1] != v:
                    edges.append((c, v))
                t += h
                k += 1
        if edges[-1][1] != 0:
            edges.append((int(round(t)), 0))
        t += g
    return edges, int(t)


# ---------------------------------------------------------------- decode

def decoded(vcd):
    """(frames, problems): the bit string sigrok's ook decoder read for
    each frame (closed by its end-of-frame mark 'T'), and every error bit,
    filter reset, info message or unclosed frame."""
    anns = pj.decode(vcd, STACK)
    frames, problems, cur = [], [], []
    for a in anns:
        if a.row == MAN_ROW:
            if a.text not in ("0", "1"):
                problems.append(a)
            cur.append(a.text)
        elif a.row == "Framing" and a.text == "T":
            frames.append("".join(cur))
            cur = []
        else:
            problems.append(a)          # 'R' (filter reset) or an Info message
    if cur:
        problems.append(pj.Ann(None, None, "ook", MAN_ROW, "frame with no end mark: " + "".join(cur)))
        frames.append("".join(cur))
    return frames, problems


def same(got, payload):
    """The decoder may add one bit after the last (its guess at a half-bit
    buried in the end-of-frame low, pd.py decode_manchester_sim); that bit
    is ignored."""
    exp = "".join(map(str, frame_bits(payload)))
    return got == exp or (len(got) == len(exp) + 1 and got.startswith(exp))


def check_frames(frames, problems, msgs):
    assert not problems, "decoder problems: %s" % (problems[:5],)
    assert len(frames) == len(msgs), "sigrok found %d frames for %d messages: %s" % (len(frames), len(msgs), frames)
    for i, (got, m) in enumerate(zip(frames, msgs)):
        exp = "".join(map(str, frame_bits(m)))
        assert same(got, m), "frame %d: sent %s (payload %s), sigrok read %s" % (i, exp, m.hex(), got)


# ---------------------------------------------------------------- timing

def frames_on_edges(edges, clk_hz):
    """Split the transitions (not the level at reset) into frames at any
    interval longer than four half-bits."""
    tr = [x for x in edges[1:]]
    split = 4 * half_cycles(clk_hz)
    out, cur = [], []
    for x in tr:
        if cur and x[0] - cur[-1][0] > split:
            out.append(cur)
            cur = []
        cur.append(x)
    if cur:
        out.append(cur)
    return out


def timing_problems(edges, clk_hz, t_end):
    """What the decoder does not check (TASK.md, Timing): the line is low
    from reset; each frame starts with a rising edge and ends low; every
    pulse in a frame is one or two half-bits to within PULSE_TOL of a
    half-bit; first to last edge is a whole number of half-bits to within
    RATE_TOL; at least GAP_S of low between frames and after the last.
    Reset is not an edge: the time before the first edge is free."""
    h = half_cycles(clk_hz)
    out = []
    if edges[0][1] != 0:
        out.append("line high at reset")
    frames = frames_on_edges(edges, clk_hz)
    if not frames:
        return ["no edges"], frames
    for i, fr in enumerate(frames):
        if fr[0][1] != 1:
            out.append("frame %d at cycle %d starts with a falling edge" % (i, fr[0][0]))
        if fr[-1][1] != 0:
            out.append("frame %d ends high at cycle %d" % (i, fr[-1][0]))
        for (c0, v), (c1, _) in zip(fr, fr[1:]):
            n = (c1 - c0) / h
            if not any(abs(n - k) <= PULSE_TOL for k in (1, 2)):
                out.append("frame %d: %s pulse of %d cycles (%.4f half-bits) at cycle %d"
                           % (i, "high" if v else "low", c1 - c0, n, c0))
        span = fr[-1][0] - fr[0][0]
        k = round(span / h)
        if k == 0 or abs(span - k * h) > RATE_TOL * k * h:
            out.append("frame %d: %d cycles first to last edge, %d half-bits of %.1f cycles is %.0f (rate off by %.3f%%)"
                       % (i, span, k, h, k * h, 100.0 * (k * h / span - 1) if span else 0))
    g = GAP_S * clk_hz
    for i, (a, b) in enumerate(zip(frames, frames[1:])):
        if b[0][0] - a[-1][0] < g:
            out.append("gap of %d cycles (under %d) after frame %d" % (b[0][0] - a[-1][0], g, i))
    if t_end - frames[-1][-1][0] < g:
        out.append("recording ends %d cycles after the last edge (under %d)" % (t_end - frames[-1][-1][0], g))
    return out, frames


# ---------------------------------------------------------------- running

def budget(msgs, clk_hz):
    h = half_cycles(clk_hz)
    frames = sum(2 * len(frame_bits(m)) for m in msgs) * h
    return int(1.1 * (frames + len(msgs) * gap_cycles(clk_hz))) + 64 * len(host_bytes(msgs)) + 10_000


def run_fw(clk_hz, path=None, msgs=None):
    msgs = msgs if msgs is not None else messages()
    rig = pj.Rig(path or need_fw(), clk_hz)
    rig.send(host_bytes(msgs))
    rig.run(until=lambda r: len(r.out[0]) >= len(msgs), limit=budget(msgs, clk_hz))
    last = rig.edges(PIN)[-1][0]
    need = last + gap_cycles(clk_hz) + 1           # the recording goes on GAP_S past the last edge
    if rig.cycle < need:
        rig.run(cycles=need - rig.cycle)
    return rig, msgs


_RUNS = {}


def run_cached(clk_hz):
    if clk_hz not in _RUNS:
        _RUNS[clk_hz] = run_fw(clk_hz)
    return _RUNS[clk_hz]


# ---------------------------------------------------------------- tests

_CI_BAD = re.compile(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", re.M)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ook_fits(clk_hz):
    p = need_fw()
    _, _, words = pj.assemble(p, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(p, clk_hz)
    assert ok, report
    assert not _CI_BAD.search(report), "CI refuses LATE, UNBOUNDED and LIMIT lines, even waived:\n" + report
    if clk_hz == pj.CLOCKS[0]:                     # as written, no -D: the file's own CLK_HZ
        r = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), p, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        assert r.returncode == 0 and not _CI_BAD.search(r.stdout), r.stdout + r.stderr


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ook_decodes(clk_hz, tmp_path):
    rig, msgs = run_cached(clk_hz) if clk_hz == pj.CLOCKS[0] else run_fw(clk_hz)
    frames, problems = decoded(rig.vcd(tmp_path / "ook.vcd", {"data": PIN}))
    check_frames(frames, problems, msgs)
    assert rig.out[0] == [len(m) for m in msgs], "outbox %s, expected each frame's length %s" % (
        rig.out[0], [len(m) for m in msgs])


def test_ook_timing():
    rig, msgs = run_cached(pj.CLOCKS[0])
    probs, frames = timing_problems(rig.edges(PIN), rig.clk_hz, rig.cycle)
    assert not probs, probs[:8]
    assert len(frames) == len(msgs), "%d frames on the line for %d messages" % (len(frames), len(msgs))
    h = half_cycles(rig.clk_hz)
    for i, (fr, m) in enumerate(zip(frames, msgs)):
        k = round((fr[-1][0] - fr[0][0]) / h)
        bits = frame_bits(m)
        exp = 2 * len(bits) - (1 if bits[-1] == 1 else 0)   # rising edge of bit 1 to the last falling edge
        assert k == exp, "frame %d lasts %d half-bits, %d expected for %d bits" % (i, k, exp, len(bits))


@pj.need_sigrok()
def test_ook_broken(tmp_path):
    rig, msgs = run_cached(pj.CLOCKS[0])
    e = rig.edges(PIN)
    h = half_cycles(rig.clk_hz)
    start = next(c for c, v in e if v == 1)                  # first preamble bit
    c0 = int(start + (2 * (24 + 4 + 3)) * h)                 # payload bit 3 of the first frame
    broken = pj.invert(e, c0, int(c0 + 2 * h))
    frames, problems = decoded(rig.vcd(tmp_path / "b.vcd", {"data": PIN}, edges={"data": broken}))
    assert problems or len(frames) != len(msgs) or not all(same(f, m) for f, m in zip(frames, msgs))


@pj.need_sigrok()
def test_ook_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    edges, t_end = model_edges(msgs, clk)
    probs, _ = timing_problems(edges, clk, t_end)
    assert not probs, probs
    frames, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"data": edges}, t_end))
    check_frames(frames, problems, msgs)
    # the decoder near the sheet's limits: rate 0.09% off both ways, every
    # other edge 0.3% of a half-bit early or late, gap of exactly GAP_S
    for scale, jit in ((1.0009, 0.003), (0.9991, -0.003)):
        e2, t2 = model_edges(msgs, clk, half=half_cycles(clk) * scale, jitter=jit)
        p2 = timing_problems(e2, clk, t2)[0]
        assert not p2, p2
        frames, problems = decoded(pj.write_vcd(tmp_path / "l.vcd", clk, {"data": e2}, t2))
        check_frames(frames, problems, msgs)
    # broken copies: one payload bit inverted fails the decode; a stretched
    # pulse, a short gap and a rate error fail the timing check
    start = edges[1][0]
    h = half_cycles(clk)
    c0 = int(start + (2 * (24 + 4 + 3)) * h)
    broken = pj.invert(edges, c0, int(c0 + 2 * h))
    frames, problems = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"data": broken}, t_end))
    assert problems or not all(same(f, m) for f, m in zip(frames, msgs))
    stretched = [(c + (int(0.02 * h) if c > edges[5][0] else 0), v) for c, v in edges]
    assert any("pulse" in p for p in timing_problems(stretched, clk, t_end + int(0.02 * h))[0])
    e3, t3 = model_edges(msgs, clk, gap=int(0.9 * gap_cycles(clk)))
    assert any("gap" in p for p in timing_problems(e3, clk, t3 + gap_cycles(clk))[0])
    e4, t4 = model_edges(msgs, clk, half=h * 1.002)
    assert any("rate" in p for p in timing_problems(e4, clk, t4)[0])


@pj.need_sigrok()
def test_ook_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs = run_fw(RTL_CLK_HZ, str(null))
    frames, problems = decoded(rig.vcd(tmp_path / "n.vcd", {"data": PIN}))
    with pytest.raises(AssertionError):
        check_frames(frames, problems, msgs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the FPGA bench run
    (tools/bench_catalogue.py): one two-byte frame. The clock is at most
    RTL_CLK_HZ (250 kHz): the firmware derives the half-bit from CLK_HZ,
    so the wire timing is the real 1024 bit/s, the frame is about 11,000
    cycles and the bench analyser (1 MS/s) sees 488 samples a half-bit."""
    clk = min(int(clk_hz), RTL_CLK_HZ)
    msg = bytes([0x5A, 0x3C])

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            frames, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": PIN}))
        check_frames(frames, problems, [msg])

    cycles = int(2 * len(frame_bits(msg)) * half_cycles(clk) * 1.01) + gap_cycles(clk) + 400
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[len(msg)] + list(msg), models=[],
                cycles=cycles, pins={"data": PIN}, check=check)


@pj.need_sigrok()
def test_ook_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
