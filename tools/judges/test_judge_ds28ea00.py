"""Judge for catalogue tier 2, T2-3: `ds28ea00` (Maxim DS28EA00 1-Wire
digital thermometer), decoded through sigrok's stack onewire_link ->
onewire_network -> ds28ea00 at the pinned commit.

Keyer is the DS28EA00 (the 1-Wire slave) on uio4, open drain. The judge's
Python model is the bus master and the pull-up: it sends resets, ROM and
function commands and reads the device's answers. Keyer answers resets with
presence pulses, sends its 64-bit ROM (family 42h, six serial bytes from the
host, CRC-8 it computes) after Read ROM, honours Match ROM, and sends its
scratchpad (eight bytes from the host, CRC-8 it computes, then 1s) after
Read Scratchpad. TASK.md is the writer's sheet; facts.md the sources (KT3.n).

Run from the judge directory:
    PYTHONPATH=<repo>/tools <repo>/.venv/bin/python -m pytest -q
"""

import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ds28ea00.s"
OWR = 4                          # uio4, pad pin 4 (bench set): the 1-Wire line
FAMILY = 0x42                    # KT3.1
RTL_CLK_HZ = 8_000_000           # nightly RTL run: one transaction is ~100k cycles
STACK = ["onewire_link:owr=owr", "onewire_network", "ds28ea00"]
SEED = 3
N_MSG = 3
FUNC_BE = "Function command: 0xbe 'Read scratchpad'"

# Master timing, in us (KT3.11 to KT3.17; the decoder's limits KT3.20).
RSTL = (490, 620)                # reset low; datasheet 480..640, decoder >= 480
RSTH = (490, 560)                # reset release to first slot; decoder needs >= 480
W1L = (5, 13)                    # write-1 low; datasheet 5..15, decoder 1 bit < 15
W0L = (61, 110)                  # write-0 low; datasheet 60..120
TRL = (5, 7)                     # read slot low; datasheet 5..15-delta
SLOT = 72                        # slot (fall to fall) at least; datasheet tSLOT >= 65
REC = 10                         # line high before the next fall at least; tREC >= 5
MSR = 13                         # master's read sample, after its fall; tMSR <= 15
MSP = 70                         # master's presence sample after reset rise; tMSP 68.1..75
LOAD_US = 1000                   # message queued -> its first reset

# What the device must meet (TASK.md), in us.
PDH = (15, 59)                   # reset rise -> presence fall (KT3.12; the decoder reads a fall at 60.0 as none)
PDL = (60, 240)                  # presence low (KT3.13)
R0_START = 4                     # read-0: pull low at most this long after the master's fall
R0_END = (20, 60)                # read-0: release this long after the master's fall


# ---------------------------------------------------------------- content

def crc8(data):
    """The 1-Wire CRC (KT3.3): X^8 + X^5 + X^4 + 1, register 0, LSB first."""
    c = 0
    for b in data:
        for i in range(8):
            mix = (c ^ (b >> i)) & 1
            c >>= 1
            if mix:
                c ^= 0x8C
    return c


def expand(msg):
    """(rom, scratchpad): the 8 ROM bytes and the 9 scratchpad bytes the
    device sends for a 14-byte host message."""
    msg = list(msg)
    rom = [FAMILY] + msg[:6]
    rom.append(crc8(rom))
    sp = msg[6:14]
    sp.append(crc8(sp))
    return rom, sp


def messages():
    rng = random.Random(SEED)
    return [bytes(rng.randrange(256) for _ in range(14)) for _ in range(N_MSG)]


def other_rom(rom, rng):
    """A valid ROM of the same family that is not the device's."""
    while True:
        r = [FAMILY] + [rng.randrange(256) for _ in range(6)]
        r.append(crc8(r))
        if r != rom:
            return r


def rom_text(rom):
    return "ROM: 0x%016x" % int.from_bytes(bytes(rom), "little")


# ---------------------------------------------------------------- the master's plan

