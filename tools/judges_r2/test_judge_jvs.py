"""Hidden judge of R2-14, `jvs`: Keyer as a JVS I/O board (a slave) on the
RS-485 link of the JAMMA VIDEO standard, third edition (facts.md KR14.*).

The judge plays the main board (the master), the other I/O boards on the bus,
the neighbour on the sense line and the host behind Keyer's inbox and outbox.
It records the pads and reads them with its own decoder, written from the
standard: UART characters, SYNC and marker code, node, byte count, SUM. No
sigrok decoder reads JVS; the character layer is read a second time by
sigrok's pinned `uart` decoder.

What is compared:
- the packets Keyer sends, with what the standard asks for each request;
- the bytes the host gets, with what the master sent;
- the edges of TX, DE and SNS_OUT, with the standard's timing table.
"""

import bisect
import collections
import functools
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/jvs.s"
TX, DE, SNS_OUT = 21, 22, 23           # uo5, uo6, uo7
RX, SNS_IN = 11, 12                    # ui3, ui4
PINS = {"tx": TX, "de": DE, "sns_out": SNS_OUT, "rx": RX, "sns_in": SNS_IN}
RTL_CLK_HZ = 25_000_000                # the RTL run's clock; the wire timing stays real

BAUD = 115200                          # KR14.1
SYNC, MARK = 0xE0, 0xD0                # KR14.8
BROADCAST = 0xFF                       # KR14.13

# The limits of TASK.md, in microseconds.
T_TURN = 100.0          # driver on after a request, off after an answer (KR14.17)
T_DEAD = 100.0          # quiet time between packets (KR14.18)
T_ANSWER = 1000.0       # first start bit of the answer (KR14.19)
T_SENSE = 1000.0        # SNS_OUT after the address (KR14.15)
T_RESET = 500.0         # SNS_OUT back to 0 after a reset (the judge's)
T_GAP = 500.0           # between two characters of an answer (KR14.21)
T_LEN = 200.0           # times the packet's bytes: the answer's length (KR14.20)
T_VERDICT = 100.0       # the host's verdict byte (the judge's)
T_HOST = 400.0          # the host's longest delay before a reply (the judge's)
EDGE = 0.3              # an edge inside a character, an end of a stop bit (the judge's)
GRACE = 1.0             # on limits measured from the end of a request
T_START = 200.0         # the bus is quiet this long after the thread starts


# ================================================================ encoder

def protect(data):
    """The marker code (KR14.8): E0 and D0 become D0 and the byte less one."""
    out = []
    for b in data:
        out += [MARK, b - 1] if b in (SYNC, MARK) else [b]
    return bytes(out)


def packet(node, data, spoil=0):
    """The characters of a packet. `spoil` is xored into the SUM."""
    body = bytes([node, len(data) + 1]) + bytes(data)
    return bytes([SYNC]) + protect(body + bytes([(sum(body) & 0xFF) ^ spoil]))


# ================================================================ decoder

Char = collections.namedtuple("Char", "t byte")                 # t: cycle of the start edge
Pkt = collections.namedtuple("Pkt", "start end node data ok whole chars")


def level_at(edges, c):
    return edges[bisect.bisect_right(edges, (c, 2)) - 1][1]


def uart_chars(edges, clk_hz, t_end, strict):
    """(characters, problems) of an idle-high 8N1 line, D0 first. With
    `strict`, an edge inside a character away from its place, a false start
    and a missing stop bit are problems."""
    bit = clk_hz / BAUD
    tol = EDGE * 1e-6 * clk_hz
    chars, bad = [], []
    i, free = 0, 0
    while i < len(edges):
        t, v = edges[i]
        if v != 0 or t < free:
            i += 1
            continue
        if t + 9.5 * bit > t_end:
            bad.append("the recording ends inside the character at %.1f us" % (t * 1e6 / clk_hz))
            break
        s = [level_at(edges, int(t + (k + 0.5) * bit)) for k in range(10)]
        at = "at %.1f us" % (t * 1e6 / clk_hz)
        if s[0] != 0:
            bad.append("a low pulse shorter than a start bit " + at)
            i += 1
            continue
        if s[9] != 1:
            bad.append("no stop bit in the character " + at)
        chars.append(Char(t, sum(b << k for k, b in enumerate(s[1:9]))))
        free = t + 9.5 * bit
        j = i + 1
        while j < len(edges) and edges[j][0] < free:
            off = edges[j][0] - t
            if abs(off - round(off / bit) * bit) > tol:
                bad.append("an edge %.2f bits into the character %s" % (off / bit, at))
            j += 1
        if j < len(edges) and edges[j][1] == 0 and edges[j][0] - t < 10 * bit - tol:
            bad.append("the stop bit is cut short in the character " + at)
        i = j
    return chars, bad if strict else []


def packets(chars, clk_hz):
    """(packets, characters outside any packet). A SYNC starts a packet
    wherever it comes; a packet whose bytes do not all come is not whole."""
    bit = clk_hz / BAUD
    out, stray = [], []
    cur = None

    def close(whole):
        body, cs = cur["body"], cur["chars"]
        ok = whole and (sum(body[:-1]) & 0xFF) == body[-1]
        data = bytes(body[2:-1]) if whole else bytes(body[2:])
        out.append(Pkt(cs[0].t, cs[-1].t + 10 * bit, body[0] if body else None, data, ok, whole, tuple(cs)))

    for c in chars:
        if c.byte == SYNC:
            if cur is not None:
                close(False)
            cur = {"body": [], "mark": False, "chars": [c]}
        elif cur is None:
            stray.append(c)
        else:
            cur["chars"].append(c)
            if c.byte == MARK and not cur["mark"]:
                cur["mark"] = True
                continue
            cur["body"].append((c.byte + 1) & 0xFF if cur["mark"] else c.byte)
            cur["mark"] = False
            if len(cur["body"]) >= 2 and len(cur["body"]) == 2 + max(cur["body"][1], 1):
                close(True)
                cur = None
    if cur is not None:
        close(False)
    return out, stray


def bus_line(tx, de):
    """What Keyer puts on the pair: TX while DE is 1, else the idle level."""
    out = []
    for c in sorted({c for c, _ in tx} | {c for c, _ in de}):
        v = level_at(tx, c) if level_at(de, c) else 1
        if not out or out[-1][1] != v:
            out.append((c, v))
    return out


Want = collections.namedtuple("Want", "kind end")


def wants(rx_packets, sns_in):
    """What the standard asks of this board for the packets on the bus, from
    the recording alone: [Want(kind, cycle the packet ends)], kind one of
    addr (it takes the address), badaddr (the address packet that is its turn
    has a wrong SUM), reset, host (a request for it), badsum."""
    addr, out = None, []
    for p in rx_packets:
        if not p.whole or not p.data:
            continue
        if p.node == BROADCAST:
            if p.data == b"\xF0\xD9" and p.ok:
                addr = None
                out.append(Want("reset", p.end))
            elif p.data[0] == 0xF1 and addr is None and level_at(sns_in, p.end - 1) == 0:
                if p.ok:
                    addr = p.data[1]
                out.append(Want("addr" if p.ok else "badaddr", p.end))
        elif addr is not None and p.node == addr:
            out.append(Want("host" if p.ok else "badsum", p.end))
    return out


