"""Judge for T2-16, `adf435x` (docs/catalogue.md, tier 2): Keyer is the SPI
master that programs an Analog Devices ADF4350/ADF4351 wideband synthesizer
over its 3-wire interface (CLK, DATA, LE). The synthesizer only listens, so
there is no line model: the judge records the three outputs and hands them
to sigrok's `spi` decoder with the `adf435x` decoder stacked on it.

Host interface: the host puts register words in thread 0's inbox, four bytes
per word, most significant byte first; the firmware shifts each word out MSB
first (32 rising CLK edges, mode 0) and then pulses LE high to latch it.
Nothing is expected in the outbox.

Sources (facts.md): KT16.1 to KT16.16, ADF4350 Rev. B and ADF4351 Rev. B data
sheets; the timing limits below widen the data sheet's nanosecond minimums
to microseconds so that the FPGA bench's 1 MS/s analyser sees every edge in
its own sample (TASK.md says why).
"""

import bisect
import math
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "adf435x.s"
CLK, DATA, LE = 21, 22, 23                 # uo5, uo6, uo7
PINS = {"clk": CLK, "data": DATA, "le": LE}
STACK = ["spi:clk=clk:mosi=data:cs=le:cs_polarity=active-low:cpol=0:cpha=0:"
         "bitorder=msb-first:wordsize=8", "adf435x"]

# Timing (TASK.md "Timing"), in ns. The data sheet's minimums (KT16.6) are
# t4 = t5 = 25, t2 = t3 = 10, t6 = 10, t1 = 20, t7 = 20.
HALF_MIN_NS = 2000          # CLK high and CLK low, each (so CLK <= 250 kHz)
MODEL_HALF_NS = 2500        # the judge's own waveform: 200 kHz
DATA_GUARD_NS = 1000        # no DATA edge this close to a rising CLK edge
LE_HIGH_MIN_NS = 2000       # LE pulse width
LE_GUARD_NS = 1000          # CLK low and still this long around an LE pulse
START_NS = 50_000           # run length: START_NS + WORD_NS per word
WORD_NS = 200_000


# ---------------------------------------------------------------- content

def _tab(*t):
    return lambda v: t[v]


_EN = _tab("Disabled", "Enabled")


def _power(v):
    return "%+ddBm" % (-4, -1, 2, 5)[v]


# What sigrok's adf435x prints for each field (offset, width, name, text):
# the data sheets' register maps (KT16.8) in the decoder's wording.
FIELDS = {
    0: ((3, 12, "FRAC", str), (15, 16, "INT", str)),
    1: ((3, 12, "MOD", str), (15, 12, "Phase", str),
        (27, 1, "Prescalar", _tab("4/5", "8/9")), (28, 1, "Phase Adjust", _tab("Off", "On"))),
    2: ((3, 1, "Counter Reset", _EN), (4, 1, "Charge Pump Three-State", _EN),
        (5, 1, "Power-Down", _EN), (6, 1, "PD Polarity", _tab("Negative", "Positive")),
        (7, 1, "LDP", _tab("10ns", "6ns")), (8, 1, "LDF", _tab("FRAC-N", "INT-N")),
        (9, 4, "Charge Pump Current Setting",
         lambda v: "%0.2fmA @ 5.1kΩ" % (0.31, 0.63, 0.94, 1.25, 1.56, 1.88, 2.19, 2.50,
                                            2.81, 3.13, 3.44, 3.75, 4.06, 4.38, 4.69, 5.00)[v]),
        (13, 1, "Double Buffer", _EN), (14, 10, "R Counter", str), (24, 1, "RDIV2", _EN),
        (25, 1, "Reference Doubler", _EN),
        (26, 3, "MUXOUT", _tab("Three-State Output", "DVdd", "DGND", "R Counter Output",
                               "N Divider Output", "Analog Lock Detect",
                               "Digital Lock Detect", "Reserved")),
        (29, 2, "Low Noise and Low Spur Modes",
         _tab("Low Noise Mode", "Reserved", "Reserved", "Low Spur Mode"))),
    3: ((3, 12, "Clock Divider", str),
        (15, 2, "Clock Divider Mode", _tab("Clock Divider Off", "Fast Lock Enable",
                                           "Resync Enable", "Reserved")),
        (18, 1, "CSR Enable", _EN), (21, 1, "Charge Cancellation", _EN),
        (22, 1, "ABP", _tab("6ns (FRAC-N)", "3ns (INT-N)")),
        (23, 1, "Band Select Clock Mode", _tab("Low", "High"))),
    4: ((3, 2, "Output Power", _power), (5, 1, "Output Enable", _EN),
        (6, 2, "AUX Output Power", _power),
        (8, 1, "AUX Output Select", _tab("Divided Output", "Fundamental")),
        (9, 1, "AUX Output Enable", _EN), (10, 1, "MTLD", _EN),
        (11, 1, "VCO Power-Down", lambda v: "VCO Powered %s" % ("Down" if v else "Up")),
        (12, 8, "Band Select Clock Divider", str),
        (20, 3, "RF Divider Select", lambda v: "÷%d" % (2 ** v)),
        (23, 1, "Feedback Select", _tab("Divided", "Fundamental"))),
    5: ((22, 2, "LD Pin Mode", _tab("Low", "Digital Lock Detect", "Low", "High")),),
}
FIXED = {5: 3 << 19}                  # R5 DB20:DB19 = 11 (KT16.8); other reserved bits 0
RESERVED_CODES = ((2, 29, 2, (1, 2)), (2, 26, 3, (7,)), (3, 15, 2, (3,)))   # KT16.9: (reg, off, width, codes)


