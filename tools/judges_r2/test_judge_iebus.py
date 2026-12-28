"""Hidden judge for R2-6 `iebus`: Keyer as a slave unit on an IEBus, mode 1,
fX = 6.29 MHz (39 us a bit). Facts: facts.md (KR6.n), limits: TASK.md.

The bus is one wired-AND line, uio4: low is logic 0 (driven), high is logic 1
(released). A Python master plays every other unit. No sigrok decoder exists
at the pinned commit, so the judge has its own:

- decode_wire(): frames of bits from the recorded edges alone;
- parse(): the fields of one frame, and which bits the unit under test owns;
- expect(): what a correct unit does with a script of frames (bits on the
  line and bytes in the outbox), from the rules of the sources;
- Unit: a unit at pin level, written apart from expect(), for the self-checks
  (it passes; each of its broken variants fails).
"""

import os
import random
import re
import subprocess
import sys

import pytest

if "KEYER_TOOLS" in os.environ:
    sys.path.insert(0, os.environ["KEYER_TOOLS"])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/iebus.s"
BUS = 4                       # uio4
MAX_WORDS = 512
RTL_CLK_HZ = 20_000_000       # the RTL run: 6 ms of wire in 125,000 cycles

SLOTS = 32                    # data fields a frame, mode 1 (KR6.3)

# Microseconds. What the master does (nominal, lowest, highest)
PERIOD = (39.0, 38.4, 39.6)   # fall to fall (KR6.20, +-1.5% KR6.4)
LOW1 = (20.0, 18.0, 22.0)     # a 1: the synchronization period only (KR6.22)
LOW0 = (33.0, 31.0, 35.0)     # a 0: synchronization and data period (KR6.22)
START = (171.0, 166.0, 176.0)  # start bit (KR6.21)
REST = (19.0, 17.0, 21.0)     # start bit's rise to the first bit's fall
SAMPLE = 26.5                 # where the master reads a bit, after its fall
# What the unit must do
HOLD = (30.0, 36.0)           # a unit's 0 ends this long after the bit's fall
REPORT = 100.0                # the last outbox byte, after the last bit's end
SLACK = 0.1                   # measuring: two cycles at 20 MHz

WRITES = (0xA, 0xB, 0xE, 0xF)
READS = (0x0, 0x3, 0x4, 0x5, 0x6, 0x7)
LOCKING = (0x3, 0xA, 0xB)


# ------------------------------------------------------------ bits and fields

def field(value, n):
    """n bits, most significant first, and the even parity bit."""
    b = [(value >> i) & 1 for i in range(n - 1, -1, -1)]
    return b + [sum(b) & 1]


def value(bits):
    v = 0
    for b in bits:
        v = v << 1 | b
    return v


def even(bits):
    return sum(bits) % 2 == 0


class Fields:
    """One frame's content, as far as its bits go. Absent fields are None."""

    def __init__(self):
        self.bcast = self.ma = self.sa = self.ctl = self.len = None
        self.ok = {}            # field name: parity good
        self.ack = {}           # field name: the acknowledge bit
        self.slots = []         # (byte, parity good, acknowledge bit)
        self.partial = 0        # bits of a field that broke off
        self.extra = 0          # bits after the frame should have ended
        self.owner = []         # per bit: "U" if the unit under test sends it

    def __repr__(self):
        def h(v, w):
            return "-" if v is None else "%0*X" % (w, v)
        return ("<%s ma %s sa %s ack %s ctl %s ack %s len %s ack %s data %s%s%s bad %s>" % (
            "broadcast" if self.bcast == 0 else "ordinary", h(self.ma, 3), h(self.sa, 3), self.ack.get("sa"),
            h(self.ctl, 1), self.ack.get("ctl"), h(self.len, 2), self.ack.get("len"),
            " ".join("%02X%s%s" % (b, "" if ok else "?", "a" if a == 0 else "n") for b, ok, a in self.slots),
            " +%d bits" % self.partial if self.partial else "",
            " EXTRA %d bits" % self.extra if self.extra else "",
            [k for k, v in self.ok.items() if not v]))


def parse(bits, addr):
    """The fields of a frame's bits (after the start bit) (KR6.5 to KR6.13).
    addr: the unit under test, which owns its acknowledge bits and what it
    sends in a master reception."""
    f = Fields()
    pos = [0]

    def take(n, own):
        if pos[0] + n > len(bits):
            f.partial = len(bits) - pos[0]
            f.owner += [own] * f.partial
            pos[0] = len(bits)
            return None
        b = bits[pos[0]:pos[0] + n]
        pos[0] += n
        f.owner += [own] * n
        return b

    def body():
        b = take(1, "M")
        if b is None:
            return
        f.bcast = b[0]
        b = take(13, "M")
        if b is None:
            return
        f.ma, f.ok["ma"] = value(b[:12]), even(b)
        b = take(13, "M")
        if b is None:
            return
        f.sa, f.ok["sa"] = value(b[:12]), even(b)
        me = "U" if f.bcast and f.sa == addr else "M"
        b = take(1, me)
        if b is None:
            return
        f.ack["sa"] = b[0]
        if f.bcast and b[0]:
            return
        b = take(5, "M")
        if b is None:
            return
        f.ctl, f.ok["ctl"] = value(b[:4]), even(b)
        b = take(1, me)
        if b is None:
            return
        f.ack["ctl"] = b[0]
        if f.bcast and b[0]:
            return
        reading = not f.ctl & 8
        tx, rx = (me, "M") if reading else ("M", me)
        b = take(9, tx)
        if b is None:
            return
        f.len, f.ok["len"] = value(b[:8]), even(b)
        b = take(1, rx)
        if b is None:
            return
        f.ack["len"] = b[0]
        if f.bcast and b[0]:
            return
        left = f.len or 256
        while left and len(f.slots) < SLOTS:
            b = take(9, tx)
            if b is None:
                return
            a = take(1, rx)
            if a is None:
                return
            f.slots.append((value(b[:8]), even(b), a[0]))
            if a[0] == 0 or not f.bcast:
                left -= 1

    body()
    f.extra = len(bits) - pos[0]
    f.owner += ["-"] * f.extra
    return f


# ---------------------------------------------------------------- the decoder

