"""Judge for catalogue protocol 19, `ir_rc5`: Keyer as a Philips RC-5
infrared remote control, giving the demodulated line an IR receiver module
puts out (active low: low while the 36 kHz burst is on).

The firmware (ir_rc5.s, TASK.md) takes frames from thread 0's inbox, two
bytes each (toggle and address, then command), sends each as one standard
RC-5 frame on uo5 and pushes the command byte to the outbox when the frame
is over. sigrok's `ir_rc5` decoder (polarity active-low, protocol standard)
must read every frame back. Facts: facts.md (K19.*).

What the decoder does not check, and test_ir_rc5_timing does: the half-bit
(888.9 us, the decoder takes 445 to 1335 us), the place of every edge on
the half-bit grid of its frame, the frame repetition time of 64 bit times,
the polarity and idle level (the decoder reads an inverted line the same:
test_ir_rc5_selfcheck_model shows it), the outbox byte and when it comes.
"""

import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ir_rc5.s"
IR = 21                     # uo5 (bench set, F-007)
HALF_HZ = 1125              # one half-bit is 1/1125 s = 32 periods of 36 kHz (K19.3, K19.3a)
TOL = 0.01                  # judge's tolerance on every interval (not a figure of the standard)
REPEAT_BITS = 64            # frame start to frame start (K19.4)
RTL_CLK_HZ = 250_000        # the nightly RTL run and the bench (F-005): wire timing unchanged
STACK = ["ir_rc5:ir=ir:polarity=active-low:protocol=standard"]


def frames():
    """Four frames (toggle, address, command), random with a fixed seed; the
    seed is one where both toggle values and both last-bit values occur."""
    rng = random.Random(1)
    return [(rng.randrange(2), rng.randrange(32), rng.randrange(64)) for _ in range(4)]


def host_bytes(fr):
    out = []
    for t, a, c in fr:
        out += [(t << 5) | a, c]
    return out


def half(clk_hz):
    """The exact half-bit in cycles (a float)."""
    return clk_hz / HALF_HZ


def frame_levels(t, a, c):
    """The 28 half-bit levels of a frame on the active-low line: a 1 is high
    then low, a 0 low then high (K19.2)."""
    bits = [1, 1, t] + [(a >> (4 - i)) & 1 for i in range(5)] + [(c >> (5 - i)) & 1 for i in range(6)]
    lv = []
    for b in bits:
        lv += [1, 0] if b else [0, 1]
    return lv


def frame_edges(t, a, c):
    """[(half-bits after the S1 mid-bit edge, level)]: every edge of a frame,
    the first being S1's falling mid-bit edge, the last the return to idle."""
    lv = frame_levels(t, a, c) + [1]
    return [(j - 1, lv[j]) for j in range(1, len(lv)) if lv[j] != lv[j - 1]]


def model_edges(fr, clk_hz, scale=1.0, gap_bits=REPEAT_BITS, rise=10):
    """The judge's own waveform: low from reset, high after `rise` cycles,
    the first frame's S1 mid edge two bit times in, then one frame every
    `gap_bits` bit times. `scale` stretches every half-bit."""
    h = half(clk_hz) * scale
    edges = [(0, 0), (rise, 1)]
    s1 = 4 * half(clk_hz)
    for k, f in enumerate(fr):
        m = s1 + k * gap_bits * 2 * half(clk_hz)
        for n, v in frame_edges(*f):
            edges.append((int(round(m + n * h)), v))
    return edges, edges[-1][0] + int(4 * half(clk_hz))


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """([(s1, s2, toggle, address, command)], bit count, problems): what
    sigrok's ir_rc5 reads. The decoder has no warning or error annotation;
    a frame it cannot read gives no annotation, so problems lists fields
    that come out of order or are malformed."""
    anns = pj.decode(vcd, STACK)
    got, problems, cur = [], [], None
    for a in anns:
        if a.row != "Fields":
            continue
        m = re.match(r"(Startbit1|Startbit2|Togglebit|Address|Command): (\d+)", a.text)
        if not m:
            problems.append(a)
            continue
        k, v = m.group(1), int(m.group(2))
        if k == "Startbit1":
            cur = {"Startbit1": v}
            got.append(cur)
        elif cur is None or k in cur:
            problems.append(a)
        else:
            cur[k] = v
    out = []
    for d in got:
        if len(d) != 5:
            problems.append(d)
            continue
        out.append((d["Startbit1"], d["Startbit2"], d["Togglebit"], d["Address"], d["Command"]))
    bits = len([a for a in anns if a.row == "Bits"])
    return out, bits, problems


