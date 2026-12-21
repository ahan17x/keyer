"""Judge for catalogue protocol T2-22, `ad5626` (tier 2): Keyer as the SPI
master writing 12-bit codes to an Analog Devices AD5626 nanoDAC, judged by
sigrok's `ad5626` decoder stacked on `spi` at the pinned commit.

Keyer drives SCLK (uo5), SDIN (uo6), CS (uio4) and LDAC (uio5). CS and
LDAC are on bidirectional pins so that their pull-ups hold them high
(inactive) from reset: on a uo pin the reset level 0 would be a chip
select, and the decoder would show a 0.000V frame before the firmware's
first write.

Facts (TASK.md, facts.md): KT22.1 to KT22.12 from the AD5626 data sheet
Rev. A (SKT22.1) and the pinned decoders (SKT22.2, SKT22.3).
"""

import math
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ad5626.s"
SCLK, SDIN, CS, LDAC = 21, 22, 4, 5          # uo5, uo6, uio4, uio5 (bench set, F-007)
PINS = {"sclk": SCLK, "sdin": SDIN, "cs": CS, "ldac": LDAC}
SCLK_HZ = 1_000_000                          # the firmware's default (.equ SCLK_HZ)
BENCH_SCLK_HZ = 250_000                      # rtl_case: the AD3 samples at 1 MS/s
STACK = ["spi:clk=sclk:mosi=sdin:cs=cs:cpol=1:cpha=1:wordsize=12:bitorder=msb-first:"
         "cs_polarity=active-low", "ad5626"]
TOL = 2                                      # cycles of slack on every minimum phase
# Data sheet minimums in ns (KT22.6, KT22.7, KT22.8)
T_CH = T_CL = 30
T_DS = 15
T_CSS = 30
T_CSH = 20
T_LDW = 20
T_LD1 = 15
T_LD2 = 10
LEAD_NS = 100_000                            # run length: 100 us ...
FRAME_PERIODS = 40                           # ... plus 40 SCLK periods per value


def codes():
    rng = random.Random(22)
    return [0x000, 0xFFF, 0x800, 0x7FF, 0x555, 0xAAA] + [rng.randrange(4096) for _ in range(4)]


def host_bytes(cs):
    out = []
    for c in cs:
        out += [c >> 8, c & 0xFF]
    return out


def texts_for(cs):
    """What sigrok's ad5626 shows for each code: the code in mV (KT22.3)."""
    return ["%.3fV" % (c / 1000) for c in cs]


def half(clk_hz, sclk_hz):
    return clk_hz // (2 * sclk_hz)


def run_cycles(n, clk_hz, sclk_hz):
    return int(round(LEAD_NS * clk_hz / 1e9)) + n * FRAME_PERIODS * clk_hz // sclk_hz


def ns_cycles(ns, clk_hz):
    return int(math.ceil(ns * clk_hz / 1e9 - 1e-9))


# ---------------------------------------------------------------- the model

def model_edges(cs, clk_hz, sclk_hz=SCLK_HZ, phase=None, glitch=False, sdin_lead=None):
    """The judge's own master: mode 3 (SCLK idles high), 12 bits MSB first,
    SDIN set at each falling edge, CS raised one phase after the last rising
    edge, then an LDAC low pulse. Every phase lasts `phase` cycles (default
    a half SCLK period). SCLK is 0 at reset (a uo pin) and rises one phase
    in, while CS is high. `glitch` adds a two-cycle CS low pulse at the
    start (a firmware that enables the CS driver before setting it high).
    `sdin_lead` sets SDIN that many cycles before each rise instead of at
    the fall (rule 4's limit is ceil(15 ns) cycles)."""
    h = phase or half(clk_hz, sclk_hz)
    sig = {"sclk": [(0, 0)], "sdin": [(0, 0)], "cs": [(0, 1)], "ldac": [(0, 1)]}

    def put(n, c, v):
        if sig[n][-1][1] != v:
            sig[n].append((c, v))
    t = 2
    if glitch:
        put("cs", t, 0)
        put("cs", t + 2, 1)
        t += 2
    t += h
    put("sclk", t, 1)
    for code in cs:
        t += h
        put("cs", t, 0)
        for i in range(11, -1, -1):
            t += h
            put("sclk", t, 0)
            if sdin_lead is None:
                put("sdin", t, (code >> i) & 1)
            t += h
            if sdin_lead is not None:
                put("sdin", t - sdin_lead, (code >> i) & 1)
            put("sclk", t, 1)
        t += h
        put("cs", t, 1)
        t += h
        put("ldac", t, 0)
        t += h
        put("ldac", t, 1)
    return sig, t + 4 * h


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(texts, problems): the ad5626 annotations in order, and every
    warning or error annotation of either layer."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text or "rror" in a.row
                or "deasserted" in a.text]
    return [a.text for a in anns if a.pd.startswith("ad5626")], problems


