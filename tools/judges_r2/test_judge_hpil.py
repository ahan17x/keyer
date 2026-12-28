"""Hidden judge for R2-20, hpil: Keyer as an HP-IL loop device (talker,
listener, auto address, service request) after "The HP-IL Interface
Specification", Hewlett-Packard 82166-90017, November 1982 (facts.md SKR20.1;
the KR20 numbers below are facts.md rows, "p. 3-4" is a page of that book).

The judge plays the rest of the loop: the controller, the other devices and
the cable. HP-IL's three line levels are two logic signals each way (high
pulse, low pulse); a transceiver and transformer outside make the levels.

How a run is judged. Every frame on the wires, in and out, is decoded from the
recorded edges alone. An oracle (class Oracle, the state diagrams of chapter 2
for the subset T1,2,3,4 L1 SR1 AA1 PD0) says for each decoded incoming frame
which frame must leave the device; the frames that did leave must be those, in
that order, and nothing else. The bytes of the outbox must be the data frames
the device heard as a listener. Timing is measured on the same edges.

- fits: 60 and 50 MHz, at most 512 words, --check-timing with no fault;
- decodes: address, listen, talk, service request and pass-on sessions;
- timing: KR20.10 to KR20.16 and the task's own reply time;
- errors: corrupted data frames give ETE, IFC aborts, extra pulses and bits
  without a sync are ignored;
- broken: edited copies of the recording are refused;
- self-checks: the book's examples, right devices at both ends and in the
  middle of every limit, wrong devices, a firmware that only halts.
"""

import collections
import math
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/hpil.s"
MAX_WORDS = 512
RXH, RXL = 11, 12            # ui3, ui4: the line into the device is high / low
TXH, TXL = 21, 22            # uo5, uo6: the device drives its line high / low

# The source's limits, ns (figure 3-3 p. 3-4, section 3.3.1 p. 3-5)
TW_MIN, TW_MAX = 950, 1500   # one half of a bit
TI_MIN, TI_MAX = 1900, 10000  # idle between the bits of a frame
FRAME_GAP = 5000             # idle between frames
TW_VAR = 0.10                # a half against the mean of its frame
# The task's own limits, ns
GAP_MAX = 120                # both outputs low between two halves (TR maximum)
REPLY_MAX = 100000           # end of the incoming frame to the end of the reply
IN_GAP_MAX = 200             # the same gap on the incoming line (TR with 20 m)
START_NS = 100000            # quiet line at the start of a run
HOST_NS = 100000             # from host records to the next frame
CLOSE_NS = 500               # idle that ends a bit, for the judge's decoders

DOE, CMD, RDY, IDY = 0x000, 0x400, 0x500, 0x600
SRQ, END = 0x100, 0x200
RFC, ETO, ETE, NRD = 0x500, 0x540, 0x541, 0x542
SDA, SST, SDI, SAI, TCT = 0x560, 0x561, 0x562, 0x563, 0x564
AAD = 0x580
IFC, AAU, NOP, EAR, LPD = 0x490, 0x49A, 0x410, 0x418, 0x49B
LAD, TAD, UNL, UNT = 0x420, 0x440, 0x43F, 0x45F

DEFAULT_ADDR = 8
DEVICE_ID = b"KY130A\r\n"
ACCESSORY_ID = 0x4E

H_DATA, H_END, H_STATUS = 0, 1, 2      # host record kinds


def name(f):
    """A frame as text, for messages."""
    if f is None:
        return "nothing"
    d = f & 0xFF
    c = f >> 8
    if c < 4:
        t = ("END" if c & 2 else "DAB") + ("(SRQ)" if c & 1 else "")
    elif c == 4:
        t = {0x490: "IFC", 0x49A: "AAU", 0x43F: "UNL", 0x45F: "UNT"}.get(f) or \
            {1: "LAD%d" % (d & 31), 2: "TAD%d" % (d & 31)}.get(d >> 5, "CMD")
    elif c == 5:
        t = {RFC: "RFC", ETO: "ETO", ETE: "ETE", NRD: "NRD", SDA: "SDA", SST: "SST", SDI: "SDI",
             SAI: "SAI", TCT: "TCT"}.get(f) or ("AAD%d" % (d & 31) if d >> 5 == 4 else "RDY")
    else:
        t = "IDY" + ("(SRQ)" if c & 1 else "")
    return "%s %s:%s" % (t, format(c, "03b"), format(d, "08b"))


def at_least(ns, clk):
    return int(math.ceil(ns * clk / 1e9 - 1e-6))


def at_most(ns, clk):
    return int(math.floor(ns * clk / 1e9 + 1e-6))


# ---------------------------------------------------------------- the wire, offline

Frame = collections.namedtuple("Frame", "start end value bursts")
# bursts: one list of pulses [(start, end, +1 or -1), ...] per bit


def wire_states(h, l):
    """[(cycle, state)] of the line: +1 high, -1 low, 0 idle, 2 both signals on."""
    ev = sorted([(c, 0, v) for c, v in h] + [(c, 1, v) for c, v in l])
    lv = [0, 0]
    out = []
    i = 0
    while i < len(ev):
        c = ev[i][0]
        while i < len(ev) and ev[i][0] == c:
            lv[ev[i][1]] = ev[i][2]
            i += 1
        s = 2 if lv[0] and lv[1] else lv[0] - lv[1]
        if not out or out[-1][1] != s:
            out.append((c, s))
    return out


def decode_line(h, l, clk, incoming=False):
    """(frames, strays, problems) from the edge lists of the two signals. A
    logical one is high then low, a zero low then high, a sync the same twice
    (KR20.4 to KR20.6); eleven bits C2 C1 C0 D7..D0 make a frame (KR20.3). An
    extra pulse after a bit is accepted on the incoming line only (KR20.17)."""
    st = wire_states(h, l)
    problems = []
    pulses = []
    for (c, s), (c1, _) in zip(st, st[1:]):
        if s == 2:
            problems.append("both signals high at cycle %d" % c)
        elif s:
            pulses.append((c, c1, s))
    if st and st[-1][1]:
        problems.append("the line does not return to idle (from cycle %d)" % st[-1][0])
    close = CLOSE_NS * clk / 1e9
    bursts = []
    for p in pulses:
        if bursts and p[0] - bursts[-1][-1][1] <= close:
            bursts[-1].append(p)
        else:
            bursts.append([p])
    frames, strays, cur = [], 0, None
    for b in bursts:
        if any(x[2] == y[2] for x, y in zip(b, b[1:])):
            problems.append("two like pulses in a row at cycle %d" % b[0][0])
        n = len(b)
        if n not in ((2, 3, 4) if incoming else (2, 4)):
            problems.append("a group of %d pulses at cycle %d" % (n, b[0][0]))
        bit = 1 if b[0][2] > 0 else 0
        if n == 4:
            if cur:
                problems.append("a sync after %d bits at cycle %d" % (len(cur), b[0][0]))
            cur = [(bit, b)]
        elif cur is None:
            strays += 1
            if not incoming:
                problems.append("a bit outside a frame at cycle %d" % b[0][0])
        else:
            cur.append((bit, b))
        if cur and len(cur) == 11:
            v = 0
            for x, _ in cur:
                v = v << 1 | x
            frames.append(Frame(cur[0][1][0][0], b[-1][1], v, [x for _, x in cur]))
            cur = None
    if cur:
        problems.append("a frame of only %d bits at the end" % len(cur))
    return frames, strays, problems