def field(word, off, width):
    return (word >> off) & ((1 << width) - 1)


def expected_texts(word):
    """The adf435x 'Register writes' texts for one word, sorted."""
    reg = word & 7
    out = ["Register: %d" % reg]
    for off, width, name, fmt in FIELDS.get(reg, ()):
        out.append("%s: %s" % (name, fmt(field(word, off, width))))
    return tuple(sorted(out))


def make_word(rng, reg):
    """A legal register word: random fields, reserved bits as the register
    maps fix them, no reserved code, R counter not 0 (KT16.9), INT at least
    23 (KT16.10)."""
    while True:
        w = reg | FIXED.get(reg, 0)
        for off, width, _, _ in FIELDS[reg]:
            w |= rng.randrange(1 << width) << off
        if reg == 0 and field(w, 15, 16) < 23:
            continue
        if reg == 2 and field(w, 14, 10) == 0:          # R counter 1 to 1023
            continue
        if any(r == reg and field(w, off, width) in bad
               for r, off, width, bad in RESERVED_CODES):
            continue
        return w


def messages():
    """The decode run: the initialisation sequence R5 to R0 (KT16.11), then
    three updates, each from a random register down to R0."""
    rng = random.Random(16)
    msgs = [[make_word(rng, r) for r in range(5, -1, -1)]]
    for _ in range(3):
        top = rng.randrange(6)
        msgs.append([make_word(rng, r) for r in range(top, -1, -1)])
    return msgs


def to_bytes(words):
    return b"".join(w.to_bytes(4, "big") for w in words)


def run_cycles(clk_hz, n_words):
    return int(math.ceil((START_NS + WORD_NS * n_words) * clk_hz / 1e9))


