"""Judge of catalogue protocol 39, `stepper_motor` (docs/FACTORY.md): Keyer
is the motion controller that drives the STEP and DIR inputs of a stepper
motor driver (Allegro A4988, TI DRV8825). The host sends moves of 3 bytes;
the firmware turns them into step pulses and direction levels on uo5 (STEP)
and uo6 (DIR). sigrok's `stepper_motor` decoder reads the speed and the
absolute position back from the recording.

Limits (facts K39.n in facts.md, the sheet's TASK.md):
- STEP high >= 1.9 us, STEP low >= 1.9 us, step rate <= 250 kHz (DRV8825
  7.6, the stricter of the two drivers; A4988 Figure 1 asks 1 us each);
- DIR: setup before a rising STEP edge >= 650 ns and hold after it >= 650 ns
  (DRV8825 7.6); the judge asks more, that DIR changes only while STEP is
  low and at least 1 us before the next rising edge, so that the bench's
  1 MS/s analyser never puts a DIR edge in the sample of a STEP edge;
- one step per rising STEP edge, DIR high = the decoder's +1 direction.
"""

import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "stepper_motor.s"
STEP = 21                  # uo5
DIR = 22                   # uo6
PINS = {"step": STEP, "dir": DIR}
STACK = ["stepper_motor:step=step:dir=dir"]      # options at their defaults: unit = steps

HIGH_MIN_NS = 1900         # K39.3 DRV8825 tWH(STEP)
LOW_MIN_NS = 1900          # K39.4 DRV8825 tWL(STEP)
DIR_LEAD_NS = 1000         # K39.5 tSU is 650 ns; the judge's margin for 1 MS/s (TASK.md)
P_MIN_US = 4               # K39.2 250 kHz
P_TOL = 0.005              # a period within 0.5 % (and at least 2 cycles)
FIRST_US = 20              # the first step comes within 20 us of cycle 0
INBOX = 16
PREFILL = 15               # five moves in the inbox before thread 0 starts


# ---------------------------------------------------------------- content

def move_bytes(moves):
    out = []
    for d, n, p in moves:
        out += [(0x80 if d else 0) | n, p & 0xFF, p >> 8]
    return out


def messages():
    """Four messages of 1 to 5 moves (3 to 15 bytes). A move is (dir, n, P):
    n steps of period P us. Most periods are short (4 to 80 us, often the
    250 kHz limit); some are long (256 to 2000 us: a 16-bit P, and at 60 MHz
    more than 65535 cycles), with one or two steps only."""
    rng = random.Random(39)
    out = []
    for _ in range(4):
        msg = []
        for _ in range(rng.randrange(1, 6)):
            r = rng.random()
            if r < 0.2:
                msg.append((rng.randrange(2), rng.randrange(1, 13), P_MIN_US))
            elif r < 0.8:
                msg.append((rng.randrange(2), rng.randrange(1, 13), rng.randrange(P_MIN_US, 81)))
            else:
                msg.append((rng.randrange(2), rng.randrange(1, 3), rng.randrange(256, 2001)))
        out.append(msg)
    return out


def steps_of(moves):
    """[(dir, P_us), ...]: one entry per step, in order."""
    return [(d, p) for d, n, p in moves for _ in range(n)]


def expected(steps):
    """(positions, periods): the decoder's Positions row (the position after
    each step but the last) and the periods behind its Speeds row (the
    period of each step but the first)."""
    pos, positions = 0, []
    for d, _ in steps:
        pos += 1 if d else -1
        positions.append(pos)
    return positions[:-1], [p for _, p in steps[1:]]


