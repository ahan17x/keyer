"""Judge for catalogue protocol T2-53, `ltc242x` (TASK.md, facts.md).

Keyer is a Linear Technology LTC2422 two-channel 20-bit ADC in its
"internal serial clock, autostart conversion" mode (data sheet SKT53.1):
the converter drives all three lines itself, CS (held high during a
conversion, low while it shifts the result out), its own serial clock SCK
and the data SDO. The host gives each conversion result (22 bits: SIG, EXR
and the 20-bit code) through thread 0's inbox; the firmware adds EOC = 0 and
the channel bit, which alternates CH0, CH1, CH0, ... from reset.

The recording goes through sigrok's `spi` decoder (SCK, MISO = SDO, CS)
and the `ltc242x` decoder stacked on it; the channel row and voltage text
of each conversion must equal what the judge sent, with no warning.
Timing the decoders do not look at (TASK.md T1 to T9) is measured on the
edges.

A conversion takes at least 67.5 ms of CS high, so one frame is about
4.1 million cycles at 60 MHz (16 s on the golden model). The runs are
cached and shared by the tests. With firmware, the whole file should take
about 90 s (an estimate: the golden model runs about 250,000 cycles a
second, and the 60 MHz run of three messages is 12.6 million cycles).
"""

import functools
import math
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ltc242x.s"
CS, SCK, SDO = 4, 5, 6            # uio4, uio5, uio6 (bench set F-007; pull-ups)
PINS = {"cs": CS, "sck": SCK, "sdo": SDO}
STACK = ["spi:clk=sck:miso=sdo:cs=cs:cpol=1:cpha=1", "ltc242x"]
RTL_CLK_HZ = 1_000_000            # nightly RTL run (F-005): 70,000 cycles

# Timing, ns (TASK.md; facts.md KT53.n)
F_EOSC = 307_200                  # the emulated oscillator, the data sheet's maximum (KT53.14)
P_MIN = 8e9 / F_EOSC              # SCK period = 8 / fEOSC = 26041.7 ns (KT53.15)
P_MAX = 26_300.0                  # judge's window: fEOSC 304.2 to 307.2 kHz
HALF_MIN = 13_020.0               # half the shortest SCK period (KT53.23; and T8, the judge's)
T_CONV = 67.5e6                   # >= 20510 / fEOSC for every fEOSC in the window (KT53.17)
T1_MAX = T2_MAX = T3_MAX = 150.0  # CS fall -> SDO low Z, CS rise -> SDO high Z, CS fall -> SCK fall (KT53.18-20)
TKQ_MIN, TKQ_MAX = 15.0, 200.0    # SDO hold / valid after an SCK fall (KT53.21, KT53.22)
DUTY_MIN, DUTY_MAX = 0.45, 0.55   # internal SCK duty cycle (KT53.16)
RUN_NS = 70e6                     # run length per message (T9)
CODE_LO, CODE_HI = 0x1E0000, 0x31FFFF   # -1/8 VREF .. 9/8 VREF, data sheet Table 2 (KT53.26)
VREF = 1.5                        # the decoder's default `vref` option


# ---------------------------------------------------------------- content

CLASSES = [(0x200000, 0x2FFFFF),      # 0+ .. VREF: SIG 1, EXR 0
           (CODE_LO, 0x1FFFFF),        # -1/8 VREF .. -1 LSB: SIG 0, EXR 1
           (0x300000, CODE_HI)]        # VREF + 1 LSB .. 9/8 VREF: SIG 1, EXR 1


def messages(n, seed=53):
    """n conversion results: (22-bit code, the two ignored high bits of
    byte 0), taking the input ranges of Table 2 in turn."""
    rng = random.Random(seed)
    return [(rng.randint(*CLASSES[k % 3]), rng.randrange(4)) for k in range(n)]


def inbox(msgs):
    out = []
    for code, junk in msgs:
        out += [(junk << 6) | (code >> 16), (code >> 8) & 0xFF, code & 0xFF]
    return out


def word(code, k):
    """The 24 bits of frame k (0 from reset): EOC = 0, channel k & 1, code."""
    return ((k & 1) << 22) | code


def expect(msgs):
    """[(row, text)]: what the ltc242x decoder shows for these frames (its
    voltage formula and first text format, at vref 1.5)."""
    out = []
    for k, (code, _) in enumerate(msgs):
        v = -(2 ** 21 - (word(code, k) & 0x3FFFFF))
        out.append(("CH%d voltages" % (k & 1), "%.6fV" % ((v / 0xfffff) * VREF)))
    return out