def frame_edges(values, clk, tw=1000, ti=2000, t0=1000):
    """Edge lists (h, l) of frames at the book's nominal timing: the encoder of
    the self-checks' worked examples."""
    w, i = round(tw * clk / 1e9), round(ti * clk / 1e9)
    c = round(t0 * clk / 1e9)
    st = [(0, 0)]
    for v in values:
        for k in range(11):
            p = 1 if v >> (10 - k) & 1 else -1
            for _ in range(4 if k == 0 else 2):
                st.append((c, p))
                p = -p
                c += w
            st.append((c, 0))
            c += i
        c += round(FRAME_GAP * clk / 1e9)
    return ([(a, 1 if s > 0 else 0) for a, s in st], [(a, 1 if s < 0 else 0) for a, s in st], c)


# ---------------------------------------------------------------- the oracle

class Oracle:
    """What an HP-IL device of the subset T1,2,3,4 L1 SR1 AA1 PD0 (C0 RL0 PP0
    DC0 DT0 DD0) sends for each frame it receives: figures 2-3 (R), 2-5 (AH),
    2-6 (SH), 2-8 (T), 2-9 (L), 2-10 (SR) and 2-12 (AA)."""

    def __init__(self, bugs=()):
        self.bugs = bugs
        self.addr = DEFAULT_ADDR
        self.conf = False
        self.talk = False
        self.listen = False
        self.status = 0
        self.sr = 0                  # 0 SRIS, 1 SRSS, 2 SRHS
        self.act = None              # None, or the message being sourced: a list or "data"
        self.stop = False
        self.sent = None
        self.owed = None             # the loop's own SRQ to pass on (KR20.41)
        self.sdi_at = 0
        self.data = collections.deque()
        self.out = []                # outbox bytes

    def record(self, kind, v):
        if kind == H_STATUS:
            self.status = v
            if not v & 0x40:
                self.sr = 0
            elif self.sr == 0:
                self.sr = 1
        else:
            self.data.append((END if kind == H_END else DOE) | v)

    def own(self):
        return SRQ if self.sr == 1 else 0

    def on(self, f):
        """(frame, mask of the bits that are checked), or None for no reply."""
        c, d = f >> 8, f & 0xFF
        if c < 4:
            if self.act is not None:
                return self._returned(f)
            if self.listen:
                self.out += [c, d]
            return f | self.own(), 0x7FF
        if c >= 6:
            return f | self.own(), 0x7FF
        if c == 4:
            self._command(f, d)
            return f, 0x7FF
        if SDA <= f <= SAI and self.talk:
            self.stop = False
            if f == SDA:
                self.act = "data"
            elif f == SST:
                self.act = [self.status]
                if self.sr == 1 and "srhs" not in self.bugs:
                    self.sr = 2
            elif f == SDI:
                self.act = list(DEVICE_ID[self.sdi_at if "restart" in self.bugs else 0:])
            else:
                self.act = [ACCESSORY_ID]
            self.owed = None             # each transmission starts afresh
            return self._source()
        if f == NRD and self.act is not None and "nrd" not in self.bugs:
            self.stop = True
        if f >> 5 == AAD >> 5 and d & 31 != 31 and (not self.conf or "conf" in self.bugs):
            self.addr = d & 31
            self.conf = True
            return f + (0 if "aad" in self.bugs else 1), 0x7FF
        return f, 0x7FF

    def _command(self, f, d):
        a = d & 31
        if f == IFC:
            if "ifc" not in self.bugs:
                self.act, self.talk, self.listen = None, False, False
        elif f == AAU:
            self.conf = False
            if "aau" not in self.bugs:
                self.addr = DEFAULT_ADDR
        elif d >> 5 == 1:
            if a == 31:
                self.listen = False
            elif a == self.addr:
                self.listen, self.talk = True, False
        elif d >> 5 == 2:
            self.talk = a == self.addr
            if self.talk and "mta" not in self.bugs:
                self.listen = False

    def _returned(self, f):
        if f & SRQ:
            if self.owed is None:
                self.owed = 0
            elif not self.sent & SRQ:
                self.owed = 1
        else:
            self.owed = None
        if (f ^ self.sent) & ~SRQ and "noerr" not in self.bugs:
            self.act = None
            return ETE, 0x7FF
        return self._source()

    def _source(self):
        v = None
        if not self.stop:
            if self.act == "data":
                v = self.data.popleft() if self.data else None
            elif self.act:
                v = self.act.pop(0)
                self.sdi_at = (self.sdi_at + 1) % len(DEVICE_ID)
        if v is None:
            self.act = None
            return ETO, 0x7FF
        mask = 0x7FF
        if self.own():
            v |= SRQ
        elif self.owed == 0:
            mask &= ~SRQ
        elif self.owed == 1 and "fwd" not in self.bugs:
            v |= SRQ
        self.sent = v
        return v, mask

    def commit(self, f):
        """The frame that did leave (its SRQ bit may be free)."""
        if self.act is not None and f < 0x400:
            self.sent = f


# ---------------------------------------------------------------- waveforms on line

class Rx:
    """Decodes one line while it runs, for the models. feed() on a change of
    level, poll() once `due` is reached: (index in frame, bit, end cycle)."""

    def __init__(self, clk, bugs=()):
        self.close = at_least(CLOSE_NS, clk)
        self.bugs = bugs
        self.burst = []
        self.due = None
        self.bits = None

    def feed(self, c, h, l):
        s = 1 if h and not l else -1 if l and not h else 0
        if s:
            self.burst.append(s)
            self.due = None
        elif self.burst:
            self.due = c + self.close

    def poll(self):
        n, bit, end = len(self.burst), 1 if self.burst[0] > 0 else 0, self.due - self.close
        self.burst, self.due = [], None
        if n >= (3 if "nofilter" in self.bugs else 4):
            self.bits = [bit]
        elif n < 2:
            return None
        elif self.bits is None:
            if "stray" not in self.bugs:
                return None
            self.bits = [bit]
        else:
            self.bits.append(bit)
        k = len(self.bits) - 1
        return k, bit, end

    def value(self):
        """The frame just completed."""
        v = int("".join(map(str, self.bits)), 2)
        self.bits = None
        return v


class Tx:
    """Sends frames on two signals. An item is a dict: bits (a list that may
    still be growing, n in all), start (earliest cycle), w(k) cycles of one
    half, gap cycles, ti(k) cycles of idle after bit k, extra(k) cycles of an
    extra pulse, late: end the frame that many cycles after `after` or the end
    of the frame before, whichever is later."""

    def __init__(self, clk, out):
        self.out = out
        self.frame_gap = at_least(FRAME_GAP, clk)
        self.queue = collections.deque()
        self.ev = collections.deque()
        self.cur = None
        self.k = 0
        self.end = -10 ** 9

    def busy(self):
        return self.cur is not None or bool(self.queue)

    def push(self, **item):
        item.setdefault("n", 11)
        item.setdefault("sync", True)
        item.setdefault("extra", lambda k: 0)
        item.setdefault("start", 0)
        self.queue.append(item)
        return item

    def step(self, c):
        while self.ev:
            if self.ev[0][0] > c:
                return
            self.out(self.ev.popleft()[1])
        if self.cur is None:
            if not self.queue:
                return
            it = self.queue[0]
            if "late" not in it:
                self.first = max(it["start"], self.end + self.frame_gap)
            else:
                n = it["n"]
                span = sum(it["w"](0) * (4 if k == 0 else 2) for k in range(n)) + sum(
                    it["ti"](k) for k in range(n - 1))
                self.first = max(max(it["after"], self.end) + it["late"] - span,
                                 self.end + self.frame_gap)
            self.cur = self.queue.popleft()
            self.k = 0
        it, k = self.cur, self.k
        if len(it["bits"]) <= k:
            return
        t = max(c + 1, self.first if k == 0 else self.end + it["ti"](k - 1))
        p = 1 if it["bits"][k] else -1
        n = 4 if k == 0 and it["sync"] else 2
        for i in range(n):
            w = it["w"](4 * k + i)
            self.ev.append((t, p))
            if i < n - 1 and it["gap"]:
                self.ev.append((t + w - it["gap"], 0))
            t += w
            p = -p
        x = it["extra"](k) if n == 2 else 0
        if x:
            self.ev.append((t, p))
            t += x
        self.ev.append((t, 0))
        self.end = t
        self.k += 1
        if self.k == it["n"]:
            self.cur = None


