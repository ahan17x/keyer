"""Hidden judge, round 2 order 19: `asi`, an AS-Interface slave.

The firmware is the digital half (UART and main state machine) of a standard
AS-i slave IC, as the ASI4U data sheet describes it: it hears the two
comparator outputs p_pulse and n_pulse of the line receiver, checks every
master request (start, alternation, timing, information, parity, end, length),
and answers its own requests with a Manchester-II stream that drives the line
transmitter. This file holds the master, the other slaves on the line, the
receiver's spikes and jitter, and three decoders written from the source that
work on recorded edges alone: one of the pulses, one of the slave's stream,
and the slave's register model. Fact ids KR19.n are rows of facts.md.
No sigrok decoder exists for AS-i.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/asi.s"
PP, NP, TX = 11, 12, 4       # ui3 p_pulse, ui4 n_pulse (inputs); uio4 the stream (output)

BIT = 6.0                    # us (KR19.1)
HALF = 3.0
WIN_LO, WIN_HI = -0.875, 1.5  # pulse start window round n * 3 us (KR19.8)
FILTER = 0.75                # shorter activity is suppressed (KR19.5)
PAUSE = 11.0                 # no pulse for this long is a pause: more than 8.375, less than 15
GAP_MIN, GAP_MAX = 18.0, 66.0  # end pulse to the answer's first edge: 2 to 10 bit times + 1 (KR19.14)
SLAVE_GAP = 15.0             # end pulse of an answer to the next start pulse: 1.5 bit times + 1 (KR19.15)
TX_TOL = 0.25                # the sheet's own share of the window for the chip's edges
EPS = 0.05                   # us, the recording's grain (2.5 cycles at 50 MHz)
JIT_LO, JIT_HI = -0.7, 1.3   # what the judge's receiver uses of the window
BADOFF = 1.81                # the middle of the gap between two windows (1.5 .. 2.125)


# ---------------------------------------------------------------- telegrams

def parity(bits):
    return sum(bits) & 1


def request_bits(cb, addr, info):
    """ST CB A4..A0 I4..I0 PB EB (KR19.3)."""
    b = [cb] + [(addr >> i) & 1 for i in (4, 3, 2, 1, 0)] + [(info >> i) & 1 for i in (4, 3, 2, 1, 0)]
    return [0] + b + [parity(b), 1]


def answer_bits(nib):
    """SB I3..I0 PB EB (KR19.4)."""
    b = [(nib >> i) & 1 for i in (3, 2, 1, 0)]
    return [0] + b + [parity(b), 1]


def transitions(bits):
    """Manchester-II, idle high, a 0 falls and a 1 rises in mid-bit (KR19.2):
    [(us after the middle of the start bit, new level)]."""
    out, lv = [], 1
    for i, b in enumerate(bits):
        if lv != 1 - b:
            out.append((i * BIT - HALF, 1 - b))
            lv = 1 - b
        out.append((i * BIT, b))
        lv = b
    return out


def pulses(bits):
    """The line's pulses: a fall is a negative pulse, a rise a positive one."""
    return [(t, "P" if v else "N") for t, v in transitions(bits)]


# ---------------------------------------------------------------- the slave's registers

CODES = {0x10: "io", 0x11: "id", 0x12: "id1", 0x13: "id2", 0x1C: "reset", 0x1E: "status"}


class Registers:
    """Table 3.2 and the map after it, normal address mode (KR19.16 to 24)."""

    def __init__(self, addr, io, idc, id1, id2, di):
        self.addr = self.stored = addr
        self.io, self.id, self.id1, self.id2 = io, idc, id1, id2
        self.di, self.last = list(di), 0xF
        self.ded, self.s0 = True, 0
        self.reports = []

    def reset(self):
        self.addr, self.ded, self.s0 = self.stored, True, 0
        self.reports.append(0x50)

    def call(self, cb, a, i):
        """The answer's nibble, or None."""
        if cb and a == 31 and i == 0x15:
            self.reset()
            return None
        if a != self.addr:
            return None
        if not cb:
            if a == 0:
                self.addr = self.stored = i
                self.reports.append(0x20 | i)
                return 6
            if i & 16:
                self.ded = False
                self.reports.append(0x10 | (i & 15))
                return i & 15
            if self.ded:
                return None
            if self.di:
                self.last = self.di.pop(0) & 15
            self.reports.append(i)
            return self.last
        if a == 0 and i < 16:
            self.id1 = i
            self.reports.append(0x60 | i)
            return 0
        if a != 0 and i == 0:
            self.addr, self.ded, self.s0 = 0, True, 1
            self.reports.append(0x40)
            return 0
        k = CODES.get(i)
        if k is None:
            return None
        if k == "reset":
            self.reset()
            return 6
        if k == "status":
            return self.s0
        return getattr(self, k)


# ---------------------------------------------------------------- the plan of a run

class Item:
    __slots__ = ("pulses", "end", "gap", "other", "settle", "note")

    def __init__(self, pulses_, end, gap, other=None, settle=0.0, note=""):
        self.pulses = pulses_      # [(us, "P"/"N", width)] from the start pulse; spikes included
        self.end = end             # us of the end pulse's place
        self.gap = gap             # us from the end of this exchange to the next start pulse
        self.other = other         # (delay after end, pulses, end) of another slave's answer
        self.settle = settle
        self.note = note


