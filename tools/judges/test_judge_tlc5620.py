"""Judge for catalogue protocol 9, `tlc5620`: the serial interface of TI's
TLC5620 quad 8-bit DAC (docs/catalogue.md order 9; task sheet TASK.md).

Keyer is the controller that writes the DAC: CLK uo5, DATA uo6, LOAD uo7
and LDAC uio4 (push-pull). The host gives two bytes per DAC write, a header
(A1 A0 in bits 1:0, RNG in bit 2, U = "pulse LDAC after this write" in bit 3)
and the 8-bit code; the firmware echoes the header to its outbox once the
write is on the wire. One tick T is 4 us (CLK 125 kHz, the bench analyser's
1 MS/s sees four samples a phase); the datasheet allows CLK up to 1 MHz.

Facts (judge/facts.md, K9.n): 11-bit word A1 A0 RNG D7..D0, MSB first,
shifted on CLK falling edges while LOAD is high (K9.1, K9.2); LOAD pulsed low
after the 11th bit latches it (K9.3); with LDAC high the outputs change only
on an LDAC falling edge (K9.4); setup and valid time 50 ns (K9.7), CLK to
LOAD and LOAD to CLK 50 ns (K9.8), LOAD and LDAC pulses 250 ns (K9.9), LOAD
up before LDAC down (K9.10), CLK at most 1 MHz (K9.11).
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "tlc5620.s"
CLK, DATA, LOAD, LDAC = 21, 22, 23, 4          # uo5, uo6, uo7, uio4
PINS = {"clk": CLK, "data": DATA, "load": LOAD, "ldac": LDAC}
STACK = ["tlc5620:clk=clk:data=data:load=load:ldac=ldac"]
T_NS = 4000                                    # one tick: a CLK phase, the LOAD and LDAC pulses
VREF = 3.3                                     # the decoder's default vref option


def tick(clk_hz):
    return int(round(clk_hz * T_NS / 1e9))     # 240 cycles at 60 MHz, 200 at 50 MHz


def tol(clk_hz):
    return max(2, int(tick(clk_hz) * 0.02))   # +-2 % of T, at least 2 cycles


def word_cycles(clk_hz):
    return 27 * tick(clk_hz)                   # 25 T on the wire (with U), at least 1 T apart


# ---------------------------------------------------------------- content

def messages():
    """Frames of 1 to 8 random DAC writes [(header, code)]; the last write
    of each frame has U = 1, so every frame ends with the outputs updated."""
    rng = random.Random(9)
    out = []
    for _ in range(5):
        n = rng.randrange(1, 9)
        msg = [(rng.randrange(8) | (8 if rng.random() < 0.3 else 0), rng.randrange(256))
               for _ in range(n)]
        msg[-1] = (msg[-1][0] | 8, msg[-1][1])
        out.append(msg)
    return out


def host_bytes(msg):
    return [b for h, v in msg for b in (h, v)]


def bits(h, v):
    return [(h >> 1) & 1, h & 1, (h >> 2) & 1] + [(v >> (7 - i)) & 1 for i in range(8)]


def expected(words):
    """What sigrok's tlc5620 shows for these writes (LDAC high at every LOAD
    fall): {row: [text, ...]} for the rows the judge compares."""
    dacval, gains = {d: "?" for d in "ABCD"}, {d: 1 for d in "ABCD"}
    exp = {"Fields": [], "Registers": [], "Voltage updates": [], "Events": []}
    for h, v in words:
        d, g = "ABCD"[h & 3], 1 + ((h >> 2) & 1)
        exp["Fields"] += ["DAC select: DAC%s" % d, "Gain: x%d" % g, "DAC value: %d" % v]
        exp["Registers"].append("Setting DAC%s register value to %.2fV" % (d, VREF * (v / 256) * g))
        exp["Events"].append("Falling edge on LOAD")
        dacval[d], gains[d] = v, g
        if h & 8:
            vs = " ".join("DAC%s=%s" % (k, "?" if dacval[k] == "?" else
                                         "%.2fV" % (VREF * (dacval[k] / 256) * gains[k]))
                          for k in "ABCD")
            exp["Voltage updates"].append("Updating voltages: " + vs)
            exp["Events"].append("Falling edge on LDAC")
    return exp


def decoded(vcd):
    """({row: [text]}, problems): what sigrok's tlc5620 shows, and any
    annotation on its Errors row."""
    anns = pj.decode(vcd, STACK)
    got = {r: pj.texts(anns, r) for r in ("Fields", "Registers", "Voltage updates", "Events")}
    problems = [a for a in anns if a.row == "Errors" or "rror" in a.text or "arning" in a.text]
    return got, problems


def compare(got, exp):
    """None if the decode equals the expectation, else a message."""
    for r in exp:
        if got.get(r) != exp[r]:
            g, e = got.get(r) or [], exp[r]
            i = next((k for k in range(min(len(g), len(e))) if g[k] != e[k]), min(len(g), len(e)))
            return "row %s: %d annotations, %d expected; first difference at %d: read %r, expected %r" % (
                r, len(g), len(e), i, g[i] if i < len(g) else None, e[i] if i < len(e) else None)
    return None


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(msgs, clk_hz, start=None, idle_ticks=20):
    """The judge's waveform of the same writes: {name: [(cycle, level)]} and
    the end cycle. DATA changes 2 cycles after each CLK rise; words are 1 to
    3 T apart; frames idle_ticks T apart."""
    T = tick(clk_hz)
    ev = {"clk": [(0, 0)], "data": [(0, 0)], "load": [(0, 0), (4, 1)], "ldac": [(0, 1)]}

    def put(n, c, v):
        if ev[n][-1][1] != v:
            ev[n].append((c, v))

    s = start if start is not None else 2 * T
    k = 0
    for msg in msgs:
        for h, v in msg:
            for i, b in enumerate(bits(h, v)):
                put("clk", s + 2 * i * T, 1)
                put("data", s + 2 * i * T + 2, b)
                put("clk", s + (2 * i + 1) * T, 0)
            put("load", s + 22 * T, 0)
            put("load", s + 23 * T, 1)
            end = s + 23 * T
            if h & 8:
                put("ldac", s + 24 * T, 0)
                put("ldac", s + 25 * T, 1)
                end = s + 25 * T
            k += 1
            s = end + T + (k % 3) * T // 2
        s += idle_ticks * T
    return ev, s


# ---------------------------------------------------------------- timing

def _level(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def _times(edges, level):
    return [c for c, v in edges[1:] if v == level]


def _lows(edges, t_end):
    """[(fall, rise)] of every low pulse (rise = t_end if it never rises)."""
    out = []
    for i, (c, v) in enumerate(edges):
        if v == 0 and i > 0:
            out.append((c, edges[i + 1][0] if i + 1 < len(edges) else t_end))
    return out


def write_ends(ev, words, t_end):
    """The cycle each write's last edge happens: LOAD up, or LDAC up after it
    when U = 1."""
    loads = _lows(ev["load"], t_end)
    ldacs = _lows(ev["ldac"], t_end)
    ends = []
    for i, (h, _) in enumerate(words[:len(loads)]):
        end = loads[i][1]
        if h & 8:
            nxt = [b for a, b in ldacs if a > end]
            end = nxt[0] if nxt else t_end
        ends.append(end)
    return ends


def timing_problems(ev, clk_hz, words, t_end, firsts=(0,)):
    """Every limit of TASK.md that the decoder does not check, measured on
    the edges ({name: [(cycle, level)]}) in cycles. `firsts` are the indices
    of the writes that start a frame (the gap before them is idle time).
    Returns a list of problems (empty when the recording is right)."""
    T, tl = tick(clk_hz), tol(clk_hz)
    ns = lambda c: c * 1e9 / clk_hz                       # noqa: E731
    near = lambda x, want: abs(x - want) <= tl            # noqa: E731
    p = []
    cr, cf = _times(ev["clk"], 1), _times(ev["clk"], 0)
    loads, ldacs = _lows(ev["load"], t_end), _lows(ev["ldac"], t_end)
    lf, lr = [a for a, _ in loads], [b for _, b in loads]
    af, ar = [a for a, _ in ldacs], [b for _, b in ldacs]
    de = [c for c, _ in ev["data"][1:]]
    if ev["clk"][0][1] != 0:
        p.append("CLK does not start low")
    if not cr:
        return p + ["no CLK edge at all"]
    # start: LOAD and LDAC high at least T before the first CLK rise
    for n in ("load", "ldac"):
        last = max([c for c, _ in ev[n] if c <= cr[0]] or [0])
        if _level(ev[n], cr[0]) != 1 or cr[0] - last < T - tl:
            p.append("%s not high for T before the first CLK rise (cycle %d)" % (n.upper(), cr[0]))
    # datasheet minima (K9.7 to K9.11)
    for c in cf:
        for d in de:
            if c - 50e-9 * clk_hz < d <= c + 50e-9 * clk_hz:
                p.append("DATA changes %.0f ns from the CLK fall at %d (K9.7: 50 ns setup and valid)" % (ns(d - c), c))
    for a, b in zip(cf, cf[1:]):
        if ns(b - a) < 1000:
            p.append("CLK period %.0f ns at %d (K9.11: at most 1 MHz)" % (ns(b - a), a))
    for a, b in zip(lf, lr):
        if ns(b - a) < 250:
            p.append("LOAD low %.0f ns at %d (K9.9: 250 ns)" % (ns(b - a), a))
    for a, b in zip(af, ar):
        if ns(b - a) < 250:
            p.append("LDAC low %.0f ns at %d (K9.9: 250 ns)" % (ns(b - a), a))
        if _level(ev["load"], a) != 1:
            p.append("LDAC falls at %d while LOAD is low (K9.10)" % a)
    for c in cr + cf:
        if _level(ev["load"], c) != 1:
            p.append("CLK edge at %d while LOAD is low (K9.2)" % c)
        if _level(ev["ldac"], c) != 1:
            p.append("CLK edge at %d while LDAC is low (TASK.md)" % c)
    # the sheet's grid: one word per LOAD pulse, 11 bits, phases of T
    if len(lf) != len(words):
        p.append("%d LOAD pulses for %d writes" % (len(lf), len(words)))
    prev_end = 0
    for i, (h, v) in enumerate(words[:len(lf)]):
        f = [c for c in cf if prev_end < c < lf[i]]
        r = [c for c in cr if prev_end < c < lf[i]]
        if len(f) != 11 or len(r) != 11:
            p.append("write %d: %d CLK falls and %d rises before its LOAD pulse, 11 expected" % (i, len(f), len(r)))
            prev_end = lr[i]
            continue
        if i > 0 and r[0] - prev_end < T - tl:
            p.append("write %d: first CLK rise %d cycles after the previous write ended (at least T)" % (i, r[0] - prev_end))
        if i > 0 and i not in firsts and r[0] - prev_end > 2 * T + tl:
            p.append("write %d: first CLK rise %d cycles after the previous write of its frame ended (at most 2 T)" % (i, r[0] - prev_end))
        for k in range(11):
            if not near(f[k] - r[k], T):
                p.append("write %d bit %d: CLK high %d cycles, T = %d" % (i, k, f[k] - r[k], T))
            if k < 10 and not near(r[k + 1] - f[k], T):
                p.append("write %d bit %d: CLK low %d cycles, T = %d" % (i, k, r[k + 1] - f[k], T))
            if any(abs(d - f[k]) < T // 2 for d in de):
                p.append("write %d bit %d: DATA changes within T/2 of the CLK fall at %d" % (i, k, f[k]))
        if not near(lf[i] - f[10], T):
            p.append("write %d: LOAD falls %d cycles after the 11th CLK fall, T = %d" % (i, lf[i] - f[10], T))
        if not near(lr[i] - lf[i], T):
            p.append("write %d: LOAD low %d cycles, T = %d" % (i, lr[i] - lf[i], T))
        end = lr[i]
        nxt = lf[i + 1] if i + 1 < len(lf) else t_end + 1
        pulses = [(a, b) for a, b in ldacs if end < a < nxt]
        if len(pulses) != (1 if h & 8 else 0):
            p.append("write %d (U=%d): %d LDAC pulses after it" % (i, (h >> 3) & 1, len(pulses)))
        for a, b in pulses[:1]:
            if not near(a - end, T):
                p.append("write %d: LDAC falls %d cycles after LOAD rises, T = %d" % (i, a - end, T))
            if not near(b - a, T):
                p.append("write %d: LDAC low %d cycles, T = %d" % (i, b - a, T))
            end = b
        prev_end = end
    if len(lf) > len(words):
        p.append("LOAD pulses past the last write")
    for n, want in (("clk", 0), ("load", 1), ("ldac", 1)):
        if ev[n][-1][1] != want:
            p.append("%s ends at %d, idle is %d" % (n.upper(), ev[n][-1][1], want))
    return p


# ---------------------------------------------------------------- running the firmware

_RUNS = {}


def run_fw(clk_hz, path=None):
    """Each frame in turn: queue its bytes, run until its last echo is out
    and 10 T more (idle). Returns (rig, frames, the cycle each frame was
    queued); cached per clock."""
    key = (clk_hz, path)
    if key in _RUNS:
        return _RUNS[key]
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    msgs = messages()
    T = tick(clk_hz)
    done = 0
    starts = []
    for msg in msgs:
        starts.append(rig.cycle)
        rig.send(host_bytes(msg))
        done += len(msg)
        limit = len(msg) * (word_cycles(clk_hz) + 2 * pj.HOST_GAP) + 40 * T
        rig.run(until=lambda r, n=done: len(r.out[0]) >= n, limit=limit)
        rig.run(cycles=10 * T)
    _RUNS[key] = (rig, msgs, starts)
    return rig, msgs, starts


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("no firmware: %s does not exist" % pj.fw_path(FW), pytrace=False)


def recording(rig, path, edges=None):
    return rig.vcd(path, PINS, edges=edges)


def flat(msgs):
    return [w for m in msgs for w in m]


def firsts(msgs):
    out, i = [], 0
    for m in msgs:
        out.append(i)
        i += len(m)
    return out


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tlc5620_fits(clk_hz):
    need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tlc5620_decodes(clk_hz, tmp_path):
    need_fw()
    rig, msgs, _ = run_fw(clk_hz)
    words = flat(msgs)
    got, problems = decoded(recording(rig, tmp_path / "dac.vcd"))
    assert not problems, problems[:5]
    diff = compare(got, expected(words))
    assert diff is None, diff
    assert rig.out[0] == [h for h, _ in words], "outbox %s, headers %s" % (
        bytes(rig.out[0]).hex(), bytes(h for h, _ in words).hex())


def test_tlc5620_timing():
    """TASK.md's limits on the edges, in cycles at 60 and 50 MHz; LDAC driven
    (push-pull); each echo after its write's last edge."""
    need_fw()
    for clk_hz in pj.CLOCKS:
        rig, msgs, starts = run_fw(clk_hz)
        words = flat(msgs)
        ev = {n: rig.edges(p) for n, p in PINS.items()}
        p = timing_problems(ev, clk_hz, words, rig.cycle, firsts(msgs))
        assert not p, "%d MHz: %s" % (clk_hz // 10**6, p[:6])
        T = tick(clk_hz)
        for s in starts:
            r = [c for c in _times(ev["clk"], 1) if c > s]
            assert r and r[0] - s <= 4 * T + tol(clk_hz), \
                "%d MHz: first CLK rise %s cycles after the frame was queued at %d (at most 4 T)" % (
                    clk_hz // 10**6, r[0] - s if r else None, s)
        assert rig.driven(LDAC) and rig.level(LDAC) == 1, \
            "LDAC (uio4) is not driven high (push-pull) at the end"
        assert len(rig.out_at[0]) == len(words), "%d echoes for %d writes" % (len(rig.out_at[0]), len(words))
        for i, end in enumerate(write_ends(ev, words, rig.cycle)):
            assert rig.out_at[0][i] >= end, "echo %d at cycle %d, before its write ended at %d" % (
                i, rig.out_at[0][i], end)


@pj.need_sigrok()
def test_tlc5620_broken(tmp_path):
    need_fw()
    clk = pj.CLOCKS[0]
    rig, msgs, _ = run_fw(clk)
    e = rig.edges(DATA)
    f = _times(rig.edges(CLK), 0)
    T = tick(clk)
    broken = pj.invert(e, f[5] - T // 2, f[5] + T // 2)     # D5 of the first write
    got, _ = decoded(recording(rig, tmp_path / "b.vcd", edges={"data": broken}))
    assert compare(got, expected(flat(msgs))) is not None


@pj.need_sigrok()
def test_tlc5620_selfcheck_model(tmp_path):
    words = flat(messages())
    assert {h & 3 for h, _ in words} == {0, 1, 2, 3} and {h & 4 for h, _ in words} == {0, 4}
    assert any(not h & 8 for h, _ in words)
    for clk in pj.CLOCKS:
        ev, t_end = model_edges(messages(), clk)
        assert timing_problems(ev, clk, words, t_end, firsts(messages())) == []
        got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, ev, t_end))
        assert not problems and compare(got, expected(words)) is None
    clk = pj.CLOCKS[1]                                      # ev, t_end are the 50 MHz model
    # the bench: the analyser's 1 MS/s, times rounded to 1 us
    got, problems = decoded(pj.write_vcd(tmp_path / "m1us.vcd", clk, ev, t_end, res_ns=1000))
    assert not problems and compare(got, expected(words)) is None
    # a flipped data bit decodes to something else
    T = tick(clk)
    f = _times(ev["clk"], 0)
    broken = dict(ev, data=pj.invert(ev["data"], f[5] - T // 2, f[5] + T // 2))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
    assert compare(got, expected(words)) is not None
    # a 12th clock: the timing check counts the bits
    extra = dict(ev, clk=sorted(ev["clk"] + [(f[10] + T // 3, 1), (f[10] + 2 * T // 3, 0)]))
    assert any("11 expected" in x for x in timing_problems(extra, clk, words, t_end))
    # the idle gap between frames is allowed only before a frame's first write
    assert any("at most 2 T" in x for x in timing_problems(ev, clk, words, t_end, (0,)))
    # a short LOAD pulse fails the timing check
    lf = _times(ev["load"], 0)
    short = dict(ev, load=pj.invert(ev["load"], lf[0] + T // 2, lf[0] + T))
    assert any("LOAD low" in x for x in timing_problems(short, clk, words, t_end))
    # rtl_case's check on the model, through a stand-in for the rig
    case = rtl_case(clk)
    cev, cend = model_edges([case_words(case)], clk)
    case["check"](_FakeRig(cev, cend, clk))


@pj.need_sigrok()
def test_tlc5620_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig = pj.Rig(str(null), pj.CLOCKS[0])
    msgs = messages()
    rig.send(host_bytes(msgs[0]))
    rig.run(cycles=len(msgs[0]) * word_cycles(pj.CLOCKS[0]))
    got, problems = decoded(recording(rig, tmp_path / "n.vcd"))
    assert compare(got, expected(msgs[0])) is not None


# ---------------------------------------------------------------- RTL and bench

RTL_WORDS = [(0x08, 0x00), (0x05, 0xFF), (0x02, 0x5A), (0x0F, 0xA5), (0x09, 0x80)]


def case_words(case):
    b = case["inbox"]
    return list(zip(b[0::2], b[1::2]))


class _FakeRig:
    """The model's waveform behind the Rig interface that check() reads."""

    def __init__(self, ev, t_end, clk_hz):
        self.ev, self.t_end, self.clk_hz = ev, t_end, clk_hz
        self.cycle = t_end

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin):
        return self.ev[{p: n for n, p in PINS.items()}[pin]]

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, self.t_end, res_ns)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's 50 MHz): five writes (10
    bytes) covering the four DACs, both ranges, codes 00 and FF, and three
    LDAC updates. The wire timing is the same at every clock (T = 4 us)."""
    clk = clk_hz
    words = list(RTL_WORDS)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        diff = compare(got, expected(words))
        assert diff is None, diff

    n = len(words)
    cycles = (4 + 25 * n + 2 * (n - 1) + 6) * tick(clk)    # TASK.md's latest edges, and 6 T
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(words), models=[],
                cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_tlc5620_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    need_fw()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