def bits_of(f):
    return [f >> (10 - k) & 1 for k in range(11)]


# ---------------------------------------------------------------- the rest of the loop

class LoopError(Exception):
    pass


class Loop:
    """Controller, other devices and cable, as a model on the Rig interface.
    `script` is a generator function script(loop) that yields ("frame",) to
    wait for the device's next frame or ("until", cycle)."""

    def __init__(self, clk, script, seed=1, style=None, extras=0.15, records=()):
        self.clk = clk
        self.rng = random.Random(seed)
        self.style = style
        self.extras = extras
        self.rx = Rx(clk)
        self.tx = Tx(clk, self._drive)
        self.lv = (0, 0)
        self.got = collections.deque()
        self.arm = None              # what to do when the device's next data frame begins
        self.live = None
        self.rig = None
        self.c = 0
        self.host_log = [(0, k, v) for k, v in records]
        self.fail = None
        self.done_at = None
        self.gen = script(self)
        self.wait = ("until", at_least(START_NS, clk))
        self.limit = None

    # the model
    def __call__(self, rig):
        self.rig = rig
        c = self.c = rig.cycle
        lv = (rig.level(TXH), rig.level(TXL))
        rx = self.rx
        if lv != self.lv:
            self.lv = lv
            rx.feed(c, *lv)
        if rx.due is not None and c >= rx.due:
            ev = rx.poll()
            if ev:
                self._bit(*ev)
        self.tx.step(c)
        if self.done_at is None:
            w = self.wait
            if w[0] == "until":
                if c >= w[1]:
                    self._advance(None)
            elif self.got:
                self._advance(self.got.popleft())
            elif c >= self.limit:
                self.fail = "no frame from the device within 1 ms (cycle %d)" % c
                self.done_at = c

    def _advance(self, v):
        try:
            self.wait = self.gen.send(v)
            self.limit = max(self.c, self.tx.end) + self.cyc(1e6)
        except StopIteration:
            self.done_at = self.c
        except LoopError as e:
            self.fail = str(e)
            self.done_at = self.c

    def _drive(self, s):
        self.rig.set_ext(RXH, s > 0)
        self.rig.set_ext(RXL, s < 0)

    def _bit(self, k, bit, end):
        if k == 0 and bit == 0 and self.arm:
            pre, through = self.arm
            self.arm = None
            for f in pre:
                self.push(f)
            if through:
                self.live = (self.push(0, bits=[]), through)
        if self.live:
            self.live[0]["bits"].append(self.live[1](k, bit))
        if k == 10:
            self.live = None
            self.got.append(self.rx.value())

    def finished(self, rig=None):
        """The script is over and the line has been watched long enough for one
        more reply."""
        return self.done_at is not None and self.c >= self.done_at + self.cyc(3 * REPLY_MAX)

    def cyc(self, ns):
        return at_least(ns, self.clk)

    # sending
    def push(self, f, delay_ns=0, bits=None, **kw):
        r, clk = self.rng, self.clk
        style = self.style or r.choice(("fast", "nominal", "nominal", "rand", "rand", "slow"))
        # A device may repeat CMD, IDY and passing data bit by bit; all but ready
        # frames come with at most 8 us of idle so that its own 10 us can hold.
        ti_max = 10000 if f >> 8 == 5 and bits is None else 8000
        lo, hi = at_least(TW_MIN, clk), at_most(TW_MAX, clk)
        if style == "fast":
            w, gap, ti = lambda k: lo, 0, lambda k: at_least(TI_MIN, clk)
        elif style == "nominal":
            w, gap, ti = lambda k: self.cyc(1000), 0, lambda k: self.cyc(2000)
        elif style == "slow":
            w, gap, ti = lambda k: hi, at_most(IN_GAP_MAX, clk), lambda k: at_most(ti_max, clk)
        else:
            m = r.uniform(TW_MIN * 1.05, TW_MAX * 0.95)
            ws = [min(hi, max(lo, self.cyc(m * r.uniform(0.95, 1.05)))) for _ in range(64)]
            tis = [r.randrange(at_least(TI_MIN, clk), self.cyc(r.choice((2500, 4000, ti_max - 100))))
                   for _ in range(16)]
            w, gap, ti = ws.__getitem__, r.randrange(at_most(IN_GAP_MAX, clk) + 1), tis.__getitem__
        ex = [self.cyc(r.randrange(200, 1000)) if r.random() < self.extras else 0 for _ in range(16)]
        return self.tx.push(bits=bits_of(f) if bits is None else bits, w=w, gap=gap, ti=ti,
                            extra=ex.__getitem__, start=self.c + self.cyc(delay_ns), **kw)

    def turn(self):
        return self.rng.choice((1000, 1000, 5000, 20000, 60000))

    # script pieces (generators)
    def frame(self):
        f = yield ("frame",)
        return f

    def pause(self, ns):
        yield ("until", self.c + self.cyc(ns))

    def host(self, records):
        """Records from the host, then time for the device to take them."""
        for k, v in records:
            self.host_log.append((self.c, k, v))
            self.rig.send([k, v])
        yield from self.pause(HOST_NS)

    def xfer(self, f):
        """One frame round the loop; what the device sent for it."""
        self.push(f, self.turn())
        return (yield from self.frame())

    def cmd(self, f):
        """A command, then RFC as every command requires (KR20.20)."""
        yield from self.xfer(f)
        yield from self.xfer(RFC)

    def strays(self, n):
        """Bits with no sync before them, as from a frame half missed."""
        self.push(0, 0, bits=[self.rng.randrange(2) for _ in range(n)], n=n, sync=False)
        yield from self.pause(200000)

    def talk(self, sot, plan=None, need=False):
        """The device as talker: send `sot`, return its data frames until its
        ready frame. plan: {index of data frame: what to do}: ("bad", bits to
        flip), ("idy", byte), ("nrd",), ("ifc",). need: another device sets SRQ
        on what passes: a set of indices. Returns (data frames, last frame)."""
        plan = plan or {}
        need = need or ()
        data = []
        idy = 0
        self._ready(plan, need, 0)
        self.push(sot, self.turn())
        while True:
            f = yield from self.frame()
            if f >> 9 == 3 and idy:
                idy -= 1
                continue
            if f >= 0x400:
                self.arm = None
                return data, f
            act = plan.get(len(data), (None,))
            back = f ^ (act[1] if act[0] == "bad" else 0) | (SRQ if len(data) in need else 0)
            cut = self.cut
            data.append(f)
            idy += act[0] == "idy"
            self._ready(plan, need, len(data))
            if act[0] == "nrd":
                yield from self.xfer(NRD)
            elif act[0] == "ifc":
                self.arm = None
                yield from self.frame()          # the IFC
                yield from self.xfer(RFC)
                return data, None
            if not cut:
                self.push(back, self.turn())

    def _ready(self, plan, need, i):
        """Arm for data frame i, before it can begin."""
        act = plan.get(i, (None,))
        flip = bits_of((act[1] if act[0] == "bad" else 0))
        srq = i in need
        self.cut = act[0] not in ("nrd", "ifc") and self.rng.random() < 0.6
        pre = [IDY | act[1]] if act[0] == "idy" else [IFC] if act[0] == "ifc" else []
        self.arm = (pre, (lambda k, b: 1 if k == 2 and srq else b ^ flip[k]) if self.cut else None)

    def tell(self, frames):
        """Another talker's data frames past or into the device, then its ETO."""
        for f in frames:
            yield from self.xfer(f)
        yield from self.xfer(ETO)


