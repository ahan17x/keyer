"""Judge for catalogue protocol 25, `ir_sirc`: the Sony SIRC infrared remote
control (docs/FACTORY.md; task sheet TASK.md, facts K25.n in facts.md).

Keyer is the remote control. It sends what the host asks for, as two lines:
- uo5 (pin 21), the demodulated line, as an IR receiver module puts it out
  (K25.9): high when idle, low during a burst. sigrok's `ir_sirc` decodes
  it with polarity active-low.
- uo6 (pin 22), the LED drive: the 40 kHz carrier (K25.2) during each
  burst, low otherwise. sigrok has no decoder for it; the judge checks it
  against uo5 on the edges.

A message in thread 0's inbox is N (frames, 1 to 8), the bit count (12, 15
or 20), the command, the address and, for 20 bits only, the extended byte.
The firmware sends N identical frames 45 ms apart (start to start, K25.7)
and then pushes the bit count to its outbox.

Clocks. A frame lasts up to 39 ms (2.3 million cycles at 60 MHz, about 4 s
on the golden model), so the 60 and 50 MHz runs send one message of two
frames each, and the ten-message run is at 2 MHz (F-005: the firmware
derives its timing from CLK_HZ, so the wire timing is the real one). The
nightly RTL run is at 2 MHz too (RTL_CLK_HZ).
"""

import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ir_sirc.s"
IR = 21                    # uo5: demodulated line, active low
LED = 22                   # uo6: carrier bursts, active high
PINS = {"ir": IR, "led": LED}
STACK = ["ir_sirc:ir=ir:polarity=active-low"]

UNIT_US = 600              # K25.3, K25.6: start burst 4 units, 1 = 2 units, 0 = 1 unit, spaces 1 unit
CARRIER_HZ = 40_000        # K25.2
FRAME_US = 45_000          # K25.7: start to start
TOL = 0.01                 # every length within 1 % (the judge's choice; the decoder allows 30 %, K25.11)
RISE_US = 100              # uo5 high this soon after the run starts
IDLE_MIN_US = 1000         # uo5 high this long before the first start burst (K25.12: more than 780 us)
LEAD_MAX_US = 3000         # the first start burst begins by then
ACK_US = 1000              # the outbox byte comes this soon after a message's last burst ends
EDGE_US = 5                # uo6 bursts line up with uo5's low intervals to within this
TAIL_US = 2000             # recording after the last burst (the decoder ends a frame 780 us after it)
LOW_CLK_HZ = 2_000_000     # the ten-message run
RTL_CLK_HZ = LOW_CLK_HZ    # test/test_catalogue.py runs rtl_case(RTL_CLK_HZ)
RTL_MSG = (1, 20, 0x1A, 0x1A, 0xE2)   # one frame of "BlueRay: Play" (lists.py, address 0x1A, extended 0xE2)


# ---------------------------------------------------------------- messages
# A message is (n, bits, command, address, extended); extended is None
# unless bits == 20.

def host_bytes(msg):
    n, bits, cmd, addr, ext = msg
    return [n, bits, cmd, addr] + ([ext] if bits == 20 else [])


def frame_bits(msg):
    """The data bits of one frame in the order sent: command, address,
    extended, each least significant bit first (K25.1, K25.5)."""
    _, bits, cmd, addr, ext = msg
    v = [(cmd >> i) & 1 for i in range(7)]
    v += [(addr >> i) & 1 for i in range(8 if bits == 15 else 5)]
    if bits == 20:
        v += [(ext >> i) & 1 for i in range(8)]
    return v


def frame_us(msg):
    """Start of the start burst to the end of the last burst."""
    b = frame_bits(msg)
    return (4 + sum(b) + 2 * len(b)) * UNIT_US


def random_message(rng, bits=None, n=None):
    bits = bits or rng.choice((12, 15, 20))
    return (n or rng.randint(1, 3), bits, rng.randrange(128), rng.randrange(256 if bits == 15 else 32),
            rng.randrange(256) if bits == 20 else None)


def messages():
    """The ten-message run: three fixed (TV Power, the longest frame, all
    zeros), then seven random ones."""
    rng = random.Random(25)
    return [(1, 12, 0x15, 0x01, None), (2, 20, 0x7F, 0x1F, 0xFF), (1, 15, 0x00, 0x00, None)] + \
        [random_message(rng) for _ in range(7)]