def read_bus(clk_hz, e, t_end, replies):
    """Everything the judge reads from a recording. e: {name: edges}.
    `replies`: what the host answered, one byte string a good request.
    Returns (kinds, answers, problems)."""
    us = 1e6 / clk_hz
    bit = clk_hz / BAUD
    bad = []
    rx_pk, _ = packets(uart_chars(e["rx"], clk_hz, t_end, False)[0], clk_hz)
    want = wants(rx_pk, e["sns_in"])
    chars, bad_tx = uart_chars(bus_line(e["tx"], e["de"]), clk_hz, t_end, True)
    bad += bad_tx
    ans, stray = packets(chars, clk_hz)
    if stray:
        bad.append("%d characters outside a packet, the first at %.1f us" % (len(stray), stray[0].t * us))
    # driver enable: one window an answer
    de = e["de"]
    if de[0][1]:
        bad.append("DE is 1 at the start")
    win = [(c, de[i + 1][0] if i + 1 < len(de) else None) for i, (c, v) in enumerate(de) if v]
    asked = [w for w in want if w.kind != "reset"]
    if len(win) != len(asked):
        bad.append("DE goes high %d times for %d packets that need an answer" % (len(win), len(asked)))
    if len(ans) != len(asked):
        bad.append("%d answers for %d packets that need one" % (len(ans), len(asked)))
    replies = list(replies)
    for w, (r, f), p in zip(asked, win, ans):
        at = "answer to the packet that ends at %.1f us: " % (w.end * us)
        if f is None:
            bad.append(at + "DE is never released")
            f = t_end
        x = (r - w.end) * us
        if not -GRACE <= x <= T_TURN + GRACE:
            bad.append(at + "DE rises %.1f us after its end (0 to 100)" % x)
        if not r <= p.start < f:
            bad.append(at + "the answer is outside its DE window")
        x = (p.start - w.end) * us
        if not T_DEAD - GRACE <= x <= T_ANSWER + GRACE:
            bad.append(at + "it starts %.1f us after the end (100 to 1000)" % x)
        x = (f - p.end) * us
        if not -EDGE <= x <= T_TURN + EDGE:
            bad.append(at + "DE falls %.1f us after the last stop bit (0 to 100)" % x)
        gap = max((b.t - a.t - 10 * bit) * us for a, b in zip(p.chars, p.chars[1:])) if len(p.chars) > 1 else 0
        if gap > T_GAP + EDGE:
            bad.append(at + "%.1f us between two characters (at most 500)" % gap)
        x = (p.end - p.start) * us
        if x > T_LEN * (len(p.data) + 4) + EDGE:
            bad.append(at + "it lasts %.1f us for %d bytes (at most 200 a byte)" % (x, len(p.data) + 4))
        if not p.whole or not p.ok:
            bad.append(at + ("wrong SUM" if p.whole else "not a whole packet"))
        if p.node != 0:
            bad.append(at + "node %r, not 0" % p.node)
        if w.kind == "host":
            exp = replies.pop(0) if replies else None
        else:
            exp = b"\x01\x01" if w.kind == "addr" else b"\x03"
        if p.data != exp:
            bad.append(at + "(%s) says %s, not %s" % (w.kind, p.data.hex(), exp.hex() if exp is not None else None))
    if replies:
        bad.append("%d replies of the host were never sent" % len(replies))
    # nobody else may be sending while DE is 1
    for r, f in win:
        if any(r + 1 < c < (f or t_end) for c, _ in e["rx"]):
            bad.append("DE is 1 at %.1f us while another board sends" % (r * us))
    # sense
    sns = e["sns_out"]
    if sns[0][1]:
        bad.append("SNS_OUT is 1 at the start")
    left = list(sns[1:])
    state = 0
    for w in want:
        if w.kind == "addr":
            k = asked.index(w)
            if not left or left[0][1] != 1:
                bad.append("SNS_OUT does not rise for the address at %.1f us" % (w.end * us))
                continue
            c = left.pop(0)[0]
            state = 1
            if k < len(win) and not win[k][0] <= c <= (win[k][1] or t_end):
                bad.append("SNS_OUT rises at %.1f us, outside the answer's DE window" % (c * us))
            if (c - w.end) * us > T_SENSE + GRACE:
                bad.append("SNS_OUT rises %.1f us after the address (at most 1000)" % ((c - w.end) * us))
        elif w.kind == "reset" and state:
            if not left or left[0][1] != 0:
                bad.append("SNS_OUT does not fall for the reset at %.1f us" % (w.end * us))
                continue
            x = (left.pop(0)[0] - w.end) * us
            state = 0
            if not -0.5e6 / BAUD - GRACE <= x <= T_RESET + GRACE:      # from the middle of the last stop bit
                bad.append("SNS_OUT falls %.1f us after the reset (0 to 500)" % x)
    if left:
        bad.append("SNS_OUT changes %d times without a reason, first at %.1f us" % (len(left), left[0][0] * us))
    return [w.kind for w in want], [p.data for p in ans], bad


# ================================================================ the host's stream

def stream_items(out):
    """The outbox bytes as [(raw, N, data, verdict)]: a packet starts at each
    E0; verdict is None when the next E0 (or the end) came first."""
    items = []
    k = 0
    if out and out[0] != SYNC:
        items.append((bytes(out[:1]), None, b"", None))
        while k < len(out) and out[k] != SYNC:
            k += 1
    while k < len(out):
        j = k + 1
        body, mark, verdict = [], False, None
        while j < len(out) and out[j] != SYNC:
            b = out[j]
            j += 1
            if body and len(body) == max(body[0], 1) and not mark:      # N and N - 1 data bytes are in
                verdict = b
                break
            if b == MARK and not mark:
                mark = True
                continue
            body.append((b + 1) & 0xFF if mark else b)
            mark = False
        raw = bytes(out[k:j])
        items.append((raw, body[0] if body else None, bytes(body[1:]), verdict))
        k = j
        while k < len(out) and out[k] != SYNC:          # bytes nobody asked for
            items.append((bytes(out[k:k + 1]), None, b"", None))
            k += 1
    return items


def stream_problems(out, expect):
    """`expect`: [(data, verdict)] a whole request to this board, or
    (characters after the node byte, None) a request that was cut short."""
    items = stream_items(out)
    bad = []
    for data, verdict in expect:
        if verdict is None:
            if items and items[0][3] is None and (bytes([SYNC]) + data).startswith(items[0][0]):
                items.pop(0)
            continue
        raw = bytes([SYNC]) + protect(bytes([len(data) + 1]) + data) + bytes([verdict])
        if not items or items[0][0] != raw:
            bad.append("the host got %s, not %s" % (items[0][0].hex() if items else "nothing", raw.hex()))
            return bad
        items.pop(0)
    if items:
        bad.append("the host got %d items too many, the first %s" % (len(items), items[0][0].hex()))
    return bad


# ================================================================ the bus model

class Step:
    """One packet (or stray characters) on the bus, and what follows it."""

    def __init__(self, chars, wait="ack", rate=0.0, gap_us=(0.0,), quiet_us=110.0, least_us=0.0,
                 sense_after=None, kind=None, stream=None):
        self.chars = bytes(chars)
        self.wait = wait                  # "ack": until DE has come and gone; else only quiet_us
        self.rate = rate                  # the sender's rate error
        self.gap_us = gap_us              # idle time before characters 1, 2, ... (repeated)
        self.quiet_us = quiet_us          # from the end of the packet, or from DE's fall, to the next step
        self.least_us = least_us          # and at least this long after the packet's end
        self.sense_after = sense_after    # (delay in us after the packet, level): the neighbour's sense
        self.kind = kind                  # what wants() must find for it (None: nothing)
        self.stream = stream              # what the host must see of it


