"""Hidden judge of round 2 protocol R2-26, xpressnet (Lenz XpressNet).

The firmware is an XpressNet device on the 62.5 kbit/s RS-485 bus; the
judge's Python model is the command station (and the other devices) on
the pins. TASK.md states every limit; facts.md (KR26.n) the sources.

The judge reads the recorded pads only: its own decoder turns the edges of
RXD (the bus as the device hears it) and of the bus the device drives (TXD
while DE is 1, else 1) into 9-bit characters, those into calls, messages and
answers. sigrok's uart decoder (9 data bits) must read the same characters.
What the host reads from the outbox is compared with the script and with
what the recording of RXD says a device must report.
"""

import collections
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/xpressnet.s"
RXD, TXD, DE = 11, 21, 22           # ui3, uo5, uo6
BIT_US = 16.0                       # 62.5 kbit/s (KR26.1)
CHAR = 11                           # 1 start, 9 data, 1 stop (KR26.2)
RATE_TOL = 0.015                    # the station's bit time (KR26.17)
WINDOW_US = 80.0                    # the window closes (KR26.9)
STATION_WAIT_US = 120.0             # the station listens this long (KR26.8)
EDGE_US = 0.32                      # TASK.md: device's edges on the bit grid
TAIL_US = 32.0                      # TASK.md: DE released after the last stop bit
TURN_US = 48.0                      # TASK.md: the station's earliest next character
START_US = 300.0                    # TASK.md: first character after the reset
REPORT_US = 500.0                   # TASK.md: end pair after the last character
END_US = 1000.0                     # TASK.md: run goes on after the station's last
RTL_CLK_HZ = 24_000_000             # TASK.md: the third clock

GOOD, BADXOR, CUT = 0, 1, 2
T_MSG, T_CALL, T_END = 0, 1, 2
K_ACK, K_TBD, K_INQ, K_MSG = 0, 1, 2, 3   # bits 6:5 of the call byte

Char = collections.namedtuple("Char", "start value ok")    # value: 9 bits


# ------------------------------------------------------------ the protocol

def call_byte(kind, ga):
    """P k k A A A A A, bit 7 makes the number of ones even (KR26.4)."""
    b = (kind << 5) | ga
    return b | ((bin(b).count("1") & 1) << 7)


def packet(header, data=()):
    """Header, data and the X-Or of both (KR26.6)."""
    assert header & 15 == len(data)
    x = header
    for d in data:
        x ^= d
    return [header, *data, x]


def request(header, data=()):
    """What the host writes: a packet without its X-Or byte."""
    return packet(header, data)[:-1]


# ------------------------------------------------------------ the decoder

def level_at(edges, c):
    lo, hi = 0, len(edges)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if edges[mid][0] <= c:
            lo = mid
        else:
            hi = mid
    return edges[lo][1]


def chars(edges, bit):
    """The 9-bit characters of an edge list. A start bit is a fall from 1; a
    line that is 0 when the recording begins has no start bit until it has
    been 1. ok: the start bit's middle is 0 and the stop bit's is 1."""
    out = []
    free = 0
    for (_, v0), (c, v1) in zip(edges, edges[1:]):
        if not (v0 == 1 and v1 == 0) or c < free:
            continue
        s = [level_at(edges, c + (k + 0.5) * bit) for k in range(CHAR)]
        out.append(Char(c, sum(b << i for i, b in enumerate(s[1:10])), s[0] == 0 and s[10] == 1))
        free = c + 10.5 * bit
    return out


def bus_of(txd, de):
    """The line as the device drives it: TXD while DE is 1, idle 1 otherwise."""
    pts = sorted({c for c, _ in txd} | {c for c, _ in de})
    out = []
    for c in pts:
        v = level_at(txd, c) if level_at(de, c) else 1
        if not out or out[-1][1] != v:
            out.append((c, v))
    return out


def device_view(rx, ga, bit):
    """What a device with address ga must report for the characters on its
    RXD: ([(tag, value)], [cycle at which the last character of each end pair
    was complete])."""
    mine = {call_byte(K_MSG, ga), call_byte(K_MSG, 0), call_byte(K_TBD, 0)}
    out, ends = [], []
    left = None                 # None: no message; -1: header next; n: n more
    x = 0
    for c in rx:
        end = c.start + CHAR * bit
        v = c.value & 0xFF
        if c.value & 0x100:
            if left is not None:
                out.append((T_END, CUT))
                ends.append(end)
            left = None
            if v in mine:
                out.append((T_CALL, v))
                left, x = -1, 0
        elif left is not None:
            out.append((T_MSG, v))
            x ^= v
            left = (v & 15) + 1 if left < 0 else left - 1
            if left == 0:
                out.append((T_END, BADXOR if x else GOOD))
                ends.append(end)
                left = None
    return out, ends


# ------------------------------------------------------------ the script