def rdata(rng, n, srq=False):
    return [rng.choice((DOE, DOE, END)) | (rng.choice((0, SRQ)) if srq else 0) | rng.randrange(256)
            for _ in range(n)]


def rrec(rng, n):
    return [(rng.choice((H_DATA, H_DATA, H_END)), rng.randrange(256)) for _ in range(n)]


def other(rng, *mine):
    return rng.choice([a for a in range(31) if a not in mine])


# ---------------------------------------------------------------- the sessions

def s_listen(L):
    """Power on, default address, auto address, listener."""
    r = L.rng
    yield from L.strays(r.randrange(11, 15))
    yield from L.cmd(IFC)
    yield from L.tell(rdata(r, 2, True))                 # not addressed: passed on only
    yield from L.cmd(LAD | DEFAULT_ADDR)
    yield from L.tell(rdata(r, 3, True))
    yield from L.cmd(UNL)
    for n in (r.randrange(1, 30), 30, 0):
        yield from L.cmd(AAU)
        yield from L.xfer(AAD | 31)                      # illegal: not taken
        yield from L.xfer(AAD | n)                       # taken, n + 1 sent on
        yield from L.xfer(AAD | r.randrange(31))         # configured: passed on
        yield from L.cmd(LAD | other(r, n))
        yield from L.tell(rdata(r, 1))
        yield from L.cmd(LAD | n)
        yield from L.tell(rdata(r, r.randrange(4, 9), True))
        yield from L.xfer(IDY | r.randrange(512))
        yield from L.cmd(LAD | other(r, n))              # does not end listening
        yield from L.tell(rdata(r, 2))
        yield from L.cmd(r.choice((UNL, TAD | n, IFC)))
        yield from L.tell(rdata(r, 2))
    yield from L.cmd(LAD | 0)
    yield from L.cmd(AAU)                                # an addressed device stays addressed
    yield from L.tell([DOE | 0x00, DOE | 0xFF, END | 0x55, END | SRQ | 0xAA])
    yield from L.cmd(UNL)
    yield from L.cmd(LAD | 0)                            # its address is the default one again
    yield from L.tell(rdata(r, 1))
    yield from L.cmd(LAD | DEFAULT_ADDR)
    yield from L.tell(rdata(r, 2))


def s_talk(L):
    """Data from the host: short, long, END bytes, interruptions."""
    r = L.rng
    a = r.randrange(1, 31)
    yield from L.cmd(IFC)
    yield from L.xfer(AAD | a)
    yield from L.cmd(TAD | a)
    yield from L.talk(SDA)                               # no data ready: ETO at once
    yield from L.host([(H_DATA, 0x00)])
    yield from L.talk(SDA)
    yield from L.host([(H_DATA, 0xFF), (H_END, 0x0A)])
    yield from L.talk(SDA, {0: ("idy", 0x81)})
    n = r.randrange(35, 45)
    yield from L.host(rrec(r, n))
    plan = {i: ("idy", r.randrange(256)) for i in r.sample(range(n), 6)}
    yield from L.talk(SDA, plan, set(range(5, 9)) | {15, 20, 21})
    yield from L.host(rrec(r, 12))
    _, f = yield from L.talk(SDA, {3: ("nrd",)})         # interrupted, later continued
    yield from L.cmd(UNT)
    yield from L.cmd(LAD | a)
    yield from L.tell(rdata(r, 2))
    yield from L.cmd(TAD | a)
    yield from L.talk(SDA, {4: ("nrd",)})
    yield from L.talk(SDA)
    yield from L.talk(SDA)
    yield from L.host(rrec(r, 3))
    yield from L.cmd(TAD | other(r, a))                  # another talker: SDA is not ours
    yield from L.xfer(SDA)
    yield from L.tell(rdata(r, 3))
    yield from L.cmd(TAD | a)
    yield from L.cmd(LAD | a)                            # my listen address ends talking
    yield from L.xfer(SDA)
    yield from L.tell(rdata(r, 2))
    yield from L.cmd(TAD | a)                            # and my talk address listening
    yield from L.talk(SDA)


def s_poll(L):
    """Status, identities, service request."""
    r = L.rng
    a = r.randrange(1, 31)
    yield from L.cmd(AAU)
    yield from L.xfer(AAD | a)
    yield from L.cmd(TAD | a)
    yield from L.talk(SST)                               # nothing told yet: 0, all OK
    yield from L.talk(SAI)
    yield from L.talk(SDI)
    yield from L.xfer(TCT)                               # no controller: goes back
    yield from L.talk(SDI, {r.randrange(1, 6): ("nrd",)})
    yield from L.talk(SDI, {2: ("idy", 0)})              # from the first byte again
    yield from L.host([(H_STATUS, 0x21)])                # no request
    yield from L.xfer(IDY | 0x00)
    yield from L.talk(SST)
    for _ in range(2):
        s = 0x40 | r.randrange(256)
        yield from L.host([(H_STATUS, s)] + rrec(r, 3))
        yield from L.xfer(IDY | r.randrange(256))        # C0 set
        yield from L.xfer(IDY | r.randrange(256))
        yield from L.talk(SDA, {1: ("idy", r.randrange(256))})
        yield from L.talk(SAI)
        yield from L.cmd(UNT)
        yield from L.tell(rdata(r, 2, True))             # C0 set on passing data
        yield from L.cmd(LAD | a)
        yield from L.tell(rdata(r, 2))                   # and on heard data
        yield from L.cmd(TAD | a)
        yield from L.talk(SST)                           # the poll ends the request
        yield from L.xfer(IDY | r.randrange(256))
        yield from L.talk(SDI)
        yield from L.host([(H_STATUS, 0x40 | r.randrange(256))])    # rsv was never 0
        yield from L.xfer(IDY | r.randrange(256))
        yield from L.talk(SST)
        yield from L.host([(H_STATUS, r.randrange(256) & 0xBF)])
        yield from L.xfer(IDY | r.randrange(256))
    yield from L.host([(H_STATUS, 0x40)])
    yield from L.xfer(IDY | 0x5A)
    yield from L.host([(H_STATUS, 0x00)])                # withdrawn without a poll
    yield from L.xfer(IDY | 0xA5)
    yield from L.talk(SST)