class Bus:
    """The master and the other boards on RX and the neighbour on SNS_IN."""

    def __init__(self, clk_hz, steps, sense=0, start_us=T_START):
        self.clk, self.steps = clk_hz, collections.deque(steps)
        self.sense0 = sense
        self.ev = collections.deque()
        self.next = 0
        self.state = "init"
        self.start = start_us
        self.done_at = None

    def cy(self, us):
        return us * self.clk / 1e6

    def load(self, at):
        if not self.steps:
            self.state, self.next, self.done_at = "done", float("inf"), at
            return
        s = self.step = self.steps.popleft()
        bit = self.clk / (BAUD * (1 + s.rate))
        t = at
        ev = []
        for i, b in enumerate(s.chars):
            if i:
                t += self.cy(s.gap_us[(i - 1) % len(s.gap_us)])
            last = 1
            for k, v in enumerate([0] + [(b >> n) & 1 for n in range(8)] + [1]):
                if v != last:
                    ev.append((t + k * bit, RX, v))
                    last = v
            t += 10 * bit
        self.end = t
        if s.sense_after:
            ev.append((t + self.cy(s.sense_after[0]), SNS_IN, s.sense_after[1]))
        self.ev = collections.deque(sorted(ev))
        self.state = "send"
        self.next = self.ev[0][0]

    def __call__(self, rig):
        c = rig.cycle
        if c < self.next:
            return
        if self.state == "init":
            rig.set_ext(RX, 1)
            rig.set_ext(SNS_IN, self.sense0)
            self.load(self.cy(self.start))
        elif self.state == "send":
            while self.ev and self.ev[0][0] <= c:
                _, pin, v = self.ev.popleft()
                rig.set_ext(pin, v)
            if self.ev:
                self.next = self.ev[0][0]
            elif self.step.wait == "ack":
                self.state, self.next = "rise", self.end
            else:
                self.load(max(self.end + self.cy(self.step.quiet_us), self.end + self.cy(self.step.least_us), c + 1))
        elif self.state == "rise":
            self.next = c + 8
            if rig.level(DE):
                self.state = "fall"
            elif c > self.end + self.cy(1300):                   # the master's time-out
                self.load(c + self.cy(self.step.quiet_us))
        elif self.state == "fall":
            self.next = c + 8
            if not rig.level(DE):
                self.load(max(c + self.cy(self.step.quiet_us), self.end + self.cy(self.step.least_us)))


class Host:
    """The host behind the FIFOs: reads the outbox and, for each request
    with a good SUM, gives `app(data)`'s bytes after a delay of up to
    T_HOST. After a bad SUM it notes that the chip answered with status 03."""

    def __init__(self, clk_hz, app, delays):
        self.clk, self.app, self.delays = clk_hz, app, delays
        self.n = 0
        self.seen = 0                       # whole items handled
        self.due = collections.deque()
        self.replies = []

    def __call__(self, rig):
        if self.due and rig.cycle >= self.due[0][0]:
            r = self.due.popleft()[1]
            rig.send(bytes([len(r) + 1]) + r)
        out = rig.out[0]
        if len(out) == self.n:
            return
        self.n = len(out)
        if out[-1] not in (0, 1):
            return
        done = [i for i in stream_items(out) if i[3] is not None]
        for it in done[self.seen:]:
            if it[3] == 0:
                r = self.app(it[2])
                self.replies.append(r)
                d = self.delays[(len(self.replies) - 1) % len(self.delays)]
                self.due.append((rig.cycle + d * self.clk / 1e6, r))
            else:
                self.app(None)
        self.seen = len(done)


class Board:
    """The I/O board's application: command format revision 1.3 (KR14.23 to
    KR14.29), as far as the judge's sessions use it."""

    ID = b"KEYER;JVS I/O PCB;ver1.0;emulated, 2 players"
    FEATURES = bytes([0x01, 2, 12, 0, 0x02, 2, 0, 0, 0x03, 4, 10, 0, 0x12, 16, 0, 0, 0x00])

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.last = b"\x03"

    def __call__(self, d):
        if d is None:                       # the chip answered a wrong SUM itself
            self.last = b"\x03"
            return self.last
        if d == b"\x2F":
            return self.last
        status, rep, i = 1, b"", 0
        while i < len(d):
            c = d[i]
            if c == 0x10:
                rep += b"\x01" + self.ID + b"\x00"
                i += 1
            elif c in (0x11, 0x12, 0x13):
                rep += bytes([1, {0x11: 0x13, 0x12: 0x30, 0x13: 0x10}[c]])
                i += 1
            elif c == 0x14:
                rep += b"\x01" + self.FEATURES
                i += 1
            elif c == 0x15:
                rep += b"\x01"
                i = d.index(0, i) + 1
            elif c == 0x20:
                n = d[i + 1] * d[i + 2] + 1
                rep += b"\x02" if d[i + 1] > 2 else b"\x01" + self.some(n)      # more players than it has
                i += 3
            elif c in (0x21, 0x22):
                rep += b"\x01" + self.some(2 * d[i + 1])
                i += 2
            elif c == 0x32:
                rep += b"\x01"
                i += 2 + d[i + 1]
            elif c == 0x30:
                rep += b"\x01"
                i += 4
            else:
                status = 2                  # unknown command: the rest is dropped
                break
        self.last = bytes([status]) + rep
        return self.last

    def some(self, n):
        return bytes(self.rng.choice((0x00, 0x80, 0xE0, 0xD0, 0xDF, 0xCF, self.rng.randrange(256))) for _ in range(n))


class Replies:
    """A host that gives a prepared list, whatever the requests were."""

    def __init__(self, items):
        self.items = list(items)
        self.k = 0

    def __call__(self, d):
        if d is None:
            return b"\x03"
        self.k += 1
        return self.items[self.k - 1] if self.k <= len(self.items) else b"\x01"


# ================================================================ sessions

F0 = b"\xF0\xD9"
Session = collections.namedtuple("Session", "steps sense app expected")


class Script:
    """Builds a session: the steps, and beside them what must come of each."""

    def __init__(self, seed, easy=False):
        self.r = random.Random(seed)
        self.steps = []
        self.expected = []                  # replies the host will give, in order

    def shape(self, ack):
        """Rate, gaps and quiet time of one packet, inside TASK.md's limits."""
        r = self.r
        gaps = [(0.0,), (0.0,), (0.0, 0.0, 120.0), (200.0, 0.0, 0.0, 3.0), (15.0,)][r.randrange(5)]
        quiet = r.uniform(105, 250)
        return dict(rate=r.choice((-0.01, 0.0, 0.01)), gap_us=gaps, quiet_us=quiet)

    def reset(self, times=2, **kw):
        for _ in range(times):
            self.steps.append(Step(packet(BROADCAST, F0), wait=None, kind="reset", **{**self.shape(False), **kw}))

    def address(self, n, kind="addr", spoil=0, **kw):
        a = dict(self.shape(True), least_us=1050.0)          # KR14.16: more than 1 ms between them
        a.update(kw)
        self.steps.append(Step(packet(BROADCAST, bytes([0xF1, n]), spoil), kind=kind,
                               wait="ack" if kind else None, **a))

    def ask(self, node, data, reply, **kw):
        self.expected.append(bytes(reply))
        self.steps.append(Step(packet(node, data), kind="host", stream=(bytes(data), 0),
                               **{**self.shape(True), **kw}))

    def spoilt(self, node, data, spoil=0x40, at=None, **kw):
        """A wrong SUM: in the SUM itself, or a data byte changed on the way."""
        data = bytes(data)
        if at is None:
            chars, seen = packet(node, data, spoil), data
        else:
            seen = data[:at] + bytes([data[at] ^ spoil]) + data[at + 1:]
            body = bytes([node, len(data) + 1])
            chars = bytes([SYNC]) + protect(body + seen + bytes([(sum(body) + sum(data)) & 0xFF]))
        self.steps.append(Step(chars, kind="badsum", stream=(seen, 1), **{**self.shape(True), **kw}))

    def cut(self, node, data, keep, own, **kw):
        """Only the first `keep` characters of the packet are sent."""
        chars = packet(node, data)[:keep]
        self.steps.append(Step(chars, wait=None, stream=(chars[2:], None) if own else None,
                               **{**self.shape(False), **kw}))

    def other(self, node, data, answer, **kw):
        """A request to another board, and that board's answer to the master."""
        self.steps.append(Step(packet(node, data), wait=None, **{**self.shape(False), **kw}))
        if answer is not None:
            self.steps.append(Step(packet(0, answer), wait=None, **self.shape(False)))

    def unanswered(self, chars, quiet_us=1100.0, **kw):
        """Nobody answers: the master waits its millisecond."""
        self.steps.append(Step(chars, wait=None, **{**self.shape(False), "quiet_us": quiet_us, **kw}))

    def data(self, n, marks=0.15):
        r = self.r
        return bytes(r.choice((SYNC, MARK)) if r.random() < marks else r.randrange(256) for _ in range(n))