class Script:
    """What the station does, and what that must lead to: `items` for the
    station's model, `want_tx` (for each window given to the device, the
    bytes it must send, or None), `want_out` (the pairs in the outbox)."""

    def __init__(self, ga, queue=(), seed=0):
        self.ga = ga
        self.rng = random.Random(seed)
        self.items, self.want_tx, self.want_out = [], [], []
        self.queue = [list(q) for q in queue]
        self.inbox = [ga] + [b for q in queue for b in q]

    # building blocks
    def raw(self, values):
        self.items.append(("chars", [int(v) for v in values]))

    def gap(self, us):
        self.items.append(("gap", us))

    def host(self, req):
        """The host queues another request, in time for the next inquiry."""
        self.items.append(("host", list(req)))
        self.items.append(("gap", 200))
        self.queue.append(list(req))

    def others(self):
        a = self.rng.randrange(1, 31)
        return a if a < self.ga else a + 1

    # windows of the device
    def inquiry(self, after=None):
        """Normal inquiry. after: with nothing to send, the time from the end
        of this call to the start of the next character."""
        self.items.append(("window", 0x100 | call_byte(K_INQ, self.ga), after))
        if self.queue:
            q = self.queue.pop(0)
            self.want_tx.append(packet(q[0], q[1:]))
        else:
            self.want_tx.append(None)

    def ackreq(self):
        self.items.append(("window", 0x100 | call_byte(K_ACK, self.ga), None))
        self.want_tx.append([0x20, 0x20])

    # messages to the device
    def _message(self, call, body, end):
        self.raw([0x100 | call] + list(body))
        self.want_out += [(T_CALL, call)] + [(T_MSG, b) for b in body] + [(T_END, end)]

    def directed(self, header, data=()):
        self._message(call_byte(K_MSG, self.ga), packet(header, data), GOOD)

    def broadcast(self, header, data=(), call=0x60):
        self._message(call, packet(header, data), GOOD)

    def feedback(self, pairs):
        d = [self.rng.randrange(256) for _ in range(2 * pairs)]
        self.broadcast(0x40 + len(d), d, 0xA0)

    def transfer_error(self):
        """KR26.12: the station's answer to a request it read wrong."""
        self.directed(0x61, [0x80])
        self.ackreq()

    # faults
    def _some_call(self):
        return self.rng.choice([call_byte(K_MSG, self.ga), call_byte(K_MSG, 0)])

    def corrupted(self, header, data=(), where=None):
        """One bit wrong in a data byte or in the X-Or byte."""
        p = packet(header, data)
        i = self.rng.randrange(1, len(p)) if where is None else where
        p[i] ^= 1 << self.rng.randrange(8)
        self._message(self._some_call(), p, BADXOR)

    def header_short(self, header, data):
        """The header's count reads k less than was sent: the message ends
        early, its X-Or is wrong, the rest belongs to nothing."""
        p = packet(header, data)
        n = header & 15
        bits = [b for b in range(4) if n >> b & 1]
        while True:
            m = n & ~(1 << self.rng.choice(bits))
            head = [(header & 0xF0) | m] + p[1:m + 2]
            x = 0
            for b in head:
                x ^= b
            if x:
                break
            p[1] ^= 0x10            # the short message happened to check: other data
            p[-1] ^= 0x10
        call = self._some_call()
        self.raw([0x100 | call] + [head[0]] + p[1:])
        self.want_out += [(T_CALL, call)] + [(T_MSG, b) for b in head] + [(T_END, BADXOR)]

    def cut(self, header, data, sent):
        """Only `sent` bytes of the packet, then (at the next call, whoever
        it is for) the end. The caller sends a call next."""
        body = packet(header, data)[:sent]
        call = self._some_call()
        self.raw([0x100 | call] + body)
        self.want_out += [(T_CALL, call)] + [(T_MSG, b) for b in body] + [(T_END, CUT)]

    # traffic that is not for the device
    def other_window(self, reply=None, ga=None):
        """Another device's window; its answer has ninth bits 0 and holds, as
        data, the call bytes of this device."""
        ga = ga or self.others()
        self.raw([0x100 | call_byte(self.rng.choice([K_INQ, K_INQ, K_ACK]), ga)])
        if reply is None:
            self.gap(self.rng.randrange(120, 200))
            return
        self.gap(self.rng.randrange(20, 110))
        self.raw(packet(reply[0], reply[1:]))
        self.gap(self.rng.randrange(48, 150))

    def other_message(self, header, data=(), ga=None):
        self.raw([0x100 | call_byte(K_MSG, ga or self.others())] + packet(header, data))

    def bad_parity(self, kind, body=()):
        """A call byte whose number of ones is odd calls nobody."""
        self.raw([0x100 | (call_byte(kind, self.ga) ^ 0x80)] + list(body))
        self.gap(150)

    def reserved(self):
        self.raw([0x100 | call_byte(K_TBD, self.ga)])
        self.gap(150)

    # random content
    def rnd(self, n=None, nib=None):
        n = self.rng.randrange(16) if n is None else n
        nib = self.rng.randrange(16) if nib is None else nib
        return [(nib << 4) | n] + [self.rng.randrange(256) for _ in range(n)]


def traps(ga):
    """Every call byte of the device's own, for use as data."""
    return [call_byte(k, ga) for k in (K_INQ, K_ACK, K_MSG)] + [0x60, 0xA0]


def script_basic(ga, seed):
    """The source's own messages (KR26.20 to .24), short ones, every flow."""
    s = Script(ga, [request(0x21, [0x24]), request(0x80), request(0xE4, [0x13, 0xC1, 0xF4, 0x8A])], seed)
    s.other_window()
    s.inquiry()                                     # status request
    s.directed(0x62, [0x22, s.rng.randrange(256)])
    s.broadcast(0x61, [0x01])
    s.inquiry()                                     # stop all locomotives
    for _ in range(3):                              # "several times back to back"
        s.broadcast(0x81, [0x00])
    s.other_window(s.rnd(3))
    s.inquiry()                                     # speed and direction, no answer
    s.inquiry(after=400 - CHAR * BIT_US)            # nothing to send; 400 us window to window
    s.inquiry()
    s.host(request(0x21, [0x80]))
    s.inquiry()                                     # stop operations
    s.broadcast(0x61, [0x00])
    s.broadcast(0x61, [0x00])
    s.directed(0xE3, [0x40, 0xC1, 0xF4])
    s.host(s.rnd(0))
    s.directed(s.rng.randrange(16) << 4)            # shortest: no data byte
    s.inquiry()
    s.broadcast(0x61, [0x02])
    s.inquiry()
    return s


