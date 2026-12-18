"""Judge for catalogue tier 2, T11: `max72xx` (Maxim MAX7219/MAX7221 LED
display driver), stacked on sigrok's `spi`.

Keyer is the SPI master that writes the display driver's registers: CLK on
uo5, DIN (the chip's serial input, MOSI) on uo6, LOAD/CS on uo7. The chip
only listens (its DOUT, for daisy chains, is not used), so the judge plays
the chip with a Python model of its 16-bit shift register (DIN shifted in on
every CLK rise, the last 16 bits latched on the rise of LOAD), and sigrok's
`spi` + `max72xx` read the same recording. Host: pairs (address, data) in
thread 0's inbox, one 16-bit frame per pair. Facts: facts.md (KT11.n).

What a judge checks (docs/FACTORY.md):
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults
  and no LATE, UNBOUNDED or LIMIT line, even a waived one;
- decodes: sigrok reads every register write that was sent, with no warning
  annotation in any layer, and the chip model latches the same words;
- timing: the datasheet's interface timing and the task sheet's rate,
  measured on the edges;
- broken: an edited recording does not decode to the same;
- self-checks without firmware: the judge's own waveform passes and a broken
  copy fails; a firmware that only halts fails.
"""

import functools
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "max72xx.s"
CLK, DIN, LOAD = 21, 22, 23            # uo5, uo6, uo7 (bench set, F-007)
PINS = {"clk": CLK, "din": DIN, "load": LOAD}
SCK_HZ = 100_000                       # TASK.md: CLK at 100 kHz
HALF_NS = 1e9 / SCK_HZ / 2             # 5 us high, 5 us low
HALF_TOL = 0.10                        # each half within 4.5 to 5.5 us
GAP_NS = 2500                          # LOAD fall to first CLK rise, last CLK fall to LOAD rise, LOAD high
SETUP_NS = 1000                        # DIN stable before a CLK rise
FRAME_NS = 200_000                     # run budget per frame
EXTRA_NS = 100_000                     # plus this once
RTL_CLK_HZ = 12_000_000                # nightly RTL run (F-005: the wire timing stays real)

STACK = ["spi:clk=clk:mosi=din:cs=load:cs_polarity=active-low:cpol=0:cpha=0"
         ":bitorder=msb-first:wordsize=8", "max72xx:numofdrivers=1"]

# The addresses sigrok's max72xx names: No-op, Digit 1 to 8, Decode, Intensity,
# Scan limit, Shutdown, Display test (0x0D, 0x0E and any address with D15-D12
# set are "Unknown register" warnings).
ADDRS = list(range(0x00, 0x0D)) + [0x0F]


# ---------------------------------------------------------------- content

def messages(seed=11, n=4):
    """Lists of 1 to 8 register writes (address, data)."""
    rng = random.Random(seed)
    return [[(rng.choice(ADDRS), rng.randrange(256)) for _ in range(rng.randrange(1, 9))]
            for _ in range(n)]


def flat(msgs):
    return [w for m in msgs for w in m]


def inbox_bytes(writes):
    return [b for a, d in writes for b in (a, d)]


def expected_text(addr, data):
    """What sigrok's max72xx writes for one register write (its pd.py)."""
    if 1 <= addr <= 8:
        return "Digit %d: %02X" % (addr, data)
    if addr == 0x00:
        return "No-op"
    if addr == 0x09:
        return "Decode: 0b{:08b}".format(data)
    if addr == 0x0A:
        i = data & 0x0F
        return "Intensity: %s" % ("min" if i == 0 else "max" if i == 15 else i)
    if addr == 0x0B:
        return "Scan limit: %d" % (1 + data)
    if addr == 0x0C:
        return "Shutdown: %s" % ("off" if data else "on")
    if addr == 0x0F:
        return "Display test: %s" % ("on" if data else "off")
    raise ValueError("address %02X is not one the judge sends" % addr)


def words(writes):
    return [(a << 8) | d for a, d in writes]


# ---------------------------------------------------------------- reading a recording