def run_cycles(steps, clk_hz, tail_us=20):
    us = sum(p for _, p in steps[1:]) + FIRST_US + steps[-1][1] + tail_us
    return int(us * clk_hz // 1_000_000)


# ---------------------------------------------------------------- model

def model_edges(moves, clk_hz, first_us=3, high_ns=2000, lead_ns=None, t_end=None):
    """The judge's own waveform of the moves: STEP high for high_ns at each
    step, DIR set at the falling edge before the step that needs it (or
    lead_ns before the rising edge when given)."""
    steps = steps_of(moves)
    cyc = lambda ns: int(round(ns * clk_hz / 1e9))  # noqa: E731
    se, de = [(0, 0)], [(0, 0)]
    t, fall, d = cyc(first_us * 1000), 0, 0
    for i, (dd, p) in enumerate(steps):
        if i:
            t += cyc(p * 1000)
        if dd != d:
            at = t - cyc(lead_ns) if lead_ns is not None else fall + 2
            de.append((at, dd))
            d = dd
        se += [(t, 1), (t + cyc(high_ns), 0)]
        fall = t + cyc(high_ns)
    return {"step": se, "dir": de}, (t_end if t_end is not None else run_cycles(steps, clk_hz))


# ---------------------------------------------------------------- checks

def decode_problems(anns, steps, slack_us=0.0):
    """What is wrong with sigrok's reading of the steps: [] when the
    Positions row is the expected positions, the Speeds row the expected
    periods (within P_TOL plus slack_us), and there is nothing else."""
    positions, periods = expected(steps)
    probs = []
    other = [a for a in anns if a.row not in ("Positions", "Speeds")]
    if other:
        probs.append("annotations outside Positions and Speeds: %s" % (other[:3],))
    try:
        got_pos = [int(t.split()[0]) for t in pj.texts(anns, "Positions")]
        got_spd = [float(t.split()[0]) for t in pj.texts(anns, "Speeds")]
    except ValueError as e:
        return probs + ["unreadable annotation: %s" % e]
    if got_pos != positions:
        first = next((i for i, (a, b) in enumerate(zip(got_pos, positions)) if a != b),
                     min(len(got_pos), len(positions)))
        probs.append("positions: %d annotations for %d expected; first difference at step %d: "
                     "sigrok %s, sent %s" % (len(got_pos), len(positions), first + 1,
                                             got_pos[first:first + 4], positions[first:first + 4]))
    if len(got_spd) != len(periods):
        probs.append("speeds: %d annotations for %d expected" % (len(got_spd), len(periods)))
    for i, (g, p) in enumerate(zip(got_spd, periods)):
        lo = 1e6 / (p * (1 + P_TOL) + slack_us) - 0.5
        hi = 1e6 / max(p * (1 - P_TOL) - slack_us, 0.1) + 0.5
        if not lo <= g <= hi:
            probs.append("speed of step %d: sigrok %g steps/s, period %d us sent (%.1f steps/s)"
                         % (i + 2, g, p, 1e6 / p))
            break
    return probs


def decoded(vcd, steps, slack_us=0.0):
    anns = pj.decode(vcd, STACK)
    return anns, decode_problems(anns, steps, slack_us)


def _level(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def timing_problems(step_e, dir_e, steps, clk_hz, t_end):
    """The limits sigrok does not check, measured on the edges in cycles.
    Reset is not an edge: STEP and DIR are 0 from cycle 0, so the low time
    before the first step and a DIR setup with no DIR edge yet are counted
    from cycle 0."""
    cyc = lambda ns: ns * clk_hz / 1e9  # noqa: E731
    probs = []
    if step_e[0][1] != 0 or dir_e[0][1] != 0:
        probs.append("STEP and DIR are not 0 at cycle 0")
    rises = [c for c, v in step_e[1:] if v == 1]
    falls = [c for c, v in step_e[1:] if v == 0]
    if len(rises) != len(steps):
        return probs + ["%d rising STEP edges for %d steps" % (len(rises), len(steps))]
    if len(falls) != len(rises):
        return probs + ["the last step pulse does not end (STEP still high at cycle %d)" % t_end]
    if rises[0] > cyc(FIRST_US * 1000):
        probs.append("first step at %.2f us, later than %d us" % (rises[0] * 1e6 / clk_hz, FIRST_US))
    prev_fall = 0
    for i, (r, f) in enumerate(zip(rises, falls)):
        us = lambda c: c * 1e6 / clk_hz  # noqa: E731
        if f - r < cyc(HIGH_MIN_NS):
            probs.append("step %d: STEP high %.3f us < 1.9 us (at %.2f us)" % (i + 1, us(f - r), us(r)))
        if r - prev_fall < cyc(LOW_MIN_NS):
            probs.append("step %d: STEP low %.3f us < 1.9 us before it (at %.2f us)"
                         % (i + 1, us(r - prev_fall), us(r)))
        prev_fall = f
        d, p = steps[i]
        if _level(dir_e, r) != d:
            probs.append("step %d: DIR is %d at the rising edge, the move says %d" % (i + 1, 1 - d, d))
        if i:
            want = p * clk_hz / 1e6
            got = r - rises[i - 1]
            if abs(got - want) > max(2, want * P_TOL):
                probs.append("step %d: %.3f us after the previous step, the move says %d us"
                             % (i + 1, us(got), p))
    for c, _ in dir_e[1:]:
        for r, f in zip(rises, falls):
            if r <= c <= f:
                probs.append("DIR changes at %.3f us, inside the STEP pulse %.3f to %.3f us"
                             % (c * 1e6 / clk_hz, r * 1e6 / clk_hz, f * 1e6 / clk_hz))
                break
        nxt = [r for r in rises if r >= c]
        if nxt and nxt[0] - c < cyc(DIR_LEAD_NS):
            probs.append("DIR changes %.3f us before a rising STEP edge (at least 1 us)"
                         % ((nxt[0] - c) * 1e6 / clk_hz))
    return probs


# ---------------------------------------------------------------- running

def all_moves():
    return [m for msg in messages() for m in msg]


def run_fw(clk_hz, path=None, moves=None):
    """The moves' bytes: the first 15 in thread 0's inbox before it starts,
    the rest one per 64 cycles while there is room."""
    moves = moves if moves is not None else all_moves()
    data = move_bytes(moves)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    for b in data[:PREFILL]:
        assert rig.m.host_inbox_push(0, b)
    rig.send(data[PREFILL:])
    rig.run(cycles=run_cycles(steps_of(moves), clk_hz))
    return rig, steps_of(moves)


def _need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the firmware under judgement)" % pj.fw_path(FW))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_stepper_motor_fits(clk_hz):
    _need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "the repository's CI refuses these, waived or not:\n" + "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_stepper_motor_decodes(clk_hz, tmp_path):
    _need_fw()
    rig, steps = run_fw(clk_hz)
    anns, probs = decoded(rig.vcd(tmp_path / "s.vcd", PINS), steps)
    assert not probs, "\n".join(probs) + "\nsigrok rows: %s" % pj.rows(anns)
    rises = [c for c, v in rig.edges(STEP)[1:] if v == 1]
    assert _level(rig.edges(DIR), rises[-1]) == steps[-1][0], "DIR wrong at the last step"


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_stepper_motor_timing(clk_hz):
    _need_fw()
    rig, steps = run_fw(clk_hz)
    probs = timing_problems(rig.edges(STEP), rig.edges(DIR), steps, clk_hz, rig.cycle)
    assert not probs, "\n".join(probs[:10])


@pj.need_sigrok()
def test_stepper_motor_broken(tmp_path):
    _need_fw()
    clk = pj.CLOCKS[0]
    rig, steps = run_fw(clk)
    rises = [c for c, v in rig.edges(STEP)[1:] if v == 1]
    assert len(rises) >= 3, "too few steps to break: %d" % len(rises)
    half = rig.cycles(500)
    broken = pj.invert(rig.edges(DIR), rises[1] - half, rises[1] + half)   # step 2's direction
    _, probs = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"dir": broken}), steps)
    assert probs
    broken = pj.invert(rig.edges(STEP), rises[2] + rig.cycles(300), rises[2] + rig.cycles(600))
    _, probs = decoded(rig.vcd(tmp_path / "b2.vcd", PINS, edges={"step": broken}), steps)
    assert probs                                                            # an extra step


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_stepper_motor_selfcheck_model(clk_hz, tmp_path):
    moves = all_moves()
    steps = steps_of(moves)
    # the plain model, and one at the limits the sheet gives: STEP high
    # 1.9 us, DIR exactly 1 us before the rising edge
    for name, kw in (("plain", {}), ("tight", dict(high_ns=1900, lead_ns=1000, first_us=2))):
        sig, t_end = model_edges(moves, clk_hz, **kw)
        assert not timing_problems(sig["step"], sig["dir"], steps, clk_hz, t_end), name
        anns, probs = decoded(pj.write_vcd(tmp_path / ("m_%s.vcd" % name), clk_hz, sig, t_end), steps)
        assert not probs, (name, probs)
    # the bench analyser's 1 MS/s, on the tight model of rtl_case's message
    case_moves = RTL_MOVES
    sig, t_end = model_edges(case_moves, clk_hz, high_ns=1900, lead_ns=1000, first_us=2)
    anns, probs = decoded(pj.write_vcd(tmp_path / "m_1us.vcd", clk_hz, sig, t_end, res_ns=1000),
                          steps_of(case_moves), slack_us=1.2)
    assert not probs, probs
    # broken copies fail the decode
    sig, t_end = model_edges(moves, clk_hz)
    rises = [c for c, v in sig["step"][1:] if v == 1]
    half = int(500e-9 * clk_hz)
    bad = dict(sig, dir=pj.invert(sig["dir"], rises[1] - half, rises[1] + half))
    _, probs = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, bad, t_end), steps)
    assert probs
    # and the timing check refuses the waveforms it should
    for name, kw in (("high 1.8 us", dict(high_ns=1800)),
                     ("DIR 0.9 us ahead", dict(lead_ns=900)),
                     ("DIR inside the pulse", dict(lead_ns=-500)),
                     ("first step at 1.5 us", dict(first_us=1.5)),
                     ("first step at 25 us", dict(first_us=25))):
        sig, t_end = model_edges(moves, clk_hz, **kw)
        assert timing_problems(sig["step"], sig["dir"], steps, clk_hz, t_end), name
    off = [(d, n, p + 1 if i == 0 else p) for i, (d, n, p) in enumerate(moves)]   # 1 us slow
    sig, t_end = model_edges(off, clk_hz)
    assert timing_problems(sig["step"], sig["dir"], steps, clk_hz, t_end), "a period 1 us off"