def script_long(ga, seed):
    """15 data bytes both ways, 7 feedback pairs, two full requests queued."""
    s = Script(ga, seed=seed)
    q = [s.rnd(15), s.rnd(15), s.rnd()]
    s = Script(ga, q, seed + 1)
    s.inquiry()
    r = s.rnd(15)
    s.directed(r[0], r[1:])
    s.feedback(7)
    s.other_window(s.rnd(15))
    s.inquiry()
    s.feedback(1)
    r = s.rnd(14)
    s.broadcast(r[0], r[1:])
    s.inquiry()
    s.gap(1500)
    s.inquiry()
    return s


def script_traffic(ga, seed):
    """Calls and messages for others, call bytes as data, wrong parity, the
    reserved call; the device may answer its own inquiries only."""
    s = Script(ga, seed=seed)
    s = Script(ga, [s.rnd(2), [0x35] + traps(ga), s.rnd(1), s.rnd(6)], seed + 1)
    t = traps(ga)
    near = [a for a in (ga ^ 1, ga ^ 2, ga ^ 4, ga ^ 8, ga ^ 16) if 1 <= a <= 31]
    s.other_message(0x15, t, near[0])
    s.other_window([0x25] + t, near[1])
    s.bad_parity(K_INQ)
    s.reserved()
    s.inquiry()
    s.directed(0x35, t)
    for a in near[2:]:
        s.other_window(ga=a)
    s.bad_parity(K_MSG, packet(0x62, [0x22, 0x5A]))
    s.inquiry()                                     # call bytes as data in the request
    s.bad_parity(K_ACK)
    r = s.rnd()
    s.other_message(r[0], r[1:])
    s.broadcast(0x61, [0x01])
    s.raw(packet(0x62, [0x22, call_byte(K_INQ, ga)]))   # data with no call before it
    s.gap(150)
    s.inquiry()
    r = s.rnd(5)
    s.directed(r[0], r[1:])
    s.inquiry()
    s.inquiry()
    return s


def script_errors(ga, seed):
    """Transfer errors both ways."""
    s = Script(ga, seed=seed)
    s = Script(ga, [s.rnd(4), s.rnd(1), s.rnd(3)], seed + 1)
    s.inquiry()
    s.transfer_error()
    s.inquiry()                                     # the next request, not the ack again
    s.transfer_error()
    s.ackreq()                                      # asked twice: answered twice
    s.corrupted(0x61, [0x01], 1)
    s.corrupted(0x61, [0x01], 2)
    r = s.rnd(6)
    s.corrupted(r[0], r[1:])
    s.directed(0x61, [0x81])
    r = s.rnd(7)
    s.header_short(r[0], r[1:])
    s.inquiry()
    r = s.rnd(5)
    s.cut(r[0], r[1:], 3)
    s.other_window(s.rnd(2))
    s.cut(r[0], r[1:], 0)
    s.broadcast(0x61, [0x00])
    s.cut(r[0], r[1:], 6)                           # all but the X-Or byte
    s.ackreq()
    s.cut(r[0], r[1:], 1)
    s.directed(0x62, [0x22, 0x40])
    s.inquiry()
    return s


def script_rtl(ga=9):
    """Under 7 ms and under 16 bytes for the host to queue."""
    s = Script(ga, [request(0xE4, [0x13, 0xC1, 0xF4, 0x8A]), request(0x21, [0x24])], 5)
    s.inquiry()
    s.transfer_error()
    s.inquiry()
    s.directed(0x62, [0x22, 0x40])
    s.broadcast(0x61, [0x01])
    s.corrupted(0x61, [0x01], 1)
    return s


SCRIPTS = {"basic": script_basic, "long": script_long, "traffic": script_traffic, "errors": script_errors}


# ------------------------------------------------------------ the station

class Proc:
    """A generator that yields the cycle at which it wants to go on, run as a
    model(rig)."""

    def __init__(self, gen):
        self.gen, self.it, self.wake = gen, None, 0

    def __call__(self, rig):
        if self.it is None:
            self.it = self.gen(rig)
        while self.wake is not None and rig.cycle >= self.wake:
            self.wake = next(self.it, None)


class Station(Proc):
    """The command station and the other devices, on RXD. err: its bit time
    is 16 us * (1 + err)."""

    def __init__(self, script, err=0.0):
        super().__init__(self.play)
        self.script, self.err = script, err
        self.done = None            # cycle at which it has finished

    def play(self, rig):
        us = rig.clk_hz / 1e6
        bit = BIT_US * us * (1 + self.err)
        own = BIT_US * us
        rng = random.Random(77)
        rig.set_ext(RXD, 1)
        t = START_US * us
        yield round(t)

        def bus():
            return rig.level(TXD) if rig.level(DE) else 1

        for item in self.script.items:
            if item[0] == "gap":
                t += item[1] * us
                continue
            yield round(t)
            if item[0] == "host":
                rig.send(item[1])
                continue
            for v in (item[1] if item[0] == "chars" else [item[1]]):
                bits = [0] + [(v >> i) & 1 for i in range(9)] + [1]
                for k, b in enumerate(bits):
                    yield round(t + k * bit)
                    rig.set_ext(RXD, b)
                t += CHAR * bit
            if item[0] != "window":
                continue
            # listen: a request or an acknowledgement, header first
            yield round(t)
            end, left = t, -1
            heard = False
            while left:
                limit = end + STATION_WAIT_US * us
                while bus() and rig.cycle < limit:
                    yield rig.cycle + max(1, int(us / 8))
                if bus():
                    break
                start, v, heard = rig.cycle, 0, True
                for k in range(1, 10):
                    yield round(start + (k + 0.5) * own)
                    v |= bus() << (k - 1)
                yield round(start + 10.5 * own)
                end = start + CHAR * own
                left = (v & 15) + 1 if left < 0 else left - 1
            if heard:
                t = end + rng.uniform(TURN_US + 1, 150) * us
            else:
                t = t + max(STATION_WAIT_US, item[2] or 0) * us
        yield round(t)
        self.done = rig.cycle