RUNS = {
    "60MHz": (60_000_000, [random_message(random.Random(60), bits=20, n=2)]),
    "50MHz": (50_000_000, [random_message(random.Random(50), bits=15, n=2)]),
    "2MHz": (LOW_CLK_HZ, messages()),
}


def expected(msgs):
    """[(bits, command, address, extended)] of every frame, as sigrok reads it."""
    out = []
    for m in msgs:
        out += [(m[1], m[2], m[3], m[4])] * m[0]
    return out


def us(clk, t):
    return int(round(t * clk / 1e6))


def run_cycles(msgs, clk):
    frames = sum(m[0] for m in msgs)
    return us(clk, LEAD_MAX_US + (frames - 1) * FRAME_US * (1 + TOL) + frame_us(msgs[-1]) + TAIL_US)


# ---------------------------------------------------------------- the judge's own waveform

def model(msgs, clk, lead_us=0, idle_us=1500, duty=0.5, period_us=FRAME_US):
    """(uo5 edges, uo6 edges, outbox cycles, t_end): the waveform the task
    sheet asks for. uo5 is low for lead_us after cycle 0 (0 at reset; a
    bench recording starts long before the run)."""
    P = clk / CARRIER_HZ
    rise = max(1, us(clk, lead_us))
    ir, led, out_at = [(0, 0), (rise, 1)], [(0, 0)], []
    t = rise + us(clk, idle_us)
    end = t
    for msg in msgs:
        b = frame_bits(msg)
        marks, u = [(0, 4)], 5
        for x in b:
            marks.append((u, 1 + x))
            u += 2 + x
        for _ in range(msg[0]):
            for u0, n in marks:
                s, end = t + us(clk, u0 * UNIT_US), t + us(clk, (u0 + n) * UNIT_US)
                ir += [(s, 0), (end, 1)]
                for j in range(n * UNIT_US * CARRIER_HZ // 1_000_000):
                    a = s + int(round(j * P))
                    led += [(a, 1), (a + int(round(duty * P)), 0)]
            t += us(clk, period_us)
        out_at.append(end + us(clk, 10))
    return ir, led, out_at, end + us(clk, TAIL_US)


class ModelRig:
    """A recording offered through the part of the Rig interface that
    rtl_case's check reads (as tools/bench_catalogue.py's CaptureRig)."""

    def __init__(self, clk_hz, ir, led, t_end):
        self.clk_hz, self.cycle, self._e = clk_hz, t_end, {IR: ir, LED: led}

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def edges(self, pin):
        return self._e[pin]

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


def quantize(edges, clk, res_ns):
    """Edges as a logic analyser sampling every res_ns would record them."""
    step = res_ns * clk / 1e9
    out = []
    for c, v in edges:
        q = int(round(int(c / step + 0.999999) * step))
        if out and out[-1][0] == q:
            out.pop()
        if not out or out[-1][1] != v:
            out.append((q, v))
    return out


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(frames, warnings): [(bits, command, address, extended)] as sigrok's
    ir_sirc reads uo5, and its warning annotations."""
    anns = pj.decode(vcd, STACK)
    warnings = [a for a in anns if a.row == "Warnings"]
    frames = []
    for a in anns:
        if a.row == "Fields" and a.text == "Start":
            frames.append([0, None, None, None])
        elif not frames:
            continue
        elif a.row == "Bits" and a.text in ("0", "1"):
            frames[-1][0] += 1
        elif a.row == "Fields" and ": " in a.text:
            key, val = a.text.split(": ", 1)
            frames[-1][{"Command": 1, "Address": 2, "Extended": 3}[key]] = int(val, 16)
    return [tuple(f) for f in frames], warnings


def fmt(frames):
    return ["%d:%s" % (f[0], "/".join("%02X" % x for x in f[1:] if x is not None)) for f in frames]


def decode_problems(vcd, msgs):
    got, warnings = decoded(vcd)
    out = []
    if warnings:
        out.append("sigrok warnings: %s" % ["%.0f us: %s" % (a.start / 1e3, a.text) for a in warnings[:5]])
    if got != expected(msgs):
        out.append("sent %s, sigrok read %s" % (fmt(expected(msgs)), fmt(got)))
    return out


def near(x, nominal, slack):
    return abs(x - nominal) <= TOL * nominal + slack


def parse_line(ir, clk, slack):
    """(rise, frames, problems) of uo5. rise: the cycle it first goes high;
    frames: [(start, end, bits, marks)], marks the low intervals [(s, e)]."""
    U = UNIT_US * clk / 1e6
    prob = []
    rise = next((c for c, v in ir if v == 1), None)
    if rise is None:
        return None, [], ["uo5 never goes high (it is 0 from reset; idle is high)"]
    if ir[-1][1] == 0:
        prob.append("uo5 is low at the end of the recording (from %.0f us)" % (ir[-1][0] * 1e6 / clk))
    marks = [(s, s + n) for s, n, v in pj.pulses(ir) if v == 0 and s >= rise]
    groups = []
    for m in marks:
        if not groups or m[0] - groups[-1][-1][1] > 3 * U:
            groups.append([])
        groups[-1].append(m)
    frames = []
    for g in groups:
        at = "frame at %.0f us" % (g[0][0] * 1e6 / clk)
        if not near(g[0][1] - g[0][0], 4 * U, slack):
            prob.append("%s: start burst %.1f us, not 2400" % (at, (g[0][1] - g[0][0]) * 1e6 / clk))
        bits = []
        for (s0, e0), (s1, e1) in zip(g, g[1:]):
            if not near(s1 - e0, U, slack):
                prob.append("%s: space of %.1f us, not 600" % (at, (s1 - e0) * 1e6 / clk))
            n = e1 - s1
            if near(n, U, slack):
                bits.append(0)
            elif near(n, 2 * U, slack):
                bits.append(1)
            else:
                prob.append("%s: burst of %.1f us, not 600 or 1200" % (at, n * 1e6 / clk))
                bits.append(None)
        frames.append((g[0][0], g[-1][1], bits, g))
    return rise, frames, prob


def carrier_problems(led, frames, clk, slack, strict):
    """uo6 against uo5: 24 carrier periods per 600 us of burst, none outside
    a burst; strict: first rising edge at the burst's start, every period
    1/40 kHz, duty 1/4 to 1/2 (K25.2, K25.4)."""
    P = clk / CARRIER_HZ
    E = us(clk, EDGE_US) + slack
    tol = TOL * P + slack
    marks = [m for f in frames for m in f[3]]
    prob = []
    highs = [(s, s + n) for s, n, v in pj.pulses(led) if v == 1]
    if led and led[-1][1] == 1:
        prob.append("uo6 is high at the end of the recording")
    i = 0
    for a, b in highs:
        while i < len(marks) and marks[i][1] + E < a:
            i += 1
        if i == len(marks) or not (marks[i][0] - E <= a and b <= marks[i][1] + E):
            prob.append("uo6 high at %.1f us outside a burst of uo5" % (a * 1e6 / clk))
            if len(prob) > 5:
                return prob
    j = 0
    for s, e in marks:
        while j < len(highs) and highs[j][0] < s - E:
            j += 1
        h = []
        while j < len(highs) and highs[j][0] <= e + E:
            h.append(highs[j])
            j += 1
        r = [a for a, _ in h]
        want = int(round((e - s) / (UNIT_US * clk / 1e6))) * UNIT_US * CARRIER_HZ // 1_000_000
        at = "burst at %.0f us" % (s * 1e6 / clk)
        if abs(len(r) - want) > (0 if strict else 1):
            prob.append("%s: %d carrier periods on uo6, not %d" % (at, len(r), want))
        elif strict:
            if abs(r[0] - s) > E:
                prob.append("%s: carrier starts %.1f us from uo5's edge" % (at, (r[0] - s) * 1e6 / clk))
            for x, y in zip(r, r[1:]):
                if abs(y - x - P) > tol:
                    prob.append("%s: carrier period %.2f us, not 25" % (at, (y - x) * 1e6 / clk))
                    break
            for a, b in h:
                if not (P / 4 - tol <= b - a <= P / 2 + tol):
                    prob.append("%s: carrier high for %.2f us of 25 (duty 1/4 to 1/2)" % (at, (b - a) * 1e6 / clk))
                    break
        if len(prob) > 5:
            break
    return prob


def line_problems(ir, led, clk, msgs, slack=2, strict=True, out=None, out_at=None):
    """Everything the task sheet asks of the lines that sigrok does not
    check. strict: the golden model's recording (start-up, lead, carrier
    period and duty, outbox); otherwise a recording from the RTL or the
    bench, whose start is not the run's start."""
    rise, frames, prob = parse_line(ir, clk, slack)
    if rise is None:
        return prob
    want = [frame_bits(m) for m in msgs for _ in range(m[0])]
    got = [f[2] for f in frames]
    if got != want:
        prob.append("uo5 carries %d frames %s, sent %d %s" % (len(got), got[:3], len(want), want[:3]))
    if frames:
        idle = frames[0][0] - rise
        if idle < us(clk, IDLE_MIN_US) - slack:
            prob.append("uo5 high for %.0f us before the first start burst, not 1000" % (idle * 1e6 / clk))
        if strict and rise > us(clk, RISE_US):
            prob.append("uo5 goes high at %.0f us, not within 100" % (rise * 1e6 / clk))
        if strict and frames[0][0] > us(clk, LEAD_MAX_US):
            prob.append("first start burst at %.0f us, not within 3000" % (frames[0][0] * 1e6 / clk))
        for f0, f1 in zip(frames, frames[1:]):
            if not near(f1[0] - f0[0], us(clk, FRAME_US), slack):
                prob.append("frames %.0f us apart (start to start), not 45000" % ((f1[0] - f0[0]) * 1e6 / clk))
                break
    prob += carrier_problems(led, frames, clk, slack, strict)
    if out is not None:
        if list(out) != [m[1] for m in msgs]:
            prob.append("outbox %s, not the bit counts %s" % (list(out), [m[1] for m in msgs]))
        elif len(frames) == len(want):
            k = 0
            for m, t in zip(msgs, out_at):
                k += m[0]
                end = frames[k - 1][1]
                if not end <= t <= end + us(clk, ACK_US):
                    prob.append("outbox byte %d at %.0f us, last burst ended at %.0f" % (m[1], t * 1e6 / clk, end * 1e6 / clk))
    return prob