def _level(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def _pulses(edges, level):
    """[(start, end)] of the intervals at `level` after cycle 0; end None if
    the line is still at that level at the end of the recording."""
    out = []
    start = 0 if edges[0][1] == level else None
    for c, v in edges[1:]:
        if v == level and start is None:
            start = c
        elif v != level and start is not None:
            out.append((start, c))
            start = None
    if start is not None:
        out.append((start, None))
    return out


def timing_problems(sig, n, clk_hz, sclk_hz, t_end):
    """The rules of TASK.md that the decoder does not check, on edge lists
    {name: [(cycle, level)]}. Returns a list of problems (empty: pass)."""
    h = half(clk_hz, sclk_hz)
    need = lambda ns: max(h - TOL, ns_cycles(ns, clk_hz))   # noqa: E731
    sclk, sdin, cs, ldac = sig["sclk"], sig["sdin"], sig["cs"], sig["ldac"]
    bad = []
    if cs[0][1] != 1 or ldac[0][1] != 1:
        bad.append("CS and LDAC must be high at the start of the recording (pull-ups)")
    if ldac and _pulses(ldac, 0) and _pulses(ldac, 0)[0][0] == 0:
        return bad
    frames = _pulses(cs, 0)
    if frames and frames[0][0] == 0:
        return bad + ["CS low from the start"]
    if len(frames) != n:
        bad.append("%d CS frames for %d values" % (len(frames), n))
    for k, (f, r) in enumerate(frames):
        if r is None:
            bad.append("frame %d: CS still low at the end of the run" % k)
            continue
        if _level(sclk, f) != 1 or _level(sclk, f - 1) != 1:
            bad.append("frame %d: SCLK not high when CS falls (cycle %d)" % (k, f))
        if _level(sclk, r) != 1 or _level(sclk, r - 1) != 1:
            bad.append("frame %d: SCLK not high when CS rises (cycle %d)" % (k, r))
        e = [(c, v) for c, v in sclk if f < c < r]
        rises = [c for c, v in e if v == 1]
        if len(rises) != 12:
            bad.append("frame %d: %d SCLK rising edges, not 12" % (k, len(rises)))
        if not e:
            continue
        if e[0][1] != 0:
            bad.append("frame %d: the first SCLK edge is not a fall" % k)
        if e[0][0] - f < need(T_CSS):
            bad.append("frame %d: CS fall to first SCLK fall %d cycles, need %d" % (k, e[0][0] - f, need(T_CSS)))
        for (c0, v0), (c1, _) in zip(e, e[1:]):
            lim = need(T_CL if v0 == 0 else T_CH)
            if c1 - c0 < lim:
                bad.append("frame %d: SCLK %s for %d cycles at %d, need %d"
                           % (k, "low" if v0 == 0 else "high", c1 - c0, c0, lim))
        if r - e[-1][0] < need(T_CSH):
            bad.append("frame %d: last SCLK rise to CS rise %d cycles, need %d" % (k, r - e[-1][0], need(T_CSH)))
        for c, _ in sdin:
            if f <= c <= r and c > 0:
                if _level(sclk, c) != 0:
                    bad.append("frame %d: SDIN changes at cycle %d while SCLK is high" % (k, c))
                else:
                    nxt = [x for x in rises if x > c]
                    if nxt and nxt[0] - c < ns_cycles(T_DS, clk_hz):
                        bad.append("frame %d: SDIN changes %d cycles before a rising edge" % (k, nxt[0] - c))
    loads = _pulses(ldac, 0)
    end = t_end + 1
    for a, b in loads:
        if any(a < (r if r is not None else end) and f < (b if b is not None else end) for f, r in frames):
            bad.append("LDAC low at cycle %d while CS is low" % a)
    for k, (f, r) in enumerate(frames):
        if r is None:
            continue
        nf = frames[k + 1][0] if k + 1 < len(frames) else None
        mine = [(a, b) for a, b in loads if a > r and (nf is None or a < nf)]
        if len(mine) != 1:
            bad.append("frame %d: %d LDAC pulses before the next frame, need 1" % (k, len(mine)))
            continue
        a, b = mine[0]
        if a - r < need(T_LD2):
            bad.append("frame %d: CS rise to LDAC fall %d cycles, need %d" % (k, a - r, need(T_LD2)))
        if b is None:
            bad.append("frame %d: LDAC still low at the end of the run" % k)
            continue
        if b - a < need(T_LDW):
            bad.append("frame %d: LDAC low %d cycles, need %d" % (k, b - a, need(T_LDW)))
        if nf is not None and nf - b < need(T_LD1):
            bad.append("frame %d: LDAC rise to next CS fall %d cycles, need %d" % (k, nf - b, need(T_LD1)))
    first = frames[0][0] if frames else None
    early = [a for a, _ in loads if first is None or a < first]
    if early:
        bad.append("LDAC pulse before the first frame at cycle %d" % early[0])
    return bad


# ---------------------------------------------------------------- runs

def run_fw(clk_hz, sclk_hz=SCLK_HZ, path=None, cs=None):
    cs = codes() if cs is None else cs
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, symbols={"SCLK_HZ": sclk_hz})
    rig.send(host_bytes(cs))
    rig.run(cycles=run_cycles(len(cs), clk_hz, sclk_hz))
    return rig, cs


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet: the firmware for T2-22 (ad5626) has not been written" % pj.fw_path(FW))


