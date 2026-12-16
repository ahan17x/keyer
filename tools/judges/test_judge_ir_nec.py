"""Judge of catalogue protocol 11, `ir_nec`: Keyer as an NEC infrared remote
control, driving the IR LED (38 kHz carrier bursts, active high) on uo5.
The writer's sheet is TASK.md; the facts K11.n are in facts.md.

Host interface: thread 0's inbox takes messages of four bytes, address low,
address high, command, repeat count. For each the firmware sends one NEC
frame (address low, address high, command, inverted command, each least
significant bit first, then the stop burst) and then the repeat codes, one
transmission every 108 ms. Standard NEC is the case address high = inverted
address low.

What is judged:
- decodes: sigrok's `ir_nec` (polarity active-high, cd_freq 38000, carrier
  detection on) reads every frame and repeat code that was sent, with no
  warning annotation. Standard messages are decoded with extended=no,
  extended ones with extended=yes.
- timing (what the decoder does not check): carrier frequency and duty,
  burst lengths, the idle level, the 108 ms transmission period, and the
  pulse distances to 3 % (the decoder allows 8 %).
- broken: a recording with one space filled in decodes to something else.

The multi-message runs use a 1 MHz core clock (JUDGE_CLK_HZ): one NEC
transmission lasts up to 108 ms, which is 6.5 million cycles at 60 MHz and
about 20 s on the golden model. The firmware derives its timing from CLK_HZ,
so the wire timing is the protocol's real timing at any clock (F-005). One
message is also decoded at 60 and 50 MHz.
"""

import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ir_nec.s"
LED = 21                       # uo5: the IR LED drive, 1 = LED on
CARRIER_HZ = 38_000            # K11.2
JUDGE_CLK_HZ = 1_000_000       # the multi-message runs (F-005)
RTL_CLK_HZ = 1_000_000         # the nightly RTL run: one frame is about 78,000 cycles

# Protocol times in microseconds (K11.3 to K11.8)
T_LEADER_MARK = 9000.0
T_FRAME_LEAD = 13500.0         # leader start to the first data burst start
T_REPEAT_LEAD = 11250.0        # repeat leader start to its trailing burst start
T_BURST = 562.5
T_ZERO = 1125.0
T_ONE = 2250.0
T_SLOT = 108000.0              # one transmission (frame or repeat) every 108 ms

# Tolerances (judge's choices, stated in TASK.md)
TOL_DIST = 0.03                # pulse distances, the 108 ms period
TOL_MARK = 0.08                # burst lengths
TOL_FREQ = 0.05                # mean carrier frequency of a burst (K11.9)
TOL_PERIOD = 0.10              # each single carrier period
DUTY = (0.20, 0.40)            # mean carrier duty of a burst (K11.2: 1/4 or 1/3)
MIN_PERIODS = 10               # K11.10: at least 10 carrier periods per burst
FIRST_START_US = 3000.0        # the first leader starts within 3 ms of the run start
BURST_GAP_US = 100.0           # a low time longer than this ends a burst


# ---------------------------------------------------------------- messages

def messages(extended, n=4, seed=11):
    """[(address low, address high, command, repeats)]. Standard NEC has
    address high = ~address low; an extended address never does (K11.11)."""
    rng = random.Random(seed + (100 if extended else 0))
    out = []
    for _ in range(n):
        lo = rng.randrange(256)
        if extended:
            hi = rng.randrange(256)
            while hi == lo ^ 0xFF:
                hi = rng.randrange(256)
        else:
            hi = lo ^ 0xFF
        out.append((lo, hi, rng.randrange(256), rng.randrange(3)))
    return out


def host_bytes(msgs):
    return [b for m in msgs for b in m]


def frame_bits(m):
    lo, hi, cmd, _ = m
    return [(b >> i) & 1 for b in (lo, hi, cmd, cmd ^ 0xFF) for i in range(8)]


def expected(msgs, extended):
    """The `Fields` row sigrok's ir_nec prints for these messages."""
    out = []
    for lo, hi, cmd, rep in msgs:
        out.append("Leader code")
        if extended:
            out.append("Address: 0x%04X" % (hi << 8 | lo))
        else:
            out += ["Address: 0x%02X" % lo, "Address#: 0x%02X" % hi]
        out += ["Command: 0x%02X" % cmd, "Command#: 0x%02X" % (cmd ^ 0xFF)]
        out += ["Repeat code"] * rep
    return out