class Plan:
    """A run: what the host gives, what the master sends, and what a right
    slave answers and reports."""

    def __init__(self, seed, addr=None, ndi=0):
        r = self.rng = random.Random(seed)
        addr = r.randrange(1, 32) if addr is None else addr
        cfg = [r.randrange(16) for _ in range(4)]
        if cfg[1] == 0xA:
            cfg[1] = 0xB          # ID code A is the extended address mode, not played
        self.di = [r.randrange(16) | (r.randrange(16) << 4) for _ in range(ndi)]
        self.inbox = [addr, cfg[0] << 4 | cfg[1], cfg[2] << 4 | cfg[3]] + self.di
        self.args = (addr, cfg[0], cfg[1], cfg[2], cfg[3], self.di)
        self.reg = Registers(*self.args)
        self.items, self.answers = [], []     # answers: of every request a right UART accepts
        self.first = r.uniform(60, 90)

    @property
    def reports(self):
        return self.reg.reports

    # pulses with the receiver's jitter, widths and spikes
    def shape(self, ps, mode=None, bad=None):
        """`ps` [(us, pol)]; `bad` is the index of a pulse moved to BADOFF."""
        r = self.rng
        mode = mode or r.choice(("none", "small", "wide", "late", "early"))
        lo, hi = {"none": (0, 0), "small": (-0.2, 0.2), "wide": (JIT_LO, JIT_HI),
                  "late": (1.1, JIT_HI), "early": (JIT_LO, -0.5)}[mode]
        ts, prev = [], None
        for k, (t, pol) in enumerate(ps):
            off = 0.0 if k == 0 else r.uniform(lo, hi)
            if k == bad:
                off = BADOFF
            if prev is not None:
                off = max(off, prev + 2.2 - t)       # the next pulse starts 2.2 us later or more
            assert k == bad or off <= JIT_HI + 1e-9
            prev = t + off
            ts.append((prev, pol))
        out = []
        for k, (t, pol) in enumerate(ts):
            room = ts[k + 1][0] - t - 0.4 if k + 1 < len(ts) else 9
            out.append((t, pol, r.uniform(1.0, min(1.8, room))))
        return out

    def spiked(self, shaped, before=0, after=0.0):
        """Spikes of 0.1 to 0.6 us in the gaps, 0.5 us clear of everything."""
        r = self.rng
        out = list(shaped)
        gaps = [(a[0] + a[2], b[0]) for a, b in zip(shaped, shaped[1:])]
        if before:
            gaps.append((-before, 0.0))
        if after:
            gaps.append((shaped[-1][0] + shaped[-1][2], shaped[-1][0] + after))
        n = 0
        for g0, g1 in gaps:
            w = r.uniform(0.1, 0.6)
            if g1 - g0 >= w + 1.0 and r.random() < 0.6:
                out.append((r.uniform(g0 + 0.5, g1 - 0.5 - w), r.choice("PN"), w))
                n += 1
        return sorted(out), n

    def gap(self):
        return self.rng.choice((SLAVE_GAP, SLAVE_GAP + 0.5, self.rng.uniform(SLAVE_GAP, 24), self.rng.uniform(20, 70)))

    def ask(self, cb, addr, info, mode=None, spikes=False, late=None, other=None):
        """A right request. `late`: us after the end pulse of one more negative
        pulse a synchronised slave does not mind (KR19.12)."""
        bits = request_bits(cb, addr, info)
        ps = self.shape(pulses(bits), mode)
        note = "request cb=%d addr=%d info=%s" % (cb, addr, format(info, "05b"))
        if spikes:
            ps, n = self.spiked(ps, before=8, after=16.0)
            note += " with %d spikes" % n
        if late is not None:
            ps = ps + [(ps[-1][0] + late, "N", 1.4)]
            note += " and a pulse %.1f us after its end pulse, slave synchronised" % late
        end = max(p[0] for p in ps if p[1] == "P" and p[2] >= FILTER)
        n0 = len(self.reports)
        reply = self.reg.call(cb, addr, info)
        self.answers.append((reply, note))
        was_reset = len(self.reports) > n0 and self.reports[-1] == 0x50
        oth = None
        if other is not None:
            assert reply is None
            op = self.shape(pulses(answer_bits(other)))
            oth = (self.rng.uniform(24, 66), op, op[-1][0])
        self.items.append(Item(ps, end, self.gap(), oth, 2010.0 if was_reset else 0.0, note))
        return reply

    def bad(self, ps, note, shaped=False, end=78.0):
        """A telegram no slave may accept."""
        self.items.append(Item(ps if shaped else self.shape(ps), end, self.gap(), note="FAULT " + note))

    # what the slave can be asked
    def own(self, **kw):
        """One random right request to this slave with a defined effect that
        keeps its address."""
        r, a = self.rng, self.reg.addr
        k = r.randrange(10)
        if a == 0:
            return self.ask(1, 0, r.choice((0x10, 0x11, 0x12, 0x13)), **kw)
        if k < 5:
            return self.ask(0, a, r.randrange(16), **kw)
        if k < 7:
            return self.ask(0, a, 16 | r.randrange(16), **kw)
        return self.ask(1, a, r.choice((0x10, 0x11, 0x12, 0x13, 0x1E)), **kw)

    def foreign(self, **kw):
        """A request to another address, answered by that slave or by nobody."""
        r = self.rng
        a = r.choice([x for x in range(1, 32) if x != self.reg.addr])
        near = [self.reg.addr ^ (1 << i) for i in range(5)]
        near = [x for x in near if x]
        if r.random() < 0.6 and near:
            a = r.choice(near)
        cb = r.randrange(2)
        info = r.randrange(32) if not cb else r.choice((0x10, 0x11, 0x12, 0x13, 0x1E, 0x1C, 0x00))
        return self.ask(cb, a, info, other=r.randrange(16) if r.random() < 0.75 else None, **kw)

    def worst_us(self):
        """The longest this plan can take with a slave inside the limits."""
        t = self.first
        for it in self.items:
            t += it.end + max(75.0, (it.other[0] + it.other[2]) if it.other else GAP_MAX + 36) + it.gap + it.settle + 2
        return t


# ---- faults: each breaks one rule of KR19.6 to KR19.12 and, where it can, no other

def f_parity(p, bits):
    k = p.rng.randrange(1, 13)
    b = list(bits)
    b[k] ^= 1
    p.bad(pulses(b), "Parity_error: bit %d wrong" % k)


def f_start_extra(p, bits):
    ps = [(0.0, "P")] + [(t + 3.0, pol) for t, pol in pulses(bits)]
    p.bad(p.shape(ps, "small"), "Start_bit_error: a positive pulse 3 us before the start pulse", True, 81.0)


def f_start_inverted(p, bits):
    p.bad([(t, "N" if pol == "P" else "P") for t, pol in pulses(bits)],
          "Start_bit_error: every pulse with the wrong polarity")


def f_start_one(p, bits):
    """The start bit is a 1 and all else is right: only the start check sees it."""
    ps = [x for x in pulses([1] + bits[1:]) if x[0] >= 0]
    p.bad(ps, "Start_bit_error: the first pulse is positive, the rest a right telegram")


def f_alt_missing(p, bits):
    ps = pulses(bits)
    k = p.rng.choice([i for i, (t, _) in enumerate(ps) if round(t / 3) % 2])
    p.bad(ps[:k] + ps[k + 1:], "Alternating_error: the pulse at %d us is missing" % ps[k][0])


def f_alt_extra(p, bits):
    ps = pulses(bits)
    have = {round(t / 3) for t, _ in ps}
    n = p.rng.choice([n for n in range(1, 26, 2) if n not in have])
    k = max(i for i, (t, _) in enumerate(ps) if t < 3 * n)
    p.bad(ps[:k + 1] + [(3.0 * n, ps[k][1])] + ps[k + 1:],
          "Alternating_error: one more pulse at %d us, polarity as the one before" % (3 * n))


