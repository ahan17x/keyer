"""Judge for catalogue protocol T2-45, arm_itm: Keyer as the Serial Wire
Output (SWO) of an ARM Cortex-M's Instrumentation Trace Macrocell, NRZ
(UART) mode, sending software instrumentation packets (printf-style text,
then a binary value) on one pin. Judged by sigrok's `uart` decoder with
`arm_itm` stacked on it, at the pinned commit.

Facts: TASK.md (KT45.n), sources in facts.md (SKT45.n).
- KT45.1/2/3/4: packet header 0bAAAAA0SS (A = stimulus port 0-31, SS = 01,
  10, 11 for a 1, 2, 4 byte payload), header first, payload least
  significant byte first, every byte LSB first.
- KT45.5/6: NRZ SWO is a UART: start bit 0, 8 data bits, stop bit 1, idle
  high. KT45.8: the rate is a prescaled clock, so 115200 is this sheet's
  choice.
- KT45.10/11: the decoder joins 1-byte printable packets of one port into a
  string and shows it only when a later non-printable software packet ends
  more than 16 byte times (here 128 bit times) after the string's last
  byte; it drops a packet whose bytes are more than 16 byte times apart.
- KT45.13: the decoder's objdump/elffile options stay empty, so it calls no
  external tool and needs no ELF.

Tests: fits, decodes (60 and 50 MHz), timing, broken, two self-checks and
rtl_case (RTL at RTL_CLK_HZ = 12 MHz; the bench calls rtl_case(50 MHz)).
"""

import bisect
import os
import random
import string
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "arm_itm.s"
SWO = 21                   # uo5, bench set (F-007)
BAUD = 115200              # KT45.8: a choice; the standard prescales a clock
TOL = 0.04                 # of a bit time: edge placement and every idle limit
LEAD_BITS = 10             # idle high before the first start bit, at least
FRAME_IDLE_MAX = 10        # idle between frames of one message, at most (but see GAP)
GAP_BITS = 128             # idle before a message's value packet, at least (KT45.10)
RUN_LEAD, RUN_MSG, RUN_FRAME = 100, 200, 20     # run length, in bit times
RTL_CLK_HZ = 12_000_000    # the nightly RTL run (F-005); 104 cycles a bit
SS = {1: 1, 2: 2, 4: 3}    # KT45.2
NONPRINT = [b for b in range(256) if chr(b) not in string.printable]   # KT45.12
BAD_TIMING = ("LATE", "UNBOUNDED", "LIMIT")
STACK = ["uart:rx=swo:baudrate=%d" % BAUD, "arm_itm"]


# ---------------------------------------------------------------- content

def messages(seed=45):
    """[(port, text, value)]: six messages, random content with a fixed
    seed; the value sizes cycle through 4, 1 and 2 bytes, ports 0 and 31
    and texts of 1 and 8 characters appear."""
    rng = random.Random(seed)
    sizes = (4, 1, 2, 4, 2, 1)
    lens = [1, 8] + [rng.randrange(1, 9) for _ in range(4)]
    ports = [0, 31] + [rng.randrange(32) for _ in range(4)]
    out = []
    for port, n, size in zip(ports, lens, sizes):
        text = bytes(rng.randrange(0x20, 0x7F) for _ in range(n))
        if size == 1:
            value = bytes([rng.choice(NONPRINT)])
        else:
            value = bytes(rng.randrange(256) for _ in range(size))
        out.append((port, text, value))
    return out


def inbox(msgs):
    """The host's bytes: port, text length, text, value size, value (least
    significant byte first)."""
    out = []
    for port, text, value in msgs:
        out += [port, len(text)] + list(text) + [len(value)] + list(value)
    return out


def wire(msg):
    """(text bytes, value bytes) on the wire for one message: a 1-byte
    instrumentation packet per character, then one packet for the value."""
    port, text, value = msg
    head = []
    for c in text:
        head += [(port << 3) | 1, c]
    return head, [(port << 3) | SS[len(value)]] + list(value)


