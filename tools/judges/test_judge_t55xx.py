"""Judge for catalogue protocol 10, t55xx: the reader-to-tag downlink of the
Atmel/Microchip T5557/ATA5577C RFID transponders (facts.md K10.*).

Keyer plays the reader. On uo5 it drives the antenna: a 125 kHz square
wave while the field is on, low during a field gap. Commands are sent with
the fixed-bit-length pulse interval code: a start gap, then per bit a
field-on time (about 24 FC for a 0, 56 FC for a 1 by the datasheet; the
judge's windows are inside both readings of it) ended by a write gap. The
host puts a bit count and the bits in thread 0's inbox; the firmware sends
the command and answers the bit count in its outbox.

Decoded by sigrok's `t55xx` with start_gap=7 and w_gap=7 (field clocks):
its defaults (20 and 20) never see a write gap the datasheet allows (8 to
20 FC, K10.5), so the judge lowers them below the datasheet minimum and
checks the gap lengths itself.
"""

import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "t55xx.s"
DATA = 21                      # uo5, the antenna drive (bench set, F-007)
FIELD_HZ = 125_000             # K10.1: fc = 125 kHz, FC = 8 us
RTL_CLK_HZ = 8_000_000         # RTL run: a half period is 32 cycles
STACK = ["t55xx:data=data:start_gap=7:w_gap=7"]

# Limits in field clocks (FC), measured as the decoder measures them: a gap
# is an interval with no edge longer than GAP_MIN; a field-on time runs from
# the first edge after a gap to the last edge before the next one.
GAP_MIN = 1.0
START_GAP = (12.0, 20.0)       # K10.4: Sgap 8..50
WRITE_GAP = (9.0, 11.0)        # K10.5: Wgap 8..20
ZERO = (18.0, 21.0)            # K10.6: d0 16..32 (decoder 16 < d < 31)
ONE = (50.0, 53.0)             # K10.6: d1 48..64 (decoder 48 < d < 63)
EXIT = 64.0                    # K10.7: no gap for more than 64 FC ends the command
HOLD = (750.0, 800.0)          # K10.8, K10.9: field on 6 ms before a start gap
FIRST_EDGE_NS = 50_000         # field on within 50 us of the start
HALF_TOL = 0.01                # carrier half period 4 us +- 1 % (at least +- 1 cycle)


def fc(clk_hz):
    return clk_hz / FIELD_HZ


def half(clk_hz):
    return clk_hz / (2 * FIELD_HZ)


# ---------------------------------------------------------------- messages

def commands(seed=10):
    """One of each fixed-bit-length command (K10.10, K10.11), random fields."""
    rng = random.Random(seed)

    def r(n):
        return format(rng.getrandbits(n), "0%db" % n)

    def op():
        return "1" + r(1)
    return [
        "00",                                   # reset
        op() + r(1) + r(32) + r(3),             # standard write: opcode, lock, data, address
        op() + r(32) + r(1) + r(32) + r(3),     # protected write: opcode, password, lock, data, address
        op() + r(32),                           # AOR wake-up: opcode, password
        op() + "0" + r(3),                      # direct access without password
        op(),                                   # page 0/1 regular read
    ]


def pack(bits, pad_seed=None):
    """Inbox bytes of one command: the bit count, then the bits, first bit in
    the most significant bit of the first byte. Unused bits of the last byte
    are random when pad_seed is given (the firmware ignores them)."""
    n = len(bits)
    nb = (n + 7) // 8
    pad = 8 * nb - n
    if pad_seed is None:
        s = bits + "0" * pad
    else:
        s = bits + format(random.Random(pad_seed).getrandbits(8), "08b")[:pad]
    return [n] + [int(s[8 * i:8 * i + 8], 2) for i in range(nb)]


def inbox(frames):
    out = []
    for i, f in enumerate(frames):
        out += pack(f, pad_seed=100 + i)
    return out


