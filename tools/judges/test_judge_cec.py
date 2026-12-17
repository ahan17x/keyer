"""Hidden judge for catalogue protocol 30, `cec` (HDMI Consumer Electronics
Control). Keyer is the CEC initiator on one open-drain line (uio4, pin 4);
the judge plays the followers with a Python model on the same line, which
pulls the ACK bit low to acknowledge a directly addressed block and to
reject a broadcast block. The firmware reads each ACK bit, stops a frame
that is not acknowledged and reports every frame's result in its outbox.

Facts are the K30 rows of facts.md; TASK.md states them for the writer.

What it checks:
- fits: 60 and 50 MHz, and the clocks this judge runs at (JUDGE_CLK_HZ,
  RTL_CLK_HZ): at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's `cec` decoder reads every frame that was sent, with the
  follower's ACK or NACK, and no warning annotation; the outbox carries one
  status byte per frame;
- timing: on the firmware's own drive (which the decoder cannot separate
  from the follower's), the bit windows of K30.3 to K30.6, a logical 1 in
  every ACK bit, the signal-free time before each start bit (K30.9), the
  status byte after the ACK sample;
- broken: one bit of the recording flipped does not decode to the same;
- self-checks without firmware: the judge's own waveform passes the decode
  and timing checks and a broken copy fails; a firmware that only halts
  fails.

CEC is slow (one 2.4 ms bit, a 16-byte frame lasts 0.39 s), so the full
plan runs at JUDGE_CLK_HZ = 1 MHz (F-005: the firmware derives every delay
from CLK_HZ, so the wire timing stays real); one short frame runs at 60 and
50 MHz.
"""

import collections
import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "cec.s"
CEC = 4                       # uio4, pin 4 (bench DIO 9), open drain, pulled up
PINS = {"cec": CEC}
JUDGE_CLK_HZ = 1_000_000      # the full plan (2a in the brief; F-005)
RTL_CLK_HZ = 500_000          # the nightly RTL lockstep run of rtl_case()
RES_NS = 1000                 # VCD resolution: 1 us, as the bench analyser
STACK = ["cec:cec=cec"]

# K30.3 to K30.6: (min, nominal, max) in microseconds.
START_LOW = (3500, 3700, 3900)
START_TOTAL = (4300, 4500, 4700)
ZERO_LOW = (1300, 1500, 1700)
ONE_LOW = (400, 600, 800)
BIT_TOTAL = (2050, 2400, 2750)
SAMPLE_US = 850               # K30.8: earliest safe sample of a bit
BIT_US = 2400
SFT_US = 7 * BIT_US           # K30.9: signal-free time, 7 bit periods
FIRST_MIN_US = SFT_US         # first start bit, from cycle 0 (reset is not an edge)
NEXT_MIN_US = BIT_US + SFT_US     # later start bits, from the last bit's falling edge
SLACK_US = 4800               # the firmware starts within 2 bit periods of the minimum
HOLD_US = (1350, 1650)        # the follower's ACK low, drawn per block
TAIL_US = 8000                # recording after the last frame (the decoder's ACK timeout is 4.1 ms)

Frame = collections.namedtuple("Frame", "data nack_at")


# ---------------------------------------------------------------- the plan

def sent_blocks(f):
    return len(f.data) if f.nack_at is None else f.nack_at + 1


def status(f):
    return sent_blocks(f) | (0x80 if f.nack_at is not None else 0)


def broadcast(f):
    return (f.data[0] & 0x0F) == 0x0F


def inbox(plan):
    out = []
    for f in plan:
        out += [len(f.data)] + list(f.data)
    return out


def expected(plan):
    """[(frame text, nacked)] as the decoder should report them."""
    return [(":".join("%02x" % b for b in f.data[:sent_blocks(f)]), f.nack_at is not None) for f in plan]