def rig_sig(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


_FAULT_LINE = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("sclk_hz", [SCLK_HZ, BENCH_SCLK_HZ])
def test_ad5626_fits(clk_hz, sclk_hz):
    need_fw()
    path = pj.fw_path(FW)
    _, syms, words = pj.assemble(path, clk_hz, {"SCLK_HZ": sclk_hz})
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz, {"SCLK_HZ": sclk_hz})
    assert ok, report
    assert not _FAULT_LINE.search(report), "LATE, UNBOUNDED or LIMIT line (even waived):\n" + report
    # with no -D at all: the file's own CLK_HZ and SCLK_HZ
    _, syms, _ = pj.assemble(path, clk_hz)
    assert syms.get("SCLK_HZ") == SCLK_HZ, "the firmware must define .equ SCLK_HZ, %d" % SCLK_HZ
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    out = (p.stdout + p.stderr).strip()
    assert p.returncode == 0, out
    assert not _FAULT_LINE.search(out), "LATE, UNBOUNDED or LIMIT line with no -D:\n" + out
    with open(path) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M), ".equ CLK_HZ, 60000000 missing"


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ad5626_decodes(clk_hz, tmp_path):
    need_fw()
    rig, cs = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "d.vcd", PINS))
    assert not problems, problems[:5]
    assert got == texts_for(cs), "sent %s, sigrok read %s" % (texts_for(cs), got)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("sclk_hz", [SCLK_HZ, BENCH_SCLK_HZ])
def test_ad5626_timing(clk_hz, sclk_hz):
    need_fw()
    rig, cs = run_fw(clk_hz, sclk_hz)
    bad = timing_problems(rig_sig(rig), len(cs), clk_hz, sclk_hz, rig.cycle)
    assert not bad, "\n".join(bad[:10])


