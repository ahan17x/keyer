"""Hidden judge, catalogue protocol 37: XY2-100 (galvanometer scanner
interface), sigrok decoder `xy2-100` at the pinned commit.

Keyer is the controller (the "position data generator"): it drives the
clock, SYNC and the X and Y data lines; the scan head only listens (its
optional STATUS return is not used). Pins (the catalogue's bench set, all
push-pull): CLK uio4, SYNC uio5, X uio6, Y uio7.

Host interface: thread 0's inbox takes points of four bytes, X high, X low,
Y high, Y low (16-bit unsigned positions, offset binary). The outbox is not
used. The clock starts with the first point and then runs without a gap;
a frame repeats the last point while no new one is ready, so the judge
reads the decoded frames as a sequence of points with repeats collapsed.

Sources (facts.md): SK37.1 Newson rhothor X7 XY2-100 datasheet, SK37.2
Novanta ScanMaster Controller hardware manual appendix F, SK37.3 the
decoder.
"""

import bisect
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "xy2_100.s"
CLK, SYNC, XD, YD = 4, 5, 6, 7               # uio4..uio7
PINS = {"clk": CLK, "sync": SYNC, "x": XD, "y": YD}
XY_HZ = 2_000_000                            # K37.2, K37.8: 2 MHz clock, 2 Mbit/s
BENCH_XY_HZ = 250_000                        # rtl_case at the bench clock (1 MS/s analyser)
BITS = 20                                    # K37.1

# Limits of the timing test (K37.6, K37.7 and the sheet's own, see TASK.md)
T_SETUP_NS = 50                              # K37.6: data-in setup before the falling edge
T_HOLD_NS = 100                              # K37.6 (Newson; Novanta says 50): hold after it
PHASE_MIN_NS = 150                           # each high and low phase (sheet's own)
PERIOD_TOL = 0.10                            # each clock period, 500 ns +- 10 % (sheet's own)
FRAME_TOL = 0.01                             # each frame of 20 periods, 10 us +- 1 % (sheet's own)
FRAMES_PER_POINT = 4                         # throughput the sheet asks for
TAIL_FRAMES = 6                              # frames run after the inbox has emptied


# ---------------------------------------------------------------- messages

def messages(seed=37):
    """Four messages of 1 to 6 random points; no point equals the one before
    it (the judge collapses repeated frames). The first message holds the
    extremes."""
    rng = random.Random(seed)
    out, last = [], None
    for k in range(4):
        pts = [(0x0000, 0xFFFF), (0x8000, 0x7FFF)] if k == 0 else []
        n = rng.randrange(1, 7)
        while len(pts) < n or not pts:
            p = (rng.randrange(65536), rng.randrange(65536))
            if p != (pts[-1] if pts else last):
                pts.append(p)
        out.append(pts)
        last = pts[-1]
    return out


def to_bytes(points):
    b = []
    for x, y in points:
        b += [x >> 8, x & 0xFF, y >> 8, y & 0xFF]
    return b


def word_bits(v):
    """The 20 bits of a 16-bit position frame (K37.3, K37.4): control 001,
    D15..D0 MSB first, even parity over the 20 bits."""
    bits = [0, 0, 1] + [(v >> (15 - i)) & 1 for i in range(16)]
    return bits + [sum(bits) & 1]


def signed(v):
    """What the decoder prints for a raw 16-bit position (it reads the word
    as two's complement: 0x8000 prints -32768)."""
    return v - 65536 if v >= 32768 else v


def bit_cycles(clk_hz, xy_hz=XY_HZ):
    return clk_hz / xy_hz


# ---------------------------------------------------------------- model