def full_plan():
    """Frames of 1 to 16 bytes, random content with a fixed seed: direct and
    broadcast, acknowledged, not acknowledged on the header and on a later
    block, two pings."""
    rng = random.Random(30)

    def hdr(dst):
        return (rng.choice([s for s in range(15) if s != dst]) << 4) | dst

    def rnd(n):
        return [rng.randrange(256) for _ in range(n)]

    return [
        Frame(bytes([hdr(0)] + rnd(3)), None),        # direct, acknowledged
        Frame(bytes([hdr(5)]), None),                 # ping, acknowledged
        Frame(bytes([hdr(8)]), 0),                    # ping, nobody there
        Frame(bytes([hdr(15)] + rnd(5)), None),       # broadcast, nobody rejects
        Frame(bytes([hdr(0)] + rnd(4)), 2),           # direct, block 2 not acknowledged
        Frame(bytes([hdr(15)] + rnd(2)), 1),          # broadcast, block 1 rejected
        Frame(bytes([hdr(3)] + rnd(3)), 0),           # direct, nobody there
        Frame(bytes([hdr(5)] + rnd(15)), None),       # 16 blocks, the longest message
        Frame(bytes([hdr(0)] + rnd(7)), None),        # 8 bytes
    ]


def short_plan():
    """The run at 60 and 50 MHz: one acknowledged direct frame."""
    return [Frame(bytes([0x40, 0x04]), None)]        # Playback_1 to TV, IMAGE_VIEW_ON


def plan_us(plan):
    """The longest time the plan may take within the limits of TASK.md, to
    TAIL_US after the last bit, in microseconds."""
    t = FIRST_MIN_US + SLACK_US + (len(plan) - 1) * (NEXT_MIN_US + SLACK_US)
    for f in plan:
        t += START_TOTAL[2] + (10 * sent_blocks(f) - 1) * BIT_TOTAL[2]
    return t + BIT_US + TAIL_US


# ---------------------------------------------------------------- line models

class Follower:
    """The other devices on the bus (Rig interface only: cycle, level,
    set_ext, cycles). It watches the line, finds each start bit by its long
    low, counts bits, and at the falling edge of each ACK bit pulls the line
    low for 1.35 to 1.65 ms to acknowledge a direct block or to reject a
    broadcast block, as the plan says."""

    def __init__(self, plan, seed=1):
        self.plan = list(plan)
        self.rng = random.Random(seed)
        self.frame = -1
        self.bit = None          # bits since the start bit, None outside a frame
        self.prev = 1
        self.fall = None
        self.release = None

    def __call__(self, rig):
        c = rig.cycle
        if self.release is not None and c >= self.release:
            rig.set_ext(CEC, 1)
            self.release = None
        v = rig.level(CEC)
        if self.release is None:
            if self.prev == 1 and v == 0:
                self.fall = c
                if self.bit is not None:
                    self._bit(rig, c)
            elif self.prev == 0 and v == 1 and self.fall is not None:
                if rig.ns(c - self.fall) > 2600e3:      # a start bit (K30.3)
                    self.frame += 1
                    self.bit = 0 if self.frame < len(self.plan) else None
        self.prev = 0 if self.release is not None else v

    def _bit(self, rig, c):
        f = self.plan[self.frame]
        i = self.bit
        self.bit += 1
        if i % 10 != 9:
            return
        block = i // 10
        nack = f.nack_at == block
        pull = nack if broadcast(f) else not nack
        if pull:
            rig.set_ext(CEC, 0)
            self.release = c + rig.cycles(self.rng.uniform(*HOLD_US) * 1000)
        if nack or block + 1 >= len(f.data):
            self.bit = None