class Plan:
    """The master's whole schedule in us from its origin. rng None: the
    fixed, shortest timing (rtl_case); otherwise every time is drawn from
    the ranges above."""

    def __init__(self, rng=None, t0=0.0):
        self.rng = rng
        self.t = float(t0)
        self.lows = []        # (fall, rise) of the master's own pull-downs
        self.sends = []       # (t, bytes) host messages
        self.samples = []     # (t, kind, expected level)
        self.resets = []      # (fall, rise)
        self.reads = []       # (fall, expected bit)
        self.writes = []      # (fall, bit)
        self.expect = []      # the ds28ea00 decoder's texts

    def u(self, rng_pair, fixed):
        if self.rng is None:
            return float(fixed)
        return round(self.rng.uniform(*rng_pair), 2)

    def reset(self):
        low, hold = self.u(RSTL, RSTL[0]), self.u(RSTH, RSTH[0])
        f, r = self.t, self.t + low
        self.lows.append((f, r))
        self.resets.append((f, r))
        self.samples.append((r + MSP, "presence after the reset at %.1f us" % f, 0))
        self.t = r + hold
        self.expect.append("Reset/presence: true")

    def write_byte(self, b):
        for i in range(8):
            bit = (b >> i) & 1
            low = self.u(W1L, 6) if bit else self.u(W0L, W0L[0] + 1)
            f = self.t
            self.lows.append((f, f + low))
            self.writes.append((f, bit))
            self.t = f + max(SLOT, low + REC) + self.u((0, 10), 0)

    def read_byte(self, b):
        for i in range(8):
            bit = (b >> i) & 1
            f = self.t
            self.lows.append((f, f + self.u(TRL, 6)))
            self.reads.append((f, bit))
            self.samples.append((f + MSR, "read slot at %.1f us" % f, bit))
            self.t = f + SLOT + self.u((3, 13), 0)

    def gap(self, us_pair, fixed):
        self.t += self.u(us_pair, fixed)

    # transactions
    def read_rom_scratchpad(self, rom, sp, extra_ff=True):
        """RST PD 33h <ROM> BEh <8 bytes> CRC [FFh]."""
        self.reset()
        self.write_byte(0x33)
        for b in rom:
            self.read_byte(b)
        self.expect.append(rom_text(rom))
        self.write_byte(0xBE)
        self.expect.append(FUNC_BE)
        for b in sp + ([0xFF] if extra_ff else []):
            self.read_byte(b)
            self.expect.append("Scratchpad data: 0x%02x" % b)

    def match_scratchpad(self, rom, answer):
        """RST PD 55h <ROM> BEh, then the bytes `answer` read back."""
        self.reset()
        self.write_byte(0x55)
        for b in rom:
            self.write_byte(b)
        self.expect.append(rom_text(rom))
        self.write_byte(0xBE)
        self.expect.append(FUNC_BE)
        for b in answer:
            self.read_byte(b)
            self.expect.append("Scratchpad data: 0x%02x" % b)


def plan_messages(msgs):
    p = Plan(random.Random(SEED + 1))
    rng = random.Random(SEED + 2)
    p.t = 50.0
    for msg in msgs:
        rom, sp = expand(msg)
        p.sends.append((p.t, bytes(msg)))
        p.t += LOAD_US
        p.read_rom_scratchpad(rom, sp)                      # all of the device's data
        p.gap((100, 300), 100)
        p.match_scratchpad(rom, sp)                         # selected: answers
        p.gap((100, 300), 100)
        p.match_scratchpad(other_rom(rom, rng), [0xFF, 0xFF])   # not selected: silent
        p.gap((150, 250), 200)
    return p


# ---------------------------------------------------------------- line models (Rig interface only)