def session_boot():
    """The master's start-up with a real board behind the chip: reset twice,
    address 1 (the only board: SNS_IN 0, 5 V), identification, then polling."""
    s, b = Script(1), Board(7)
    s.reset()
    s.address(1)
    main_id = b"\x15NAMCO LTD.;TEKKEN2;ver1.6; TEKKEN2  ver B\x00"
    for d in (b"\x10", b"\x11\x12\x13", b"\x14", main_id, b"\x20\x02\x02\x21\x02\x22\x04", b"\x2F",
              b"\x32\x03\xE0\xD0\xDF\x20\x02\x02", b"\x20\x03\x02\x21\x01", b"\x21\x02\x5A\x20\x01\x01",
              b"\x30\x01\xD0\xE0"):
        s.ask(1, d, b(d))
    return Session(s.steps, 0, Board(7), s.expected)


def session_random():
    """Random addresses, requests and answers of 1 to 40 bytes, a new address
    after a reset."""
    s = Script(2)
    r = s.r
    for node, sizes in ((r.randrange(2, 31), (1, 40, 3, 17, 2)), (31, (1, 9, 25, 1))):
        s.reset(r.choice((1, 2)))
        s.address(node)
        for i, n in enumerate(sizes):
            m = 1 if i == 0 else r.randrange(1, 41)
            reply = s.data(m) if i != 2 else sum_is(0, SYNC if node == 31 else MARK, 3 + i)     # a marked SUM
            s.ask(node, s.data(n), reply)
    return Session(s.steps, 0, Replies(s.expected), s.expected)


def session_chain():
    """Two boards further out: SNS_IN is 1 (2.5 V) until the nearer of them
    has its address. Their traffic, answers to node 0 included, is not ours."""
    s = Script(3)
    s.unanswered(packet(3, b"\x11"))                     # no address yet
    s.other(0x11, s.data(5), b"\x01\x01\x13")            # an answer to node 0 before we have an address
    for turn in range(2):
        first = 1 + 20 * turn
        s.reset(sense_after=(5.0, 1))
        s.address(first, kind=None, quiet_us=130.0, least_us=0.0)
        s.steps.append(Step(packet(0, b"\x01\x01"), wait=None, quiet_us=600.0))
        s.address(first + 1, kind=None, quiet_us=101.0, least_us=0.0, sense_after=(2.0, 0))
        s.steps.append(Step(packet(0, b"\x01\x01"), wait=None, quiet_us=600.0))
        s.address(first + 2)
        s.address(first + 3, kind=None, quiet_us=300.0, least_us=0.0)      # the board nearer the master
        s.steps.append(Step(packet(0, b"\x01\x01"), wait=None, quiet_us=600.0))
        s.ask(first + 2, s.data(6), s.data(4))
        s.other(first, s.data(12), s.data(9))
        s.other(first + 1, bytes([first + 2, 2, 0x11]), s.data(3))         # our number in its data
        s.steps.append(Step(packet(BROADCAST, b"\xF2\x01"), wait=None, quiet_us=1100.0))     # not answered
        s.ask(first + 2, s.data(3), s.data(7))
    s.reset(1, sense_after=(5.0, 1))
    s.unanswered(packet(23, b"\x11"))                    # the address is forgotten
    return Session(s.steps, 1, Replies(s.expected), s.expected)


def session_long(which):
    """The longest packets the standard allows, and byte counts of E0 and D0."""
    s = Script(4 + which)
    s.address(5)
    if which == 0:                         # byte count 255 both ways
        s.ask(5, s.data(254, 0.05), s.data(254, 0.05), rate=0.01, gap_us=(0.0,))
    elif which == 1:                       # counts E0 and D0, every data byte marked in the answer
        s.ask(5, s.data(0xDF, 0.3), bytes([SYNC, MARK] * 104)[:0xCF], rate=-0.01, gap_us=(0.0,))
    else:                                  # every data byte marked in the request, counts D0 and E0
        s.ask(5, bytes([MARK, SYNC] * 104)[:0xCF], s.data(0xDF, 0.3), rate=0.01, gap_us=(0.0,))
    return Session(s.steps, 0, Replies(s.expected), s.expected)


def sum_is(node, value, n=4, seed=0):
    """Data of n bytes whose packet to `node` has the SUM `value`."""
    r = random.Random(seed)
    d = bytes(r.randrange(1, 200) for _ in range(n - 1))
    d += bytes([(value - node - n - 1 - sum(d)) & 0xFF])
    assert packet(node, d)[-2:] == bytes([MARK, value - 1])
    return d


def session_errors():
    """Wrong SUMs: in a request (status 03, and the host is told), in the
    address packet (status 03, no address), in a reset (nothing happens)."""
    s, b = Script(8), Board(9)
    s.reset(1)
    s.address(1, kind="badaddr", spoil=0x01)
    s.unanswered(packet(1, b"\x11"))                     # so it has no address
    s.address(1)
    for d in (b"\x11", sum_is(1, SYNC), sum_is(1, MARK, seed=1)):
        s.ask(1, d, b(d))
    s.spoilt(1, b"\x20\x02\x02", spoil=0x80)
    b(None)
    s.ask(1, b"\x20\x02\x02", b(b"\x20\x02\x02"))
    s.ask(1, b"\x2F", b(b"\x2F"))
    s.spoilt(1, bytes([0x32, 5, 1, 2, 3, 4, 5]), spoil=0x08, at=4)
    b(None)
    s.ask(1, b"\x2F", b(b"\x2F"))                        # sends the status 03 packet again
    s.spoilt(1, s.data(30), spoil=0x01, at=29)
    b(None)
    s.unanswered(packet(BROADCAST, F0, spoil=0x10))      # not a reset
    s.unanswered(packet(4, s.data(4), spoil=0x02))       # another board's trouble
    s.ask(1, b"\x12\x13", b(b"\x12\x13"))
    return Session(s.steps, 0, Board(9), s.expected)


def session_cut():
    """Packets that stop early, and characters that belong to no packet: the
    next SYNC starts afresh."""
    s = Script(10)
    s.steps.append(Step(b"\x01\x02\x11\x14\xD0", wait=None, quiet_us=150.0))         # no SYNC before them
    s.cut(BROADCAST, b"\xF1\x07", 5, False)              # the address packet without its SUM
    s.address(9)
    s.cut(9, b"\x20\x02\x02", 6, True)                   # no SUM
    s.ask(9, s.data(3), s.data(5))
    s.cut(9, b"\x32\x02\xE0\x05", 6, True)               # ends in the marker code
    s.ask(9, b"\x11\x12", s.data(2))
    s.cut(9, b"\x11", 1, False)                          # a SYNC alone
    s.ask(9, s.data(2), s.data(3))
    s.cut(9, s.data(20, 0.0), 14, True)
    s.cut(BROADCAST, F0, 5, False)                       # a reset without its SUM
    s.cut(4, s.data(30), 9, False)
    s.steps.append(Step(b"\x09\x02\x11\x1C", wait=None, quiet_us=1100.0))            # a request without SYNC
    s.ask(9, s.data(8), s.data(8))
    return Session(s.steps, 0, Replies(s.expected), s.expected)