class Drive:
    """Records what the firmware itself does to the line: (cycle, state),
    state 'L' (driven low), 'Z' (released) or 'H' (driven high)."""

    def __init__(self):
        self.edges = [(0, "Z")]

    def __call__(self, rig):
        b = 1 << CEC
        s = "Z" if not rig.m.uio_oe & b else ("H" if rig.m.uio_out & b else "L")
        if s != self.edges[-1][1]:
            self.edges.append((rig.cycle, s))


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(plan, clk_hz, seed=1):
    """(line edges, drive edges, t_end, the last falling edge of each frame)
    of a correct initiator and the follower, in cycles."""
    rng = random.Random(seed)
    cy = lambda us: int(round(us * clk_hz / 1e6))  # noqa: E731
    line, drive = [(0, 1)], [(0, "Z")]
    lows = []        # (start, end) of the line's lows
    t = FIRST_MIN_US + 200
    last_fall = None
    ends = []
    for f in plan:
        if last_fall is not None:
            t = last_fall + NEXT_MIN_US + 200
        lows.append((t, t + START_LOW[1]))
        drive += [(cy(t), "L"), (cy(t + START_LOW[1]), "Z")]
        t += START_TOTAL[1]
        for k in range(sent_blocks(f)):
            b = f.data[k]
            bits = [(b >> (7 - j)) & 1 for j in range(8)] + [1 if k == len(f.data) - 1 else 0, 1]
            for j, v in enumerate(bits):
                low = ONE_LOW[1] if v else ZERO_LOW[1]
                drive += [(cy(t), "L"), (cy(t + low), "Z")]
                if j == 9:
                    nack = f.nack_at == k
                    if (nack if broadcast(f) else not nack):
                        low = rng.uniform(*HOLD_US)
                lows.append((t, t + low))
                last_fall = t
                t += BIT_US
        ends.append(cy(last_fall))
    for a, b in lows:
        line += [(cy(a), 0), (cy(b), 1)]
    return line, drive, cy(last_fall + BIT_US + TAIL_US), ends


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """([(frame text, nacked)], problems) from sigrok's cec decoder."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row == "Warnings"]
    frames = pj.texts(anns, "Frames")
    sections = pj.texts(anns, "Sections")
    if len(sections) != len(frames):
        problems.append("%d frames but %d sections" % (len(frames), len(sections)))
    got = [(t, s.endswith("R: NACK")) for t, s in zip(frames, sections)]
    return got, problems


def check_decode(vcd, plan):
    got, problems = decoded(vcd)
    want = expected(plan)
    assert not problems, "sigrok's cec decoder warns: %s" % [getattr(p, "text", p) for p in problems[:5]]
    assert got == want, "sent %s, sigrok read %s" % (want, got)


def _lows(edges, low):
    out = []
    for (c0, v), (c1, _) in zip(edges, edges[1:]):
        if v == low:
            out.append((c0, c1))
    return out


def timing_problems(line, drive, plan, clk_hz, out_at=None, out=None):
    """What the firmware's drive and outbox break of K30.3 to K30.9. `line`
    is the pad's edge list, `drive` the firmware's (cycle, 'L'/'Z'/'H')."""
    us = lambda c: c * 1e6 / clk_hz  # noqa: E731
    probs = []
    if any(s == "H" for _, s in drive):
        probs.append("the firmware drives the line high (it must be open drain)")
    pulses = _lows(drive, "L")
    frames = []
    for a, b in pulses:
        low = us(b - a)
        if START_LOW[0] <= low <= START_LOW[2]:
            frames.append([(a, "S")])
            continue
        kind = 0 if ZERO_LOW[0] <= low <= ZERO_LOW[2] else 1 if ONE_LOW[0] <= low <= ONE_LOW[2] else None
        if kind is None:
            probs.append("a low of %.0f us at %.0f us is no start bit, 0 or 1 (K30.3 to K30.5)" % (low, us(a)))
            continue
        if not frames:
            probs.append("a bit at %.0f us before the first start bit" % us(a))
            continue
        frames[-1].append((a, kind))
    if len(frames) != len(plan):
        probs.append("%d start bits for %d frames" % (len(frames), len(plan)))
    last = None
    for n, (fr, f) in enumerate(zip(frames, plan)):
        s = fr[0][0]
        if last is None:
            gap, lo = us(s), FIRST_MIN_US
            what = "after reset (cycle 0)"
        else:
            gap, lo = us(s - last), NEXT_MIN_US
            what = "after the previous frame's last falling edge"
        if not lo <= gap <= lo + SLACK_US:
            probs.append("frame %d: start bit %.0f us %s; %d to %d us (K30.9)" % (n, gap, what, lo, lo + SLACK_US))
        if len(fr) > 1:
            t = us(fr[1][0] - s)
            if not START_TOTAL[0] <= t <= START_TOTAL[2]:
                probs.append("frame %d: start bit lasts %.0f us (K30.3)" % (n, t))
        for (a, _), (b, _) in zip(fr[1:], fr[2:]):
            t = us(b - a)
            if not BIT_TOTAL[0] <= t <= BIT_TOTAL[2]:
                probs.append("frame %d: bit at %.0f us lasts %.0f us (K30.6)" % (n, us(a), t))
        bits = [k for _, k in fr[1:]]
        if len(bits) != 10 * sent_blocks(f):
            probs.append("frame %d: %d bits, %d expected (%d blocks)" % (n, len(bits), 10 * sent_blocks(f), sent_blocks(f)))
        for k in range(min(len(bits) // 10, sent_blocks(f))):
            blk = bits[10 * k:10 * k + 10]
            if blk[9] != 1:
                probs.append("frame %d block %d: the initiator sends 0 in the ACK bit (K30.7)" % (n, k))
            if blk[8] != (1 if k == len(f.data) - 1 else 0):
                probs.append("frame %d block %d: EOM %d (K30.2)" % (n, k, blk[8]))
        if len(fr) > 1:
            last = fr[-1][0]
            if out_at is not None and n < len(out_at):
                p = us(out_at[n] - last)
                nxt = frames[n + 1][0][0] if n + 1 < len(frames) else None
                if p < SAMPLE_US:
                    probs.append("frame %d: status byte %.0f us after the last bit's falling edge, before its sample (K30.8)" % (n, p))
                if nxt is not None and out_at[n] > nxt:
                    probs.append("frame %d: status byte after the next start bit" % n)
    if out is not None and list(out) != [status(f) for f in plan]:
        probs.append("outbox %s, expected %s" % (bytes(out).hex(), bytes(status(f) for f in plan).hex()))
    return probs


def flip_bit(line, clk_hz, nth=1):
    """A copy of the line with the nth data bit after the first start bit
    flipped (a 1 made a 0 and the reverse)."""
    cy = lambda us: int(round(us * clk_hz / 1e6))  # noqa: E731
    lows = _lows(line, 0)
    a, b = lows[nth]
    if b - a < cy(1000):
        return pj.invert(line, b, a + cy(ZERO_LOW[1]))
    return pj.invert(line, a + cy(ONE_LOW[1]), b)


# ---------------------------------------------------------------- running the firmware

def fw(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the firmware has not been written yet" % p)
    return p


def run_fw(plan, clk_hz, path=None, follower=True):
    rig = pj.Rig(fw(path), clk_hz)
    drv = rig.add(Drive())
    if follower:
        rig.add(Follower(plan))
    rig.send(inbox(plan))
    limit = rig.cycles(plan_us(plan) * 1000)
    rig.run(until=lambda r: len(r.out[0]) >= len(plan), limit=limit)
    rig.run(cycles=rig.cycles(TAIL_US * 1000))
    return rig, drv


_RUNS = {}


def cached_run(plan_name, clk_hz):
    key = (plan_name, clk_hz)
    if key not in _RUNS:
        plan = full_plan() if plan_name == "full" else short_plan()
        _RUNS[key] = (plan,) + run_fw(plan, clk_hz)
    return _RUNS[key]


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (JUDGE_CLK_HZ, RTL_CLK_HZ))
def test_cec_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("plan_name,clk_hz", [("full", JUDGE_CLK_HZ), ("short", 60_000_000),
                                              ("short", 50_000_000)])
def test_cec_decodes(plan_name, clk_hz, tmp_path):
    plan, rig, drv = cached_run(plan_name, clk_hz)
    check_decode(rig.vcd(tmp_path / "cec.vcd", PINS, res_ns=RES_NS), plan)
    assert rig.out[0] == [status(f) for f in plan], \
        "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(status(f) for f in plan).hex())


@pytest.mark.parametrize("plan_name,clk_hz", [("full", JUDGE_CLK_HZ), ("short", 60_000_000)])
def test_cec_timing(plan_name, clk_hz):
    plan, rig, drv = cached_run(plan_name, clk_hz)
    probs = timing_problems(rig.edges(CEC), drv.edges, plan, clk_hz, rig.out_at[0], rig.out[0])
    assert not probs, "\n".join(probs[:12])


@pj.need_sigrok()
def test_cec_broken(tmp_path):
    plan, rig, drv = cached_run("full", JUDGE_CLK_HZ)
    broken = flip_bit(rig.edges(CEC), JUDGE_CLK_HZ)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"cec": broken}, res_ns=RES_NS))
    assert got != expected(plan)


@pj.need_sigrok()
def test_cec_selfcheck_model(tmp_path):
    clk = JUDGE_CLK_HZ
    cy = lambda us: int(round(us * clk / 1e6))  # noqa: E731
    plan = full_plan()
    line, drive, t_end, ends = model_edges(plan, clk)
    check_decode(pj.write_vcd(tmp_path / "m.vcd", clk, {"cec": line}, t_end, RES_NS), plan)
    out_at = [e + cy(1050) for e in ends]          # the status byte at the ACK sample
    out = [status(f) for f in plan]
    assert timing_problems(line, drive, plan, clk, out_at, out) == []
    broken = flip_bit(line, clk)
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"cec": broken}, t_end, RES_NS))
    assert got != expected(plan)
    # what only the timing check sees: a 0 in an ACK bit that a follower
    # covers, a short signal-free time, a status byte before the sample
    lows = [i for i, (c, s) in enumerate(drive) if s == "L"]
    i = lows[10]                                    # frame 0, block 0, ACK bit
    ack0 = drive[:i + 1] + [(drive[i][0] + cy(ZERO_LOW[1]), "Z")] + drive[i + 2:]
    assert any("K30.7" in p for p in timing_problems(line, ack0, plan, clk))
    early = drive[:1] + [(c - cy(3000), s) for c, s in drive[1:]]
    assert any("K30.9" in p for p in timing_problems(line, early, plan, clk))
    soon = [e + cy(500) for e in ends]
    assert any("K30.8" in p for p in timing_problems(line, drive, plan, clk, soon, out))
    assert timing_problems(line, drive, plan, clk, out_at, out[::-1])


class _Bus:
    """A stand-in for the Rig with no core: the initiator is the judge's own
    drive list, the line the AND of it and the follower (for the self-check
    of Follower)."""

    def __init__(self, drive, clk_hz):
        self.clk_hz, self.drive, self.cycle = clk_hz, drive, 0
        self.ext, self.i = 1, 0
        self.edges = [(0, 1)]

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def set_ext(self, pin, v):
        assert pin == CEC
        self.ext = 1 if v else 0

    def level(self, pin):
        while self.i + 1 < len(self.drive) and self.drive[self.i + 1][0] <= self.cycle:
            self.i += 1
        return 0 if self.drive[self.i][1] == "L" else self.ext

    def run(self, model, t_end):
        while self.cycle < t_end:
            model(self)
            v = self.level(CEC)
            if v != self.edges[-1][1]:
                self.edges.append((self.cycle, v))
            self.cycle += 1


@pj.need_sigrok()
def test_cec_selfcheck_follower(tmp_path):
    """The judge's Follower, driven by the judge's own initiator, makes a
    line that decodes to the plan: it acknowledges and rejects the blocks
    the plan says."""
    clk = 200_000
    plan = full_plan()
    _, drive, t_end, _ = model_edges(plan, clk)
    bus = _Bus(drive, clk)
    bus.run(Follower(plan), t_end)
    check_decode(pj.write_vcd(tmp_path / "f.vcd", clk, {"cec": bus.edges}, t_end, RES_NS), plan)
    bus = _Bus(drive, clk)
    bus.run(Follower(plan[1:]), t_end)          # a follower that expects other frames
    got, _ = decoded(pj.write_vcd(tmp_path / "g.vcd", clk, {"cec": bus.edges}, t_end, RES_NS))
    assert got != expected(plan)


@pj.need_sigrok()
def test_cec_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    plan = short_plan()
    rig, drv = run_fw(plan, JUDGE_CLK_HZ, str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS, res_ns=RES_NS))
    assert got != expected(plan)
    assert timing_problems(rig.edges(CEC), drv.edges, plan, JUDGE_CLK_HZ, rig.out_at[0], rig.out[0])


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's 50 MHz): a ping to
    an absent device (not acknowledged) and a broadcast <Active Source>
    that nobody rejects. Neither needs a follower on the line, so the case
    has no models and runs on the bench as it is."""
    plan = [Frame(bytes([0x45]), 0), Frame(bytes([0x4F, 0x82, 0x10, 0x00]), None)]

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS, res_ns=RES_NS), plan)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox(plan), models=[],
                cycles=int(round(plan_us(plan) * clk_hz / 1e6)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_cec_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