class WireFrame:
    def __init__(self, start):
        self.start = start      # cycle of the start bit's fall
        self.bits = []
        self.falls = []         # cycle of each bit's fall
        self.lows = []          # us
        self.end = None         # cycle of the last rise


def decode_wire(edges, clk_hz):
    """(frames, problems) from the edges [(cycle, level)] of the bus alone."""
    us = 1e6 / clk_hz
    frames, problems = [], []
    cur = None
    if edges and edges[0][1] == 0:
        problems.append("the line is low from the start of the recording")
    if edges and edges[-1][1] == 0:
        problems.append("the line is low at the end of the recording")
    lows = [(c, d) for c, d, v in pj.pulses(edges) if v == 0]
    for c, d in lows:
        w = d * us
        at = "%.1f us" % (c * us)
        if 160.0 <= w <= 180.0:
            cur = WireFrame(c)
            cur.end = c + d
            frames.append(cur)
            continue
        if cur is None:
            problems.append("a low of %.2f us at %s before any start bit" % (w, at))
            continue
        if not cur.bits:
            gap = (c - cur.end) * us
            if not REST[1] - 0.5 <= gap <= REST[2] + 0.5:
                problems.append("first bit %.2f us after the start bit's rise, at %s" % (gap, at))
        else:
            per = (c - cur.falls[-1]) * us
            if not PERIOD[1] - 0.4 <= per <= PERIOD[2] + 0.4:
                problems.append("a fall %.2f us after the one before, at %s" % (per, at))
        if LOW1[1] - 0.5 <= w <= LOW1[2] + 0.5:
            bit = 1
        elif HOLD[0] - SLACK <= w <= HOLD[1] + SLACK:
            bit = 0
        else:
            problems.append("a low of %.2f us, neither a 0 nor a 1, at %s" % (w, at))
            bit = 1 if w < SAMPLE else 0
        cur.bits.append(bit)
        cur.falls.append(c)
        cur.lows.append(w)
        cur.end = c + d
    return frames, problems


# ------------------------------------------------------------ frames to send

def frame(ma, sa, ctl, data=(), length=None, bcast=False, flip=None, bad=None, nak=(), nak_len=False,
          cut=None, other=False, gap=None, host=()):
    """One frame of the script. data: what a write (or, with `other`, another
    unit) sends; length: declared, if it is not len(data); flip: (field, bit)
    inverted on the wire, the last bit is the parity; bad: {slot: bit}
    inverted in a data field; nak: slots the master refuses in a read;
    nak_len: it refuses the length; cut: it stops after that many bits;
    other: another unit answers; host: bytes for the inbox before it."""
    return dict(ma=ma, sa=sa, ctl=ctl, data=list(data), length=len(data) if length is None else length,
                bcast=bcast, flip=flip, bad=dict(bad or {}), nak=set(nak), nak_len=nak_len, cut=cut,
                other=other, gap=gap, host=list(host))


def flipped(bits, f, name):
    if f["flip"] and f["flip"][0] == name:
        bits = list(bits)
        bits[f["flip"][1]] ^= 1
    return bits


def spoiled(byte, f, slot):
    b = field(byte, 8)
    if slot in f["bad"]:
        b[f["bad"][slot]] ^= 1
    return b


class Stop(Exception):
    pass


class Master:
    """Every other unit of the bus, a Rig model: plays the script on the pin
    and reacts to what it reads there. timing: "nominal", "low", "high" (all
    values at one end) or "random" (each value anywhere in its range)."""

    def __init__(self, script, clk_hz, seed=1, timing="nominal", first_us=250.0):
        self.script, self.clk_hz, self.timing = script, clk_hz, timing
        self.rng = random.Random(seed)
        self.first_us = first_us
        self.at = 0                 # next cycle in which something happens
        self.done = False
        self.end = None             # cycle in which the last bit ended
        self.notes = []
        self.drives = []            # [first cycle, last + 1] the unit drove
        self._was = False
        self._gen = None

    def __call__(self, rig):
        c = rig.cycle
        d = rig.driven(BUS)
        if d != self._was:
            if d:
                self.drives.append([c, None])
            elif self.drives:
                self.drives[-1][1] = c
            self._was = d
        if c < self.at or self.done:
            return
        if self._gen is None:
            self.rig = rig
            self._gen = self._play()
        try:
            self.at = next(self._gen)
        except StopIteration:
            self.done = True

    def c(self, us):
        return int(round(us * self.clk_hz / 1e6))

    def pick(self, rng):
        if self.timing == "low":
            return rng[1]
        if self.timing == "high":
            return rng[2]
        if self.timing == "random":
            return self.rng.uniform(rng[1], rng[2])
        return rng[0]

    def _bit(self, v):
        """Send one bit; the value on the line when the master reads it."""
        if self.left == 0:
            raise Stop
        self.left -= 1
        fall = self.t
        yield fall
        if not self.rig.level(BUS):
            self.notes.append("the line is already low where the master's bit begins, cycle %d" % fall)
        self.rig.set_ext(BUS, 0)
        rise = fall + self.c(self.pick(LOW0 if v == 0 else LOW1))
        sample = fall + self.c(SAMPLE)
        got = None
        for when, what in sorted([(rise, "rise"), (sample, "sample")]):
            yield when
            if what == "rise":
                self.rig.set_ext(BUS, 1)
            else:
                got = self.rig.level(BUS)
        self.t = fall + self.c(self.pick(PERIOD))
        return got

    def _send(self, bits):
        for b in bits:
            got = yield from self._bit(b)
            if got != b:
                self.notes.append("the master's bit %d reads %d near cycle %d" % (b, got, self.t))
                raise Stop

    def _receive(self, n):
        out = []
        for _ in range(n):
            out.append((yield from self._bit(1)))
        return out

    def _answer(self, f):
        """The acknowledge bit of the unit addressed (or of another one)."""
        got = yield from self._bit(0 if f["other"] and not f["bcast"] else 1)
        return got

    def _frame(self, f):
        self.left = -1 if f["cut"] is None else f["cut"]
        yield self.t
        self.rig.set_ext(BUS, 0)
        rise = self.t + self.c(self.pick(START))
        yield rise
        self.rig.set_ext(BUS, 1)
        self.t = rise + self.c(self.pick(REST))
        yield from self._send([0 if f["bcast"] else 1])
        yield from self._send(flipped(field(f["ma"], 12), f, "ma"))
        yield from self._send(flipped(field(f["sa"], 12), f, "sa"))
        a = yield from self._answer(f)
        if a and not f["bcast"]:
            return
        yield from self._send(flipped(field(f["ctl"], 4), f, "ctl"))
        a = yield from self._answer(f)
        if a and not f["bcast"]:
            return
        if f["ctl"] & 8 or f["other"]:
            yield from self._send(flipped(field(f["length"] & 0xFF, 8), f, "len"))
            a = yield from self._answer(f)
            if a and not f["bcast"]:
                return
            i = 0
            for slot in range(SLOTS):
                if i == f["length"]:
                    return
                yield from self._send(spoiled(f["data"][i], f, slot))
                a = yield from self._answer(f)
                if not a or f["bcast"]:
                    i += 1
            return
        b = yield from self._receive(9)
        good = even(b) and not f["nak_len"]
        yield from self._send([0 if good else 1])
        if not good:
            return
        left = value(b[:8]) or 256
        for slot in range(SLOTS):
            if not left:
                return
            b = yield from self._receive(9)
            good = even(b) and slot not in f["nak"]
            yield from self._send([0 if good else 1])
            left -= good

    def _play(self):
        self.t = self.c(self.first_us)
        for n, f in enumerate(self.script):
            # the line rests; the host's bytes go in at its beginning
            if n:
                gap = f["gap"] if f["gap"] is not None else self.rng.choice((100.0, 100.0, 180.0, 400.0))
                if f["host"]:
                    gap += 250.0
                begin = self.t
                self.t += self.c(gap)
                yield begin
            if f["host"]:
                self.rig.send(f["host"])
            left = self._frame(f)
            try:
                yield from left
            except Stop:
                pass
        yield self.t
        self.end = self.t