def expect(bits):
    """What sigrok's t55xx shows for a command: its bits, and the fields it
    puts out for 2, 38 and 70 bits (its own layout of those lengths)."""
    def h(s):
        return "%X" % int(s, 2)
    n = len(bits)
    fields = []
    if n in (2, 38, 70):
        fields.append("Opcode: " + bits[:2])
    if n == 38:
        fields += ["Lock: " + h(bits[2]), "Data: " + h(bits[3:35]), "Addr: " + h(bits[35:38])]
    if n == 70:
        fields += ["Password: " + h(bits[2:34]), "Lock: " + h(bits[34]), "Data: " + h(bits[35:67]),
                   "Addr: " + h(bits[67:70])]
    return dict(bits=bits, fields=fields)


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(frames, clk_hz, start=15.0, gap=10.0, zero=19.5, one=51.5, hold=760.5, first=None,
                tail=None):
    """The reader's antenna drive for these commands: field on from `first`
    cycles, `hold` FC before each start gap, `start` FC start gap, per bit a
    field-on time of `zero` or `one` FC and a `gap` FC write gap, and `hold`
    FC (or `tail`) of field after the last command. Field-on times are odd numbers of
    half periods (the line is low in a gap)."""
    h = half(clk_hz)
    F = fc(clk_hz)
    t = h if first is None else first
    out = [(0, 0)]
    lvl = 0

    def carrier(d):
        nonlocal t, lvl
        m = int(round(2 * d)) + 1            # edges, first rising, last falling
        assert m % 2 == 0, d
        t0 = t
        for k in range(m):
            lvl ^= 1
            out.append((int(round(t0 + k * h)), lvl))
        t = t0 + (m - 1) * h

    carrier(hold)
    for i, bits in enumerate(frames):
        t += start * F
        for b in bits:
            carrier(one if b == "1" else zero)
            t += gap * F
        carrier(hold if tail is None or i < len(frames) - 1 else tail)
    return out, int(round(t + h))


# ---------------------------------------------------------------- measuring

def gap_middle(f, clk_hz):
    """The cycle in the middle of a parsed frame's first write gap."""
    return f["at"] + int((f["start"] + f["on"][0] + f["gaps"][0] / 2) * fc(clk_hz))


def parse(edges, clk_hz):
    """The line as the tag reads it. Returns (frames, problems, first edge,
    field-on time after the last gap); a frame is a dict with `hold` (field
    on before its start gap), `start` (start gap), `on` (field-on time of
    each bit), `gaps` (write gaps), `bits` ('0', '1', '?' outside the
    windows) and `end` (cycle at which its last gap ends). Times in FC."""
    F = fc(clk_hz)
    h = half(clk_hz)
    e = edges[1:]
    problems = []
    if not e:
        return [], ["no edge on the line"], None, 0.0
    gaps = []
    tol = max(1.0, HALF_TOL * h)
    for k, ((c0, v0), (c1, _)) in enumerate(zip(e, e[1:])):
        dt = c1 - c0
        if dt > GAP_MIN * F:
            gaps.append((c0, c1, v0))
        elif k > 0 and abs(dt - h) > tol and len(problems) < 20:
            problems.append("edges %d cycles apart at cycle %d: the carrier's half period is %g +- %g cycles"
                            % (dt, c0, h, tol))
    frames = []
    cur = None
    on_from = e[0][0]
    for g0, g1, v in gaps:
        on = (g0 - on_from) / F
        if v != 0:
            problems.append("the gap at cycle %d is high; the field is off (low) in a gap" % g0)
        if cur is None or on > EXIT:
            cur = dict(hold=on, start=(g1 - g0) / F, at=g0, on=[], gaps=[], bits="", end=g1)
            frames.append(cur)
        else:
            cur["on"].append(on)
            cur["gaps"].append((g1 - g0) / F)
            cur["bits"] += ("0" if ZERO[0] <= on <= ZERO[1] else "1" if ONE[0] <= on <= ONE[1] else "?")
            cur["end"] = g1
        on_from = g1
    return frames, problems, e[0][0], (e[-1][0] - on_from) / F


