# SPDX-License-Identifier: Apache-2.0
"""Round 2 judge (docs/ROUND2.md), R2-16 `visca`: a VISCA camera on Sony's
one-direction ring, at the UART side of the RS-232C transceivers.

The firmware is one camera: RXD from the controller's side, TXD to the next
camera and so back to the controller. The judge plays the controller, the
other cameras of the ring (packets that only pass through) and the camera's
mechanism (DONE1, DONE2), on the pins.

What is judged is read from the recorded edges and the outbox alone: RXD and
the DONE pins are decoded from the recording as well, `camera_spec` works out
from them what a camera must have sent, and TXD must hold exactly that.

Sources: Sony EVI-D30/D31 Command List 1.21 (primary), EVI-D80/D90 and
EVI-D100 Technical Manuals, BRC-300 Command List (facts.md, SKR16.n).
"""

import bisect
import collections
import functools
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/visca.s"
TXD = 21                   # uo5
RXD = 11                   # ui3
DONE = {1: 12, 2: 13}      # ui4, ui5
BAUD = 9600
RTL_CLK_HZ = 2_400_000     # 250 cycles a bit; the wire timing stays real

EDGE_TOL = 0.10            # of a bit: an edge against its place from the start edge
ANSWER_S = 16.7e-3         # one vertical cycle (EVI-D80/D90 p. 22)
HIGH_S = 1.0e-3            # TXD is high at most this long after reset
POWERON_S = 20e-3          # the power-on message starts at most this long after reset
RUN_STALL_S = 60e-3        # the controller gives up after this long without an answer
TAIL_S = 18e-3             # quiet time recorded after the last answer
FF = 0xFF


def bit(clk_hz):
    return clk_hz / BAUD


# ------------------------------------------------------------ the UART layer

def char_levels(b):
    """Start bit, eight data bits least significant first, stop bit."""
    return [0] + [(b >> i) & 1 for i in range(8)] + [1]


def lookup(edges):
    cs = [c for c, _ in edges]
    vs = [v for _, v in edges]

    def level(c):
        return vs[max(0, bisect.bisect_right(cs, c) - 1)]
    return level


def first_high(edges):
    """The cycle at which the line is first high (None: never)."""
    return next((c for c, v in edges if v), None)


def uart(edges, clk_hz, t_end):
    """([(start cycle, byte)], problems). Reading starts once the line has
    been high; every bit is read in its middle."""
    t = bit(clk_hz)
    out, bad = [], []
    level = lookup(edges)
    pos = first_high(edges)
    if pos is None:
        return out, ["the line never goes high"]
    falls = [c for c, v in edges if v == 0 and c > pos]
    i = 0
    while i < len(falls):
        c0 = falls[i]
        if c0 + 10 * t > t_end + 1:
            bad.append("a character at cycle %d is cut off by the end of the recording" % c0)
            break
        got = [level(c0 + (k + 0.5) * t) for k in range(10)]
        if got[0] != 0:
            bad.append("a pulse at cycle %d is no start bit" % c0)
        if got[9] != 1:
            bad.append("no stop bit in the character at cycle %d" % c0)
        out.append((c0, sum(v << k for k, v in enumerate(got[1:9]))))
        end = c0 + 9.5 * t
        while i < len(falls) and falls[i] <= end:
            i += 1
    return out, bad


def bit_timing(edges, chars, clk_hz):
    """Every edge of a character within EDGE_TOL of a bit of its place, counted
    from the falling edge of the start bit; no stop bit shorter than
    1 - EDGE_TOL of a bit. One cycle is allowed for the recording's grain."""
    t = bit(clk_hz)
    cs = [c for c, _ in edges]
    bad = []
    for n, (c0, _) in enumerate(chars):
        for c in cs[bisect.bisect_right(cs, c0):bisect.bisect_left(cs, c0 + 9.5 * t)]:
            off = c - c0
            if abs(off - round(off / t) * t) > EDGE_TOL * t + 1:
                bad.append("bit timing: an edge %.3f bits into the character at cycle %d" % (off / t, c0))
        if n + 1 < len(chars) and chars[n + 1][0] - c0 < (10 - EDGE_TOL) * t - 1:
            bad.append("bit timing: the stop bit of the character at cycle %d lasts %.3f bits"
                       % (c0, (chars[n + 1][0] - c0) / t - 9))
    return bad


Packet = collections.namedtuple("Packet", "start stop end data")
# start: first start edge; stop: where the terminator's stop bit begins; end: where it ends


def packets(chars, clk_hz):
    """Characters into packets: everything up to and including an FF."""
    t = bit(clk_hz)
    out, cur = [], []
    for c, b in chars:
        cur.append((c, b))
        if b == FF:
            out.append(Packet(cur[0][0], c + 9 * t, c + 10 * t, bytes(x for _, x in cur)))
            cur = []
    return out, (["%d bytes after the last terminator: %s" % (len(cur), bytes(x for _, x in cur).hex())]
                 if cur else [])


# ---------------------------------------------------- what a camera must send

Out = collections.namedtuple("Out", "kind event stop data y")
# kind: "power", "reply", "done", "pass"


def is_syntax_error(m):
    """TASK.md section 4: the packet's format, not the command table."""
    if not 1 <= len(m) <= 14 or any(b >= 0x80 for b in m):
        return True
    if m[0] in (0x01, 0x09):
        return len(m) < 2
    return not (m[0] >> 4 == 2 and len(m) == 1)