def model_edges(frames, clk_hz, xy_hz=XY_HZ, start=4):
    """The judge's own waveform: CLK, SYNC, X, Y high from the pull-ups at
    reset, all driven low at `start`, CLK rises one bit later, then one frame
    per entry of `frames` ((x, y) each) without a gap; data and SYNC change
    with the rising edge, CLK falls half a bit later. It ends half a bit
    after the rising edge that follows the last frame (that edge ends the
    last frame for the decoder). Returns ({name: edges}, t_end)."""
    sig = {n: [(0, 1)] for n in PINS}

    def put(n, c, v):
        if sig[n][-1][1] != v:
            sig[n].append((int(round(c)), v))

    b = bit_cycles(clk_hz, xy_hz)
    for n in PINS:
        put(n, start, 0)
    t = start + b
    for x, y in frames:
        xb, yb = word_bits(x), word_bits(y)
        for i in range(BITS):
            put("clk", t, 1)
            put("sync", t, 0 if i == BITS - 1 else 1)
            put("x", t, xb[i])
            put("y", t, yb[i])
            put("clk", t + b / 2, 0)
            t += b
    put("clk", t, 1)
    put("sync", t, 1)
    put("x", t, 0)
    put("y", t, 0)
    put("clk", t + b / 2, 0)
    return sig, int(round(t + b))


# ---------------------------------------------------------------- decode

def collapse(seq):
    out = []
    for p in seq:
        if not out or out[-1] != p:
            out.append(p)
    return out


def decoded(vcd):
    """(frames, problems): the (x, y) of every frame sigrok's xy2-100 reads,
    one decoder on X and one on Y, and every warning annotation, frame type
    other than a 16-bit position frame and parity verdict other than OK."""
    frames = {}
    problems = []
    for axis in ("x", "y"):
        anns = pj.decode(vcd, ["xy2-100:clk=clk:sync=sync:data=%s" % axis])
        problems += ["%s: %s" % (axis, a.text) for a in anns if a.row == "Warnings"]
        problems += ["%s: type %s" % (axis, a.text) for a in anns
                     if a.row == "Data" and "Frame" in a.text and a.text != "16 bit Position Frame"]
        problems += ["%s: parity %s" % (axis, a.text) for a in anns
                     if a.row == "Data" and a.text in ("NOK", "X", "Unknown")]
        frames[axis] = [(a.start, int(a.text)) for a in anns if a.row == "Positions"]
    xs, ys = frames["x"], frames["y"]
    if len(xs) != len(ys):
        problems.append("%d frames on X, %d on Y" % (len(xs), len(ys)))
    out = []
    for (tx, x), (ty, y) in zip(xs, ys):
        if abs(tx - ty) > 1:
            problems.append("X and Y frames not aligned: %.0f ns and %.0f ns" % (tx, ty))
        out.append((x, y))
    return out, problems


def expected(points):
    return [(signed(x), signed(y)) for x, y in points]


# ---------------------------------------------------------------- timing