def kinds(msgs):
    """The transmissions in order: 'F' a frame, 'R' a repeat code."""
    return "".join("F" + "R" * m[3] for m in msgs)


def tx_us(m):
    """Length of a message's frame, leader start to stop burst end."""
    return T_FRAME_LEAD + sum(T_ONE if b else T_ZERO for b in frame_bits(m)) + T_BURST


def run_cycles(msgs, clk_hz):
    """Enough cycles for the slowest firmware the timing limits allow."""
    n = sum(1 + m[3] for m in msgs)
    last = tx_us(msgs[-1]) if msgs[-1][3] == 0 else T_REPEAT_LEAD + T_BURST
    us = FIRST_START_US + (n - 1) * T_SLOT * (1 + TOL_DIST) + last * (1 + TOL_DIST) + 5000.0
    return int(us * clk_hz / 1e6)


# ---------------------------------------------------------------- the model

def model_edges(msgs, clk_hz, f_carrier=CARRIER_HZ, duty=1 / 3, n_burst=21, n_leader=342,
                dist_scale=1.0, slot_scale=1.0, start_us=1000.0):
    """The judge's own waveform: [(cycle, level)] and its end cycle. Bursts
    of n carrier periods; burst starts at the nominal pulse distances times
    dist_scale; one transmission every 108 ms times slot_scale."""
    per = clk_hz / f_carrier
    edges = [(0, 0)]

    def cyc(us):
        return us * clk_hz / 1e6

    def burst(t0, n):
        for k in range(n):
            edges.append((int(round(t0 + k * per)), 1))
            edges.append((int(round(t0 + (k + duty) * per)), 0))

    t = start_us
    for m in msgs:
        burst(cyc(t), n_leader)
        s = t + T_FRAME_LEAD * dist_scale
        for b in frame_bits(m):
            burst(cyc(s), n_burst)
            s += (T_ONE if b else T_ZERO) * dist_scale
        burst(cyc(s), n_burst)
        for _ in range(m[3]):
            t += T_SLOT * slot_scale
            burst(cyc(t), n_leader)
            burst(cyc(t + T_REPEAT_LEAD * dist_scale), n_burst)
        t += T_SLOT * slot_scale
    end = edges[-1][0] + int(cyc(5000))
    return edges, end


# ---------------------------------------------------------------- decoding

def decoded(vcd, extended):
    """(Fields row texts, number of Remote annotations, problems)."""
    anns = pj.decode(vcd, ["ir_nec:ir=led:polarity=active-high:cd_freq=%d:extended=%s"
                           % (CARRIER_HZ, "yes" if extended else "no")])
    problems = [a for a in anns if a.row == "Warnings" or "rror" in a.text]
    return pj.texts(anns, "Fields"), len(pj.texts(anns, "Remote")), problems


def judge_decode(vcd, msgs, extended):
    fields, remotes, problems = decoded(vcd, extended)
    want = expected(msgs, extended)
    assert not problems, "sigrok's ir_nec warned: %s" % [p.text for p in problems[:5]]
    assert fields == want, "sent %s\nsigrok read %s" % (want, fields)
    assert remotes == len(msgs), "%d complete frames decoded for %d sent" % (remotes, len(msgs))


# ---------------------------------------------------------------- timing

def bursts(edges, clk_hz):
    """[(first rise us, [rise us], [high us])]: carrier bursts, split where
    the line stays low longer than BURST_GAP_US."""
    def us(c):
        return c * 1e6 / clk_hz
    out = []
    for (c0, v), (c1, _) in zip(edges, edges[1:]):
        if v != 1:
            continue
        r, h = us(c0), us(c1) - us(c0)
        if out and r - (out[-1][1][-1] + out[-1][2][-1]) <= BURST_GAP_US:
            out[-1][1].append(r)
            out[-1][2].append(h)
        else:
            out.append((r, [r], [h]))
    return out


def within(x, nominal, tol):
    return abs(x - nominal) <= nominal * tol