def decoded(vcd):
    """([(row, text)] of the ltc242x layer, [problem annotations])."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row == "Other" or "arning" in a.row or "rror" in a.text
                or "arning" in a.text]
    got = [(a.row, a.text) for a in anns if a.pd.startswith("ltc242x")]
    return got, problems


# ---------------------------------------------------------------- runs

def run_cycles(clk_hz, n):
    return int(math.ceil(n * RUN_NS * clk_hz / 1e9))


def need_fw(path):
    if not os.path.exists(path):
        pytest.fail("firmware %s does not exist yet (the writer's ltc242x.s)" % path)


@functools.lru_cache(maxsize=None)
def _run(path, clk_hz, n):
    rig = pj.Rig(path, clk_hz)
    msgs = messages(n)
    rig.send(inbox(msgs))
    rig.run(cycles=run_cycles(clk_hz, n))
    return rig, msgs


def run_fw(clk_hz, n, path=None):
    path = path or pj.fw_path(FW)
    need_fw(path)
    return _run(path, clk_hz, n)


def rig_edges(rig):
    return {name: rig.edges(pin) for name, pin in PINS.items()}


RUNS = [(60_000_000, 3), (50_000_000, 1)]


# ---------------------------------------------------------------- timing

def timing_problems(E, clk_hz, n, t_end):
    """TASK.md T1 to T9 on {name: [(cycle, level)]}; [] when all hold."""
    ns = lambda c: c * 1e9 / clk_hz        # noqa: E731
    bad = []
    for name in PINS:
        if E[name][0][1] != 1:
            bad.append("T1: %s is low at reset" % name)
    cs = E["cs"][1:]
    falls = [c for c, v in cs if v == 0]
    rises = [c for c, v in cs if v == 1]
    if len(falls) != n or len(rises) != n:
        bad.append("T9: %d CS falls and %d CS rises in the run, %d frames expected" % (len(falls), len(rises), n))
        return bad
    frames = list(zip(falls, rises))
    sck = list(E["sck"][1:])
    sdo = list(E["sdo"][1:])
    used_sck, used_sdo = set(), set()
    prev_rise = 0
    for i, (f, r) in enumerate(frames):
        tag = "frame %d" % i
        gap = ns(f - prev_rise)
        if gap < T_CONV:
            bad.append("T2: %s: CS high %.3f ms before its fall (from %s), at least %.1f ms"
                       % (tag, gap / 1e6, "reset" if i == 0 else "the last frame", T_CONV / 1e6))
        prev_rise = r
        # SCK inside the frame (edges at the CS fall count as inside)
        nxt = frames[i + 1][0] if i + 1 < n else t_end + 1
        s = [(j, c, v) for j, (c, v) in enumerate(sck) if f <= c < nxt]
        if not s or s[0][2] != 0 or ns(s[0][1] - f) > T3_MAX:
            bad.append("T4: %s: SCK does not fall within %d ns of the CS fall" % (tag, T3_MAX))
            continue
        used_sck.add(s[0][0])
        body = s[1:48]
        sr = [c for j, c, v in body if v == 1]
        sf = [c for j, c, v in body if v == 0]
        if len(body) != 47 or len(sr) != 24 or any(c >= r for c in sr):
            bad.append("T6: %s: %d SCK rises before the CS rise, 24 expected" % (tag, len([c for c in sr if c < r])))
            continue
        used_sck.update(j for j, c, v in body)
        if ns(sr[0] - f) < HALF_MIN:
            bad.append("T5: %s: first SCK rise %.0f ns after the CS fall, at least %.0f"
                       % (tag, ns(sr[0] - f), HALF_MIN))
        for k in range(23):
            per, hi, lo = ns(sr[k + 1] - sr[k]), ns(sf[k] - sr[k]), ns(sr[k + 1] - sf[k])
            if not P_MIN <= per <= P_MAX:
                bad.append("T6: %s: SCK period %d is %.1f ns, %.1f to %.1f" % (tag, k + 1, per, P_MIN, P_MAX))
            if not (DUTY_MIN * per <= hi <= DUTY_MAX * per and DUTY_MIN * per <= lo <= DUTY_MAX * per):
                bad.append("T6: %s: SCK period %d high %.0f ns, low %.0f ns: duty outside 45-55%%"
                           % (tag, k + 1, hi, lo))
        last = sr[23]
        if ns(r - last) < HALF_MIN:
            bad.append("T8: %s: CS rises %.0f ns after the 24th SCK rise, at least %.0f"
                       % (tag, ns(r - last), HALF_MIN))
        # SDO
        d = [(j, c, v) for j, (c, v) in enumerate(sdo) if f <= c <= r + clk_hz * T2_MAX / 1e9]
        if not d or d[0][2] != 0 or ns(d[0][1] - f) > T1_MAX:
            bad.append("T4: %s: SDO does not fall (EOC = 0) within %d ns of the CS fall" % (tag, T1_MAX))
            continue
        used_sdo.add(d[0][0])
        phases = set()
        for j, c, v in d[1:]:
            if c > last:
                if v == 1 and ns(c - last) >= HALF_MIN and ns(c - r) <= T2_MAX:
                    used_sdo.add(j)
                continue
            used_sdo.add(j)
            ks = [k for k in range(23) if TKQ_MIN <= ns(c - sf[k]) <= TKQ_MAX]
            if not ks or ks[0] in phases:
                bad.append("T7: %s: SDO changes at %.0f ns into the frame, not once 15-200 ns after an SCK fall"
                           % (tag, ns(c - f)))
            else:
                phases.add(ks[0])
    for j, (c, v) in enumerate(sck):
        if j not in used_sck:
            bad.append("T1/T3/T8: SCK edge to %d at %.3f us outside a frame's 24 clocks" % (v, ns(c) / 1e3))
    for j, (c, v) in enumerate(sdo):
        if j not in used_sdo:
            bad.append("T1/T3/T8: SDO edge to %d at %.3f us outside the allowed places" % (v, ns(c) / 1e3))
    lvl = lambda e, t: [v for c, v in e if c <= t][-1]     # noqa: E731
    for f, r in frames:
        t = r + int(math.ceil(T2_MAX * clk_hz / 1e9))
        if t < t_end and lvl(E["sdo"], t) != 1:
            bad.append("T8: SDO is not high %d ns after the CS rise at %.3f us" % (T2_MAX, ns(r) / 1e3))
    return bad


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(msgs, clk_hz, kq_ns=40.0, start_ns=None):
    """A correct LTC2422 (autostart, internal SCK at fEOSC = 307.2 kHz):
    {name: edges}, t_end."""
    cyc = lambda t: int(math.ceil(t * clk_hz / 1e9))      # noqa: E731
    h = cyc(P_MIN / 2)
    kq = max(1, cyc(kq_ns))
    E = {n: [(0, 1)] for n in PINS}
    t = cyc(start_ns if start_ns is not None else T_CONV) + 10
    for k, (code, _) in enumerate(msgs):
        w = word(code, k)
        E["cs"].append((t, 0))
        E["sck"].append((t, 0))
        E["sdo"].append((t, 0))
        cur = 0
        c = t + h
        for i in range(24):
            E["sck"].append((c, 1))
            if i < 23:
                E["sck"].append((c + h, 0))
                b = (w >> (22 - i)) & 1
                if b != cur:
                    E["sdo"].append((c + h + kq, b))
                    cur = b
                c += 2 * h
        r = c + h
        E["cs"].append((r, 1))
        if cur == 0:
            E["sdo"].append((r, 1))
        t = r + cyc(T_CONV) + 10
    return E, run_cycles(clk_hz, len(msgs))


class ModelRig:
    """The judge's waveform offered as a recording (the part of the Rig
    interface a check reads), to try rtl_case's check without firmware."""

    def __init__(self, E, clk_hz, t_end):
        self.E, self.clk_hz, self.cycle = E, clk_hz, t_end

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def edges(self, pin):
        return self.E[{p: n for n, p in PINS.items()}[pin]]

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