# ---------------------------------------------------------------- running

def fw():
    p = pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("no firmware: %s does not exist (the hand-in is %s; set KEYER_FW_DIR to its folder)" % (p, FW),
                    pytrace=False)
    return p


_RUNS = {}


def run_fw(clk, msgs, path=None):
    key = (clk, tuple(msgs), path or fw())
    if key not in _RUNS:
        rig = pj.Rig(key[2], clk)
        for m in msgs:
            rig.send(host_bytes(m))
        rig.run(cycles=run_cycles(msgs, clk))
        _RUNS[key] = rig
    return _RUNS[key]


def first_data_burst(ir):
    """(start, end) of the first data bit's burst on uo5."""
    lows = [(s, s + n) for s, n, v in pj.pulses(ir) if v == 0 and s > 0]
    return lows[1]


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ir_sirc_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report


def test_ir_sirc_assembles_at_2mhz():
    _, _, words = pj.assemble(fw(), LOW_CLK_HZ)
    assert words <= 256


@pj.need_sigrok()
@pytest.mark.parametrize("run", sorted(RUNS))
def test_ir_sirc_decodes(run, tmp_path):
    clk, msgs = RUNS[run]
    rig = run_fw(clk, msgs)
    prob = decode_problems(rig.vcd(tmp_path / "ir.vcd", {"ir": IR}), msgs)
    assert not prob, prob