def ncyc(ns, clk_hz):
    """The fewest whole cycles that last at least ns."""
    return int(math.ceil(ns * clk_hz / 1e9 - 1e-6))


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """([(transfer bytes as hex, sorted adf435x texts)], problems): what the
    two decoders read, one entry per LE pulse, and every warning."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row in ("Warnings", "Other") or "arning" in a.row
                or "rror" in a.text or "Not Allowed" in a.text]
    xfers = [a for a in anns if a.pd.startswith("spi") and a.row == "MOSI transfers"]
    regs = [a for a in anns if a.pd.startswith("adf435x") and a.row == "Register writes"]
    got = []
    for x in xfers:
        inside = [a.text for a in regs if x.start <= a.start <= x.end]
        got.append((x.text, tuple(sorted(inside))))
    return got, problems


def expected(words):
    return [(" ".join("%02X" % b for b in w.to_bytes(4, "big")), expected_texts(w))
            for w in words]


def diff(got, want):
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            return "word %d: sent %s, sigrok read %s" % (i, w, g)
    return "sent %d words, sigrok read %d" % (len(want), len(got))


# ---------------------------------------------------------------- timing

def timing_faults(sig, clk_hz, t_end):
    """The rules of TASK.md "Timing" on {"clk", "data", "le": [(cycle,
    level)]}. Returns (faults, LE pulses)."""
    us = lambda c: c * 1e6 / clk_hz          # noqa: E731
    ck, da, le = sig["clk"], sig["data"], sig["le"]
    half, guard = ncyc(HALF_MIN_NS, clk_hz), ncyc(DATA_GUARD_NS, clk_hz)
    le_high, le_guard = ncyc(LE_HIGH_MIN_NS, clk_hz), ncyc(LE_GUARD_NS, clk_hz)
    f = []
    if ck[0][1] or le[0][1]:
        f.append("CLK or LE high at reset")
    ce = ck[1:]
    for (c0, v), (c1, _) in zip(ce, ce[1:]):
        if c1 - c0 < half:
            f.append("CLK %s for %d cycles (%.3f us) at %.1f us" % ("high" if v else "low", c1 - c0,
                                                                   us(c1 - c0), us(c0)))
    if ck[-1][1]:
        f.append("CLK still high at the end of the run")
    rises = [c for c, v in ce if v]
    dedges = [c for c, _ in da[1:]]
    for r in rises:
        i = bisect.bisect_left(dedges, r - guard + 1)
        if i < len(dedges) and dedges[i] < r + guard:
            f.append("DATA edge %+d cycles from the rising CLK edge at %.1f us"
                     % (dedges[i] - r, us(r)))
    le_e = le[1:]
    pulses = []
    for (c0, v), nxt in zip(le_e, le_e[1:] + [None]):
        if v == 1:
            if nxt is None:
                f.append("LE still high at the end of the run (rose at %.1f us)" % us(c0))
            else:
                pulses.append((c0, nxt[0]))
    cedges = [c for c, _ in ce]

    def clk_at(c):
        i = bisect.bisect_right(cedges, c) - 1
        return ce[i][1] if i >= 0 else ck[0][1]

    prev = -1
    for r, fl in pulses:
        if fl - r < le_high:
            f.append("LE high for %d cycles at %.1f us" % (fl - r, us(r)))
        lo, hi = r - le_guard, fl + le_guard
        i = bisect.bisect_right(cedges, lo)
        if clk_at(lo) or (i < len(cedges) and cedges[i] < hi):
            f.append("CLK not low and still from %.1f us before to %.1f us after the LE pulse at %.1f us"
                     % (LE_GUARD_NS / 1e3, LE_GUARD_NS / 1e3, us(r)))
        n = sum(1 for c in rises if prev < c < r)
        if n != 32:
            f.append("%d rising CLK edges before the LE pulse at %.1f us, not 32" % (n, us(r)))
        prev = fl
    n = sum(1 for c in rises if c > prev)
    if n:
        f.append("%d rising CLK edges after the last LE pulse" % n)
    return f, pulses


def sig_of(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


# ---------------------------------------------------------------- the judge's waveform

def model_edges(words, clk_hz, half_ns=MODEL_HALF_NS, le_first=False):
    """Mode 0, MSB first, DATA set half a period before each rising CLK edge,
    LE pulsed one half period after the 32nd bit's falling edge. le_first:
    raise LE before the first word (the decoder's frame error)."""
    h = ncyc(half_ns, clk_hz)
    sig = {"clk": [(0, 0)], "data": [(0, 0)], "le": [(0, 0)]}

    def put(n, v, t):
        if sig[n][-1][1] != v:
            sig[n].append((t, v))

    t = ncyc(10_000, clk_hz)
    if le_first:
        put("le", 1, t)
        t += h
        put("le", 0, t)
        t += h
    for w in words:
        for i in range(31, -1, -1):
            put("data", (w >> i) & 1, t)
            t += h
            put("clk", 1, t)
            t += h
            put("clk", 0, t)
        t += h
        put("le", 1, t)
        t += h
        put("le", 0, t)
        t += h
    return sig, max(t + h, run_cycles(clk_hz, len(words)))


def nth_rise(sig, word, bit):
    """The cycle of the rising CLK edge that clocks DB`bit` of word `word`."""
    rises = [c for c, v in sig["clk"][1:] if v]
    return rises[32 * word + (31 - bit)]


def broken(sig, clk_hz, word=0, bit=23):
    """DATA inverted for 1 us around the edge that clocks DB`bit`: R5's LD Pin
    Mode in the first word of the decode run."""
    r = nth_rise(sig, word, bit)
    d = ncyc(500, clk_hz)
    out = dict(sig)
    out["data"] = pj.invert(sig["data"], r - d, r + d)
    return out


# ---------------------------------------------------------------- the firmware

def fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist: the firmware has not been written yet" % path
    return path


def run_fw(clk_hz, path=None, words=None):
    words = words if words is not None else [w for m in messages() for w in m]
    rig = pj.Rig(path or fw(), clk_hz)
    rig.send(to_bytes(words))
    rig.run(cycles=run_cycles(clk_hz, len(words)))
    return rig, words


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adf435x_fits(clk_hz):
    path = fw()
    with open(path) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M), \
            ".equ CLK_HZ, 60000000 missing"
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    p = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(pj.__file__)),
                                                     "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    for rep in (report, p.stdout + p.stderr):
        bad = [ln for ln in rep.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
        assert not bad, bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adf435x_decodes(clk_hz, tmp_path):
    rig, words = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "fw.vcd", PINS))
    assert not problems, problems[:5]
    want = expected(words)
    assert got == want, diff(got, want)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_adf435x_timing(clk_hz):
    rig, words = run_fw(clk_hz)
    faults, pulses = timing_faults(sig_of(rig), clk_hz, rig.cycle)
    assert not faults, faults[:10]
    assert len(pulses) == len(words), "%d LE pulses for %d words" % (len(pulses), len(words))


