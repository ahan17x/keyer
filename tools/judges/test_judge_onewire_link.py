"""Judge for catalogue protocol 7, `onewire_link` (1-Wire link layer).

Keyer is the 1-Wire *device* (slave) on uio4, open drain. The judge plays
the bus master with a Python model on the same pin, using Maxim AN126's
standard-speed master timing (facts K7.10, with the two changes K7.12
needs). Per transaction the master sends a reset, reads the presence
pulse, writes one command byte and then reads L data bytes that the
firmware took from thread 0's inbox. sigrok's `onewire_link` decoder (at
the pinned commit) must read: Reset, Presence: true, the command bits and
the data bits, with no warning. The firmware's outbox must hold the
command bytes.

Facts (TASK.md, facts.md): K7.1 open drain, K7.2 LSB first, K7.3 reset,
K7.4 presence, K7.5 write slots, K7.6 device sampling, K7.7 read slots,
K7.8 release, K7.9 reset versus slot, K7.10 AN126 master, K7.11 overdrive
ROM commands, K7.12 the decoder's own limits.
"""

import collections
import functools
import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "onewire_link.s"
OWR = 4                     # uio4, bench set (F-007), open drain with the pull-up
PINS = {"owr": OWR}
RTL_CLK_HZ = 10_000_000     # the RTL run: one transaction in about 43,000 cycles
STACK = ["onewire_link:owr=owr"]     # default options: overdrive=no

# Master timing in us: AN126 Table 2, standard speed (K7.10). H and I + J
# are 500 instead of 480: the decoder (K7.12) needs the first slot more than
# 481 us after the reset's rising edge, and 480 sits on its limit.
A, B, C, D, E, F = 6, 64, 60, 10, 9, 55
H, I, J = 500, 70, 430
LEAD = 100                  # idle high before the master's first edge
GAP = 150                   # idle high after each transaction
OVERDRIVE_ROM = (0x3C, 0x69)     # K7.11: the decoder switches speed on these

# Device limits checked on the recording (K7.4, K7.7, K7.8, K7.12)
PDH_MIN, PDH_MAX = 15.0, 60.0     # us from the reset's rising edge; < PDH_MAX
PDL_MIN, PDL_MAX = 60.0, 240.0    # us, presence low time
RD0_MIN, RD0_MAX = 15.0, 60.0     # us, read-0 low time from the master's falling edge
TOL = 2                           # cycles: a master pulse the device leaves alone


def messages():
    """[(command, data)]: random commands (never the overdrive ROM codes),
    1 to 8 random data bytes, fixed seed."""
    rng = random.Random(7)
    out = []
    for n in (8, 1, 5, 3):
        cmd = rng.choice([c for c in range(256) if c not in OVERDRIVE_ROM])
        out.append((cmd, bytes(rng.randrange(256) for _ in range(n))))
    return out


def inbox(msgs):
    out = []
    for _, data in msgs:
        out += [len(data)] + list(data)
    return out


def bits_lsb(bs):
    return [(b >> i) & 1 for b in bs for i in range(8)]


Slot = collections.namedtuple("Slot", "kind fall low bit msg")   # kind: stray reset w r