def camera_spec(rx, rises, answers):
    """From the packets on RXD, the rising edges of DONE1 and DONE2 and the
    host's inquiry answers: ([Out], [(message, verdict, strict)], addresses)."""
    ev = [(p.end, 0, p) for p in rx] + [(c, 1, y) for y in (1, 2) for c in rises[y]]
    addr, busy = 1, {1: False, 2: False}
    addrs = {1}
    answers = collections.deque(answers)
    out = [Out("power", 0, 0, bytes([0x90, 0x38, FF]), 0)]
    host = []
    for c, what, x in sorted(ev, key=lambda e: (e[0], e[1])):
        z = (8 + addr) << 4
        if what:
            assert busy[x], "judge fault: DONE%d rose with no command in socket %d" % (x, x)
            busy[x] = False
            out.append(Out("done", c, c, bytes([z, 0x50 | x, FF]), x))
            continue
        h, m = x.data[0], x.data[1:-1]

        def reply(*body, y=0):
            out.append(Out("reply", x.end, x.stop, bytes([z, *body, FF]), y))
        if h == 0x88:
            if len(m) == 2 and m[0] == 0x30:
                addr = m[1]
                addrs.add(addr)
                out.append(Out("pass", x.end, x.start, bytes([0x88, 0x30, addr + 1, FF]), 0))
                host.append((m, 0xA0 | addr, True))
            else:
                assert m == b"\x01\x00\x01", "judge fault: broadcast %s" % m.hex()
                busy = {1: False, 2: False}
                out.append(Out("pass", x.end, x.start, x.data, 0))
                host.append((m, 0xA8, True))
        elif h == 0x80 | addr:
            if is_syntax_error(m):
                reply(0x60, 0x02)
                host.append((m, 0xE2, False))
            elif m[0] >> 4 == 2:
                y = m[0] & 15
                if busy.get(y):
                    busy[y] = False
                    reply(0x60, 0x04)
                    host.append((m, 0xE4, True))
                else:
                    reply(0x60, 0x05, y=y)
                    host.append((m, 0xE5, True))
            elif m[0] == 0x09:
                n = answers.popleft()
                data = [answers.popleft() for _ in range(n)]
                if n:
                    reply(0x50, *data)
                else:
                    reply(0x60, 0x41)
                host.append((m, 0xD0, True))
            else:
                y = next((k for k in (1, 2) if not busy[k]), None)
                if y:
                    busy[y] = True
                    reply(0x40 | y)
                    host.append((m, 0xC0 | y, True))
                else:
                    reply(0x60, 0x03)
                    host.append((m, 0xE3, True))
        else:
            out.append(Out("pass", x.end, x.start, x.data, 0))
    assert not answers, "judge fault: %d answer bytes never asked for" % len(answers)
    return out, host, addrs


def host_problems(got, want):
    """The outbox against the records the camera owes its host."""
    i, bad = 0, []
    for n, (m, verdict, strict) in enumerate(want):
        j = i
        while j < len(got) and got[j] < 0x80:
            j += 1
        rec = bytes(got[i:j])
        if j >= len(got):
            bad.append("outbox: record %d (%s, then %02X) missing; the outbox ends %s" % (n, m.hex(), verdict, rec.hex()))
            return bad
        if got[j] != verdict or (strict and rec != m) or len(rec) > 16:
            bad.append("outbox: record %d is %s %02X, expected %s %02X"
                       % (n, rec.hex(), got[j], m.hex() if strict else "(anything)", verdict))
        i = j + 1
    if i < len(got):
        bad.append("outbox: %d bytes too many: %s" % (len(got) - i, bytes(got[i:]).hex()))
    return bad


def names(items):
    return " | ".join(bytes(x).hex(" ") for x in items) or "nothing"


def judge(rec, plan, answers, txd=None):
    """(content problems, timing problems) of a finished run. `rec` gives
    edges(pin), cycle and out; `plan` is the list of packets the judge meant
    to send; `txd` replaces the TXD recording (a broken copy)."""
    clk, t_end = rec.clk_hz, rec.cycle
    t = bit(clk)
    chars, p1 = uart(rec.edges(RXD), clk, t_end)
    rx, p2 = packets(chars, clk)
    assert not p1 + p2 and [p.data for p in rx] == plan, \
        "judge fault or unfinished run: RXD holds %s, planned %s %s" % (names(p.data for p in rx), names(plan), p1 + p2)
    rises = {y: [c for c, v in rec.edges(DONE[y]) if v and c > 0] for y in (1, 2)}
    want, host, addrs = camera_spec(rx, rises, answers)

    e = txd if txd is not None else rec.edges(TXD)
    chars, bad = uart(e, clk, t_end)
    tx, more = packets(chars, clk)
    bad = ["TXD: " + b for b in bad + more]
    late = bit_timing(e, chars, clk)
    own_heads = {(8 + a) << 4 for a in addrs}

    def kind(d):
        if d[0] not in own_heads:
            return "pass"
        return "done" if len(d) == 3 and d[1] >> 4 == 5 and d[1] & 15 else "reply"
    seen = collections.defaultdict(list)
    for i, p in enumerate(tx):
        k = kind(p.data)
        seen[k, p.data[1] & 15 if k == "done" else 0].append((i, p))
    need = collections.defaultdict(list)
    for w in want:
        need["reply" if w.kind == "power" else w.kind, w.y if w.kind == "done" else 0].append(w)
    where = {}
    for key, title in ((("reply", 0), "the camera's own answers"), (("done", 1), "completions of socket 1"),
                       (("done", 2), "completions of socket 2"), (("pass", 0), "packets passed on")):
        g, w = seen[key], need[key]
        if [p.data for _, p in g] != [x.data for x in w]:
            bad.append("%s: TXD holds %s; expected %s" % (title, names(p.data for _, p in g), names(x.data for x in w)))
            continue
        for (i, p), x in zip(g, w):
            where[id(x)] = i
            prev = tx[i - 1].end if i else 0
            if x.kind == "power":
                up = first_high(e)
                if up > HIGH_S * clk + 1:
                    late.append("start: TXD goes high %.2f ms after reset" % (up / clk * 1e3))
                if p.start - up < 10 * t - 1:
                    late.append("start: TXD is high for %.2f bits before the first start bit" % ((p.start - up) / t))
                if p.start > POWERON_S * clk + 1:
                    late.append("late: the power-on message starts %.2f ms after reset" % (p.start / clk * 1e3))
                continue
            wait = p.start - max(x.event, prev)
            if wait > ANSWER_S * clk + 0.3 * t:              # RXD's rate moves its end by up to 0.2 bit
                late.append("late: %s starts %.2f ms after what it answers" % (names([p.data]), wait / clk * 1e3))
            if x.kind != "pass" and p.start < x.stop - 0.5 * t:
                bad.append("%s starts before what it answers is over" % names([p.data]))
    # Fig. 10: a cancel that comes after the end of its command finds the
    # completion already sent
    for n, x in enumerate(want):
        if x.kind == "reply" and x.data[1:3] == b"\x60\x05":
            for c in want[:n]:
                if c.kind == "done" and c.y == x.y and id(c) in where and id(x) in where and where[id(c)] > where[id(x)]:
                    bad.append("no-socket error for socket %d sent before its completion" % x.y)
    bad += host_problems(rec.out[0], host)
    return bad, late


# -------------------------------------------------- the judge's side, on pins

class Listener:
    """A UART receiver on a pin of a running rig, looked at 16 times a bit."""

    def __init__(self, pin, clk_hz):
        self.pin, self.t = pin, bit(clk_hz)
        self.grid = self.t / 16
        self.next = 0.0
        self.state = -2                  # -2: never high yet, -1: idle, 0..9: the bit to read
        self.byte = 0

    def poll(self, rig, now):
        """The byte received at this look, or None. Sets self.next."""
        v = rig.level(self.pin)
        got = None
        if self.state < 0:
            self.next = now + self.grid
            if v:
                self.state = -1
            elif self.state == -1:
                self.state, self.byte = 0, 0
                self.next = now + self.t / 2
            return None
        if self.state == 0 and v:
            self.state = -1
        elif self.state == 9:
            got = self.byte if v else None
            self.state = -1 if v else -2
        else:
            if self.state:
                self.byte |= v << (self.state - 1)
            self.state += 1
            self.next = now + self.t
            return None
        self.next = now + self.grid
        return got