# ------------------------------------------------- what a correct unit does

def expect(script, addr):
    """([bits of each frame], [outbox bytes]) for a correct unit of address
    addr, by the rules KR6.5 to KR6.17 (TASK.md, "The unit")."""
    out, wires = [], []
    inbox = []                  # the host's bytes not taken yet
    msg = None                  # what is left of the message being sent
    lock = None                 # the master that locked the unit

    def status():
        return 0x50 | (4 if lock is not None else 0) | (1 if msg or inbox else 0)

    for f in script:
        inbox += f["host"]
        w = []
        cut = f["cut"]
        ma_b, sa_b = flipped(field(f["ma"], 12), f, "ma"), flipped(field(f["sa"], 12), f, "sa")
        ctl_b, len_b = flipped(field(f["ctl"], 4), f, "ctl"), flipped(field(f["length"] & 0xFF, 8), f, "len")
        ma, sa, ctl = value(ma_b[:12]), value(sa_b[:12]), value(ctl_b[:4])

        def alive():            # the master is still sending after these bits
            return cut is None or len(w) < cut

        def finish():
            wires.append(w if cut is None else w[:cut])

        w += [0 if f["bcast"] else 1] + ma_b + sa_b
        good = even(ma_b) and even(sa_b)
        if f["other"]:
            w += [0] + ctl_b + [0] + len_b + [0]
            for b in f["data"][:SLOTS]:
                w += field(b, 8) + [0]
            finish()
            continue
        if f["bcast"]:
            w += [1] + ctl_b + [1] + len_b + [1]
            hear = (good and (sa == 0xFFF or sa >> 8 == addr >> 8) and even(ctl_b) and ctl in WRITES
                    and even(len_b) and lock in (None, ma) and alive())
            if hear:
                out += [0x08, ma >> 4, (ma & 15) << 4 | ctl, value(len_b[:8])]
            for i, b in enumerate(f["data"][:SLOTS]):
                s = spoiled(b, f, i)
                w += s + [1]
                if hear and (cut is not None and len(w) > cut or not even(s)):
                    out.append(0x0B)
                    hear = False
                if hear:
                    out += [0x0D, b]
            if hear:
                out.append(0x0A if len(f["data"]) <= SLOTS else 0x0B)
            finish()
            continue
        if not good or sa != addr:
            w += [1]
            finish()
            continue
        w += [0] + ctl_b
        ok = even(ctl_b)
        if ctl in (4, 5):
            ok = ok and lock is not None
        elif ctl == 6:
            ok = ok and lock in (None, ma)
        elif ctl in (3, 7):
            ok = ok and lock in (None, ma) and bool(msg or inbox)
        elif ctl in WRITES:
            ok = ok and lock in (None, ma)
        elif ctl != 0:
            ok = False
        w += [0 if ok else 1]
        if not ok:
            finish()
            continue
        if not alive():
            finish()
            continue
        if ctl & 8:
            ok = even(len_b)
            w += len_b + [0 if ok else 1]
            if not ok:
                finish()
                continue
            out += [0x04, ma >> 4, (ma & 15) << 4 | ctl, value(len_b[:8])]
            total, i = f["length"], 0
            for slot in range(SLOTS):
                if i == total:
                    break
                s = spoiled(f["data"][i], f, slot)
                w += s + [0 if even(s) else 1]
                if cut is not None and len(w) > cut:
                    break
                if even(s):
                    out += [0x0D, f["data"][i]]
                    i += 1
            whole = i == total
            out.append(0x06 if whole else 0x07)
        else:
            if ctl in (3, 7):
                out.append(0x00)
                if msg is None:
                    n = inbox[0] or 256
                    msg, inbox = inbox[1:1 + n], inbox[1 + n:]
                    assert len(msg) == n, "the script's host is late"
                src = msg
            elif ctl in (0, 6):
                src = [status()]
            else:
                src = [lock & 0xFF if ctl == 4 else lock >> 8]
            w += field(len(src) & 0xFF, 8) + [1 if f["nak_len"] else 0]
            sent = 0
            if not f["nak_len"]:
                for slot in range(SLOTS):
                    if sent == len(src):
                        break
                    a = 1 if slot in f["nak"] else 0
                    w += field(src[sent], 8) + [a]
                    if cut is not None and len(w) > cut:
                        break
                    sent += 1 - a
            whole = sent == len(src)
            if ctl in (3, 7):
                msg = msg[sent:] or None
                out.append(0x02 if whole else 0x03)
        if f["nak_len"]:
            pass                                # the length was not accepted: no lock
        elif whole and ctl in (0x3, 0x6, 0xA, 0xB):
            lock = None
        elif not whole and ctl in LOCKING and cut is None:
            lock = ma
        finish()
    return wires, out