class Plan:
    """The master's schedule in cycles from the start of the run."""

    def __init__(self, msgs, clk_hz):
        self.clk_hz = clk_hz
        self.msgs = msgs
        cyc = lambda us: int(round(us * clk_hz / 1e6))
        self.slots, self.samples = [], []     # samples: (cycle, msg, kind)
        t = cyc(LEAD)
        # a write-0 slot for some other device before the first reset
        self.slots.append(Slot("stray", t, cyc(C), 0, None))
        t += cyc(C) + cyc(D) + cyc(GAP)
        for k, (cmd, data) in enumerate(msgs):
            self.slots.append(Slot("reset", t, cyc(H), None, k))
            rise = t + cyc(H)
            self.samples.append((rise + cyc(I), k, "presence"))
            t = rise + cyc(I) + cyc(J)
            for b in bits_lsb([cmd]):
                low = cyc(A) if b else cyc(C)
                self.slots.append(Slot("w", t, low, b, k))
                t += low + (cyc(B) if b else cyc(D))
            for b in bits_lsb(data):
                self.slots.append(Slot("r", t, cyc(A), b, k))
                self.samples.append((t + cyc(A) + cyc(E), k, "read"))
                t += cyc(A) + cyc(E) + cyc(F)
            t += cyc(GAP)
        self.t_end = t
        drive = []
        for s in self.slots:
            drive += [(s.fall, 0), (s.fall + s.low, 1)]
        self.drive = drive

    def master(self):
        return Master(self)

    def expected(self):
        """[(presence, bits)] per transaction, as the decoder should read it."""
        return [(True, bits_lsb([cmd]) + bits_lsb(data)) for cmd, data in self.msgs]

    def model_edges(self, pdh=30, pdl=120, rd0=30):
        """The judge's own waveform: the master plus an ideal device
        (AN937's nominal 30 us and 120 us presence, a 0 held 30 us)."""
        cyc = lambda us: int(round(us * self.clk_hz / 1e6))
        lows = []
        for s in self.slots:
            lows.append((s.fall, s.fall + s.low))
            if s.kind == "reset":
                p = s.fall + s.low + cyc(pdh)
                lows.append((p, p + cyc(pdl)))
            elif s.kind == "r" and s.bit == 0:
                lows.append((s.fall, s.fall + cyc(rd0)))
        return edges_of(lows)


def edges_of(lows):
    """Edge list of a line that is low during the union of `lows`."""
    lows = sorted(lows)
    merged = []
    for s, e in lows:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    edges = [(0, 1)]
    for s, e in merged:
        edges += [(s, 0), (e, 1)]
    return edges