def timing_problems(edges, clk_hz, sent):
    """Every limit of TASK.md that sigrok's decoder does not check."""
    frames, problems, first, tail = parse(edges, clk_hz)
    if first is None:
        return problems
    if first * 1e9 / clk_hz > FIRST_EDGE_NS:
        problems.append("the field comes on %.1f us after the start; at most %.0f us"
                        % (first * 1e6 / clk_hz, FIRST_EDGE_NS / 1e3))
    if [f["bits"] for f in frames] != list(sent):
        problems.append("the line carries %s; sent %s" % ([f["bits"] for f in frames], list(sent)))
    for i, f in enumerate(frames):
        if not HOLD[0] <= f["hold"] <= HOLD[1]:
            problems.append("command %d: field on %.1f FC before the start gap; %g to %g"
                            % (i, f["hold"], HOLD[0], HOLD[1]))
        if not START_GAP[0] <= f["start"] <= START_GAP[1]:
            problems.append("command %d: start gap %.2f FC; %g to %g" % (i, f["start"], *START_GAP))
        for j, (on, g) in enumerate(zip(f["on"], f["gaps"])):
            if not (ZERO[0] <= on <= ZERO[1] or ONE[0] <= on <= ONE[1]):
                problems.append("command %d bit %d: field on %.2f FC; %g to %g for 0, %g to %g for 1"
                                % (i, j, on, *ZERO, *ONE))
            if not WRITE_GAP[0] <= g <= WRITE_GAP[1]:
                problems.append("command %d bit %d: write gap %.2f FC; %g to %g" % (i, j, g, *WRITE_GAP))
    if frames and tail <= EXIT:
        problems.append("only %.1f FC of field after the last command; the field stays on" % tail)
    return problems