def assert_decodes(vcd, fr):
    got, bits, problems = decoded(vcd)
    want = [(1, 1, t, a, c) for t, a, c in fr]
    assert not problems, problems[:5]
    assert got == want, "sent (S1, S2, T, A, C) %s, sigrok read %s" % (want, got)
    assert bits == 14 * len(fr), "%d bit annotations for %d frames" % (bits, len(fr))


def timing_problems(edges, fr, clk_hz, out=None, out_at=None, t_end=None):
    """Everything the decoder does not check, on an edge list [(cycle,
    level)] that starts at the run's cycle 0. Returns a list of problems."""
    h = half(clk_hz)
    p = []

    def near(got, n):                 # n half-bits, TOL of it plus 2 cycles
        return abs(got - n * h) <= TOL * n * h + 2

    e = list(edges)
    i = 0
    while i < len(e) and e[i][1] == 0:
        i += 1
    if i == len(e):
        return ["the line never goes high (idle)"]
    if e[i][0] > clk_hz * 100e-6:
        p.append("the line goes high (idle) at %.1f us, after 100 us" % (e[i][0] * 1e6 / clk_hz))
    i += 1
    s1 = []
    for k, f in enumerate(fr):
        want = frame_edges(*f)
        got = e[i:i + len(want)]
        if len(got) < len(want):
            p.append("frame %d: %d edges, %d expected" % (k, len(got), len(want)))
            return p
        m = got[0][0]
        s1.append(m)
        for (n, v), (c, lv) in zip(want, got):
            if lv != v or not near(c - m, n):
                p.append("frame %d: edge to %d at %.1f us after S1's mid edge, expected the edge to %d at %.1f us"
                         % (k, lv, (c - m) * 1e6 / clk_hz, v, n * h * 1e6 / clk_hz))
                return p
        if out_at is not None:
            end = max(got[-1][0], m + (1 - TOL) * 27 * h)
            if k >= len(out_at):
                p.append("frame %d: no outbox byte" % k)
            elif not end <= out_at[k] <= m + (1 + TOL) * 29 * h:
                p.append("frame %d: outbox byte at %.1f us after S1's mid edge, expected %.1f to %.1f us"
                         % (k, (out_at[k] - m) * 1e6 / clk_hz, (end - m) * 1e6 / clk_hz,
                            (1 + TOL) * 29 * h * 1e6 / clk_hz))
        i += len(want)
    if i < len(e):
        p.append("%d edges after the last frame, the first at %d" % (len(e) - i, e[i][0]))
    if s1 and s1[0] > 4 * h + clk_hz * 100e-6:
        p.append("the first frame's S1 mid edge at %.1f us, later than two bit times"
                 % (s1[0] * 1e6 / clk_hz))
    for k in range(1, len(s1)):
        if not near(s1[k] - s1[k - 1], 2 * REPEAT_BITS):
            p.append("frames %d and %d start %.3f ms apart, expected %.3f ms (64 bit times)"
                     % (k - 1, k, (s1[k] - s1[k - 1]) * 1e3 / clk_hz, 2 * REPEAT_BITS * h * 1e3 / clk_hz))
    if out is not None and list(out) != [c for _, _, c in fr]:
        p.append("outbox %s, expected the command bytes %s" % (list(out), [c for _, _, c in fr]))
    return p


def first_s1(edges):
    """The cycle of the first falling edge after the line has been high."""
    high = False
    for c, v in edges:
        if v:
            high = True
        elif high:
            return c
    raise AssertionError("no falling edge after the line went high")


# ---------------------------------------------------------------- running

_runs = {}


def need_fw(path=None):
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet (write it, or set KEYER_FW_DIR to its folder)" % path)
    return path


def budget(clk_hz, n):
    """Cycles for n frames: the first S1 mid edge within two bit times, then
    64 bit times a frame, the last frame's 14 bits and its outbox byte."""
    bit = 2 * half(clk_hz)
    return int(bit * (2 + (1 + TOL) * (REPEAT_BITS * (n - 1) + 15))) + 1000


def run_fw(clk_hz, path=None, fr=None):
    """Run the firmware with the frames' bytes in thread 0's inbox until the
    last outbox byte (or the budget), then one bit time more. Cached."""
    fr = fr or frames()
    path = need_fw(path)
    key = (path, clk_hz, tuple(fr))
    if key not in _runs:
        rig = pj.Rig(path, clk_hz)
        rig.send(host_bytes(fr))
        done = rig.run(until=lambda r: len(r.out[0]) >= len(fr), limit=budget(clk_hz, len(fr)))
        if done:
            rig.run(cycles=int(2 * half(clk_hz)))
        _runs[key] = rig
    return _runs[key], fr


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_ir_rc5_fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ir_rc5_decodes(clk_hz, tmp_path):
    rig, fr = run_fw(clk_hz)
    assert_decodes(rig.vcd(tmp_path / "ir.vcd", {"ir": IR}), fr)


