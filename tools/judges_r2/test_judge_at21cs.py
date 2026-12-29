"""Hidden judge of round 2, R2-29 `at21cs`: Keyer as an AT21CS01 single-wire
serial EEPROM (Atmel-8903A, facts KR29.1 to KR29.39).

The judge plays the bus master (and, now and then, a second slave) on the
SI/O pin, records the pad and reads the recording back with its own decoder,
which was written from the datasheet and works on the edges alone: it follows
the speed, the byte and the direction of every bit frame from what is on the
wire. sigrok has no decoder for this bus.

- fits:    60 and 50 MHz, at most 512 words, --check-timing clean;
- decodes: the transactions on the wire and the records in the outbox are
           what a right device gives, High Speed and Standard Speed;
- noise:   the same in Standard Speed with spikes of up to tNOISE;
- errors:  the NACKs, silences and aborted writes the datasheet asks for;
- timing:  tHLD0, tDACK and the start of the device's pull, on the edges;
- broken:  edited copies of the recording are refused;
- self-checks with no firmware: worked examples, right devices at both ends
  and the middle of every limit, wrong devices, a firmware that only halts.
"""

import collections
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/at21cs.s"
SIO = 4                                     # uio4
PINS = {"sio": SIO}

# ------------------------------------------------- the datasheet's numbers, us
# Tables 9-3 and 9-4 (KR29.10 to KR29.24): (min, max).
Limits = collections.namedtuple("Limits", "reset htss bit low0 low1 hld0 rcv")
HS = Limits(48, 150, (8, 25), (6, 16), (1, 2), (2, 6), 2)       # tBIT min = tLOW0 + tPUP + tRCV
SS = Limits(480, 600, (40, 100), (24, 64), (4, 8), (8, 24), 8)
LIM = {"HS": HS, "SS": SS}
T_RRT = 8                                   # reset recovery, min
T_DACK = (8, 24)                            # discovery response
T_DRR = (1, 2)
T_WR = 5000                                 # write cycle, max
T_NOISE = 0.5
MFG_ID = (0x00, 0xD2, 0x00)                 # "00D200h"
IDLE_FIRST = 200                            # before the master's first edge
TAIL = 300                                  # after the last stop condition

OP_EE, OP_SEC, OP_ID, OP_STD, OP_HIGH = 0xA, 0xB, 0xC, 0xD, 0xE
OPCODES = {1, 2, 7, 0xA, 0xB, 0xC, 0xD, 0xE}
BAD_OPS = [o for o in range(16) if o not in OPCODES]


def dev(op, addr, rw):
    return op << 4 | addr << 1 | rw


def config(addr, locked, zones):
    return zones << 4 | locked << 3 | addr


# ---------------------------------------------------------------- the script
# What the master does. A Write also carries: `restart` (the next item comes
# after a repeated Start, tHTSS, in place of Stop and Start), `part` (bits of
# an unfinished byte), `reset` (broken off by the Reset that follows, at a bit
# boundary), `other` (addressed to the second slave, which the judge plays).

Reset = collections.namedtuple("Reset", "")
Write = collections.namedtuple("Write", "dev data restart part reset other", defaults=(False, (), False, False))
Read = collections.namedtuple("Read", "dev n other", defaults=(None,))


def expected(script, cfg, feed):
    """(events on the wire, outbox bytes) for a right device, and the feed
    bytes it uses, from the datasheet's rules."""
    addr, locked, zones = cfg & 7, cfg >> 3 & 1, cfg >> 4
    feed = list(feed)
    ev, out, speed = [], [], "HS"
    for it in script:
        if isinstance(it, Reset):
            speed = "HS"
            ev.append(("reset", True))
            out += [0x5A, 0]
            continue
        op, rw, mine = it.dev >> 4, it.dev & 1, (it.dev >> 1 & 7) == addr
        now = speed
        if it.other:
            acks = True
        elif not mine or op not in OPCODES:
            acks = False
        elif op == OP_ID:
            acks = rw == 1
        elif op == OP_STD:
            acks = rw == 0 or speed == "SS"
        elif op == OP_HIGH:
            acks = rw == 0 or speed == "HS"
        else:
            acks = True
        if isinstance(it, Write) and it.part and not it.data and it.dev < 0:
            ev.append(("txn", now, (), it.part, "stop"))            # broken off in the device address
            continue
        by = [(it.dev, 0 if acks else 1)]
        if acks and mine:
            out += [0x44, it.dev]
            if op == OP_STD and not rw:
                speed = "SS"
            if op == OP_HIGH and not rw:
                speed = "HS"
        part, end = (), "stop"
        if acks and isinstance(it, Read):
            for i in range(it.n):
                v = it.other[i] if it.other else MFG_ID[i % 3] if op == OP_ID else feed.pop(0)
                by.append((v, 1 if i == it.n - 1 else 0))
        elif acks and op not in (OP_STD, OP_HIGH):
            n = 0
            ok = True
            for i, v in enumerate(it.data):
                if i == 0:
                    zone = v >> 5 & 3
                    ro = bool(zones >> zone & 1) if op == OP_EE else bool(locked)
                    by.append((v, 0))
                    if mine:
                        out += [0x41, v]
                    continue
                ok = it.other or not ro
                by.append((v, 0 if ok else 1))
                if not ok:
                    break
                n += 1
                if mine:
                    out += [0x57, v]
            if ok:
                part = it.part
                end = "reset" if it.reset else "stop"
                if mine and n and not part and not it.reset:
                    out += [0x53, n]
        ev.append(("txn", now, tuple(by), part, end))
    return ev, out, feed


# ---------------------------------------------------------------- the master