class _Recording:
    """A recording offered through the part of the Rig interface that
    rtl_case's check reads, as tools/bench_catalogue.py's CaptureRig does;
    `res_ns` rounds every edge to the analyser's sample period."""

    def __init__(self, sig, t_end, clk_hz, res_ns=None):
        self.clk_hz, self.cycle = clk_hz, t_end
        q = (lambda c: c) if not res_ns else \
            (lambda c: self.cycles(round(self.ns(c) / res_ns) * res_ns))
        self._e = {PINS[n]: [(q(c), v) for c, v in e] for n, e in sig.items()}

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin, trace=None):
        return list(self._e[pin])

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


@pj.need_sigrok()
@pytest.mark.parametrize("res_ns", [None, 1000])
def test_stepper_motor_selfcheck_rtl_check(res_ns):
    """rtl_case's check on the model's waveform of its message, as the RTL
    run gives it (exact) and as the bench's 1 MS/s analyser gives it at
    the board's 50 MHz; a broken copy fails."""
    case = rtl_case(50_000_000 if res_ns else pj.CLOCKS[0])
    sig, t_end = model_edges(RTL_MOVES, case["clk_hz"], high_ns=1900, lead_ns=1000, first_us=2)
    case["check"](_Recording(sig, t_end, case["clk_hz"], res_ns))
    rises = [c for c, v in sig["step"][1:] if v == 1]
    bad = dict(sig, dir=pj.invert(sig["dir"], rises[1] - 100, rises[1] + 100))
    with pytest.raises(AssertionError):
        case["check"](_Recording(bad, t_end, case["clk_hz"], res_ns))