def timing_problems(edges, clk_hz, t_end, msgs):
    """Everything the timing rules of TASK.md find wrong, as strings."""
    bad = []
    if not edges or edges[0][1] != 0:
        bad.append("the LED line does not start low")
    if edges and edges[-1][1] != 0:
        bad.append("the LED line is not low at the end of the run")
    if edges and edges[-1][1] == 1 and edges[-1][0] < t_end:
        edges = edges + [(t_end, 0)]
    bs = bursts(edges, clk_hz)
    p0 = 1e6 / CARRIER_HZ
    marks = []
    for start, rises, highs in bs:
        n = len(rises)
        where = "burst at %.1f us" % start
        if n < MIN_PERIODS:
            bad.append("%s: %d carrier periods, fewer than %d" % (where, n, MIN_PERIODS))
            marks.append(0.0)
            continue
        mean = (rises[-1] - rises[0]) / (n - 1)
        if not within(1e6 / mean, CARRIER_HZ, TOL_FREQ):
            bad.append("%s: mean carrier %.0f Hz" % (where, 1e6 / mean))
        for a, b in zip(rises, rises[1:]):
            if not within(b - a, p0, TOL_PERIOD):
                bad.append("%s: carrier period of %.2f us at %.1f us" % (where, b - a, a))
                break
        duty = sum(highs) / (n * mean)
        if not DUTY[0] <= duty <= DUTY[1]:
            bad.append("%s: carrier duty %.2f" % (where, duty))
        marks.append(n * mean)
    # transmissions
    i = 0
    seen = ""
    starts = []
    while i < len(bs):
        s, mark = bs[i][0], marks[i]
        if not within(mark, T_LEADER_MARK, TOL_MARK):
            bad.append("burst at %.1f us: %.1f us where a 9 ms leader was due" % (s, mark))
            i += 1
            continue
        starts.append(s)
        nxt = bs[i + 1][0] - s if i + 1 < len(bs) else None
        if nxt is not None and within(nxt, T_FRAME_LEAD, TOL_DIST):
            seen += "F"
            group = bs[i + 1:i + 34]
            if len(group) < 33:
                bad.append("frame at %.1f us: %d bursts after the leader, 33 due" % (s, len(group)))
            prev = s
            for k, (bstart, _, _) in enumerate(group):
                d = bstart - prev
                if k == 0:
                    pass
                elif not (within(d, T_ZERO, TOL_DIST) or within(d, T_ONE, TOL_DIST)):
                    bad.append("frame at %.1f us: pulse distance %.1f us before burst %d" % (s, d, k + 1))
                if not within(marks[i + 1 + k], T_BURST, TOL_MARK):
                    bad.append("frame at %.1f us: burst %d lasts %.1f us" % (s, k + 1, marks[i + 1 + k]))
                prev = bstart
            i += 1 + len(group)
        elif nxt is not None and within(nxt, T_REPEAT_LEAD, TOL_DIST):
            seen += "R"
            if not within(marks[i + 1], T_BURST, TOL_MARK):
                bad.append("repeat at %.1f us: trailing burst lasts %.1f us" % (s, marks[i + 1]))
            i += 2
        else:
            bad.append("leader at %.1f us: next burst %s us later, neither 13.5 nor 11.25 ms"
                       % (s, "never" if nxt is None else "%.1f" % nxt))
            i += 1
    if seen != kinds(msgs):
        bad.append("transmissions %r, sent %r (F frame, R repeat)" % (seen, kinds(msgs)))
    if starts and starts[0] > FIRST_START_US:
        bad.append("first leader at %.1f us, later than %.0f us" % (starts[0], FIRST_START_US))
    for a, b in zip(starts, starts[1:]):
        if not within(b - a, T_SLOT, TOL_DIST):
            bad.append("transmissions at %.1f and %.1f us: %.1f us apart, 108 ms due" % (a, b, b - a))
    return bad


# ---------------------------------------------------------------- runs

def need_fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet (the firmware under test; KEYER_FW_DIR=%s)"
                    % (path, os.environ.get("KEYER_FW_DIR", "")))
    return path


_RUNS = {}