def msgs_of(box):
    return [(((box[i] & 0x3F) << 16) | (box[i + 1] << 8) | box[i + 2], box[i] >> 6)
            for i in range(0, len(box), 3)]


def sck_falls(E, f):
    return [c for c, v in E["sck"] if v == 0 and c > f]


# ---------------------------------------------------------------- tests

FAULT_LINE = re.compile(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", re.M)


@pytest.mark.parametrize("clk_hz", [None] + list(pj.CLOCKS))
def test_ltc242x_fits(clk_hz):
    path = pj.fw_path(FW)
    need_fw(path)
    if clk_hz is None:          # as written: its own .equ CLK_HZ
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        ok, report = p.returncode == 0, (p.stdout + p.stderr).strip()
    else:
        _, _, words = pj.assemble(path, clk_hz)
        assert words <= 256, "%d words" % words
        ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not FAULT_LINE.search(report), "LATE, UNBOUNDED or LIMIT line (waived or not):\n" + report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,n", RUNS)
def test_ltc242x_decodes(clk_hz, n, tmp_path):
    rig, msgs = run_fw(clk_hz, n)
    got, problems = decoded(rig.vcd(tmp_path / "adc.vcd", PINS))
    assert not problems, problems[:5]
    assert got == expect(msgs), "sent %s, sigrok read %s" % (expect(msgs), got)


@pytest.mark.parametrize("clk_hz,n", RUNS)
def test_ltc242x_timing(clk_hz, n):
    rig, _ = run_fw(clk_hz, n)
    bad = timing_problems(rig_edges(rig), clk_hz, n, rig.cycle)
    assert not bad, "\n".join(bad[:12])


@pj.need_sigrok()
def test_ltc242x_broken(tmp_path):
    clk, n = RUNS[0]
    rig, msgs = run_fw(clk, n)
    E = rig_edges(rig)
    f0 = next(c for c, v in E["cs"][1:] if v == 0)
    sf = sck_falls(E, f0)
    assert len(sf) >= 11, "no frame to break"
    broken = pj.invert(E["sdo"], sf[9], sf[10])           # the bit latched at SCK rise 11 (bit 13)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sdo": broken}))
    assert got != expect(msgs)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ltc242x_selfcheck_model(clk_hz, tmp_path):
    msgs = messages(4, seed=7)
    E, t_end = model_edges(msgs, clk_hz)
    assert timing_problems(E, clk_hz, len(msgs), t_end) == []
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, E, t_end))
    assert not problems and got == expect(msgs), got
    # a data bit inverted: another voltage
    sf = sck_falls(E, E["cs"][1][0])
    b = dict(E, sdo=pj.invert(E["sdo"], sf[9], sf[10]))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, b, t_end))
    assert got != expect(msgs)
    # the timing check is not vacuous
    late, _ = model_edges(msgs, clk_hz, kq_ns=400.0)       # SDO 400 ns after SCK falls
    assert any(p.startswith("T7") for p in timing_problems(late, clk_hz, len(msgs), t_end))
    early, _ = model_edges(msgs, clk_hz, start_ns=1e6)      # first frame 1 ms after reset
    assert any(p.startswith("T2") for p in timing_problems(early, clk_hz, len(msgs), t_end))
    swapped = dict(E, sck=pj.invert(E["sck"], E["cs"][1][0], E["cs"][2][0]))
    assert timing_problems(swapped, clk_hz, len(msgs), t_end)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [RTL_CLK_HZ, 50_000_000])