# ------------------------------------------------------------ the checks

Rec = collections.namedtuple("Rec", "clk rx bus de out out_at err")


def recording(rig, err):
    """The recorded edges and what the host read. out_at is None where the
    bench does not say when."""
    outs = [t for t in (0, 1) if rig.out[t]]
    assert len(outs) < 2, "both outboxes hold bytes; TASK.md allows one of them"
    t = outs[0] if outs else 0
    at = getattr(rig, "out_at", None)
    de = rig.edges(DE)
    return Rec(rig.clk_hz, rig.edges(RXD), bus_of(rig.edges(TXD), de), de, list(rig.out[t]),
               list(at[t]) if at else None, err)


def windows(rec, ga):
    """([(end of the call, start of the station's next character)], the
    station's characters) from the recording of RXD."""
    bit = BIT_US * rec.clk / 1e6 * (1 + rec.err)
    rx = chars(rec.rx, bit)
    mine = {0x100 | call_byte(K_INQ, ga), 0x100 | call_byte(K_ACK, ga)}
    w = [(c.start + CHAR * bit, rx[i + 1].start if i + 1 < len(rx) else float("inf"))
         for i, c in enumerate(rx) if c.value in mine]
    return w, rx, bit


def content(rec, script):
    """Problems with what was said: the device's messages, window by window,
    and the pairs in the outbox."""
    bad = []
    wins, rx, bit = windows(rec, script.ga)
    if not all(c.ok for c in rx):
        bad.append("rx: a character of the station does not decode (judge's fault)")
    tx = chars(rec.bus, BIT_US * rec.clk / 1e6)
    got = [[] for _ in wins]
    for c in tx:
        i = next((i for i, (a, b) in enumerate(wins) if a - 2 <= c.start < b), None)
        if i is None:
            bad.append("tx: the device sends at cycle %d, outside its windows" % c.start)
            continue
        if not c.ok:
            bad.append("tx: no stop bit in the character at cycle %d" % c.start)
        if c.value & 0x100:
            bad.append("tx: ninth bit 1 in the character at cycle %d" % c.start)
        got[i].append(c.value & 0xFF)
    if len(wins) != len(script.want_tx):
        bad.append("rx: %d windows recorded, %d in the script" % (len(wins), len(script.want_tx)))
    for i, (g, w) in enumerate(zip(got, script.want_tx)):
        x = 0
        for b in g:
            x ^= b
        if g and (len(g) != (g[0] & 15) + 2 or x):
            bad.append("tx: window %d: %s is not one packet with a right X-Or" % (i, bytes(g).hex(" ")))
        if g != (w or []):
            bad.append("tx: window %d: sent %s, expected %s"
                       % (i, bytes(g).hex(" ") or "nothing", bytes(w or []).hex(" ") or "nothing"))
    view, _ = device_view(rx, script.ga, bit)
    if view != script.want_out:
        bad.append("rx: the recording of RXD is not the script (judge's fault)")
    flat = [b for p in view for b in p]
    if rec.out != flat:
        k = next((i for i, (a, b) in enumerate(zip(rec.out, flat)) if a != b), min(len(rec.out), len(flat)))
        bad.append("out: outbox byte %d of %d: read %s, expected %s" % (
            k, len(flat), bytes(rec.out[k:k + 8]).hex(" ") or "nothing", bytes(flat[k:k + 8]).hex(" ") or "nothing"))
    return bad


def timing(rec, script):
    """Problems with the times of TASK.md, on the recorded edges. Every
    comparison leaves two cycles for rounding to the clock."""
    us = rec.clk / 1e6
    bit, tol = BIT_US * us, EDGE_US * us
    slack = 2
    bad = []
    wins, rx, rbit = windows(rec, script.ga)
    tx = chars(rec.bus, bit)
    drives = [(a, a + n) for a, n, v in pj.pulses(rec.de) if v == 1]
    if rec.de[-1][1] == 1:
        bad.append("de-end: DE is still 1 at the end")
    if not tx:
        return bad + ["none: the device never sends"]
    used = set()
    for a, b in drives:
        cs = [c for c in tx if a <= c.start < b]
        if not cs:
            bad.append("de-idle: DE is 1 from cycle %d and nothing is sent" % a)
            continue
        used.update(c.start for c in cs)
        end = max((e for e, _ in wins if e <= cs[0].start + slack), default=None)
        if end is None:
            bad.append("window: sends at cycle %d before any window" % cs[0].start)
            continue
        if a < end - slack:
            bad.append("de-early: DE rises %.2f us before the call's stop bit ends" % ((end - a) / us))
        if cs[0].start > end + WINDOW_US * us + slack:
            bad.append("late: first start bit %.2f us after the window opens" % ((cs[0].start - end) / us))
        for c, n in zip(cs, cs[1:]):
            gap = n.start - c.start - CHAR * bit
            if gap < -tol - slack:
                bad.append("stop: a stop bit lasts %.2f us less than 16" % (-gap / us))
            if gap > WINDOW_US * us + slack:
                bad.append("gap: %.2f us between two characters" % (gap / us))
        last = cs[-1].start + CHAR * bit
        if b < last - tol - slack:
            bad.append("de-short: DE falls %.2f us before the last stop bit ends" % ((last - b) / us))
        if b > last + TAIL_US * us + slack:
            bad.append("de-long: DE falls %.2f us after the last stop bit" % ((b - last) / us))
        for c in cs:
            for e, _ in rec.bus:
                if c.start < e < c.start + 10.5 * bit:
                    off = e - c.start
                    d = off - round(off / bit) * bit
                    if abs(d) > tol + slack:
                        bad.append("edge: %.3f us off the bit grid at cycle %d" % (d / us, e))
        if any(c.start < b and c.start + CHAR * rbit > a + slack for c in rx):
            bad.append("collision: DE is 1 while the station sends (cycle %d)" % a)
    if any(c.start not in used for c in tx):
        bad.append("de: a character without DE")
    if rec.out_at is not None:
        _, ends = device_view(rx, script.ga, rbit)
        at = [rec.out_at[i + 1] for i in range(0, len(rec.out) - 1, 2) if rec.out[i] == T_END]
        for e, c in zip(ends, at):
            if c > e + REPORT_US * us:
                bad.append("report: an end pair %.0f us after its message" % ((c - e) / us))
    return bad