class Master:
    """The bus master and the pull-up on OWR: pulls the line low per the
    plan (set_ext 0) and releases it (set_ext 1), samples the line, and
    queues host messages when the rig has a host (golden model only)."""

    def __init__(self, plan, origin_ns=0.0):
        self.plan = plan
        self.origin_ns = origin_ns
        self.ev = None
        self.i = 0
        self.next = 0
        self.got = []         # (t_us, what, expected, sampled)

    def _build(self, rig):
        o = self.origin_ns
        ev = []
        for f, r in self.plan.lows:
            ev.append((rig.cycles(o + f * 1000), 1, 0))
            ev.append((rig.cycles(o + r * 1000), 0, 1))
        for t, what, exp in self.plan.samples:
            ev.append((rig.cycles(o + t * 1000), 2, (t, what, exp)))
        for t, data in self.plan.sends:
            ev.append((rig.cycles(o + t * 1000), 3, data))
        ev.sort(key=lambda e: (e[0], e[1]))
        self.ev = ev
        self.next = ev[0][0] if ev else float("inf")

    def __call__(self, rig):
        if self.ev is None:
            self._build(rig)
        c = rig.cycle
        if c < self.next:
            return
        ev = self.ev
        while self.i < len(ev) and ev[self.i][0] <= c:
            _, kind, arg = ev[self.i]
            self.i += 1
            if kind in (0, 1):
                rig.set_ext(OWR, arg)
            elif kind == 2:
                t, what, exp = arg
                self.got.append((t, what, exp, rig.level(OWR)))
            else:
                rig.send(arg)
        self.next = ev[self.i][0] if self.i < len(ev) else float("inf")


class DriveLog:
    """What the core does to OWR each cycle (golden model only): 0 released,
    1 pulls low, 2 drives high."""

    def __init__(self):
        self.log = [(0, 0)]

    def __call__(self, rig):
        m = rig.m
        bit = 1 << OWR
        s = (2 if m.uio_out & bit else 1) if m.uio_oe & bit else 0
        if s != self.log[-1][1]:
            self.log.append((m.cycle, s))

    def intervals(self, t_end):
        lows, highs = [], []
        for (c0, s), (c1, _) in zip(self.log, self.log[1:] + [(t_end, 0)]):
            if s == 1:
                lows.append((c0, c1))
            elif s == 2:
                highs.append((c0, c1))
        return lows, highs


# ---------------------------------------------------------------- the judge's own device

def model_line(plan, clk, pdh=30.0, pdl=120.0, r0=(1.0, 30.0)):
    """The judge's own waveform: the plan's master plus an ideal DS28EA00.
    Returns (line edges, device low intervals in cycles, master samples)."""
    def cyc(us):
        return int(round(us * clk / 1e6))
    dev = [(r + pdh, r + pdh + pdl) for _, r in plan.resets]
    dev += [(f + r0[0], f + r0[1]) for f, b in plan.reads if b == 0]
    ivs = sorted([(cyc(a), cyc(b)) for a, b in plan.lows + dev])
    merged = []
    for a, b in ivs:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    edges = [(0, 1)]
    for a, b in merged:
        edges += [(a, 0), (b, 1)]

    def level(c):
        v = 1
        for a, b in merged:
            if a > c:
                break
            if a <= c < b:
                v = 0
        return v
    got = [(t, what, exp, level(cyc(t))) for t, what, exp in plan.samples]
    return edges, sorted((cyc(a), cyc(b)) for a, b in dev), got, cyc(plan.t)


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(ds28ea00 texts, problems): the top decoder's annotations, and every
    warning or error of any layer of the stack."""
    anns = pj.decode(vcd, STACK)
    bad = ("error", "unrecognized", "todo", "too short", "too long", "too early",
           "not long enough", "presence: false")
    problems = [a for a in anns if a.row.lower().startswith("warning")
                or any(w in a.text.lower() for w in bad)]
    return pj.texts(anns, pd="ds28ea00"), problems


def line_problems(edges, clk):
    """On the line alone: no low pulse between 14 and 20 us, the margin
    around the decoder's 15 us line between a 1 and a 0 (TASK.md)."""
    out = []
    for c0, n, v in pj.pulses(edges):
        us = n * 1e6 / clk
        if v == 0 and 14.0 <= us < 20.0:
            out.append("low pulse of %.2f us at %.1f us" % (us, c0 * 1e6 / clk))
    return out