def session_timing():
    """Short packets at the ends of the master's and the host's limits."""
    s = Script(11)
    s.reset(2, quiet_us=100.0, rate=0.01, gap_us=(0.0,))
    s.address(1, rate=-0.01, gap_us=(0.0,), quiet_us=100.0)
    for i in range(8):
        d, r = s.data(1 + i % 3), s.data(1 + i % 4)
        kw = dict(rate=(0.01, -0.01, 0.0)[i % 3], gap_us=((0.0,), (200.0,))[i % 2], quiet_us=100.0)
        s.ask(1, d, r, **kw)
        if i % 3 == 2:
            s.spoilt(1, d, **kw)
    return Session(s.steps, 0, Replies(s.expected), s.expected)


SESSIONS = {"boot": session_boot, "random": session_random, "chain": session_chain,
            "long0": functools.partial(session_long, 0), "long1": functools.partial(session_long, 1),
            "long2": functools.partial(session_long, 2), "errors": session_errors, "cut": session_cut,
            "timing": session_timing}
DELAYS = {"timing": (400.0, 0.0)}                      # the host's delays; the others: random


def play(rig, name):
    """Run a session on a rig (the golden model's or the judge's own)."""
    s = SESSIONS[name]()
    delays = DELAYS.get(name) or [random.Random(99).uniform(0, T_HOST) for _ in range(20)]
    bus = rig.add(Bus(rig.clk_hz, s.steps, s.sense))
    host = rig.add(Host(rig.clk_hz, s.app, delays))
    budget = sum(len(x.chars) * (87 + max(x.gap_us)) + 1600 + x.quiet_us + x.least_us
                 + (len(x.stream[0]) if x.stream else 0) for x in s.steps)
    budget += sum(400 * (len(r) + 5) + 1200 for r in s.expected)
    limit = rig.cycles(budget * 1000)
    chunk = rig.cycles(100_000)
    while bus.done_at is None and rig.cycle < limit:
        rig.run(cycles=chunk)
    rig.run(cycles=rig.cycles(300_000))
    assert bus.done_at is not None, "the session did not end in %d ms (DE stuck at 1?)" % (budget / 1000)
    return s, host


def recording(rig, edges=None):
    e = {n: rig.edges(p) for n, p in PINS.items()}
    e.update(edges or {})
    return e


def verdict_problems(clk_hz, e, t_end, out, out_at):
    """Each verdict byte leaves the outbox within T_VERDICT of the packet."""
    pk, _ = packets(uart_chars(e["rx"], clk_hz, t_end, False)[0], clk_hz)
    ends = [w.end for w in wants(pk, e["sns_in"]) if w.kind in ("host", "badsum")]
    pos, at = 0, []
    for raw, _, _, v in stream_items(out):
        pos += len(raw)
        if v is not None:
            at.append(out_at[pos - 1])
    return ["the verdict comes %.1f us after the request (at most 100)" % ((a - x) * 1e6 / clk_hz)
            for x, a in zip(ends, at) if (a - x) * 1e6 / clk_hz > T_VERDICT + GRACE]


def problems(rig, s, edges=None, out=None, out_at=None, more=0):
    """Every check on a played session, or on an edited copy of its
    recording (`edges`, `out`, `out_at`; `more` cycles longer)."""
    e = recording(rig, edges)
    t_end = rig.cycle + more
    out = rig.out[0] if out is None else out
    kinds, _, bad = read_bus(rig.clk_hz, e, t_end, s.expected)
    planned = [x.kind for x in s.steps if x.kind]
    assert kinds == planned, "the judge's own bus went wrong: %s for %s" % (kinds, planned)
    bad += stream_problems(out, [x.stream for x in s.steps if x.stream])
    return bad + verdict_problems(rig.clk_hz, e, t_end, out, rig.out_at[0] if out_at is None else out_at)


# ================================================================ firmware tests

_RUNS = {}


def run_fw(name, clk_hz, path=None):
    """One run of a session, kept for the tests of this process that share it."""
    key = (name, clk_hz, path)
    if key not in _RUNS:
        rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=512)
        s, _ = play(rig, name)
        _RUNS.clear()
        _RUNS[key] = (rig, s)
    return _RUNS[key]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_jvs_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not [ln for ln in report.splitlines() if ln.split()[:1] in (["LATE"], ["UNBOUNDED"], ["LIMIT"])], report


def test_jvs_fits_default():
    """--check-timing with the file's own CLK_HZ, which must be 60 MHz."""
    import re
    import subprocess
    path = pj.fw_path(FW)
    with open(path) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60_?000_?000\b", f.read(), re.M), "no .equ CLK_HZ, 60000000"
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    pj.assemble(path, RTL_CLK_HZ, max_words=512)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ["boot", "random", "chain", "long0", "long1", "long2"])
def test_jvs_decodes(name, clk_hz):
    rig, s = run_fw(name, clk_hz)
    bad = problems(rig, s)
    assert not bad, "\n".join(bad[:12])


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ["errors", "cut"])
def test_jvs_errors(name, clk_hz):
    rig, s = run_fw(name, clk_hz)
    bad = problems(rig, s)
    assert not bad, "\n".join(bad[:12])


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_jvs_timing(clk_hz):
    """The standard's timing table at the ends of the master's rate (1% fast
    and slow), of its quiet time (100 us) and of the host's delay (400 us)."""
    rig, s = run_fw("timing", clk_hz)
    bad = problems(rig, s)
    assert not bad, "\n".join(bad[:12])


def sigrok_bytes(vcd):
    """The characters sigrok's uart decoder reads on the line, and its complaints."""
    anns = pj.decode(vcd, ["uart:rx=line:baudrate=%d" % BAUD])
    bad = [a for a in anns if "arning" in a.row or "rror" in a.text]
    return bytes(int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2), bad


@pj.need_sigrok()
def test_jvs_uart_layer(tmp_path):
    """The character layer read by sigrok's uart decoder: the same bytes."""
    rig, s = run_fw("random", pj.CLOCKS[0])
    line = bus_line(rig.edges(TX), rig.edges(DE))
    got, bad = sigrok_bytes(pj.write_vcd(tmp_path / "l.vcd", rig.clk_hz, {"line": line}, rig.cycle))
    assert not bad, bad[:5]
    chars, _ = uart_chars(line, rig.clk_hz, rig.cycle, True)
    assert got == bytes(c.byte for c in chars)
    hosts = [packet(0, r) for r in s.expected]
    assert got and all(h in got for h in hosts), "sigrok read %s" % got.hex()


def moved(edges, old, new):
    """An edge list with the change at cycle `old` at `new` instead."""
    return sorted([(new if c == old else c, v) for c, v in edges])


def retimed(tx, p, starts, scale=1.0):
    """TX with the characters of the answer `p` at `starts`, each
    character's own edges kept (or stretched by `scale`)."""
    ends = [c.t for c in p.chars[1:]] + [p.end + 1]
    out = [x for x in tx if x[0] < p.start or x[0] > p.end]
    for c, nxt, t in zip(p.chars, ends, starts):
        out += [(int(round(t + (x - c.t) * scale)), v) for x, v in tx if c.t <= x < nxt]
    return sorted(out)