def expected(msgs):
    """What arm_itm shows, in order (KT45.12)."""
    out = []
    for port, text, value in msgs:
        out.append('%d: "%s"' % (port, text.decode("ascii")))
        out.append("%d: 0x%s" % (port, value[::-1].hex()))
    return out


def frames(msgs):
    return sum(len(a) + len(b) for a, b in map(wire, msgs))


def bit(clk_hz):
    return clk_hz / BAUD


def run_cycles(msgs, clk_hz):
    """The run length TASK.md states: 100 bit times plus, per message, 200
    bit times and 20 per frame."""
    bits = RUN_LEAD + sum(RUN_MSG + RUN_FRAME * (len(a) + len(b)) for a, b in map(wire, msgs))
    return int(bits * bit(clk_hz)) + 1


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(msgs, clk_hz, rise=2, lead=LEAD_BITS, frame_idle=0, gap=GAP_BITS, between=0):
    """The judge's own waveform: low from reset, high at cycle `rise`, `lead`
    bit times of idle, then each message's frames with `frame_idle` bit
    times between frames, `gap` before the value packet and `between`
    after each message. Returns (edges, t_end)."""
    t = bit(clk_hz)
    edges = [(0, 0), (rise, 1)]
    pos = rise / t + lead            # in bit times

    def put(v, at):
        c = int(round(at * t))
        if edges[-1][1] != v:
            edges.append((c, v))

    for msg in msgs:
        head, val = wire(msg)
        for k, b in enumerate(head + val):
            if k == len(head):
                pos += gap - (frame_idle if k else 0)
            for i, v in enumerate([0] + [(b >> j) & 1 for j in range(8)] + [1]):
                put(v, pos + i)
            pos += 10 + frame_idle
        pos += between - frame_idle
    return edges, int(round((pos + 20) * t))


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(arm_itm texts in order, problems): problems are uart warnings and
    breaks and any annotation that speaks of an error."""
    anns = pj.decode(vcd, STACK)
    got = [a.text for a in anns if a.pd.startswith("arm_itm")]
    problems = [a for a in anns if (a.pd.startswith("uart") and ("arning" in a.row or "reak" in a.row))
                or "rror" in a.text or "Unhandled" in a.text or "Overflow" in a.text]
    return got, problems


def timing_problems(edges, clk_hz, msgs, t_end):
    """What TASK.md's timing rules forbid, measured on the edges (cycles).
    Bit time T = clk/115200; tolerance TOL * T on every limit."""
    t = bit(clk_hz)
    tol = TOL * t
    bad = []
    if not edges or edges[0][1] != 0:
        return ["the line is not low at reset"]
    if len(edges) < 2:
        return ["the line never leaves its reset level"]
    rise = edges[1][0]
    falls = [c for c, v in edges[2:] if v == 0]

    times = [c for c, _ in edges]

    def level(at):
        return edges[bisect.bisect_right(times, at) - 1][1]

    want = []                       # (byte, kind) kind: 'first', 'in', 'value', 'next'
    for i, msg in enumerate(msgs):
        head, val = wire(msg)
        for k, b in enumerate(head + val):
            want.append((b, "value" if k == len(head) else ("in" if k else ("first" if i == 0 else "next"))))
    starts = []
    i = 0
    while i < len(falls):
        s = falls[i]
        starts.append(s)
        # every edge before s + 9.5 T is a data or stop edge on the bit grid
        inside = times[bisect.bisect_right(times, s):bisect.bisect_left(times, s + 9.5 * t)]
        for c in inside:
            off = c - s
            if abs(off - round(off / t) * t) > tol:
                bad.append("frame at cycle %d: edge %.2f bit times after the start edge" % (s, off / t))
        b = 0
        for j in range(8):
            b |= level(s + (1.5 + j) * t) << j
        if level(s + 9.5 * t) != 1:
            bad.append("frame at cycle %d: stop bit low" % s)
        if len(starts) <= len(want) and b != want[len(starts) - 1][0]:
            bad.append("frame %d at cycle %d: byte 0x%02X, sent 0x%02X"
                       % (len(starts) - 1, s, b, want[len(starts) - 1][0]))
        i += 1
        while i < len(falls) and falls[i] < s + 9.5 * t:
            i += 1
        if i < len(falls) and falls[i] < s + 10 * t - tol:
            bad.append("frame at cycle %d: the next start edge %.2f bit times after this one"
                       % (s, (falls[i] - s) / t))
    if len(starts) != len(want):
        bad.append("%d frames on the line, %d sent" % (len(starts), len(want)))
    if edges[-1][1] != 1:
        bad.append("the line is low at the end of the run")
    if starts and starts[0] - rise < LEAD_BITS * t - tol:
        bad.append("first start edge %.2f bit times after the line went high, want >= %d"
                   % ((starts[0] - rise) / t, LEAD_BITS))
    for k in range(1, min(len(starts), len(want))):
        idle = (starts[k] - (starts[k - 1] + 10 * t)) / t
        kind = want[k][1]
        if kind == "in" and idle > FRAME_IDLE_MAX + TOL:
            bad.append("frame %d: %.2f bit times idle inside a message, want <= %d" % (k, idle, FRAME_IDLE_MAX))
        if kind == "value" and idle < GAP_BITS - TOL:
            bad.append("frame %d: %.2f bit times idle before the value packet, want >= %d" % (k, idle, GAP_BITS))
    if starts and starts[-1] + 10 * t > t_end:
        bad.append("the last frame ends after the run")
    return bad


# ---------------------------------------------------------------- runs

_RUNS = {}


def run_fw(clk_hz, path=None):
    """Thread 0 runs the firmware with every message queued in its inbox at
    once (the host puts a byte in every 64 cycles while there is room)."""
    key = (clk_hz, path)
    if key not in _RUNS:
        fw = path or pj.fw_path(FW)
        if not os.path.exists(fw):
            pytest.fail("%s does not exist yet (TASK.md: the firmware file is %s)" % (fw, FW))
        msgs = messages()
        rig = pj.Rig(fw, clk_hz)
        rig.send(inbox(msgs))
        rig.run(cycles=run_cycles(msgs, clk_hz))
        _RUNS[key] = (rig, msgs)
    return _RUNS[key]


def timing_report(path, clk_hz=None):
    """keyerasm --check-timing, at the file's own CLK_HZ when clk_hz is None."""
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    if clk_hz is not None:
        cmd[3:3] = ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", (None,) + pj.CLOCKS)