# ---------------------------------------------------------------- the checks

def show(bits, addr):
    return repr(parse(bits, addr))


def check_wire(edges, clk_hz, script, addr):
    """The recording decodes, without a problem, to exactly the frames a
    correct unit gives. Returns the decoded frames."""
    want, _ = expect(script, addr)
    frames, problems = decode_wire(edges, clk_hz)
    got = [w.bits for w in frames]
    for i, (g, w) in enumerate(zip(got, want)):
        assert g == w, "frame %d of %d (%s): on the wire %s, expected %s; decoder's problems: %s" % (
            i + 1, len(want), describe(script[i]), show(g, addr), show(w, addr), problems[:3])
    assert not problems, problems[:5]
    assert len(got) == len(want), "%d frames on the wire, %d expected" % (len(got), len(want))
    for i, g in enumerate(got):
        assert not parse(g, addr).extra, "frame %d goes on after its end" % (i + 1)
    return frames


def describe(f):
    return "%s from %03X to %03X, control %X" % ("broadcast" if f["bcast"] else "ordinary", f["ma"], f["sa"], f["ctl"])


def check_drive(master, frames, addr, clk_hz):
    """The unit drives the line only inside the 0 bits it owns: from the fall
    on, early enough that the line does not rise in between, to 30 to 36 us
    after the fall."""
    us = 1e6 / clk_hz
    assert not master.notes, master.notes[:5]
    owned = []
    for w in frames:
        for b, o, fall, low in zip(w.bits, parse(w.bits, addr).owner, w.falls, w.lows):
            if o == "U" and b == 0:
                owned.append((fall, low))
    for fall, low in owned:
        assert HOLD[0] - SLACK <= low <= HOLD[1] + SLACK, "a unit's 0 of %.2f us at cycle %d" % (low, fall)
    assert len(master.drives) == len(owned), "the unit drove the line %d times for %d bits of 0 (first drives %s)" % (
        len(master.drives), len(owned), master.drives[:4])
    for (a, b), (fall, _) in zip(master.drives, owned):
        assert b is not None, "the unit never let go of the line"
        assert 0 <= (a - fall) * us < LOW1[2], "the unit drives from cycle %d, the bit's fall is at %d" % (a, fall)
        assert HOLD[0] - SLACK <= (b - fall) * us <= HOLD[1] + SLACK, "the unit lets go %.2f us after the fall" % (
            (b - fall) * us)


def check_outbox(out, script, addr):
    _, want = expect(script, addr)
    n = next((i for i, (a, b) in enumerate(zip(out, want)) if a != b), min(len(out), len(want)))
    assert bytes(out) == bytes(want), "outbox %s\nexpected %s\nfirst difference at byte %d" % (
        bytes(out).hex(" "), bytes(want).hex(" "), n)


# --------------------------------------------------------------- the messages

def rnd(rng, n):
    return [rng.randrange(256) for _ in range(n)]


def others(rng, addr, n):
    """n different 12-bit addresses, not addr."""
    s = []
    while len(s) < n:
        a = rng.randrange(0x1000)
        if a != addr and a not in s:
            s.append(a)
    return s


def group_basic():
    """Writes, broadcasts, other units' frames, status, refused controls."""
    rng = random.Random(601)
    addr = 0x1A5
    m1, m2 = others(rng, addr, 2)
    s = [frame(m1, addr, 0xF, rnd(rng, 1)),
         frame(0x000, addr, 0xE, [0x00, 0xFF, 0x80, 0x01, 0x55]),
         frame(m2, addr ^ 0x001, 0xF, rnd(rng, 3)),                       # nobody there
         frame(m2, addr ^ 0x800, 0xF, rnd(rng, 3), other=True),           # another unit receives
         frame(m1, addr ^ 0x010, 0x7, rnd(rng, 2), other=True),           # another unit sends
         frame(0xFFF, 0xFFF, 0xF, rnd(rng, 3), bcast=True),
         frame(m2, addr & 0xF00 | rng.randrange(256), 0xE, rnd(rng, 2), bcast=True),
         frame(m2, addr ^ 0x200, 0xF, rnd(rng, 2), bcast=True),           # another group
         frame(m1, 0xFFF, 0xF, rnd(rng, 1)),                              # ordinary: no such unit
         frame(m1, addr, 0x0)]
    s += [frame(m1, addr, c, rnd(rng, 1)) for c in (0x1, 0x2, 0x8, 0x9, 0xC, 0xD)]
    s += [frame(m2, addr, c) for c in (0x4, 0x5, 0x7, 0x3)]
    s += [frame(m1, addr, 0xA, rnd(rng, 2)), frame(m2, addr, 0xB, rnd(rng, 3)), frame(m1, addr, 0x6),
          frame(m2, addr, 0xF, rnd(rng, SLOTS)), frame(m1, addr, 0x0)]
    return addr, s


def group_read():
    """The unit sends: whole, refused and repeated bytes, over two frames,
    with and without a lock."""
    rng = random.Random(602)
    addr = 0xC07
    m1, m2 = others(rng, addr, 2)
    a, b, c, d, e = rnd(rng, 1), rnd(rng, 5), rnd(rng, 36), rnd(rng, 2), [0x00]
    long_ = rnd(rng, 33)
    s = [frame(m1, addr, 0x0, host=[1] + a), frame(m1, addr, 0x7), frame(m2, addr, 0x0),
         frame(m2, addr, 0x3, nak={0, 2, 3}, host=[5] + b), frame(m1, addr, 0x0),
         frame(m1, addr, 0x3, host=[36] + c),                             # 32 bytes, then locked
         frame(m2, addr, 0x7), frame(m2, addr, 0x3), frame(m2, addr, 0xF, rnd(rng, 1)), frame(m2, addr, 0x6),
         frame(m2, addr, 0x0), frame(m2, addr, 0x4), frame(m1, addr, 0x5),
         frame(m1, addr, 0x3),                                            # the last 4: unlocked
         frame(m2, addr, 0x0),
         frame(m2, addr, 0x7, host=[2] + d + [1] + e), frame(m1, addr, 0x0), frame(m1, addr, 0x7),
         frame(m2, addr, 0x7, host=[33] + long_), frame(m1, addr, 0x7), frame(m1, addr, 0x7)]
    return addr, s