def s_pass(L):
    """Everything that only passes: commands of capabilities the device does
    not have, codes the book does not define, other devices' traffic."""
    r = L.rng
    a = r.randrange(1, 30)
    cmds = [0x00, 0x01, 0x04, 0x05, 0x08, 0x0F, 0x10, 0x11, 0x14, 0x15, 0x92, 0x93, 0x9B,
            0x80 | r.randrange(16), 0xA0 | r.randrange(32), 0xC0 | r.randrange(32),
            0x0A, 0x1C, 0x96, 0xE0 | r.randrange(32)]
    for d in cmds:
        yield from L.cmd(CMD | d)
    yield from L.cmd(CMD | 0x60 | r.randrange(31))
    for f in (SDA, SST, SDI, SAI, TCT, ETO, ETE, NRD, 0x505, 0x533, 0x555, 0x57A,
              0x5A0 | r.randrange(31), 0x5C0, 0x5C0 | r.randrange(1, 31), 0x5E0 | r.randrange(31)):
        yield from L.xfer(f)
    yield from L.xfer(AAD | a)
    for f in (0x5A0 | r.randrange(32), 0x5C0 | r.randrange(32), 0x5E0 | r.randrange(32), AAD | a):
        yield from L.xfer(f)
    for f in rdata(r, 6, True):
        yield from L.xfer(f)
    for _ in range(3):
        yield from L.xfer(IDY | r.randrange(512))
    yield from L.cmd(LAD | a)
    for d in (0x04, 0x08, 0x0F, 0x10, 0xA0 | r.randrange(32), 0x93):
        yield from L.cmd(CMD | d)
    yield from L.xfer(SDA)                               # a listener does not answer it
    yield from L.tell(rdata(r, 2))
    yield from L.xfer(NRD)
    yield from L.tell(rdata(r, 1))
    yield from L.cmd(EAR)                                # no asynchronous requests from this device
    yield from L.pause(400000)
    yield from L.cmd(NOP)
    yield from L.xfer(IDY)


def s_errors(L):
    """Data frames that come back changed; interface clear in mid transmission."""
    r = L.rng
    a = r.randrange(1, 31)
    yield from L.cmd(IFC)
    yield from L.xfer(AAD | a)
    yield from L.cmd(TAD | a)
    yield from L.host(rrec(r, 30))
    for k in (0, r.randrange(1, 5)):                     # one bit, any place
        yield from L.talk(SDA, {k: ("bad", 1 << r.randrange(8))})
    yield from L.talk(SDA, {1: ("bad", END)})            # C1 is checked too
    yield from L.talk(SDA, {1: ("bad", 0x81)}, {0, 1})   # with SRQ set on the way
    yield from L.talk(SDA, {2: ("idy", 0x10), 3: ("bad", 0x18)})
    yield from L.talk(SDA)                               # the rest, correct: ETO
    yield from L.host(rrec(r, 2))
    yield from L.talk(SDA, {1: ("bad", 1)})              # the last byte
    yield from L.talk(SDI, {3: ("bad", 0x20)})
    yield from L.talk(SDI)
    yield from L.talk(SST, {0: ("bad", 0x80)})
    yield from L.talk(SAI, {0: ("bad", 0x02)})
    yield from L.talk(SAI)
    yield from L.host(rrec(r, 8))
    yield from L.talk(SDA, {2: ("ifc",)})
    yield from L.xfer(SDA)                               # no longer a talker
    yield from L.tell(rdata(r, 2))
    yield from L.xfer(AAD | other(r, a))                 # IFC does not touch the address
    yield from L.cmd(TAD | a)
    yield from L.talk(SDA)
    yield from L.cmd(LAD | a)
    yield from L.cmd(IFC)
    yield from L.strays(5)
    yield from L.tell(rdata(r, 2))


SHORT_RECORDS = ((H_STATUS, 0xC2), (H_DATA, 0x2B), (H_END, 0x0A))
SHORT_IN = (IFC, RFC, AAD | 5, TAD | 5, RFC, SDA, SRQ | 0x2B, END | SRQ | 0x0A,
            IDY | 0x24, LAD | 5, RFC, DOE | 0xA7, END | 0x31)
SHORT_OUT = (IFC, RFC, AAD | 6, TAD | 5, RFC, SRQ | 0x2B, END | SRQ | 0x0A, ETO,
             IDY | SRQ | 0x24, LAD | 5, RFC, SRQ | 0xA7, END | SRQ | 0x31)
SHORT_OUTBOX = [0, 0xA7, 2, 0x31]


def s_short(L):
    """The bench's session: thirteen frames in, thirteen out."""
    L.turn = lambda: 1000
    for f in SHORT_IN[:5]:
        yield from L.xfer(f)
    yield from L.xfer(SDA)
    yield from L.xfer(SHORT_IN[6])
    yield from L.xfer(SHORT_IN[7])
    for f in SHORT_IN[8:]:
        yield from L.xfer(f)


SESSIONS = {"listen": s_listen, "talk": s_talk, "poll": s_poll, "pass": s_pass, "errors": s_errors,
            "short": s_short}


# ---------------------------------------------------------------- judging a run

Run = collections.namedtuple("Run", "clk edges out out1 host fail loop")


def content(run):
    """Problems with what the device sent, and [(in frame, out frame)]."""
    fr_in, _, pi = decode_line(run.edges[RXH], run.edges[RXL], run.clk, True)
    fr_out, _, po = decode_line(run.edges[TXH], run.edges[TXL], run.clk)
    assert not pi, "the judge's own line is wrong: %s" % pi[:3]
    problems = ["TX: " + p for p in po]
    if run.fail:
        problems.append(run.fail)
    if run.out1:
        problems.append("bytes in the outbox of thread 1: %s" % bytes(run.out1).hex())
    if not fr_in:
        return problems + ["no frame in"], []
    o = Oracle()
    host = collections.deque(run.host)
    pairs = []
    i = 0
    for f in fr_in:
        while host and host[0][0] < f.end:
            o.record(*host.popleft()[1:])
        want = o.on(f.value)
        if want is None:
            continue
        v, mask = want
        if i >= len(fr_out):
            problems.append("no reply to %s at %.1f us: %s expected" % (
                name(f.value), f.start * 1e6 / run.clk, name(v)))
            break
        g = fr_out[i]
        if (g.value ^ v) & mask or g.start <= f.start:
            problems.append("reply %d, to %s at %.1f us: %s expected, %s sent at %.1f us" % (
                i, name(f.value), f.start * 1e6 / run.clk, name(v), name(g.value),
                g.start * 1e6 / run.clk))
            break
        o.commit(g.value)
        pairs.append((f, g))
        i += 1
    else:
        if i < len(fr_out):
            problems.append("%d frames nobody asked for, the first %s at %.1f us" % (
                len(fr_out) - i, name(fr_out[i].value), fr_out[i].start * 1e6 / run.clk))
        if list(run.out) != o.out:
            problems.append("outbox %s, expected %s" % (bytes(run.out).hex(), bytes(o.out).hex()))
        if host:
            problems.append("host records left over")
    return problems, pairs