class Master:
    """The bus master (and the second slave) on the Rig interface only. Every
    time it uses is inside the datasheet's limits: `profile` "min" and "max"
    put each at its end, "rand" picks an end or a value between them."""

    def __init__(self, clk_hz, script, seed=1, profile="rand", noise=False):
        self.us = clk_hz / 1e6
        self.script, self.profile, self.noise = script, profile, noise
        self.rng = random.Random(seed)
        self.gen = None
        self.wake = 0
        self.done = None                    # cycle at which the last stop condition is complete
        self.spikes = 0

    def __call__(self, rig):
        if self.gen is None:
            rig.set_ext(SIO, 1)
            self.gen = self._run(rig)
        if self.done is None and rig.cycle >= self.wake:
            try:
                self.wake = next(self.gen)
            except StopIteration:
                self.done = rig.cycle

    def cyc(self, us, up=False):
        c = us * self.us
        return int(-(-c // 1)) if up else int(c)

    def pick(self, lo, hi):
        if self.profile == "min":
            return self.cyc(lo, True)
        if self.profile == "quick":                 # the RTL case: short bit frames, all else as "rand"
            hi = {HS.bit[1]: 11, HS.low0[1]: 9}.get(hi, hi)
        if self.profile == "max":
            return self.cyc(hi)
        k = self.rng.randrange(4)
        return self.cyc(lo, True) if k == 0 else self.cyc(hi) if k == 1 else self.cyc(self.rng.uniform(lo, hi), True)

    # a wait: yields the cycle to be called at next
    def _at(self, rig, c):
        while rig.cycle < c:
            yield c

    def _high_for(self, rig, us):
        """Until the line has gone high and `us` have passed."""
        while not rig.level(SIO):
            yield rig.cycle + 1
        yield from self._at(rig, rig.cycle + self.cyc(us, True))

    def _low(self, rig, cycles):
        """Pull low now; let go after `cycles`."""
        self.t0 = rig.cycle
        rig.set_ext(SIO, 0)
        yield from self._at(rig, self.t0 + cycles)
        rig.set_ext(SIO, 1)

    def _spike(self, rig, c, v):
        n = self.cyc(self.rng.uniform(0.1, T_NOISE))
        yield from self._at(rig, c)
        rig.set_ext(SIO, v)
        yield from self._at(rig, c + n)
        rig.set_ext(SIO, 1 - v)
        self.spikes += 1

    def bit_to(self, rig, v, lim):
        """An input bit frame: a 0, 1, ACK or NACK of the master's."""
        yield from self._at(rig, self.next)
        low = self.pick(*(lim.low1 if v else lim.low0))
        lo = max(lim.bit[0] * self.us, low + lim.rcv * self.us) / self.us
        bit = max(self.pick(lo, lim.bit[1]), self.cyc(lo, True))
        self.t0 = t0 = rig.cycle
        self.next = t0 + bit
        rig.set_ext(SIO, 0)
        g = self.cyc(2.6)
        kind = self.rng.randrange(3) if self.noise and lim is SS else 0
        if kind == 1 and not v:
            yield from self._spike(rig, self.rng.randrange(t0 + g, t0 + low - g), 1)
        yield from self._at(rig, t0 + low)
        rig.set_ext(SIO, 1)
        if kind == 2 or kind == 1 and v:
            yield from self._spike(rig, self.rng.randrange(t0 + low + g, t0 + bit - g), 0)

    def bit_from(self, rig, lim, other=None):
        """An output bit frame; returns (by StopIteration) the bit read.
        `other` is the bit the second slave sends, None if it does not."""
        yield from self._at(rig, self.next)
        k = lim.hld0[0] / 2                         # 1 (High Speed) or 4: Standard Speed's times are 4x
        rd = self.pick(k * 1.0, k * 1.8)
        mrs = self.pick(max(rd / self.us + 0.05, k * 1.0), k * 1.95)
        t0 = rig.cycle
        self.next = t0 + self.pick(*lim.bit)
        hold = self.pick(lim.hld0[0] * 1.02, lim.hld0[1] * 0.98) if other == 0 else 0
        rig.set_ext(SIO, 0)
        yield from self._at(rig, t0 + (max(rd, hold) if hold else rd))
        if not hold:
            rig.set_ext(SIO, 1)
            yield from self._at(rig, t0 + mrs)
            return rig.level(SIO)
        rig.set_ext(SIO, 1)
        return 0

    def _byte_to(self, rig, v, lim):
        for i in range(7, -1, -1):
            yield from self.bit_to(rig, v >> i & 1, lim)

    def _run(self, rig):
        speed = "HS"
        yield from self._at(rig, self.cyc(IDLE_FIRST))
        self.next = rig.cycle
        broken = False                              # the item before was broken off for a reset
        for i, it in enumerate(self.script):
            lim = LIM[speed]
            last = i == len(self.script) - 1
            if isinstance(it, Reset):
                if broken:
                    yield from self._at(rig, self.next)
                yield from self._low(rig, self.pick(lim.reset, lim.reset * 2))
                speed = "HS"
                yield from self._high_for(rig, self.pick(T_RRT, 60) / self.us)
                rd = self.pick(T_DRR[0], 1.8)
                yield from self._low(rig, rd)
                yield from self._at(rig, self.t0 + self.pick(2, 6))
                yield from self._high_for(rig, self._gap(HS, last=last))
                self.next, broken = rig.cycle, False
                continue
            write = isinstance(it, Write)
            other = 0 if it.other else None
            commit = False
            if write and it.dev < 0:
                for b in it.part:
                    yield from self.bit_to(rig, b, lim)
                yield from self._high_for(rig, self._gap(lim, last=last))
                self.next = rig.cycle
                continue
            yield from self._byte_to(rig, it.dev, lim)
            nack = yield from self.bit_from(rig, lim, other)
            if not nack and it.dev >> 4 in (OP_STD, OP_HIGH):
                if not it.dev & 1:
                    speed = "SS" if it.dev >> 4 == OP_STD else "HS"
                    lim = SS                        # the longer stop and start of the two speeds
            elif not nack and write:
                for v in it.data:
                    yield from self._byte_to(rig, v, lim)
                    nack = yield from self.bit_from(rig, lim, other)
                    if nack:
                        break
                if not nack:
                    commit = len(it.data) > 1 and not it.part and not it.reset
                    for b in it.part:
                        yield from self.bit_to(rig, b, lim)
                    if it.reset:
                        broken = True
                        continue
            elif not nack:
                for k in range(it.n):
                    for b in range(7, -1, -1):
                        yield from self.bit_from(rig, lim, it.other[k] >> b & 1 if it.other else None)
                    yield from self.bit_to(rig, 1 if k == it.n - 1 else 0, lim)
            yield from self._high_for(rig, self._gap(lim, write and it.restart, commit, last))
            self.next = rig.cycle

    def _gap(self, lim, restart=False, commit=False, last=False):
        """High time in us: a repeated Start, or Stop and Start, or Stop, the
        write cycle and Start; after the last item the Stop alone."""
        t = lim.htss
        if self.profile == "rand" and self.rng.randrange(2):
            t += self.rng.uniform(0, lim.htss)
        if restart or last:
            return t
        return t + lim.htss + (T_WR if commit else 0)


class Watch:
    """The chip's own drive of SI/O: intervals (start, end), and any cycle in
    which it puts a 1 on the line. Rig interface only."""

    def __init__(self):
        self.on, self.pulls, self.high = None, [], []

    def __call__(self, rig):
        d = rig.driven(SIO)
        if d and rig.level(SIO) and len(self.high) < 5:
            self.high.append(rig.cycle)
        if d and self.on is None:
            self.on = rig.cycle
        elif not d and self.on is not None:
            self.pulls.append((self.on, rig.cycle))
            self.on = None


# ---------------------------------------------------------------- the decoder

class WireError(Exception):
    pass


Frame = collections.namedtuple("Frame", "fall rise kind speed")     # kind: reset disc in0 in1 out0 out1


def despike(edges, clk_hz):
    """The edge list without pulses of at most tNOISE (and a cycle)."""
    w = T_NOISE * clk_hz / 1e6 + 1
    out = []
    for i, (c, v) in enumerate(edges):
        if out and out[-1][1] == v:
            continue                                # the end of a pulse taken out
        if out and i + 1 < len(edges) and edges[i + 1][0] - c <= w:
            continue                                # a pulse too short
        out.append((c, v))
    return out


def decode(edges, clk_hz, t_end, noise=False):
    """The wire, read as the datasheet defines it: (events, frames). Raises
    WireError at the first thing outside its limits.

    events: ("reset", discovery response seen) and ("txn", speed,
    ((byte, acknowledge bit), ...), bits of an unfinished byte, end), end
    being "stop", "reset" or "open" (the recording ends first)."""
    if noise:
        edges = despike(edges, clk_hz)
    u = clk_hz / 1e6

    def bad(c, text):
        raise WireError("at %.2f us: %s" % (c / u, text))

    if not edges or edges[0][1] != 1:
        bad(0, "SI/O is low before the master's first edge")
    lows = [(c, edges[i + 1][0]) for i, (c, v) in enumerate(edges) if v == 0 and i + 1 < len(edges)]
    if edges[-1][1] == 0:
        bad(edges[-1][0], "SI/O is still low at the end of the recording")
    events, frames = [], []
    speed, state = "HS", "power"            # power, disc, idle, txn
    t = None                                # the open transaction
    prev = None                             # the low before: (fall, rise)

    def close(end):
        nonlocal t
        if t:
            events.append(("txn", t["speed"], tuple(t["by"]), tuple(t["bits"]), end))
        t = None

    for f, r in lows:
        lim = LIM[speed]
        n = (r - f) / u
        high = (f - prev[1]) / u if prev else None
        bit = (f - prev[0]) / u if prev else None
        if n >= lim.reset:
            close("stop" if prev and high >= lim.htss else "reset")
            frames.append(Frame(f, r, "reset", speed))
            speed, state, prev = "HS", "disc", (f, r)
            continue
        if state == "power":
            bad(f, "a low of %.2f us before the first reset" % n)
        if state == "disc":
            if high < T_RRT:
                bad(f, "low %.2f us after the reset (tRRT)" % high)
            if n <= T_DRR[1]:
                events.append(("reset", False))
            elif T_DACK[0] <= n <= T_DACK[1]:
                events.append(("reset", True))
            else:
                bad(f, "discovery response of %.2f us, tDACK is %d to %d us" % ((n,) + T_DACK))
            frames.append(Frame(f, r, "disc", "HS"))
            state, prev = "idle", (f, r)
            continue
        if high >= lim.htss:
            close("stop")
            t = {"speed": speed, "by": [], "bits": [], "dir": "in", "over": False}
            state = "txn"
        elif state == "idle":
            bad(f, "low %.2f us after the last one: neither a bit frame nor a start condition" % high)
        else:
            if t["over"]:
                bad(f, "a bit frame after the end of the transaction (no start condition)")
            if not lim.bit[0] <= bit <= lim.bit[1]:
                bad(f, "a bit frame of %.2f us, tBIT is %d to %d us (%s)" % ((bit,) + lim.bit + (speed,)))
            if high < lim.rcv:
                bad(f, "high for %.2f us before a bit frame, tRCV is %d us" % (high, lim.rcv))
        prev = (f, r)
        ackbit = len(t["bits"]) == 8
        out = (t["dir"] == "out") != ackbit         # the acknowledge goes the other way
        if out:                                     # from the device
            if n < lim.hld0[0]:
                v = 1
            elif n <= lim.hld0[1]:
                v = 0
            else:
                bad(f, "the device holds the line for %.2f us, tHLD0 is %d to %d us (%s)" % (
                    (n,) + lim.hld0 + (speed,)))
            if v and n < lim.low1[0]:
                bad(f, "low for %.2f us in an output bit frame (%s)" % (n, speed))
        elif lim.low1[0] <= n <= lim.low1[1]:
            v = 1
        elif lim.low0[0] <= n <= lim.low0[1]:
            v = 0
        else:
            bad(f, "low for %.2f us in an input bit frame: neither tLOW1 nor tLOW0 (%s)" % (n, speed))
        frames.append(Frame(f, r, ("out" if out else "in") + str(v), speed))
        if not ackbit:
            t["bits"].append(v)
            continue
        byte = int("".join(map(str, t["bits"])), 2)
        t["bits"] = []
        t["by"].append((byte, v))
        first = len(t["by"]) == 1
        if v:
            t["over"] = True                        # a NACK, either way, ends it
        if first and not v:
            op, rw = byte >> 4, byte & 1
            if op in (OP_STD, OP_HIGH):
                t["over"] = True
                if not rw:
                    speed = "SS" if op == OP_STD else "HS"
            elif rw:
                t["dir"] = "out"
    if state == "power":
        bad(0, "no reset on the line")
    if t and prev and (t_end - prev[1]) / u >= LIM[speed].htss:
        close("stop")
    close("open")
    return events, frames


def show(e):
    if e is None:
        return "nothing"
    if e[0] == "reset":
        return "reset, " + ("discovery response" if e[1] else "NO discovery response")
    return "%s %s%s, %s" % (e[1], " ".join("%02X%s" % (b, "-" if a else "+") for b, a in e[2]),
                            " bits " + "".join(map(str, e[3])) if e[3] else "", e[4])


def differs(got, want):
    """None, or the first difference in words (+ ACK, - NACK)."""
    for i in range(max(len(got), len(want))):
        g, w = got[i] if i < len(got) else None, want[i] if i < len(want) else None
        if g != w:
            return "item %d on the wire: %s; a right device gives: %s" % (i + 1, show(g), show(w))
    return None


def records(out):
    names = {0x5A: "Z", 0x44: "D", 0x41: "A", 0x57: "W", 0x53: "S"}
    return " ".join("%s:%02X" % (names.get(a, "?%02X" % a), b) for a, b in zip(out[::2], out[1::2]))


def pulls_ok(pulls, frames, clk_hz):
    """The chip's own drive against the frames: one pull in every bit it
    sends as 0, begun while the master still holds the line (tRD min)."""
    u = clk_hz / 1e6
    i = 0
    for a, b in pulls:
        while i < len(frames) and frames[i].rise < a:
            i += 1
        if i == len(frames) or a < frames[i].fall - 1:
            return "the chip pulls SI/O low at %.2f us, outside every bit frame" % (a / u)
        fr = frames[i]
        if fr.kind not in ("out0", "disc"):
            return "the chip pulls SI/O low at %.2f us in a frame that is not its 0" % (a / u)
        lim = 1 if fr.kind == "disc" or fr.speed == "HS" else 4
        if a - fr.fall > lim * u:
            return "the chip's pull begins %.2f us after the falling edge at %.2f us, tRD min is %d us" % (
                (a - fr.fall) / u, fr.fall / u, lim)
    return None


# ---------------------------------------------------------------- the cases

Case = collections.namedtuple("Case", "cfg feed script seed profile noise", defaults=(False,))


def _rb(rng, n):
    return tuple(rng.randrange(256) for _ in range(n))


def _page(rng, zones, ro):
    """A memory address and room to the end of its page, in a zone that is
    (ro) or is not read-only; bit 7 is a don't care."""
    z = rng.choice([z for z in range(4) if (zones >> z & 1) == ro])
    return rng.randrange(2) << 7 | z << 5 | rng.randrange(4) << 3


def general(seed, speed, profile, noise=False, long_=17, light=False, only=None):
    """Reads and writes of every kind, a second slave's traffic, the speed
    commands; the content is random. `only` picks some of the groups below."""
    rng = random.Random(seed)
    a, zones = rng.randrange(8), rng.choice((0b0001, 0b0110, 0b1010, 0b1000, 0b0101))
    cfg = config(a, 0, zones)
    b = (a + rng.randrange(1, 8)) % 8               # the second slave
    ee_w, ee_r, sec_w, sec_r = dev(10, a, 0), dev(10, a, 1), dev(11, a, 0), dev(11, a, 1)
    feed = []

    def rd(n, d=ee_r):
        feed.extend(_rb(rng, n))
        return Read(d, n)

    def serial():
        feed.extend((0xA0,) + _rb(rng, 7))          # table 7-1: the product identifier first
        return Read(sec_r, 8)

    def page(n):
        base = _page(rng, zones, 0)
        return Write(ee_w, (base | rng.randrange(9 - n),) + _rb(rng, n))

    groups = [
        lambda: [Write(ee_w, _rb(rng, 1), restart=True), rd(1)],                    # random read
        lambda: [Write(ee_w, _rb(rng, 1), restart=True), rd(rng.randrange(2, 7))],  # sequential read
        lambda: [rd(rng.randrange(1, 4))],                                          # current address read
        lambda: [page(8)],                                                          # page write
        lambda: [Write(sec_w, (rng.randrange(8) << 5,), restart=True), serial()],   # serial number read
        lambda: [Write(dev(10, b, 0), _rb(rng, 2) + (ee_w,) + _rb(rng, 1), other=True)],
        lambda: [Read(dev(10, b, 1), 4, other=(ee_r, 0x00) + _rb(rng, 2))],
        lambda: [Read(dev(12, a, 1), 5)],                                           # the ID rolls over
    ]
    if not light:
        groups += [
            lambda: [page(1)],                                                      # byte write
            lambda: [Write(sec_w, (rng.randrange(8) << 5 | 0x10 | rng.randrange(8),) + _rb(rng, 3))],
            lambda: [Write(ee_w, (0x80 | rng.randrange(128),), restart=True), rd(long_)],
        ]
    if only:
        groups = [groups[i] for i in only]
    rng.shuffle(groups)
    s = [Reset(), Read(dev(12, a, 1), 3), Read(dev(13, a, 1), 0), Read(dev(14, a, 1), 0)]
    if speed == "SS":
        s += [Write(dev(13, a, 0), ()), Read(dev(14, a, 1), 0), Read(dev(13, a, 1), 0)]
    s += [Write(dev(13 if speed == "SS" else 14, a, 0), ())]        # the speed it has already
    for g in groups:
        s += g()
    if speed == "SS":
        s += [Write(dev(14, a, 0), ()), Read(dev(14, a, 1), 0), rd(2)]
    return Case(cfg, tuple(feed), tuple(s), seed, profile, noise)


def errors(seed, speed, profile="rand"):
    """Everything a right device answers with a NACK or not at all."""
    rng = random.Random(seed)
    a, zones = rng.randrange(8), rng.choice((0b0011, 0b0100, 0b1001))
    cfg = config(a, 1, zones)                       # the Security Register is locked
    ee_w, ee_r, sec_w = dev(10, a, 0), dev(10, a, 1), dev(11, a, 0)
    feed = []

    def rd(n):
        feed.extend(_rb(rng, n))
        return Read(ee_r, n)

    def bits(k):
        return tuple(rng.randrange(2) for _ in range(k))

    def ok():
        return [Write(ee_w, _rb(rng, 1), restart=True), rd(1)]

    s = [Reset()]
    if speed == "SS":
        s += [Write(dev(13, a, 0), ())]
    bad = [Write(dev(o, a, 0), _rb(rng, 1)) if rng.randrange(2) else Read(dev(o, a, 1), 1) for o in BAD_OPS]
    wrong = [Write(dev(10, x, 0), _rb(rng, 1)) if i % 2 else Read(dev(10, x, 1), 1)
             for i, x in enumerate((a ^ 1, a ^ 2, a ^ 4))]
    if speed == "SS":                               # each takes three times as long there
        bad, wrong = bad[2:5], wrong[1:]
    s += bad[:4] + wrong[:2] + ok() + bad[4:] + wrong[2:]
    s += [Write(dev(12, a, 0), _rb(rng, 1)), Read(dev(12, a, 1), 1)]                # ID is read-only
    s += [Read(dev(13, a, 1), 0), Read(dev(14, a, 1), 0)]                           # one of them is a NACK
    ro = _page(rng, zones, 1)
    s += [Write(ee_w, (ro | 1,) + _rb(rng, 2)), rd(1)]                              # a ROM zone
    s += [Write(ee_w, (ro,), restart=True), rd(2)]                                  # reading it is fine
    s += [Write(sec_w, (0x10 | rng.randrange(16),) + _rb(rng, 1))]                  # locked
    rw = _page(rng, zones, 0)
    s += [Write(-1, (), part=bits(rng.randrange(1, 8)))]                            # stops off a byte boundary
    s += [Write(ee_w, (), part=bits(rng.randrange(1, 8)))]
    s += [Write(ee_w, (rw,), part=bits(1))]
    s += [Write(ee_w, (rw | 2,) + _rb(rng, 2), part=bits(7))]
    s += [Write(ee_w, (rw | 3,))]                                                   # no data: nothing is written
    s += [Write(ee_w, (rw,) + _rb(rng, 1))]                                         # a good write among them
    s += [Write(ee_w, (rw,) + _rb(rng, 1), part=bits(3), reset=True), Reset()]
    s += [Read(dev(14, a, 1), 0), Read(dev(13, a, 1), 0)] + ok()                    # High Speed after a reset
    return Case(cfg, tuple(feed), tuple(s), seed, profile, False)


CASES = {
    "hs": lambda: general(101, "HS", "rand"),
    "hs_fast": lambda: general(102, "HS", "min", long_=33),
    "hs_slow": lambda: general(103, "HS", "max", light=True),
    "ss": lambda: general(104, "SS", "rand", light=True),
    "ss_fast": lambda: general(105, "SS", "min", only=(1, 2, 3, 4, 6)),
    "ss_slow": lambda: general(106, "SS", "max", only=(0, 1, 2, 3, 5)),
    "noise": lambda: general(107, "SS", "rand", noise=True, only=(1, 3, 4, 5)),
    "err_hs": lambda: errors(108, "HS"),
    "err_ss": lambda: errors(109, "SS"),
}

Run = collections.namedtuple("Run", "edges t_end out watch case clk_hz spikes")


def run_on(rig, case):
    """Drive one case on a Rig (or the self-check's bench) to its end."""
    master = rig.add(Master(rig.clk_hz, case.script, case.seed, case.profile, case.noise))
    watch = rig.add(Watch())
    limit = int(0.6 * rig.clk_hz)
    assert rig.run(until=lambda r: master.done is not None, limit=limit), "the judge's master did not finish"
    rig.run(cycles=int(TAIL * rig.clk_hz / 1e6))
    return Run(rig.edges(SIO), rig.cycle, rig.out, watch, case, rig.clk_hz, master.spikes)


def run_fw(clk_hz, case, path=None):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=512)
    rig.send((case.cfg,) + case.feed)
    return run_on(rig, case)


def problem(run, edges=None, out=True, watch=True):
    """None if the recording (or an edited copy of it) is a right device's,
    otherwise what is wrong."""
    want, recs, left = expected(run.case.script, run.case.cfg, run.case.feed)
    assert not left, "the judge's own script leaves read data over"
    try:
        got, frames = decode(edges or run.edges, run.clk_hz, run.t_end, run.case.noise)
    except WireError as e:
        return str(e)
    d = differs(got, want)
    if d:
        return d
    if watch:
        if run.watch.high:
            return "the chip drives SI/O high at %.2f us" % (run.watch.high[0] * 1e6 / run.clk_hz)
        d = pulls_ok(run.watch.pulls, frames, run.clk_hz)
        if d:
            return d
    if out:
        if list(run.out[0]) != recs:
            return "outbox records %s; expected %s" % (records(run.out[0]), records(recs))
        if run.out[1]:
            return "thread 1's outbox holds %s" % bytes(run.out[1]).hex()
    return None


# ---------------------------------------------------------------- broken copies

def broken_copies(run):
    """(name, edges): each wrong for any device inside the limits. Every edit
    is placed from a falling edge of the recording and a limit of the
    datasheet, or ends at the recording's own rising edge."""
    u = run.clk_hz / 1e6
    e = run.edges
    _, frames = decode(e, run.clk_hz, run.t_end)
    c = lambda us: int(round(us * u))  # noqa: E731

    def first(kind, speed, k=0):
        fs = [f for f in frames if f.kind == kind and f.speed == speed]
        return fs[min(k, len(fs) - 1)] if fs else None

    d = first("disc", "HS")
    yield "no discovery response", pj.invert(e, d.fall + c(1.5), d.rise)
    yield "discovery response under tDACK", pj.invert(e, d.fall + c(7.5), d.rise)
    yield "discovery response over tDACK", pj.invert(e, d.rise, d.fall + c(24.5))
    for sp, k in (("HS", 1), ("SS", 4)):
        f = first("out0", sp, 5)
        if f is None:
            continue
        # tRD is at most 2k us, tHLD0 2k to 6k us, tBIT at least 8k us (SS: 40 us)
        yield sp + " a sent 0 read as 1", pj.invert(e, f.fall + c(1.5 * k), f.rise)
        yield sp + " a 0 held past tHLD0", pj.invert(e, f.rise, f.fall + c(6.5 * k))
        yield sp + " a late pull", pj.invert(e, f.fall + c(1.0 * k), f.fall + c(1.4 * k))
        f = first("out1", sp, 3)
        yield sp + " a sent 1 read as 0", pj.invert(e, f.rise, f.fall + c(4 * k))
        f = first("in0", sp, 9)
        yield sp + " a received 0 read as 1", pj.invert(e, f.fall + c(1.5 * k), f.rise)
        f = first("in1", sp, 9)
        yield sp + " a received 1 read as 0", pj.invert(e, f.rise, f.fall + c(6.5 * k))


def all_caught(run):
    n = 0
    for name, e in broken_copies(run):
        assert e != run.edges, name
        assert problem(run, e, out=False, watch=False), "not caught: " + name
        n += 1
    return n


# ---------------------------------------------------------------- the firmware's tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_at21cs_fits(clk_hz):
    path = pj.fw_path(FW)
    _, _, words = pj.assemble(path, clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    faults = [x for x in (report + "\n" + p.stdout + p.stderr).splitlines()
              if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", x)]
    assert not faults, "\n".join(faults)


@pytest.mark.parametrize("name", ["hs", "hs_fast", "hs_slow", "ss", "ss_fast", "ss_slow"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_at21cs_decodes(clk_hz, name):
    p = problem(run_fw(clk_hz, CASES[name]()), watch=False)
    assert not p, p


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_at21cs_noise(clk_hz):
    """Standard Speed with spikes of at most tNOISE in the input bit frames."""
    p = problem(run_fw(clk_hz, CASES["noise"]()), watch=False)
    assert not p, p


@pytest.mark.parametrize("name", ["err_hs", "err_ss"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_at21cs_errors(clk_hz, name):
    p = problem(run_fw(clk_hz, CASES[name]()), watch=False)
    assert not p, p


def timing(run):
    """tDACK and tHLD0 on every frame of the recording, the start of the
    chip's pull, and that it never drives the line at any other time."""
    p = problem(run)
    assert not p, p
    u = run.clk_hz / 1e6
    _, frames = decode(run.edges, run.clk_hz, run.t_end)
    seen = collections.Counter()
    mine = {a for a, b in run.watch.pulls}
    for f in frames:
        own = any(c in mine for c in range(f.fall, min(f.rise, f.fall + int(4 * u) + 1) + 1))
        if not own:
            continue
        lo, hi = T_DACK if f.kind == "disc" else LIM[f.speed].hld0
        n = (f.rise - f.fall) / u
        assert f.kind in ("disc", "out0") and lo <= n <= hi, "%s low for %.2f us at %.2f us, %d to %d us allowed" % (
            f.kind, n, f.fall / u, lo, hi)
        seen[f.kind, f.speed] += 1
    return seen


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_at21cs_timing(clk_hz):
    seen = timing(run_fw(clk_hz, timing_case()))
    assert seen["disc", "HS"] == 2 and seen["out0", "HS"] >= 20 and seen["out0", "SS"] >= 20, seen


def timing_case():
    """Both speeds and a second reset; the master lets go as early as tRD
    allows, so a late pull shows."""
    a = 5
    feed = (0x00, 0xA5, 0xFF, 0x3C, 0x00, 0x81)
    r = [Write(dev(10, a, 0), (0x12,), restart=True), Read(dev(10, a, 1), 3)]
    return Case(config(a, 0, 0), feed,
                tuple([Reset(), Read(dev(12, a, 1), 3)] + r + [Write(dev(13, a, 0), ())] + r
                      + [Reset(), Read(dev(14, a, 1), 0)]), 7, "min")


def test_at21cs_broken():
    run = run_fw(pj.CLOCKS[0], timing_case())
    p = problem(run)
    assert not p, p
    assert all_caught(run) == 15


# ---------------------------------------------------------------- the self-checks' bench

class Bench:
    """SI/O with a device written in Python in place of the chip: the Rig
    interface the models and the checks use."""

    edges = pj.Rig.edges
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, clk_hz, device):
        self.clk_hz, self.dev, self.cycle = clk_hz, device, 0
        self.ext, self.models, self.out = 1, [], {0: [], 1: []}
        self.trace = [(0, 1 << SIO)]
        device.start(self)

    def add(self, m):
        self.models.append(m)
        return m

    def level(self, pin):
        d = self.dev.drive
        return self.ext if d is None else d

    def driven(self, pin):
        return self.dev.drive is not None

    def set_ext(self, pin, v):
        self.ext = 1 if v else 0

    def step(self):
        for m in self.models:
            m(self)
        self.dev.step(self.level(SIO))
        self.cycle += 1
        v = self.level(SIO) << SIO
        if v != self.trace[-1][1]:
            self.trace.append((self.cycle, v))

    run = pj.Rig.run
    # Rig.run reads self.m.cycle
    m = property(lambda self: self)


class Device:
    """An AT21CS01 as a state machine over the line, `x` from 0 to 1 putting
    each of its own times (tHLD0, tDACK, the sample point, the thresholds of a
    start and of a reset) between the ends the datasheet allows. `fault` names
    a mutation (the wrong devices)."""

    def __init__(self, cfg, feed, x=0.5, fault=""):
        self.addr, self.locked, self.zones = cfg & 7, cfg >> 3 & 1, cfg >> 4
        self.feed, self.x, self.fault = list(feed), x, fault
        self.drive = 1 if fault == "high" else None

    def start(self, bench):
        self.out = bench.out[0]
        self.u = bench.clk_hz / 1e6
        self.now, self.line, self.raw, self.raw_at = 0, 1, 1, 0
        self.t0 = self.rose = 0
        self.mode, self.speed = "off", "HS"
        self.at = {}                                # cycle: what to do then
        self.commit = 0

    def span(self, lo, hi):
        """A time of the device's own between two limits, in cycles."""
        a, b = int(-(-lo * self.u // 1)), int(hi * self.u)
        return a + int(self.x * (b - a))

    def step(self, level):
        self.now += 1
        if level != self.raw:
            self.raw, self.raw_at = level, self.now
        if self.raw != self.line:
            # Standard Speed filters pulses of tNOISE: a level counts once it has held longer
            if self.speed == "HS" or self.fault == "nofilter" or self.now - self.raw_at > 0.55 * self.u:
                self.line = self.raw
                self.edge()
        f = self.at.pop(self.now, None)
        if f:
            f()

    def later(self, c, f):
        self.at[max(c, self.now + 1)] = f

    def edge(self):
        lim = LIM[self.speed]
        self.at = {c: f for c, f in self.at.items() if f in (self.release, self.sample)}
        if self.line:
            if self.mode == "reset":
                self.mode = "disc" if self.fault != "nodisc" else "idle"
                if self.mode == "idle":
                    self.out += [0x5A, 0]
            self.later(self.raw_at + self.span(lim.bit[1], lim.htss - 1), self.gap)
            return
        self.t0 = self.raw_at
        self.later(self.t0 + self.span(lim.low0[1] + 1, lim.reset - 1), self.reset)
        k = lim.hld0[0] / 2
        if self.mode == "disc":
            self.pull(*{"dackshort": (7, 7.5), "dacklong": (25, 26)}.get(self.fault, T_DACK))
        elif self.mode == "skip":
            self.mode = "in"
        elif self.mode in ("in", "ackin"):
            self.later(self.t0 + self.span(lim.low1[1] + 0.7, lim.low0[0] - 0.2), self.sample)
        elif self.mode in ("out", "ackout"):
            if self.mode == "ackout" or not self.byte >> (7 - self.n) & 1:
                self.pull(*{"short": (0.8 * lim.hld0[0], 0.95 * lim.hld0[0]),
                            "long": (1.02 * lim.hld0[1], 1.1 * lim.hld0[1])}.get(self.fault, lim.hld0),
                          late=1.2 * k if self.fault == "late" else 0)
            else:
                self.sent()

    def pull(self, lo, hi, late=0):
        end = self.t0 + self.span(lo, hi)

        def on():
            self.drive = 0
            self.later(end, self.release)
        if late:
            self.later(self.t0 + int(late * self.u), on)
        else:
            on()

    def release(self):
        self.drive = None
        if self.fault == "pushpull":
            self.drive = 1
            self.later(self.now + 20, self.release2)
        if self.mode == "disc":
            self.out += [0x5A, 0]
            self.mode = "idle"
        else:
            self.sent()

    def release2(self):
        self.drive = None

    def reset(self):
        self.mode, self.commit = "reset", 0
        if self.fault != "speedkept":
            self.speed = "HS"

    def gap(self):
        """The line has been high too long for a bit frame: stop and start."""
        if self.mode in ("off", "disc"):
            return
        if self.commit and (self.mode == "in" and self.n == 0 or self.fault == "abort"):
            self.out += [0x53, self.commit]
        self.commit = 0
        self.mode, self.n, self.byte, self.stage = "in", 0, 0, "dev"

    def sample(self):
        v = self.line
        if self.mode == "ackin":
            if v:
                self.mode = "standby"
            else:
                self.fetch()
            return
        if self.mode != "in" or self.n > 7:         # only after a spike, in a wrong device
            return
        self.byte |= v << (self.n if self.fault == "lsb" else 7 - self.n)
        self.n += 1
        if self.n < 8:
            return
        self.mode = "ackout" if self.accepts(self.byte) else "standby"
        if self.mode == "standby":
            self.commit = 0
            if self.fault in ("nostandby", "bytewise"):
                self.mode = "in" if self.fault == "nostandby" else "skip"
                self.n, self.byte, self.stage = 0, 0, "dev"

    def accepts(self, v):
        if self.stage == "mem":
            self.ro = self.zones >> (v >> 5 & 3) & 1 if self.op == OP_EE else self.locked
            if self.fault == ("rom" if self.op == OP_EE else "lock"):
                self.ro = 0
            return True
        if self.stage == "data":
            return not self.ro
        op, rw = v >> 4, v & 1
        if (v >> 1 & 7) != self.addr and self.fault != "addr" or op not in OPCODES and self.fault != "anyop":
            return False
        if op == OP_ID:
            return rw or self.fault == "idwrite"
        if op in (OP_STD, OP_HIGH) and rw and self.fault != "mode":
            return self.speed == ("SS" if op == OP_STD else "HS")
        return True

    def sent(self):
        """The end of an output bit: what comes next."""
        if self.mode == "out":
            self.n += 1
            if self.n == 8:
                self.mode = "ackin"
            return
        v, self.mode, self.n, self.byte = self.byte, "in", 0, 0
        if self.stage == "dev":
            self.op = v >> 4
            self.out += [0x44, v]
            if self.op in (OP_STD, OP_HIGH):
                self.mode = "standby"
                if not v & 1:
                    self.speed = "SS" if self.op == OP_STD else "HS"
            elif v & 1:
                self.i = 0
                self.fetch()
            else:
                self.stage = "mem"
        elif self.stage == "mem":
            self.out += [0x41, v]
            self.stage = "data"
        else:
            self.commit += 1
            self.out += [0x57, v]

    def fetch(self):
        if self.op == OP_ID:
            self.byte = (MFG_ID * 3)[self.i] if self.fault != "noroll" else (MFG_ID + (0xFF,) * 6)[self.i]
        else:
            self.byte = self.feed.pop(0) if self.feed else 0xFF
        self.i += 1
        self.mode, self.n = "out", 0


def bench_run(clk_hz, case, x=0.5, fault=""):
    return run_on(Bench(clk_hz, Device(case.cfg, case.feed, x, fault)), case)


# ---------------------------------------------------------------- self-checks

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_at21cs_selfcheck_vectors(clk_hz):
    """The datasheet's own worked content, by the encoder (the master's bit
    frames and the reference device) and by the decoder: the Manufacturer ID
    00D200h (7.5), the opcodes in the device address byte (table 5-1), the
    sequences of figures 6-1, 7-2 and 7-6, and one frame drawn by hand."""
    case = Case(config(0, 0, 0), (0x5A,),
                (Reset(), Read(0xC1, 3), Write(0xD1, ()), Write(0xE1, ()),
                 Write(0xA0, (0x2C,), restart=True), Read(0xA1, 1), Write(0xA0, (0x2C, 0x96))), 3, "rand")
    run = bench_run(clk_hz, case)
    assert not problem(run), problem(run)
    ev, _ = decode(run.edges, clk_hz, run.t_end)
    assert ev[1] == ("txn", "HS", ((0xC1, 0), (0x00, 0), (0xD2, 0), (0x00, 1)), (), "stop")
    assert ev[2][2] == ((0xD1, 1),) and ev[3][2] == ((0xE1, 0),)
    assert ev[4][2] == ((0xA0, 0), (0x2C, 0)) and ev[5][2] == ((0xA1, 0), (0x5A, 1))
    assert ev[6] == ("txn", "HS", ((0xA0, 0), (0x2C, 0), (0x96, 0)), (), "stop")
    assert run.out[0] == [0x5A, 0, 0x44, 0xC1, 0x44, 0xE1, 0x44, 0xA0, 0x41, 0x2C, 0x44, 0xA1,
                          0x44, 0xA0, 0x41, 0x2C, 0x57, 0x96, 0x53, 1]
    # by hand, in us: a reset, a discovery response, then E1h (1110 0001) and its ACK
    u = clk_hz // 1000000
    lows = [(200, 260), (270, 280)] + [(440 + 10 * i, 440 + 10 * i + n) for i, n in
                                       enumerate((2, 1, 2, 8, 6, 16 - 8, 7, 1, 4))]
    edges = [(0, 1)] + [(c * u, v) for a, b in lows for c, v in ((a, 0), (b, 1))]
    ev, frames = decode(edges, clk_hz, 800 * u)
    assert ev == [("reset", True), ("txn", "HS", ((0xE1, 0),), (), "stop")]
    assert [f.kind for f in frames[2:]] == ["in1"] * 3 + ["in0"] * 4 + ["in1", "out0"]


@pytest.mark.parametrize("name", list(CASES))
def test_at21cs_selfcheck_cases(name):
    """A right device passes every case the firmware must, its own times at
    the ends and in the middle of what the datasheet allows."""
    for x in (0.0, 1.0) if name.startswith(("ss", "noise")) else (0.0, 0.5, 1.0):
        run = bench_run(pj.CLOCKS[0], CASES[name](), x)
        assert not problem(run), "x = %.1f: %s" % (x, problem(run))
        assert run.spikes > 50 if run.case.noise else run.spikes == 0


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("x", [0.0, 0.25, 0.5, 0.75, 1.0])
def test_at21cs_selfcheck_model(clk_hz, x):
    """The timing and broken-copy checks on right devices at both ends and
    between them: the recording passes, every copy is caught."""
    run = bench_run(clk_hz, timing_case(), x)
    seen = timing(run)
    assert seen["disc", "HS"] == 2 and seen["out0", "HS"] >= 20 and seen["out0", "SS"] >= 20, seen
    assert all_caught(run) == 15


WRONG = {"timing": ("late", "short", "long", "dackshort", "dacklong", "nodisc", "pushpull", "high", "lsb"),
         "hs": ("noroll", "addr", "bytewise"),
         "err_hs": ("anyop", "addr", "idwrite", "mode", "rom", "lock", "abort"),
         "err_ss": ("speedkept",),
         "noise": ("nofilter",)}


@pytest.mark.parametrize("name", list(WRONG))
def test_at21cs_selfcheck_wrong(name):
    """Devices with one thing wrong are refused."""
    case = timing_case() if name == "timing" else CASES[name]()
    for fault in WRONG[name]:
        assert problem(bench_run(pj.CLOCKS[0], case, 0.5, fault)), "not caught: " + fault


def test_at21cs_selfcheck_standby():
    """A device that starts over in the middle of the second slave's
    traffic, without a start condition, is refused."""
    a = 1
    # the bits 1, (ACK) 0, 100010 of the last two bytes are the device's own address byte
    case = Case(config(a, 0, 0), (), (Reset(), Write(dev(10, 2, 0), (0x01, 0x88, 0x33), other=True)), 5, "rand")
    assert not problem(bench_run(pj.CLOCKS[0], case))
    assert problem(bench_run(pj.CLOCKS[0], case, 0.5, "nostandby"))


def test_at21cs_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    run = run_fw(pj.CLOCKS[0], timing_case(), str(null))
    p = problem(run)
    assert p and "NO discovery response" in p, p


# ---------------------------------------------------------------- the RTL case

def rtl_script():
    a = 3
    feed = (0x5C, 0xE1)
    s = (Reset(), Read(dev(12, a, 1), 3), Write(dev(10, a, 0), (0x4D,), restart=True), Read(dev(10, a, 1), 2),
         Write(dev(10, a, 0), (0x32, 0xC6, 0x35)))
    return Case(config(a, 0, 0b0100), feed, s, 11, "quick")


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """One High Speed conversation of about 2.4 ms: the reset, the
    Manufacturer ID, a random read of two bytes and a write of two."""
    case = rtl_script()
    path = pj.fw_path(FW)
    try:
        _, _, words = pj.assemble(path, clk_hz, max_words=512)
    except (OSError, ValueError):
        words = 512
    master = Master(clk_hz, case.script, case.seed, case.profile)

    def check(rig):
        want, recs, _ = expected(case.script, case.cfg, case.feed)
        try:
            got, _ = decode(rig.edges(SIO), clk_hz, rig.cycle)
        except WireError as e:
            raise AssertionError(str(e))
        d = differs(got, want)
        assert not d, d
        assert list(rig.out[0]) == recs, "outbox records %s; expected %s" % (records(rig.out[0]), records(recs))

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=[case.cfg] + list(case.feed), models=[master],
                cycles=int(RTL_US * clk_hz / 1e6), pins=PINS, check=check, drain=True,
                max_words=512 if words > 256 else 256)


RTL_US = 2900


def test_at21cs_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                 max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_at21cs_selfcheck_rtl():
    """The RTL case's script on right devices: it passes, and the run leaves
    the last record at least 3000 cycles and the stop condition."""
    for clk in pj.CLOCKS:
        for x in (0.0, 1.0):
            case, c = rtl_script(), rtl_case(clk)
            b = Bench(clk, Device(case.cfg, case.feed, x))
            for f in c["models"]:
                b.add(f)
            b.run(cycles=c["cycles"])
            done = c["models"][0].done
            assert done, "the script does not end in the run"
            assert c["cycles"] - done > 7000 + 50 * clk / 1e6, done
            assert c["cycles"] < 200000 and len(c["inbox"]) <= 16
            c["check"](b)