def group_lock():
    """Writes over two frames with a lock; a length of 256; unlocking."""
    rng = random.Random(603)
    addr = 0x73E
    m1, m2 = others(rng, addr, 2)
    d = rnd(rng, 40)
    s = [frame(m1, addr, 0xB, d),                                         # 32 of 40, then locked
         frame(m2, addr, 0x0), frame(m2, addr, 0x4), frame(m2, addr, 0x5), frame(m2, addr, 0xF, rnd(rng, 1)),
         frame(m2, addr, 0xA, rnd(rng, 1)), frame(m2, addr, 0x6),
         frame(m2, 0xFFF, 0xF, rnd(rng, 2), bcast=True),                  # not for a locked unit
         frame(m1, addr, 0xF, rnd(rng, 2)), frame(m1, addr, 0x0),         # still locked
         frame(m1, addr, 0xB, d[32:]),                                    # unlocked
         frame(m2, addr, 0x4), frame(m2, addr, 0xE, rnd(rng, 2)),
         frame(m2, addr, 0xA, rnd(rng, 256)),                             # length bits 00H
         frame(m1, addr, 0x4), frame(m2, addr, 0x6), frame(m1, addr, 0x0), frame(m1, addr, 0xF, rnd(rng, 1))]
    return addr, s


def group_errors():
    """Bits spoiled in every field, refused fields, frames that break off."""
    rng = random.Random(604)
    addr = 0x2D9
    m1, m2 = others(rng, addr, 2)
    r = rng.randrange
    msg = rnd(rng, 3)
    head = 1 + 13 + 14 + 6 + 10                                           # bits before the first data field
    s = [frame(m1, addr, 0xF, rnd(rng, 1), flip=("ma", r(12))),
         frame(m1, addr, 0xF, rnd(rng, 1), flip=("ma", 12)),
         frame(m1, addr ^ 0x040, 0xF, rnd(rng, 1), flip=("sa", 5)),       # reads as our address
         frame(m1, addr, 0xF, rnd(rng, 1), flip=("sa", 12)),
         frame(m1, addr, 0xF, rnd(rng, 1), flip=("ctl", 3)),
         frame(m2, addr, 0x0, flip=("ctl", 4)),
         frame(m2, addr, 0xF, rnd(rng, 1), flip=("len", r(8))),
         frame(m2, addr, 0xE, rnd(rng, 2), flip=("len", 8)),
         frame(m1, addr, 0xF, rnd(rng, 4), bad={0: r(8), 1: 8, 3: r(8)}),
         frame(m2, addr, 0xB, rnd(rng, 30), bad={2: r(8), 9: r(8), 31: 8}),   # 29 of 30: locked
         frame(m1, addr, 0x0), frame(m2, addr, 0x6),
         frame(m2, 0xFFF, 0xF, rnd(rng, 4), bcast=True, bad={2: r(9)}),
         frame(m2, 0xFFF, 0xF, rnd(rng, 1), bcast=True, flip=("ma", r(13))),
         frame(m1, addr | 0xFF, 0xE, rnd(rng, 1), bcast=True, flip=("sa", 12)),
         frame(m1, 0xFFF, 0xE, rnd(rng, 1), bcast=True, flip=("ctl", 4)),
         frame(m1, 0xFFF, 0xF, rnd(rng, 1), bcast=True, flip=("len", r(9))),
         frame(m1, addr, 0x7, nak_len=True, host=[3] + msg),
         frame(m1, addr, 0x7, cut=head + 10 + 1 + r(7)),                  # one byte is through
         frame(m2, addr, 0x7, nak=range(SLOTS), gap=300.0), frame(m2, addr, 0x7, nak={1}), frame(m1, addr, 0x0),
         frame(m1, addr, 0xE, rnd(rng, 4), cut=head + 20 + 1 + r(7)),
         frame(m2, addr, 0xF, rnd(rng, 2), gap=300.0),
         frame(m2, 0xFFF, 0xF, rnd(rng, 3), bcast=True, cut=head + 10 + 1 + r(7)),
         frame(m1, addr, 0x0, gap=300.0),
         frame(m1, addr, 0xF, rnd(rng, 1), cut=1 + r(13)),                # inside the master address
         frame(m1, addr, 0xF, rnd(rng, 1), gap=300.0)]
    return addr, s


def group_short(seed=605):
    """A write, a read with a refused byte, a broadcast, a status."""
    rng = random.Random(seed)
    addr = 0x9B0 | rng.randrange(16)
    m1, m2 = others(rng, addr, 2)
    s = [frame(m1, addr, 0xF, rnd(rng, 3), bad={1: rng.randrange(9)}),
         frame(m2, addr, 0x7, nak={1}, host=[4] + rnd(rng, 4)),
         frame(m2, 0xFFF, 0xE, rnd(rng, 1), bcast=True), frame(m1, addr, 0x0)]
    return addr, s


GROUPS = {"basic": group_basic, "read": group_read, "lock": group_lock}


# ------------------------------------------------------------------- running

def config(addr):
    return [addr >> 8, addr & 0xFF]