def problems(rec, script):
    return content(rec, script) + timing(rec, script)


def sigrok_chars(path, clk, edges, t_end, err=0.0):
    """The characters sigrok's uart decoder reads (9 data bits)."""
    vcd = pj.write_vcd(path, clk, {"line": edges}, t_end)
    anns = pj.decode(vcd, ["uart:rx=line:baudrate=%d:data_bits=9" % round(1e6 / BIT_US / (1 + err))])
    odd = [a for a in anns if "arning" in a.row or "rror" in a.text]
    # the row also holds "Start bit" and "Stop bit"; a character is three hex digits
    return [int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 3], odd


def sigrok_agrees(tmp_path, rec, script, t_end):
    got, odd = sigrok_chars(tmp_path / "bus.vcd", rec.clk, rec.bus, t_end)
    want = [b for w in script.want_tx if w for b in w]
    assert not odd, odd[:3]
    assert got == want, "sigrok reads other characters on the bus than were to be sent"
    got, odd = sigrok_chars(tmp_path / "rxd.vcd", rec.clk, settled(rec.rx), t_end, rec.err)
    assert not odd, odd[:3]
    assert got == [c.value for c in windows(rec, script.ga)[1]]


def settled(edges):
    """RXD without the first cycle of the recording, before the model's 1."""
    return [(0, 1)] + edges[2:] if edges[0][1] == 0 and len(edges) > 1 else edges


# ------------------------------------------------------------ broken copies

def move(edges, c0, c1, d):
    """Shift the edges at cycles [c0, c1] by d."""
    return sorted(((c + d if c0 <= c <= c1 else c), v) for c, v in edges)


def broken_copies(rec, script):
    """[(name, the problem it must show, copy)]: edits of the first
    transmission, each placed from the recording's own events and the limit
    itself, 1 us (0.1 us for a bit edge) past the limit."""
    us = rec.clk / 1e6
    bit, tol = BIT_US * us, EDGE_US * us
    wins, rx, rbit = windows(rec, script.ga)
    tx = chars(rec.bus, bit)
    a, b = next((a, a + n) for a, n, v in pj.pulses(rec.de) if v == 1)
    cs = [c for c in tx if a <= c.start < b]
    end = max(e for e, _ in wins if e <= cs[0].start + 2)
    last = cs[-1].start + CHAR * bit
    R = round
    out = []

    def add(name, key, **kw):
        out.append((name, key, rec._replace(**kw)))

    for k in (1, 8, 9):         # data bits 0 and 7 and the ninth
        c0 = R(cs[0].start + k * bit)
        add("bit %d inverted" % (k - 1), "tx:", bus=pj.invert(rec.bus, c0, R(c0 + bit)))
    d = R(end + (WINDOW_US + 1) * us) - cs[0].start
    add("starts after the window", "late:", bus=move(rec.bus, a, b, d), de=move(rec.de, a, b, d))
    add("DE before the call ends", "de-early:", de=move(rec.de, a, a, R(end - us) - a))
    add("DE released early", "de-short:", de=move(rec.de, b, b, R(last - tol - us) - b))
    add("DE released late", "de-long:", de=move(rec.de, b, b, R(last + (TAIL_US + 1) * us) - b))
    e = next(c for c, _ in rec.bus if c > cs[0].start)
    k = round((e - cs[0].start) / bit)
    for s in (1, -1):
        add("a bit edge moved", "edge:",
            bus=move(rec.bus, e, e, R(cs[0].start + k * bit + s * (tol + 0.1 * us)) + 2 * s - e))
    s2 = cs[1].start
    d = R(cs[0].start + CHAR * bit + (WINDOW_US + 1) * us) - s2
    add("a long gap", "gap:", bus=move(rec.bus, s2, b, d), de=move(rec.de, b, b, d))
    d = R(cs[0].start + CHAR * bit - tol - us) - s2
    add("a short stop bit", "stop:", bus=move(rec.bus, s2, b, d), de=move(rec.de, b, b, d))
    if rec.out:
        # the first character of the first message to the device reads other
        # on RXD than what the host was told
        mine = [i for i, c in enumerate(rx) if c.value in (0x160, 0x1A0, 0x100 | call_byte(K_MSG, script.ga))]
        c0 = R(rx[mine[0] + 1].start + 5 * rbit)
        add("RXD bit inverted", "out:", rx=pj.invert(rec.rx, c0, R(c0 + rbit)))
        add("an outbox byte lost", "out:", out=rec.out[:-1])
    if rec.out_at:
        n = next(i for i in range(0, len(rec.out), 2) if rec.out[i] == T_END)
        first = device_view(rx, script.ga, rbit)[1][0]
        at = list(rec.out_at)
        at[n + 1] = R(first + (REPORT_US + 1) * us)
        add("a late report", "report:", out_at=at)
    return out


