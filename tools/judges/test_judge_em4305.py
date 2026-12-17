"""Judge for catalogue protocol 40: `em4305`, the EM Microelectronic
EM4205/EM4305 125 kHz transponder (TASK.md, facts.md K40.*).

sigrok's `em4305` decoder reads one line: the reader's 125 kHz field,
counted edge by edge. It decodes the reader's commands (the forward link),
sent as field stops (gaps in the carrier). It does not read the tag's
answer. So Keyer plays the reader: uo5 is a logic-level 125 kHz antenna
drive, and a command is a first field stop, then 1 bits (32 FC of carrier)
and 0 bits (18 FC of carrier and a 16 FC gap).

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing passes,
  and its report (also with no -D) has no LATE, UNBOUNDED or LIMIT line,
  waived or not;
- decodes: sigrok's `em4305` (default options, coilfreq 125000) reads each
  command's name, address and data rows, every parity OK and the stop bit,
  and its bit row is exactly the commands' bits;
- timing: the carrier, the lead-in, the first field stop, the 0 and 1
  bits, the time between commands and the outbox replies, measured on the
  edges (what the decoder does not check, or checks more loosely);
- broken: a gap split in two does not decode to the same commands;
- self-checks: the judge's own waveform passes, broken copies fail, and a
  firmware that only halts fails.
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

FW = "em4305.s"
PIN = 16 + 5               # uo5: the reader's field (carrier) drive
FIELD_HZ = 125_000         # K40.21: 125 kHz carrier; 1 FC = one carrier period
RTL_CLK_HZ = 6_000_000     # RTL lockstep: 48 cycles a FC (F-005, wire timing stays real)

# Commands (K40.8): the value is cc0 cc1 cc2 read as a binary number, which
# is also the index into the decoder's command table.
NAMES = {1: "Login", 2: "Write word", 5: "Disable", 6: "Protect"}
CMD_TEXTS = ("Invalid", "Login", "Write word", "Read word", "Disable", "Protect")

# Timing, in FC (carrier periods), TASK.md section "Timing".
LEAD = (500, 550)          # carrier before the first field stop (K40.17, decoder > 300)
FFS = (55, 100)            # first field stop (K40.5, K40.6)
FFS_NOM = 60
ONE = 32                   # a 1: 32 FC of carrier (K40.2)
ZERO_ON = (17, 19)         # a 0: carrier part (K40.3, K40.6b)
ZERO_ON_NOM = 18
ZERO_GAP = (15, 23)        # a 0: gap (K40.4; decoder needs more than 14.5 after a 1)
ZERO_GAP_NOM = 16
BETWEEN = (2000, 2100)     # carrier between a command's last gap and the next FFS (K40.18-20)
TAIL = 400                 # carrier the judge records after the last command (decoder: > 300)
GAP_MIN = 2                # a low time longer than this (FC) is a gap, not a carrier half
HALF_TOL = 0.10            # carrier high and low halves: 0.5 FC +- 10 %
PERIOD_TOL = 0.01          # carrier period: 1 FC +- 1 %
TOL_CYC = 2                # or +- 2 cycles, whichever is larger
FS_MIN = 0.25              # tolerance of a run or gap length, in FC


def fc(clk_hz):
    assert clk_hz % FIELD_HZ == 0, "CLK_HZ %d is not a whole number of cycles a FC" % clk_hz
    return clk_hz // FIELD_HZ


def fw():
    p = pj.fw_path(FW)
    assert os.path.exists(p), "%s does not exist: the firmware has not been written yet" % p
    return p


# ---------------------------------------------------------------- content

def rev8(b):
    return int("{:08b}".format(b)[::-1], 2)


def frame(cmd):
    """The inbox bytes of one command: C, A (Write word only), D0..D3."""
    c, a, d = cmd
    return [c] + ([a] if c == 2 else []) + list(d)


def cmd_bits(cmd):
    """The bits on the air, first first (K40.7-K40.12)."""
    c, a, d = cmd
    cc = [(c >> 2) & 1, (c >> 1) & 1, c & 1]
    b = [0] + cc + [sum(cc) & 1]
    if c == 2:
        aa = [(a >> i) & 1 for i in range(4)] + [0, 0]
        b += aa + [sum(aa) & 1]
    for x in d:
        row = [(x >> i) & 1 for i in range(8)]
        b += row + [sum(row) & 1]
    col = d[0] ^ d[1] ^ d[2] ^ d[3]
    b += [(col >> i) & 1 for i in range(8)] + [0]
    return "".join(map(str, b))


def expected(cmd):
    """What the decoder shows: the name, the address (Write word), and each
    data row as a byte whose most significant bit is the row's first bit
    sent (so D0 = bit 0 of the host byte shows as bit 7)."""
    c, a, d = cmd
    return (NAMES[c], a if c == 2 else None, [rev8(x) for x in d])


def decodable(cmd):
    """The decoder leaves write mode after 300 FC of carrier without a gap,
    so a command with nine 1 bits in a row cannot be decoded (TASK.md)."""
    return "1" * 9 not in cmd_bits(cmd)


def random_cmd(rng, c):
    while True:
        d = [0xFF] * 4 if c == 5 else [rng.randrange(256) for _ in range(4)]
        cmd = (c, rng.randrange(16) if c == 2 else 0, d)
        if decodable(cmd):
            return cmd


def messages():
    rng = random.Random(40)
    return [random_cmd(rng, c) for c in (2, 1, 6, 2, 5)]


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(cmds, clk_hz, lead=520, ffs=FFS_NOM, on0=ZERO_ON_NOM, gap0=ZERO_GAP_NOM,
                between=2020, tail=TAIL, acks=None):
    """The reader's carrier as TASK.md describes it: periods start with a
    rising edge, high for half a FC; a gap of g FC follows a whole period.
    acks, a list, gets (cycle, byte) where the firmware would reply."""
    f = fc(clk_hz)
    e, t = [(0, 0)], 0

    def carrier(n):
        nonlocal t
        for _ in range(n):
            e.append((t, 1))
            e.append((t + f // 2, 0))
            t += f

    carrier(lead)
    for i, cmd in enumerate(cmds):
        t += ffs * f
        for bit in cmd_bits(cmd):
            if bit == "1":
                carrier(ONE)
            else:
                carrier(on0)
                t += gap0 * f
        if acks is not None:
            acks.append((t + f, cmd[0]))
        carrier(between if i + 1 < len(cmds) else tail)
    return e, t


# ---------------------------------------------------------------- sigrok

def decoded(vcd):
    """(commands, bits, problems, first field stops): the decoder's commands
    as (name, address, [data rows]), its bit row as a string, every warning
    or error annotation, and the number of first field stops."""
    anns = pj.decode(vcd, ["em4305:data=data:coilfreq=%d" % FIELD_HZ])
    cmds, problems, ffs = [], [], 0
    for a in anns:
        t = a.text
        low = t.lower()
        if "fail" in low or "error" in low or "invalid" in low:
            problems.append(a)
        if t == "First field stop":
            ffs += 1
        if a.row != "Fields":
            continue
        if t in CMD_TEXTS:
            cmds.append([t, None, []])
        elif cmds and t.startswith("Addr: "):
            cmds[-1][1] = int(t[6:])
        elif cmds and t.startswith("Data: "):
            cmds[-1][2].append(int(t[6:], 16))
    bits = "".join(a.text for a in anns if a.row == "Bits")
    return [tuple(c) for c in cmds], bits, problems, ffs


def judge_decode(vcd, cmds, exact_ffs=True):
    got, bits, problems, ffs = decoded(vcd)
    want = [expected(c) for c in cmds]
    assert not problems, "decoder problems: %s" % [(round(a.start / 1e3), a.text) for a in problems[:5]]
    assert got == want, "sent %s, sigrok read %s" % (want, got)
    assert bits == "".join(cmd_bits(c) for c in cmds), "the decoder's bit row differs from the commands' bits"
    if exact_ffs:
        assert ffs == len(cmds), "%d first field stops for %d commands" % (ffs, len(cmds))


# ---------------------------------------------------------------- timing

def carrier_runs(edges, f):
    """[(first rising edge, last falling edge)] of each stretch of carrier;
    a low time longer than GAP_MIN FC ends a stretch. Also the problems of
    the carrier itself (halves and periods)."""
    probs = []
    rises = [c for c, v in edges if v == 1 and c > 0]
    falls = [c for c, v in edges if v == 0 and c > 0]
    if not rises:
        return [], ["no carrier at all"]
    runs, start = [], rises[0]
    half_tol = max(HALF_TOL * f / 2, TOL_CYC)
    per_tol = max(PERIOD_TOL * f, TOL_CYC)
    fi = 0
    for i, r in enumerate(rises):
        while fi < len(falls) and falls[fi] < r:
            fi += 1
        fall = falls[fi] if fi < len(falls) else None
        if fall is not None and abs(fall - r - f / 2) > half_tol and len(probs) < 10:
            probs.append("carrier high for %d cycles at %d (want %d +- %d)" % (fall - r, r, f // 2, half_tol))
        nxt = rises[i + 1] if i + 1 < len(rises) else None
        if nxt is None:
            if fall is not None:
                runs.append((start, fall))
            break
        low = nxt - fall
        if low > GAP_MIN * f:
            runs.append((start, fall))
            start = nxt
        else:
            if abs(low - f / 2) > half_tol and len(probs) < 10:
                probs.append("carrier low for %d cycles at %d (want %d +- %d)" % (low, fall, f // 2, half_tol))
            if abs(nxt - r - f) > per_tol and len(probs) < 10:
                probs.append("carrier period %d cycles at %d (want %d +- %d)" % (nxt - r, r, f, per_tol))
    return runs, probs


def timing_problems(edges, clk_hz, cmds, t_end, acks=None):
    """Every way the recording departs from TASK.md's timing; [] if none.
    acks: [(cycle, byte)] of the outbox, or None to skip that check."""
    f = fc(clk_hz)
    runs, probs = carrier_runs(edges, f)
    if not runs:
        return probs
    if runs[0][0] > f:
        probs.append("the carrier starts %.1f FC after the start (at most 1 FC)" % (runs[0][0] / f))
    length = [(b - a) / f + 0.5 for a, b in runs]           # FC of carrier in each stretch
    gaps = [(runs[i + 1][0] - runs[i][1]) / f - 0.5 for i in range(len(runs) - 1)]

    def within(x, lo_hi):
        return lo_hi[0] - FS_MIN <= x <= lo_hi[1] + FS_MIN

    if not within(length[0], LEAD):
        probs.append("lead-in %.2f FC of carrier before the first field stop (want %s)" % (length[0], LEAD))
    i = 0                       # index of the gap that should be the next first field stop
    ffs_at, last_end = [], []   # cycle where each FFS begins, and where each command's last gap ends
    for n, cmd in enumerate(cmds):
        want = cmd_bits(cmd)
        if i >= len(gaps):
            probs.append("command %d: no first field stop" % n)
            return probs
        ffs_at.append(runs[i][1])
        if not within(gaps[i], FFS):
            probs.append("command %d: first field stop %.2f FC (want %s)" % (n, gaps[i], FFS))
        bits = ""
        j = i + 1
        while len(bits) < len(want):
            if j >= len(gaps):
                probs.append("command %d: the recording ends after %d of %d bits" % (n, len(bits), len(want)))
                return probs
            run, g = length[j], gaps[j]
            k = int(round((run - ZERO_ON_NOM) / ONE))
            x = run - k * ONE
            if k < 0 or not within(x, ZERO_ON):
                probs.append("command %d bit %d: %.2f FC of carrier before a gap is not 32 k + %s"
                             % (n, len(bits), run, ZERO_ON))
                return probs
            if not within(g, ZERO_GAP):
                probs.append("command %d bit %d: gap of %.2f FC (want %s)" % (n, len(bits) + k, g, ZERO_GAP))
            bits += "1" * k + "0"
            j += 1
        if bits != want:
            probs.append("command %d: bits on the air %s, want %s" % (n, bits, want))
        last_end.append(runs[j][0])
        after = length[j] if j < len(gaps) else (t_end - runs[j][0]) / f
        if n + 1 < len(cmds):
            if not within(after, BETWEEN):
                probs.append("command %d: %.2f FC of carrier before the next command (want %s)"
                             % (n, after, BETWEEN))
        elif j < len(gaps):
            probs.append("a gap of %.2f FC after the last command" % gaps[j])
        i = j
    if acks is not None:
        if [b for _, b in acks] != [c[0] for c in cmds]:
            probs.append("outbox %s, want %s" % ([b for _, b in acks], [c[0] for c in cmds]))
        for n, (at, _) in enumerate(acks[:len(cmds)]):
            if at < last_end[n] or (n + 1 < len(ffs_at) and at > ffs_at[n + 1]):
                probs.append("command %d: outbox byte at cycle %d; its last gap ends at %d, the next FFS starts at %s"
                             % (n, at, last_end[n], ffs_at[n + 1] if n + 1 < len(ffs_at) else "-"))
    return probs


# ---------------------------------------------------------------- running the firmware

def run_cycles(cmds, clk_hz, lead=LEAD[1], between=BETWEEN[1], tail=TAIL):
    """An upper bound on the run, from the widest windows."""
    f = fc(clk_hz)
    fcs = lead + tail + len(cmds) * (FFS[1] + between)
    for c in cmds:
        b = cmd_bits(c)
        fcs += b.count("1") * ONE + b.count("0") * (ZERO_ON[1] + ZERO_GAP[1])
    return fcs * f


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, path=None):
    """All commands queued at once; runs until the last outbox byte, then
    TAIL FC more. Returns (rig, cmds, acks)."""
    cmds = messages()
    rig = pj.Rig(path or fw(), clk_hz)
    for c in cmds:
        rig.send(frame(c))
    rig.run(until=lambda r: len(r.out[0]) >= len(cmds), limit=run_cycles(cmds, clk_hz))
    rig.run(cycles=TAIL * fc(clk_hz))
    acks = list(zip(rig.out_at[0], rig.out[0]))
    return rig, cmds, acks


def timing_report(path, clk_hz=None):
    """keyerasm --check-timing, with -D CLK_HZ=clk_hz or with no -D."""
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    if clk_hz:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", (None,) + pj.CLOCKS)
def test_em4305_fits(clk_hz):
    path = fw()
    with open(path) as fh:
        src = fh.read()
    assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src, re.M | re.I), \
        "the source must say .equ CLK_HZ, 60000000"
    _, _, words = pj.assemble(path, clk_hz or pj.CLOCKS[0])
    assert words <= 256
    if clk_hz:
        ok, report = pj.check_timing(path, clk_hz)
        assert ok, report
    rc, report = timing_report(path, clk_hz)
    assert rc == 0, report
    bad = [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "the repository's CI refuses these, waived or not:\n" + "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_em4305_decodes(clk_hz, tmp_path):
    rig, cmds, _ = run_fw(clk_hz)
    judge_decode(rig.vcd(tmp_path / "f.vcd", {"data": PIN}), cmds)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_em4305_timing(clk_hz):
    rig, cmds, acks = run_fw(clk_hz)
    probs = timing_problems(rig.edges(PIN), clk_hz, cmds, rig.cycle, acks)
    assert not probs, "\n".join(probs[:12])


@pj.need_sigrok()
def test_em4305_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, cmds, _ = run_fw(clk)
    e = rig.edges(PIN)
    f = fc(clk)
    if sum(1 for a, b in zip(e, e[1:]) if a[1] == 0 and a[0] > 0 and b[0] - a[0] > GAP_MIN * f) < 4:
        pytest.fail("the recording has fewer than 4 gaps: nothing to break (see test_em4305_timing)")
    broken = split_gap(e, f, 3)
    got, bits, _, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"data": PIN}, edges={"data": broken}))
    assert got != [expected(c) for c in cmds]


def split_gap(edges, f, nth):
    """A copy with 2 FC of carrier-level high in the middle of the nth gap
    (the FFS is gap 0): the decoder sees two short gaps instead of one."""
    lows = [(a[0], b[0]) for a, b in zip(edges, edges[1:]) if a[1] == 0 and a[0] > 0 and b[0] - a[0] > GAP_MIN * f]
    a, b = lows[nth]
    mid = (a + b) // 2
    return pj.invert(edges, mid - f, mid + f)


@pj.need_sigrok()
def test_em4305_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    cmds = messages()
    assert all(decodable(c) for c in cmds)
    acks = []
    e, t_end = model_edges(cmds, clk, acks=acks)
    judge_decode(pj.write_vcd(tmp_path / "m.vcd", clk, {"data": e}, t_end), cmds)
    assert timing_problems(e, clk, cmds, t_end, acks) == []
    # replies: a missing one, or one sent before the command's last gap ends
    assert timing_problems(e, clk, cmds, t_end, acks[:-1])
    assert timing_problems(e, clk, cmds, t_end, [(acks[0][0] - 2 * fc(clk), acks[0][1])] + acks[1:])
    # a gap split in two: neither the decode nor the timing passes
    b = split_gap(e, fc(clk), 3)
    got, _, _, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"data": b}, t_end))
    assert got != [expected(c) for c in cmds]
    assert timing_problems(b, clk, cmds, t_end)
    # the datasheet's own 14 FC gap: inside the standard, but sigrok loses
    # the 0 after a 1 (so TASK.md asks for 16)
    e14, t14 = model_edges(cmds, clk, gap0=14)
    with pytest.raises(AssertionError):
        judge_decode(pj.write_vcd(tmp_path / "m14.vcd", clk, {"data": e14}, t14), cmds)
    # timing outside the windows is caught even where sigrok still decodes
    for kw in (dict(lead=450), dict(ffs=50), dict(on0=21), dict(gap0=24), dict(between=1900)):
        ex, tx = model_edges(cmds, clk, **kw)
        assert timing_problems(ex, clk, cmds, tx), kw
    # the RTL clock and the bench clock: the model decodes there too
    for c in (RTL_CLK_HZ, 50_000_000):
        ec, tc = model_edges(cmds[:1], c)
        judge_decode(pj.write_vcd(tmp_path / ("c%d.vcd" % c), c, {"data": ec}, tc), cmds[:1])
        assert timing_problems(ec, c, cmds[:1], tc) == []


@pj.need_sigrok()
def test_em4305_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    cmds = messages()
    rig = pj.Rig(str(null), clk)
    for c in cmds:
        rig.send(frame(c))
    rig.run(cycles=100_000)
    got, bits, _, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"data": PIN}))
    assert got != [expected(c) for c in cmds]
    assert timing_problems(rig.edges(PIN), clk, cmds, rig.cycle)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): one Login.
    The recording may start long before the firmware (the bench): the pin is
    then low, and the decoder shows one extra first field stop, with no bits,
    at the carrier's first edge; check() allows that."""
    clk = clk_hz
    cmd = (1, 0, [0xDE, 0xAD, 0xBE, 0xEF])          # Login, password 0xEFBEADDE
    assert decodable(cmd)
    f = fc(clk)
    b = cmd_bits(cmd)
    fcs = LEAD[1] + FFS[1] + b.count("1") * ONE + b.count("0") * (ZERO_ON[1] + ZERO_GAP[1]) + 340

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"data": PIN}), [cmd], exact_ffs=False)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=frame(cmd), models=[],
                cycles=fcs * f, pins={"data": PIN}, check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", (RTL_CLK_HZ, 50_000_000))
def test_em4305_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs
    it (RTL_CLK_HZ) and at the bench's 50 MHz."""
    case = rtl_case(clk_hz)
    fw()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for m in case["models"]:
        rig.add(m)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