def f_noinfo(p, bits):
    """A bit without a mid-bit pulse, alternation whole."""
    ps = pulses(bits)
    c = [i for i in range(1, len(ps) - 2) if round(ps[i][0] / 3) % 2 and round(ps[i + 1][0] / 3) % 2 == 0
         and round(ps[i + 1][0] / 3) != 14]             # a hole there leaves what looks like an answer
    k = p.rng.choice(c)
    p.bad(ps[:k] + ps[k + 2:], "No_information_error: nothing at %d and %d us" % (ps[k][0], ps[k + 1][0]))


def _late(p, bits, odd):
    ps = pulses(bits)
    k = p.rng.choice([i for i, (t, _) in enumerate(ps[:-1]) if i and round(t / 3) % 2 == odd])
    p.bad(p.shape(ps, "small", bad=k), "Timing_error: the pulse due at %d us starts %.2f us late" % (ps[k][0], BADOFF), True)


def f_time_mid(p, bits):
    _late(p, bits, 0)


def f_time_edge(p, bits):
    _late(p, bits, 1)


def f_end(p, bits):
    p.bad(pulses(bits[:-1] + [0]), "End_bit_error: the end bit is 0")


def f_short(p, bits):
    n = p.rng.choice([2, 3, 4, 5, 6, 8, 9, 10, 11, 12])         # 7 could be another slave's answer
    ps = pulses(bits[:n])
    p.bad(ps, "No_information_error: only the first %d bits" % n)


def f_len15(p, bits):
    """A telegram of 15 bits: the next bit is a 1 (two pulses) or a 0 (one)."""
    ps = p.shape(pulses(bits), "small")
    e = ps[-1][0]
    if p.rng.randrange(2):
        ps += [(e + 3.0, "N", 1.4), (e + 6.0, "P", 1.4)]
    else:
        ps += [(e + 6.0, "N", 1.4)]
    p.bad(ps, "Length_error: a pulse in the 15th bit time", True)


def f_len_async(p, bits, late):
    """In the asynchronous state three bit times are supervised."""
    ps = p.shape(pulses(bits), "small")
    p.bad(ps + [(ps[-1][0] + late, "N", 1.4)],
          "Length_error: a pulse %.0f us after the end pulse, slave asynchronous" % late, True)


def sure_request(p):
    """A request of the slave's own with an even mix of equal and unequal bits,
    so that every fault finds its place, and one it would answer: WPAR."""
    while True:
        i = 16 | p.rng.randrange(16)
        bits = request_bits(0, p.reg.addr, i)
        have = {round(t / 3) for t, _ in pulses(bits)}
        if any(n in have for n in range(1, 24, 2)) and any(n not in have for n in range(1, 24, 2)):
            return bits


FAULTS = (f_parity, f_start_extra, f_start_inverted, f_start_one, f_alt_missing, f_alt_extra, f_noinfo,
          f_time_mid, f_time_edge, f_end, f_short, f_len15)


# ---------------------------------------------------------------- the runs

def plan_data(seed):
    """Everyday traffic: data, parameters, reads, other slaves, spikes."""
    p = Plan(seed, ndi=20)
    a = p.reg.addr
    p.ask(1, a, 0x1E)
    p.ask(0, a, 5)                          # Data_Exchange before a parameter: silence
    p.ask(0, a, 16 | p.rng.randrange(16))
    for d in (0, 15):
        p.ask(0, a, d)                      # all pulses, fewest pulses
    for k in range(44):
        if p.rng.random() < 0.3:
            p.foreign(spikes=k % 5 == 0)
        else:
            p.own(spikes=k % 3 == 0)
    for info in (0x10, 0x11, 0x12, 0x13):
        p.ask(1, a, info)
    while p.reg.di:
        p.ask(0, a, p.rng.randrange(16))
    p.ask(0, a, 9)                          # the inbox is empty: the last nibble again
    p.ask(0, a, 6)
    return p


def plan_life(seed):
    """Address, identity and reset: every row of Table 3.2, and codes the
    slave must not answer."""
    p = Plan(seed, ndi=12)
    r, a = p.rng, p.reg.addr
    p.ask(0, a, 16 | r.randrange(16))
    p.ask(0, a, r.randrange(16))
    for info in r.sample([1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 0x17, 0x1D, 0x1F], 5):
        p.ask(1, a, info)                   # no such call
    p.ask(1, 0, 0x11)                       # address 0 is not this slave
    p.ask(0, 0, a ^ 1 or 2)
    p.ask(1, a, 0x1C)                       # Reset_Slave
    p.ask(0, a, r.randrange(16))            # disabled again
    p.ask(1, a, 0x1E)
    p.ask(0, a, 16 | r.randrange(16))
    p.ask(0, a, r.randrange(16))
    p.ask(1, a, 0x00)                       # Delete_Address
    p.ask(0, a, r.randrange(16))
    p.ask(1, 0, 0x1E)                       # status 1
    p.ask(1, 0, 0x10)
    p.ask(1, 0, 0x1C)                       # reset: the stored address is back
    p.ask(1, 0, 0x11)
    p.ask(1, a, 0x1E)
    p.ask(0, a, 16 | r.randrange(16))
    p.ask(1, a, 0x00)
    for info in r.sample([0x14, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1B, 0x1D, 0x1F], 4):
        p.ask(1, 0, info)                   # no such call at address 0
    p.ask(1, 0, r.choice([x for x in range(16) if x != p.reg.id1]))      # Write_ID_Code_1
    p.ask(1, 0, 0x12)
    b = r.choice([x for x in range(1, 32) if x != a])
    p.ask(0, 0, b)                          # Address_Assignment
    p.ask(0, a, 16 | 3)
    p.ask(1, b, 0x12)
    p.ask(0, b, r.randrange(16))            # still disabled
    p.ask(0, b, 16 | r.randrange(16))
    p.ask(0, b, r.randrange(16))
    p.ask(1, 31, 0x15)                      # Broadcast (Reset)
    p.ask(0, b, r.randrange(16))
    p.ask(1, b, 0x1E)
    p.ask(1, b, 0x12)
    p.ask(0, b, 16 | r.randrange(16))
    p.ask(0, b, r.randrange(16))
    return p


def plan_zero(seed):
    """A slave out of the box: address 0."""
    p = Plan(seed, addr=0, ndi=3)
    r = p.rng
    p.ask(1, 0, 0x1E)
    p.ask(1, 0, 0x11)
    p.ask(1, 7, 0x11, other=5)
    p.ask(1, 0, 0x0F)
    p.ask(1, 0, 0x12)
    p.ask(1, 0, 0x00)
    p.ask(1, 0, 0x12)
    p.ask(0, 0, 31)                         # address 31
    p.ask(0, 31, 16 | r.randrange(16))
    for _ in range(4):
        p.ask(0, 31, r.randrange(16))
    p.ask(1, 31, 0x15)
    p.ask(1, 31, 0x13)
    return p