def run_fw(clk_hz, msgs, path=None):
    """The firmware run on the golden model (cached per clock and messages)."""
    path = path or need_fw()
    key = (path, clk_hz, tuple(msgs))
    if key not in _RUNS:
        rig = pj.Rig(path, clk_hz)
        rig.send(host_bytes(msgs))
        rig.run(cycles=run_cycles(msgs, clk_hz))
        _RUNS[key] = rig
    return _RUNS[key]


def one_message():
    return [(0x59, 0xA6, 0x16, 1)]                 # K11.4: sbprojects' example, plus a repeat


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ir_nec_fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("extended", [False, True], ids=["standard", "extended"])
def test_ir_nec_decodes(extended, tmp_path):
    msgs = messages(extended)
    rig = run_fw(JUDGE_CLK_HZ, msgs)
    judge_decode(rig.vcd(tmp_path / "ir.vcd", {"led": LED}), msgs, extended)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ir_nec_decodes_full_clock(clk_hz, tmp_path):
    msgs = one_message()
    rig = run_fw(clk_hz, msgs)
    judge_decode(rig.vcd(tmp_path / "ir.vcd", {"led": LED}), msgs, False)


@pytest.mark.parametrize("clk_hz,extended", [(JUDGE_CLK_HZ, False), (JUDGE_CLK_HZ, True),
                                             (pj.CLOCKS[0], False)],
                         ids=["1MHz-standard", "1MHz-extended", "60MHz"])
def test_ir_nec_timing(clk_hz, extended):
    msgs = messages(extended) if clk_hz == JUDGE_CLK_HZ else one_message()
    rig = run_fw(clk_hz, msgs)
    bad = timing_problems(rig.edges(LED), clk_hz, rig.cycle, msgs)
    assert not bad, "\n".join(bad[:12])


def space_after(edges, clk_hz, burst_index):
    """(c0, c1): the low time after a burst, in cycles."""
    bs = bursts(edges, clk_hz)
    rises = bs[burst_index][1]
    highs = bs[burst_index][2]
    c0 = int(round((rises[-1] + highs[-1]) * clk_hz / 1e6))
    c1 = int(round(bs[burst_index + 1][0] * clk_hz / 1e6))
    return c0, c1


@pj.need_sigrok()
def test_ir_nec_broken(tmp_path):
    msgs = messages(False)
    rig = run_fw(JUDGE_CLK_HZ, msgs)
    e = rig.edges(LED)
    c0, c1 = space_after(e, JUDGE_CLK_HZ, 3)                 # after the third data burst
    broken = pj.invert(e, c0, c1)
    fields, _, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"led": LED}, edges={"led": broken}), False)
    assert fields != expected(msgs, False)


@pj.need_sigrok()
@pytest.mark.parametrize("extended", [False, True], ids=["standard", "extended"])
def test_ir_nec_selfcheck_model(extended, tmp_path):
    clk = JUDGE_CLK_HZ
    msgs = messages(extended)
    edges, t_end = model_edges(msgs, clk)
    vcd = pj.write_vcd(tmp_path / "m.vcd", clk, {"led": edges}, t_end)
    judge_decode(vcd, msgs, extended)
    assert timing_problems(edges, clk, t_end, msgs) == []
    c0, c1 = space_after(edges, clk, 3)
    broken = pj.invert(edges, c0, c1)
    fields, _, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"led": broken}, t_end), extended)
    assert fields != expected(msgs, extended)
    assert timing_problems(broken, clk, t_end, msgs) != []


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ir_nec_selfcheck_model_full_clock(clk_hz, tmp_path):
    msgs = one_message()
    edges, t_end = model_edges(msgs, clk_hz)
    t_end = max(t_end, run_cycles(msgs, clk_hz))
    judge_decode(pj.write_vcd(tmp_path / "f.vcd", clk_hz, {"led": edges}, t_end), msgs, False)
    assert timing_problems(edges, clk_hz, t_end, msgs) == []