def assert_caught(rec, script):
    assert not problems(rec, script), problems(rec, script)[:4]
    for name, key, copy in broken_copies(rec, script):
        bad = problems(copy, script)
        assert any(p.startswith(key) for p in bad), "%s: not caught as %s (%s)" % (name, key, bad[:3])


# ------------------------------------------------------------ the firmware

def fw():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    return path


def words_needed(path):
    """256 if the program stays within them, else 512 (tile 0)."""
    try:
        pj.assemble(path, pj.CLOCKS[0], max_words=256)
        return 256
    except ValueError:
        return 512


def run_fw(clk, script, err=0.0, path=None):
    path = path or fw()
    rig = pj.Rig(path, clk, max_words=words_needed(path))
    st = rig.add(Station(script, err))
    rig.send(script.inbox)
    n = sum(len(i[1]) if i[0] == "chars" else 1 for i in script.items)
    limit = rig.cycles(1e6 * (n * 0.2 + len(script.want_tx) * 5.0 + 20))
    tail = rig.cycles(END_US * 1000)
    assert rig.run(until=lambda r: st.done is not None and r.cycle >= st.done + tail, limit=limit), \
        "the station's model did not finish (judge's fault)"
    return rig, recording(rig, err)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_xpressnet_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    # keytiming's lines begin with their verdict; a waived LATE, UNBOUNDED or
    # LIMIT line counts too (TASK.md)
    for line in report.splitlines():
        assert line.split()[:1] not in (["LATE"], ["UNBOUNDED"], ["LIMIT"]), line


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_xpressnet_no_override(clk_hz, tmp_path):
    """--check-timing without -D, with the source's CLK_HZ set to each clock."""
    import re
    with open(fw()) as f:
        src = f.read()
    m = re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*(\d+)", src, re.M)
    assert m and int(m.group(1)) == 60_000_000, "TASK.md: .equ CLK_HZ, 60000000"
    p = tmp_path / "x.s"
    p.write_text(src[:m.start(1)] + str(clk_hz) + src[m.end(1):])
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), str(p), "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


DECODES = [(60_000_000, "basic", 1, 0.0), (60_000_000, "long", 31, RATE_TOL), (60_000_000, "traffic", 22, -RATE_TOL),
           (50_000_000, "basic", 31, -RATE_TOL), (50_000_000, "long", 12, 0.0), (50_000_000, "traffic", 5, RATE_TOL),
           (RTL_CLK_HZ, "basic", 16, RATE_TOL), (RTL_CLK_HZ, "long", 1, -RATE_TOL), (RTL_CLK_HZ, "traffic", 27, 0.0)]


def ids(c):
    return "%d-%s-%d-%+.1f%%" % (c[0] // 1_000_000, c[1], c[2], 100 * c[3])


@pj.need_sigrok()
@pytest.mark.parametrize("case", DECODES, ids=ids)
def test_xpressnet_decodes(case, tmp_path):
    clk, kind, ga, err = case
    script = SCRIPTS[kind](ga, 100 + ga)
    rig, rec = run_fw(clk, script, err)
    bad = content(rec, script)
    assert not bad, "\n".join(bad[:6])
    sigrok_agrees(tmp_path, rec, script, rig.cycle)


@pytest.mark.parametrize("case", [(60_000_000, "basic", 7, RATE_TOL), (60_000_000, "traffic", 30, 0.0),
                                  (50_000_000, "long", 18, -RATE_TOL), (50_000_000, "errors", 3, RATE_TOL)], ids=ids)
def test_xpressnet_timing(case):
    clk, kind, ga, err = case
    script = SCRIPTS[kind](ga, 200 + ga)
    _, rec = run_fw(clk, script, err)
    bad = timing(rec, script)
    assert not bad, "\n".join(bad[:6])


@pytest.mark.parametrize("case", [(60_000_000, "errors", 14, 0.0), (60_000_000, "errors", 1, -RATE_TOL),
                                  (50_000_000, "errors", 31, RATE_TOL), (RTL_CLK_HZ, "errors", 6, 0.0)], ids=ids)
def test_xpressnet_errors(case):
    clk, kind, ga, err = case
    script = SCRIPTS[kind](ga, 300 + ga)
    _, rec = run_fw(clk, script, err)
    bad = problems(rec, script)
    assert not bad, "\n".join(bad[:6])


@pj.need_sigrok()
def test_xpressnet_broken(tmp_path):
    script = script_basic(21, 9)
    rig, rec = run_fw(pj.CLOCKS[0], script)
    assert_caught(rec, script)
    copy = broken_copies(rec, script)[0][2]
    got, _ = sigrok_chars(tmp_path / "b.vcd", rec.clk, copy.bus, rig.cycle)
    assert got != [b for w in script.want_tx if w for b in w]


# ------------------------------------------------------------ self-checks

ON_CHANGE = 1 << 60           # the device sleeps until RXD is written


class FakeRig:
    """The Rig interface with no core: `dev` plays the device in Python. The
    clock jumps to the next cycle either side asks for."""

    edges = pj.Rig.edges
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, clk, dev):
        self.clk_hz, self.cycle, self.pads = clk, 0, 0
        self.trace = [(0, 0)]
        self.inbox = collections.deque()
        self.out, self.out_at = {0: [], 1: []}, {0: [], 1: []}
        self.dev = dev

    def level(self, pin):
        return (self.pads >> pin) & 1

    def set_ext(self, pin, v):
        self.pads = (self.pads & ~(1 << pin)) | ((1 if v else 0) << pin)
        if pin == RXD and self.dev.wake == ON_CHANGE:
            self.dev.wake = self.cycle

    def driven(self, pin):
        return pin >= 16

    def send(self, data):
        self.inbox.extend(data)

    def push(self, b, tid=0):
        self.out[tid].append(b)
        self.out_at[tid].append(self.cycle)

    def play(self, station, tail):
        while station.done is None or self.cycle < station.done + tail:
            station(self)
            self.dev(self)
            if self.pads != self.trace[-1][1]:
                if self.trace[-1][0] == self.cycle:
                    self.trace.pop()
                self.trace.append((self.cycle, self.pads))
            wakes = [w for w in (station.wake, self.dev.wake) if w is not None]
            nxt = min(wakes) if wakes else self.cycle + tail
            if station.done is not None:
                nxt = min(nxt, station.done + tail)
            self.cycle = max(self.cycle + 1, nxt)