@pytest.mark.parametrize("run", sorted(RUNS))
def test_ir_sirc_timing(run):
    """Lengths within 1 %, frames 45 ms apart, the start-up and lead, the
    carrier on uo6, the outbox: none of it is checked by the decoder."""
    clk, msgs = RUNS[run]
    rig = run_fw(clk, msgs)
    prob = line_problems(rig.edges(IR), rig.edges(LED), clk, msgs, out=rig.out[0], out_at=rig.out_at[0])
    assert not prob, prob[:8]


@pj.need_sigrok()
def test_ir_sirc_broken(tmp_path):
    clk, msgs = RUNS["60MHz"]
    rig = run_fw(clk, msgs)
    e = rig.edges(IR)
    s, _ = first_data_burst(e)
    broken = pj.invert(e, s, s + us(clk, UNIT_US))
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"ir": IR}, edges={"ir": broken}))
    assert got != expected(msgs)


@pj.need_sigrok()
@pytest.mark.parametrize("clk", [pj.CLOCKS[0], LOW_CLK_HZ])
def test_ir_sirc_selfcheck_model(clk, tmp_path):
    msgs = RUNS["2MHz"][1] if clk == LOW_CLK_HZ else RUNS["60MHz"][1]
    ir, led, out_at, t_end = model(msgs, clk)
    assert not decode_problems(pj.write_vcd(tmp_path / "m.vcd", clk, {"ir": ir}, t_end), msgs)
    assert not line_problems(ir, led, clk, msgs, out=[m[1] for m in msgs], out_at=out_at)
    s, _ = first_data_burst(ir)
    broken = pj.invert(ir, s, s + us(clk, UNIT_US))
    assert decode_problems(pj.write_vcd(tmp_path / "mb.vcd", clk, {"ir": broken}, t_end), msgs)
    assert line_problems(broken, led, clk, msgs)
    # the timing check catches what the decoder lets through
    for kw in (dict(period_us=FRAME_US * 1.02), dict(duty=0.7), dict(idle_us=600), dict(lead_us=200)):
        bad = model(msgs, clk, **kw)
        assert line_problems(bad[0], bad[1], clk, msgs, out=[m[1] for m in msgs], out_at=bad[2]), kw
    ir2, led2, out2, _ = model(msgs, clk)
    assert line_problems(ir2, [(0, 0)], clk, msgs), "no carrier"
    assert line_problems(ir2, led2, clk, msgs, out=[m[1] for m in msgs], out_at=[t + us(clk, 2000) for t in out2])