def fw(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("the firmware %s does not exist" % p)
    return p


def run_fw(addr, script, clk_hz, timing="random", seed=1, path=None):
    """The firmware on the golden model with the master on its pin."""
    rig = pj.Rig(fw(path), clk_hz, max_words=MAX_WORDS)
    rig.send(config(addr))
    m = rig.add(Master(script, clk_hz, seed, timing))
    limit = m.c(1000.0) + sum(m.c(START[2] + REST[2] + 1000.0 + PERIOD[2] * (44 + 10 * SLOTS)) for _ in script)
    while not m.done and rig.cycle < limit:
        rig.run(cycles=2000)
    assert m.done, "the master did not come to its end"
    rig.run(cycles=m.c(600.0))
    return rig, m


def check_run(rig, m, script, addr):
    frames = check_wire(rig.edges(BUS), rig.clk_hz, script, addr)
    check_drive(m, frames, addr, rig.clk_hz)
    check_outbox(rig.out[0], script, addr)
    late = (rig.out_at[0][-1] - m.end) * 1e6 / rig.clk_hz
    assert late <= REPORT + SLACK, "the last outbox byte came %.1f us after the last bit" % late
    return frames


# --------------------------------------------------------- tests of a firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_iebus_fits(clk_hz):
    p = fw()
    _, _, n = pj.assemble(p, clk_hz, max_words=MAX_WORDS)
    assert n <= MAX_WORDS
    ok, report = pj.check_timing(p, clk_hz)
    assert ok, report
    assert not re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report
    assert "not bounded" not in report, report


def test_iebus_fits_plain():
    """--check-timing without -D (the file's own CLK_HZ), and the file
    assembles at the RTL run's clock."""
    p = fw()
    r = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), p, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    report = r.stdout + r.stderr
    assert r.returncode == 0, report
    assert not re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report
    pj.assemble(p, RTL_CLK_HZ, max_words=MAX_WORDS)
    with open(p) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M), "no `.equ CLK_HZ, 60000000`"


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", sorted(GROUPS))
def test_iebus_decodes(name, clk_hz):
    addr, script = GROUPS[name]()
    rig, m = run_fw(addr, script, clk_hz, seed=clk_hz // 1000000)
    check_run(rig, m, script, addr)


@pytest.mark.parametrize("timing", ("low", "high", "random"))
def test_iebus_timing(timing):
    """The unit's bits at both ends of the master's tolerance, at 60 MHz (the
    random one at 50 MHz)."""
    addr, script = group_short()
    rig, m = run_fw(addr, script, pj.CLOCKS[timing == "random"], timing=timing, seed=7)
    frames = check_run(rig, m, script, addr)
    owned = sum(b == 0 and o == "U" for w in frames for b, o in zip(w.bits, parse(w.bits, addr).owner))
    assert owned >= 20, "only %d bits to measure" % owned


def test_iebus_errors():
    addr, script = group_errors()
    rig, m = run_fw(addr, script, pj.CLOCKS[0], seed=3)
    check_run(rig, m, script, addr)


def broken_copies(edges, clk_hz, script, addr):
    """Copies of a good recording with one bit's data period inverted: an
    acknowledge, a bit the unit sends, one the master sends."""
    us = clk_hz / 1e6
    frames = check_wire(edges, clk_hz, script, addr)
    picks = {}
    for w in frames:
        own = parse(w.bits, addr).owner
        for i, (b, o) in enumerate(zip(w.bits, own)):
            alone = own[i - 1] != "U" and (i + 1 == len(own) or own[i + 1] != "U")
            kind = ("ack" if alone else "unit %d" % b) if o == "U" else "master %d" % b
            if kind != "ack" or b == 0:
                picks.setdefault(kind, (w.falls[i], b))
    assert {"ack", "unit 0", "unit 1", "master 0", "master 1"} <= set(picks), sorted(picks)
    for kind, (fall, b) in sorted(picks.items()):
        # a 0 loses its data period; a 1 gets one
        rise = next(c for c, v in edges if c > fall and v == 1)
        c0, c1 = (fall + round(20 * us), rise) if b == 0 else (rise, fall + round(33 * us))
        yield kind, pj.invert(edges, c0, c1)


def check_broken(edges, clk_hz, script, addr):
    want, _ = expect(script, addr)
    n = 0
    for kind, copy in broken_copies(edges, clk_hz, script, addr):
        frames, _ = decode_wire(copy, clk_hz)
        assert [w.bits for w in frames] != want, "the copy with a broken bit (%s) reads the same" % kind
        with pytest.raises(AssertionError):
            check_wire(copy, clk_hz, script, addr)
        n += 1
    assert n >= 5


def test_iebus_broken():
    addr, script = group_short(606)
    rig, m = run_fw(addr, script, pj.CLOCKS[0], timing="nominal")
    check_run(rig, m, script, addr)
    check_broken(rig.edges(BUS), rig.clk_hz, script, addr)


# ------------------------------------------------------------------- RTL case

def rtl_script():
    rng = random.Random(607)
    addr = 0x5E4
    m1, m2 = others(rng, addr, 2)
    d, r = [0xA7, 0x18], [0x3C, 0xE1]
    return addr, d, r, [frame(m1, addr, 0xF, d), frame(m2, addr, 0x7)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """A write of two bytes to the unit and a read of two from it: about
    6 ms, 125,000 cycles at RTL_CLK_HZ. The host drains the outboxes; the
    run ends 5000 cycles after the last byte is due."""
    addr, d, r, script = rtl_script()
    # the read's message is in the inbox from the start
    told = [dict(f) for f in script]
    told[0]["host"] = [len(r)] + r
    m = Master(script, clk_hz, timing="nominal", first_us=250.0)
    script[1]["gap"] = 120.0
    bits = [len(b) for b in expect(told, addr)[0]]
    span = 250.0 + 120.0 + sum(START[0] + REST[0] + PERIOD[0] * n for n in bits) + REPORT

    def check(rig):
        frames = check_wire(rig.edges(BUS), rig.clk_hz, told, addr)
        w, x = [parse(f.bits, addr) for f in frames]
        assert (w.bcast, w.ma, w.sa, w.ctl, w.len) == (1, script[0]["ma"], addr, 0xF, len(d)), w
        assert w.slots == [(b, True, 0) for b in d], w
        assert (x.bcast, x.ma, x.sa, x.ctl, x.len) == (1, script[1]["ma"], addr, 0x7, len(r)), x
        assert x.slots == [(b, True, 0) for b in r], x
        a = script[0]["ma"]
        assert list(rig.out[0]) == [0x04, a >> 4, (a & 15) << 4 | 0xF, 2, 0x0D, d[0], 0x0D, d[1], 0x06,
                                    0x00, 0x02], bytes(rig.out[0]).hex(" ")

    words = 256
    if os.path.exists(pj.fw_path(FW)):
        try:
            pj.assemble(pj.fw_path(FW), clk_hz, max_words=256)
        except ValueError:                      # it reaches past word 255: tile 0 only
            words = MAX_WORDS
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=config(addr) + [len(r)] + r, models=[m],
                cycles=m.c(span) + 5000, drain=True, pins={"iebus": BUS}, max_words=words, check=check)


def run_case(case, path=None):
    rig = pj.Rig(fw(path), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    return rig


def test_iebus_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 150_000
    case["check"](run_case(case))


# --------------------------------------------------- self-checks, no firmware

class SimRig:
    """The part of Rig that the master and the unit below use, without a
    core: one wired-AND line."""

    ns, cycles, edges = pj.Rig.ns, pj.Rig.cycles, pj.Rig.edges

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.ext = 1
        self.low = False                # the unit drives
        self.inbox, self.out, self.out_at = [], {0: []}, {0: []}
        self.trace = [(0, 1 << BUS)]

    def level(self, pin):
        return int(self.ext and not self.low)

    def set_ext(self, pin, v):
        self.ext = v

    def driven(self, pin):
        return self.low

    def send(self, data):
        self.inbox += list(data)


class Reset(Exception):
    """A start bit."""


class Unit:
    """A slave unit at pin level: it knows only the line, its inbox and its
    outbox. `fault` names one mistake."""

    def __init__(self, rig, fault=None, release=33.0, latency=1.0):
        self.rig, self.fault = rig, fault
        self.k = rig.clk_hz / 1e6
        self.release, self.latency = release * self.k, latency * self.k
        self.addr = None
        self.owner = None               # lock
        self.left, self.held = 0, None  # the message being sent
        self.fall, self.want, self.was = None, 1, 1
        self.body = self.idle()
        next(self.body)

    # the line
    def step(self):
        r = self.rig
        lv = r.level(BUS)
        t = r.cycle
        if self.was and not lv:
            self.fall = t
        if self.fall is not None and not lv:
            since = t - self.fall
            if self.want == 0:
                if since < self.latency:
                    r.low = False
                elif since >= self.release:
                    r.low = False
                else:
                    r.low = True
        if lv and not self.was:
            w = (t - self.fall) / self.k
            r.low = False
            if w >= 160:
                try:
                    self.body.throw(Reset())
                except (Reset, StopIteration):
                    pass
                self.body = self.frame()
                self.want = next(self.body)
            else:
                try:
                    self.want = self.body.send(0 if w > 26.5 else 1)
                except StopIteration:
                    self.body = self.idle()
                    self.want = next(self.body)
        self.was = lv

    def idle(self):
        while True:
            yield 1

    # bits
    def get(self, n):
        v = ones = 0
        for _ in range(n):
            b = yield 1
            v, ones = 2 * v + b, ones + b
        p = yield 1
        return v, (ones + p) % 2 == 0 or self.fault == "parity"

    def put(self, v):
        ones = 0
        for i in range(7, -1, -1):
            b = v >> i & 1
            ones ^= b
            yield b
        yield ones ^ (self.fault == "odd")

    def push(self, *b):
        self.rig.out[0] += b
        self.rig.out_at[0] += [self.rig.cycle] * len(b)

    # a frame
    def frame(self):
        inbox = self.rig.inbox
        if self.addr is None:
            self.addr = inbox.pop(0) << 8 | inbox.pop(0)
        single = yield 1
        ma, g1 = yield from self.get(12)
        sa, g2 = yield from self.get(12)
        mine = sa == self.addr or (self.fault == "group" and sa >> 8 == self.addr >> 8)
        if not single:
            mine = sa == 0xFFF or (sa >> 8 == self.addr >> 8 and self.fault != "nogroup")
            if self.owner is not None and self.owner != ma and self.fault != "lockcast":
                mine = False
        if not (g1 and g2 and mine):
            return
        quiet = 0 if single or self.fault == "castack" else 1
        yield quiet
        ctl, good = yield from self.get(4)
        if not (good and self.accept(ctl, ma, single)):
            return
        yield quiet
        if ctl >= 8:
            yield from self.receive(ma, ctl, single, quiet)
        else:
            yield from self.transmit(ma, ctl)

    def accept(self, ctl, ma, single):
        stranger = self.owner is not None and self.owner != ma
        if self.fault == "nolock" or (self.fault == "lockcast" and not single):
            stranger = False
        if ctl in (10, 11, 14, 15):
            return not stranger
        if self.fault == "undefined" and ctl in (1, 2, 8, 9, 12, 13):
            return True
        if not single:
            return False
        if ctl == 0:
            return True
        if ctl in (4, 5):
            return self.owner is not None
        if ctl == 6:
            return not stranger
        if ctl in (3, 7):
            return not stranger and self.waiting()
        return False

    def waiting(self):
        return self.held is not None or self.left > 0 or len(self.rig.inbox) > 0

    def receive(self, ma, ctl, single, quiet):
        n, good = yield from self.get(8)
        if not good:
            return
        yield quiet
        self.push(0x04 if single else 0x08, ma >> 4, ma % 16 * 16 + ctl, n)
        n = n or 256
        end = 7 if single else 11
        try:
            for _ in range(33 if self.fault == "slots" else 32):
                b, good = yield from self.get(8)
                if good:
                    yield quiet
                    self.push(0x0D, b)
                    n -= 1
                    if n == 0:
                        end -= 1
                        break
                else:
                    if not single:
                        break
                    yield 1
                    if self.fault == "badpush":
                        self.push(0x0D, b)
        except Reset:
            self.push(end)
            raise
        self.push(end)
        if single:
            self.settle(ma, ctl, n == 0)

    def settle(self, ma, ctl, whole):
        if ctl in (3, 6, 10, 11):
            if whole:
                if self.fault != "keeplock":
                    self.owner = None
            elif ctl != 6:
                self.owner = ma

    def transmit(self, ma, ctl):
        data = ctl in (3, 7)
        if data:
            self.push(0)
            if self.left == 0 and self.held is None:
                self.left = self.rig.inbox.pop(0) or 256
            n = self.left + (self.held is not None)
        else:
            n = 1
            if ctl not in (4, 5):
                byte = 0x50 + 4 * (self.owner is not None) + self.waiting()
                if self.fault == "status":
                    byte |= 0x80
            else:
                byte = self.owner % 256 if ctl == 4 else self.owner // 256
        try:
            yield from self.put(n % 256)
            a = yield 1
            if a:
                if data:
                    self.push(3)
                return
            for _ in range(32):
                if data and self.held is None:
                    self.held = self.rig.inbox.pop(0)
                    self.left -= 1
                yield from self.put(self.held if data else byte)
                a = yield 1
                if a == 0 or self.fault == "norepeat":
                    n -= 1
                    if data:
                        self.held = None
                    if n == 0:
                        break
        except Reset:
            if data:
                self.push(3)
            raise
        if data:
            self.push(3 if n else 2)
        self.settle(ma, ctl, n == 0)


def simulate(addr, script, clk_hz, timing="random", seed=1, **unit):
    """The judge's own unit in place of the firmware."""
    rig = SimRig(clk_hz)
    rig.send(config(addr))
    u = Unit(rig, **unit)
    m = Master(script, clk_hz, seed, timing)
    stop = None
    limit = m.c(1000.0) + len(script) * m.c(16000.0)
    while stop is None or rig.cycle < stop:
        m(rig)
        u.step()
        rig.cycle += 1
        lv = rig.level(BUS)
        if lv << BUS != rig.trace[-1][1]:
            rig.trace.append((rig.cycle, lv << BUS))
        if m.done and stop is None:
            stop = rig.cycle + m.c(600.0)
        assert rig.cycle < limit
    return rig, m


def test_iebus_selfcheck_vectors():
    """The sources' printed frames, by the judge's encoder and decoder. The
    data sheet prints no whole frame, no CRC and no waveform with numbers."""
    # data sheet p. 42, example of RDR2 setting: control F P0 A0, length 10H
    # P1 A0, data 01 P1 A0, 02 P1 A0
    assert field(0xF, 4)[-1] == 0 and field(0x10, 8)[-1] == 1
    assert field(0x01, 8)[-1] == 1 and field(0x02, 8)[-1] == 1
    # p. 13: the master address goes most significant bit first, even parity
    assert field(0x801, 12) == [1] + [0] * 10 + [1] + [0]
    # the same frame through the line: encoder, edges, decoder
    addr = 0x123
    data = list(range(1, 17))
    script = [frame(0x456, addr, 0xF, data)]
    rig, m = simulate(addr, script, 4_000_000, timing="nominal")
    frames = check_wire(rig.edges(BUS), rig.clk_hz, script, addr)
    f = parse(frames[0].bits, addr)
    tail = frames[0].bits[1 + 13 + 14:]
    assert tail[:6 + 10 + 20] == [1, 1, 1, 1, 0, 0] + [0, 0, 0, 1, 0, 0, 0, 0, 1, 0] \
        + [0, 0, 0, 0, 0, 0, 0, 1, 1, 0] + [0, 0, 0, 0, 0, 0, 1, 0, 1, 0]
    assert (f.ctl, f.len, len(f.slots)) == (0xF, 0x10, 16)
    # p. 65, slave reception example 2: length 24, data 23 refused once and
    # sent again, 25 data fields
    data = list(range(0x31, 0x31 + 24))
    script = [frame(0x456, addr, 0xF, data, bad={22: 8})]
    rig, m = simulate(addr, script, 4_000_000, timing="nominal")
    f = parse(check_wire(rig.edges(BUS), rig.clk_hz, script, addr)[0].bits, addr)
    assert [a for _, _, a in f.slots] == [0] * 22 + [1, 0, 0]
    assert [b for b, _, a in f.slots if a == 0] == data
    # p. 12 and 14: about 2090 us up to the data field and 410 us a byte at
    # 6 MHz; V850ES/SJ3 p. 720: 390 us a byte at 6.29 MHz
    assert abs(PERIOD[0] * 10 - 390) < 1 and abs(PERIOD[0] * 10 * 6.29 / 6 - 410) < 2
    # Table 2-2: 00H is 256 bytes; Table 2-5: mode 1 is 01 in bits 7 and 6
    assert field(256 & 0xFF, 8) == [0] * 9
    assert expect([frame(1, addr, 0x0)], addr)[0][0][-10:] == field(0x50, 8) + [0]


@pytest.mark.parametrize("name", sorted(GROUPS) + ["errors"])
def test_iebus_selfcheck_model(name):
    """The judge's own unit passes what a firmware must, with a random
    master, at the ends of the unit's limits and of the master's."""
    addr, script = dict(GROUPS, errors=group_errors)[name]()
    clk = 4_000_000
    for timing, unit in (("random", {}), ("low", dict(release=35.75, latency=16.5)),
                         ("high", dict(release=30.25, latency=0.25))):
        rig, m = simulate(addr, script, clk, timing=timing, seed=11, **unit)
        check_run(rig, m, script, addr)


FAULTS = {"parity": "errors", "odd": "read", "group": "basic", "nogroup": "basic", "castack": "basic",
          "undefined": "basic", "nolock": "lock", "lockcast": "lock", "keeplock": "lock", "slots": "lock",
          "badpush": "errors", "status": "basic", "norepeat": "read"}


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_iebus_selfcheck_model_faults(fault):
    """A unit with one mistake fails."""
    addr, script = dict(GROUPS, errors=group_errors)[FAULTS[fault]]()
    rig, m = simulate(addr, script, 2_000_000, timing="nominal", fault=fault)
    with pytest.raises(AssertionError):
        check_run(rig, m, script, addr)


@pytest.mark.parametrize("unit", (dict(release=37.0), dict(release=29.0), dict(latency=23.0)))
def test_iebus_selfcheck_model_timing(unit):
    """A unit that lets go too late or too early, or drives too late, fails."""
    addr, script = group_short()
    rig, m = simulate(addr, script, 4_000_000, timing="nominal", **unit)
    with pytest.raises(AssertionError):
        check_run(rig, m, script, addr)


def test_iebus_selfcheck_model_broken():
    addr, script = group_short(606)
    rig, m = simulate(addr, script, 4_000_000, timing="nominal")
    check_run(rig, m, script, addr)
    check_broken(rig.edges(BUS), rig.clk_hz, script, addr)


def test_iebus_selfcheck_null(tmp_path):
    """A firmware that only halts fails: the wire, the outbox, the RTL case."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    addr, script = group_short()
    rig, m = run_fw(addr, script, RTL_CLK_HZ, path=str(null))
    with pytest.raises(AssertionError):
        check_wire(rig.edges(BUS), rig.clk_hz, script, addr)
    with pytest.raises(AssertionError):
        check_outbox(rig.out[0], script, addr)
    case = rtl_case(RTL_CLK_HZ)
    with pytest.raises(AssertionError):
        case["check"](run_case(case, str(null)))