class Device(Proc):
    """A right device at chosen places inside the limits, or one with a
    fault: `reply` us from the call's end to the start bit, DE `lead` of that
    time before it, `gap` us between characters, DE released `tail` us after
    the last stop bit, bit edges `jit` * EDGE_US off the grid."""

    def __init__(self, reply=20.0, lead=1.0, gap=0.0, tail=5.0, jit=0.0, err=0.0, fault=None, tid=0):
        super().__init__(self.play)
        self.reply, self.lead, self.gap, self.tail = reply, lead, gap, tail
        self.jit, self.err, self.fault, self.tid = jit, err, fault, tid

    def play(self, rig):
        us = rig.clk_hz / 1e6
        bit, rbit = BIT_US * us, BIT_US * us * (1 + self.err)
        F = self.fault
        while not rig.inbox:
            yield rig.cycle + 1
        ga = rig.inbox.popleft()
        inq, ack = 0x100 | call_byte(K_INQ, ga), 0x100 | call_byte(K_ACK, ga)
        msgs = {0x100 | call_byte(K_MSG, ga), 0x160, 0x1A0}
        rig.set_ext(TXD, 1)
        left, x = None, 0
        yield round(50 * us)
        while True:
            while rig.level(RXD):
                yield ON_CHANGE
            start, v = rig.cycle, 0
            for k in range(1, 10):
                yield round(start + (k + 0.5) * rbit)
                v |= rig.level(RXD) << (k - 1)
            yield round(start + 10.5 * rbit)
            if F == "ninth ignored":
                v |= 0x100 if v & 0xFF in {c & 0xFF for c in msgs | {inq, ack}} and left is None else 0
            if F == "parity ignored" and v & 0x100 and v ^ 0x80 in msgs | {inq, ack}:
                v ^= 0x80
            send = None
            if v & 0x100:
                if left is not None and F != "no resync":
                    rig.push(T_END, self.tid)
                    rig.push(CUT, self.tid)
                if left is None or F != "no resync":
                    left = None
                    if v in msgs and not (F == "no feedback" and v == 0x1A0):
                        rig.push(T_CALL, self.tid)
                        rig.push(v & 0xFF, self.tid)
                        left, x = -1, 0
                if v == ack:
                    send = [0x20, 0x20] if F != "no ack" else None
                if v == inq or (F == "request for ack" and v == ack):
                    if rig.inbox:
                        n = (rig.inbox[0] & 15) + 1
                        body = [rig.inbox.popleft() for _ in range(n)]
                        send = packet(body[0], body[1:])
                        if F == "bad xor":
                            send[-1] ^= 1
                        if F == "two requests" and rig.inbox:
                            n = (rig.inbox[0] & 15) + 1
                            body = [rig.inbox.popleft() for _ in range(n)]
                            send += packet(body[0], body[1:])
                    elif F == "drives idle":
                        rig.set_ext(DE, 1)
                        yield round(rig.cycle + 20 * us)
                        rig.set_ext(DE, 0)
            elif left is not None:
                rig.push(T_MSG, self.tid)
                rig.push(v & 0xFF, self.tid)
                x ^= v
                left = (v & 15) + 1 if left < 0 else left - 1
                if left == 0:
                    rig.push(T_END, self.tid)
                    rig.push(BADXOR if x and F != "xor unchecked" else GOOD, self.tid)
                    left = None
            if send:
                yield from self.send(rig, send, start + CHAR * rbit, us, bit)

    def send(self, rig, body, end, us, bit):
        t = end + self.reply * us
        yield round(t - self.reply * self.lead * us + 0.499)
        rig.set_ext(DE, 1)
        for n, v in enumerate(body):
            bits = [(v >> i) & 1 for i in range(8)] + [1 if self.fault == "ninth 1" else 0]
            if self.fault == "msb first":
                bits = bits[7::-1] + bits[8:]
            for k, b in enumerate([0] + bits + [1]):
                off = (0 if k == 0 else self.jit * EDGE_US * us)
                yield round(t + k * bit + off)
                rig.set_ext(TXD, b)
            last = t + CHAR * bit
            t = last + self.gap * us
        yield round(last + self.tail * us)
        if self.fault != "DE stays":
            rig.set_ext(DE, 0)


def model_run(script, clk, err=0.0, **kw):
    st = Station(script, err)
    rig = FakeRig(clk, Device(err=err, **kw))
    rig.send(script.inbox)
    rig.play(st, round(END_US * clk / 1e6))
    return rig, recording(rig, err)