def broken_copies(rig, s):
    """{what: (edited recording, what the judge must say)}. Every edit is
    placed from the request or the answer in the recording and from a limit
    of TASK.md, so it is wrong whatever right device made the recording."""
    e = recording(rig)
    clk = rig.clk_hz
    us, bit = clk / 1e6, clk / BAUD
    want = wants(packets(uart_chars(e["rx"], clk, rig.cycle, False)[0], clk)[0], e["sns_in"])
    ans, _ = packets(uart_chars(bus_line(e["tx"], e["de"]), clk, rig.cycle, True)[0], clk)
    asked = [w for w in want if w.kind != "reset"]
    q, p = asked[-1].end, ans[-1]                                  # the last request's end, its answer
    rise, fall = [c for c, _ in e["de"][-2:]]
    byte = p.chars[3].t                                            # the answer's status byte
    more = int((2 * T_ANSWER + 1.5 * T_LEN * (len(p.data) + 4)) * us)     # room for the longest copy
    out = {}

    def cyc(x):
        return int(round(x))

    def add(what, says, **kw):
        out[what] = (dict(more=more, **kw), says)

    def answer(what, says, starts, scale=1.0, on=None):
        """The last answer with its characters elsewhere, DE around it."""
        end = starts[-1] + 10 * bit * scale
        de = moved(moved(e["de"], fall, cyc(end + 0.5 * T_TURN * us)), rise, cyc(rise if on is None else on))
        add(what, says, edges={"tx": retimed(e["tx"], p, starts, scale), "de": de})

    def shifted(first):
        return [c.t - p.start + first for c in p.chars]

    add("a data bit", "wrong SUM",
        edges={"tx": pj.invert(e["tx"], cyc(byte + 4 * bit), cyc(byte + 5 * bit))})
    add("a stop bit", "no stop bit",
        edges={"tx": pj.invert(e["tx"], cyc(byte + 9.1 * bit), cyc(byte + 9.9 * bit))})
    add("no answer", "DE goes high", edges={"de": e["de"][:-2]})
    add("an answer to a reset", "DE goes high",
        edges={"de": sorted(e["de"] + [(cyc(want[0].end + 0.2 * T_DEAD * us), 1),
                                       (cyc(want[0].end + 0.6 * T_DEAD * us), 0)])})
    add("DE off inside the answer", "DE goes high",
        edges={"de": pj.invert(e["de"], cyc(byte + 3 * bit), cyc(byte + 6 * bit))})
    add("DE on during the request", "DE rises", edges={"de": moved(e["de"], rise, cyc(q - 20 * bit))})
    answer("DE on late", "DE rises", shifted(max(p.start, q + 0.3 * T_ANSWER * us)), on=q + 1.5 * T_TURN * us)
    add("DE off before the last stop bit", "DE falls", edges={"de": moved(e["de"], fall, cyc(p.end - 0.5 * bit))})
    add("DE held", "DE falls", edges={"de": moved(e["de"], fall, cyc(p.end + 1.5 * T_TURN * us))})
    answer("the answer early", "it starts", shifted(q + 0.7 * T_DEAD * us), on=q + 0.3 * T_DEAD * us)
    answer("the answer late", "it starts", shifted(q + 1.3 * T_ANSWER * us), on=q + 0.5 * T_TURN * us)
    d = p.chars[0].t + 10 * bit + 1.5 * T_GAP * us - p.chars[1].t
    answer("a gap", "between two characters", [p.start] + [c.t + d for c in p.chars[1:]])
    n = len(p.chars)
    pitch = (1.2 * T_LEN * (len(p.data) + 4) * us - 10 * bit) / (n - 1)
    answer("a long answer", "it lasts", [p.start + k * pitch for k in range(n)])
    answer("a slow answer", "an edge", [p.start + k * 10.5 * bit for k in range(n)], scale=1.05)
    # the sense line: the first address, and the reset after it
    k = next(i for i, w in enumerate(asked) if w.kind == "addr")
    up, a, down = asked[k].end, ans[k], next(w.end for w in want if w.kind == "reset" and w.end > asked[k].end)
    sns = e["sns_out"]
    (c_up, _), (c_down, _) = sns[1:3]
    add("no sense", "does not rise", edges={"sns_out": sns[:1]})
    add("sense during the request", "outside the answer's DE window",
        edges={"sns_out": moved(sns, c_up, cyc(up - 5 * bit))})
    add("sense after the answer", "outside the answer's DE window",
        edges={"sns_out": moved(sns, c_up, cyc(a.end + 1.5 * T_TURN * us))})
    add("sense late", "after the address",
        edges={"sns_out": moved(sns, c_up, cyc(max(a.end + 1.5 * T_TURN * us, up + 1.3 * T_SENSE * us)))})
    add("the reset early", "SNS_OUT falls", edges={"sns_out": moved(sns, c_down, cyc(down - 20 * bit))})
    add("the reset late", "SNS_OUT falls", edges={"sns_out": moved(sns, c_down, cyc(down + 1.2 * T_RESET * us))})
    add("sense in the last answer", "without a reason",
        edges={"sns_out": pj.invert(sns, cyc(p.start), cyc(p.end))})
    # the host's bytes
    items = stream_items(rig.out[0])
    last = len(rig.out[0]) - len(items[-1][0])                      # where the last request starts
    o = list(rig.out[0])
    add("a byte count", "the host got", out=o[:last + 1] + [o[last + 1] ^ 1] + o[last + 2:])
    add("a verdict", "the host got", out=o[:-1] + [o[-1] ^ 1])
    add("a lost request", "the host got", out=o[:last])
    add("a late verdict", "the verdict comes", out_at=rig.out_at[0][:-1] + [cyc(q + 1.5 * T_VERDICT * us)])
    return out


def broken_unseen(rig, s):
    """The broken copies the judge lets pass, or refuses for another reason."""
    out = []
    for what, (kw, says) in broken_copies(rig, s).items():
        bad = problems(rig, s, **kw)
        if not any(says in b for b in bad):
            out.append("%s: %s" % (what, bad[:3]))
    return out


def test_jvs_broken():
    rig, s = run_fw("random", pj.CLOCKS[0])
    bad = problems(rig, s)
    assert not bad, "the recording is not good before it is broken: " + "\n".join(bad[:5])
    unseen = broken_unseen(rig, s)
    assert not unseen, "\n".join(unseen)


# ================================================================ self-checks

class ModelRig:
    """proto_judge.Rig's interface around the judge's own slave, in Python:
    steps of 4 cycles (1 at a low clock), no
    Keyer core."""

    edges = pj.Rig.edges
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, clk_hz, slave):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.tick = 4 if clk_hz >= 50e6 else 1
        self.pads = 0
        self.trace = [(0, 0)]
        self.models = []
        self.out, self.out_at = {0: [], 1: []}, {0: [], 1: []}
        self.inbox = collections.deque()
        self.later = []                     # (cycle, pin, level) the slave has put off
        self.slave = slave(self)

    def add(self, m):
        self.models.append(m)
        return m

    def send(self, data, tid=0):
        self.inbox.extend(data)

    def set_ext(self, pin, v):
        self.pads = self.pads & ~(1 << pin) | (1 if v else 0) << pin

    def level(self, pin):
        return self.pads >> pin & 1

    def push(self, b):
        self.out[0].append(b)
        self.out_at[0].append(self.cycle)

    def run(self, cycles):
        end = self.cycle + cycles
        while self.cycle < end:
            for m in self.models:
                m(self)
            next(self.slave)
            if self.later:
                for x in [x for x in self.later if x[0] <= self.cycle]:
                    self.later.remove(x)
                    self.set_ext(x[1], x[2])
            self.cycle += self.tick
            if self.pads != self.trace[-1][1]:
                self.trace.append((self.cycle, self.pads))