def plan_faults(seed, which):
    """Each fault, on a request the slave would answer; then a right one,
    which it must answer (KR19.13)."""
    p = Plan(seed, ndi=16)
    r = p.rng
    p.ask(0, p.reg.addr, 16 | r.randrange(16))
    p.ask(0, p.reg.addr, r.randrange(16))
    for f in which:
        for _ in range(2):
            f(p, sure_request(p))
            p.own()
            if r.random() < 0.4:
                p.foreign()
    return p


def plan_sync(seed):
    """The synchronous and asynchronous states (KR19.12, KR19.13)."""
    p = Plan(seed, ndi=16)
    r = p.rng
    a = p.reg.addr
    p.ask(0, a, 16 | r.randrange(16))
    for k in range(5):
        r.choice((f_parity, f_end, f_noinfo))(p, sure_request(p))       # now asynchronous
        f_len_async(p, sure_request(p), (12.0, 18.0)[k % 2])            # and it stays so
        p.ask(0, a, r.randrange(16))                                    # synchronous
        p.ask(0, a, 16 | r.randrange(16), late=12.0 + r.uniform(-0.3, 0.3))
        p.own()
        p.ask(1, a ^ (1 << r.randrange(5)) or a ^ 3, 0x11)              # right, not its own, no answer
        p.ask(0, a, r.randrange(16), late=12.0)
        p.foreign()
        p.own()
    return p


# ---------------------------------------------------------------- the line

class Master:
    """The line as the slave's receiver shows it: requests, other slaves'
    answers, spikes. A model on the Rig's interface. The next request follows
    the slave's own answer (its first falling edge on TX), or 75 us of
    silence after the end pulse."""

    def __init__(self, plan):
        self.plan = plan
        self.i = 0
        self.q = []                # [(cycle, pin, level)], ascending
        self.k = 0
        self.next = None
        self.watch = None          # (from, to) cycles
        self.done = None

    def _put(self, rig, t0, ps):
        us = rig.clk_hz / 1e6
        ev = []
        for t, pol, w in ps:
            c = t0 + int(round(t * us))
            pin = PP if pol == "P" else NP
            ev += [(c, pin, 1), (c + int(round(w * us)), pin, 0)]
        self.q = sorted(self.q[self.k:] + ev)
        self.k = 0

    def __call__(self, rig):
        c = rig.cycle
        q = self.q
        while self.k < len(q) and c >= q[self.k][0]:
            rig.set_ext(q[self.k][1], q[self.k][2])
            self.k += 1
        us = rig.clk_hz / 1e6
        if self.watch is not None:
            if c < self.watch[0]:
                return
            it = self.plan.items[self.i]
            if c >= self.watch[1]:
                self._next(c, it.gap + it.settle, us)
            elif not rig.level(TX):
                # an answer that came too early does not pull the next request in
                self._next(max(c, self.watch[0] + int(18 * us)), 36 + max(it.gap, SLAVE_GAP) + TX_TOL + it.settle, us)
            return
        if self.done is not None:
            return
        if self.next is None:
            self.next = int(self.plan.first * us)
        lead = int(10 * us)        # spikes before the start pulse
        if c >= self.next - lead:
            it = self.plan.items[self.i]
            t0 = self.next
            self._put(rig, t0, it.pulses)
            end = t0 + int(round(it.end * us))
            if it.other:
                s = end + int(round(it.other[0] * us))
                self._put(rig, s, it.other[1])
                self._next(s + int(round(it.other[2] * us)), max(it.gap, SLAVE_GAP), us)
            else:
                self.watch = (end, end + int(75 * us))

    def _next(self, c, us_, us):
        self.watch = None
        self.next = c + int(round(us_ * us))
        self.i += 1
        if self.i >= len(self.plan.items):
            self.done = self.next


# ---------------------------------------------------------------- decoders (recorded edges only)

class JudgeError(Exception):
    """The judge's own side is wrong, not the firmware."""


def read_pulses(ep, en, clk):
    """[(start us, "P"/"N")] of the two comparator outputs, activity under
    750 ns dropped (KR19.5)."""
    out = []
    for e, pol in ((ep, "P"), (en, "N")):
        out += [(c * 1e6 / clk, pol) for c, n, v in pj.pulses(e) if v and n * 1e6 / clk >= FILTER]
    return sorted(out)