Step = collections.namedtuple("Step", "what data gaps ref wait rep done pas")
# what: "tx" or 1/2 (DONEy rises); ref: "end"/"start" of the last packet on RXD or
# "last" event; wait in bits; rep/done/pas: how many answers, completions and
# passed packets must have been seen on TXD first


class Director:
    """Controller, other cameras and mechanism: a model for a Rig. It plays
    the steps, each when the packets it waits for have been seen on TXD."""

    def __init__(self, script, clk_hz, rate=1.0):
        self.s, self.clk, self.t = script, clk_hz, bit(clk_hz)
        self.tb = self.t / rate                  # the bit on RXD
        self.ears = Listener(TXD, clk_hz)
        self.steps = collections.deque(script.steps)
        self.pins = []                           # [(cycle, pin, level)] still to come, in order
        self.cur = []
        self.n = {"reply": 0, "done": 0, "pass": 0}
        self.seen_at = 0.0
        self.rx_start = self.rx_end = self.last = self.moved = 0.0
        self.high = set()
        self.wake = 0
        self.failed = None
        self.over = None
        self.init = False

    def finished(self, rig):
        return self.over is not None and rig.cycle >= self.over

    def _count(self, now, d):
        if d[0] in self.s.own_heads:
            k = "done" if len(d) == 3 and d[1] >> 4 == 5 and d[1] & 15 else "reply"
        else:
            k = "pass"
        self.n[k] += 1
        self.seen_at = self.moved = now + self.t / 2
        if k == "done" and (d[1] & 15) in self.high:
            y = d[1] & 15
            self.high.discard(y)
            self._pin(now + self.t / 2 + 0.5e-3 * self.clk, DONE[y], 0)

    def _pin(self, c, pin, v):
        bisect.insort(self.pins, (int(round(c)), pin, v))

    def _go(self, st, now):
        ref = {"end": self.rx_end, "start": self.rx_start, "last": self.last}[st.ref]
        at = max(ref, self.seen_at) + st.wait * self.t
        at = max(at, now + 1)
        if st.what != "tx":
            self._pin(at, DONE[st.what], 1)
            self.high.add(st.what)
            self.last = at
            self.moved = max(self.moved, at)
            return
        at = max(at, self.rx_end)
        self.rx_start = at
        lv = 1
        for b, g in zip(st.data, st.gaps):
            at += g * self.t
            for k, v in enumerate(char_levels(b)):
                if v != lv:
                    self._pin(at + k * self.tb, RXD, v)
                    lv = v
            at += 10 * self.tb
        self.rx_end = self.last = at
        self.moved = max(self.moved, at)

    def __call__(self, rig):
        now = rig.cycle
        if not self.init:
            rig.set_ext(RXD, 1)
            rig.set_ext(DONE[1], 0)
            rig.set_ext(DONE[2], 0)
            if now == 0:                          # before the start on the RTL bench
                return
            self.init = True
        if now < self.wake:
            return
        while self.pins and self.pins[0][0] <= now:
            _, pin, v = self.pins.pop(0)
            rig.set_ext(pin, v)
        if now >= self.ears.next:
            b = self.ears.poll(rig, now)
            if b is not None:
                self.cur.append(b)
                if b == FF:
                    self._count(now, self.cur)
                    self.cur = []
        if self.over is None:
            while self.steps:
                st = self.steps[0]
                if self.n["reply"] < st.rep or self.n["done"] < st.done or self.n["pass"] < st.pas:
                    break
                self._go(self.steps.popleft(), now)
            if (not self.steps and self.n["reply"] >= self.s.rep and self.n["done"] >= self.s.done
                    and self.n["pass"] >= self.s.pas and now > self.moved):
                self.over = now + TAIL_S * self.clk
            elif now > self.moved + RUN_STALL_S * self.clk:
                self.failed = ("the controller gave up at %.1f ms: seen on TXD %d answers, %d completions and %d "
                               "passed packets; the next step (%s) wants %d, %d and %d" % (
                                   now / self.clk * 1e3, self.n["reply"], self.n["done"], self.n["pass"],
                                   self._step_name(), *self._wanted()))
                self.over = now
        self.wake = min([self.ears.next] + ([self.pins[0][0]] if self.pins else []))

    def _wanted(self):
        x = self.steps[0] if self.steps else self.s
        return x.rep, x.done, x.pas

    def _step_name(self):
        if not self.steps:
            return "the end"
        st = self.steps[0]
        return "packet " + st.data.hex(" ") if st.what == "tx" else "DONE%d rises" % st.what


class Host:
    """Answers each inquiry when its verdict D0 is in the outbox, 0.4 ms later."""

    def __init__(self, answers, clk_hz):
        self.left = collections.deque(answers)
        self.delay = 0.4e-3 * clk_hz
        self.read = 0
        self.due = []
        self.wake = 0

    def __call__(self, rig):
        out = rig.out[0]
        while self.read < len(out):
            if out[self.read] == 0xD0:
                self.due.append(rig.cycle + self.delay)
            self.read += 1
        while self.due and self.due[0] <= rig.cycle and self.left:
            self.due.pop(0)
            n = self.left.popleft()
            rig.send([n] + [self.left.popleft() for _ in range(n)])
        self.wake = self.due[0] if self.due else rig.cycle + 50


# ------------------------------------------------------------------- scripts