def decoded(vcd):
    """(texts, problems): the max72xx command annotations in order, and every
    warning annotation of either layer."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "Other" == a.row or "arning" in a.text]
    cmds = [a.text for a in anns if a.pd.startswith("max72xx") and a.row == "Commands"]
    return cmds, problems


def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def chip_words(sig):
    """The words a MAX7219 latches: DIN shifted in on each CLK rise (the level
    at that cycle), the last 16 bits latched on each LOAD rise. Latches before
    16 bits have ever been shifted (the shift register's power-up contents)
    are not counted. sig: {"clk": edges, "din": edges, "load": edges}."""
    ev = []
    for name in ("clk", "din", "load"):
        e = sig[name]
        for (c, v) in e[1:]:
            ev.append((c, name, v))
    ev.sort()
    lv = {n: sig[n][0][1] for n in sig}
    sr, shifted, out = 0, 0, []
    i = 0
    while i < len(ev):
        c = ev[i][0]
        old = dict(lv)
        while i < len(ev) and ev[i][0] == c:
            lv[ev[i][1]] = ev[i][2]
            i += 1
        if old["clk"] == 0 and lv["clk"] == 1:
            sr = ((sr << 1) | lv["din"]) & 0xFFFF
            shifted += 1
        if old["load"] == 0 and lv["load"] == 1 and shifted >= 16:
            out.append(sr)
    return out


def rig_signals(rig, edges=None):
    return {n: (edges or {}).get(n) or rig.edges(p) for n, p in PINS.items()}


def timing_problems(sig, clk_hz, t_end):
    """The rules of TASK.md that sigrok does not check, on the edges in cycles.
    Returns a list of messages (empty: all rules hold)."""
    ns = lambda c: c * 1e9 / clk_hz  # noqa: E731
    clk, din, load = sig["clk"], sig["din"], sig["load"]
    bad = []
    lo_h, hi_h = HALF_NS * (1 - HALF_TOL), HALF_NS * (1 + HALF_TOL)
    load_ed = [(c, v) for c, v in load[1:]]
    clk_ed = [(c, v) for c, v in clk[1:]]
    din_ed = [c for c, _ in din[1:]]
    if not load_ed:
        return ["LOAD never moves"]
    first_load_rise = next((c for c, v in load_ed if v == 1), None)
    if first_load_rise is None:
        return ["LOAD never rises"]
    # R1: CLK does not move before LOAD's first rise.
    early = [c for c, _ in clk_ed if c <= first_load_rise]
    if early:
        bad.append("CLK moves at cycle %d, before (or with) LOAD's first rise at %d" % (early[0], first_load_rise))
    # R2: LOAD high at least GAP_NS (every high time that ends; the last runs to the end).
    for (c0, v0), (c1, _) in zip(load_ed, load_ed[1:]):
        if v0 == 1 and ns(c1 - c0) < GAP_NS:
            bad.append("LOAD high for %.0f ns at cycle %d (at least %d)" % (ns(c1 - c0), c0, GAP_NS))
    # R3: no CLK edge at a LOAD edge or while LOAD is high; CLK low at every LOAD edge.
    load_cycles = {c for c, _ in load_ed}
    for c, v in clk_ed:
        if c in load_cycles:
            bad.append("CLK edge at cycle %d, the same cycle as a LOAD edge" % c)
        elif c > first_load_rise and level_at(load, c) == 1:
            bad.append("CLK edge at cycle %d while LOAD is high" % c)
    for c, _ in load_ed:
        if level_at(clk, c) == 1:
            bad.append("CLK high at the LOAD edge at cycle %d" % c)
    # R4: each frame (LOAD low after its first rise): 16 CLK pulses, the halves
    # in tolerance, GAP_NS after LOAD falls and before it rises.
    frames = []
    for (c0, v0), nxt in zip(load_ed, load_ed[1:] + [(None, None)]):
        if v0 == 0:
            frames.append((c0, nxt[0]))
    for f0, f1 in frames:
        end = f1 if f1 is not None else t_end
        inside = [(c, v) for c, v in clk_ed if f0 < c < end]
        rises = [c for c, v in inside if v == 1]
        if f1 is None:
            if inside:
                bad.append("frame from cycle %d: LOAD never rises after it" % f0)
            continue
        if len(rises) != 16:
            bad.append("frame at cycle %d: %d CLK rises (16)" % (f0, len(rises)))
            continue
        if ns(inside[0][0] - f0) < GAP_NS:
            bad.append("frame at cycle %d: first CLK rise %.0f ns after LOAD falls (at least %d)"
                       % (f0, ns(inside[0][0] - f0), GAP_NS))
        if ns(f1 - inside[-1][0]) < GAP_NS:
            bad.append("frame at cycle %d: LOAD rises %.0f ns after the last CLK fall (at least %d)"
                       % (f0, ns(f1 - inside[-1][0]), GAP_NS))
        for (a, _), (b, _) in zip(inside, inside[1:]):
            t = ns(b - a)
            if not lo_h <= t <= hi_h:
                bad.append("frame at cycle %d: CLK half period of %.0f ns at cycle %d (%.0f to %.0f)"
                           % (f0, t, a, lo_h, hi_h))
    # R5: DIN changes only while CLK is low, and at least SETUP_NS before the next rise.
    rises_all = [c for c, v in clk_ed if v == 1]
    for d in din_ed:
        if level_at(clk, d) == 1:
            bad.append("DIN changes at cycle %d while CLK is high (or as it rises)" % d)
            continue
        nxt = next((r for r in rises_all if r > d), None)
        if nxt is not None and ns(nxt - d) < SETUP_NS:
            bad.append("DIN changes at cycle %d, %.0f ns before a CLK rise (at least %d)"
                       % (d, ns(nxt - d), SETUP_NS))
    return bad


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(writes, clk_hz, lead_ns=10_000, gap_ns=GAP_NS * 2):
    """A master writing the frames: LOAD up first, then per frame LOAD falls,
    D15 first, DIN changes at the CLK fall, LOAD rises after the 16th fall."""
    cyc = lambda t: int(round(t * clk_hz / 1e9))  # noqa: E731
    h = HALF_NS
    clk, din, load = [(0, 0)], [(0, 0)], [(0, 0)]

    def put(e, t, v):
        c = cyc(t)
        if e[-1][1] != v:
            e.append((c, v))

    t = lead_ns / 2
    put(load, t, 1)
    t = lead_ns
    for w in words(writes):
        put(load, t, 0)
        put(din, t, (w >> 15) & 1)
        t += gap_ns
        for i in range(16):
            put(clk, t, 1)
            t += h
            put(clk, t, 0)
            if i < 15:
                put(din, t, (w >> (14 - i)) & 1)
            t += h
        t += gap_ns - h
        put(load, t, 1)
        t += gap_ns
    return {"clk": clk, "din": din, "load": load}, cyc(t + lead_ns)


def nth_rise(sig, k):
    """The cycle of the k-th CLK rise (0-based)."""
    return [c for c, v in sig["clk"][1:] if v == 1][k]


def break_bit(sig, clk_hz, k=4):
    """A copy with DIN inverted around the k-th CLK rise: k = 4 is D11 of the
    first frame, the top address bit, which always changes what sigrok reads."""
    r = nth_rise(sig, k)
    h = int(round(HALF_NS * clk_hz / 1e9))
    out = dict(sig)
    out["din"] = pj.invert(sig["din"], r - h // 2, r + h // 2)
    return out


# ---------------------------------------------------------------- running the firmware

def need_fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s not found (%s): the firmware has not been handed in" % (FW, path))
    return path


def budget(n_frames, clk_hz):
    return int((n_frames * FRAME_NS + EXTRA_NS) * clk_hz / 1e9)


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, path=None):
    path = path or need_fw()
    rig = pj.Rig(path, clk_hz)
    writes = flat(messages())
    rig.send(inbox_bytes(writes))
    rig.run(cycles=budget(len(writes), clk_hz) + len(writes) * 2 * pj.HOST_GAP)
    return rig, tuple(writes)


def judge_recording(vcd, sig, writes):
    """Assertions shared by the firmware tests, the self-check and rtl_case."""
    cmds, problems = decoded(vcd)
    assert not problems, "warning annotations: %s" % [(a.pd, a.row, a.text) for a in problems[:5]]
    want = [expected_text(a, d) for a, d in writes]
    assert cmds == want, "sent %s\nsigrok read %s" % (want, cmds)
    got = chip_words(sig)
    assert got == words(writes), "the chip latched %s, sent %s" % (
        ["%04X" % w for w in got], ["%04X" % w for w in words(writes)])


# ---------------------------------------------------------------- tests

FAULT_LINE = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_max72xx_fits(clk_hz):
    path = need_fw()
    _, _, n = pj.assemble(path, clk_hz)
    assert n <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not FAULT_LINE.search(report), report
    p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"),
                        path, "--check-timing"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert not FAULT_LINE.search(p.stdout), p.stdout


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_max72xx_decodes(clk_hz, tmp_path):
    rig, writes = run_fw(clk_hz)
    vcd = rig.vcd(tmp_path / "m.vcd", PINS)
    judge_recording(vcd, rig_signals(rig), writes)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_max72xx_timing(clk_hz):
    rig, writes = run_fw(clk_hz)
    bad = timing_problems(rig_signals(rig), clk_hz, rig.cycle)
    assert not bad, "%d timing faults, first: %s" % (len(bad), bad[:5])


@pj.need_sigrok()
def test_max72xx_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, writes = run_fw(clk)
    sig = rig_signals(rig)
    assert len([1 for _, v in sig["clk"][1:] if v == 1]) >= 16, "no frame on the pins"
    broken = break_bit(sig, clk)
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges=broken)
    cmds, _ = decoded(vcd)
    assert cmds != [expected_text(a, d) for a, d in writes]
    assert chip_words(broken) != words(writes)


@pj.need_sigrok()
def test_max72xx_selfcheck_model(tmp_path):
    for clk in pj.CLOCKS + (RTL_CLK_HZ,):
        writes = flat(messages())
        sig, t_end = model_edges(writes, clk)
        assert timing_problems(sig, clk, t_end) == []
        vcd = pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end)
        judge_recording(vcd, sig, writes)
    clk = pj.CLOCKS[0]
    writes = flat(messages())
    sig, t_end = model_edges(writes, clk)
    broken = break_bit(sig, clk)
    cmds, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
    assert cmds != [expected_text(a, d) for a, d in writes]
    assert chip_words(broken) != words(writes)
    # timing rules bite: a 17th, short CLK pulse; DIN changing 10 cycles before a rise
    r = nth_rise(sig, 3)
    fast = dict(sig, clk=sorted(sig["clk"] + [(r + 30, 0), (r + 60, 1)]))
    assert timing_problems(fast, clk, t_end)
    r = nth_rise(sig, 5)
    late = dict(sig, din=pj.invert(sig["din"], r - 10, r + 150))
    assert timing_problems(late, clk, t_end)
    # the bench: the same waveform at 50 MHz, sampled at 1 MS/s, still judges
    clk = 50_000_000
    sig, t_end = model_edges(writes, clk)
    judge_recording(pj.write_vcd(tmp_path / "ms.vcd", clk, sampled(sig, clk), t_end), sampled(sig, clk), writes)


def sampled(sig, clk_hz, period_ns=1000):
    """The edges as an analyser sampling every period_ns sees them."""
    step = clk_hz * period_ns / 1e9
    out = {}
    for n, e in sig.items():
        q = [(0, e[0][1])]
        for c, v in e[1:]:
            c2 = int(-(-c // step) * step)
            if q[-1][0] == c2:
                q[-1] = (c2, v)
            else:
                q.append((c2, v))
        r = [q[0]]
        for c, v in q[1:]:
            if v != r[-1][1]:
                r.append((c, v))
        out[n] = r
    return out


@pj.need_sigrok()
def test_max72xx_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, writes = run_fw(pj.CLOCKS[0], str(null))
    with pytest.raises(AssertionError):
        judge_recording(rig.vcd(tmp_path / "n.vcd", PINS), rig_signals(rig), writes)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the bench
    run (tools/bench_catalogue.py, at the board's 50 MHz, recorded at 1 MS/s):
    four register writes. CLK runs at 100 kHz at every core clock, so the
    analyser sees each half period as five samples."""
    clk = int(clk_hz)
    writes = [(0x0C, 0x01), (0x0B, 0x07), (0x01, 0x4B), (0x0A, 0x08)]

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            vcd = rig.vcd(os.path.join(d, "rtl.vcd"), PINS)
            judge_recording(vcd, rig_signals(rig), writes)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox_bytes(writes), models=[],
                cycles=budget(len(writes), clk), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_max72xx_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    for clk in (RTL_CLK_HZ, 50_000_000):
        case = rtl_case(clk)
        rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
        rig.send(case["inbox"])
        for f in case["models"]:
            rig.add(f)
        rig.run(cycles=case["cycles"])
        case["check"](rig)