class Master:
    """The bus master on the pin (Rig interface only): pulls the line low by
    the plan, samples it where AN126 does, and counts cycles in which the
    core drives the line high (a device is open drain, K7.1)."""

    def __init__(self, plan):
        self.plan = plan
        self.ev = collections.deque(sorted(plan.drive))
        self.smp = collections.deque(plan.samples)
        self.read = []                 # (msg, kind, level)
        self.drive_high = 0

    def __call__(self, rig):
        c = rig.cycle
        while self.ev and self.ev[0][0] <= c:
            rig.set_ext(OWR, self.ev.popleft()[1])
        while self.smp and self.smp[0][0] <= c:
            _, k, kind = self.smp.popleft()
            self.read.append((k, kind, rig.level(OWR)))
        m = rig.m
        if (m.uio_oe >> OWR) & 1 and (m.uio_out >> OWR) & 1:
            self.drive_high += 1

    def got(self):
        """[(presence seen, data bytes read)] per transaction, from the
        master's own samples."""
        out = [[False, []] for _ in self.plan.msgs]
        for k, kind, v in self.read:
            if kind == "presence":
                out[k][0] = (v == 0)
            else:
                out[k][1].append(v)
        res = []
        for p, bits in out:
            bs = bytes(sum(b << i for i, b in enumerate(bits[j:j + 8])) for j in range(0, len(bits), 8))
            res.append((p, bs))
        return res


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """([(presence, bits)] per Reset, problems): what sigrok's decoder
    reads after each Reset, and every warning or overdrive notice."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row != "Bits"]
    out = []
    for a in anns:
        if a.row != "Bits":
            continue
        if a.text == "Reset":
            out.append([None, []])
        elif not out:
            continue                    # the stray slot before the first reset
        elif a.text.startswith("Presence") or a.text.startswith("Slave presence"):
            out[-1][0] = a.text in ("Presence: true", "Slave presence detected")
        elif a.text.startswith("Bit: "):
            out[-1][1].append(int(a.text[5:]))
    return [tuple(x) for x in out], problems


def show(trs):
    def hx(bits):
        s = "".join(map(str, bits))
        whole = [sum(b << i for i, b in enumerate(bits[j:j + 8])) for j in range(0, len(bits) - 7, 8)]
        return " ".join("%02X" % b for b in whole) + ("" if len(bits) % 8 == 0 else " +%d bits" % (len(bits) % 8)) \
            if bits else "(no bits) " + s
    return "; ".join("%s %s" % ("P" if p else "noP", hx(b)) for p, b in trs)


def timing_problems(edges, plan):
    """The limits the decoder does not check, on the edge list in cycles.
    Each master slot must start a low pulse; a reset must be followed by
    exactly one presence pulse; write slots, read-1 slots and the stray slot
    keep the master's length; a read-0 is held 15 to 60 us from the
    master's falling edge; there are no other low pulses."""
    clk = plan.clk_hz
    us = lambda c: c * 1e6 / clk
    lows = [(c, n) for c, n, v in pj.pulses(edges) if v == 0]
    probs = []
    i = 0

    def take(at, what):
        nonlocal i
        while i < len(lows) and lows[i][0] < at - TOL:
            probs.append("a low pulse of %.1f us at %.1f us that the master did not start "
                         "(before %s)" % (us(lows[i][1]), us(lows[i][0]), what))
            i += 1
        if i < len(lows) and abs(lows[i][0] - at) <= TOL:
            i += 1
            return lows[i - 1]
        probs.append("no falling edge for the master's %s at %.1f us" % (what, us(at)))
        return None

    for s in plan.slots:
        what = {"stray": "stray slot", "reset": "reset", "w": "write-%s slot" % s.bit,
                "r": "read slot of a %s" % s.bit}[s.kind]
        p = take(s.fall, what + (" (transaction %d)" % s.msg if s.msg is not None else ""))
        if p is None:
            continue
        n = p[1]
        if s.kind == "r" and s.bit == 0:
            if not RD0_MIN <= us(n) <= RD0_MAX:
                probs.append("%s at %.1f us: low %.2f us from the master's falling edge; "
                             "K7.7/K7.8 need %g to %g" % (what, us(s.fall), us(n), RD0_MIN, RD0_MAX))
        elif abs(n - s.low) > TOL:
            probs.append("%s at %.1f us: low %.2f us, the master held it %.2f us "
                         "(the device must leave it alone)" % (what, us(s.fall), us(n), us(s.low)))
        if s.kind == "reset":
            rise = p[0] + n
            if i >= len(lows) or us(lows[i][0] - rise) > 200:
                probs.append("no presence pulse after the reset at %.1f us" % us(s.fall))
                continue
            q, qn = lows[i]
            pdh, pdl = us(q - rise), us(qn)
            i += 1
            if not PDH_MIN <= pdh < PDH_MAX:
                probs.append("presence after the reset at %.1f us starts %.2f us after the "
                             "rising edge; K7.4 needs %g to under %g" % (us(s.fall), pdh, PDH_MIN, PDH_MAX))
            if not PDL_MIN <= pdl <= PDL_MAX:
                probs.append("presence after the reset at %.1f us lasts %.2f us; K7.4 needs %g to %g"
                             % (us(s.fall), pdl, PDL_MIN, PDL_MAX))
    for q, qn in lows[i:]:
        probs.append("a low pulse of %.1f us at %.1f us after the master's last slot" % (us(qn), us(q)))
    return probs


# ---------------------------------------------------------------- running

def need_fw(path=None):
    p = path or pj.fw_path(FW)
    assert os.path.exists(p), "%s does not exist: the firmware %s has not been handed in" % (p, FW)
    return p


@functools.lru_cache(maxsize=None)
def _run(path, clk_hz):
    msgs = messages()
    plan = Plan(msgs, clk_hz)
    rig = pj.Rig(path, clk_hz)
    master = rig.add(plan.master())
    rig.send(inbox(msgs))
    rig.run(cycles=plan.t_end)
    return rig, plan, master


