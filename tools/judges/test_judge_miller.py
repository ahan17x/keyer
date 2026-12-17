"""Judge for catalogue protocol 27, `miller`: ISO/IEC 14443 Type A reader to
card (PCD to PICC) signalling, modified Miller coding at fc/128 (~106
kbit/s), judged by sigrok's `miller` decoder (edge = falling).

Keyer plays the reader. uo5 (pin 21) is the logical modulation signal:
1 = carrier on, 0 = pause (ISO/IEC 14443-2:2001/Amd 1, figure Amd.1-3).
Facts K27.n are in facts.md; the writer's sheet is TASK.md.

The host puts frames in thread 0's inbox: a header byte h, then data. h = 1
to 16: a standard frame of h bytes (each LSB first plus an odd parity bit);
h = 0: a short frame, one byte follows and its 7 low bits are sent. After a
frame has ended on the line the firmware pushes h to its outbox.
"""

import functools
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "miller.s"
DATA = 16 + 5              # uo5, pin 21 (bench set, F-007)
FC = 13_560_000            # K27.1: carrier 13.56 MHz +- 7 kHz
FC_TOL = 7_000 / FC        # K27.1, relative
BAUD = 105938              # the decoder option: fc/128 = 105937.5 bit/s (K27.2)
HALF_NS = 64e9 / FC        # K27.3: tx = 64/fc, the X pause position
BIT_NS = 128e9 / FC        # K27.2: tb = 128/fc
PAUSE_MIN_NS, PAUSE_MAX_NS = 2000.0, 3000.0     # K27.4: t1
SLACK_NS = 60.0            # judge's allowance for slot quantisation per pause
GAP_BITS = 4               # decoder: > 3 bit times between frames (see TASK.md)
LATE_BITS = 8              # judge: a frame starts within 8 bit times of when it may
RISE_BITS = 1              # judge: the line goes high within 1 bit time of reset
TAIL_BITS = 6              # recording kept after the last frame (decoder needs 3)


# ---------------------------------------------------------------- protocol

def messages():
    """The frames of the decode test: (header, data). Fixed seed."""
    rng = random.Random(27)
    out = [(0, bytes([0x26]))]                                   # REQA (K27.8)
    for k in range(5):
        n = rng.randrange(1, 9)
        out.append((n, bytes(rng.randrange(256) for _ in range(n))))
        if k == 1:
            out.append((0, bytes([rng.randrange(128) | 0x80])))  # bit 7 is ignored
    out.append((16, bytes(rng.randrange(256) for _ in range(16))))  # the longest frame
    return out


def inbox(frames):
    return [b for h, d in frames for b in [h] + list(d)]


def frame_bits(h, d):
    """The data bits of one frame in line order (K27.6, K27.7)."""
    if h == 0:
        return [(d[0] >> i) & 1 for i in range(7)]
    bits = []
    for b in d[:h]:
        byte = [(b >> i) & 1 for i in range(8)]
        bits += byte + [1 ^ (sum(byte) & 1)]
    return bits


def line_bits(h, d):
    """What the decoder reads: start of communication (a 0), the data bits,
    and the logic 0 of the end of communication (K27.5)."""
    return [0] + frame_bits(h, d) + [0]


def pause_slots(bits):
    """Half-bit indices, from the start of communication, of every pause of
    a frame (K27.5): Z at 2i, X at 2i + 1, Y none."""
    out = []
    prev = None
    for i, b in enumerate(bits):
        if i == 0:
            out.append(0)                    # start of communication: Z
        elif b == 1:
            out.append(2 * i + 1)            # X
        elif prev == 0:
            out.append(2 * i)                # Z (a 0 after a 0)
        prev = b
    return out


def budget(frames, clk_hz):
    """Cycles that a firmware keeping the sheet's rules needs, with the tail."""
    bits = RISE_BITS + GAP_BITS + LATE_BITS + TAIL_BITS
    for i, (h, d) in enumerate(frames):
        bits += len(line_bits(h, d)) + 1
        if i:
            bits += GAP_BITS + LATE_BITS
    return int(bits * BIT_NS * clk_hz / 1e9) + 1


# ---------------------------------------------------------------- judge's own waveform

def model_edges(frames, clk_hz, fc=FC, pause_ns=2500.0, gap_bits=5.0, first_bits=5.0,
                rise_cycle=10):
    """A reader's line: low from reset, high at rise_cycle, then frames."""
    cyc = clk_hz / 1e9
    half = 64.0 / fc * clk_hz
    edges = [(0, 0), (rise_cycle, 1)]
    t = rise_cycle + first_bits * 2 * half
    last = None
    for h, d in frames:
        for s in pause_slots(line_bits(h, d)):
            c = int(round(t + s * half))
            edges += [(c, 0), (c + int(round(pause_ns * cyc)), 1)]
            last = t + s * half
        t = last + gap_bits * 2 * half
    return edges, int(last + TAIL_BITS * 2 * half)


