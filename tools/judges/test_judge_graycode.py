"""Hidden judge, catalogue protocol 34: `graycode` (a quadrature rotary
encoder, the two-bit Gray code). Keyer plays the encoder: channel A on uo5,
channel B on uo6. Each inbox byte of thread 0 is a signed move (two's
complement, -128..+127 steps); the firmware turns the shaft that many steps
at one step (one Gray-code state) every T = 10 us, A leading B for a
positive move. sigrok's `graycode` decoder (d0 = A, d1 = B, options at their
defaults) must count the positions the judge expects. TASK.md is the sheet.

The decoder annotates a value when it changes, for the value it leaves
(pd.py, Value.set), so the position the shaft rests on last is never shown:
every run ends with one more +1 move (SENTINEL) so that every position of
the content is.
"""

import functools
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "graycode.s"
A = 21                     # uo5, channel A, decoder d0
B = 22                     # uo6, channel B, decoder d1
PINS = {"a": A, "b": B}
STEP_HZ = 100_000          # one state every 10 us (K34.1, K34.4: 25 kHz count frequency)
SENTINEL = 0x01            # the judge's last move: shows the last position of the content
REST = 30                  # states of rest between messages
LATENCY = 2                # first step of a message within 2 T of its first byte
GRAY = [(0, 0), (1, 0), (1, 1), (0, 1)]    # (A, B) at phase 0..3; +1 = A leads B


def step_cycles(clk_hz):
    return clk_hz // STEP_HZ


def tol_cycles(clk_hz):
    return max(1, step_cycles(clk_hz) // 100)          # 1 % of a state


def messages():
    rng = random.Random(34)
    return [bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9))) for _ in range(4)]


def moves(data):
    return [b - 256 if b >= 128 else b for b in data]


def positions(data, start=0):
    """Every position the shaft visits, from `start`, one per step."""
    out = [start]
    for m in moves(data):
        s = 1 if m > 0 else -1
        for _ in range(abs(m)):
            out.append(out[-1] + s)
    return out


def nsteps(data):
    return sum(abs(m) for m in moves(data))


def traffic():
    """The judge's messages in order: the content, then the sentinel."""
    return messages() + [bytes([SENTINEL])]


def expected():
    return positions(b"".join(traffic()))