class _Recording:
    """A bench-like recording: the model's edges sampled at 1 MS/s, after a
    lead of idle time, at the board's clock (the part of the Rig interface
    tools/bench_catalogue.py's CaptureRig offers)."""

    def __init__(self, edges, t_end, clk_hz, lead_s=1.0):
        self.clk_hz = clk_hz
        lead = int(lead_s * clk_hz)
        q = clk_hz // 1_000_000
        self._e = [(0, 0)] + [(lead + (c // q) * q, v) for c, v in edges if c > 0]
        self.cycle = lead + t_end

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin, trace=None):
        assert pin == LED
        return list(self._e)

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


@pj.need_sigrok()
def test_ir_nec_selfcheck_bench_check():
    """rtl_case(50 MHz)'s check on the model's frame as the AD3 would record
    it (1 MS/s, a second of idle first); a broken copy fails."""
    case = rtl_case(50_000_000)
    msgs = [tuple(case["inbox"])]
    edges, t_end = model_edges(msgs, case["clk_hz"])
    case["check"](_Recording(edges, t_end, case["clk_hz"]))
    c0, c1 = space_after(edges, case["clk_hz"], 3)
    with pytest.raises(AssertionError):
        case["check"](_Recording(pj.invert(edges, c0, c1), t_end, case["clk_hz"]))


# The limits TASK.md gives the writer, on the judge's own waveform: each
# must still decode and pass the timing rules; past them the timing fails.
LIMITS = {
    "carrier-5%": dict(f_carrier=CARRIER_HZ * 0.955),
    "carrier+5%": dict(f_carrier=CARRIER_HZ * 1.045),
    "duty-0.20": dict(duty=0.21),
    "duty-0.40": dict(duty=0.39),
    "dist-3%": dict(dist_scale=0.975),
    "dist+3%": dict(dist_scale=1.025),
    "slot-3%": dict(slot_scale=0.975),
    "slot+3%": dict(slot_scale=1.025),
    "burst-short": dict(n_burst=20, n_leader=320),
    "burst-long": dict(n_burst=23, n_leader=365),
    "carrier-1MHz-27cycles": dict(f_carrier=JUDGE_CLK_HZ / 27),
    "carrier-5%-duty-0.20": dict(f_carrier=CARRIER_HZ * 0.955, duty=0.21),
    "carrier+5%-duty-0.40-dist-3%": dict(f_carrier=CARRIER_HZ * 1.045, duty=0.39, dist_scale=0.975),
}
PAST = {
    "carrier-7%": dict(f_carrier=CARRIER_HZ * 0.93),
    "duty-0.5": dict(duty=0.5),
    "dist+5%": dict(dist_scale=1.05),
    "slot+5%": dict(slot_scale=1.05),
    "burst-too-long": dict(n_burst=25),
}


@pj.need_sigrok()
@pytest.mark.parametrize("name", sorted(LIMITS))
def test_ir_nec_selfcheck_limits(name, tmp_path):
    clk = JUDGE_CLK_HZ
    msgs = messages(False, n=2)
    edges, t_end = model_edges(msgs, clk, **LIMITS[name])
    assert timing_problems(edges, clk, t_end, msgs) == []
    judge_decode(pj.write_vcd(tmp_path / "l.vcd", clk, {"led": edges}, t_end), msgs, False)


@pytest.mark.parametrize("name", sorted(PAST))
def test_ir_nec_selfcheck_past_limits(name):
    clk = JUDGE_CLK_HZ
    msgs = messages(False, n=2)
    edges, t_end = model_edges(msgs, clk, **PAST[name])
    assert timing_problems(edges, clk, t_end, msgs) != []


@pj.need_sigrok()
def test_ir_nec_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    msgs = messages(False, n=1)
    rig = run_fw(JUDGE_CLK_HZ, msgs, str(null))
    fields, _, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"led": LED}), False)
    assert fields != expected(msgs, False)
    assert timing_problems(rig.edges(LED), JUDGE_CLK_HZ, rig.cycle, msgs) != []


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's clock): one frame,
    sbprojects' example address 0x59, command 0x16, no repeat code."""
    msg = [(0x59, 0xA6, 0x16, 0)]

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"led": LED}), msg, False)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=host_bytes(msg), models=[],
                cycles=run_cycles(msg, clk_hz), pins={"led": LED}, check=check)


@pj.need_sigrok()
def test_ir_nec_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    need_fw()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