def quantise(edges, clk_hz, step_ns):
    """An edge list sampled the way a logic analyser at 1/step_ns would."""
    step = step_ns * clk_hz / 1e9
    out = []
    for c, v in edges:
        q = int(round(int(c / step + 0.999999) * step))
        if out and out[-1][0] == q:
            out[-1] = (q, v)
        elif not out or out[-1][1] != v:
            out.append((q, v))
    return out


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(bitstrings, problems): one string of 0/1 per frame the decoder
    finished, and every ERROR annotation."""
    anns = pj.decode(vcd, ["miller:data=data:baudrate=%d:edge=falling" % BAUD])
    problems = [a for a in anns if "ERROR" in a.text]
    got = [a.text.replace(" ", "") for a in anns if a.row == "Bitstrings" and "ERROR" not in a.text]
    return got, problems


def expected(frames):
    return ["".join(str(b) for b in line_bits(h, d)) for h, d in frames]


def timing_problems(edges, clk_hz, frames):
    """What the decoder does not check (TASK.md, timing). Empty if all good."""
    ns = lambda c: c * 1e9 / clk_hz            # noqa: E731
    half = HALF_NS * clk_hz / 1e9
    bit = 2 * half
    bad = []
    e = [(c, v) for c, v in edges]
    rises = [c for c, v in e if v == 1]
    if not rises:
        return ["the line never went high (carrier on)"]
    first_rise = rises[0]
    if first_rise > RISE_BITS * bit:
        bad.append("line first high at %.1f us after reset, more than 1 bit time" % (ns(first_rise) / 1e3))
    falls = [c for c, v in e if v == 0 and c > first_rise]
    if e[-1][1] != 1:
        bad.append("the line ends low")
    for c in falls:
        nxt = [r for r in rises if r > c]
        if nxt:
            w = ns(nxt[0] - c)
            if not PAUSE_MIN_NS <= w <= PAUSE_MAX_NS:
                bad.append("pause at %.2f us is %.0f ns long, not 2000 to 3000" % (ns(c) / 1e3, w))
    want = [pause_slots(line_bits(h, d)) for h, d in frames]
    if len(falls) != sum(len(w) for w in want):
        bad.append("%d pauses on the line, the frames need %d" % (len(falls), sum(len(w) for w in want)))
        return bad
    i = 0
    prev_last = None
    for k, slots in enumerate(want):
        soc = falls[i]
        ref = first_rise if prev_last is None else prev_last
        gap = (soc - ref) / bit
        if gap < GAP_BITS:
            bad.append("frame %d starts %.2f bit times after %s, under %d" % (
                k, gap, "the line went high" if prev_last is None else "the last pause", GAP_BITS))
        if gap > GAP_BITS + LATE_BITS:
            bad.append("frame %d starts %.2f bit times after %s, over %d" % (
                k, gap, "the line went high" if prev_last is None else "the last pause", GAP_BITS + LATE_BITS))
        for s in slots:
            c = falls[i]
            ideal = soc + s * half
            err = ns(c - ideal)
            lim = ns(s * half) * FC_TOL + SLACK_NS
            if abs(err) > lim:
                bad.append("frame %d pause at half-bit %d is %+.0f ns off the fc/128 grid (limit %.0f)" % (
                    k, s, err, lim))
            i += 1
        prev_last = falls[i - 1]
    return bad


def last_pauses(edges, frames):
    """The cycle of each frame's last pause, by counting pauses."""
    rises = [c for c, v in edges if v == 1]
    falls = [c for c, v in edges if v == 0 and rises and c > rises[0]]
    out, i = [], 0
    for h, d in frames:
        i += len(pause_slots(line_bits(h, d)))
        out.append(falls[i - 1] if i <= len(falls) else None)
    return out


# ---------------------------------------------------------------- running

def fw_file():
    p = pj.fw_path(FW)
    assert os.path.exists(p), "%s not found: the firmware has not been written yet" % p
    return p


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, path=None):
    frames = messages()
    rig = pj.Rig(path or fw_file(), clk_hz)
    rig.send(inbox(frames))
    rig.run(until=lambda r: len(r.out[0]) >= len(frames), limit=budget(frames, clk_hz))
    rig.run(cycles=int(TAIL_BITS * BIT_NS * clk_hz / 1e9))
    return rig, frames


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_miller_fits(clk_hz):
    _, _, words = pj.assemble(fw_file(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw_file(), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_miller_decodes(clk_hz, tmp_path):
    rig, frames = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "m.vcd", {"data": DATA}))
    assert not problems, problems[:5]
    assert got == expected(frames), "sent %s\nsigrok read %s" % (expected(frames), got)
    heads = [h for h, _ in frames]
    assert rig.out[0] == heads, "outbox %s, expected the headers %s" % (rig.out[0], heads)
    for k, (at, last) in enumerate(zip(rig.out_at[0], last_pauses(rig.edges(DATA), frames))):
        assert last is not None and at > last, "frame %d: outbox byte at cycle %d before its last pause" % (k, at)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_miller_timing(clk_hz):
    rig, frames = run_fw(clk_hz)
    bad = timing_problems(rig.edges(DATA), clk_hz, frames)
    assert not bad, "\n".join(bad[:10])