@pj.need_sigrok()
def test_ad5626_broken(tmp_path):
    need_fw()
    clk = pj.CLOCKS[0]
    rig, cs = run_fw(clk)
    sig = rig_sig(rig)
    f = next(c for c, v in sig["cs"] if v == 0 and c > 0)
    rises = [c for c, v in sig["sclk"] if v == 1 and c > f][:12]
    h = half(clk, SCLK_HZ)
    broken = pj.invert(sig["sdin"], rises[5] - h // 2, rises[5] + h // 2)   # bit 6 of the first value
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sdin": broken}))
    assert got != texts_for(cs)


@pj.need_sigrok()
def test_ad5626_selfcheck_model(tmp_path):
    cs = codes()
    for clk in pj.CLOCKS:
        h = half(clk, SCLK_HZ)
        lead = ns_cycles(T_DS, clk)
        for phase, sl in ((h, None), (h - TOL, None), (h - TOL, lead)):   # nominal, and at the limits
            sig, t_end = model_edges(cs, clk, phase=phase, sdin_lead=sl)
            got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end))
            assert got == texts_for(cs) and not problems, (got, problems[:3])
            assert not timing_problems(sig, len(cs), clk, SCLK_HZ, t_end)
            assert t_end <= run_cycles(len(cs), clk, SCLK_HZ)
        # one cycle under the limit fails the timing check
        sig, t_end = model_edges(cs, clk, phase=h - TOL - 1)
        assert timing_problems(sig, len(cs), clk, SCLK_HZ, t_end)
        sig, t_end = model_edges(cs, clk, sdin_lead=0)                   # SDIN with the rise
        assert timing_problems(sig, len(cs), clk, SCLK_HZ, t_end)
    clk = pj.CLOCKS[0]
    sig, t_end = model_edges(cs, clk)
    rises = [c for c, v in sig["sclk"] if v == 1][1:]
    h = half(clk, SCLK_HZ)
    broken = dict(sig, sdin=pj.invert(sig["sdin"], rises[5] - h // 2, rises[5] + h // 2))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
    assert got != texts_for(cs)
    assert timing_problems(broken, len(cs), clk, SCLK_HZ, t_end)   # SDIN moved while SCLK high
    # a CS glitch at reset (driver enabled before the level is set) is a frame
    sig, t_end = model_edges(cs, clk, glitch=True)
    got, _ = decoded(pj.write_vcd(tmp_path / "mg.vcd", clk, sig, t_end))
    assert got != texts_for(cs) and got[0] == "0.000V"
    assert timing_problems(sig, len(cs), clk, SCLK_HZ, t_end)
    # no LDAC pulse: the timing check fails, the decoder does not see it
    sig, t_end = model_edges(cs, clk)
    sig["ldac"] = [(0, 1)]
    assert timing_problems(sig, len(cs), clk, SCLK_HZ, t_end)
    # the bench: 50 MHz, SCLK 250 kHz, sampled at 1 us
    clk = 50_000_000
    m = cs[:3]
    h = half(clk, BENCH_SCLK_HZ)
    for phase, sl in ((h, None), (h - TOL, 1)):
        sig, t_end = model_edges(m, clk, BENCH_SCLK_HZ, phase=phase, sdin_lead=sl)
        got, problems = decoded(pj.write_vcd(tmp_path / "mbench.vcd", clk, sig, t_end, res_ns=1000))
        assert got == texts_for(m) and not problems, (got, problems[:3])
        assert not timing_problems(sig, len(m), clk, BENCH_SCLK_HZ, t_end)


@pj.need_sigrok()
def test_ad5626_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    rig, cs = run_fw(clk, path=str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != texts_for(cs)
    assert timing_problems(rig_sig(rig), len(cs), clk, SCLK_HZ, rig.cycle)


RTL_CODES = [0xFFF, 0x000, 0xA5C]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's 50 MHz): three values at an
    SCLK of 250 kHz, slow enough for the AD3's 1 MS/s."""
    clk = clk_hz
    want = texts_for(RTL_CODES)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert got == want, "sent %s, sigrok read %s" % (want, got)

    return dict(fw=FW, clk_hz=clk, symbols={"SCLK_HZ": BENCH_SCLK_HZ}, inbox=host_bytes(RTL_CODES),
                models=[], cycles=run_cycles(len(RTL_CODES), clk, BENCH_SCLK_HZ), pins=dict(PINS),
                check=check)


@pj.need_sigrok()
def test_ad5626_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
