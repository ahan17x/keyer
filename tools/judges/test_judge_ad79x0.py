"""Judge for T2-40 `ad79x0` (Analog Devices AD7910/AD7920), tier 2: Keyer
plays an AD7920, the 12-bit ADC, answering the conversions of an SPI
master this judge models on the pins.

The master (this file) drives CS (ui3) and SCLK (ui4): SCLK idles low,
16 cycles per conversion, the master reads SDATA on each rising edge (SPI
mode 0; the datasheet's slow-SCLK reading, KT40.9). The firmware drives
SDATA (uo5): four leading zeros, then the 12-bit code from the host, most
significant bit first (KT40.1), each bit put out after the SCLK falling
edge that clocks it out (KT40.6).

Decoded by sigrok's `spi` (cpol 0, cpha 0, 16-bit words, CS active low)
with `ad79x0` (vref 4.095 V) stacked on it; every conversion must read
"Normal Mode", the code's voltage and "Complete conversion", with no other
annotation of either decoder's mode, validation or warning rows. Facts:
facts.md (KT40.n), sheet: TASK.md.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ad79x0.s"
CS = 11                    # ui3, driven by the judge's master
SCLK = 12                  # ui4, driven by the judge's master
SDATA = 21                 # uo5, the firmware's SDATA
PINS = {"cs": CS, "sclk": SCLK, "sdata": SDATA}

VREF = "4.095"             # V; the AD7920's reference is its VDD (KT40.3), 2.35 to 5.25 V (KT40.2);
                           # 4.095 V makes the decoder's step (vref / 4095, KT40.16) 1 mV
SCLK_HZ = 1_000_000        # the judge's SCLK in the decode and timing runs (10 kHz to 5 MHz, KT40.5)
SLOW_SCLK_HZ = 20_000      # rtl_case: the RTL run and the bench (1 MS/s analyser)
RTL_CLK_HZ = 6_000_000     # the nightly RTL run's core clock (F-005: SCLK stays 20 kHz)
LEAD_NS = 20_000           # first CS fall after reset
GAP_PERIODS = 3            # CS high between conversions, in SCLK periods
CONV_PERIODS = 17 + GAP_PERIODS   # CS fall to the next CS fall
TAIL_PERIODS = 2           # the run ends this long after the last CS rise
DATA_MIN_NS = 7            # t7 at VDD > 3.6 V, SCLK falling edge to SDATA change, at least (KT40.7)
DATA_MAX_NS = 250          # the judge's limit for SDATA to settle after an SCLK fall (TASK.md)

STACK = ["spi:clk=sclk:miso=sdata:cs=cs:cs_polarity=active-low:cpol=0:cpha=0:"
         "bitorder=msb-first:wordsize=16", "ad79x0:vref=%s" % VREF]


# ---------------------------------------------------------------- content

def codes():
    """The conversion results of the decode runs: the ends of the range
    and random codes (4095 is excluded: sigrok's ad79x0 reads an all-ones
    result as a power-up cycle, TASK.md)."""
    rng = random.Random(40)
    return [0, 4094, 0x800, 0x7FF, 0x001, 0xAAA, 0x555] + [rng.randrange(4095) for _ in range(9)]


def inbox_bytes(cs, seed=41):
    """Two bytes per conversion, the high one first: bits 3:0 of the first
    are code bits 11:8, its bits 7:4 are random (the firmware ignores
    them), the second is code bits 7:0."""
    rng = random.Random(seed)
    out = []
    for c in cs:
        out += [(rng.randrange(16) << 4) | (c >> 8), c & 0xFF]
    return out


def volts(code):
    """The text ad79x0 writes for a 16-bit word with this 12-bit code: the
    decoder's own formula, data / 4095 * vref, as '%.6fV'."""
    return "%.6fV" % ((code / ((2 ** 12) - 1)) * float(VREF))


def expected(cs):
    return [("Normal Mode", volts(c), "Complete conversion") for c in cs]


# ---------------------------------------------------------------- the master

def period_ns(sclk_hz):
    return 1e9 / sclk_hz