def run_fw(clk_hz, path=None):
    return _run(need_fw(path), clk_hz)


def broken_edges(edges, plan):
    """Invert the line from the master's release to 30 us in the first
    read slot of a 1: the decoder then reads a 0 there."""
    s = next(s for s in plan.slots if s.kind == "r" and s.bit == 1)
    return pj.invert(edges, s.fall + s.low, s.fall + int(round(30e-6 * plan.clk_hz)))


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_onewire_link_fits(clk_hz):
    p = need_fw()
    _, _, words = pj.assemble(p, clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(p, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_onewire_link_decodes(clk_hz, tmp_path):
    rig, plan, master = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "ow.vcd", PINS))
    assert not problems, ["%.1f us %s: %s" % (a.start / 1e3, a.row, a.text) for a in problems[:5]]
    want = plan.expected()
    assert got == want, "sigrok read %s; expected %s" % (show(got), show(want))
    cmds = [c for c, _ in plan.msgs]
    assert rig.out[0] == cmds, "outbox %s; the master wrote the commands %s" % (
        " ".join("%02X" % b for b in rig.out[0]), " ".join("%02X" % b for b in cmds))


def test_onewire_link_timing():
    rig, plan, master = run_fw(pj.CLOCKS[0])
    probs = timing_problems(rig.edges(OWR), plan)
    assert not probs, "%d timing problems: %s" % (len(probs), "; ".join(probs[:6]))
    assert master.drive_high == 0, "the core drove the 1-Wire line high for %d cycles; " \
        "a device only pulls it low (open drain, K7.1)" % master.drive_high
    want = [(True, data) for _, data in plan.msgs]
    assert master.got() == want, "the master (sampling at %d us after release, %d us into read slots) " \
        "saw %s; expected %s" % (I, A + E, master.got(), want)


@pj.need_sigrok()
def test_onewire_link_broken(tmp_path):
    rig, plan, _ = run_fw(pj.CLOCKS[0])
    bad = broken_edges(rig.edges(OWR), plan)
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"owr": bad}))
    assert got != plan.expected()


@pj.need_sigrok()
def test_onewire_link_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    plan = Plan(messages(), clk)
    edges = plan.model_edges()
    assert timing_problems(edges, plan) == []
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"owr": edges}, plan.t_end))
    assert not problems, problems[:5]
    assert got == plan.expected(), show(got)
    # at the limits given in TASK.md the decoder still reads it cleanly
    for kw in (dict(pdh=15, pdl=60, rd0=15), dict(pdh=59.9, pdl=240, rd0=60)):
        e = plan.model_edges(**kw)
        assert timing_problems(e, plan) == [], kw
        got, problems = decoded(pj.write_vcd(tmp_path / "l.vcd", clk, {"owr": e}, plan.t_end))
        assert got == plan.expected() and not problems, (kw, problems[:3])
    # broken copies fail
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"owr": broken_edges(edges, plan)}, plan.t_end))
    assert got != plan.expected()
    for kw in (dict(pdh=10), dict(pdl=300), dict(rd0=70)):
        assert timing_problems(plan.model_edges(**kw), plan), kw


@pj.need_sigrok()
def test_onewire_link_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, plan, master = _run(str(null), pj.CLOCKS[0])
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != plan.expected()
    assert timing_problems(rig.edges(OWR), plan)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py): one transaction, the command
    0xBE and four data bytes. The bus master is a line model, so the bench
    (which has no stimulus yet) stops before judging."""
    clk = int(clk_hz)
    msgs = [(0xBE, b"Ky\x00\xff")]
    plan = Plan(msgs, clk)
    want = plan.expected()

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, ["%.1f us %s: %s" % (a.start / 1e3, a.row, a.text) for a in problems[:5]]
        assert got == want, "sigrok read %s; expected %s" % (show(got), show(want))

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(msgs), models=[plan.master()],
                cycles=plan.t_end, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_onewire_link_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