@pj.need_sigrok()
def test_adf435x_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, words = run_fw(clk)
    sig = broken(sig_of(rig), clk)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges=sig))
    assert got != expected(words)


@pj.need_sigrok()
def test_adf435x_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    words = [w for m in messages() for w in m]
    sig, t_end = model_edges(words, clk)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end))
    assert not problems, problems[:5]
    assert got == expected(words), diff(got, expected(words))
    faults, pulses = timing_faults(sig, clk, t_end)
    assert not faults and len(pulses) == len(words), faults[:5]
    # A flipped bit decodes to something else.
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken(sig, clk), t_end))
    assert got != expected(words)
    # The flipped bit also breaks the DATA guard around its CLK edge.
    assert timing_faults(broken(sig, clk), clk, t_end)[0]
    # A clock faster than 250 kHz fails the timing check.
    fast, t_fast = model_edges(words, clk, half_ns=1900)
    assert any("CLK" in x for x in timing_faults(fast, clk, t_fast)[0])
    # LE raised before the first word: the decoder reports a frame error
    # (TASK.md, "Start").
    early, t_early = model_edges(words[:1], clk, le_first=True)
    _, problems = decoded(pj.write_vcd(tmp_path / "me.vcd", clk, early, t_early))
    assert any("Frame error" in a.text for a in problems), problems


@pj.need_sigrok()
def test_adf435x_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, words = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expected(words)


# ---------------------------------------------------------------- RTL and bench

# R2, R1, R0 of the ADF4351 data sheet's worked example (KT16.14): R = 1,
# digital lock detect on MUXOUT, 2.50 mA; MOD = 25, phase 1, prescaler 8/9;
# INT = 422, FRAC = 13.
RTL_WORDS = (0x18004E42, 0x080080C9, 0x00D30068)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's 50 MHz with the AD3 at 1 MS/s):
    three register writes, 12 bytes. check() decodes the recording only; the
    timing rules are judged on the golden model, not on a 1 us grid."""
    clk = int(clk_hz)
    words = list(RTL_WORDS)
    want = expected(words)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == want, diff(got, want)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(to_bytes(words)), models=[],
                cycles=run_cycles(clk, len(words)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_adf435x_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