def master_events(n, sclk_hz, lead_ns=LEAD_NS):
    """[(t_ns, pin, level)] of the judge's SPI master for n conversions:
    CS high from reset, SCLK low; per conversion CS falls, rising edge k
    (k = 1..16) at (k - 1/2) T, falling edge k at k T, CS rises at 17 T,
    the next CS fall 3 T later."""
    T = period_ns(sclk_hz)
    ev = [(0.0, CS, 1), (0.0, SCLK, 0)]
    for i in range(n):
        t0 = lead_ns + i * CONV_PERIODS * T
        ev.append((t0, CS, 0))
        for k in range(1, 17):
            ev.append((t0 + (k - 0.5) * T, SCLK, 1))
            ev.append((t0 + k * T, SCLK, 0))
        ev.append((t0 + 17 * T, CS, 1))
    return ev


def run_ns(n, sclk_hz, lead_ns=LEAD_NS):
    """How long a run of n conversions lasts: to TAIL_PERIODS after the
    last CS rise."""
    T = period_ns(sclk_hz)
    return lead_ns + (n - 1) * CONV_PERIODS * T + (17 + TAIL_PERIODS) * T


def master_model(n, sclk_hz, lead_ns=LEAD_NS):
    """A line model against the Rig interface (rig.cycle, rig.cycles,
    rig.set_ext): drives CS and SCLK per master_events."""
    state = {"ev": None, "i": 0}

    def model(rig):
        if state["ev"] is None:
            state["ev"] = sorted(((rig.cycles(t), j, p, v) for j, (t, p, v) in
                                  enumerate(master_events(n, sclk_hz, lead_ns))))
        ev = state["ev"]
        while state["i"] < len(ev) and ev[state["i"]][0] <= rig.cycle:
            _, _, p, v = ev[state["i"]]
            rig.set_ext(p, v)
            state["i"] += 1
    return model


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(cs, clk_hz, sclk_hz=SCLK_HZ, latency_ns=70):
    """The judge's waveform of an AD7920 answering the master: {name:
    edges} in cycles and the end cycle. SDATA changes latency_ns after
    each falling edge that clocks a new bit out."""
    cyc = lambda t: int(round(t * clk_hz / 1e9))  # noqa: E731
    T = period_ns(sclk_hz)
    lv = {CS: [(0, 0)], SCLK: [(0, 0)]}   # the ui pads are 0 at reset
    for t, p, v in sorted(master_events(len(cs), sclk_hz), key=lambda e: e[0]):
        c = cyc(t) + 1                    # as the Rig records a level set before a cycle
        if lv[p][-1][1] != v:
            lv[p].append((c, v))
    sd = [(0, 0)]
    for i, code in enumerate(cs):
        word = code & 0x0FFF
        t0 = LEAD_NS + i * CONV_PERIODS * T
        for k in range(1, 17):
            bit = (word >> (15 - k)) & 1 if k < 16 else 0
            c = cyc(t0 + k * T + latency_ns) + 1
            if sd[-1][1] != bit:
                sd.append((c, bit))
    edges = {"cs": lv[CS], "sclk": lv[SCLK], "sdata": sd}
    return edges, cyc(run_ns(len(cs), sclk_hz))


# ---------------------------------------------------------------- decoding

PROBLEM = re.compile(r"arning|rror|nvalid|ncomplete|Power|deasserted", re.I)