class Script:
    """Builds a legal run: what the controller, the other cameras and the
    mechanism do, under the rules TASK.md gives (section 6)."""

    def __init__(self, seed):
        self.r = random.Random(seed)
        self.addr, self.busy = 1, {1: False, 2: False}
        self.steps, self.plan, self.answers = [], [], []
        self.own_heads = {0x90}
        self.rep, self.done, self.pas = 1, 0, 0   # what TXD must have shown so far
        self.quiet = True                         # an inquiry is open: nothing may pass
        self.row = 0                              # passing packets sent without a pause
        self.addrs_ahead = ()

    # one packet on RXD
    def tx(self, data, ref="end", wait=None, rep=None, done=None, pas=None):
        r = self.r
        style = r.random()
        gaps = [0.0] + [0.0 if style < 0.6 else r.uniform(0, 3) if style < 0.9 or len(data) > 8 else r.uniform(0, 20)
                        for _ in data[1:]]
        self.steps.append(Step("tx", bytes(data), gaps, ref, r.uniform(2, 25) if wait is None else wait,
                               self.rep if rep is None else rep, self.done if done is None else done,
                               self.pas if pas is None else pas))
        self.plan.append(bytes(data))

    def address_set(self, w):
        self.tx([0x88, 0x30, w, FF], wait=20)
        self.addr = w
        self.own_heads.add((8 + w) << 4)
        self.pas += 1
        self.quiet, self.row = False, 0

    def if_clear(self):
        self.tx([0x88, 0x01, 0x00, 0x01, FF], wait=20)
        self.busy = {1: False, 2: False}
        self.pas += 1
        self.row = 0

    def me(self, m, **kw):
        """A packet to this camera that gets one answer."""
        self.tx([0x80 | self.addr, *m, FF], **kw)
        self.rep += 1
        self.quiet, self.row = False, 0

    def command(self, m=None, n=None):
        """A command; the controller has seen everything before it."""
        r = self.r
        if m is None:
            n = n or r.choice([2, 3, 4, 5, 9, 13, 14])
            m = [0x01, r.randrange(1, 0x80)] + [r.randrange(0x80) for _ in range(n - 2)]
        self.me(m)
        y = next((k for k in (1, 2) if not self.busy[k]), None)
        if y:
            self.busy[y] = True
        return y

    def inquiry(self, n=None, m=None, wait=None):
        r = self.r
        n = r.randrange(0, 14) if n is None else n
        self.me(m or [0x09, r.randrange(1, 0x80)] + [r.randrange(0x80) for _ in range(r.choice([1, 1, 1, 2, 5, 12]))],
                done=max(0, self.done - r.randrange(2)) if wait is None else None, wait=wait)
        self.answers += [n] + [r.randrange(0x80) for _ in range(n)]
        self.quiet = True

    def cancel(self, y):
        self.me([0x20 | y])
        if y in self.busy:
            self.busy[y] = False

    def finish(self, y, ref="last", wait=None, rep=None, pas=None):
        """DONEy rises. By default 2 ms or more after everything else is over."""
        self.steps.append(Step(y, b"", (), ref, self.r.uniform(20, 40) if wait is None else wait,
                               self.rep if rep is None else rep, 0, self.pas if pas is None else pas))
        self.busy[y] = False
        self.done += 1

    def other(self, n=None):
        """A packet that is not for this camera: the controller's to another
        one, or another camera's to the controller."""
        r = self.r
        kinds = [0x80 | a for a in range(1, 8) if a != self.addr]
        never = self.own_heads | {(8 + a) << 4 for a in self.addrs_ahead}
        kinds += [z for z in range(0x90, 0x100, 0x10) if z not in never]
        n = n or r.choice([1, 1, 2, 2, 3, 5, 8, 14])
        return [r.choice(kinds)] + [r.randrange(0x80) for _ in range(n)] + [FF]

    def passing(self, n=None, ref="end", wait=None, now=False):
        """A passing packet. now=True: without waiting for this camera's own
        answers (it meets them on TXD)."""
        if self.quiet or self.row >= 2:
            now = False
        kw = dict(rep=self.steps[-1].rep, done=0, pas=self.steps[-1].pas) if now else {}
        self.tx(self.other(n), ref=ref, wait=wait if wait is not None else self.r.choice([0, 0, 0.5, 3, 11]), **kw)
        self.row = self.row + 1 if now else 1
        self.pas += 1
        if not now:
            self.quiet = False

    def late_cancel(self, y):
        """Fig. 10: the cancel is on its way when the command ends."""
        self.tx([0x80 | self.addr, 0x20 | y, FF], wait=self.r.uniform(20, 30))
        self.steps.append(Step(y, b"", (), "start", self.r.uniform(1, 9), self.rep, 0, self.pas))
        self.rep += 1
        self.busy[y] = False
        self.done += 1
        self.row = 0

    def bad(self, which):
        """A corrupted or malformed packet to this camera: syntax error."""
        r = self.r
        ok = [0x01, r.randrange(1, 0x80)] + [r.randrange(0x80) for _ in range(r.choice([1, 2, 3, 7, 11]))]
        if which == "bit 7":                       # one bit of a good command flipped on the way
            i = r.randrange(len(ok))
            ok[i] |= 0x80
            if ok[i] == FF:
                ok[i] = 0xFE
        elif which == "com-mode":
            ok[0] = r.choice([0x02, 0x03, 0x05, 0x08, 0x0A, 0x11, 0x19, 0x41, 0x7F])
        elif which == "empty":
            ok = []
        elif which == "no category":
            ok = [r.choice([0x01, 0x09])]
        elif which == "too long":
            ok = [r.choice([0x01, 0x09])] + [r.randrange(1, 0x80) for _ in range(r.choice([14, 15, 19]))]
        else:
            raise ValueError(which)
        self.me(ok)


BAD = ("bit 7", "com-mode", "empty", "no category", "too long")


def short_session(k):
    """About 80 bytes: one pass over the protocol, for the two real clocks."""
    s = Script(1000 + k)
    s.addrs_ahead = (3, 6)
    s.address_set((3, 6)[k % 2])
    if k % 2 == 0:
        s.command([0x01, 0x04, 0x07, 0x02])                 # CAM_Zoom Tele
        s.passing(n=2, wait=0, now=True)                    # meets the ACK
        s.command([0x01, 0x06, 0x01, 0x18, 0x14, 0x03, 0x01])   # Pan-tiltDrive Up
        s.finish(2)
        s.passing(n=4, ref="last", wait=6, now=True)        # meets the completion
        s.inquiry(n=13, wait=20)
        s.finish(1, ref="end", wait=45, rep=s.rep - 1)      # ends while the answer goes out
        s.cancel(1)                                         # too late: no socket
    else:
        s.if_clear()
        s.command(n=2)
        s.command(n=14)
        s.command(n=3)                                      # buffer full
        s.passing(n=6)
        s.finish(1, ref="start", wait=30, rep=s.rep, pas=s.pas - 1)   # during a passing packet
        s.late_cancel(2)
        s.inquiry(n=4)
    return s


def error_session(k):
    """Every kind of refused packet, among good ones."""
    s = Script(2000 + k)
    w = 1 + (3 * k) % 7
    s.addrs_ahead = (w,)
    s.address_set(w)
    kinds = list(BAD)
    s.r.shuffle(kinds)
    s.bad(kinds[0])
    s.command()
    s.bad(kinds[1])
    s.passing(n=1, wait=0, now=True)
    s.cancel(s.r.choice([2, 0, 3, 15]))                     # nothing there
    s.command()
    s.command()                                             # buffer full
    s.bad(kinds[2])                                         # wrong and full: syntax error wins
    s.inquiry(n=0)                                          # the host refuses: not executable
    s.cancel(1)
    s.command()                                             # socket 1 again
    s.bad(kinds[3])
    s.finish(2)
    s.finish(1)
    s.bad(kinds[4])
    s.cancel(1)
    s.command()
    s.finish(1)
    return s