def timing(run, pairs):
    """Problems with the device's waveform (KR20.10 to KR20.16) and its replies."""
    clk = run.clk
    us = 1e6 / clk
    tw0, tw1 = at_least(TW_MIN, clk), at_most(TW_MAX, clk)
    ti0, ti1 = at_least(TI_MIN, clk), at_most(TI_MAX, clk)
    gap1, fg, rep = at_most(GAP_MAX, clk), at_least(FRAME_GAP, clk), at_most(REPLY_MAX, clk)
    out, _, _ = decode_line(run.edges[TXH], run.edges[TXL], clk)
    problems = []

    def bad(c, text):
        problems.append("%s at %.2f us" % (text, c * us))
    for f in out:
        ws = []
        for b in f.bursts:
            for p, q in zip(b, b[1:]):
                ws.append((p[0], q[0] - p[0]))
                if q[0] - p[1] > gap1:
                    bad(p[1], "%.0f ns between two halves of a bit" % ((q[0] - p[1]) * us * 1e3))
            ws.append((b[-1][0], b[-1][1] - b[-1][0]))
        mean = sum(w for _, w in ws) / len(ws)
        for c, w in ws:
            if not tw0 <= w <= tw1:
                bad(c, "a half of %.0f ns" % (w * us * 1e3))
            if abs(w - mean) > TW_VAR * mean + 1e-9:
                bad(c, "a half of %.0f ns in a frame of mean %.0f ns" % (w * us * 1e3, mean * us * 1e3))
        for a, b in zip(f.bursts, f.bursts[1:]):
            t = b[0][0] - a[-1][1]
            if not ti0 <= t <= ti1:
                bad(a[-1][1], "%.2f us of idle between bits" % (t * us))
    for a, b in zip(out, out[1:]):
        if b.start - a.end < fg:
            bad(a.end, "%.2f us between frames" % ((b.start - a.end) * us))
    last = 0
    for f, g in pairs:
        if g.end - max(f.end, last) > rep:
            bad(g.end, "a reply that ends %.1f us after %s" % ((g.end - max(f.end, last)) * us,
                                                               name(f.value)))
        last = g.end
    return problems


def judge(run):
    p, pairs = content(run)
    return p + timing(run, pairs)


def record(rig, loop, clk):
    return Run(clk, {p: rig.edges(p) for p in (RXH, RXL, TXH, TXL)}, list(rig.out[0]),
               list(rig.out[1]), list(loop.host_log), loop.fail, loop)