def decoded(vcd):
    """([(mode, voltage, validation)] per conversion, problems): what
    sigrok's spi + ad79x0 read, grouped by the conversion's start, and
    every warning, error, invalid, incomplete or power-mode annotation."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if PROBLEM.search(a.text) or PROBLEM.search(a.row)]
    convs = {}
    for a in anns:
        if not a.pd.startswith("ad79x0"):
            continue
        slot = convs.setdefault(round(a.start), {})
        if a.text.endswith("V") and re.match(r"^-?[0-9.]+V$", a.text):
            slot["v"] = a.text
        elif "onversion" in a.text or "nvalid" in a.text or a.text in ("C", "I", "N/A"):
            slot["val"] = a.text
        else:
            slot["mode"] = a.text
    got = [(s.get("mode"), s.get("v"), s.get("val")) for _, s in sorted(convs.items())]
    return got, problems


def describe(got, want):
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            return "conversion %d: sent %s, sigrok read %s" % (i, w, g)
    return "%d conversions sent, sigrok read %d: %s" % (len(want), len(got), got[len(want):][:3])


# ---------------------------------------------------------------- timing

def falls(edges):
    return [c for c, v in edges[1:] if v == 0]


def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def timing_faults(edges, clk_hz, n):
    """The rules of TASK.md the decoder does not check, on edges in cycles:
    SDATA changes only while CS is low, between DATA_MIN_NS and DATA_MAX_NS
    after an SCLK falling edge that is the 4th to 16th of its conversion,
    at most once per falling edge; SDATA is 0 DATA_MAX_NS after the 16th
    falling edge (and from reset until the first change)."""
    lo = max(1, -(-DATA_MIN_NS * clk_hz // 1_000_000_000))
    hi = DATA_MAX_NS * clk_hz // 1_000_000_000
    cs, sclk, sd = edges["cs"], edges["sclk"], edges["sdata"]
    out = []
    if sd[0][1] != 0:
        out.append("SDATA is 1 at reset")
    # conversions: [CS fall, CS rise)
    convs = []
    for c, v in cs[1:]:
        if v == 0:
            convs.append([c, None])
        elif convs and convs[-1][1] is None:
            convs[-1][1] = c
    if len(convs) != n:
        out.append("%d conversions on CS, %d expected" % (len(convs), n))
    sf = falls(sclk)
    used = set()
    for c, v in sd[1:]:
        conv = next((x for x in convs if x[0] <= c and (x[1] is None or c < x[1])), None)
        if conv is None:
            out.append("SDATA changes to %d at cycle %d while CS is high" % (v, c))
            continue
        inside = [f for f in sf if conv[0] <= f and (conv[1] is None or f < conv[1])]
        before = [f for f in inside if f < c]
        if not before:
            out.append("SDATA changes at cycle %d before the conversion's first SCLK fall" % c)
            continue
        f, k = before[-1], len(before)
        if not 4 <= k <= 16:
            out.append("SDATA changes at cycle %d after SCLK falling edge %d (only edges 4 to 16 move it)" % (c, k))
        if not lo <= c - f <= hi:
            out.append("SDATA changes %d cycles after SCLK falling edge %d at cycle %d (allowed %d to %d)"
                       % (c - f, k, f, lo, hi))
        if f in used:
            out.append("SDATA changes twice after SCLK falling edge %d at cycle %d" % (k, f))
        used.add(f)
    for conv in convs:
        inside = [f for f in sf if conv[0] <= f and (conv[1] is None or f < conv[1])]
        if len(inside) >= 16 and level_at(sd, inside[15] + hi) != 0:
            out.append("SDATA is not 0 %d cycles after the 16th SCLK fall at cycle %d" % (hi, inside[15]))
    return out


# ---------------------------------------------------------------- runs

def run_fw(clk_hz, cs=None, path=None, sclk_hz=SCLK_HZ, host_gap=pj.HOST_GAP):
    cs = codes() if cs is None else cs
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, host_gap=host_gap)
    rig.send(inbox_bytes(cs))
    rig.add(master_model(len(cs), sclk_hz))
    rig.run(cycles=rig.cycles(run_ns(len(cs), sclk_hz)))
    return rig, cs


def fw_edges(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet: the firmware is the writer's hand-in (TASK.md)" % pj.fw_path(FW))


def timing_report(path, clk_hz):
    """keyerasm --check-timing with -D CLK_HZ=clk_hz, or with no -D when
    clk_hz is None: (passed, text)."""
    if clk_hz is not None:
        return pj.check_timing(path, clk_hz)
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ad79x0_fits(clk_hz):
    need_fw()
    _, syms, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    with open(pj.fw_path(FW)) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M), \
            "the firmware must define .equ CLK_HZ, 60000000"
    for clk in (clk_hz, None):
        ok, report = timing_report(pj.fw_path(FW), clk)
        assert ok, report
        bad = [ln for ln in report.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
        assert not bad, "check-timing lines the CI refuses, waived or not:\n" + "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ad79x0_decodes(clk_hz, tmp_path):
    need_fw()
    rig, cs = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "a.vcd", PINS))
    assert not problems, problems[:5]
    assert got == expected(cs), describe(got, expected(cs))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ad79x0_timing(clk_hz):
    need_fw()
    rig, cs = run_fw(clk_hz)
    bad = timing_faults(fw_edges(rig), clk_hz, len(cs))
    assert not bad, "\n".join(bad[:10])


def broken_copy(edges, clk_hz, sclk_hz=SCLK_HZ):
    """SDATA inverted for half an SCLK period around the rising edge that
    reads DB11 (edge 5) of the first conversion."""
    T = period_ns(sclk_hz)
    t = LEAD_NS + 4.5 * T
    c0 = int(round((t - T / 4) * clk_hz / 1e9))
    c1 = int(round((t + T / 4) * clk_hz / 1e9))
    return pj.invert(edges["sdata"], c0, c1)


@pj.need_sigrok()
def test_ad79x0_broken(tmp_path):
    need_fw()
    clk = pj.CLOCKS[0]
    rig, cs = run_fw(clk)
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges={"sdata": broken_copy(fw_edges(rig), clk)})
    got, _ = decoded(vcd)
    assert got != expected(cs)


@pj.need_sigrok()
def test_ad79x0_selfcheck_model(tmp_path):
    for clk in pj.CLOCKS:
        cs = codes()
        edges, t_end = model_edges(cs, clk)
        got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, edges, t_end))
        assert not problems, problems[:5]
        assert got == expected(cs), describe(got, expected(cs))
        assert not timing_faults(edges, clk, len(cs))
        broken = dict(edges, sdata=broken_copy(edges, clk))
        got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
        assert got != expected(cs)
    # a late SDATA (300 ns after the fall) and an early one fail the timing check
    late, _ = model_edges(cs, clk, latency_ns=300)
    assert timing_faults(late, clk, len(cs))
    early, _ = model_edges(cs, clk, latency_ns=-200)
    assert timing_faults(early, clk, len(cs))


def test_ad79x0_selfcheck_master(tmp_path):
    """The master model on the Rig makes the edges model_edges assumes."""
    null = tmp_path / "null.s"
    null.write_text(".equ CLK_HZ, 60000000\n        halt\n")
    for clk in pj.CLOCKS:
        cs = codes()
        rig, _ = run_fw(clk, cs, str(null))
        want, _ = model_edges(cs, clk)
        assert rig.edges(CS) == want["cs"] and rig.edges(SCLK) == want["sclk"]


@pj.need_sigrok()
def test_ad79x0_selfcheck_bench(tmp_path):
    """rtl_case's 20 kHz SCLK survives the bench analyser: the judge's
    waveform at 50 MHz, sampled at 1 MS/s with the sampling phase moved
    through a microsecond and the clocks 300 ppm apart, decodes. (At
    100 kHz a one-sample error in the decoder's bit width turns 16 bits
    into 15, "Incomplete conversion", in some phases.)"""
    clk = pj.CLOCKS[1]
    cs = list(RTL_CODES)
    edges, t_end = model_edges(cs, clk, SLOW_SCLK_HZ)
    for off_ns in (0, 330, 670):
        for ppm in (-300, 300):
            sc = 1 + ppm * 1e-6
            moved = {k: [(0 if c == 0 else int(round((c + off_ns * clk / 1e9) * sc)), v) for c, v in e]
                     for k, e in edges.items()}
            vcd = pj.write_vcd(tmp_path / "q.vcd", clk, moved, int(t_end * sc) + 100, res_ns=1000)
            got, problems = decoded(vcd)
            assert not problems, (off_ns, ppm, problems[:5])
            assert got == expected(cs), (off_ns, ppm, describe(got, expected(cs)))


@pj.need_sigrok()
def test_ad79x0_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text(".equ CLK_HZ, 60000000\n        halt\n")
    rig, cs = run_fw(pj.CLOCKS[0], path=str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expected(cs)


# ---------------------------------------------------------------- RTL and bench

RTL_CODES = [0x123, 0xABC, 0x800]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (at the
    board's 50 MHz): three conversions at SCLK 20 kHz, 1 ms each, so the
    1 MS/s analyser resolves the decoder's bit count (TASK.md)."""
    clk = clk_hz
    cs = list(RTL_CODES)
    inbox = inbox_bytes(cs, seed=42)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == expected(cs), describe(got, expected(cs))

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox,
                models=[master_model(len(cs), SLOW_SCLK_HZ)],
                cycles=int(run_ns(len(cs), SLOW_SCLK_HZ) * clk / 1e9),
                pins=dict(PINS), check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [RTL_CLK_HZ, pj.CLOCKS[1]])
def test_ad79x0_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py and
    tools/bench_catalogue.py run it."""
    need_fw()
    case = rtl_case(clk_hz)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