def test_ltc242x_selfcheck_rtl_check(clk_hz):
    """rtl_case's check passes the judge's waveform of its message, at the
    RTL clock and the bench's, and fails a broken copy."""
    case = rtl_case(clk_hz)
    E, _ = model_edges(msgs_of(case["inbox"]), clk_hz)
    case["check"](ModelRig(E, clk_hz, case["cycles"]))
    sf = sck_falls(E, E["cs"][1][0])
    with pytest.raises(AssertionError):
        case["check"](ModelRig(dict(E, sdo=pj.invert(E["sdo"], sf[12], sf[13])), clk_hz, case["cycles"]))


@pj.need_sigrok()
def test_ltc242x_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs = run_fw(pj.CLOCKS[0], 1, str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expect(msgs)
    assert timing_problems(rig_edges(rig), pj.CLOCKS[0], 1, rig.cycle)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one
    conversion, CH0, in thread 0's inbox before the run. No line model:
    the converter drives all three lines."""
    clk = clk_hz
    msgs = [(0x2BEEF5, 2)]
    want = expect(msgs)

    def check(rig):
        if not pj.sigrok_ready() and not pj.REQUIRE:
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == want, "sent %s, sigrok read %s" % (want, got)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(msgs), models=[],
                cycles=run_cycles(clk, 1), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_ltc242x_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    need_fw(pj.fw_path(case["fw"]))
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