def fw_or_fail(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the firmware has not been handed in "
                    "(set KEYER_FW_DIR to the directory that holds it)" % p)
    return p


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(positions, problems): the Counts row of sigrok's graycode, and every
    annotation that marks a fault (a skipped state, +-pi, or a 0 increment),
    or a Phases annotation that disagrees with its count."""
    anns = pj.decode(vcd, ["graycode:d0=a:d1=b"])
    counts = [a for a in anns if a.row == "Counts"]
    phases = [a for a in anns if a.row == "Phases"]
    incs = [a for a in anns if a.row == "Increments"]
    problems = [a for a in incs if a.text not in ("+1", "-1")]
    got = [int(a.text) for a in counts]
    ph = {a.start: int(a.text) for a in phases}
    problems += [a for a in counts if a.start in ph and ph[a.start] != int(a.text) % 4]
    return got, problems


def check_positions(got, problems, want):
    """The decoder shows every position but the last one rested on."""
    assert not problems, "fault annotations: %s" % (problems[:5],)
    assert got == want[:-1], (
        "sigrok's count row differs from the moves sent: %d positions read, %d expected; "
        "first difference at position %s (read %s, expected %s)"
        % (len(got), len(want) - 1,
           next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want) - 1)),
           got[:12], want[:12]))


# ---------------------------------------------------------------- timing

def merged(ea, eb):
    """[(cycle, 'a'|'b'), ...]: every change of A or B after cycle 0."""
    out = [(c, "a") for c, _ in ea[1:]] + [(c, "b") for c, _ in eb[1:]]
    return sorted(out)


def timing_faults(ea, eb, groups, starts, clk_hz):
    """What the sheet's timing rules (TASK.md, Timing) find on the edges.
    groups: steps per message in order; starts: the cycle each message's
    first byte was queued."""
    t, tol = step_cycles(clk_hz), tol_cycles(clk_hz)
    out = []
    if ea[0][1] or eb[0][1]:
        out.append("A or B is not 0 at reset")
    e = merged(ea, eb)
    cyc = [c for c, _ in e]
    dup = sorted({c for c in cyc if cyc.count(c) > 1})
    if dup:
        out.append("A and B change in the same cycle at %s" % dup[:5])
    if len(e) != sum(groups):
        out.append("%d edges on A and B for %d steps" % (len(e), sum(groups)))
        return out
    for (c0, _), (c1, _) in zip(e, e[1:]):
        if c1 - c0 < t - tol:
            out.append("state of %d cycles at %d, shorter than T - 1%% = %d" % (c1 - c0, c0, t - tol))
    i = 0
    for n, s in zip(groups, starts):
        if n == 0:
            continue
        g = cyc[i:i + n]
        if g[0] - s > LATENCY * t:
            out.append("first step %d cycles after the message was queued (at most %d)" % (g[0] - s, LATENCY * t))
        if g[0] < s:
            out.append("a step at %d before its message was queued at %d" % (g[0], s))
        for c0, c1 in zip(g, g[1:]):
            if c1 - c0 > t + tol:
                out.append("state of %d cycles at %d inside a message, longer than T + 1%% = %d"
                           % (c1 - c0, c0, t + tol))
        i += n
    return out


# ---------------------------------------------------------------- runs

def schedule(rig_or_none, clk_hz, run):
    """Queue each message, let it play out, rest; returns (groups, starts)."""
    t = step_cycles(clk_hz)
    groups, starts, now = [], [], 0
    for msg in traffic():
        n = nsteps(msg)
        starts.append(now if rig_or_none is None else rig_or_none.cycle)
        groups.append(n)
        span = len(msg) * pj.HOST_GAP + (n + LATENCY + REST) * t
        now = run(msg, span, now)
    return groups, starts


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, path=None):
    rig = pj.Rig(fw_or_fail(path), clk_hz)

    def go(msg, span, now):
        rig.send(msg)
        rig.run(cycles=span)
        return rig.cycle

    groups, starts = schedule(rig, clk_hz, go)
    return rig, groups, starts


def model_edges(clk_hz, short_at=None):
    """The judge's own waveform: the sheet's ideal encoder. Each message
    starts its first step T after it is queued; `short_at` makes that one
    state 2 % short (a timing fault)."""
    t = step_cycles(clk_hz)
    ea, eb = [(0, 0)], [(0, 0)]
    p = [0]
    k = [0]

    def go(msg, span, now):
        c = now
        for m in moves(msg):
            for _ in range(abs(m)):
                c += t
                if short_at is not None and k[0] == short_at:
                    c -= t // 50
                k[0] += 1
                p[0] += 1 if m > 0 else -1
                a, b = GRAY[p[0] % 4]
                if a != ea[-1][1]:
                    ea.append((c, a))
                if b != eb[-1][1]:
                    eb.append((c, b))
        return now + span

    groups, starts = schedule(None, clk_hz, go)
    end = starts[-1] + (groups[-1] + LATENCY + REST) * t + pj.HOST_GAP
    return ea, eb, groups, starts, end


def broken(edges):
    """A's level inverted for three states from half a state after its first
    edge: one extra step forward and the next ones counted backwards."""
    c0 = edges[1][0] + 1
    return pj.invert(edges, c0, c0 + 3 * (edges[2][0] - edges[1][0] if len(edges) > 2 else 1000))


# ---------------------------------------------------------------- tests

FAULT_LINE = re.compile(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", re.M)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_graycode_fits(clk_hz):
    path = fw_or_fail()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not FAULT_LINE.search(report), "a LATE, UNBOUNDED or LIMIT line, even waived:\n" + report
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    plain = (p.stdout + p.stderr).strip()
    assert p.returncode == 0, "--check-timing with no -D:\n" + plain
    assert not FAULT_LINE.search(plain), "with no -D, a LATE, UNBOUNDED or LIMIT line:\n" + plain


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_graycode_decodes(clk_hz, tmp_path):
    rig, _, _ = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "enc.vcd", PINS))
    check_positions(got, problems, expected())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_graycode_timing(clk_hz):
    """TASK.md, Timing: every state at least T - 1 %; inside a message
    every state T within 1 %; a message's first step within 2 T of its
    first byte; A and B never change in one cycle; no edge but the steps."""
    rig, groups, starts = run_fw(clk_hz)
    faults = timing_faults(rig.edges(A), rig.edges(B), groups, starts, clk_hz)
    assert not faults, faults[:8]


@pj.need_sigrok()
def test_graycode_broken(tmp_path):
    rig, _, _ = run_fw(pj.CLOCKS[0])
    ea = rig.edges(A)
    assert len(ea) > 2, "no steps on A"
    got, problems = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"a": broken(ea)}))
    assert got != expected()[:-1] or problems


@pj.need_sigrok()
def test_graycode_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    ea, eb, groups, starts, end = model_edges(clk)
    assert not timing_faults(ea, eb, groups, starts, clk)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"a": ea, "b": eb}, end))
    check_positions(got, problems, expected())
    got, problems = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"a": broken(ea), "b": eb}, end))
    assert got != expected()[:-1] or problems
    sa, sb, _, _, _ = model_edges(clk, short_at=40)
    assert timing_faults(sa, sb, groups, starts, clk), "a 2 % short state passed the timing check"
    ea5, eb5, g5, s5, _ = model_edges(pj.CLOCKS[1])
    assert not timing_faults(ea5, eb5, g5, s5, pj.CLOCKS[1])
    both = [eb[0], (ea[1][0], eb[1][1])] + eb[2:]          # B's first edge moved onto A's
    assert any("same cycle" in f for f in timing_faults(ea, both, groups, starts, clk))
    got, problems = decoded(pj.write_vcd(tmp_path / "ms.vcd", clk, {"a": ea, "b": both}, end))
    assert problems, "A and B changing together gave no fault annotation"


@pj.need_sigrok()
def test_graycode_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, _, _ = run_fw(pj.CLOCKS[0], str(null))
    got, problems = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != expected()[:-1] or problems
    assert timing_faults(rig.edges(A), rig.edges(B), *run_fw(pj.CLOCKS[0], str(null))[1:], pj.CLOCKS[0])


RTL_MSG = bytes([3, 0xFE, 5, 0xF9, 2, 0x00, 4, SENTINEL])   # +3 -2 +5 -7 +2 0 +4, then the sentinel


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's 50 MHz, recorded at 1 MS/s:
    a state of 10 us is 10 samples). One short message in the inbox before
    the run; the check decodes the recording only."""
    clk = clk_hz
    want = positions(RTL_MSG)

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        check_positions(got, problems, want)

    cycles = (nsteps(RTL_MSG) + LATENCY + 4) * step_cycles(clk)
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(RTL_MSG), models=[],
                cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_graycode_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_or_fail(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