def error_short(k):
    s = Script(3000 + k)
    s.addrs_ahead = (5,)
    s.address_set(5)
    s.bad(BAD[k % 2])
    s.command(n=3)
    s.command(n=4)
    s.command(n=3)
    s.cancel(2)
    s.cancel(2)
    s.bad(BAD[2 + k % 2])
    return s


def random_session(seed, steps=45):
    s = Script(seed)
    r = s.r
    ws = [1 + (seed + 2 * i) % 7 for i in range(2)]
    s.addrs_ahead = tuple(ws)
    s.address_set(ws[0])
    s.if_clear()
    for i in range(steps):
        if i == steps // 2:
            s.if_clear()
            s.address_set(ws[1])
        on = [y for y in (1, 2) if s.busy[y]]
        what = r.choice(["cmd", "cmd", "cmd", "inq", "inq", "pass", "pass", "pass", "cancel", "bad", "clear", "end",
                         "end", "end"])
        if what == "cmd":
            s.command()
            for _ in range(r.randrange(3)):
                s.passing(now=True)
        elif what == "inq":
            s.inquiry()
            on = [y for y in (1, 2) if s.busy[y]]
            if on and r.random() < 0.6:                     # DONE while the answer is due or on TXD
                s.finish(r.choice(on), ref="end", wait=r.uniform(21, 150), rep=s.rep - 1)
        elif what == "pass":
            s.passing()
            if on and r.random() < 0.6:                     # DONE while the packet passes
                s.finish(r.choice(on), ref="start", wait=r.uniform(20, 70), pas=s.pas - 1)
                if r.random() < 0.5:
                    s.passing(now=True)
        elif what == "cancel":
            y = r.choice(on) if on and r.random() < 0.8 else r.choice([0, 1, 2, 3, 9])
            if y in on and r.random() < 0.4:
                s.late_cancel(y)
            else:
                s.cancel(y)
                if r.random() < 0.5:
                    s.passing(n=r.choice([1, 2]), wait=0, now=True)
        elif what == "bad":
            s.bad(r.choice(BAD))
        elif what == "clear" and r.random() < 0.4:
            s.if_clear()
        elif what == "end" and on:
            s.finish(r.choice(on))
            if len(on) == 2 and r.random() < 0.6:           # the other one 2 to 4 ms later
                s.finish(3 - s.steps[-1].what)
            if r.random() < 0.7:
                s.passing(ref="last", wait=r.uniform(0, 45), now=True)
    return s


# ---------------------------------------------------------------- running

def play(rig, script, rate=1.0, preload=True):
    d = rig.add(Director(script, rig.clk_hz, rate))
    if preload:
        rig.send(script.answers)
    else:
        rig.add(Host(script.answers, rig.clk_hz))
    rig.run(until=d.finished, limit=int(4.0 * rig.clk_hz))
    assert d.over is not None, "judge fault: the run did not end"
    return d


def run_fw(script, clk_hz, rate=1.0, preload=True, path=None):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=512)
    d = play(rig, script, rate, preload)
    assert not d.failed, d.failed
    return rig


@functools.lru_cache(maxsize=None)
def short_run(clk_hz, k):
    """The short session k on the firmware; tests in one process share it."""
    s = short_session(k)
    return run_fw(s, clk_hz, preload=bool(k)), s


def verdict(rig, script, txd=None):
    return judge(rig, script.plan, script.answers, txd)


def show(problems):
    return "%d problems:\n" % len(problems) + "\n".join(problems[:8])


# ------------------------------------------------------ tests of the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_visca_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)
    assert words <= 512
    pj.assemble(pj.fw_path(FW), RTL_CLK_HZ, max_words=512)
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


@pytest.mark.parametrize("k", (0, 1))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_visca_decodes(clk_hz, k):
    bad, _ = verdict(*short_run(clk_hz, k))
    assert not bad, show(bad)


@pytest.mark.parametrize("seed", range(9))
def test_visca_decodes_long(seed):
    """Random sessions at RTL_CLK_HZ, the controller's rate 2 % low, right
    and 2 % high in turn; the host answers in time or has the answers ready."""
    s = random_session(seed)
    bad, late = verdict(run_fw(s, RTL_CLK_HZ, (0.98, 1.0, 1.02)[seed % 3], preload=bool(seed % 2)), s)
    assert not bad + late, show(bad + late)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_visca_uart_layer(clk_hz, tmp_path):
    """sigrok's uart decoder reads the same bytes from TXD as the judge."""
    rig, _ = short_run(clk_hz, 0)
    mine, _ = uart(rig.edges(TXD), clk_hz, rig.cycle)
    data, problems = sigrok_bytes(rig, tmp_path / "t.vcd")
    assert not problems, problems[:5]
    assert mine and data == bytes(b for _, b in mine)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_visca_timing(clk_hz):
    _, late = verdict(*short_run(clk_hz, 0))
    assert not late, show(late)


@pytest.mark.parametrize("k", (0, 1))
def test_visca_errors(k):
    s = error_short(k)
    bad, late = verdict(run_fw(s, pj.CLOCKS[k]), s)
    assert not bad + late, show(bad + late)


@pytest.mark.parametrize("k", range(6))
def test_visca_errors_all(k):
    s = error_session(k)
    bad, late = verdict(run_fw(s, RTL_CLK_HZ, (1.02, 0.98, 1.0)[k % 3], preload=bool(k % 2)), s)
    assert not bad + late, show(bad + late)


def test_visca_broken():
    rig, s = short_run(RTL_CLK_HZ, 0)
    bad, late = verdict(rig, s)
    assert not bad + late, show(bad + late)
    copies_fail(rig, s)


# --------------------------------------------------------------- broken copies