@pj.need_sigrok()
def test_stepper_motor_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, steps = run_fw(pj.CLOCKS[0], str(null))
    _, probs = decoded(rig.vcd(tmp_path / "n.vcd", PINS), steps)
    assert probs
    assert timing_problems(rig.edges(STEP), rig.edges(DIR), steps, pj.CLOCKS[0], rig.cycle)


# ---------------------------------------------------------------- RTL and bench

# four moves, 12 bytes, 10 steps of 30 to 100 us: about 0.5 ms
RTL_MOVES = [(1, 3, 40), (0, 2, 50), (1, 4, 30), (0, 1, 100)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's 50 MHz; the AD3 records at
    1 MS/s, so the periods are 30 us or more and the speed check allows
    1.2 us of sampling on top of 0.5 %)."""
    clk = clk_hz
    moves = list(RTL_MOVES)
    steps = steps_of(moves)

    def check(rig):
        se, de = rig.edges(STEP), rig.edges(DIR)
        rises = [c for c, v in se[1:] if v == 1]
        assert len(rises) == len(steps), "%d rising STEP edges for %d steps" % (len(rises), len(steps))
        assert _level(de, rises[-1]) == steps[-1][0], "DIR wrong at the last step"
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            anns, probs = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), steps, slack_us=1.2)
        assert not probs, "\n".join(probs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=move_bytes(moves), models=[],
                cycles=run_cycles(steps, clk, tail_us=10), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_stepper_motor_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    _need_fw()
    case = rtl_case()
    assert len(case["inbox"]) <= INBOX and case["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