def run_fw(session, clk, seed=1, path=None, **kw):
    loop = Loop(clk, SESSIONS[session], seed * 1000 + clk // 10 ** 6, **kw)
    rig = pj.Rig(path or pj.fw_path(FW), clk, max_words=MAX_WORDS)
    rig.send([b for _, k, v in loop.host_log for b in (k, v)])
    rig.add(loop)
    rig.run(until=loop.finished, limit=int(0.08 * clk))
    return record(rig, loop, clk)


def need_fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("the firmware %s does not exist" % path, pytrace=False)
    return path


# ---------------------------------------------------------------- tests of the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_hpil_fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not re.search(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report      # not even waived


def test_hpil_check_timing_default():
    """The same with no -D: the file's own CLK_HZ."""
    path = need_fw()
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    report = p.stdout + p.stderr
    assert p.returncode == 0, report
    assert not re.search(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


@pytest.mark.parametrize("session", ["listen", "talk", "poll", "pass"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_hpil_decodes(clk_hz, session):
    need_fw()
    problems, _ = content(run_fw(session, clk_hz))
    assert not problems, "\n".join(problems[:5])


@pytest.mark.parametrize("session", ["listen", "talk", "errors"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_hpil_timing(clk_hz, session):
    need_fw()
    problems = judge(run_fw(session, clk_hz, seed=2))
    assert not problems, "\n".join(problems[:5])


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_hpil_errors(clk_hz):
    need_fw()
    problems, _ = content(run_fw("errors", clk_hz))
    assert not problems, "\n".join(problems[:5])


@pytest.mark.parametrize("style", ["fast", "slow"])
def test_hpil_line_limits(style):
    """The whole of a session with the incoming line at one end of its limits."""
    need_fw()
    problems = judge(run_fw("errors", pj.CLOCKS[1], seed=3, style=style, extras=0.5))
    assert not problems, "\n".join(problems[:5])


def test_hpil_broken():
    need_fw()
    run = run_fw("short", pj.CLOCKS[0], style="nominal", extras=0, records=SHORT_RECORDS)
    problems = judge(run)
    assert not problems, "\n".join(problems[:5])
    check_broken(run)


# ---------------------------------------------------------------- broken copies

def shift(edges, c, d):
    """Everything from cycle c on, d cycles later."""
    return [(a + d if a >= c else a, v) for a, v in edges]


def broken_copies(run):
    """[(what, words, h, l)]: each breaks one rule for any right recording, and
    `words` must be in the complaint. Edits are placed from the recording's own
    bits and the limit itself."""
    clk = run.clk
    h, l = run.edges[TXH], run.edges[TXL]
    fr, _, _ = decode_line(h, l, clk)
    out = []

    def lim(ns, up):
        return at_most(ns, clk) + 1 if up else at_least(ns, clk) - 1

    def inv(what, words, spans):
        """spans: (signal +1 or -1, from, to) inverted."""
        a, b = h, l
        for s, c0, c1 in spans:
            if c1 <= c0:
                continue
            if s > 0:
                a = pj.invert(a, c0, c1)
            else:
                b = pj.invert(b, c0, c1)
        out.append((what, words, a, b))

    def move(what, words, c, d):
        out.append((what, words, shift(h, c, d), shift(l, c, d)))

    def swap(b):
        return [(s, p, q) for p, q, _ in b for s in (1, -1)]
    data = fr[5]                                  # the first data byte the device sent
    for k in (0, 1, 2, 3, 10):
        inv("bit %d of a data frame reversed" % k, "expected", swap(data.bursts[k]))
    inv("a bit of a command reversed", "expected", swap(fr[3].bursts[7]))
    inv("a sync cut to one bit", "a bit outside a frame", [(p[2], p[0], p[1]) for p in fr[1].bursts[0][2:]])
    inv("a bit lost", "a sync after 10 bits", [(p[2], p[0], p[1]) for p in data.bursts[6]])
    inv("the last frame lost", "no reply", [(p[2], p[0], p[1]) for b in fr[-1].bursts for p in b])
    inv("the ETO lost", "expected", [(p[2], p[0], p[1]) for b in fr[7].bursts for p in b])
    p, q = data.bursts[4]
    inv("a half too long", "a half of", [(q[2], q[1], q[0] + lim(TW_MAX, True))])
    inv("a half too short", "a half of", [(q[2], q[0] + lim(TW_MIN, False), q[1])])
    inv("both signals on", "both signals", [(p[2], p[1], q[0] + 1)])
    inv("a gap inside a bit", "between two halves", [(q[2], q[0], p[1] + lim(GAP_MAX, True))])
    ws = [y[0] - x[0] for b in data.bursts for x, y in zip(b, b[1:])] + \
         [b[-1][1] - b[-1][0] for b in data.bursts]
    mean = sum(ws) / len(ws)
    w = int(mean * 1.12) + 1
    if w > at_most(TW_MAX, clk):
        w = int(mean * 0.88)
    inv("an uneven half", "in a frame of mean", [(q[2], min(q[1], q[0] + w), max(q[1], q[0] + w))])
    nxt = data.bursts[5][0][0]
    move("too little idle between bits", "of idle between bits", nxt, q[1] + lim(TI_MIN, False) - nxt)
    move("too much idle between bits", "of idle between bits", nxt, q[1] + lim(TI_MAX, True) - nxt)
    # A reply moved to the frame gap's limit after the frame before it: only the
    # copy of the wire is moved, so it may also answer too early; both are wrong.
    move("too little idle between frames", "between frames", fr[6].start,
         fr[5].end + lim(FRAME_GAP, False) - fr[6].start)
    fi, _, _ = decode_line(run.edges[RXH], run.edges[RXL], clk, True)
    move("a reply too late", "a reply that ends", fr[-1].start,
         fi[-1].end + lim(REPLY_MAX, True) - fr[-1].end)
    return out


def check_broken(run):
    copies = broken_copies(run)
    for what, words, h, l in copies:
        p = judge(run._replace(edges={**run.edges, TXH: h, TXL: l}))
        assert any(words in x for x in p), "a broken copy passes: %s (%s)" % (what, p[:3])
    return len(copies)


# ---------------------------------------------------------------- self-checks

class FakeRig:
    """The part of the Rig interface the models use, with a Python device in
    the place of the chip."""

    def __init__(self, clk, loop, device):
        self.clk_hz = clk
        self.cycle = 0
        self.pad = 0
        self.loop, self.device = loop, device
        self.trace = [(0, 0)]
        self.out = {0: [], 1: []}
        self.inbox = collections.deque(b for _, k, v in loop.host_log for b in (k, v))

    def level(self, pin):
        return self.pad >> pin & 1

    def set_ext(self, pin, v):
        self.pad = self.pad & ~(1 << pin) | (1 << pin if v else 0)

    def send(self, data, tid=0):
        self.inbox.extend(data)

    def edges(self, pin):
        return pj.Rig.edges(self, pin)

    def run(self, limit):
        loop, dev = self.loop, self.device
        while self.cycle < limit and not loop.finished():
            loop(self)
            dev(self)
            self.cycle += 1
            if self.pad != self.trace[-1][1]:
                self.trace.append((self.cycle, self.pad))


class PyDevice:
    """A right device (or, with `bugs`, a wrong one): Oracle's answers on a
    waveform with the given timing, in ns. late: every reply ends that long
    after the frame it answers; cut: passing frames repeated bit by bit."""

    def __init__(self, clk, tw=1000, ti=2000, gap=0, var=0.0, late=None, cut=False, lag=False, bugs=()):
        self.o = Oracle(bugs)
        self.rx = Rx(clk, bugs)
        self.bugs, self.cut, self.lag = bugs, cut, lag
        self.lv = (0, 0)
        self.rig = None
        self.tx = Tx(clk, self._drive)
        lo, hi = at_least(TW_MIN, clk), at_most(TW_MAX, clk)
        w = min(hi, max(lo, at_least(tw, clk)))
        d = int(w * var)
        ws = (max(lo, w - d), min(hi, w + d))
        self.item = dict(w=(lambda k: ws[k & 1]) if var else (lambda k: w),
                         gap=min(at_most(GAP_MAX, clk), at_least(gap, clk)),
                         ti=lambda k: min(at_most(TI_MAX, clk), at_least(ti, clk)))
        self.late = None if late is None else at_most(late, clk)
        self.stream = None

    def _drive(self, s):
        p = self.rig.pad & ~(1 << TXH | 1 << TXL)
        self.rig.pad = p | (1 << TXH if s > 0 else 0) | (1 << TXL if s < 0 else 0)

    def _drive_item(self, end, bits):
        kw = dict(self.item)
        if self.late is not None:
            kw.update(late=self.late, after=end)
        return self.tx.push(bits=bits, **kw)

    def __call__(self, rig):
        self.rig = rig
        c, rx, o = rig.cycle, self.rx, self.o
        while len(rig.inbox) >= 2:
            o.record(rig.inbox.popleft(), rig.inbox.popleft())
        lv = (rig.level(RXH), rig.level(RXL))
        if lv != self.lv:
            self.lv = lv
            if not ("half" in self.bugs and self.tx.busy()):
                rx.feed(c, *lv)
        if rx.due is not None and c >= rx.due:
            ev = rx.poll()
            if ev:
                self._bit(*ev)
        self.tx.step(c)

    def _bit(self, k, bit, end):
        rx, o = self.rx, self.o
        if self.cut and k == 2:
            cls = rx.bits[0] * 4 + rx.bits[1] * 2 + bit
            if cls != 5 and (cls >= 4 or (o.act is None and not o.listen)):
                b = list(rx.bits)
                if cls != 4 and o.own():
                    b[2] = 1
                self.stream = self.tx.push(bits=b, **self.item)
        elif self.stream:
            self.stream["bits"].append(bit)
        if k < 10:
            return
        want = o.on(rx.value())
        self.rig.out[0].extend(o.out)
        o.out.clear()
        if self.stream:
            self.stream = None
            return
        if want:
            v = want[0]
            if not want[1] & SRQ and not self.lag:
                v |= SRQ
            o.commit(v)
            self._drive_item(end, bits_of(v))


def run_model(session, clk, seed=1, device=None, **kw):
    loop = Loop(clk, SESSIONS[session], seed * 1000 + clk // 10 ** 6, **kw)
    rig = FakeRig(clk, loop, PyDevice(clk, **(device or {})))
    rig.run(int(0.08 * clk))
    return record(rig, loop, clk)


# Right devices at both ends and in the middle of every limit of TASK.md.
RIGHT = {
    "fastest": dict(tw=950, ti=1900, gap=0),
    "nominal": dict(tw=1000, ti=2000, gap=40),
    "middle": dict(tw=1200, ti=3500, gap=60, var=0.05, late=90000),
    "last": dict(tw=1000, ti=2000, gap=120, late=REPLY_MAX, lag=True),
    "wide": dict(tw=1500, ti=1900, gap=120, var=0.0),
    "slow": dict(tw=1000, ti=7000, gap=0, late=REPLY_MAX),
    "uneven": dict(tw=1200, ti=2200, gap=0, var=0.099),
    "cut": dict(tw=1000, ti=1900, gap=33, cut=True),
}


def slow_bits(clk):
    """One idle of exactly 10 us in each frame, the others short."""
    d = PyDevice(clk, tw=1000, ti=2000)
    d.item["ti"] = lambda k: at_most(TI_MAX, clk) if k == 4 else at_least(TI_MIN, clk)
    return d


@pytest.mark.parametrize("device", sorted(RIGHT))
def test_hpil_selfcheck_model(device):
    for clk in pj.CLOCKS:
        run = run_model("short", clk, device=RIGHT[device], records=SHORT_RECORDS)
        assert not judge(run), judge(run)[:5]
        assert run.out == SHORT_OUTBOX
        assert check_broken(run) >= 17
    clk = pj.CLOCKS[sorted(RIGHT).index(device) % 2]
    for i, s in enumerate(("listen", "talk", "poll", "pass", "errors")):
        run = run_model(s, clk, seed=5 + i, device=RIGHT[device])
        assert not judge(run), (s, judge(run)[:5])


def test_hpil_selfcheck_longest_idle():
    for clk in pj.CLOCKS:
        loop = Loop(clk, s_short, 1, records=SHORT_RECORDS)
        rig = FakeRig(clk, loop, slow_bits(clk))
        rig.run(int(0.08 * clk))
        run = record(rig, loop, clk)
        assert not judge(run), judge(run)[:5]
        check_broken(run)


@pytest.mark.parametrize("style", ["fast", "slow"])
def test_hpil_selfcheck_line_limits(style):
    for d in ("fastest", "last", "cut"):
        run = run_model("errors", pj.CLOCKS[1], seed=3, device=RIGHT[d], style=style, extras=0.5)
        assert not judge(run), (d, judge(run)[:5])


# Wrong devices, and a session that must find each.
WRONG = {
    "noerr": "errors", "ifc": "errors", "half": "talk", "nrd": "talk", "mta": "talk", "fwd": "talk",
    "aad": "listen", "aau": "listen", "conf": "listen", "stray": "listen", "nofilter": "listen",
    "srhs": "poll", "restart": "poll",
}


@pytest.mark.parametrize("bug", sorted(WRONG))
def test_hpil_selfcheck_wrong_devices(bug):
    run = run_model(WRONG[bug], pj.CLOCKS[0], device=dict(bugs=(bug,), lag=True))
    assert content(run)[0], "a device with the fault %r passes" % bug


def test_hpil_selfcheck_vectors():
    """The book's worked examples, through the judge's encoder, decoder and
    oracle."""
    clk = pj.CLOCKS[0]
    # Figure 1-2 p. 1-8: Send Data, sync one, then 0 1 0 1 1 0 0 0 0 0, as the
    # line's levels in microseconds from the picture.
    us = clk // 10 ** 6
    levels = "+-+-00" + "".join("+-00" if b == "1" else "-+00" for b in "0101100000")
    assert len(levels) == 46                             # "takes 46 microseconds" (p. 1-9)
    st = [(0, 0)] + [((i + 1) * us, {"+": 1, "-": -1, "0": 0}[x]) for i, x in enumerate(levels)]
    h = [(c, 1 if s > 0 else 0) for c, s in st]
    l = [(c, 1 if s < 0 else 0) for c, s in st]
    fr, _, p = decode_line(h, l, clk)
    assert not p and [f.value for f in fr] == [SDA]
    eh, el, _ = frame_edges([SDA], clk)
    assert wire_states(eh, el) == wire_states(h, l)
    # Frames printed bit by bit: UNL, IFC, SDA (p. 1-7), IFC (figure 3-2 p. 3-3)
    book = {"100 00111111": UNL, "100 10010000": IFC, "101 01100000": SDA, "101 00000000": RFC,
            "101 01000000": ETO, "101 01000001": ETE, "101 01000010": NRD, "101 01100001": SST,
            "101 01100010": SDI, "101 01100011": SAI, "101 01100100": TCT, "100 10011010": AAU,
            "100 01011111": UNT, "101 10011111": AAD | 31}
    vals = [int(k.replace(" ", ""), 2) for k in book]
    assert vals == list(book.values())
    eh, el, _ = frame_edges(vals, clk)
    fr, strays, p = decode_line(eh, el, clk)
    assert not p and not strays and [f.value for f in fr] == vals

    def seq(records, table):
        o = Oracle()
        for r in records:
            o.record(*r)
        for f, want in table:
            v, mask = o.on(f)
            assert v == want, "%s: %s, the book says %s" % (name(f), name(v), name(want))
            o.commit(v)
        return o
    # Section 5.5 p. 5-10, Assign One Byte Addresses, and p. 5-8, Data Transfer:
    # the talker replaces SDA by DAB1 and ends with ETO.
    start = [(AAU, AAU), (RFC, RFC), (AAD | 1, AAD | 2)]
    d = [0x41, 0x42, 0x43]
    seq([(H_DATA, x) for x in d], start + [
        (UNL, UNL), (RFC, RFC), (LAD | 7, LAD | 7), (RFC, RFC), (TAD | 1, TAD | 1), (RFC, RFC),
        (SDA, d[0]), (d[0], d[1]), (d[1], d[2]), (d[2], ETO)])
    # P. 5-9, Interruption of Data Transmission: NRD comes in the place of
    # DAB7, goes back, DAB7 follows, the talker sends ETO and later continues.
    d = list(range(1, 10))
    seq([(H_DATA, x) for x in d], start + [
        (TAD | 1, TAD | 1), (RFC, RFC), (SDA, 1)] + [(x, x + 1) for x in range(1, 7)] + [
        (NRD, NRD), (7, ETO), (SDA, 8), (8, 9), (9, ETO)])
    # P. 5-9, Serial Poll: SST replaced by the status byte, then ETO; bit 6 is
    # the need for service. Control Passing: TCT returns.
    seq([(H_STATUS, 0xE2)], start + [
        (IDY, IDY | SRQ), (TAD | 1, TAD | 1), (RFC, RFC), (SST, 0xE2), (0xE2, ETO), (IDY, IDY),
        (TCT, TCT)])
    # The example of TASK.md
    o = seq([(H_DATA, 0x41), (H_DATA, 0x42)], [(IFC, IFC), (RFC, RFC)] + start[2:] + [
        (TAD | 1, TAD | 1), (RFC, RFC), (SDA, 0x41), (0x41, 0x42), (0x42, ETO), (UNT, UNT), (RFC, RFC),
        (LAD | 1, LAD | 1), (RFC, RFC), (END | SRQ | 10, END | SRQ | 10)])
    assert o.out == [3, 10]


def test_hpil_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for s in ("short", "listen", "errors"):
        run = run_fw(s, pj.CLOCKS[0], path=str(null))
        fr, _, _ = decode_line(run.edges[RXH], run.edges[RXL], run.clk, True)
        assert [f.value for f in fr] == [IFC]            # the loop did speak, on the real rig
        assert judge(run)


# ---------------------------------------------------------------- the RTL bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The short session with the host's bytes in the inbox before the run and
    the outboxes drained."""
    clk = clk_hz
    loop = Loop(clk, s_short, 1, style="nominal", extras=0, records=SHORT_RECORDS)
    # start, then 13 exchanges of 46 us in, 100 us at most out and the turn
    cycles = at_least(START_NS + len(SHORT_IN) * (46000 + REPLY_MAX + 2000), clk) + 4000

    def check(rig):
        edges = {p: rig.edges(p) for p in (RXH, RXL, TXH, TXL)}
        run = Run(clk, edges, list(rig.out[0]), list(rig.out[1]),
                  [(0, k, v) for k, v in SHORT_RECORDS], None, None)
        fi, _, _ = decode_line(edges[RXH], edges[RXL], clk, True)
        fo, _, po = decode_line(edges[TXH], edges[TXL], clk)
        got = [f.value for f in fo]
        assert not po, po[:5]
        assert got == list(SHORT_OUT), "sent %s, expected %s" % (
            [name(f) for f in got], [name(f) for f in SHORT_OUT])
        assert [f.value for f in fi] == list(SHORT_IN)
        problems = judge(run)
        assert not problems, "\n".join(problems[:5])

    words = MAX_WORDS
    try:
        words = 256 if pj.assemble(pj.fw_path(FW), clk, max_words=MAX_WORDS)[2] <= 256 else MAX_WORDS
    except (OSError, ValueError):
        pass
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[b for r in SHORT_RECORDS for b in r],
                cycles=cycles, models=[loop], pins={"rxh": RXH, "rxl": RXL, "txh": TXH, "txl": TXL},
                max_words=words, drain=True, check=check)


def test_hpil_rtl_case():
    """rtl_case() on the golden model, as the RTL bench runs it."""
    need_fw()
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                 max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_hpil_selfcheck_rtl_case():
    """The bench's check passes a right device at the slowest reply."""
    for d in ("fastest", "last"):
        case = rtl_case()
        loop = case["models"][0]
        rig = FakeRig(case["clk_hz"], loop, PyDevice(case["clk_hz"], **RIGHT[d]))
        loop.finished = lambda: False
        rig.run(case["cycles"])
        case["check"](rig)
