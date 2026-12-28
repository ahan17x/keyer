"""Round 2, R2-9: Keyer as an AVSBus target (PMBus Specification Part III,
revision 1.4.1), 3-wire mode, one rail, clocked by the controller.

The judge is the AVSBus controller (a Python model on the pins) and the chip
that owns the target (the host). No sigrok decoder reads AVSBus, so the judge
has its own, `decode`, written from the specification. It works on the
recorded edges of AVS_Clock, AVS_CData and AVS_TData alone: it samples both
data lines at the falling clock edges, finds start codes, sub-frames, replies,
Status Response Frames and resynchronisations, and `walk` checks them with a
model of the device (registers, limits, acknowledge codes). The frames
decoded from AVS_CData are compared with the frames the controller was told
to send, the bytes in the outbox with the writes that took effect.

Fact ids (KR9.n) are those of facts.md.
"""

import collections
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/avsbus.s"
CLK, CDATA, TDATA = 11, 12, 4          # ui3, ui4, uio4
PINS = {"clk": CLK, "cdata": CDATA, "tdata": TDATA}

TP_MIN, TP_MAX = 8000, 10000           # ns: this target's shortest period; the source's longest
LAUNCH = 0.15                          # tlaunch-Target, of tp
START_NS = 150_000                     # reset to the first clock edge
ALERT_NS = 20_000                      # a flagged status word to AVS_TData low
ALERT0_NS = 100_000                    # the same for a word in the inbox at reset
TAIL_NS = 300_000                      # the run goes on this long after the last clock

VMIN, VMAX, VRESET = 600, 1500, 900    # mV
RATE0 = 0x0A0A
WORD0 = 0x8400                         # VDone, AVS_Control
RESERVED_3 = 0x0700                    # bits 10:8 of <AVSBus_Status> read as 000b
FLAGS = 0x78FF                         # what makes <StatusAlert>

VOLT, RATE, CURR, TEMP, VRST, PMODE, STAT, VERS = 0, 1, 2, 3, 4, 5, 14, 15
ALL = 15


# ------------------------------------------------------------- the frame code

def crc3(bits):
    """Remainder of the bits (first bit = highest power) by x^3 + x + 1, from
    a register of zero: 0 for a good sub-frame, CRC included (KR9.24, KR9.25)."""
    r = 0
    for b in bits:
        r = (r << 1) | b
        if r & 8:
            r ^= 0b1011
    return r


def to_bits(v, n):
    return [(v >> i) & 1 for i in range(n - 1, -1, -1)]


def to_int(bits):
    v = 0
    for b in bits:
        v = (v << 1) | b
    return v


def seal(v29):
    """29 bits and their CRC as a 32-bit sub-frame."""
    return (v29 << 3) | crc3(to_bits(v29 << 3, 32))


def frame(cmd, typ, sel, data, group=0):
    return seal(0b01 << 27 | cmd << 25 | group << 24 | typ << 20 | sel << 16 | data)


def W(typ, data, sel=0):
    return frame(0, typ, sel, data)


def R(typ, sel=0):
    return frame(3, typ, sel, 0xFFFF)


def good(v):
    return crc3(to_bits(v, 32)) == 0


Fields = collections.namedtuple("Fields", "cmd group typ sel data")


def fields(v):
    return Fields(v >> 28 & 3, v >> 27 & 1, v >> 23 & 15, v >> 19 & 15, v >> 3 & 0xFFFF)


# ----------------------------------------------------- the device, as TASK.md

class Device:
    """What the target has to be: its registers and its answer to a frame."""

    def __init__(self):
        self.volt, self.rate, self.word = VRESET, RATE0, WORD0
        self.reports = []

    def flagged(self):
        return bool(self.word & FLAGS)

    def status5(self):
        w = self.word
        return (w >> 15 & 1, int(self.flagged()), w >> 10 & 1, w >> 9 & 1, w >> 8 & 1)

    def command(self, v):
        """(ack, read data or None); the action is done."""
        if not good(v):
            return 0b10, None
        f = fields(v)
        if f.group or f.cmd in (1, 2):
            return 0b11, None
        rail, every = f.sel == 0, f.sel == ALL
        if f.cmd == 3:
            if f.typ == VOLT and rail:
                return 0, self.volt
            if f.typ == RATE and rail:
                return 0, self.rate
            if f.typ == STAT and (rail or every):
                return 0, self.word & ~RESERVED_3
            if f.typ == VERS and every:
                return 0, 1
            return 0b11, None
        if f.typ not in (VOLT, RATE, VRST, STAT) or not (rail or every):
            return 0b11, None
        if f.typ == VOLT and not VMIN <= f.data <= VMAX:
            return 0b11, None
        if not self.word & 0x0400:
            return 0b01, None
        if f.typ == RATE:
            self.rate = f.data
        elif f.typ == STAT:
            self.word &= ~(f.data & ~RESERVED_3)
        else:
            self.volt = f.data if f.typ == VOLT else VRESET
            self.word &= 0x7FFF
        self.reports += [f.typ << 4 | f.sel, f.data >> 8, f.data & 0xFF]
        return 0, None


# ------------------------------------------------------ the controller's plan