def read_line(ps):
    """The UART of KR19.6 to KR19.13 on the pulses: [(kind, us of the end
    pulse, bits)] with kind "request", "answer" (another slave's) or the name
    of the error."""
    out = []
    sync = None                    # not known after reset, and after another slave's fault
    i = 0
    n = len(ps)
    lead = None                    # what the line did last: None or the end of the last right request
    while i < n:
        t0, pol = ps[i]
        grid, err = {}, None
        j = i + 1
        if pol != "N":
            err = "Start_bit_error"
        prev = pol
        size = None
        while err is None:
            t = ps[j][0] - t0 if j < n else 1e9
            m = max(grid) if grid else 0
            due = (m // 2 + 1) * 2               # the next bit's middle
            if m == 12 and t > 36 + 9 and prev == "P":
                size = 7
                break
            if m == 26:
                size = 14
                break
            if t > due * HALF + WIN_HI + EPS:
                err = "No_information_error"
                break
            k = int(round((t - 0.3125) / HALF))  # the middle of a window is 0.3125 us late
            if not WIN_LO - EPS <= t - k * HALF <= WIN_HI + EPS or k in grid or k == 0:
                err = "Timing_error"
            elif ps[j][1] == prev:
                err = "Alternating_error"
            else:
                grid[k] = ps[j][1]
                prev = ps[j][1]
                j += 1
        bits = None
        if err is None:
            bits = [0] + [1 if grid[2 * b] == "P" else 0 for b in range(1, size)]
            end = ps[j - 1][0]
            if bits[-1] != 1:
                err = "End_bit_error"
            elif parity(bits[1:-1]):
                err = "Parity_error"
        if err is None and size == 7:
            out.append(("answer", end, bits))
            if lead is None:
                sync = None
            lead = None
            i = j
            continue
        if err is None:
            nxt = ps[j][0] - end if j < n else 1e9
            if nxt < 9:
                err = "Length_error"
            elif nxt < 20.5 and not (sync and nxt >= 18 - EPS):
                if sync is None:
                    raise JudgeError("a pulse %.1f us after a request in an unknown state" % nxt)
                if sync is False:
                    err = "Length_error"
        if err is None:
            out.append(("request", end, bits))
            lead = end
            sync = True
            i = j
            if j < n and ps[j][0] - end < 18 - EPS:
                i, sync = j + 1, None
            continue
        out.append((err, ps[min(j, n) - 1][0], bits))
        if lead is not None and t0 - lead < 67.5:
            sync = None                           # a faulty answer of another slave
        else:
            sync = False
        lead = None
        while j < n and ps[j][0] - ps[j - 1][0] < PAUSE:      # wait for a pause
            j += 1
        i = j
    return out


def read_stream(edges, clk, tol_lo=WIN_LO, tol_hi=WIN_HI):
    """The slave's Manchester-II stream: ([(us of the first fall, nibble,
    edges)], problems). Every edge must belong to an answer of 7 bits (KR19.2,
    KR19.4, and KR19.6 to KR19.12 with the numbers of an answer)."""
    prob, out = [], []
    if edges[0][1] != 1:
        prob.append("the stream is low at the start of the recording")
    e = [(c * 1e6 / clk, v) for c, v in edges[1:]]
    i = 0
    while i < len(e):
        t0, v = e[i]
        err = None
        grid = {}
        j = i + 1
        if v:
            err = "Start_bit_error: a rise first"
        while err is None and j < len(e) and e[j][0] - t0 < 12.5 * HALF:
            t = e[j][0] - t0
            k = int(round((t - 0.3125) / HALF))
            if k in grid or k == 0 or not tol_lo - 1e-3 <= t - k * HALF <= tol_hi + 1e-3:
                err = "Timing_error: an edge %.3f us after the first" % t
                break
            grid[k] = e[j][1]
            j += 1
        if err is None:
            miss = [b for b in range(1, 7) if 2 * b not in grid]
            if miss:
                err = "No_information_error: bit %d has no edge in its middle" % miss[0]
            else:
                bits = [0] + [grid[2 * b] for b in range(1, 7)]
                if bits[-1] != 1:
                    err = "End_bit_error"
                elif parity(bits[1:-1]):
                    err = "Parity_error: bits %s" % bits
                elif j < len(e) and e[j][0] - e[j - 1][0] < 9:
                    err = "Length_error: an edge %.2f us after the end bit's" % (e[j][0] - e[j - 1][0])
        if err:
            prob.append("answer at %.2f us: %s" % (t0, err))
            j = max(j, i + 1)
            while j < len(e) and e[j][0] - e[j - 1][0] < PAUSE:
                j += 1
        else:
            out.append((t0, bits[1] << 3 | bits[2] << 2 | bits[3] << 1 | bits[4],
                        [(k, x[0] - t0 - k * HALF) for k, x in zip(sorted(grid), e[i + 1:j])]))
        i = j
    return out, prob


# ---------------------------------------------------------------- the checks

def wanted(rig, plan):
    """From the recorded pulses alone: [(us of the end pulse, answer or None)]
    of every right request, and the reports. Checked against the plan, so a
    fault of the judge shows as one."""
    line = read_line(read_pulses(rig.edges(PP), rig.edges(NP), rig.clk_hz))
    reg = Registers(*plan.args)
    want = []
    for kind, end, b in line:
        if kind == "request":
            a = b[2] << 4 | b[3] << 3 | b[4] << 2 | b[5] << 1 | b[6]
            i = b[7] << 4 | b[8] << 3 | b[9] << 2 | b[10] << 1 | b[11]
            want.append((end, reg.call(b[1], a, i)))
    if [w[1] for w in want] != [a for a, _ in plan.answers] or reg.reports != plan.reports:
        raise JudgeError("the recorded line does not hold the plan: %d requests read, %d planned (%s)"
                         % (len(want), len(plan.answers), [k[0] for k in line][:40]))
    return want, reg.reports


def check_answers(rig, plan):
    """Every request that asks for an answer has it, in time and right; no
    other edge on the stream."""
    got, prob = read_stream(rig.edges(TX), rig.clk_hz)
    assert not prob, "%d faults on the stream, first: %s" % (len(prob), prob[:3])
    want, _ = wanted(rig, plan)
    g = list(got)
    for n, (end, nib) in enumerate(want):
        note = "request %d (%s), end pulse at %.1f us" % (n, plan.answers[n][1], end)
        assert not g or g[0][0] > end, "an answer at %.1f us that no request asked for, before %s" % (g[0][0], note)
        after = want[n + 1][0] - 78 if n + 1 < len(want) else 1e12
        mine = [x for x in g if x[0] < after and x[0] - end < 80]
        if nib is None:
            assert not mine, "%s wants no answer; one started %.2f us later" % (note, mine[0][0] - end)
            continue
        assert mine, "%s got no answer; expected %s" % (note, format(nib, "04b"))
        t = mine[0][0] - end
        assert GAP_MIN - EPS <= t <= GAP_MAX + EPS, "%s: the answer starts %.2f us after it, not 18 to 66" % (note, t)
        assert mine[0][1] == nib, "%s: answered %s, expected %s" % (note, format(mine[0][1], "04b"), format(nib, "04b"))
        g.remove(mine[0])
    assert not g, "%d answers that no request asked for, first at %.1f us" % (len(g), g[0][0])
    return got


def check_reports(rig, plan):
    got = list(rig.out[0])
    assert got == plan.reports, "reports %s, expected %s" % (bytes(got).hex(" "), bytes(plan.reports).hex(" "))


def check_timing_edges(rig):
    got, prob = read_stream(rig.edges(TX), rig.clk_hz)
    assert not prob, prob[:3]
    assert got, "no answer on the stream"
    for t0, nib, off in got:
        for k, d in off:
            assert abs(d) <= TX_TOL + 1e-3, ("answer at %.1f us: the edge due %d us after the first is %+.3f us off "
                                             "(limit 0.25)" % (t0, 3 * k, d))
    return got


def check_all(rig, plan):
    got = check_answers(rig, plan)
    check_reports(rig, plan)
    check_timing_edges(rig)
    return got


# ---------------------------------------------------------------- firmware runs

def run_fw(plan, clk_hz, path=None):
    path = path or pj.fw_path(FW)
    assert os.path.exists(path), "no firmware at %s" % path
    rig = pj.Rig(path, clk_hz, max_words=512)
    rig.send(plan.inbox)
    master = rig.add(Master(plan))
    lim = int((plan.worst_us() + 200) * clk_hz / 1e6)
    assert rig.run(until=lambda r: master.done is not None and r.cycle > master.done, limit=lim), \
        "the run did not end: the slave holds the line"
    rig.run(cycles=int(100 * clk_hz / 1e6))
    return rig


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_asi_fits(clk_hz):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware at %s" % path
    _, _, words = pj.assemble(path, clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    for w in ("LATE", "UNBOUNDED", "LIMIT"):
        assert w not in report, "%s in the timing report:\n%s" % (w, report)


DECODES = [(plan_data, 101), (plan_data, 102), (plan_life, 201), (plan_life, 202), (plan_zero, 301)]


@pytest.mark.parametrize("make,seed", DECODES, ids=lambda x: getattr(x, "__name__", x))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_asi_decodes(clk_hz, make, seed):
    plan = make(seed)
    rig = run_fw(plan, clk_hz)
    check_answers(rig, plan)
    check_reports(rig, plan)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_asi_timing(clk_hz):
    plan = plan_data(103)
    rig = run_fw(plan, clk_hz)
    check_answers(rig, plan)            # 18 to 66 us, and silence elsewhere
    got = check_timing_edges(rig)
    assert len(got) == sum(a is not None for a, _ in plan.answers)


ERRORS = [("line code", FAULTS[1:7]), ("time and length", FAULTS[7:]), ("parity", FAULTS[:1] * 6), ("sync", None)]


def plan_error(name, which, seed=0):
    return plan_sync(500 + seed) if which is None else plan_faults(400 + seed + len(name), which)


@pytest.mark.parametrize("name,which", ERRORS, ids=[n for n, _ in ERRORS])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_asi_errors(clk_hz, name, which):
    """A faulty request gets silence, no report and no change; the next right
    one is answered."""
    plan = plan_error(name, which)
    rig = run_fw(plan, clk_hz)
    check_answers(rig, plan)
    check_reports(rig, plan)


# ---------------------------------------------------------------- broken copies

class Copy:
    """A recording with the stream or the reports edited."""

    def __init__(self, rig, tx=None, out=None):
        self.rig, self.tx, self.out = rig, tx, {0: list(rig.out[0]) if out is None else out}
        self.clk_hz, self.ns, self.cycles = rig.clk_hz, rig.ns, rig.cycles

    def edges(self, pin):
        return self.tx if pin == TX and self.tx is not None else self.rig.edges(pin)


def broken_copies(rig, plan):
    """[(name, Copy)]: each is wrong for any slave inside the sheet's limits.
    An answer is found by the decoder; the edits are placed from its first
    edge and the limits."""
    clk = rig.clk_hz
    e = rig.edges(TX)
    got, _ = read_stream(e, clk)
    want, _ = wanted(rig, plan)
    asked = [w for w in want if w[1] is not None]
    assert len(got) == len(asked) >= 4
    us = clk / 1e6
    cyc = lambda t: int(round(t * us))  # noqa: E731
    out = []

    def without(n):
        a, b = got[n][0], got[n][0] + 45
        return [x for x in e if not a - 0.01 <= x[0] * 1e6 / clk <= b]

    def put(n, t0, bits, off=None):
        """The answer n replaced by our own waveform with its first edge at t0."""
        base = without(n)
        new = [(cyc(t0 + t + (off or {}).get(int(round(t / 3)), 0.0)), v) for t, v in transitions(bits)]
        return sorted(base + new)

    n = 2
    t0, nib, _ = got[n]
    end = asked[n][0]
    for k in range(1, 5):                              # a data bit and the parity bit, both turned
        b = pj.invert(e, cyc(t0 + 6 * k - 3), cyc(t0 + 6 * k + 3))
        b = pj.invert(b, cyc(t0 + 27), cyc(t0 + 33))
        out.append(("bit %d and the parity turned" % k, Copy(rig, b)))
    out.append(("one data bit turned", Copy(rig, pj.invert(e, cyc(t0 + 9), cyc(t0 + 15)))))
    out.append(("another nibble", Copy(rig, put(n, t0, answer_bits(nib ^ 5)))))
    out.append(("bits in reverse", Copy(rig, put(n, t0, answer_bits(nib ^ 8 if nib == int(format(nib, "04b")[::-1], 2)
                                                                    else int(format(nib, "04b")[::-1], 2))))))
    odd = answer_bits(nib)
    odd[5] ^= 1
    out.append(("odd parity", Copy(rig, put(n, t0, odd))))
    out.append(("end bit 0", Copy(rig, put(n, t0, answer_bits(nib)[:-1] + [0]))))
    out.append(("no answer", Copy(rig, without(n))))
    out.append(("answer too early", Copy(rig, put(n, end + GAP_MIN - 0.5, answer_bits(nib)))))
    out.append(("answer too late", Copy(rig, put(n, end + GAP_MAX + 0.5, answer_bits(nib)))))
    out.append(("an edge 0.35 us late", Copy(rig, put(n, t0, answer_bits(nib), {6: 0.35}))))
    out.append(("an edge 0.35 us early", Copy(rig, put(n, t0, answer_bits(nib), {12: -0.35}))))
    out.append(("bit time 5.8 us", Copy(rig, put(n, t0, answer_bits(nib), {k: -0.1 * k for k in range(13)}))))
    out.append(("inverted", Copy(rig, [(c, 1 - v) for c, v in e])))
    quiet = [w for w in want if w[1] is None]
    if quiet:
        q = quiet[0][0] + 30
        out.append(("an answer nobody asked for",
                    Copy(rig, sorted(e + [(cyc(q + t), v) for t, v in transitions(answer_bits(3))]))))
    out.append(("a glitch in the idle time", Copy(rig, pj.invert(e, cyc(end - 40), cyc(end - 39.8)))))
    r = list(rig.out[0])
    out.append(("a report missing", Copy(rig, None, r[:1] + r[2:])))
    out.append(("a report wrong", Copy(rig, None, r[:2] + [r[2] ^ 1] + r[3:])))
    return out


def assert_broken(rig, plan):
    check_all(rig, plan)
    for name, c in broken_copies(rig, plan):
        try:
            check_all(c, plan)
        except AssertionError:
            continue
        raise JudgeError("the broken copy '%s' passes" % name)


def test_asi_broken():
    plan = plan_life(203)
    assert_broken(run_fw(plan, pj.CLOCKS[0]), plan)


# ---------------------------------------------------------------- self-checks

class FakeRig:
    """The Rig's interface without a chip: a Python slave drives TX."""

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, clk_hz, plan, **kw):
        self.clk_hz = int(clk_hz)
        self.m = None
        self.cycle = 0
        self.pin = {PP: 0, NP: 0, TX: 1}
        self.rec = {k: [(0, v)] for k, v in self.pin.items()}
        self.out = {0: [], 1: []}
        master, slave = Master(plan), PySlave(self, plan, **kw)
        lim = (plan.worst_us() + 200) * clk_hz / 1e6
        while (master.done is None or self.cycle < master.done + 100 * clk_hz / 1e6) and self.cycle < lim:
            master(self)
            slave()
            self.cycle += 1

    def level(self, pin):
        return self.pin[pin]

    def driven(self, pin):
        return True

    def set_ext(self, pin, v):
        if self.pin[pin] != v:
            self.pin[pin] = v
            self.rec[pin].append((self.cycle, v))

    def edges(self, pin):
        return self.rec[pin]


class PySlave:
    """A slave written apart from the decoders above, cycle by cycle, with its
    choices and its possible mistakes as parameters."""

    def __init__(self, rig, plan, gap=40.0, off=(0.0,), lo=-0.8, hi=1.4, filt=0.75, pause=11.0, first=8.5,
                 three=20.5, bug=""):
        self.r, self.us = rig, rig.clk_hz / 1e6
        self.reg = Registers(*plan.args)
        self.gap, self.off, self.lo, self.hi, self.filt, self.pause = gap, off, lo, hi, filt, pause
        self.first, self.three, self.bug = first, three, bug
        self.up = {PP: None, NP: None}
        self.last = -1e9
        self.state = "idle"
        self.sync = False
        self.tx = []
        self.k = 0
        self.noff = 0

    def fail(self):
        self.state, self.sync = "error", self.bug == "always synchronous"
        if self.bug == "no wait for a pause":
            self.state = "idle"

    def pulse(self, t, pol):
        if self.state == "error" and t - self.last > self.pause:
            self.state = "idle"
        self.last = t
        if self.state == "idle":
            if pol != "N" and self.bug != "no start check":
                return self.fail()
            self.t0, self.got, self.prev, self.state = t, {}, pol, "in"
        elif self.state == "in":
            d = (t - self.t0) / 3.0
            n = int(d + 0.4)
            o = (d - n) * 3
            if not self.lo <= o <= self.hi and self.bug != "no time check":
                return self.fail()
            if pol == self.prev and self.bug != "no alternation check":
                return self.fail()
            self.prev = pol
            self.got[n] = pol
            if n >= 26:
                self.end = t
                b = [int(self.got.get(2 * k) == "P") for k in range(1, 14)]
                if self.bug != "no end check" and not b[12]:
                    return self.fail()
                if sum(b[:12]) % 2 and self.bug != "no parity check":
                    return self.fail()
                self.bits = b
                self.state = "after"
        elif self.state == "after":
            if t - self.end < (self.first if self.sync else self.three) and self.bug != "no length check":
                self.fail()

    def __call__(self, _=None):
        r = self.r
        t = r.cycle / self.us
        while self.k < len(self.tx) and t >= self.tx[self.k][0]:
            r.set_ext(TX, self.tx[self.k][1])
            self.k += 1
        for pin, pol in ((PP, "P"), (NP, "N")):
            if r.level(pin):
                if self.up[pin] is None:
                    self.up[pin] = t
                if self.up[pin] >= 0 and t - self.up[pin] >= (0 if self.bug == "no spike filter" else self.filt):
                    s, self.up[pin] = self.up[pin], -1.0
                    self.pulse(s, pol)
            else:
                self.up[pin] = None
        if self.state == "in":
            due = max([0] + [k for k in self.got if k % 2 == 0]) + 2
            if t - self.t0 > due * 3 + self.hi + self.filt + 0.1:
                if self.bug == "no information check" and due < 26 and t - self.t0 < 80:
                    self.got[due] = self.got.get(due - 2, "N")      # the line kept its level
                else:
                    self.fail()
        elif self.state == "after":
            wait = self.first if self.sync or self.bug == "never asynchronous" else self.three
            if t > self.end + wait + self.filt:
                self.accept()
        elif self.state == "error" and t - self.last > self.pause:
            self.state = "idle"

    def accept(self):
        self.state, self.sync = "idle", self.bug != "always asynchronous"
        b = self.bits
        num = lambda x: int("".join(map(str, x)), 2)  # noqa: E731
        reg, bug = self.reg, self.bug
        a = num(b[1:6])
        if bug == "answers every address" and a != 0:
            a = reg.addr
        if bug == "data without a parameter":
            reg.ded = False
        old = reg.stored
        ans = reg.call(b[0], a, num(b[6:11]))
        if bug == "address lost at reset" and reg.reports[-1:] == [0x50]:
            reg.addr = 0
        if bug == "deleted for good" and reg.reports[-1:] == [0x40]:
            reg.stored = 0
        assert old is not None
        self.r.out[0][:] = reg.reports
        if ans is None:
            return
        bits = answer_bits(ans)
        if bug == "odd parity":
            bits[5] ^= 1
        if bug == "bits in reverse":
            bits[1:5] = bits[4:0:-1]
        t0 = max(self.end + self.gap, self.r.cycle / self.us)
        tr = []
        for t, v in transitions(bits):
            o = 0.0
            if t:
                o = self.off[self.noff % len(self.off)]
                self.noff += 1
            tr.append((t0 + t + o, v if bug != "inverted" else 1 - v))
        self.tx += tr


RIGHT = [
    dict(gap=18.05, off=(0.23, -0.23), first=7.8, filt=0.7),
    dict(gap=40.0),
    dict(gap=65.9, off=(-0.22, 0.0, 0.22), pause=14.5, first=10.5, filt=0.92, lo=-1.0, hi=1.65),
    dict(gap=24.0, off=(0.22,), pause=8.6, lo=-0.75, hi=1.35, filt=0.65),
]
MANY = [(m, s) for m, s in DECODES] + [(lambda s, n=n, w=w: plan_error(n, w, s), 0) for n, w in ERRORS]


def test_asi_selfcheck_vectors():
    """The source's worked examples."""
    # ASI4U Figure 4.13: 0 0 1 0 1 (KR19.2)
    assert transitions([0, 0, 1, 0, 1]) == [(0, 0), (3, 1), (6, 0), (12, 1), (18, 0), (24, 1)]
    # Siemens system manual, "The individual steps involved in APM" (KR19.25):
    # 0 0 1 0 0 1 1, read from the figure: N P N P N P N P N P at these times
    fig = [(0, "N"), (3, "P"), (6, "N"), (12, "P"), (18, "N"), (21, "P"), (24, "N"), (30, "P"), (33, "N"), (36, "P")]
    assert pulses([0, 0, 1, 0, 0, 1, 1]) == fig
    assert answer_bits(4) == [0, 0, 1, 0, 0, 1, 1]           # it is a whole answer: 0100
    got = read_line([(100.0 + t, p) for t, p in fig])
    assert [(k, b) for k, _, b in got] == [("answer", [0, 0, 1, 0, 0, 1, 1])]
    us = 60
    e = [(0, 1)] + [(int((100 + t) * us), v) for t, v in transitions([0, 0, 1, 0, 0, 1, 1])]
    g, prob = read_stream(e, us * 1e6)
    assert not prob and [x[1] for x in g] == [4]
    # Table 3.2's rows with a printed parity bit
    assert request_bits(1, 31, 0x15) == [0, 1, 1, 1, 1, 1, 1, 1, 0, 1, 0, 1, 1, 1]      # Broadcast (Reset)
    assert request_bits(1, 0, 0x1D) == [0, 1, 0, 0, 0, 0, 0, 1, 1, 1, 0, 1, 1, 1]       # Enter Program Mode
    assert answer_bits(6) == [0, 0, 1, 1, 0, 0, 1]           # Address Assignment, Reset Slave
    assert answer_bits(0) == [0, 0, 0, 0, 0, 0, 1]           # Delete Address, Write ID Code 1
    # a request is 14 bit times, an answer 7, the pulse counts n = 26 and 12
    for b in (request_bits(1, 21, 9), answer_bits(9)):
        assert pulses(b)[-1] == ((len(b) - 1) * 6, "P") and pulses(b)[0] == (0, "N")


def test_asi_selfcheck_faults():
    """Each fault trips the rule it is named for, in the judge's own decoder."""
    for f in FAULTS:
        for seed in range(40):
            p = Plan(seed)
            f(p, sure_request(p))
            it = p.items[0]
            ps = [(100 + t, pol) for t, pol, _ in sorted(it.pulses)]
            got = read_line(ps)
            names = [it.note.split()[1].rstrip(":")]
            if f is f_time_mid:                   # then the middle is also without its pulse (KR19.9)
                names.append("No_information_error")
            assert got and got[0][0] in names, (f.__name__, seed, it.note, got[0])
            assert all(k != "request" for k, _, _ in got), (f.__name__, seed, got)


@pytest.mark.parametrize("n", range(len(RIGHT)))
def test_asi_selfcheck_model(n):
    """Right slaves at the ends and in the middle of every limit pass every
    check, and every broken copy of each fails."""
    for k, (make, seed) in enumerate(MANY):
        plan = make(seed)
        rig = FakeRig(50_000_000 if k in (0, 7) else 20_000_000, plan, **RIGHT[n])
        check_all(rig, plan)
        if k in (2, 4):
            assert_broken(rig, plan)
    plan = rtl_plan()
    assert len(plan.inbox) <= 16 and plan.worst_us() * 60 + 5000 < 200_000
    check_all(FakeRig(60_000_000, plan, **RIGHT[n]), plan)
    plan = plan_life(203)
    assert_broken(FakeRig(60_000_000, plan, **RIGHT[n]), plan)


BUGS = ["no spike filter", "no start check", "no time check", "no alternation check", "no end check",
        "no parity check", "no length check", "no information check", "always synchronous", "never asynchronous",
        "always asynchronous", "no wait for a pause", "answers every address", "data without a parameter",
        "address lost at reset", "deleted for good", "odd parity", "bits in reverse", "inverted"]
WRONG = [dict(bug=b) for b in BUGS] + [dict(gap=17.5, first=7.8), dict(gap=66.6), dict(off=(0.35, 0.0)),
                                       dict(off=(0.0, -0.35)), dict(lo=-1.4, hi=2.0), dict(lo=-0.5), dict(hi=1.0),
                                       dict(filt=0.3), dict(filt=1.2), dict(pause=20.0)]


@pytest.mark.parametrize("part", range(3))
def test_asi_selfcheck_wrong(part):
    """A slave with one mistake fails at least one run."""
    for kw in WRONG[part::3]:
        caught = False
        for make, seed in reversed(MANY):
            plan = make(seed)
            rig = FakeRig(20_000_000, plan, **kw)
            try:
                check_all(rig, plan)
            except AssertionError:
                caught = True
                break
        assert caught, "a slave with %s passes" % kw


def test_asi_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for plan in (plan_zero(301), rtl_plan()):
        rig = run_fw(plan, pj.CLOCKS[0], str(null))
        with pytest.raises(AssertionError):
            check_answers(rig, plan)
        with pytest.raises(AssertionError):
            check_reports(rig, plan)
        with pytest.raises(AssertionError):
            check_timing_edges(rig)


def test_asi_selfcheck_rig(tmp_path):
    """The Python slave on the real Rig, its stream put on the undriven pad."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for plan, clk in ((rtl_plan(), pj.CLOCKS[0]), (plan_sync(501), pj.CLOCKS[1])):
        rig = pj.Rig(str(null), clk)
        master = rig.add(Master(plan))
        rig.add(PySlave(rig, plan))
        rig.run(until=lambda r: master.done is not None and r.cycle > master.done, limit=2_000_000)
        rig.run(cycles=6000)
        check_all(rig, plan)
        assert_broken(rig, plan)


# ---------------------------------------------------------------- the RTL case

def rtl_plan():
    p = Plan(19, addr=0x15, ndi=4)
    a = p.reg.addr
    p.ask(0, a, 16 | 0x9, mode="small")             # Write_Parameter
    p.ask(0, a, 0x6, mode="wide", spikes=True)      # Data_Exchange
    p.ask(0, a ^ 4, 0x3, other=0xB)                 # another slave's exchange
    f_parity(p, sure_request(p))                    # silence
    p.ask(0, a, 0xF, mode="early")
    p.ask(1, a, 0x11, mode="late")                  # Read_ID_Code
    p.ask(1, a, 0x1C)                               # Reset_Slave, the last
    p.items[-1].settle = 0.0
    return p


def rtl_case(clk_hz=pj.CLOCKS[0]):
    plan = rtl_plan()
    path = pj.fw_path(FW)
    _, _, words = pj.assemble(path, clk_hz, max_words=512)

    def check(rig):
        check_all(rig, plan)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(plan.inbox), models=[Master(plan)],
                cycles=int(plan.worst_us() * clk_hz / 1e6) + 5000, pins={"p": PP, "n": NP, "tx": TX},
                max_words=512 if words > 256 else 256, drain=True, check=check)


def test_asi_rtl_case():
    assert os.path.exists(pj.fw_path(FW)), "no firmware at %s" % pj.fw_path(FW)
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