def slave(rig, de_on=20.0, start=120.0, gap=0.0, de_off=10.0, sense="mid", baud=BAUD, jitter=0.0, fault="",
          sns_off=0.0, verdict=0.0, hold=False, raw_gap=0.0):
    """An I/O board in Python: the judge's reading of the standard, with its
    timing as parameters and single faults to be found. `gap` is cut to what
    the answer's length allows and falls before different characters in
    turn; `hold` gives the host a request only once it is whole."""
    held, answers = [], [0]

    def push(b):
        if hold:
            held.append(b)
        else:
            rig.push(b)

    us = rig.clk_hz / 1e6
    bit = rig.clk_hz / BAUD
    out_bit = rig.clk_hz / baud

    def until(c):
        while rig.cycle < c:
            yield

    def rx():
        while not rig.level(RX):
            yield
        while rig.level(RX):
            yield
        t = rig.cycle
        v = 0
        for k in range(8):
            yield from until(t + (k + 1.5) * bit)
            v |= rig.level(RX) << (7 - k if fault == "bit order" else k)
        yield from until(t + 9.5 * bit)
        return v, t + 10 * bit

    def answer(end, data, sense_rise=False):
        if fault == "driver early":
            yield from until(end - 3 * us)
        yield from until(end + de_on * us)
        if fault == "sense early" and sense_rise:
            rig.set_ext(SNS_OUT, 1)
            yield from until(end + (de_on + 5) * us)
        if fault == "tx late":
            rig.set_ext(TX, 0)
        rig.set_ext(DE, 1)
        if sense == "rise" and sense_rise:
            rig.set_ext(SNS_OUT, 1)
        if fault == "tx late":
            yield
        rig.set_ext(TX, 1)
        if data is None:                                  # from the host
            while not rig.inbox:
                yield
            n = rig.inbox.popleft()
            data = []
            while len(data) < n - 1:
                while not rig.inbox:
                    yield
                data.append(rig.inbox.popleft())
        body = bytes([1 if fault == "node" else 0, len(data) + (0 if fault == "count" else 1)]) + bytes(data)
        body += bytes([(sum(body) + (1 if fault == "sum" else 0) + (SYNC if fault == "sum with sync" else 0)) & 0xFF])
        plain = {"no marks": len(body), "sum not marked": 1}.get(fault, 0)
        chars = bytes([SYNC]) + protect(body[:len(body) - plain]) + body[len(body) - plain:]
        yield from until(end + start * us)
        t = max(rig.cycle, end + start * us)
        spare = T_LEN * (len(body) + 1) - len(chars) * 10e6 / BAUD - 1
        answers[0] += 1
        where = 1 + answers[0] % (len(chars) - 1)
        if sense == "late" and sense_rise:
            rig.later.append((end + T_SENSE * us, SNS_OUT, 1))
        for i, b in enumerate(chars):
            if i == where:
                t += (raw_gap or max(0.0, min(gap, spare))) * us
            for k, v in enumerate([0] + [b >> n & 1 for n in range(8)] + [1]):
                yield from until(t + k * out_bit + (jitter * us if k % 2 else 0))
                rig.set_ext(TX, v)
            t += 10 * out_bit
            if sense == "mid" and sense_rise and i == 2 and fault not in ("no sense", "sense late"):
                rig.set_ext(SNS_OUT, 1)
            yield from until(t + min(de_off, 0.0) * us)
        yield from until(t + de_off * us)
        rig.set_ext(DE, 0)
        if sense in ("fall", "late") and sense_rise and not rig.level(SNS_OUT):
            rig.later = [x for x in rig.later if not x[2]]
            rig.set_ext(SNS_OUT, 1)
        if fault == "sense late" and sense_rise:
            yield
            rig.set_ext(SNS_OUT, 1)

    addr = 0 if fault == "address 0" else None
    rig.set_ext(TX, 1)
    body = None
    mark = False
    while True:
        b, end = yield from rx()
        if b == SYNC and not (fault == "no resync" and body is not None):
            body, mark = [], False if fault != "sticky mark" else mark
            held.clear()
            continue
        if body is None:
            continue
        if b == MARK and not mark:
            mark = True
            continue
        body.append((b + 1) & 0xFF if mark else b)
        mark = False
        own = addr is not None and body[0] == addr
        if fault == "all nodes" and body[0] != BROADCAST:
            own = True
        if own and len(body) > 1:
            if len(body) == 2:
                push(SYNC)
            if len(body) < 2 + body[1] or body[1] == 0:
                for x in protect(body[-1:]) if fault != "plain stream" else body[-1:]:
                    push(x)
        if not own and body[0] != BROADCAST:
            body = None
            continue
        if len(body) < 2 or len(body) < 2 + body[1]:
            continue
        ok = sum(body[:-1]) & 0xFF == body[-1] or fault == "no check"
        data, node = body[2:-1], body[0]
        body = None
        if own:
            yield from until(end + verdict * us)
            for x in held + [0 if ok else 1]:
                rig.push(x)
            held.clear()
            if ok or fault != "silent on errors":
                yield from answer(end, None if ok else [2 if fault == "wrong status" else 3])
        elif data == [0xF0, 0xD9] and (ok or fault == "reset unchecked"):
            if fault != "keeps address":
                addr = None
            if fault != "keeps sense":
                rig.later.append((end + sns_off * us, SNS_OUT, 0))
        elif data and data[0] == 0xF1 and (addr is None or fault == "address again"):
            if fault == "sense sampled late":
                yield from until(end + 4 * us)
            if rig.level(SNS_IN) and fault != "sense ignored":
                continue
            if ok:
                addr = data[1]
                yield from answer(end, [1, 1], True)
            else:
                yield from answer(end, [3])
        elif node == BROADCAST and fault == "answers broadcast" and ok:
            yield from answer(end, [1])


def model_problems(name, clk_hz=pj.CLOCKS[0], **kw):
    """The problems the judge finds with its own slave. A slave that goes so
    wrong that the session does not end counts as one."""
    rig = ModelRig(clk_hz, functools.partial(slave, **kw))
    try:
        s, _ = play(rig, name)
    except AssertionError as err:
        return [str(err)], None, None
    return problems(rig, s), rig, s


def test_jvs_selfcheck_vectors():
    """The standard's printed values: the marker example of page 14 through
    the encoder and the decoder; the example strings and revisions of the
    command format. It prints no packet with its SUM, so the SUMs here are
    worked by hand from its rule."""
    data = bytes.fromhex("1008C900E012F3A9D0FF91")
    wire = bytes.fromhex("1008C900D0DF12F3A9D0CFFF91")
    assert protect(data) == wire
    clk = pj.CLOCKS[0]
    bit = clk / BAUD

    def read(chars):
        t, e = 1000.0, [(0, 1)]
        for b in chars:
            for k, v in enumerate([0] + [b >> n & 1 for n in range(8)] + [1]):
                if v != e[-1][1]:
                    e.append((int(round(t + k * bit)), v))
            t += 10 * bit
        got, bad = uart_chars(e, clk, int(t + 5000), True)
        assert not bad and bytes(c.byte for c in got) == bytes(chars)
        return packets(got, clk)[0]

    (p,) = read(bytes([SYNC]) + wire)          # read as a packet: node 10, count 08, and 7 of its 8 bytes...
    assert p.whole and p.node == 0x10 and p.data == bytes.fromhex("C900E012F3A9D0")
    # 10 + 08 + C9 + 00 + E0 + 12 + F3 + A9 + D0 = 53F: SUM would be 3F, and FF is not
    assert not p.ok
    (p,) = read(bytes([SYNC]) + wire[:-2] + b"\x3F")
    assert p.whole and p.ok
    assert packet(BROADCAST, F0) == bytes.fromhex("E0FF03F0D9CB")
    assert packet(BROADCAST, b"\xF1\x01") == bytes.fromhex("E0FF03F101F4")
    assert packet(0, b"\x01\x01") == bytes.fromhex("E00003010105")
    assert packet(0, b"\x03") == bytes.fromhex("E000020305")
    b = Board(0)
    assert b(b"\x11\x12\x13") == bytes([1, 1, 0x13, 1, 0x30, 1, 0x10])