def timing_problems(sig, clk_hz, t_end, xy_hz=XY_HZ):
    """What the decoder does not check, on the edges ({name: [(cycle,
    level)]}). Everything is measured from the first rising CLK edge; reset
    is not an edge. Returns a list of strings, empty when all is in limits."""
    ns = lambda c: c * 1e9 / clk_hz
    bit_ns = 1e9 / xy_hz
    p = []
    sig = {n: [x for i, x in enumerate(e) if i == 0 or x[1] != e[i - 1][1]] for n, e in sig.items()}
    clk = sig["clk"]
    rises = [c for c, v in clk if v == 1 and c > 0]
    falls = [c for c, v in clk if v == 0 and c > 0]
    if not rises:
        return ["CLK never rises"]
    r0 = rises[0]
    # the low phase before the first rising edge: from the CLK fall before
    # it (CLK is high from the pull-up at reset), at least one bit period
    before = [c for c in falls if c < r0]
    low0 = r0 - (before[-1] if before else 0)
    if ns(low0) < bit_ns - 1:
        p.append("CLK low for only %.0f ns before the first rising edge (at least %.0f ns)" % (ns(low0), bit_ns))
    # the clock: every period, every frame, every phase; no gap up to the end
    for a, b in zip(rises, rises[1:]):
        if abs(ns(b - a) - bit_ns) > PERIOD_TOL * bit_ns + 1:
            p.append("clock period %.0f ns at %.0f ns (%.0f ns +- %d %%)" % (ns(b - a), ns(a), bit_ns, PERIOD_TOL * 100))
    for k in range(0, len(rises) - BITS, BITS):
        d = ns(rises[k + BITS] - rises[k])
        if abs(d - BITS * bit_ns) > FRAME_TOL * BITS * bit_ns + 1:
            p.append("frame of %.0f ns at %.0f ns (%.0f ns +- %d %%)" % (d, ns(rises[k]), BITS * bit_ns, FRAME_TOL * 100))
    if ns(t_end - rises[-1]) > (1 + PERIOD_TOL) * bit_ns + 1:
        p.append("the clock stops at %.0f ns, %.0f ns before the end of the recording" % (ns(rises[-1]), ns(t_end - rises[-1])))
    after = [c for c in falls if c > r0]
    for r in rises:
        i = bisect.bisect_right(after, r)
        if i < len(after) and ns(after[i] - r) < PHASE_MIN_NS - 1:
            p.append("CLK high for %.0f ns at %.0f ns" % (ns(after[i] - r), ns(r)))
    for f in after:
        i = bisect.bisect_right(rises, f)
        if i < len(rises) and ns(rises[i] - f) < PHASE_MIN_NS - 1:
            p.append("CLK low for %.0f ns at %.0f ns" % (ns(rises[i] - f), ns(f)))
    # SYNC, X, Y: change only while CLK is high (from the rising edge on),
    # at least T_SETUP before the falling edge, at least T_HOLD after the
    # previous falling edge
    for n in ("sync", "x", "y"):
        for c, _ in sig[n]:
            if c < r0:
                continue
            r = rises[bisect.bisect_right(rises, c) - 1]
            i = bisect.bisect_right(after, r)
            f = after[i] if i < len(after) else None
            if f is not None and c >= f:
                p.append("%s changes at %.0f ns while CLK is low" % (n.upper(), ns(c)))
                continue
            if f is not None and ns(f - c) < T_SETUP_NS - 1:
                p.append("%s changes %.0f ns before the CLK fall at %.0f ns (setup %d ns)" % (n.upper(), ns(f - c), ns(f), T_SETUP_NS))
            i = bisect.bisect_right(after, c)
            if i and ns(c - after[i - 1]) < T_HOLD_NS - 1:
                p.append("%s changes %.0f ns after the CLK fall at %.0f ns (hold %d ns)" % (n.upper(), ns(c - after[i - 1]), ns(after[i - 1]), T_HOLD_NS))
    # SYNC at each falling edge: high for 19 bits, low for the parity bit
    sc = [c for c, _ in sig["sync"]]
    for k, f in enumerate(after):
        want = 0 if k % BITS == BITS - 1 else 1
        if sig["sync"][bisect.bisect_right(sc, f) - 1][1] != want:
            p.append("SYNC %d at the CLK fall of bit %d of frame %d (%.0f ns)" % (1 - want, k % BITS, k // BITS, ns(f)))
            break
    return p


# ---------------------------------------------------------------- running

def need_fw(path=None):
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist: the firmware has not been written yet" % path)
    return path


def frame_cycles(clk_hz, xy_hz=XY_HZ):
    return int(BITS * bit_cycles(clk_hz, xy_hz))


def run_fw(clk_hz, path=None):
    """The messages one after another: each is queued, the run goes on until
    the firmware has taken every byte from its inbox, then TAIL_FRAMES more
    frames (the last point goes out and repeats)."""
    rig = pj.Rig(need_fw(path), clk_hz)
    fc = frame_cycles(clk_hz)
    sent = []
    for msg in messages():
        sent += msg
        rig.send(to_bytes(msg))
        limit = len(msg) * 4 * pj.HOST_GAP + (len(msg) + 2) * FRAMES_PER_POINT * fc
        ok = rig.run(until=lambda r: r.pending() == 0 and not r.m.threads[0].inbox, limit=limit)
        assert ok, "the firmware did not take %d points from its inbox in %d cycles" % (len(msg), limit)
        rig.run(cycles=TAIL_FRAMES * fc)
    return rig, sent


def recording(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


def first_rises(edges):
    return [c for c, v in edges if v == 1 and c > 0]


# ---------------------------------------------------------------- tests

def _timing_lines(text):
    return [ln for ln in text.splitlines() if re.match(r"\s+(LATE|UNBOUNDED|LIMIT)\b", ln)]


def test_xy2_100_fits():
    path = need_fw()
    for clk_hz in pj.CLOCKS:
        _, _, words = pj.assemble(path, clk_hz)
        assert words <= 256, "%d words at %d Hz" % (words, clk_hz)
        ok, report = pj.check_timing(path, clk_hz)
        assert ok, report
        bad = _timing_lines(report)
        assert not bad, "--check-timing at %d Hz has LATE, UNBOUNDED or LIMIT lines (refused even when waived):\n%s" % (clk_hz, report)
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    report = (p.stdout + p.stderr).strip()
    assert p.returncode == 0, report
    assert not _timing_lines(report), report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_xy2_100_decodes(clk_hz, tmp_path):
    rig, sent = run_fw(clk_hz)
    frames, problems = decoded(rig.vcd(tmp_path / "xy.vcd", PINS))
    assert not problems, problems[:5]
    got = collapse(frames)
    assert got == expected(sent), "sent %s, sigrok read %s" % (expected(sent), got)


def test_xy2_100_timing():
    for clk_hz in pj.CLOCKS:
        rig, sent = run_fw(clk_hz)
        p = timing_problems(recording(rig), clk_hz, rig.cycle)
        assert not p, "at %d Hz: %s" % (clk_hz, p[:8])


@pj.need_sigrok()
def test_xy2_100_broken(tmp_path):
    clk_hz = pj.CLOCKS[0]
    rig, sent = run_fw(clk_hz)
    e = rig.edges(XD)
    r = first_rises(rig.edges(CLK))
    broken = pj.invert(e, r[8], r[9])            # bit 8 (D11) of the first frame on X
    frames, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"x": broken}))
    assert collapse(frames) != expected(sent)