def broken_copies(rig):
    """[(name, TXD edges, which list must hold a problem, a word in it)].
    Each edit is placed from the recording's own characters and packets and
    from the limit itself, so it is wrong for every firmware the sheet allows."""
    clk, t = rig.clk_hz, bit(rig.clk_hz)
    e = rig.edges(TXD)
    chars, _ = uart(e, clk, rig.cycle)
    pk, _ = packets(chars, clk)
    out = []
    # one data bit of a character inverted, its whole cell as the edges have it
    for n in (0, 1, 2, len(chars) // 2, len(chars) - 1):
        c0, b = chars[n]
        for k in (1, 4, 8):
            out.append(("bit %d of character %d" % (k - 1, n), cell(e, c0, k, t), 0, ""))
    # an edge moved to EDGE_TOL + 0.05 of a bit from its place
    c0, b = next((c, b) for c, b in chars if b & 3 == 2)     # rises after data bit 0
    for sign in (1, -1):
        to = int(round(c0 + (2 + sign * (EDGE_TOL + 0.05)) * t))
        old = min((c for c, v in e if v and c > c0), key=lambda c: abs(c - c0 - 2 * t))
        out.append(("an edge %+.2f bit off" % (sign * (EDGE_TOL + 0.05)),
                    [(to if c == old else c, v) for c, v in e], 1, "bit timing"))
    # a packet missing: the line stays high
    p = pk[len(pk) // 2]
    out.append(("a packet missing", [x for x in e if not p.start <= x[0] < p.end - 0.5 * t], 0, ""))
    # the last packet later than the answer limit allows, from the packet before
    # it and the last event on the inputs
    q, last = pk[-2], pk[-1]
    ev = max([c for y in (1, 2) for c, v in rig.edges(DONE[y]) if v] +
             [x.end for x in packets(uart(rig.edges(RXD), clk, rig.cycle)[0], clk)[0]])
    shift = int(max(q.end, ev) + (ANSWER_S + 0.5e-3) * clk - last.start)
    assert shift > 0 and last.end + shift < rig.cycle, "judge fault: no room for the late copy"
    out.append(("the last packet late", [(c + shift if c >= last.start else c, v) for c, v in e], 1, "late"))
    # TXD low for longer than allowed after reset
    up = int((HIGH_S + 0.2e-3) * clk)
    if up < chars[0][0]:
        out.append(("TXD high late", [(0, 0), (up, 1)] + [x for x in e if x[0] > max(up, first_high(e))], 1, "start"))
    return out


def cell(e, c0, k, t):
    """Bit k of the character at c0 inverted: between the edges that bound its
    cell where there are any, else between their nominal places."""
    def near(x):
        c = min((c for c, _ in e), key=lambda c: abs(c - x))
        return c if abs(c - x) < 0.25 * t else int(round(x))
    return pj.invert(e, near(c0 + k * t), near(c0 + (k + 1) * t))


def copies_fail(rig, script):
    copies = broken_copies(rig)
    assert len(copies) >= 18
    for name, txd, which, word in copies:
        got = verdict(rig, script, txd)[which]
        assert any(word in g for g in got), "broken copy not caught: %s (%s)" % (name, got[:3])


# ---------------------------------------------------- the judge's own camera

class ModelCamera:
    """A right device for the self-checks, with its choices at any point of
    the sheet's limits: `delay` before its own answers, `skew` of the edges in
    bits, passing packets cut through or stored first, own packets before or
    after waiting ones."""

    def __init__(self, clk_hz, delay=0.0, skew=0.0, store=False, own_first=False, high=0.0, power=1.2e-3):
        self.clk, self.t = clk_hz, bit(clk_hz)
        self.delay, self.skew, self.store, self.own_first = delay * clk_hz, skew, store, own_first
        self.ears = Listener(RXD, clk_hz)
        self.high, self.power = high * clk_hz, power * clk_hz
        self.addr, self.busy = 1, {1: False, 2: False}
        self.own = [(self.power, bytes([0x90, 0x38, FF]))]
        self.through = []                       # [(ready, byte)] of passing packets
        self.pkt = []
        self.forward = False
        self.line = []                          # [(cycle, level)] still to drive
        self.free = 0.0
        self.src = None                         # what holds TXD inside a packet: "own" or "pass"
        self.sending = []
        self.ask = None
        self.inbox = collections.deque()
        self.wake = 0
        self.held = 0                           # the most passing bytes that ever waited

    def _byte(self, rig, now, b):
        end = now + self.t / 2
        self.pkt.append(b)
        if len(self.pkt) == 1:
            self.forward = b != 0x80 | self.addr
        elif len(self.pkt) == 3 and self.pkt[:2] == [0x88, 0x30]:
            self.addr = b
            b += 1
        if self.forward:
            self.through.append([now, b])
            self.held = max(self.held, len(self.through))
            if self.store:
                for x in self.through[-len(self.pkt):]:
                    x[0] = float("inf") if b != FF else end + self.delay
        if b != FF:
            return
        p, self.pkt = self.pkt, []
        m = p[1:-1]
        if p[0] == 0x88:
            if m[0] == 1:
                self.busy = {1: False, 2: False}
            rig.out[0] += m + [0xA0 | self.addr if m[0] == 0x30 else 0xA8]
            return
        if self.forward:
            return
        self._mine(rig, m, end)

    def _mine(self, rig, m, end):
        z, out = (8 + self.addr) << 4, rig.out[0]

        def say(*body):
            self.own.append((end + self.delay, bytes([z, *body, FF])))
        good = [b for b in m[:14] if b < 0x80]
        if not m or len(good) != len(m) or m[0] in (1, 9) and len(m) == 1 or m[0] not in (1, 9) and m[0] >> 4 != 2:
            out += good + [0xE2]
            say(0x60, 2)
        elif m[0] >> 4 == 2:
            hit = self.busy.get(m[0] & 15, False)
            if hit:
                self.busy[m[0] & 15] = False
            out += m + [0xE4 if hit else 0xE5]
            say(0x60, 4 if hit else 5)
        elif m[0] == 9:
            out += m + [0xD0]
            self.ask = (end, z)
        elif not self.busy[1] or not self.busy[2]:
            y = 1 if not self.busy[1] else 2
            self.busy[y] = True
            out += m + [0xC0 | y]
            say(0x40 | y)
        else:
            out += m + [0xE3]
            say(0x60, 3)

    def _start(self, now, b):
        """One character on TXD from now, its edges skewed alternately."""
        lv, sign = 1, 1
        for k, v in enumerate(char_levels(b)):
            if v != lv:
                self.line.append((int(round(now + (k + (sign * self.skew if k else 0)) * self.t)), v))
                sign, lv = -sign, v
        self.free = int(now) + int(10 * self.t + 0.999)

    def __call__(self, rig):
        now = rig.cycle
        if now >= self.high and rig.uo == 0 and not self.line and self.free == 0.0:
            rig.drive(1)
            self.free = now
        if now >= self.ears.next:
            b = self.ears.poll(rig, now)
            if b is not None:
                self._byte(rig, now, b)
        for y in (1, 2):
            if self.busy[y] and rig.level(DONE[y]):
                self.busy[y] = False
                self.own.append((now + self.delay, bytes([(8 + self.addr) << 4, 0x50 | y, FF])))
        if self.ask and self.inbox and len(self.inbox) > self.inbox[0]:
            end, z = self.ask
            self.ask = None
            d = [self.inbox.popleft() for _ in range(self.inbox[0] + 1)][1:]
            self.own.append((max(now, end + self.delay), bytes([z] + ([0x50] + d if d else [0x60, 0x41]) + [FF])))
        while self.line and self.line[0][0] <= now:
            rig.drive(self.line.pop(0)[1])
        if now >= self.free and not self.line:
            if self.src == "own":
                self._start(now, self.sending.pop(0))
                self.src = "own" if self.sending else None
            else:
                p = self.through and self.through[0][0] <= now
                o = self.src is None and self.own and self.own[0][0] <= now
                if o and (self.own_first or not self.through):
                    self.sending = list(self.own.pop(0)[1])
                    self._start(now, self.sending.pop(0))
                    self.src = "own"
                elif p:
                    b = self.through.pop(0)[1]
                    self._start(now, b)
                    self.src = "pass" if b != FF else None
        self.wake = min([self.ears.next, now + self.t / 32] + ([self.line[0][0]] if self.line else []))


class ModelRig(pj.Rig):
    """proto_judge.Rig's interface with ModelCamera in the chip's place. Time
    jumps to the next cycle at which a model has something to do."""

    class _Pads:
        cycle = 0
        ext_uio, ext_ui, uo = 0xFF, 0, 0

        def pad(self):
            return self.ext_uio | self.ext_ui << 8 | self.uo << TXD

    def __init__(self, clk_hz, **kw):
        self.clk_hz, self.m = int(clk_hz), self._Pads()
        self.out = {0: [], 1: []}
        self.trace = [(0, self.m.pad())]
        self.cam = ModelCamera(clk_hz, **kw)
        self.models = [self.cam]

    @property
    def uo(self):
        return self.m.uo

    def drive(self, v):
        self.m.uo = v

    def send(self, data, tid=0):
        self.cam.inbox.extend(data)

    def step(self):
        for f in self.models:
            f(self)
        self.m.cycle = max(self.m.cycle + 1, int(min(f.wake for f in self.models) + 0.999))
        p = self.m.pad()
        if p != self.trace[-1][1]:
            self.trace.append((self.cycle_was + 1, p))
        self.cycle_was = self.m.cycle

    cycle_was = 0


DEVICES = {
    "fast": {},
    "middle": dict(delay=8e-3, skew=0.05, power=8e-3, high=0.4e-3),
    "slow": dict(delay=ANSWER_S - 0.1e-3, skew=EDGE_TOL - 0.002, power=POWERON_S - 0.1e-3, high=HIGH_S - 0.02e-3),
    "slow store": dict(delay=ANSWER_S - 0.1e-3, skew=-EDGE_TOL + 0.002, power=POWERON_S - 0.1e-3, store=True),
    "own first": dict(delay=2e-3, own_first=True, skew=-0.05),
}


@pytest.mark.parametrize("name", DEVICES)
def test_visca_selfcheck_model(name):
    """Right devices at both ends and in the middle of the limits pass every
    check, and every broken copy of each of them is caught."""
    for clk, rate, s in ((RTL_CLK_HZ, 1.0, short_session(0)), (RTL_CLK_HZ, 1.0, short_session(1)),
                         (pj.CLOCKS[1], 1.02, short_session(0)), (pj.CLOCKS[0], 0.98, error_short(1)),
                         (RTL_CLK_HZ, 0.98, error_session(2)), (RTL_CLK_HZ, 1.02, error_session(5))):
        rig = ModelRig(clk, **DEVICES[name])
        d = play(rig, s, rate, preload=rate == 1.0)
        assert not d.failed, d.failed
        bad, late = verdict(rig, s)
        assert not bad + late, show(bad + late)
        copies_fail(rig, s)
        rules_kept(rig)


@pytest.mark.parametrize("seed", range(9))
def test_visca_selfcheck_sessions(seed):
    """The long sessions keep the sheet's rules and are met by every device."""
    s = random_session(seed)
    for name in DEVICES:
        rig = ModelRig(RTL_CLK_HZ, **DEVICES[name])
        d = play(rig, s, (0.98, 1.0, 1.02)[seed % 3], preload=bool(seed % 2))
        assert not d.failed, "%s: %s" % (name, d.failed)
        bad, late = verdict(rig, s)
        assert not bad + late, name + ": " + show(bad + late)
        rules_kept(rig)


def rules_kept(rig):
    """The judge's own promises (TASK.md section 6), on the recording."""
    clk, t = rig.clk_hz, bit(rig.clk_hz)
    rx, _ = packets(uart(rig.edges(RXD), clk, rig.cycle)[0], clk)
    tx, _ = packets(uart(rig.edges(TXD), clk, rig.cycle)[0], clk)
    rises = sorted(c for y in (1, 2) for c, v in rig.edges(DONE[y]) if v)
    addr, mine, asked = 1, [], []
    for p in rx:
        if p.data[0] == 0x88 or p.data[0] == 0x80 | addr:
            mine.append(p)
            if p.data[1] == 9 and not is_syntax_error(p.data[1:-1]):
                asked.append(p)
        if p.data[:2] == b"\x88\x30":
            addr = p.data[2]
        elif p.data[0] not in (0x88, 0x80 | addr):
            assert 3 <= len(p.data) <= 16
    for a, b in zip(rises, rises[1:]):
        assert b - a >= 19 * t, "two DONE edges %.2f ms apart" % ((b - a) / clk * 1e3)
    for c in rises:
        assert all(abs(c - p.end) >= 19 * t for p in mine), "DONE too near the end of a packet"
    for y in (1, 2):
        for c in (c for c, v in rig.edges(DONE[y]) if v):
            ack = [q for q in tx if q.start < c and q.data[0] & 0x8F == 0x80 and q.data[1:] == bytes([0x40 | y, FF])]
            assert ack and c - ack[-1].end >= 19 * t, "DONE%d too soon after its ACK" % y
    for p in asked:
        ans = next(q for q in tx if q.start >= p.stop - t and q.data[0] & 0x8F == 0x80
                   and (q.data[1] == 0x50 or q.data[1:3] == b"\x60\x41"))
        assert not any(p.end <= q.start < ans.end for q in rx), "a packet on RXD while an inquiry is open"


# ------------------------------------------------------------- other self-checks

def packet_edges(rows, clk_hz, idle=20):
    """Packets one after the other as a waveform: (edges, end)."""
    t = bit(clk_hz)
    at, e = idle * t, [(0, 1)]
    for p in rows:
        for b in p:
            for k, v in enumerate(char_levels(b)):
                if v != e[-1][1]:
                    e.append((int(round(at + k * t)), v))
            at += 10 * t
        at += 5 * t
    return e, int(at + idle * t)


# (sent to the camera, its answers, state and events), as the sources print them
EXAMPLES = [
    # EVI-D80/D90 p. 27, "VISCA Command/ACK Protocol", for the camera at address 1
    ("81 01 04 38 02 FF", ["90 41 FF", "90 51 FF"], "done"),
    ("81 01 04 38 02 FF", ["90 42 FF", "90 52 FF"], "done one busy"),
    ("81 01 04 38 02 FF", ["90 60 03 FF"], "both busy"),
    ("81 09 04 38 FF", ["90 50 02 FF"], "answer 02"),
    # EVI-D30/D31 p. 4, 8: address set hands on the next address, IF_Clear comes back as it was sent
    ("88 30 01 FF", ["88 30 02 FF"], ""),
    ("88 01 00 01 FF", ["88 01 00 01 FF"], ""),
    # EVI-D30/D31 p. 4: error codes z0 60 0n FF
    ("81 21 FF", ["90 60 04 FF"], "one busy"),
    ("81 21 FF", ["90 60 05 FF"], ""),
    # EVI-D30/D31 p. 11: CAM_ZoomPosInq with 03FF (Tele)
    ("81 09 04 47 FF", ["90 50 00 03 0F 0F FF"], "answer 00 03 0F 0F"),
]


def test_visca_selfcheck_vectors():
    """The sources' own packets through the judge's encoder, UART decoder and
    camera; the character of the EVI-D80/D90's Fig. 3 bit for bit."""
    clk = pj.CLOCKS[0]
    assert char_levels(0x88) == [0, 0, 0, 0, 1, 0, 0, 0, 1, 1]      # start, bit 0 ... bit 7, stop
    first = [0x81, 0x01, 0x04, 0x07, 0x02, FF]
    for text, want, state in EXAMPLES:
        rows = [first] * (2 if "both" in state else 1 if "one busy" in state else 0) + [list(bytes.fromhex(text))]
        e, end = packet_edges(rows, clk)
        chars, bad = uart(e, clk, end)
        rx, more = packets(chars, clk)
        assert not bad + more + bit_timing(e, chars, clk)
        assert [list(p.data) for p in rx] == rows
        y = 2 if "one busy" in state else 1
        rises = {1: [], 2: []}
        if state.startswith("done"):
            rises[y] = [end]
        ans = list(bytes.fromhex(state[7:])) if state.startswith("answer") else []
        out, _, _ = camera_spec(rx, rises, [len(ans)] + ans if ans else [])
        assert [x.data for x in out][1 + len(rows) - 1:] == [bytes.fromhex(w) for w in want], text
        assert packets(uart(cell(e, chars[-2][0], 1, bit(clk)), clk, end)[0], clk)[0] != rx


def sigrok_bytes(rig, path):
    anns = pj.decode(rig.vcd(path, {"tx": TXD}, res_ns=1000), ["uart:rx=tx:baudrate=%d" % BAUD])
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text]
    return bytes(int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2), problems


@pj.need_sigrok()
def test_visca_selfcheck_uart_layer(tmp_path):
    """sigrok and the judge read the same bytes from the judge's own camera,
    at both ends of the edge limit."""
    for name in ("fast", "slow", "slow store"):
        s = short_session(1)
        rig = ModelRig(RTL_CLK_HZ, **DEVICES[name])
        play(rig, s)
        data, problems = sigrok_bytes(rig, tmp_path / "m.vcd")
        assert not problems, problems[:5]
        assert data == bytes(b for _, b in uart(rig.edges(TXD), rig.clk_hz, rig.cycle)[0])


def test_visca_selfcheck_wrong_cameras():
    """Devices that get one rule wrong fail."""
    def no_forward(cam):
        cam.through = type("Drop", (list,), {"append": lambda self, x: None})()

    def deaf_to_done(cam):
        cam.busy = type("Deaf", (dict,), {"__getitem__": lambda self, k: False})(cam.busy)
    for spoil in (no_forward, deaf_to_done):
        s = short_session(0)
        rig = ModelRig(RTL_CLK_HZ)
        spoil(rig.cam)
        d = play(rig, s)
        assert d.failed
    s = short_session(1)                                    # an answer 1 ms over the limit
    rig = ModelRig(RTL_CLK_HZ, delay=ANSWER_S + 1e-3)
    assert not play(rig, s).failed
    bad, late = verdict(rig, s)
    assert not bad and any("late" in x for x in late)
    s = short_session(0)                                    # edges past the limit
    rig = ModelRig(RTL_CLK_HZ, skew=EDGE_TOL + 0.02)
    play(rig, s)
    assert any("bit timing" in x for x in verdict(rig, s)[1])
    s = short_session(0)                                    # the outbox one byte wrong
    rig = ModelRig(RTL_CLK_HZ)
    play(rig, s)
    rig.out[0][5] ^= 1
    assert any("outbox" in x for x in verdict(rig, s)[0])


def test_visca_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    with pytest.raises(AssertionError, match="gave up"):
        run_fw(short_session(0), RTL_CLK_HZ, path=str(null))
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(str(null), RTL_CLK_HZ)
    run_case(rig, case)
    with pytest.raises(AssertionError):
        case["check"](rig)


# ------------------------------------------------------------------ RTL case

def rtl_script():
    """Power-on, address set, a command whose ACK meets a passing packet, its
    completion, one inquiry: every kind of packet once, in about 30 bytes."""
    s = Script(77)
    s.addrs_ahead = (2,)
    s.address_set(2)
    s.command([0x01, 0x06, 0x04])                           # Pan-tiltDrive Home
    s.passing(n=1, wait=0, now=True)
    s.finish(1, wait=20)
    s.inquiry(m=[0x09, 0x04, 0x47], n=4, wait=2)            # CAM_ZoomPosInq
    s.steps = [st._replace(gaps=[0.0] * len(st.data)) for st in s.steps]
    return s


def rtl_words():
    try:
        pj.assemble(pj.fw_path(FW), RTL_CLK_HZ, max_words=256)
        return 256
    except (ValueError, OSError):
        return 512


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """One short exchange. At RTL_CLK_HZ it is 140,000 cycles (58 ms) long."""
    s = rtl_script()

    def check(rig):
        bad, late = verdict(rig, s)
        assert not bad + late, show(bad + late)
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(s.answers), models=[Director(s, clk_hz)],
                cycles=int(RTL_RUN_S * clk_hz), pins={"txd": TXD, "rxd": RXD, "done1": DONE[1], "done2": DONE[2]},
                max_words=rtl_words(), drain=True, check=check)


RTL_RUN_S = 58.4e-3


def run_case(rig, case):
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])


def test_visca_rtl_case():
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    run_case(rig, case)
    case["check"](rig)


@pytest.mark.parametrize("delay", (0.0, 3e-3))
def test_visca_selfcheck_rtl_case(delay):
    """The run is long enough for a camera that answers within 3 ms."""
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16
    rig = ModelRig(RTL_CLK_HZ, delay=delay, power=max(delay, 1.2e-3), store=delay > 0)
    run_case(rig, case)
    case["check"](rig)
    tx = packets(uart(rig.edges(TXD), rig.clk_hz, rig.cycle)[0], rig.clk_hz)[0]
    assert rig.cycle - tx[-1].end >= 3000, "%d cycles left" % (rig.cycle - tx[-1].end)