@pj.need_sigrok()
def test_miller_broken(tmp_path):
    rig, frames = run_fw(pj.CLOCKS[0])
    e = rig.edges(DATA)
    falls = [c for c, v in e if v == 0 and c > 0]
    assert len(falls) >= 3, "too few pauses on the line to break one"
    rise = next(c for c, v in e if v == 1 and c > falls[2])
    broken = pj.invert(e, falls[2], rise)                    # the third pause removed
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"data": DATA}, edges={"data": broken}))
    assert got != expected(frames)


@pj.need_sigrok()
def test_miller_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    frames = messages()
    edges, t_end = model_edges(frames, clk)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"data": edges}, t_end))
    assert got == expected(frames) and not problems, (got, problems)
    assert not timing_problems(edges, clk, frames)
    falls = [c for c, v in edges if v == 0 and c > 0]
    rise = next(c for c, v in edges if v == 1 and c > falls[2])
    broken = pj.invert(edges, falls[2], rise)
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"data": broken}, t_end))
    assert got != expected(frames)
    assert timing_problems(broken, clk, frames)


@pj.need_sigrok()
@pytest.mark.parametrize("fc,pause_ns,gap", [(FC - 7000, 2000.0, 4.01), (FC + 7000, 3000.0, 4.01)])
def test_miller_selfcheck_limits(fc, pause_ns, gap, tmp_path):
    """The sheet's limits: carrier at +-7 kHz, the shortest and longest
    pause, the shortest gap between frames. All decode and pass timing."""
    clk = pj.CLOCKS[0]
    frames = messages()
    edges, t_end = model_edges(frames, clk, fc=fc, pause_ns=pause_ns, gap_bits=gap, first_bits=gap)
    got, problems = decoded(pj.write_vcd(tmp_path / "l.vcd", clk, {"data": edges}, t_end))
    assert got == expected(frames) and not problems, (got, problems)
    assert not timing_problems(edges, clk, frames)


@pj.need_sigrok()
def test_miller_selfcheck_short_gap(tmp_path):
    """Why the sheet asks for 4 bit times between frames: at 2.9 the decoder
    takes the next start of communication as the end of the last frame."""
    clk = pj.CLOCKS[0]
    frames = messages()
    edges, t_end = model_edges(frames, clk, gap_bits=2.9)
    got, _ = decoded(pj.write_vcd(tmp_path / "g.vcd", clk, {"data": edges}, t_end))
    assert got != expected(frames)
    assert timing_problems(edges, clk, frames)


@pj.need_sigrok()
def test_miller_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, frames = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"data": DATA}))
    assert got != expected(frames)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock, recorded at 1 MS/s):
    a REQA short frame and a five-byte standard frame."""
    frames = [(0, bytes([0x26])), (5, b"Keyer")]

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": DATA}))
        assert not problems, problems[:5]
        assert got == expected(frames), "sent %s, sigrok read %s" % (expected(frames), got)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox(frames), models=[],
                cycles=budget(frames, clk_hz), pins={"data": DATA}, check=check)


class _Recording:
    """The part of the Rig interface check() uses, over an edge list: what
    tools/bench_catalogue.py gives it for an analyser recording."""

    def __init__(self, edges, t_end, clk_hz):
        self._e, self.cycle, self.clk_hz = edges, t_end, clk_hz

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin, trace=None):
        return self._e

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        return pj.write_vcd(path, self.clk_hz, {n: self._e for n in pins}, self.cycle, res_ns)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS[1:])
def test_miller_selfcheck_bench(clk_hz):
    """rtl_case's check on the judge's own waveform as a 1 MS/s analyser
    would record it at the board's clock."""
    case = rtl_case(clk_hz)
    frames = [(0, bytes([0x26])), (5, b"Keyer")]
    edges, t_end = model_edges(frames, clk_hz, gap_bits=GAP_BITS, first_bits=GAP_BITS)
    case["check"](_Recording(quantise(edges, clk_hz, 1000), t_end, clk_hz))
    assert t_end <= case["cycles"]


@pj.need_sigrok()
def test_miller_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    assert case["cycles"] < 200_000
    case["check"](rig)