class Plan:
    """The controller's edges, computed before the run. Items:
    ("seq", frames, extra)        sub-frames back to back, 32 ones for the last
                                  reply, `extra` more idle clocks
    ("partial", frames, bits, pause_ns, ones)   sub-frames, then one that stops
                                  after `bits`, a pause, and a run of ones
    ("ones", n)                   idle clocks
    ("pause", ns)                 clock suspended
    ("post", word)                the host sends a status word"""

    def __init__(self, items, clk_hz, mode, seed=1, preload=None):
        self.clk_hz, self.mode = clk_hz, mode
        self.rng = random.Random(seed)
        self.t = self.cyc(START_NS)
        self.ev = [(0, CDATA, 1), (0, CLK, 0)]
        self.clk, self.cd = [(0, 0)], [(0, 1)]
        self.posts = []                 # (cycle, word, limit cycle for the alert)
        self.sent = []                  # every 32-bit sub-frame the target gets
        self.fall = None                # the falling edge before, None after a pause
        self.left = 33                  # clocks since the last sub-frame ended
        if preload is not None:
            self.posts.append((0, preload, self.cyc(ALERT0_NS)))
        for it in items:
            getattr(self, "do_" + it[0])(*it[1:])
        self.settled()
        self.end = self.t + self.cyc(TAIL_NS)
        self.ev += [(c, CLK, v) for c, v in self.clk[1:]] + [(c, CDATA, v) for c, v in self.cd[1:]]
        self.ev.sort(key=lambda e: e[0])

    def cyc(self, ns):
        return -(-int(ns) * self.clk_hz // 10 ** 9)

    def clock(self, bit):
        lo, hi, hmin, hmax, skew = self.mode
        p = min(max(self.cyc(self.rng.uniform(lo, hi)), self.cyc(TP_MIN)),
                TP_MAX * self.clk_hz // 10 ** 9)
        h = min(max(round(p * self.rng.uniform(hmin, hmax)), -(-p * 40 // 100)), p * 70 // 100)
        rise, fall = self.t, self.t + h
        tenth = -(-self.cyc(TP_MAX) // 10)          # 10 % of the longest period, so of any
        at = rise + self.rng.choice((0, p * 15 // 100, self.rng.randrange(p * 15 // 100 + 1)))
        if skew:                        # anywhere the target's setup and hold allow
            early = rise if self.fall is None else self.fall + tenth
            at = self.rng.choice((early, fall - tenth, self.rng.randrange(early, fall - tenth + 1)))
        self.left = 0
        if self.cd[-1][1] != bit:
            self.cd.append((at, bit))
        self.clk += [(rise, 1), (fall, 0)]
        self.fall, self.t = fall, rise + p

    def do_seq(self, frames, extra):
        for f in frames:
            self.sent.append(f)
            for b in to_bits(f, 32):
                self.clock(b)
        self.do_ones(32 + extra)

    def do_partial(self, frames, bits, pause_ns, ones):
        for f in frames:
            self.sent.append(f)
            for b in to_bits(f, 32):
                self.clock(b)
        for b in bits:
            self.clock(b)
        self.t += self.cyc(pause_ns)
        if pause_ns:
            self.fall = None
        self.sent.append(completed(bits))
        self.do_ones(ones)

    def do_ones(self, n):
        had = self.left
        for _ in range(n):
            self.clock(1)
        self.left = had + n

    def do_pause(self, ns):
        self.settled()
        self.t += self.cyc(ns)
        self.fall = None

    def settled(self):
        """The sheet's promise: the clock stops only after the reply and one
        more clock, which returns AVS_TData to 1."""
        assert self.left >= 33, "the plan stops the clock too early"

    def do_post(self, word):
        self.posts.append((self.t, word, self.t + 2 * pj.HOST_GAP + self.cyc(ALERT_NS)))
        self.ev.append((self.t, None, word))

    def model(self):
        """A fresh callable for Rig.add; .undriven counts the clock edges at
        which the core did not drive AVS_TData."""
        ev, n = self.ev, len(self.ev)

        def step(rig):
            c = rig.cycle
            while step.i < n and ev[step.i][0] <= c:
                _, pin, v = ev[step.i]
                step.i += 1
                if pin is None:
                    rig.send([v >> 8, v & 0xFF])
                    continue
                rig.set_ext(pin, v)
                if pin == CLK and v and not rig.driven(TDATA):
                    step.undriven += 1
        step.i = step.undriven = 0
        return step


def completed(bits):
    """The sub-frame a target gets when ones follow the first bits."""
    return to_int(list(bits) + [1] * (32 - len(bits)))


#        period, ns        high part    data change
MODES = {
    "short-high": (8000, 8000, .40, .40, False),
    "short-low": (8000, 8000, .70, .70, False),
    "slowest": (10000, 10000, .40, .70, False),
    "mixed": (8000, 10000, .40, .70, True),
}


# ------------------------------------------------------ the decoder: edges only

def level_at(edges):
    """level(cycle) for increasing cycles."""
    st = {"i": 0}

    def f(c):
        while st["i"] + 1 < len(edges) and edges[st["i"] + 1][0] <= c:
            st["i"] += 1
        return edges[st["i"]][1]
    return f


def decode(clk, cdata, tdata):
    """Events in the order they end: ("frame", cycle, value), ("reply", cycle,
    bits, n) with n the index of the frame it answers, or None for a Status
    Response Frame, ("idle", cycle, level of AVS_TData), ("error", cycle,
    text). A reply cut off by 34 ones is shorter than 32 bits."""
    out = []
    cd, td = level_at(cdata), level_at(tdata)
    sub, rep, due, ones, n = None, None, None, 0, 0
    for c, v in clk[1:]:
        if v:
            continue
        b, t = cd(c), td(c)
        ones = ones + 1 if b else 0
        if due is not None:
            rep, due = [due, []], None
        if sub is None and b == 0:
            sub = []
            if rep is None:
                rep = [None, []]
            elif rep[1]:
                out.append(("error", c, "a start code inside a reply"))
        if sub is not None:
            sub.append(b)
            if len(sub) == 2 and b == 0:
                out.append(("error", c, "start code 00b"))
        if rep is None:
            out.append(("idle", c, t))
        else:
            rep[1].append(t)
            if len(rep[1]) == 32:
                out.append(("reply", c, rep[1], rep[0]))
                rep = None
        if sub is not None and len(sub) == 32:
            out.append(("frame", c, to_int(sub)))
            if crc3(sub) == 0:
                ones = 0
            due, sub, n = n, None, n + 1
        if ones == 34:                          # KR9.13: resynchronise
            if rep is not None:
                out.append(("reply", c, rep[1], rep[0]))
            sub = rep = due = None
    if sub is not None or due is not None:
        out.append(("error", clk[-1][0], "the recording ends inside a frame"))
    return out


def bits_text(bits):
    return "".join(map(str, bits))


def reply_problem(bits, head, stats, middle):
    """None, or what is wrong with a target sub-frame. head: its first two
    bits; stats: the status fields allowed; middle: the 21 bits after the
    status, None where any level goes. A cut reply is checked as far as it
    goes."""
    k = len(bits)
    want = to_bits(head, 2) + [0]
    if bits[:3] != want[:k]:
        return "starts %s, not %s" % (bits_text(bits[:3]), bits_text(want))
    if k > 3 and not any(bits[3:8] == list(s)[:k - 3] for s in stats):
        return "StatusResponse %s, not %s" % (bits_text(bits[3:8]),
                                              " or ".join(bits_text(s) for s in stats))
    for i, w in enumerate(middle):
        if 8 + i < k and w is not None and bits[8 + i] != w:
            return "bits after the status are %s, not %s" % (
                bits_text(bits[8:29]), "".join("x" if m is None else str(m) for m in middle))
    if k == 32 and crc3(bits):
        return "bad CRC: %s" % bits_text(bits)
    return None


def walk(events, posts):
    """(problems, content, reports): the decoded recording against the device.
    content is what the controller learned: (frame, reply bits)."""
    dev = Device()
    posts = list(posts)
    alert = False
    want, frames = {}, []
    problems, content = [], []
    for e in events:
        kind, c = e[0], e[1]
        while posts and posts[0][0] < c:
            dev.word = posts.pop(0)[1]
            if dev.flagged():
                alert = True
        if kind == "error":
            problems.append("cycle %d: %s" % (c, e[2]))
        elif kind == "idle":
            if e[2] != (0 if alert else 1):
                problems.append("cycle %d: AVS_TData is %d on an idle bus%s" % (
                    c, e[2], " after a flagged status word" if alert else ""))
        elif kind == "frame":
            v = e[2]
            before = dev.status5()
            ack, data = dev.command(v)
            f = fields(v)
            if data is not None:
                middle = to_bits(data, 16) + [1] * 5
            elif ack == 0b10 or f.cmd in (2, 3):       # no data defined: any level
                middle = [None] * 16 + [1] * 5
            else:
                middle = [1] * 21
            want[len(frames)] = (ack, (before, dev.status5()), middle)
            frames.append(v)
        elif e[3] is None:
            p = reply_problem(e[2], 0 if alert else 3, (dev.status5(),), [1] * 21)
            alert = False
            content.append((None, bits_text(e[2])))
            if p:
                problems.append("cycle %d: Status Response Frame %s" % (c, p))
        else:
            p = reply_problem(e[2], *want[e[3]])
            content.append((frames[e[3]], bits_text(e[2])))
            if p:
                problems.append("cycle %d: the reply to %08X %s" % (c, frames[e[3]], p))
    return problems, content, dev.reports


def acks(content):
    return collections.Counter(b[:2] for f, b in content if f is not None)


# ------------------------------------------------------ timing: edges only

def timing(clk, cdata, tdata, posts, clk_hz):
    """(problems, launches): every change of AVS_TData is at most 15 % of tp
    after a rising clock edge and the only one of that clock, except the fall
    that raises the alert while the clock is suspended (KR9.7, KR9.17)."""
    rises = [c for c, v in clk if v]
    tmax = TP_MAX * clk_hz / 1e9
    flagged = [(c, lim) for c, w, lim in posts if w & FLAGS]
    problems, launches, used, last = [], [], set(), None
    if tdata[0][1] != 1:
        problems.append("AVS_TData is 0 at the start of the recording")
    i = -1
    for c, v in tdata[1:]:
        while i + 1 < len(rises) and rises[i + 1] <= c:
            i += 1
        if i >= 0:
            p = min(tmax, rises[i + 1] - rises[i] if i + 1 < len(rises) else tmax)
            if c - rises[i] <= LAUNCH * p + 1:
                if last == i:
                    problems.append("cycle %d: AVS_TData changes twice in one clock" % c)
                last = i
                launches.append((c - rises[i]) / p)
                continue
        nxt = rises[i + 1] if i + 1 < len(rises) else c + 1
        al = [k for k, (a, _) in enumerate(flagged)
              if a <= c < nxt and k not in used and (i < 0 or a > rises[i])]
        if v == 0 and al:
            used.add(al[0])
            continue
        problems.append("cycle %d: AVS_TData goes to %d %s" % (c, v, (
            "%.2f us after the rising clock edge (limit %.2f us)" % (
                (c - rises[i]) * 1e6 / clk_hz, LAUNCH * p * 1e6 / clk_hz)
            if i >= 0 else "before the first clock edge")))
    td = level_at(tdata)
    for a, lim in flagged:
        if td(lim) != 0:
            problems.append("cycle %d: AVS_TData is still 1 at cycle %d, after the flagged status "
                            "word of cycle %d" % (lim, lim, a))
    return problems, launches


# ------------------------------------------------------------- the messages

def items_registers():
    """Every command of the device, alone and overlapped, at its limits."""
    out = [("seq", [R(VOLT)], 1), ("seq", [R(VERS, ALL)], 0), ("seq", [R(STAT)], 5),
           ("seq", [R(RATE), R(STAT, ALL), R(VOLT), R(VERS, ALL)], 2), ("pause", 40_000)]
    for v in (VMIN, VMAX, VMIN - 1, VMAX + 1, 1000, 0, 0xFFFF, 0x8000 | 900, 256 + 900):
        out.append(("seq", [W(VOLT, v), R(VOLT)], v % 3 + 1))
    out += [("pause", 25_000), ("post", 0x8400), ("pause", 100_000),
            ("seq", [R(STAT), W(VOLT, 1234), R(VOLT), R(STAT), W(VRST, 0), R(VOLT)], 1),
            ("seq", [W(VOLT, 1111, ALL), R(VOLT), W(VRST, 0, ALL), R(VOLT)], 0),
            ("seq", [W(RATE, 0xFF00), R(RATE), W(RATE, 0x0001), R(RATE)], 0),
            ("seq", [W(RATE, 0x7F81, ALL), R(RATE), W(RATE, 0), R(RATE), W(RATE, 0xFFFF), R(RATE)], 40),
            ("seq", [W(RATE, 0x5AC3)], 1), ("pause", 25_000), ("seq", [R(RATE)], 0)]
    # last frames that end in 10 to 24 ones: with the idle ones after them
    # there are 34 in a row before the reply is over, but the count started
    # again at the good CRC (KR9.14)
    out += [("seq", [W(RATE, 1279, ALL)], 1), ("seq", [W(VOLT, 1023, ALL)], 2), ("seq", [R(STAT, 1)], 0),
            ("seq", [W(STAT, 1535, ALL)], 0), ("seq", [R(RATE, ALL)], 1), ("seq", [R(VOLT, 2)], 1),
            ("seq", [R(VOLT), R(RATE), R(STAT)], 1)]
    return out


def any_frame(rng):
    """Any fields; a read's 16 reserved bits are ones (KR9.21)."""
    cmd = rng.randrange(4)
    return frame(cmd, rng.randrange(16), rng.randrange(16),
                 0xFFFF if cmd == 3 else rng.randrange(1 << 16), rng.randrange(2))


def items_refused(seed):
    """What this device does not have: 11b, and nothing changes."""
    rng = random.Random(seed)
    bad = [frame(1, VOLT, 0, 1000), frame(2, VOLT, 0, 1000), frame(0, VOLT, 0, 1000, 1),
           frame(3, VOLT, 0, 0xFFFF, 1), frame(1, STAT, 0, 0xFFFF), frame(1, RATE, ALL, 0x1234),
           W(VOLT, 1000, 1), W(VOLT, 1000, 14), W(VOLT, 1000, 8), R(VOLT, 1), R(VOLT, ALL),
           R(RATE, ALL), R(VRST), R(VRST, ALL), R(CURR), R(TEMP), R(PMODE), W(CURR, 700), W(TEMP, 700),
           W(PMODE, 3), W(VERS, 700, ALL), W(VERS, 700), R(VERS), R(VERS, 7), R(STAT, 4), W(STAT, 0xFFFF, 2),
           W(RATE, 0x1234, 3), W(VRST, 0, 5), R(RATE, 8), W(VOLT, 599), W(VOLT, 1501, ALL)]
    bad += [f for t in range(6, 14) for f in (W(t, 700, rng.choice((0, ALL))), R(t, rng.choice((0, ALL))))]
    while len(bad) < 63:
        f = any_frame(rng)
        if Device().command(f)[0] == 3 and fields(f).typ != VRST:
            bad.append(f)
    rng.shuffle(bad)
    out = [("seq", [W(VOLT, 777), W(RATE, 0x2143)], 3)]
    while bad:
        n = rng.randrange(3, 8)
        out.append(("seq", bad[:n] + [R(rng.choice((VOLT, RATE, STAT)))], rng.randrange(3)))
        bad = bad[n:]
    return out + [("seq", [R(VOLT), R(RATE), R(STAT)], 1)]


def random_frame(rng):
    k = rng.randrange(20)
    s = rng.choice((0, 0, 0, ALL))
    if k < 5:
        return W(VOLT, rng.choice((rng.randrange(VMIN, VMAX + 1), rng.randrange(VMIN, VMAX + 1),
                                   VMIN, VMAX, VMIN - 1, VMAX + 1, rng.randrange(1 << 16))), s)
    if k < 7:
        return W(RATE, rng.randrange(1 << 16), s)
    if k == 7:
        return W(VRST, 0, s)
    if k < 10:
        return W(STAT, rng.randrange(1 << 16), s)
    if k < 13:
        return R(VOLT)
    if k < 15:
        return R(RATE)
    if k < 17:
        return R(STAT, s)
    if k == 17:
        return R(VERS, ALL)
    f = any_frame(rng)
    return R(STAT) if fields(f).typ == VRST else f


def random_word(rng):
    """A status word: about a quarter have no flag, a fifth take control away."""
    flags = rng.choice((0, 1 << rng.choice((14, 13, 12, 11)), 1 << rng.randrange(8),
                        rng.randrange(1 << 16) & FLAGS))
    return flags | rng.randrange(2) << 15 | (0 if rng.random() < .2 else 0x400) | rng.randrange(4) << 8


def items_random(seed, frames=45, posts=True):
    rng = random.Random(seed)
    out, n = [], 0
    while n < frames:
        k = rng.choice((1, 1, 2, 3, 5, 8))
        n += k
        out.append(("seq", [random_frame(rng) for _ in range(k)], rng.choice((0, 0, 1, 2, 7, 33, 50))))
        if rng.random() < .6:
            out += [("ones", 1), ("pause", rng.randrange(20_000, 60_000))]
            if posts:
                out += [("post", random_word(rng)), ("pause", rng.randrange(100_000, 160_000))]
                if rng.random() < .3:
                    out.append(("ones", rng.randrange(1, 21)))
    return out + [("seq", [R(VOLT), R(RATE), R(STAT)], 1)]


WORDS = (0x8400, 0x0400, 0xC400, 0x2400, 0x9400, 0x8C00, 0x8401, 0x0480, 0x8700, 0x0600, 0x8500,
         0x8000, 0x7BFF, 0xF8FF, 0xFFFF, 0x8000, 0x8410)


def items_status(seed, words=WORDS):
    """The host's status words: the alert, the status bits, no control."""
    rng = random.Random(seed)
    out = []
    for w in words:
        out += [("ones", 1), ("pause", 25_000), ("post", w), ("pause", 100_000)]
        if rng.random() < .4:
            out.append(("ones", rng.randrange(1, 21)))
        out.append(("seq", rng.choice(([R(STAT)], [W(VOLT, rng.randrange(VMIN, VMAX + 1)), R(VOLT), R(STAT)],
                                       [W(STAT, rng.randrange(1 << 16)), R(STAT, ALL)],
                                       [W(RATE, rng.randrange(1 << 16)), R(RATE), W(STAT, 0xFFFF), R(STAT)],
                                       [W(VRST, 0), W(VOLT, VMAX + 1), R(VOLT), R(STAT)])),
                    rng.randrange(3)))
    return out + [("seq", [R(VOLT), R(RATE), R(STAT)], 1)]


def spoil(rng, f):
    while True:
        g = f
        for _ in range(rng.choice((1, 1, 2, 3))):
            g ^= 1 << rng.randrange(30)              # not the start code
        if not good(g):
            return g


def items_bad_crc(seed):
    """Spoiled sub-frames, each sent again as the source asks, and read back."""
    rng = random.Random(seed)
    out = [("seq", [W(VOLT, 1000), W(RATE, 0x1122)], 1)]
    for k in range(3):                               # each CRC bit on its own
        out.append(("seq", [W(VOLT, 1300 + k) ^ 1 << k, R(VOLT)], k))
    for i in range(14):
        f = rng.choice((W(VOLT, rng.randrange(VMIN, VMAX + 1)), W(RATE, rng.randrange(1 << 16)),
                        W(VRST, 0), W(STAT, 0xFFFF), R(VOLT), R(VERS, ALL), W(VOLT, 0xFFFF)))
        rd = R(rng.choice((VOLT, RATE, STAT)))
        g = spoil(rng, f)
        out += rng.choice(([("seq", [g, rd, f, rd], rng.randrange(3))],
                           [("seq", [g], rng.randrange(3)), ("seq", [rd, f, rd], 1)],
                           [("seq", [rd, g], rng.randrange(1, 3)), ("pause", 30_000), ("seq", [rd, f, rd], 0)]))
    return out + [("seq", [R(VOLT), R(RATE), R(STAT)], 1)]


def items_resync(seed, count=16):
    """The target is left inside a sub-frame, then 34 ones or more (KR9.13);
    the next frame starts a sequence of its own."""
    rng = random.Random(seed)
    lens = list(range(1, 32))
    rng.shuffle(lens)
    out = [("seq", [W(VOLT, 1010)], 1)]
    for i in range(count):
        while True:
            f = rng.choice((W(VOLT, rng.randrange(VMIN, VMAX + 1)), R(RATE), W(RATE, rng.randrange(1 << 16)),
                            W(STAT, 0xFFFF)))
            part = to_bits(f, 32)[:lens[i]]
            if not good(completed(part)):
                break
            lens[i] = lens[i] % 31 + 1               # these bits and ones happen to pass the CRC
        lead = [] if rng.random() < .6 else [R(VOLT)]
        out.append(("partial", lead, part, rng.choice((0, 50_000)), rng.choice((34, 34, 34, 35, 60))))
        out.append(("seq", [R(rng.choice((VOLT, RATE, STAT))), W(VOLT, rng.randrange(VMIN, VMAX + 1)), R(VOLT)],
                    rng.randrange(1, 3)))
    return out


GROUPS = {
    "registers": lambda: items_registers(),
    "refused": lambda: items_refused(11),
    "status": lambda: items_status(12),
    "random-a": lambda: items_random(13),
    "random-b": lambda: items_random(14),
    "random-c": lambda: items_random(15, posts=False),
}
ERRORS = {
    "crc-a": lambda: items_bad_crc(21),
    "crc-b": lambda: items_bad_crc(22),
    "resync-a": lambda: items_resync(23),
    "resync-b": lambda: items_resync(24),
}


# ------------------------------------------------------------- running

Rec = collections.namedtuple("Rec", "clk cdata tdata out undriven")


def run_fw(plan, path=None):
    rig = pj.Rig(path or pj.fw_path(FW), plan.clk_hz, max_words=512)
    m = rig.add(plan.model())
    rig.run(cycles=plan.end)
    return Rec(rig.edges(CLK), rig.edges(CDATA), rig.edges(TDATA), rig.out[0], m.undriven)


def verdict(rec, plan):
    """(problems, content): the protocol."""
    ev = decode(rec.clk, rec.cdata, rec.tdata)
    got = [e[2] for e in ev if e[0] == "frame"]
    problems, content, reports = walk(ev, plan.posts)
    if got != plan.sent:
        problems.insert(0, "AVS_CData does not carry the frames the controller sent")
    if list(rec.out) != reports:
        k = next((i for i, (a, b) in enumerate(zip(rec.out, reports)) if a != b),
                 min(len(rec.out), len(reports)))
        problems.append("outbox: %d bytes for %d expected, first difference at byte %d: %s, not %s" % (
            len(rec.out), len(reports), k, bytes(rec.out[k:k + 6]).hex(" "),
            bytes(reports[k:k + 6]).hex(" ")))
    return problems, content


def show(problems):
    return "%d problems:\n%s" % (len(problems), "\n".join(problems[:8]))


def require_fw():
    p = pj.fw_path(FW)
    assert os.path.exists(p), "no firmware: %s does not exist" % p
    return p


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avsbus_fits(clk_hz):
    p = require_fw()
    _, _, words = pj.assemble(p, clk_hz, max_words=512)
    assert 0 < words <= 512
    ok, report = pj.check_timing(p, clk_hz)
    assert ok, report
    for word in ("LATE", "UNBOUNDED", "LIMIT"):
        assert word not in report, report


MODE_OF = {"registers": "short-low", "refused": "slowest", "status": "mixed", "random-a": "short-high",
           "random-b": "mixed", "random-c": "short-low"}


@pytest.mark.parametrize("group", sorted(GROUPS))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avsbus_decodes(clk_hz, group):
    require_fw()
    plan = Plan(GROUPS[group](), clk_hz, MODES[MODE_OF[group]])
    rec = run_fw(plan)
    problems, content = verdict(rec, plan)
    assert not problems, show(problems)
    assert len([1 for f, _ in content if f is not None]) == len(plan.sent)


@pytest.mark.parametrize("mode", sorted(MODES))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avsbus_timing(clk_hz, mode):
    """The target's launch window at the ends of the clock's range, on
    ordinary traffic with alerts; the frames are read as well."""
    require_fw()
    plan = Plan(items_random(31, 25) + items_status(32, WORDS[:6]), clk_hz, MODES[mode], seed=5)
    rec = run_fw(plan)
    problems, launches = timing(rec.clk, rec.cdata, rec.tdata, plan.posts, clk_hz)
    assert not problems, show(problems)
    assert len(launches) > 4 * len(plan.sent), "AVS_TData hardly moves"
    assert rec.undriven == 0, "AVS_TData is not driven at %d rising clock edges" % rec.undriven
    problems, _ = verdict(rec, plan)
    assert not problems, show(problems)


@pytest.mark.parametrize("group", sorted(ERRORS))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avsbus_errors(clk_hz, group):
    """A bad CRC is answered 10b and does nothing; 34 ones bring the target
    back from the middle of a sub-frame."""
    require_fw()
    plan = Plan(ERRORS[group](), clk_hz, MODES["mixed" if group.endswith("a") else "short-low"])
    rec = run_fw(plan)
    problems, content = verdict(rec, plan)
    assert not problems, show(problems)
    assert acks(content)["10"] >= 12
    problems, _ = timing(rec.clk, rec.cdata, rec.tdata, plan.posts, clk_hz)
    assert not problems, show(problems)


def broken_copies(rec):
    """Recordings with one bit of a line inverted for one clock: AVS_TData
    inside a Status Response Frame, a reply and the idle bus, and AVS_CData."""
    ev = decode(rec.clk, rec.cdata, rec.tdata)
    rises = [c for c, v in rec.clk if v]
    ends = {e[1]: e for e in ev if e[0] == "reply" and len(e[2]) == 32}
    falls = [c for c, v in rec.clk[1:] if not v]
    pick = [next(c for c, e in ends.items() if e[3] is None), next(c for c, e in ends.items() if e[3] is not None)]
    for c in pick:
        k = falls.index(c)
        for back in (0, 2, 3, 10, 26, 29, 31):       # CRC, data, status, the first bits
            r = rises[k - back]
            yield rec._replace(tdata=pj.invert(rec.tdata, r + 1, falls[k - back] + 1))
        r = rises[k - 12]
        yield rec._replace(cdata=pj.invert(rec.cdata, r + 1, falls[k - 12] + 1))


def check_broken(rec, plan):
    base = verdict(rec, plan)
    assert not base[0], show(base[0])
    n = 0
    for b in broken_copies(rec):
        problems, content = verdict(b, plan)
        assert problems and content != base[1]
        n += 1
    assert n == 16


def test_avsbus_broken():
    require_fw()
    plan = Plan(items_random(41, 8), pj.CLOCKS[0], MODES["mixed"])
    check_broken(run_fw(plan), plan)


# ------------------------------------------------- self-checks, no firmware

def ref_target(plan, launch=0.0, bug=None):
    """The judge's own target, worked out edge by edge from the controller's
    plan: a shift register that is loaded, not the decoder's bookkeeping.
    launch: its output delay as a part of the shortest period; bug: one thing
    it does wrong."""
    clk_hz = plan.clk_hz
    dev = Device()
    d = int(launch * TP_MIN * clk_hz / 1e9)
    td = [(0, 1)]
    out = {"v": 1}

    def put(c, v):
        if v != td[-1][1]:
            if td[-1][0] == c:
                td.pop()
            else:
                td.append((c, v))

    def reply(head, st, middle, end=(1,) * 5):
        b = to_bits(head, 2) + [0] + list(st) + list(middle) + list(end)
        r = crc3(b + [0, 0, 0])
        return b + (to_bits(r, 3) if bug != "crc reversed" else to_bits(r, 3)[::-1])

    cd = level_at(plan.cd)
    ev = [(c, 1, v) for c, v in plan.clk[1:]] + [(c, 0, w) for c, w, _ in plan.posts]
    ev.sort(key=lambda e: e[0])
    tx, rx, nrx, ones, alert = [], 0, 0, 0, False
    held = 1
    for c, isclk, v in ev:
        if not isclk:
            dev.word = v if bug != "word at reset kept" else dev.word
            if (dev.flagged() or (bug == "alert on VDone" and v & 0x8000)) and bug != "no alert":
                alert = True
                put(c + int(ALERT_NS * clk_hz / 1e9 * (3 if bug == "slow alert" else .9)), 0)
            continue
        if v:
            if bug == "sample at the rise":
                held = cd(c)
            out["v"] = tx.pop(0) if tx else (0 if alert else 1)
            put(c + d + (int(.02 * TP_MIN * clk_hz / 1e9) if bug == "late" else 0), out["v"])
            continue
        b = held if bug == "sample at the rise" else cd(c)
        ones = ones + 1 if b else 0
        if nrx == 0 and b == 0:
            nrx, rx = 1, 0
            if not tx and not (bug == "no status frame"):
                st = dev.status5()
                tx = reply(0 if alert and bug != "prefix 11" else 3, st, (1,) * 16)[1:]
            alert = False
        elif nrx:
            rx, nrx = rx << 1 | b, nrx + 1
        if nrx == 32:
            nrx = 0
            f = fields(rx)
            if bug == "bad CRC taken" and not good(rx):
                rx = seal(rx >> 3)
            old = dev.volt, dev.word, len(dev.reports)
            if good(rx) and ((bug == "group ignored" and f.group) or
                             (bug == "broadcast read" and f.cmd == 3 and f.sel == ALL and f.typ < 2)):
                rx = frame(f.cmd, f.typ, 0 if f.cmd == 3 else f.sel, f.data)
            ack, data = dev.command(rx)
            if bug == "hold taken" and f.cmd == 1 and good(rx):
                ack, data = dev.command(frame(0, f.typ, f.sel, f.data, f.group))
            if bug == "limit" and good(rx) and f == (0, 0, VOLT, f.sel, VMAX) and ack == 0:
                ack, dev.volt = 3, old[0]
                dev.word = old[1]
                del dev.reports[old[2]:]
            if bug == "control first" and good(rx) and f.cmd < 2 and not dev.word & 0x400:
                ack = 1
            if bug == "reads need control" and data is not None and not dev.word & 0x400:
                ack, data = 1, None
            if bug == "VDone stays":
                dev.word |= old[1] & 0x8000
            if bug == "control cleared" and ack == 0 and f.cmd == 0 and f.typ == STAT:
                dev.word &= ~f.data
            if data is not None and bug == "raw status" and f.typ == STAT:
                data = dev.word
            mid = to_bits(data, 16) if data is not None else [1] * 16
            if bug == "data reversed" and data is not None:
                mid = mid[::-1]
            if bug == "ack 01 for 11" and ack == 3:
                ack = 1
            tx = reply(ack, dev.status5(), mid, (1,) * 5 if bug != "reserved 0" else (0,) * 5)
            if good(rx) and bug != "ones not reset":
                ones = 0
        if ones == (34 if bug != "35 ones" else 35) and bug != "no resync":
            tx, nrx = (tx if bug == "reply runs on" else []), 0
    outb = dev.reports if bug != "no reports" else []
    return Rec(plan.clk, plan.cd, td, outb, 0)


BUGS = ("crc reversed", "alert on VDone", "no alert", "slow alert", "sample at the rise", "late",
        "no status frame", "prefix 11", "bad CRC taken", "hold taken", "limit", "control first", "VDone stays",
        "control cleared", "raw status", "data reversed", "ack 01 for 11", "reserved 0", "ones not reset",
        "35 ones", "no resync", "no reports", "reply runs on", "group ignored", "broadcast read",
        "reads need control", "word at reset kept")


def all_items():
    return dict(GROUPS, **ERRORS)


def test_avsbus_selfcheck_vectors():
    """The specification prints no worked frame. TI's TPS53676 data sheet
    prints two exchanges (KR9.26, KR9.27): both lines of both."""
    assert W(VOLT, 800) == 0x40001907
    assert seal(0x04FFFFFF >> 3) == 0x04FFFFFF
    assert R(CURR) == 0x7107FFF9
    assert seal(0x141086F8 >> 3) == 0x141086F8
    assert fields(0x40001907) == (0, 0, VOLT, 0, 800)
    # the write reply: 00b, 0, status 00100b (VDone fell, AVSBus in control), ones
    d = Device()
    assert d.command(0x40001907) == (0, None)
    assert d.status5() == (0, 0, 1, 0, 0) and d.volt == 800
    assert reply_problem(to_bits(0x04FFFFFF, 32), 0, (d.status5(),), [1] * 21) is None
    # the read reply: 00b, 0, status 10100b, 4230 (42.3 A), ones
    assert reply_problem(to_bits(0x141086F8, 32), 0, ((1, 0, 1, 0, 0),), to_bits(4230, 16) + [1] * 5) is None
    # the exchange printed in TASK.md, on the judge's own target
    plan = Plan([("seq", [f for f, _ in SHEET[1:]], 1)], pj.CLOCKS[0], MODES["slowest"])
    rec = ref_target(plan)
    problems, content = verdict(rec, plan)
    assert not problems, show(problems)
    assert [(f, to_int(to_bits(int(b, 2), 32))) for f, b in content] == SHEET
    # every single and double error is seen
    v = W(VOLT, 1000)
    for i in range(32):
        assert not good(v ^ 1 << i)
    # and the remainder is that of a long division
    rng = random.Random(3)
    for _ in range(200):
        a = rng.randrange(1 << 29) << 3
        q = a
        for i in range(31, 2, -1):
            if q >> i & 1:
                q ^= 0b1011 << (i - 3)
        assert seal(a >> 3) == a | q


# (the controller's sub-frame, the reply): None is the Status Response Frame
SHEET = [(None, 0xD4FFFFF9), (0x40001F45, 0x04FFFFFF), (0x7007FFFA, 0x0403E8FE), (0x40001F44, 0x84FFFFFC),
         (0x40002EE8, 0xC4FFFFF8), (0x77FFFFFD, 0x040001FB)]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avsbus_selfcheck_model(clk_hz):
    """The judge's own target passes everything at the earliest and the latest
    launch the sheet allows; every acknowledge code occurs."""
    seen = collections.Counter()
    for name, items in all_items().items():
        for mode in sorted(MODES):
            for launch in (0.0, LAUNCH):
                plan = Plan(items(), clk_hz, MODES[mode])
                rec = ref_target(plan, launch)
                problems, content = verdict(rec, plan)
                assert not problems, "%s %s: %s" % (name, mode, show(problems))
                problems, launches = timing(rec.clk, rec.cdata, rec.tdata, plan.posts, clk_hz)
                assert not problems, "%s %s: %s" % (name, mode, show(problems))
                assert len(launches) > 4 * len(plan.sent)
                seen += acks(content)
                seen["alert"] += sum(1 for f, b in content if f is None and b[:2] == "00")
                seen["cut"] += sum(1 for f, b in content if len(b) < 32)
    assert min(seen[k] for k in ("00", "01", "10", "11", "alert", "cut")) > 100, seen


def test_avsbus_selfcheck_plan():
    """The controller keeps the source's own limits (KR9.4 to KR9.8), at the
    target's pins."""
    for clk_hz in pj.CLOCKS:
        for name, items in all_items().items():
            for mode in sorted(MODES):
                plan = Plan(items(), clk_hz, MODES[mode])
                u = clk_hz / 1e9
                cd = plan.cd[1:]
                j, prev = 0, None
                for (r, _), (f, _) in zip(plan.clk[1::2], plan.clk[2::2]):
                    p = 0
                    if prev is not None and r - prev[0] <= TP_MAX * u:
                        p = r - prev[0]
                        assert p >= TP_MIN * u - 1e-6
                        assert prev[1] - prev[0] >= .4 * p and r - prev[1] >= .3 * p - 1
                    while j < len(cd) and cd[j][0] <= f:
                        c = cd[j][0]
                        assert f - c >= .1 * p
                        assert prev is None or c - prev[1] >= .1 * p
                        if not p:
                            assert c >= r            # never ahead of a clock that starts
                        j += 1
                    prev = (r, f)
                assert cd and j == len(cd)


@pytest.mark.parametrize("bug", BUGS)
def test_avsbus_selfcheck_bugs(bug):
    """A target with one fault fails in at least one group."""
    hits = []
    for name, items in all_items().items():
        plan = Plan(items(), pj.CLOCKS[0], MODES["mixed"])
        rec = ref_target(plan, LAUNCH if bug == "late" else 0.05, bug)
        if (verdict(rec, plan)[0] or
                timing(rec.clk, rec.cdata, rec.tdata, plan.posts, plan.clk_hz)[0]):
            hits.append(name)
    assert hits, "a target with the fault %r passes" % bug


def test_avsbus_selfcheck_broken():
    plan = Plan(items_random(41, 8), pj.CLOCKS[0], MODES["mixed"])
    check_broken(ref_target(plan, .1), plan)


def test_avsbus_selfcheck_rtl():
    """rtl_case()'s check on the judge's own target, whole and broken."""
    case = rtl_case()
    assert case["cycles"] < 200_000 and len(case["inbox"]) <= 16
    plan = Plan(rtl_items(), case["clk_hz"], MODES["short-high"], preload=RTL_WORD)
    rec = ref_target(plan, .1)

    class Fake:
        clk_hz, out = case["clk_hz"], {0: rec.out, 1: []}
        lines = {CLK: rec.clk, CDATA: rec.cdata, TDATA: rec.tdata}

        def edges(self, pin):
            return self.lines[pin]
    case["check"](Fake())
    for b in broken_copies(rec):
        Fake.lines = {CLK: b.clk, CDATA: b.cdata, TDATA: b.tdata}
        with pytest.raises(AssertionError):
            case["check"](Fake())


def test_avsbus_selfcheck_null(tmp_path):
    """A firmware that only halts fails; the pads carry the planned edges."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    plan = Plan(items_random(41, 8), pj.CLOCKS[0], MODES["mixed"])
    rec = run_fw(plan, str(null))
    assert [e[2] for e in decode(rec.clk, rec.cdata, rec.tdata) if e[0] == "frame"] == plan.sent
    problems, _ = verdict(rec, plan)
    assert len(problems) > len(plan.sent)
    assert timing(rec.clk, rec.cdata, rec.tdata, plan.posts, plan.clk_hz)[0]
    assert rec.undriven == len(plan.clk) // 2
    case = rtl_case()
    rig = drive(case, str(null))
    with pytest.raises(AssertionError):
        case["check"](rig)


# ------------------------------------------------------------- the RTL case

def fw_words():
    """512 if the firmware as it stands reaches past word 255, else 256."""
    try:
        pj.assemble(pj.fw_path(FW), pj.CLOCKS[0], max_words=256)
        return 256
    except (ValueError, OSError):
        return 512


RTL_WORD = 0xC581                      # VDone, OCW, AVS_Control, Stts2, two bits of MfrSpcfc_8


def rtl_items():
    return [("ones", 3), ("seq", [W(VOLT, 1234), R(VOLT), spoil(random.Random(2), W(VOLT, 700)), R(STAT)], 1),
            ("pause", 30_000), ("seq", [W(VOLT, 1501), W(STAT, 0xFFFF, ALL), R(STAT)], 1)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """A flagged status word in the inbox at the start, then seven frames in
    two sequences: a write and its read-back, a bad CRC, a refused write, a
    status clear."""
    plan = Plan(rtl_items(), clk_hz, MODES["short-high"], preload=RTL_WORD)
    model = plan.model()

    def check(rig):
        rec = Rec(rig.edges(CLK), rig.edges(CDATA), rig.edges(TDATA), rig.out[0], model.undriven)
        problems, content = verdict(rec, plan)
        assert not problems, show(problems)
        assert acks(content) == {"00": 5, "10": 1, "11": 1}
        problems, _ = timing(rec.clk, rec.cdata, rec.tdata, plan.posts, clk_hz)
        assert not problems, show(problems)
        assert rec.undriven == 0

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=[RTL_WORD >> 8, RTL_WORD & 0xFF], models=[model],
                cycles=plan.end, pins=PINS, max_words=fw_words(), drain=True, check=check)


def drive(case, path):
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    return rig


def test_avsbus_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    require_fw()
    case = rtl_case()
    assert case["cycles"] < 200_000
    case["check"](drive(case, pj.fw_path(FW)))