@pj.need_sigrok()
def test_xy2_100_selfcheck_model(tmp_path):
    for clk_hz in pj.CLOCKS:
        pts = [p for m in messages() for p in m]
        frames = []
        for i, p in enumerate(pts):
            frames += [p] * (1 + i % 3)              # repeats, as when the host is slow
        sig, t_end = model_edges(frames, clk_hz)
        got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, sig, t_end))
        assert not problems, problems[:5]
        assert collapse(got) == expected(pts)
        assert timing_problems(sig, clk_hz, t_end) == []
        # broken copies: one data bit inverted; data changing late; a short period
        r = first_rises(sig["clk"])
        b = dict(sig, x=pj.invert(sig["x"], r[8], r[9]))
        got, problems = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, b, t_end))
        assert collapse(got) != expected(pts) and problems
        late = dict(sig, y=[(c + (int(bit_cycles(clk_hz) / 2) if c >= r[0] else 0), v) for c, v in sig["y"]])
        assert any("Y changes" in s for s in timing_problems(late, clk_hz, t_end))
        fast = model_edges(frames, clk_hz, xy_hz=XY_HZ * 1.05)
        assert any("frame of" in s for s in timing_problems(fast[0], clk_hz, fast[1]))
        stop = model_edges(frames[:3], clk_hz)
        assert any("clock stops" in s for s in timing_problems(stop[0], clk_hz, stop[1] + 40 * int(bit_cycles(clk_hz))))
        early = {n: [(0, 1)] + [(c, v) for c, v in e[1:] if c != 4] for n, e in sig.items()}
        assert any("before the first rising edge" in s for s in timing_problems(early, clk_hz, t_end))