def timing_problems(plan, clk, dev_lows, dev_highs, got, origin_ns=0.0):
    """The device side of the slot timing, on the core's own drive (the
    line alone cannot show when the device started pulling while the
    master was also low), and the master's samples."""
    def us(c):
        return c * 1e6 / clk - origin_ns / 1000.0
    tol = 2e6 / clk + 0.01
    out = []
    for a, b in dev_highs:
        out.append("drives OWR high at %.2f us (the line is open drain)" % us(a))
    win = []    # [kind, ref, start lo, start hi, used]
    for _, r in plan.resets:
        win.append(["presence", r, r + PDH[0], r + PDH[1], False])
    for f, bit in plan.reads:
        if bit == 0:
            win.append(["0 bit", f, f, f + R0_START, False])
    win.sort(key=lambda w: w[2])
    for a, b in dev_lows:
        ua, ub = us(a), us(b)
        w = next((w for w in win if not w[4] and w[2] - tol <= ua <= w[3] + tol), None)
        if w is None:
            out.append("pulls OWR low at %.2f us for %.2f us: neither a presence pulse "
                       "nor a 0 bit in a read slot" % (ua, ub - ua))
            continue
        w[4] = True
        if w[0] == "presence":
            if not PDL[0] - tol <= ub - ua <= PDL[1] + tol:
                out.append("presence pulse at %.2f us lasts %.2f us (60..240)" % (ua, ub - ua))
        elif not R0_END[0] - tol <= ub - w[1] <= R0_END[1] + tol:
            out.append("0 bit in the read slot at %.2f us released %.2f us after the "
                       "master's fall (20..60)" % (w[1], ub - w[1]))
    for w in win:
        if not w[4]:
            out.append("no %s %s at %.2f us" % (w[0], "after the reset rising" if w[0] == "presence"
                                                  else "in the read slot", w[1]))
    for t, what, exp, val in got:
        if val != exp:
            out.append("master sampled %d at %.2f us (%s), expected %d" % (val, t, what, exp))
    return out


# ---------------------------------------------------------------- running the firmware

_RUNS = {}


def fw_or_fail(path=None):
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet: the writer's firmware (TASK.md) is judged here" % path)
    return path


def run_fw(clk_hz, path=None, n=N_MSG):
    path = fw_or_fail(path)
    key = (clk_hz, path, n)
    if key not in _RUNS:
        msgs = messages()[:n]
        plan = plan_messages(msgs)
        rig = pj.Rig(path, clk_hz)
        master = rig.add(Master(plan))
        drive = rig.add(DriveLog())
        rig.run(cycles=rig.cycles(plan.t * 1000) + 1)
        _RUNS[key] = (rig, plan, master, drive)
    return _RUNS[key]


def first_difference(got, want):
    for i in range(max(len(got), len(want))):
        a = got[i] if i < len(got) else None
        b = want[i] if i < len(want) else None
        if a != b:
            return "annotation %d: sigrok read %r, expected %r (%d read, %d expected)" % (
                i, a, b, len(got), len(want))
    return "equal"


def first_read0_cut(plan, edges, cyc):
    """(c0, c1): the cycles that shorten the first 0 bit the device sends
    to a 10 us low (a 1 to the decoder)."""
    f = next(f for f, b in plan.reads if b == 0)
    c0 = cyc(f + 10)
    c1 = next(c for c, v in edges if v == 1 and c > c0)
    return c0, c1