@pj.need_sigrok()
def test_ir_sirc_selfcheck_bench(tmp_path):
    """rtl_case's check on a recording like the bench's: uo5 low for a long
    while before the run (reset), sampled at 1 MS/s, at the board's 50 MHz.
    With 1 ms of idle before the first frame it passes whatever the low
    lasted; with 0.6 ms a 2 ms low is read by sigrok as a start burst."""
    clk = pj.CLOCKS[1]
    case = rtl_case(clk)
    for lead in (2000, 11360, 50000):
        ir, led, _, t_end = model([RTL_MSG], clk, lead_us=lead)
        case["check"](ModelRig(clk, quantize(ir, clk, 1000), quantize(led, clk, 1000), t_end))
    ir, led, _, t_end = model([RTL_MSG], clk, lead_us=2000, idle_us=600)
    got, warnings = decoded(pj.write_vcd(tmp_path / "h.vcd", clk, {"ir": ir}, t_end))
    assert warnings and got != expected([RTL_MSG])
    with pytest.raises(AssertionError):
        case["check"](ModelRig(clk, ir, led, t_end))


@pj.need_sigrok()
def test_ir_sirc_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk, msgs = LOW_CLK_HZ, [RTL_MSG]
    rig = run_fw(clk, msgs, str(null))
    prob = decode_problems(rig.vcd(tmp_path / "n.vcd", {"ir": IR}), msgs)
    assert prob
    assert line_problems(rig.edges(IR), rig.edges(LED), clk, msgs, out=rig.out[0], out_at=rig.out_at[0])


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one frame
    of a 20-bit message. check() reads only the recording of uo5 and uo6,
    rig.ns, rig.cycles and rig.clk_hz."""
    clk = clk_hz
    msgs = [RTL_MSG]

    def check(rig):
        slack = max(2, rig.cycles(2500))      # a bench recording is sampled every 1 us
        prob = line_problems(rig.edges(IR), rig.edges(LED), rig.clk_hz, msgs, slack=slack, strict=False)
        assert not prob, prob[:8]
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            prob = decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), {"ir": IR}), msgs)
        assert not prob, prob

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(RTL_MSG), models=[],
                cycles=us(clk, LEAD_MAX_US + frame_us(RTL_MSG) + TAIL_US), pins=dict(PINS), check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk", [RTL_CLK_HZ, pj.CLOCKS[1]])
def test_ir_sirc_rtl_case(clk):
    """rtl_case() on the golden model, the way test/test_catalogue.py (at
    RTL_CLK_HZ) and tools/bench_catalogue.py (at 50 MHz) use it."""
    case = rtl_case(clk)
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