def decoded(vcd):
    """(commands, problems): what sigrok's t55xx reads, one dict per write
    mode exit with bits ({'bits', 'fields'}), and anything wrong: an error or
    warning annotation, or bits after the last exit."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "rror" in a.text or "arning" in a.text or "arning" in a.row]
    exits = sorted(a.end for a in anns if a.text == "Write mode exit")
    out = []
    lo = -1.0
    for x in exits:
        part = [a for a in anns if lo <= a.start < x]
        bits = "".join(a.text for a in part if a.row == "Bits")
        if bits:
            out.append(dict(bits=bits, fields=[a.text for a in part if a.row == "Fields"]))
        lo = x
    rest = [a for a in anns if a.start >= lo and a.row == "Bits"]
    if rest:
        problems.append("%d bits after the last write mode exit" % len(rest))
    return out, problems


# ---------------------------------------------------------------- running the firmware

def budget(frames, clk_hz):
    """Cycles the commands may take at the limits of TASK.md, plus a margin."""
    worst = FIRST_EDGE_NS * 1e-9 * FIELD_HZ
    for f in frames:
        worst += HOLD[1] + START_GAP[1] + len(f) * (ONE[1] + WRITE_GAP[1] + 1)
    return int((worst + 200) * fc(clk_hz))


def run_fw(clk_hz, path=None, frames=None, limit=None):
    frames = list(frames or commands())
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet: the firmware is the writer's hand-in" % path)
    rig = pj.Rig(path, clk_hz)
    rig.send(inbox(frames))
    end = limit or budget(frames, clk_hz)
    step = int(8 * fc(clk_hz))
    while rig.cycle < end and len(rig.out[0]) < len(frames):
        rig.run(cycles=step)
    rig.run(cycles=int(80 * fc(clk_hz)))     # the exit after the last command
    return rig, frames


_RUNS = {}


def fw_run(clk_hz):
    if clk_hz not in _RUNS:
        _RUNS[clk_hz] = run_fw(clk_hz)
    return _RUNS[clk_hz]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_t55xx_fits(clk_hz):
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet: the firmware is the writer's hand-in" % path)
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_t55xx_decodes(clk_hz, tmp_path):
    rig, sent = fw_run(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "t55xx.vcd", {"data": DATA}))
    assert not problems, problems[:5]
    want = [expect(b) for b in sent]
    assert got == want, "sent %s, sigrok read %s" % (want, got)
    assert rig.out[0] == [len(b) for b in sent], \
        "outbox %s; the bit count of each command after it is sent" % rig.out[0]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_t55xx_timing(clk_hz):
    """Carrier half period (the first one after the start is free), gap level
    and lengths, field-on times, the field before each start gap, and the
    outbox answer after the last write gap."""
    rig, sent = fw_run(clk_hz)
    edges = rig.edges(DATA)
    problems = timing_problems(edges, clk_hz, sent)
    assert not problems, problems[:8]
    frames, _, _, _ = parse(edges, clk_hz)
    assert len(rig.out_at[0]) == len(frames), "outbox %s" % rig.out[0]
    for i, (f, c) in enumerate(zip(frames, rig.out_at[0])):
        assert c >= f["end"], "command %d answered at cycle %d, before its last gap ends (%d)" % (i, c, f["end"])


@pj.need_sigrok()
def test_t55xx_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, sent = fw_run(clk)
    e = rig.edges(DATA)
    frames, _, _, _ = parse(e, clk)
    f = next((f for f in frames if len(f["gaps"]) >= 2), None)
    assert f is not None, "no command of two or more bits on the line to break"
    mid = gap_middle(f, clk)
    broken = pj.invert(e, mid - int(2 * fc(clk)), mid + int(2 * fc(clk)))     # a pulse inside the gap
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"data": DATA}, edges={"data": broken}))
    assert got != [expect(b) for b in sent]


@pj.need_sigrok()
def test_t55xx_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    sent = commands()
    edges, t_end = model_edges(sent, clk)
    assert not timing_problems(edges, clk, sent)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"data": edges}, t_end))
    assert not problems and got == [expect(b) for b in sent], got
    frames, _, _, _ = parse(edges, clk)
    mid = gap_middle(frames[1], clk)
    broken = pj.invert(edges, mid - int(2 * fc(clk)), mid + int(2 * fc(clk)))
    assert timing_problems(broken, clk, sent)
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"data": broken}, t_end))
    assert got != [expect(b) for b in sent]


@pj.need_sigrok()
@pytest.mark.parametrize("lim", ["low", "high"])
def test_t55xx_selfcheck_limits(lim, tmp_path):
    """The decoder reads a waveform at the edges of TASK.md's windows, and the
    timing check passes it; just outside them the timing check refuses."""
    clk = pj.CLOCKS[1]
    sent = commands()[:3]
    i = 0 if lim == "low" else 1
    kw = dict(start=START_GAP[i], gap=WRITE_GAP[i], zero=(18.5, 20.5)[i], one=(50.5, 52.5)[i],
              hold=(750.5, 799.5)[i])
    edges, t_end = model_edges(sent, clk, **kw)
    assert not timing_problems(edges, clk, sent)
    got, problems = decoded(pj.write_vcd(tmp_path / "l.vcd", clk, {"data": edges}, t_end))
    assert not problems and got == [expect(b) for b in sent], got
    out = dict(kw, gap=kw["gap"] + (-0.5, 0.5)[i])
    edges, _ = model_edges(sent, clk, **out)
    assert timing_problems(edges, clk, sent)


@pj.need_sigrok()
def test_t55xx_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    sent = commands()[:1]
    rig, _ = run_fw(pj.CLOCKS[0], str(null), sent, limit=int(1000 * fc(pj.CLOCKS[0])))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"data": DATA}))
    assert got != [expect(b) for b in sent]
    assert timing_problems(rig.edges(DATA), pj.CLOCKS[0], sent)


RTL_BITS = "110101"          # direct access without password, page 1, block 5


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (at the board's
    clock): one direct-access command, decoded from the recording."""
    msg = RTL_BITS

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": DATA}))
        assert not problems, problems[:5]
        assert got == [expect(msg)], "sent %s, sigrok read %s" % (expect(msg), got)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=pack(msg), models=[],
                cycles=budget([msg], clk_hz), pins={"data": DATA}, check=check)


class _Recording:
    """A waveform offered through the part of the Rig a check reads."""

    def __init__(self, edges, clk_hz, t_end):
        self._e, self.clk_hz, self.cycle = edges, clk_hz, t_end

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def edges(self, pin, trace=None):
        return self._e

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        return pj.write_vcd(path, self.clk_hz, {n: self._e for n in pins}, self.cycle, res_ns)


@pj.need_sigrok()
def test_t55xx_selfcheck_rtl_check():
    """rtl_case's check passes the judge's waveform of its message, at the RTL
    clock and at the bench clock, and refuses another message."""
    for clk in (RTL_CLK_HZ, 50_000_000):
        case = rtl_case(clk)
        edges, t_end = model_edges([RTL_BITS], clk, hold=HOLD[1] - 0.5, tail=80.5)
        assert t_end <= case["cycles"]
        case["check"](_Recording(edges, clk, t_end))
        edges, t_end = model_edges(["110100"], clk, tail=80.5)
        with pytest.raises(AssertionError):
            case["check"](_Recording(edges, clk, t_end))


@pj.need_sigrok()
def test_t55xx_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    path = pj.fw_path(case["fw"])
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet: the firmware is the writer's hand-in" % path)
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