def timing_report_plain(path):
    """keyerasm --check-timing with no -D (the file's own CLK_HZ)."""
    import subprocess
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (None,))
def test_ds28ea00_fits(clk_hz):
    """At most 256 words; --check-timing at 60 MHz, 50 MHz and with no -D
    passes with no LATE, UNBOUNDED or LIMIT line, waived or not."""
    path = fw_or_fail()
    if clk_hz is None:
        ok, report = timing_report_plain(path)
    else:
        _, _, words = pj.assemble(path, clk_hz)
        assert words <= 256, "%d words" % words
        ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if any(k in ln for k in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, "--check-timing (CLK_HZ %s): %s" % (clk_hz, bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ds28ea00_decodes(clk_hz, tmp_path):
    rig, plan, master, _ = run_fw(clk_hz, n=N_MSG if clk_hz == pj.CLOCKS[0] else 2)
    got, problems = decoded(rig.vcd(tmp_path / "owr.vcd", {"owr": OWR}))
    assert not problems, problems[:5]
    assert got == plan.expect, first_difference(got, plan.expect)


def test_ds28ea00_timing():
    rig, plan, master, drive = run_fw(pj.CLOCKS[0])
    lows, highs = drive.intervals(rig.cycle)
    out = timing_problems(plan, rig.clk_hz, lows, highs, master.got)
    out += line_problems(rig.edges(OWR), rig.clk_hz)
    assert not out, "%d problems: %s" % (len(out), out[:6])


@pj.need_sigrok()
def test_ds28ea00_broken(tmp_path):
    rig, plan, _, _ = run_fw(pj.CLOCKS[0])
    e = rig.edges(OWR)
    c0, c1 = first_read0_cut(plan, e, lambda us: rig.cycles(us * 1000))
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"owr": OWR}, edges={"owr": pj.invert(e, c0, c1)}))
    assert got != plan.expect


@pj.need_sigrok()
def test_ds28ea00_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    assert crc8([0x02, 0x1C, 0xB8, 0x01, 0x00, 0x00, 0x00]) == 0xA2     # KT3.4
    plan = plan_messages(messages())
    edges, dev, got, t_end = model_line(plan, clk)
    assert not timing_problems(plan, clk, dev, [], got)
    assert not line_problems(edges, clk)
    texts, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"owr": edges}, t_end))
    assert not problems, problems[:5]
    assert texts == plan.expect
    # broken copies: a shortened 0 bit, and a device that answers late
    c0, c1 = first_read0_cut(plan, edges, lambda us: int(round(us * clk / 1e6)))
    texts, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"owr": pj.invert(edges, c0, c1)}, t_end))
    assert texts != plan.expect
    _, dev, got, _ = model_line(plan, clk, r0=(8.0, 30.0))
    assert timing_problems(plan, clk, dev, [], got)
    _, dev, got, _ = model_line(plan, clk, pdh=10.0)
    assert timing_problems(plan, clk, dev, [], got)


@pj.need_sigrok()
def test_ds28ea00_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, plan, master, drive = run_fw(pj.CLOCKS[0], str(null), n=1)
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"owr": OWR}))
    assert got != plan.expect
    lows, highs = drive.intervals(rig.cycle)
    assert timing_problems(plan, rig.clk_hz, lows, highs, master.got)


# ---------------------------------------------------------------- RTL and bench

RTL_MSG = bytes([0x4B, 0x65, 0x79, 0x65, 0x72, 0x31,          # serial (ROM bytes 1..6)
                 0x50, 0x05, 0x4B, 0x46, 0x7F, 0xFF, 0x0C, 0x10])   # scratchpad bytes 0..7


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's clock): one
    transaction, RST PD 33h <ROM> BEh <scratchpad + CRC>, with the master's
    shortest timing. The message is in the inbox before the run; the first
    reset falls LOAD_US later."""
    clk = clk_hz
    rom, sp = expand(RTL_MSG)
    plan = Plan(None, t0=LOAD_US)
    plan.read_rom_scratchpad(rom, sp, extra_ff=False)
    plan.gap(None, 100)
    master = Master(plan)

    def check(rig):
        assert not line_problems(rig.edges(OWR), rig.clk_hz)
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"owr": OWR}))
        assert not problems, problems[:5]
        assert got == plan.expect, "expected %s, sigrok read %s" % (plan.expect, got)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(RTL_MSG), models=[master],
                cycles=int(plan.t * clk / 1e6) + 1, pins={"owr": OWR}, check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [RTL_CLK_HZ, 50_000_000])
def test_ds28ea00_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it
    (RTL_CLK_HZ) and at the bench board's 50 MHz."""
    case = rtl_case(clk_hz)
    rig = pj.Rig(fw_or_fail(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