def test_ir_rc5_timing():
    clk = pj.CLOCKS[0]
    rig, fr = run_fw(clk)
    p = timing_problems(rig.edges(IR), fr, clk, rig.out[0], rig.out_at[0])
    assert not p, p


@pj.need_sigrok()
def test_ir_rc5_broken(tmp_path):
    """The first frame's address MSB (bit 3) inverted, a whole bit: still
    valid biphase, so the decoder reads a different address."""
    clk = pj.CLOCKS[0]
    rig, fr = run_fw(clk)
    e = rig.edges(IR)
    m = first_s1(e)
    h = half(clk)
    broken = pj.invert(e, int(m + 5 * h), int(m + 7 * h))
    got, _, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"ir": IR}, edges={"ir": broken}))
    assert got != [(1, 1, t, a, c) for t, a, c in fr]


@pj.need_sigrok()
def test_ir_rc5_selfcheck_model(tmp_path):
    fr = frames()
    assert {t for t, _, _ in fr} == {0, 1} and {c & 1 for _, _, c in fr} == {0, 1}
    for clk in pj.CLOCKS + (RTL_CLK_HZ,):
        edges, t_end = model_edges(fr, clk)
        assert_decodes(pj.write_vcd(tmp_path / "m.vcd", clk, {"ir": edges}, t_end), fr)
        assert not timing_problems(edges, fr, clk, [c for _, _, c in fr], None)
    clk = pj.CLOCKS[0]
    edges, t_end = model_edges(fr, clk)
    # at the judge's limits: every half-bit 1% long or short still decodes
    # and passes; 3% fails the timing check (the decoder takes up to 50%)
    for s in (1 - TOL * 0.9, 1 + TOL * 0.9):
        e2, t2 = model_edges(fr, clk, scale=s)
        assert_decodes(pj.write_vcd(tmp_path / "s.vcd", clk, {"ir": e2}, t2), fr)
        assert not timing_problems(e2, fr, clk)
    for s in (0.97, 1.03):
        assert timing_problems(model_edges(fr, clk, scale=s)[0], fr, clk)
    # frames 60 bit times apart decode but fail the repetition time
    e3, t3 = model_edges(fr, clk, gap_bits=60)
    assert_decodes(pj.write_vcd(tmp_path / "g.vcd", clk, {"ir": e3}, t3), fr)
    assert timing_problems(e3, fr, clk)
    # the inverted line (active high) decodes the same: the decoder takes
    # the first edge of either direction as S1's mid edge and reads the rest
    # from edge spacing alone, so the polarity is the timing check's to judge
    inv = pj.invert(edges, 0, t_end)
    assert_decodes(pj.write_vcd(tmp_path / "i.vcd", clk, {"ir": inv}, t_end), fr)
    assert timing_problems(inv, fr, clk)
    # the broken copy test_ir_rc5_broken makes
    m = first_s1(edges)
    h = half(clk)
    broken = pj.invert(edges, int(m + 5 * h), int(m + 7 * h))
    got, _, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"ir": broken}, t_end))
    assert got != [(1, 1, t, a, c) for t, a, c in fr]
    assert timing_problems(broken, fr, clk)


@pj.need_sigrok()
def test_ir_rc5_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    fr = frames()[:1]
    rig, _ = run_fw(pj.CLOCKS[0], str(null), fr)
    got, _, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"ir": IR}))
    assert got != [(1, 1, t, a, c) for t, a, c in fr]
    assert timing_problems(rig.edges(IR), fr, pj.CLOCKS[0], rig.out[0], rig.out_at[0])


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py): one frame, toggle 1, address 5,
    command 53. RC-5 is slow, so the case runs at RTL_CLK_HZ at most; the
    wire timing is the same at any clock. check() reads only the recording
    and rig.ns/cycles/clk_hz, so it also judges an AD3 capture."""
    clk = min(int(clk_hz), RTL_CLK_HZ)
    fr = [(1, 5, 53)]

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            assert_decodes(rig.vcd(os.path.join(d, "rtl.vcd"), {"ir": IR}), fr)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(fr), models=[],
                cycles=budget(clk, 1), pins={"ir": IR}, check=check)


@pj.need_sigrok()
def test_ir_rc5_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