# both ends and the middle of every limit
RIGHT = [dict(reply=0.0, lead=0.0, gap=0.0, tail=0.0, jit=0.0),
         dict(reply=40.0, lead=0.5, gap=0.0, tail=16.0, jit=1.0),
         dict(reply=80.0, lead=1.0, gap=80.0, tail=32.0, jit=-1.0),
         dict(reply=80.0, lead=0.0, gap=40.0, tail=0.0, jit=1.0, tid=1),
         dict(reply=1.0, lead=1.0, gap=1.0, tail=32.0, jit=-1.0)]


@pytest.mark.parametrize("kind", sorted(SCRIPTS))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_xpressnet_selfcheck_model(clk_hz, kind):
    """A right device passes, wherever it stands in the limits; each broken
    copy of its recording is caught, and as what it is."""
    for i, kw in enumerate(RIGHT):
        err = (0.0, RATE_TOL, -RATE_TOL)[i % 3]
        script = SCRIPTS[kind]((1, 31, 10, 21, 4)[i], i)
        _, rec = model_run(script, clk_hz, err, **kw)
        assert_caught(rec, script)


@pj.need_sigrok()
@pytest.mark.parametrize("n", range(3))
def test_xpressnet_selfcheck_sigrok(n, tmp_path):
    script = script_traffic(13, n)
    rig, rec = model_run(script, pj.CLOCKS[n % 2], (0.0, RATE_TOL, -RATE_TOL)[n], **RIGHT[n])
    sigrok_agrees(tmp_path, rec, script, rig.cycle)


FAULTS = {"bad xor": "basic", "msb first": "basic", "ninth 1": "basic", "DE stays": "basic", "drives idle": "basic",
          "two requests": "basic", "no feedback": "long", "ninth ignored": "traffic", "parity ignored": "traffic",
          "xor unchecked": "errors", "no ack": "errors", "request for ack": "errors", "no resync": "errors"}


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_xpressnet_selfcheck_faults(fault):
    """Devices with one fault each fail."""
    script = SCRIPTS[FAULTS[fault]](11, 2)
    _, rec = model_run(script, pj.CLOCKS[0])
    assert not problems(rec, script)
    script = SCRIPTS[FAULTS[fault]](11, 2)
    _, rec = model_run(script, pj.CLOCKS[0], fault=fault)
    assert problems(rec, script)


def test_xpressnet_selfcheck_vectors():
    """The packets the specification prints (KR26.20 to .24): encoder, line,
    decoder and the device's report."""
    printed = {
        "60 61 01 60": (0x61, [0x01]), "60 61 00 61": (0x61, [0x00]), "60 81 00 81": (0x81, [0x00]),
        "60 61 02 63": (0x61, [0x02])}
    clk = pj.CLOCKS[0]
    bit = BIT_US * clk / 1e6
    for text, (h, d) in printed.items():
        want = list(bytes.fromhex(text))
        assert [call_byte(K_MSG, 0)] + packet(h, d) == want
        edges, t = [(0, 1)], 1000
        for i, b in enumerate(want):
            for k, v in enumerate([0] + [(b >> j) & 1 for j in range(8)] + [1 if i == 0 else 0, 1]):
                if edges[-1][1] != v:
                    edges.append((round(t + k * bit), v))
            t += CHAR * bit
        got = chars(edges, bit)
        assert [c.value for c in got] == [0x100 | want[0]] + want[1:] and all(c.ok for c in got)
        view, _ = device_view(got, 9, bit)
        assert view == [(T_CALL, 0x60)] + [(T_MSG, b) for b in want[1:]] + [(T_END, GOOD)]
    for text in ("61 80 e1", "20 20", "21 81 a0", "21 80 a1", "80 80", "21 10 31", "21 21 00", "21 24 05",
                 "02 30 01 33", "f0 f0"):
        b = list(bytes.fromhex(text))
        assert packet(b[0], b[1:-1]) == b
    assert call_byte(K_TBD, 0) == 0xA0              # feedback broadcast
    assert all(bin(call_byte(k, a)).count("1") % 2 == 0 for k in range(4) for a in range(32))


def test_xpressnet_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    script = script_basic(5, 1)
    _, rec = run_fw(RTL_CLK_HZ, script, path=str(null))
    assert any(p.startswith("tx:") for p in content(rec, script))
    assert any(p.startswith("out:") for p in content(rec, script))
    assert timing(rec, script)


# ------------------------------------------------------------ the RTL case

RTL_MS = 7.4


def rtl_case(clk_hz=60_000_000):
    """One request that the station reads wrong (transfer error, request for
    acknowledgement), one with its answer, a broadcast, a corrupted
    broadcast. At RTL_CLK_HZ it is under 180,000 cycles."""
    script = script_rtl()
    path = pj.fw_path(FW)

    def check(rig):
        rec = recording(rig, 0.0)
        bad = problems(rec._replace(out_at=None), script)
        assert not bad, "\n".join(bad[:6])

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(script.inbox), models=[Station(script)],
                cycles=round(RTL_MS * clk_hz / 1000), pins={"rxd": RXD, "txd": TXD, "de": DE},
                max_words=words_needed(path) if os.path.exists(path) else 256, drain=True, check=check)


def test_xpressnet_rtl_case():
    fw()
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_xpressnet_selfcheck_rtl_case():
    """The case fits its cycles with the slowest right device, with 10000
    cycles to spare for the host."""
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 180_000
    for kw in RIGHT:
        case = rtl_case(RTL_CLK_HZ)
        rig = FakeRig(RTL_CLK_HZ, Device(**kw))
        rig.send(case["inbox"])
        rig.play(case["models"][0], 0)
        assert rig.cycle + 10000 <= case["cycles"], rig.cycle
        case["check"](rig)