def test_arm_itm_fits(clk_hz):
    fw = pj.fw_path(FW)
    if not os.path.exists(fw):
        pytest.fail("%s does not exist yet" % fw)
    if clk_hz is not None:
        _, _, words = pj.assemble(fw, clk_hz)
        assert words <= 256, "%d words" % words
    ok, report = timing_report(fw, clk_hz)
    assert ok, report
    lines = [ln for ln in report.splitlines() if ln.split() and ln.split()[0] in BAD_TIMING]
    assert not lines, "check-timing lines the CI refuses, waived or not:\n" + "\n".join(lines)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_arm_itm_decodes(clk_hz, tmp_path):
    rig, msgs = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "swo.vcd", {"swo": SWO}))
    assert not problems, problems[:5]
    assert got == expected(msgs), "sent %s\nsigrok read %s" % (expected(msgs), got)


def test_arm_itm_timing():
    for clk in pj.CLOCKS:
        rig, msgs = run_fw(clk)
        bad = timing_problems(rig.edges(SWO), clk, msgs, rig.cycle)
        assert not bad, "at %d Hz: %s" % (clk, bad[:8])


@pj.need_sigrok()
def test_arm_itm_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, msgs = run_fw(clk)
    e = rig.edges(SWO)
    start = next(c for c, v in e[2:] if v == 0)                  # the first start edge
    t = bit(clk)
    broken = pj.invert(e, int(start + 3 * t), int(start + 4 * t))    # data bit 2 of the first header
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"swo": SWO}, edges={"swo": broken}))
    assert got != expected(msgs)