@pj.need_sigrok()
def test_xy2_100_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig = pj.Rig(str(null), pj.CLOCKS[0])
    sent = [p for m in messages() for p in m]
    rig.send(to_bytes(sent[:4]))
    rig.run(cycles=20 * frame_cycles(pj.CLOCKS[0]))
    frames, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert collapse(frames) != expected(sent)
    assert timing_problems(recording(rig), pj.CLOCKS[0], rig.cycle)
    # a firmware that only empties its inbox runs the judge's whole schedule
    # and still fails
    drain = tmp_path / "drain.s"
    drain.write_text("loop:   pop r0\n        bra loop\n")
    rig, sent = run_fw(pj.CLOCKS[0], str(drain))
    frames, _ = decoded(rig.vcd(tmp_path / "d.vcd", PINS))
    assert frames == [] and collapse(frames) != expected(sent)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at 60 MHz: the real 2 MHz
    rate) and the bench run (tools/bench_catalogue.py at the board's 50 MHz:
    the analyser records at 1 MS/s, so the clock is slowed to BENCH_XY_HZ
    with the firmware's XY_HZ symbol). One message of three points; check()
    reads only the recording."""
    clk = int(clk_hz)
    xy = XY_HZ if clk == pj.CLOCKS[0] else BENCH_XY_HZ
    msg = [(0x0001, 0xFFFE), (0x8000, 0x7FFF), (0xA5C3, 0x3C5A)]
    fc = frame_cycles(clk, xy)

    def check(rig):
        rises = first_rises(rig.edges(CLK))
        assert len(rises) > BITS, "no frames on CLK (uio4)"
        mean_ns = rig.ns(rises[-1] - rises[0]) / (len(rises) - 1)
        assert abs(mean_ns * xy / 1e9 - 1) < 0.1, "mean clock period %.0f ns for %d Hz" % (mean_ns, xy)
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            frames, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        got = collapse(frames)
        assert got == expected(msg), "sent %s, sigrok read %s" % (expected(msg), got)

    return dict(fw=FW, clk_hz=clk, symbols={"XY_HZ": xy}, inbox=to_bytes(msg), models=[],
                cycles=fc * (2 + FRAMES_PER_POINT * len(msg)) + 400, pins=dict(PINS), check=check)


class _Recording:
    """A recording offered the way the bench's CaptureRig offers one: edges,
    vcd, ns, cycles, clk_hz. `quantum` rounds every edge to the analyser's
    sample grid (in cycles)."""

    def __init__(self, sig, clk_hz, t_end, quantum=1):
        self.clk_hz = clk_hz
        self.t_end = t_end
        self.sig = {}
        for n, e in sig.items():
            out = []
            for c, v in e:
                c = int(round(c / quantum)) * quantum
                if out and out[-1][0] == c:
                    out.pop()
                if not out or out[-1][1] != v:
                    out.append((c, v))
            self.sig[PINS[n]] = out

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin):
        return self.sig[pin]

    def vcd(self, path, pins, edges=None):
        return pj.write_vcd(path, self.clk_hz, {n: self.sig[p] for n, p in pins.items()}, self.t_end)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_xy2_100_selfcheck_rtl_check(clk_hz):
    """rtl_case's check on the judge's own waveform: at 60 MHz the real rate,
    at the bench's 50 MHz the slowed clock with every edge on the 1 MS/s
    grid of the analyser; a broken copy fails."""
    case = rtl_case(clk_hz)
    xy = case["symbols"]["XY_HZ"]
    pts = [(case["inbox"][i] << 8 | case["inbox"][i + 1], case["inbox"][i + 2] << 8 | case["inbox"][i + 3])
           for i in range(0, len(case["inbox"]), 4)]
    frames = [p for p in pts for _ in range(3)]
    sig, t_end = model_edges(frames, clk_hz, xy, start=7)
    q = 1 if xy == XY_HZ else clk_hz // 1_000_000
    case["check"](_Recording(sig, clk_hz, t_end, q))
    r = first_rises(sig["clk"])
    bad = dict(sig, y=pj.invert(sig["y"], r[30], r[31]))
    with pytest.raises(AssertionError):
        case["check"](_Recording(bad, clk_hz, t_end, q))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_xy2_100_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py (60 MHz)
    and the bench (50 MHz, slowed clock) run it."""
    case = rtl_case(clk_hz)
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