DEVICES = {
    "fast": dict(de_on=0.0, start=100.0, de_off=0.0, sense="rise"),
    "middle": dict(de_on=50.0, start=500.0, de_off=50.0, gap=100.0, verdict=50.0, sns_off=250.0),
    "slow": dict(de_on=100.0, start=1000.0, de_off=100.0, sense="late", gap=500.0, verdict=100.0, sns_off=500.0),
    # the freedoms: limits mixed, uneven bits and characters, the sense line
    # changing with DE's fall, a cut request never shown to the host
    "free1": dict(de_on=100.0, start=100.0, de_off=0.0, sense="fall", gap=300.0, jitter=0.2, hold=True, verdict=100.0),
    "free2": dict(de_on=0.0, start=1000.0, de_off=100.0, sense="rise", gap=37.0, jitter=-0.2, hold=True,
                  sns_off=400.0)}


@pytest.mark.parametrize("device", sorted(DEVICES))
@pytest.mark.parametrize("name", sorted(SESSIONS))
def test_jvs_selfcheck_model(name, device):
    """The judge's own slave passes every check in every session, at the
    fast end, in the middle and at the slow end of every limit in TASK.md."""
    bad, _, _ = model_problems(name, **DEVICES[device])
    assert not bad, "\n".join(bad[:10])


@pytest.mark.parametrize("device", sorted(DEVICES))
@pytest.mark.parametrize("clk_hz", [pj.CLOCKS[1], RTL_CLK_HZ])
def test_jvs_selfcheck_clocks(clk_hz, device):
    bad, _, _ = model_problems("timing", clk_hz, **DEVICES[device])
    assert not bad, "\n".join(bad[:10])


FAULTS = [
    ("timing", dict(de_on=103.0)), ("timing", dict(start=97.0)), ("timing", dict(start=1003.0)),
    ("timing", dict(raw_gap=505.0)), ("timing", dict(de_off=102.0)), ("timing", dict(baud=BAUD * 1.05)),
    ("timing", dict(jitter=0.5)), ("timing", dict(de_on=-3.0)), ("timing", dict(de_off=-3.0))] + [
    ("timing", dict(fault=f)) for f in (
        "bit order", "tx late", "sense early", "no sense", "sense late", "node", "count", "sum", "sum with sync",
        "silent on errors", "wrong status", "no check")] + [
    ("timing", dict(verdict=110.0)), ("random", dict(sns_off=510.0))] + [
    ("chain", dict(fault=f)) for f in (
        "address 0", "all nodes", "address again", "sense sampled late", "sense ignored", "keeps address",
        "keeps sense", "answers broadcast")] + [
    ("errors", dict(fault=f)) for f in ("no check", "silent on errors", "reset unchecked", "wrong status")] + [
    ("cut", dict(fault=f)) for f in ("no resync", "sticky mark")] + [
    ("random", dict(fault=f)) for f in ("no marks", "sum not marked", "plain stream")]


@pytest.mark.parametrize("name,kw", FAULTS, ids=lambda x: x if isinstance(x, str) else "-".join(map(str, x.values())))
def test_jvs_selfcheck_faults(name, kw):
    """Each single fault of the slave is found."""
    bad, _, _ = model_problems(name, **kw)
    assert bad, "%s passes with %s" % (name, kw)


@pytest.mark.parametrize("device", sorted(DEVICES))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_jvs_selfcheck_broken(clk_hz, device):
    """Each edited copy is refused for its own reason, whichever right
    device made the recording."""
    bad, rig, s = model_problems("random", clk_hz, **DEVICES[device])
    assert not bad
    unseen = broken_unseen(rig, s)
    assert not unseen, "\n".join(unseen)


@pj.need_sigrok()
def test_jvs_selfcheck_uart(tmp_path):
    """sigrok's uart decoder reads the judge's own answers."""
    _, rig, s = model_problems("timing")
    line = bus_line(rig.edges(TX), rig.edges(DE))
    got, bad = sigrok_bytes(pj.write_vcd(tmp_path / "m.vcd", rig.clk_hz, {"line": line}, rig.cycle))
    assert not bad and got == bytes(c.byte for c in uart_chars(line, rig.clk_hz, rig.cycle, True)[0])
    assert all(packet(0, r) in got for r in s.expected)


def null_firmware(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    return str(null)


def test_jvs_selfcheck_null(tmp_path):
    """A firmware that only halts fails, in a session and in the RTL case."""
    rig = pj.Rig(null_firmware(tmp_path), pj.CLOCKS[0], max_words=512)
    s, _ = play(rig, "timing")
    bad = problems(rig, s)
    assert any("DE goes high 0 times" in b for b in bad) and any("the host got nothing" in b for b in bad)
    case = _rtl(RTL_CLK_HZ, 256)
    rig = run_case(case, null_firmware(tmp_path))
    with pytest.raises(AssertionError):
        case["check"](rig)


# ================================================================ the RTL run

RTL_DATA = b"\x32\x01\xE0"                           # general purpose output, one byte, marked
RTL_REPLY = b"\x01\x01\xD0"                          # a marked byte in the answer


def _rtl(clk_hz, max_words):
    """Address 1, then one request with marked bytes; the host's reply is in
    the inbox before the run."""
    s = Script(20)
    s.address(1, rate=0.0, gap_us=(0.0,), quiet_us=105.0)
    s.ask(1, RTL_DATA, RTL_REPLY, rate=0.0, gap_us=(0.0,), quiet_us=105.0)
    # every step at the longest TASK.md allows: the address and its answer
    # (6 bytes at 200 us), the request (8 characters), its answer (7 bytes)
    total_us = (T_START + 6 * 87 + T_ANSWER + 6 * T_LEN + T_TURN + 105
                + 8 * 87 + T_ANSWER + 7 * T_LEN + T_TURN + 20)
    cycles = int(total_us * clk_hz / 1e6)       # the last byte for the host is due 2.4 ms before the end

    def check(rig):
        e = recording(rig)
        t_end = max(c for x in e.values() for c, _ in x) + int(20 * clk_hz / BAUD)
        kinds, answers, bad = read_bus(clk_hz, e, t_end, [RTL_REPLY])
        assert kinds == ["addr", "host"], "the judge's own bus went wrong: %s" % kinds
        assert not bad, "\n".join(bad[:10])
        assert answers == [b"\x01\x01", RTL_REPLY]
        bad = stream_problems(rig.out[0], [(RTL_DATA, 0)])
        assert not bad, "\n".join(bad)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(bytes([len(RTL_REPLY) + 1]) + RTL_REPLY),
                models=[Bus(clk_hz, s.steps, 0)], cycles=cycles, pins=dict(PINS), check=check,
                max_words=max_words, drain=True)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The RTL run and the bench run. The nightly RTL run uses RTL_CLK_HZ:
    159,000 cycles instead of 381,000 at 60 MHz; the wire timing is the same."""
    image, _, _ = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)
    used = max([i for i, w in enumerate(image) if w] or [0]) + 1
    return _rtl(clk_hz, 512 if used > 256 else 256)


def run_case(case, path=None):
    rig = pj.Rig(path or pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                 max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    return rig


def test_jvs_rtl_case():
    """rtl_case() on the golden model, as test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    case["check"](run_case(case))


def test_jvs_selfcheck_rtl():
    """The RTL case's check passes the judge's own slave, also when it takes
    every limit to the full."""
    for kw in DEVICES.values():
        case = _rtl(RTL_CLK_HZ, 256)
        rig = ModelRig(RTL_CLK_HZ, functools.partial(slave, **kw))
        rig.send(case["inbox"])
        for f in case["models"]:
            rig.add(f)
        rig.run(cycles=case["cycles"])
        case["check"](rig)