@pj.need_sigrok()
def test_arm_itm_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    want = expected(msgs)
    budget = run_cycles(msgs, clk)
    # back to back, and every limit TASK.md gives at once
    for n, kw in enumerate((dict(), dict(lead=LEAD_BITS, frame_idle=FRAME_IDLE_MAX, gap=GAP_BITS, between=60))):
        edges, t_end = model_edges(msgs, clk, **kw)
        assert t_end <= budget, (kw, t_end, budget)
        assert not timing_problems(edges, clk, msgs, t_end), (kw, timing_problems(edges, clk, msgs, t_end))
        got, problems = decoded(pj.write_vcd(tmp_path / ("m%d.vcd" % n), clk, {"swo": edges}, t_end))
        assert not problems and got == want, (kw, got, problems)
    # at the RTL clock and the bench's 1 MS/s resolution
    edges, t_end = model_edges(msgs, RTL_CLK_HZ, rise=1)
    got, problems = decoded(pj.write_vcd(tmp_path / "r.vcd", RTL_CLK_HZ, {"swo": edges}, t_end, res_ns=1000))
    assert not problems and got == want, (got, problems)
    # a broken copy fails
    edges, t_end = model_edges(msgs, clk)
    start = edges[2][0]
    broken = pj.invert(edges, int(start + 3 * bit(clk)), int(start + 4 * bit(clk)))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"swo": broken}, t_end))
    assert got != want
    assert timing_problems(broken, clk, msgs, t_end)
    # the value gap is the decoder's need: too short and the text never shows
    edges, t_end = model_edges(msgs, clk, gap=100)
    got, _ = decoded(pj.write_vcd(tmp_path / "mg.vcd", clk, {"swo": edges}, t_end))
    assert got != want
    assert any("before the value" in p for p in timing_problems(edges, clk, msgs, t_end))
    # the other limits are caught
    for kw, what in ((dict(frame_idle=FRAME_IDLE_MAX + 1), "inside a message"),
                     (dict(lead=LEAD_BITS - 1), "first start edge")):
        edges, t_end = model_edges(msgs, clk, **kw)
        assert any(what in p for p in timing_problems(edges, clk, msgs, t_end)), kw


@pj.need_sigrok()
def test_arm_itm_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"swo": SWO}))
    assert got != expected(msgs)
    assert timing_problems(rig.edges(SWO), pj.CLOCKS[0], msgs, rig.cycle)


# ---------------------------------------------------------------- RTL and bench

RTL_MSG = (1, b"Keyer", bytes([0xEF, 0xBE]))      # shows as 1: "Keyer", then 1: 0xbeef


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one message
    of 10 inbox bytes, judged on the decode alone."""
    clk = int(clk_hz)
    msgs = [RTL_MSG]
    want = expected(msgs)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"swo": SWO}))
        assert not problems, problems[:5]
        assert got == want, "sent %s, sigrok read %s" % (want, got)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(msgs), models=[],
                cycles=run_cycles(msgs, clk), pins={"swo": SWO}, check=check)


@pj.need_sigrok()
def test_arm_itm_rtl_case():
    """rtl_case(RTL_CLK_HZ) on the golden model, as test/test_catalogue.py
    runs it."""
    case = rtl_case(RTL_CLK_HZ)
    fw = pj.fw_path(case["fw"])
    if not os.path.exists(fw):
        pytest.fail("%s does not exist yet" % fw)
    rig = pj.Rig(fw, case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
