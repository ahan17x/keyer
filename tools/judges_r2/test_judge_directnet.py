"""Hidden judge for R2-33, `directnet`: a Koyo DirectNET slave station (a PLC's
port) in HEX mode, 19200 baud, 8 data bits, odd parity, 1 stop bit.

Fact ids (KR33.n) are rows of facts.md; page numbers "6-12" are those of the
DirectNET manual DA-DNET-M, 1st Edition Rev. A.

The parts, each written on its own from the manual:
- Script: what a master does in one run (enquiries, headers, blocks, faults)
  and, beside it, the log a right exchange gives and the bytes the host needs.
- Master: plays a script on the pins, waiting for the slave's characters.
- uart_chars() and follow(): the decoder. They see the two recorded lines and
  the station address, nothing else, and give back the log of the exchange and
  every departure from the manual or from TASK.md's limits.
- Slave: a right device in Python with its freedom as parameters, for the
  self-checks only. It shares no code with follow().
"""

import bisect
import collections
import functools
import math
import operator
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/directnet.s"
RX = 11                         # ui3: the master's line, into the slave
TX = 21                         # uo5: the slave's line
BAUD = 19200                    # KR33.1
SLOW = 4_000_000                # the clock of the long runs and of the RTL run
RTL_CLK_HZ = SLOW

SOH, STX, ETX, EOT, ENQ, ACK, NAK, ETB = 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x15, 0x17   # KR33.6
N = 0x4E                        # KR33.7
READ, WRITE = 0x30, 0x38        # KR33.12
CHAR = 11                       # bit times: start, 8 data, parity, stop (KR33.2)

# Outbox tags (TASK.md, "Host interface")
O_HDR, O_WR, O_EOT, O_NEXT, O_AGAIN, O_TIMEOUT = 0x01, 0x02, 0x04, 0x11, 0x12, 0x18

# The limits of TASK.md
EDGE_TOL = 0.06                 # of a bit, from the character's start edge
ENQ_MIN = 32.0                  # bit times, start edge of the ENQ character to start edge of the answer
REPLY_MIN = 10.5                # bit times, start edge of the master's last character to the answer's
REPLY_MAX_MS = 3.0              # end of the last character to the start edge of what follows it
GAP_MAX = 11.0                  # bit times of idle between two characters of one message
TIMEOUT_MS = (600.0, 800.0)     # KR33.20
START_US = 100.0                # reset to TX high
SLACK = 3                       # cycles the judge adds to every limit (sampling of the recording)

Ch = collections.namedtuple("Ch", "t0 byte ok")     # start edge (cycles), value, parity and stop right


def lrc(data):
    return functools.reduce(operator.xor, data, 0)


def odd_parity(byte):
    return 1 ^ (bin(byte).count("1") & 1)


# ------------------------------------------------------------------ the wire

def char_bits(byte, flag=""):
    """The eleven bits of a character: "p" turns its parity bit over, "s"
    makes its stop bit 0."""
    return ([0] + [(byte >> i) & 1 for i in range(8)]
            + [odd_parity(byte) ^ (flag == "p"), 0 if flag == "s" else 1])


def uart_chars(edges, clk_hz):
    """(characters, problems, first): every character on a line's edge list,
    sampled in the middle of each bit from its start edge. `first` is the
    cycle the line first went high; nothing before it is a character. Each
    problem says where an edge is off the bit grid or a stop bit is short."""
    b = clk_hz / BAUD
    times = [c for c, _ in edges]

    def level(t):
        return edges[max(0, bisect.bisect_right(times, t) - 1)][1]

    first = next((c for c, v in edges if v == 1), None)
    chars, problems = [], []
    if first is None:
        return chars, problems, None
    i = bisect.bisect_right(times, first)
    while i < len(edges):
        t0, v = edges[i]
        if v != 0:
            i += 1
            continue
        bits = [level(t0 + (k + 0.5) * b) for k in range(CHAR)]
        byte = sum(bits[1 + k] << k for k in range(8))
        ok = bits[0] == 0 and bits[9] == odd_parity(byte) and bits[10] == 1
        chars.append(Ch(t0, byte, ok))
        i += 1
        # up to the middle of the stop bit every edge belongs to this character
        while i < len(edges) and edges[i][0] <= t0 + 10.5 * b:
            off = (edges[i][0] - t0) / b
            if abs(off - round(off)) * b > EDGE_TOL * b + SLACK:
                problems.append("an edge %.3f bit times into the character at cycle %d (%02x)"
                                % (off, t0, byte))
            i += 1
        # and no start edge before the stop bit has its length
        if i < len(edges) and edges[i][1] == 0 and edges[i][0] < t0 + (CHAR - EDGE_TOL) * b - SLACK:
            problems.append("the stop bit of the character at cycle %d is %.3f bit times long"
                            % (t0, (edges[i][0] - t0) / b - 10))
    return chars, problems, first


class Stop(Exception):
    """The exchange cannot be followed further."""


class Follow:
    """The decoder of one exchange recording. It reads the master's line as a
    slave at `addr` must read it, checks each thing the slave sent against
    what the manual wants at that point, and keeps the log:

    ("header", 14 bytes, answer)   bytes 2 to 15 as they stood on the line
    ("write", data, answer)        one block from the master
    ("read", data, answer)         one block from the slave, and the master's answer
    ("timeout", bytes or None)     the slave gave up: header bytes it had, None if no SOH
    ("eot",)                       the master's EOT

    A byte is None where its character had a parity or stop bit error."""

    def __init__(self, rx, tx, addr, clk_hz):
        self.rx, self.tx, self.addr = rx, tx, addr
        self.b, self.ms = clk_hz / BAUD, clk_hz / 1000.0
        self.i = self.j = 0
        self.log, self.content, self.timing = [], [], []
        self.measured = collections.Counter()
        self.last_rx_end = 0.0
        try:
            self.idle()
        except Stop as e:
            self.content.append(str(e))

    def end(self, ch):
        return ch.t0 + CHAR * self.b

    def rx_t(self):
        return self.rx[self.i].t0 if self.i < len(self.rx) else math.inf

    def tx_t(self):
        return self.tx[self.j].t0 if self.j < len(self.tx) else math.inf

    def at(self, t):
        return "%.3f ms" % (t / self.ms)

    # one character of the master, when it is the master's turn
    def take(self, what):
        if self.tx_t() < self.rx_t():
            raise Stop("the slave sent %02x at %s while the master was to send %s"
                       % (self.tx[self.j].byte, self.at(self.tx_t()), what))
        if self.i >= len(self.rx):
            raise Stop("the master's line ends where %s was due" % what)
        c = self.rx[self.i]
        self.i += 1
        self.last_rx_end = self.end(c)
        return c

    # n characters of the slave: the first in [lo, hi], the rest close behind
    def slave(self, n, lo, hi, what):
        got = []
        for k in range(n):
            if self.tx_t() >= self.rx_t() or self.j >= len(self.tx):
                raise Stop("%s after %s: %d of %d characters came (%s)"
                           % (what, self.at(lo), k, n, bytes(c.byte for c in got).hex()))
            c = self.tx[self.j]
            self.j += 1
            if not c.ok:
                raise Stop("%s: character %d of %d (%02x) at %s has a parity or stop bit error"
                           % (what, k + 1, n, c.byte, self.at(c.t0)))
            if k == 0:
                if c.t0 < lo - SLACK:
                    self.timing.append("%s starts at %s, %.3f bit times too soon"
                                       % (what, self.at(c.t0), (lo - c.t0) / self.b))
                if c.t0 > hi + SLACK:
                    self.timing.append("%s starts at %s, %.3f ms too late"
                                       % (what, self.at(c.t0), (c.t0 - hi) / self.ms))
                self.measured["answers"] += 1
            else:
                gap = (c.t0 - self.end(got[-1])) / self.b
                if gap > GAP_MAX + SLACK / self.b:
                    self.timing.append("%s: %.2f bit times of idle before character %d" % (what, gap, k + 1))
                self.measured["gaps"] += 1
            got.append(c)
        return got

    def after(self, c):
        """The window for the answer to the master's character c."""
        return c.t0 + REPLY_MIN * self.b, self.end(c) + REPLY_MAX_MS * self.ms

    def idle(self):
        win = []
        want = [N, 0x20 + self.addr, ENQ]
        while True:
            if self.tx_t() < self.rx_t():
                raise Stop("the slave sent %02x at %s with nothing to answer"
                           % (self.tx[self.j].byte, self.at(self.tx_t())))
            if self.i >= len(self.rx):
                return
            c = self.take("anything")
            win = (win + [c.byte if c.ok else None])[-3:]
            if win != want or self.rx_t() < c.t0 + ENQ_MIN * self.b:     # KR33.7, KR33.9
                continue
            got = self.slave(3, c.t0 + ENQ_MIN * self.b, self.end(c) + REPLY_MAX_MS * self.ms,
                             "the answer to the enquiry")
            if [g.byte for g in got] != [N, 0x20 + self.addr, ACK]:
                raise Stop("the answer to the enquiry is %s" % bytes(g.byte for g in got).hex())
            win = []
            self.header(self.end(got[-1]))

    def header(self, since):
        """From the slave's ACK (or its NAK of a header), ended at `since`."""
        while True:
            got = []
            while len(got) < 17:
                limit = max(since, self.last_rx_end) + TIMEOUT_MS[1] * self.ms
                if self.tx_t() < self.rx_t():
                    e = self.slave(1, since + TIMEOUT_MS[0] * self.ms, limit, "the EOT of the time-out")[0]
                    if e.byte != EOT:
                        raise Stop("the slave sent %02x at %s inside the header phase" % (e.byte, self.at(e.t0)))
                    self.log.append(("timeout", tuple(g.byte for g in got[1:15]) if got else None))
                    self.measured["timeouts"] += 1
                    return
                if self.rx_t() > limit + SLACK:
                    raise Stop("no EOT from the slave by %s, the end of the time-out" % self.at(limit))
                c = self.take("a header")
                if not got and c.ok and c.byte == EOT:
                    self.log.append(("eot",))
                    return
                if not got and not (c.ok and c.byte == SOH):
                    raise Stop("the master's header starts with %02x" % c.byte)
                got.append(c)
            body = [g.byte for g in got[1:15]]
            good = (all(g.ok for g in got) and got[15].byte == ETB and got[16].byte == lrc(body)
                    and body[0:2] == list(b"%02X" % self.addr) and body[2] in (READ, WRITE))
            a = self.slave(1, *self.after(got[-1]), "the answer to the header")[0]
            self.log.append(("header", tuple(g.byte if g.ok else None for g in got[1:15]), a.byte))
            if a.byte != (ACK if good else NAK):
                raise Stop("the answer to a %s header is %02x" % ("good" if good else "bad", a.byte))
            since = self.end(a)
            if good:
                break
        full, part = int(bytes(body[8:10]), 16), int(bytes(body[10:12]), 16)
        sizes = [256] * full + ([part] if part else [])
        (self.read if body[2] == READ else self.write)(sizes, since)

    def write(self, sizes, _):
        for k, size in enumerate(sizes):
            while True:
                c = self.take("a data block")
                if c.ok and c.byte == EOT:
                    self.log.append(("eot",))
                    return
                if not (c.ok and c.byte == STX):
                    raise Stop("the master's data block starts with %02x" % c.byte)
                got = [self.take("a data block") for _ in range(size + 2)]
                data = got[:size]
                good = (all(g.ok for g in got) and lrc(g.byte for g in data) == got[-1].byte
                        and got[-2].byte == (ETX if k == len(sizes) - 1 else ETB))
                a = self.slave(1, *self.after(got[-1]), "the answer to a data block")[0]
                self.log.append(("write", tuple(g.byte if g.ok else None for g in data), a.byte))
                if a.byte != (ACK if good else NAK):
                    raise Stop("the answer to a %s data block is %02x" % ("good" if good else "bad", a.byte))
                if good:
                    break
        self.master_eot()

    def read(self, sizes, since):
        lo, hi = since - EDGE_TOL * self.b, since + REPLY_MAX_MS * self.ms
        for k, size in enumerate(sizes):
            while True:
                got = [g.byte for g in self.slave(size + 3, lo, hi, "a data block of the slave")]
                want = [STX, ETX if k == len(sizes) - 1 else ETB, lrc(got[1:-2])]
                if [got[0], got[-2], got[-1]] != want:
                    raise Stop("the slave's block %d has STX, end, LRC %s, not %s"
                               % (k + 1, bytes([got[0], got[-2], got[-1]]).hex(), bytes(want).hex()))
                c = self.take("ACK or NAK")
                self.log.append(("read", tuple(got[1:-2]), c.byte))
                lo, hi = self.after(c)
                if c.byte == EOT:
                    self.log.append(("eot",))
                    return
                if c.byte == ACK:
                    break
        e = self.slave(1, lo, hi, "the slave's EOT")[0]
        if e.byte != EOT:
            raise Stop("the slave ended the read with %02x" % e.byte)
        self.master_eot()

    def master_eot(self):
        c = self.take("EOT")
        if c.byte != EOT:
            raise Stop("the master ended with %02x" % c.byte)
        self.log.append(("eot",))


Result = collections.namedtuple("Result", "log content timing measured tx rx")


def judge_wire(rx_edges, tx_edges, addr, clk_hz):
    """Decode a recording of the two lines."""
    rx, _, _ = uart_chars(rx_edges, clk_hz)
    tx, tx_timing, first = uart_chars(tx_edges, clk_hz)
    f = Follow(rx, tx, addr, clk_hz)
    timing = tx_timing + f.timing
    if first is None:
        f.content.append("TX never went high")
    elif first > START_US * clk_hz / 1e6 + SLACK:
        timing.append("TX went high %.1f us after reset" % (first * 1e6 / clk_hz))
    f.measured["characters"] = len(tx)
    return Result(f.log, f.content, timing, f.measured, tx, rx)


# ------------------------------------------------------------ the host's side

def outbox_of(log):
    """The outbox bytes TASK.md asks for, for a log; None where any value
    will do (the character had an error on the line)."""
    out, again = [], False
    for e in log:
        if e[0] == "header":
            out += [O_HDR, *e[1], e[2]]
        elif e[0] == "write":
            out += [O_WR, *e[1], e[2]]
        elif e[0] == "read":
            out.append(O_AGAIN if again else O_NEXT)
        elif e[0] == "timeout":
            out += ([] if e[1] is None else [O_HDR, *e[1]]) + [O_TIMEOUT]
        else:
            out.append(O_EOT)
        again = e[0] == "read" and e[2] == NAK
    return out


def outbox_diff(got, want):
    for k in range(max(len(got), len(want))):
        g, w = (got[k] if k < len(got) else "nothing"), (want[k] if k < len(want) else "nothing")
        if g != w and w is not None or g == "nothing":
            return "outbox byte %d is %s, not %s (%d bytes for %d)" % (
                k, g if g == "nothing" else "%02x" % g,
                w if w in ("nothing", None) else "%02x" % w, len(got), len(want))
    return None


# ------------------------------------------------------------------- scripts

class Script:
    """One run: `ops` for the Master, `log` of a right exchange, `supply` for
    the host (the data of each block the firmware will ask for)."""

    def __init__(self, addr, seed, rate=1.0, loose=False):
        self.addr, self.rate, self.loose = addr, rate, loose
        self.rng = random.Random(seed)
        self.ops, self.log, self.supply = [], [], []

    # pieces
    def rnd(self, n):
        return [self.rng.randrange(256) for _ in range(n)]

    def pause(self, ms=None):
        """KR33.21: the master gives the slave at least 1 ms."""
        self.ops.append(("wait", ms if ms is not None else self.rng.uniform(1.0, 2.0)))

    def send(self, data, flags=None, gaps=None):
        chars = []
        for k, v in enumerate(data):
            g = (gaps or {}).get(k, self.rng.choice((0, 0, 0.5, 1.3, 2)) if self.loose and k else 0)
            chars.append((v, (flags or {}).get(k, ""), g))
        self.ops.append(("send", chars))

    def expect(self, n, ms=8.0):
        self.ops.append(("expect", n, ms))

    def enquiry(self):
        self.pause()
        self.send([N, 0x20 + self.addr, ENQ])
        self.expect(3)

    def eot(self):
        self.pause()
        self.send([EOT])
        self.log.append(("eot",))

    def header(self, func, size, fault=None):
        full, part = divmod(size, 256)
        unit = self.addr
        if fault == "unit":
            unit = self.addr % 90 + 1
        elif fault == "func":
            func = 0x34
        dtype = self.rng.choice((0x31, 0x32, 0x33, 0x39))
        ref = self.rng.randrange(1, 0x10000)
        body = list(b"%02X" % unit) + [func, dtype] + list(b"%04X%02X%02X" % (ref, full, part))
        body += [0x30, self.rng.choice((0x30, 0x31))]
        msg = [SOH, *body, ETB, lrc(body)]
        seen, flags = list(body), {}
        k = self.rng.randrange(14)
        if fault == "lrc":
            msg[16] ^= 1 << self.rng.randrange(8)
        elif fault == "bit":
            seen[k] ^= 1 << self.rng.randrange(8)
            msg[1 + k] = seen[k]
        elif fault == "parity":
            flags[1 + k], seen[k] = "p", None
        elif fault == "etb":
            msg[15] = ETX
        else:
            assert fault in (None, "unit", "func")
        self.pause()
        self.send(msg, flags)
        self.expect(1)
        self.log.append(("header", tuple(seen), NAK if fault else ACK))

    def start(self, func, size, faults=()):
        self.enquiry()
        for f in faults:
            self.header(func, size, f)
        self.header(func, size)

    def block(self, data, last, fault=None):
        msg = [STX, *data, ETX if last else ETB, lrc(data)]
        seen, flags, gaps = list(data), {}, {}
        k = self.rng.randrange(len(data))
        if fault == "lrc":
            msg[-1] ^= 1 << self.rng.randrange(8)
        elif fault == "bit":
            seen[k] ^= 1 << self.rng.randrange(8)
            msg[1 + k] = seen[k]
        elif fault == "parity":
            flags[1 + k], seen[k] = "p", None
        elif fault == "frame":
            flags[1 + k], seen[k] = "s", None
            gaps[2 + k] = CHAR
        elif fault == "end":
            msg[-2] = ETB if last else ETX
        else:
            assert fault is None
        self.pause()
        self.send(msg, flags, gaps)
        self.expect(1)
        self.log.append(("write", tuple(seen), NAK if fault else ACK))

    # whole requests
    @staticmethod
    def blocks(data):
        return [data[i:i + 256] for i in range(0, len(data), 256)]

    def write(self, data, faults=(), header_faults=()):
        """faults: the bad tries before the good one, for block 0."""
        self.start(WRITE, len(data), header_faults)
        parts = self.blocks(data)
        for k, p in enumerate(parts):
            for f in (faults if k == 0 else ()):
                self.block(p, k == len(parts) - 1, f)
            self.block(p, k == len(parts) - 1)
        self.eot()

    def read(self, data, naks=(), header_faults=(), abort=False):
        """naks: how often each block is refused; abort: the last block is
        answered with EOT."""
        self.start(READ, len(data), header_faults)
        parts = self.blocks(data)
        for k, p in enumerate(parts):
            for t in range((naks[k] if k < len(naks) else 0) + 1):
                refuse = k < len(naks) and t < naks[k]
                self.expect(len(p) + 3)
                self.supply.append(list(p))
                a = NAK if refuse else EOT if abort and k == len(parts) - 1 else ACK
                self.log.append(("read", tuple(p), a))
                if a == EOT:
                    self.eot()
                    return
                self.pause()
                self.send([a])
        self.expect(1)
        self.eot()

    # the master's line without an answer
    def quiet(self):
        self.ops.append(("wait", 5.0))

    def refused(self, func, fault):
        """A header refused once, then the master gives up."""
        self.enquiry()
        self.header(func, 4, fault)
        self.eot()

    def unanswered(self, msg, flags=None, gaps=None):
        self.pause()
        self.send(msg, flags, gaps)
        self.quiet()

    def cut_off(self, header_bytes):
        """The enquiry, then no header, or one that stops."""
        self.enquiry()
        got = None
        if header_bytes:
            body = list(b"%02X" % self.addr) + self.rnd(12)
            got = tuple(body[:header_bytes - 1])
            self.pause()
            self.send([SOH, *got])
        self.expect(1, 830.0)
        self.log.append(("timeout", got))
        self.pause()
        self.send([EOT])                        # KR33.20; it ends nothing, so no log entry


# ---------------------------------------------------- playing a script on pins

class Actor:
    """A generator as a rig model. It yields a cycle to sleep to, or
    (pin, level, deadline) to wait for a level; it gets back whether the level
    came."""

    def __init__(self, gen):
        self.gen, self.want, self.deadline, self.done = gen, None, -1, False

    def __call__(self, rig):
        while not self.done:
            if self.want is None:
                if rig.cycle < self.deadline:
                    return
                hit = False
            else:
                hit = rig.level(self.want[0]) == self.want[1]
                if not hit and rig.cycle < self.deadline:
                    return
            try:
                y = self.gen(rig) if callable(self.gen) else self.gen.send(hit)
                if callable(self.gen):
                    self.gen = y
                    y = next(self.gen)
            except StopIteration:
                self.done = True
                return
            if isinstance(y, tuple):
                self.want, self.deadline = y[:2], y[2]
            else:
                self.want, self.deadline = None, y


class Master(Actor):
    """Plays a script's ops. `stuck` says where it gave up waiting."""

    def __init__(self, script):
        super().__init__(self.play)
        self.script, self.stuck = script, None

    def play(self, rig):
        b = rig.clk_hz / BAUD
        bm = b / self.script.rate
        ms = rig.clk_hz / 1000.0
        rig.set_ext(RX, 1)
        t = 2.0 * ms                                    # TASK.md: 2 ms after reset
        for n_op, op in enumerate(self.script.ops):
            if op[0] == "wait":
                t += op[1] * ms
            elif op[0] == "send":
                v = 1
                for byte, flag, gap in op[1]:
                    t += gap * bm
                    for k, bit in enumerate(char_bits(byte, flag)):
                        if bit != v:
                            yield math.ceil(t + k * bm)
                            rig.set_ext(RX, bit)
                            v = bit
                    t += CHAR * bm
                    if flag == "s":
                        yield math.ceil(t)
                        rig.set_ext(RX, 1)
                        v = 1
                yield math.ceil(t - 0.55 * bm)          # listen from the middle of the stop bit on
            else:
                for k in range(op[1]):
                    if not (yield (TX, 0, t + op[2] * ms)):
                        self.stuck = "the master waited %g ms for character %d of %d (step %d)" % (
                            op[2], k + 1, op[1], n_op)
                        return
                    t = rig.cycle + CHAR * b
                    yield math.ceil(t - 0.5 * b)
        yield math.ceil(t + 4.0 * ms)                   # what the slave sends of its own accord


class Host:
    """Gives thread 0 a block's bytes when the firmware asks for them. The
    place of each request in the outbox is known from the script."""

    def __init__(self, script):
        self.asks, at = [], 0
        for e in script.log:
            if e[0] == "read":
                self.asks.append(at)
            at += len(outbox_of([e]))
        self.supply = list(script.supply)
        assert len(self.asks) == len(self.supply)

    def __call__(self, rig):
        if self.asks and len(rig.out[0]) > self.asks[0]:
            if rig.out[0][self.asks.pop(0)] in (O_NEXT, O_AGAIN):
                rig.send(self.supply.pop(0))
            else:
                self.asks = []


# ------------------------------------------------- a right device, in Python

class Bench:
    """A stand-in for pj.Rig without a chip: it jumps from event to event."""

    def __init__(self, clk_hz):
        self.clk_hz, self.cycle = clk_hz, 0
        self.pins = {RX: 1, TX: 0}
        self.rec = {RX: [(0, 1)], TX: [(0, 0)]}
        self.inbox, self.out, self.models = collections.deque(), {0: [], 1: []}, []

    def level(self, pin):
        return self.pins[pin]

    def set_ext(self, pin, v):
        if self.pins[pin] != v:
            self.pins[pin] = v
            self.rec[pin].append((self.cycle, v))

    def send(self, data, tid=0):
        self.inbox.extend(data)

    def edges(self, pin):
        return list(self.rec[pin])

    def run(self, until):
        while not until(self):
            before = None
            while before != (self.pins[RX], self.pins[TX], len(self.out[0]), len(self.inbox)):
                before = (self.pins[RX], self.pins[TX], len(self.out[0]), len(self.inbox))
                for m in self.models:
                    m(self)
            wake = [m.deadline for m in self.models if isinstance(m, Actor) and not m.done]
            if not wake or min(wake) == math.inf:
                return
            self.cycle = max(self.cycle + 1, math.ceil(min(wake)))


class Slave(Actor):
    """A right station. Its freedom inside TASK.md's limits: `delay` 0 to 1
    places every answer between the soonest and the latest, `gap` 0 to 1 the
    idle time inside a message, `skew` -1 to 1 every edge inside a character,
    `tmo` 0 to 1 the time-out, `up` 0 to 1 the first rise of TX."""

    def __init__(self, delay=0.0, gap=0.0, skew=0.0, tmo=0.5, up=0.0):
        super().__init__(self.life)
        self.strict = True              # refuses characters with an error
        self.enq_min = ENQ_MIN
        self.delay, self.gap, self.skew, self.tmo, self.up = delay, gap, skew, tmo, up

    def rx(self, rig, deadline=math.inf):
        """One character: (byte or None, start edge), or None at the deadline."""
        yield (RX, 1, math.inf)
        if not (yield (RX, 0, deadline)):
            return None
        t0, v = rig.cycle, []
        for k in range(11):
            yield math.ceil(t0 + (k + 0.5) * self.b)
            v.append(rig.level(RX))
        good = sum(v[1:10]) % 2 == 1 and v[10] == 1
        return (int("".join(map(str, v[8:0:-1])), 2) if good or not self.strict else None), t0

    def tx(self, rig, msg, lo, hi):
        t = lo + (hi - lo) * self.delay
        for c in msg:
            if c is Ellipsis:                    # a data byte from the host
                while not rig.inbox:
                    yield rig.cycle + 1
                c = rig.inbox.popleft()
                self.sum ^= c
            elif c == "lrc":
                c = self.sum
            word = c << 1 | (bin(c).count("1") + 1) % 2 << 9 | 1 << 10
            t = max(t, rig.cycle)
            for k in range(11):
                off = 0 if k == 0 else self.skew * EDGE_TOL * self.b
                yield round(t + k * self.b + off)
                rig.set_ext(TX, word >> k & 1)
            end = t + 11 * self.b                # with skew -1 the stop bit is short too
            t = end + (self.gap * GAP_MAX + min(0, self.skew) * EDGE_TOL) * self.b
        self.free = end

    def window(self, t0):
        return t0 + REPLY_MIN * self.b, t0 + 11 * self.b + REPLY_MAX_MS * self.ms

    def life(self, rig):
        self.b, self.ms = rig.clk_hz / BAUD, rig.clk_hz / 1000.0
        yield round(self.up * START_US * self.ms / 1000)
        rig.set_ext(TX, 1)
        addr = rig.inbox.popleft()
        me = [0x4E, 0x20 + addr]
        last = [None, None, None]
        pending = None
        while True:
            c = pending or (yield from self.rx(rig))
            pending = None
            last = last[1:] + [c[0]]
            if last != me + [5]:
                continue
            lo, hi = c[1] + self.enq_min * self.b, c[1] + 11 * self.b + REPLY_MAX_MS * self.ms
            pending = yield from self.rx(rig, lo + (hi - lo) * self.delay)
            if pending:
                continue
            yield from self.tx(rig, me + [6], lo, hi)
            last = [None, None, None]
            yield from self.request(rig, addr)

    def request(self, rig, addr):
        out = rig.out[0].append
        while True:
            msg, at = [], self.free
            while len(msg) < 17:
                lo, hi = self.free + 600 * self.ms, at + 800 * self.ms
                c = yield from self.rx(rig, lo + (hi - lo) * self.tmo)
                if c is None:
                    yield from self.tx(rig, [4], lo, hi if self.tmo else lo)
                    out(0x18)
                    return
                at = c[1] + 11 * self.b
                if not msg and c[0] == 4:
                    out(4)
                    return
                if len(msg) < 15:
                    out(0 if c[0] is None else c[0])
                msg.append(c[0])
            good = None not in msg and msg[15] == 0x17
            if good:
                x = 0
                for v in msg[1:15]:
                    x ^= v
                good = x == msg[16] and bytes(msg[1:3]).decode("latin-1") == "%02X" % addr and msg[3] in (0x30, 0x38)
            out(6 if good else 0x15)
            yield from self.tx(rig, [6 if good else 0x15], *self.window(c[1]))
            if good:
                break
        blocks, rest = (int(chr(msg[k]) + chr(msg[k + 1]), 16) for k in (9, 11))
        left = blocks * 256 + rest
        reading = msg[3] == 0x30
        lo, hi = self.free + min(0, self.skew) * EDGE_TOL * self.b, self.free + REPLY_MAX_MS * self.ms
        tag = 0x11
        while left:
            size = min(left, 256)
            stop = 3 if left <= 256 else 0x17
            if reading:
                out(tag)
                self.sum = 0
                yield from self.tx(rig, [2] + [...] * size + [stop, "lrc"], lo, hi)
                c = yield from self.rx(rig)
                lo, hi = self.window(c[1])
                good, tag = c[0] == 6, 0x12
            else:
                c = yield from self.rx(rig)
            if c[0] == 4:
                out(4)
                return
            if not reading:
                out(2)
                got, x = [], 0
                for k in range(size + 2):
                    c = yield from self.rx(rig)
                    got.append(c[0])
                    if k < size:
                        out(c[0] or 0)
                        x ^= c[0] or 0
                good = None not in got and got[-2:] == [stop, x]
                out(6 if good else 0x15)
                yield from self.tx(rig, [6 if good else 0x15], *self.window(c[1]))
            if good:
                left, tag = left - size, 0x11
        if reading:
            yield from self.tx(rig, [4], lo, hi)
        yield from self.rx(rig)
        out(4)


def run_model(script, clk_hz=SLOW, **freedom):
    """The script against the right device: (bench, master)."""
    rig = Bench(clk_hz)
    rig.send([script.addr])
    master = Master(script)
    rig.models = [Slave(**freedom), master, Host(script)]
    rig.run(lambda r: master.done)
    return rig, master


# ------------------------------------------------------------ the firmware

def words_of(path=None):
    path = path or pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    return pj.assemble(path, pj.CLOCKS[0], max_words=512)[2]


def run_fw(script, clk_hz, path=None):
    """The script against the firmware: (rig, master)."""
    path = path or pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    rig = pj.Rig(path, clk_hz, max_words=512)
    rig.send([script.addr])
    master = rig.add(Master(script))
    rig.add(Host(script))
    while not master.done:
        assert rig.cycle < 3 * clk_hz, "the run did not end in 3 s"
        rig.run(cycles=1000)
    return rig, master


@functools.lru_cache(maxsize=None)
def measured_run(clk_hz):
    """One short run a clock, shared by the sigrok, timing and broken tests
    when they run in one process."""
    s = short_script(6, 0x0C)
    return (*run_fw(s, clk_hz), s)


def assert_exchange(rig, master, script, timing=True):
    """Everything TASK.md asks of a run, from the recording and the outbox."""
    r = judge_wire(rig.edges(RX), rig.edges(TX), script.addr, rig.clk_hz)
    where = [master.stuck] if master.stuck else []
    assert not r.content, "%s; decoded so far: %s" % ("; ".join(r.content + where), str(r.log)[-400:])
    assert not where, where[0]
    assert r.log == script.log, "decoded %s\nnot     %s" % (r.log, script.log)
    d = outbox_diff(rig.out[0], outbox_of(script.log))
    assert d is None, d
    assert not rig.out[1], "thread 1's outbox holds %s" % rig.out[1]
    if timing:
        assert not r.timing, r.timing[:5]
    return r


# ----------------------------------------------------------- the runs

def short_script(seed, addr, rate=1.0):
    """A write and a read of a few bytes."""
    s = Script(addr, seed, rate, loose=seed % 2 == 0)
    s.write(s.rnd(s.rng.randrange(1, 7)))
    s.read(s.rnd(s.rng.randrange(1, 7)))
    return s


CONTROL = [0x03, 0x02, 0x17, 0x04, 0x05, 0x06, 0x15, 0x10, 0x00, 0xFF, 0x4E, 0x22, 0x05, 0x01, 0x18, 0x11, 0x12]


def control_script():
    """Data that looks like control codes and like an enquiry of this station."""
    s = Script(0x02, 40)
    s.write(CONTROL)
    s.read(CONTROL[::-1] + CONTROL)
    s.write([0x00])
    s.read([0x03])
    return s


def write_long():
    s = Script(0x5A, 41, 0.99)
    s.write(s.rnd(256 + 0xAF))              # one complete block, then AF bytes
    return s


def write_exact():
    """Two complete blocks and no partial one: the second is the last."""
    s = Script(0x1F, 42, 1.01)
    s.write(s.rnd(512))
    return s


def read_long():
    s = Script(0x3C, 43, 1.01)
    s.read(s.rnd(256 + 0xFA))
    return s


def read_exact():
    s = Script(0x2E, 44, 0.99)              # offset address 4E: the enquiry is 4E 4E 05
    s.read(s.rnd(256))
    s.write(s.rnd(16))
    return s


def huge_write():
    """The largest header; the master stops after one block."""
    s = Script(0x4B, 45)
    s.start(WRITE, 255 * 256 + 255)
    s.block(s.rnd(256), last=False)
    s.eot()
    s.write(s.rnd(255))
    return s


LONG = [control_script, write_long, write_exact, read_long, read_exact, huge_write]


def header_errors():
    s = Script(0x0B, 60, 1.01)
    s.write(s.rnd(3), header_faults=["lrc", "parity"])
    s.read(s.rnd(3), header_faults=["bit", "etb"])
    s.refused(READ, "unit")
    s.refused(WRITE, "func")
    s.refused(WRITE, "parity")
    s.write(s.rnd(2))
    return s


def data_errors():
    s = Script(0x31, 61, 0.99)
    for faults in (["lrc", "bit"], ["parity"], ["end"], ["frame"]):
        s.write(s.rnd(s.rng.randrange(4, 9)), faults=faults)
    s.write(s.rnd(256 + 3), faults=["end"])
    return s


def read_refused():
    s = Script(0x22, 62)
    s.read(s.rnd(5), naks=[1])
    s.read(s.rnd(256 + 9), naks=[1, 2])
    s.read(s.rnd(7), abort=True)
    s.read(s.rnd(4))
    return s


def not_for_us():
    """Enquiries this station must not answer, each before one it must."""
    s = Script(0x02, 63)
    s.unanswered([N, 0x23, ENQ])                                    # station 3
    s.unanswered([N, 0x22, ENQ], flags={2: "p"})
    s.unanswered([N, 0x22, ENQ], flags={1: "p"})
    s.unanswered([N, 0x22, ACK])
    s.write(s.rnd(2))
    s.unanswered([N, 0x22, ENQ, 0x41])                              # KR33.9
    s.unanswered([N, 0x22, ENQ, 0x41], gaps={3: 8})
    s.pause()
    s.send([N, 0x22, ENQ])                                          # taken back by the next one's N
    s.ops[-1][1].extend([(N, "", 6), (0x22, "", 0), (ENQ, "", 0)])
    s.expect(3)
    s.header(WRITE, 2)
    s.block(s.rnd(2), last=True)
    s.eot()
    # a whole write to station 3 passes by, with our enquiry inside its data
    body = list(b"03") + [WRITE, 0x31] + list(b"0301" b"00" b"0F" b"00")
    data = s.rnd(6) + [N, 0x22, ENQ] + s.rnd(6)
    s.unanswered([N, 0x23, ENQ])
    s.unanswered([SOH, *body, ETB, lrc(body)])
    s.unanswered([STX, *data, ETX, lrc(data)])
    s.unanswered([EOT])
    s.pause()
    s.send([N])                                                     # N N 22 05
    s.ops[-1][1].extend([(N, "", 0), (0x22, "", 0), (ENQ, "", 0)])
    s.expect(3)
    s.header(READ, 3)
    d = s.rnd(3)
    s.expect(6)
    s.supply.append(d)
    s.log.append(("read", tuple(d), ACK))
    s.pause()
    s.send([ACK])
    s.expect(1)
    s.eot()
    return s


ERRORS = [header_errors, data_errors, read_refused, not_for_us]


def fast_errors():
    s = Script(0x10, 64)
    s.write(s.rnd(2), faults=["lrc"])
    return s


def timeout_script(header_bytes):
    s = Script(0x07, 70 + header_bytes)
    s.cut_off(header_bytes)
    s.write(s.rnd(2))
    return s


# ----------------------------------------------------------- broken copies

def moved(edges, a, b, by):
    """The edges in cycles [a, b) moved by `by` cycles; the line is idle
    around them."""
    return sorted([e for e in edges if not a <= e[0] < b]
                  + [(c + int(round(by)), v) for c, v in edges if a <= c < b])


def redrawn(edges, ch, byte, clk_hz):
    """The character ch replaced by a clean `byte` (None: by idle)."""
    b = clk_hz / BAUD
    a, z = ch.t0, ch.t0 + 10.5 * b
    new, v = [], 1
    for k, bit in enumerate(char_bits(byte) if byte is not None else []):
        if bit != v:
            new.append((int(round(a + k * b)), bit))
            v = bit
    return sorted([e for e in edges if not a <= e[0] < z] + new)


def broken_copies(rx_edges, tx_edges, clk_hz):
    """{name: TX edges} for a good recording of short_script(): a write, then
    a read. Every place comes from the recording's own characters, and every
    size from the limit, never from where the slave happened to answer."""
    b, ms = clk_hz / BAUD, clk_hz / 1000.0
    rx, _, _ = uart_chars(rx_edges, clk_hz)
    tx, _, first = uart_chars(tx_edges, clk_hz)
    enq = next(c for c in rx if c.byte == ENQ)
    a0, a1, a2, hdr_ack = tx[:4]
    stx = next(k for k, c in enumerate(tx) if c.byte == STX)
    datum, last = tx[stx + 1], tx[-1]
    assert [c.byte for c in (a0, a2, hdr_ack, last)] == [N, ACK, ACK, EOT]
    end = a2.t0 + 10.5 * b

    def cell(e, ch, k):
        return pj.invert(e, int(round(ch.t0 + k * b)), int(round(ch.t0 + (k + 1) * b)))

    def edge_at(ch, k, to):
        """The edge nearest bit boundary k of ch, put at `to` bit times."""
        near = min((e for e in tx_edges), key=lambda e: abs(e[0] - ch.t0 - k * b))
        return sorted([e for e in tx_edges if e != near] + [(int(round(ch.t0 + to * b)), near[1])])

    out = {
        "data bit": cell(tx_edges, datum, 4),
        "data and parity bit": cell(cell(tx_edges, datum, 4), datum, 9),
        "ACK for NAK": redrawn(tx_edges, hdr_ack, NAK, clk_hz),
        "no EOT": redrawn(tx_edges, last, None, clk_hz),
        "answer too soon": moved(tx_edges, a0.t0, end, enq.t0 + (ENQ_MIN - 1) * b - a0.t0),
        "answer too late": moved(tx_edges, a0.t0, end, enq.t0 + 11 * b + (REPLY_MAX_MS + 0.2) * ms - a0.t0),
        "ACK too soon": moved(tx_edges, hdr_ack.t0, hdr_ack.t0 + 10.5 * b,
                              max(c.t0 for c in rx if c.t0 < hdr_ack.t0) + (REPLY_MIN - 1) * b - hdr_ack.t0),
        "gap": moved(tx_edges, a2.t0, end, a1.t0 + (11 + GAP_MAX + 1) * b - a2.t0),
        "edge late": edge_at(a0, 2, 2 + EDGE_TOL + 0.03),       # 4E: 0 0 1 1 1 0 0 1 0 1 1 on the line
        "edge early": edge_at(a0, 2, 2 - EDGE_TOL - 0.03),
        "stray character": sorted(tx_edges + [(int(last.t0 + 14 * b), 0), (int(last.t0 + 15 * b), 1)]),
        "TX high too late": [(0, 0), (int((START_US + 20) * ms / 1000), 1)] + [e for e in tx_edges if e[0] > first],
    }
    return out


def timeout_copies(rx_edges, tx_edges, clk_hz):
    """The EOT of a time-out put outside its limits."""
    b, ms = clk_hz / BAUD, clk_hz / 1000.0
    rx, _, _ = uart_chars(rx_edges, clk_hz)
    tx, _, _ = uart_chars(tx_edges, clk_hz)
    ack, e = tx[2], tx[3]
    assert (ack.byte, e.byte) == (ACK, EOT)
    acked = ack.t0 + 11 * b
    quiet = max([acked] + [c.t0 + 11 * b for c in rx if c.t0 < e.t0])
    z = e.t0 + 10.5 * b
    return {
        "EOT too soon": moved(tx_edges, e.t0, z, acked + (TIMEOUT_MS[0] - 1) * ms - e.t0),
        "EOT too late": moved(tx_edges, e.t0, z, quiet + (TIMEOUT_MS[1] + 1) * ms - e.t0),
        "no EOT": redrawn(tx_edges, e, None, clk_hz),
        "NAK for EOT": redrawn(tx_edges, e, NAK, clk_hz),
    }


def assert_caught(copies, rx_edges, script, clk_hz):
    for name, e in copies.items():
        r = judge_wire(rx_edges, e, script.addr, clk_hz)
        assert r.content or r.timing or r.log != script.log, "the broken copy '%s' passes" % name


# ------------------------------------------------------------------ sigrok

def sigrok_bytes(path, clk_hz, edges, t_end):
    """What sigrok's uart decoder reads on a line: (bytes, warnings). The
    recording is given from the line's first high level on."""
    first = next(c for c, v in edges if v == 1)
    e = [(0, 1)] + [(c, v) for c, v in edges if c > first]
    vcd = pj.write_vcd(path, clk_hz, {"line": e}, t_end)
    anns = pj.decode(vcd, ["uart:rx=line:baudrate=%d:parity=odd" % BAUD])
    bad = [a for a in anns if "arning" in a.row or "rror" in a.text]
    return bytes(int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2), bad


# ------------------------------------------------------------- firmware tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_directnet_fits(clk_hz):
    assert words_of() <= 512
    pj.assemble(pj.fw_path(FW), SLOW, max_words=512)
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    # a report line starts with its status, waived or not
    bad = [ln for ln in report.splitlines() if ln.split()[:1] and ln.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]
    assert not bad, bad[:5]


def test_directnet_clk_hz_default():
    """Without -D the file is the 60 MHz program."""
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    with open(path) as f:
        words, _, _ = pj.keyerasm.assemble(f.read(), symbols={})
    assert pj.keyerasm.to_list(words) == pj.assemble(path, pj.CLOCKS[0], max_words=512)[0]


@pytest.mark.parametrize("clk_hz,seed,addr,rate", [
    (60_000_000, 1, 0x01, 1.0), (60_000_000, 2, 0x5A, 1.01),
    (50_000_000, 3, 0x2E, 0.99), (50_000_000, 4, 0x15, 1.01)])
def test_directnet_decodes(clk_hz, seed, addr, rate):
    s = short_script(seed, addr, rate)
    assert_exchange(*run_fw(s, clk_hz), s, timing=False)


@pytest.mark.parametrize("make", LONG, ids=lambda f: f.__name__)
def test_directnet_decodes_long(make):
    s = make()
    assert_exchange(*run_fw(s, SLOW), s)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", (*pj.CLOCKS, SLOW))
def test_directnet_sigrok(clk_hz, tmp_path):
    """sigrok's uart decoder reads the same characters on both lines."""
    rig, master, s = measured_run(clk_hz)
    r = assert_exchange(rig, master, s)
    for pin, chars in ((TX, r.tx), (RX, r.rx)):
        got, bad = sigrok_bytes(tmp_path / "s.vcd", clk_hz, rig.edges(pin), rig.cycle)
        assert not bad, bad[:5]
        assert got == bytes(c.byte for c in chars)


@pytest.mark.parametrize("clk_hz", (*pj.CLOCKS, SLOW))
def test_directnet_timing(clk_hz):
    rig, master, s = measured_run(clk_hz)
    r = assert_exchange(rig, master, s)
    assert r.measured["answers"] >= 7 and r.measured["gaps"] >= 7
    assert r.measured["characters"] == len(r.tx) >= 14


@pytest.mark.parametrize("make", ERRORS, ids=lambda f: f.__name__)
def test_directnet_errors(make):
    s = make()
    assert_exchange(*run_fw(s, SLOW), s)


def test_directnet_errors_60mhz():
    s = fast_errors()
    assert_exchange(*run_fw(s, pj.CLOCKS[0]), s)


@pytest.mark.parametrize("header_bytes", (0, 6), ids=("no_header", "cut_header"))
def test_directnet_timeout(header_bytes):
    s = timeout_script(header_bytes)
    rig, master = run_fw(s, SLOW)
    r = assert_exchange(rig, master, s)
    assert r.measured["timeouts"] == 1
    assert_caught(timeout_copies(rig.edges(RX), rig.edges(TX), SLOW), rig.edges(RX), s, SLOW)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_directnet_broken(clk_hz):
    rig, master, s = measured_run(clk_hz)
    assert_exchange(rig, master, s)
    assert_caught(broken_copies(rig.edges(RX), rig.edges(TX), clk_hz), rig.edges(RX), s, clk_hz)


# --------------------------------------------------------------- self-checks

def wave(msg, clk_hz):
    """A line that is idle, sends msg back to back, and is idle again."""
    b = clk_hz / BAUD
    e, v = [(0, 1)], 1
    for i, byte in enumerate(msg):
        for k, bit in enumerate(char_bits(byte)):
            if bit != v:
                e.append((int(round((5 + 11 * i + k) * b)), bit))
                v = bit
    return e, int((10 + 11 * len(msg)) * b)


# The manual's worked examples: (what, page, bytes, bytes the LRC covers, LRC).
VECTORS = [
    ("enquiry of station 2", "6-10", "4e2205", None, None),
    ("acknowledge of station 2", "6-11", "4e2206", None, None),
    ("header, station 4, read, 4101, 1 block and 90 (hex) bytes", "6-12, 6-16",
     "01" "3034" "30" "31" "3431" "3031" "3031" "3930" "3031" "17" "08", slice(1, 15), 0x08),
    ("data 21 32 03 51", "6-17", "02" "21320351" "03" "41", slice(1, 5), 0x41),
    ("the same data in ASCII mode", "6-17", "02" "3231333230333531" "03" "3035", slice(1, 9), 0x05),
]


def test_directnet_selfcheck_vectors():
    for what, page, text, part, value in VECTORS:
        msg = bytes.fromhex(text)
        if part is not None:
            assert lrc(msg[part]) == value, "%s (page %s)" % (what, page)
        for clk in (*pj.CLOCKS, SLOW):
            chars, problems, _ = uart_chars(wave(msg, clk)[0], clk)
            assert not problems and all(c.ok for c in chars)
            assert bytes(c.byte for c in chars) == msg, what
    # The script's header and blocks are the manual's, byte for byte.
    s = Script(0x04, 0)
    s.header(READ, 256 + 0x90)
    sent = [v for v, _, _ in s.ops[-2][1]]
    assert sent[:4] == list(bytes.fromhex("01303430")) and sent[9:13] == list(bytes.fromhex("30313930"))
    assert len(sent) == 17 and sent[15] == ETB and sent[16] == lrc(sent[1:15])
    s.block([0x21, 0x32, 0x03, 0x51], last=True)
    assert bytes(v for v, _, _ in s.ops[-2][1]) == bytes.fromhex("02213203510341")
    # And the whole header example decodes as an exchange of station 4 when a
    # slave answers it: 1 complete block and 144 bytes more.
    assert int(bytes.fromhex("3031"), 16) * 256 + int(bytes.fromhex("3930"), 16) == 400


# A right device at both ends and in the middle of every limit.
DEVICES = [
    dict(),
    dict(delay=0.5, gap=0.5, skew=0.0, tmo=0.5, up=0.5),
    dict(delay=1.0, gap=1.0, skew=1.0, tmo=1.0, up=1.0),
    dict(delay=0.0, gap=0.0, skew=-1.0, tmo=0.0, up=0.0),
    dict(delay=0.0, gap=1.0, skew=1.0, tmo=0.0, up=1.0),
    dict(delay=1.0, gap=0.0, skew=-1.0, tmo=1.0, up=0.0),
]


@pytest.mark.parametrize("dev", DEVICES, ids=lambda d: "-".join(str(v) for v in d.values()) or "plain")
def test_directnet_selfcheck_model(dev):
    """Right devices pass every run; every broken copy of them is caught."""
    for clk in (*pj.CLOCKS, SLOW):
        for s in (short_script(1, 0x01), short_script(2, 0x5A, 1.01), short_script(3, 0x2E, 0.99),
                  short_script(6, 0x0C), fast_errors()):
            rig, master = run_model(s, clk, **dev)
            assert_exchange(rig, master, s)
            if s.addr == 0x0C or s.addr == 0x01:
                assert_caught(broken_copies(rig.edges(RX), rig.edges(TX), clk), rig.edges(RX), s, clk)
    for make in LONG + ERRORS:
        s = make()
        assert_exchange(*run_model(s, SLOW, **dev), s)
    for k in (0, 6):
        s = timeout_script(k)
        rig, master = run_model(s, SLOW, **dev)
        assert_exchange(rig, master, s)
        assert_caught(timeout_copies(rig.edges(RX), rig.edges(TX), SLOW), rig.edges(RX), s, SLOW)


# Devices that are wrong in one way each, and a run that must show it.
class Wrong(Slave):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.strict = name != "deaf to parity"
        self.enq_min = REPLY_MIN + 1 if name == "no wait after ENQ" else ENQ_MIN

    def tx(self, rig, msg, lo, hi):
        if self.name == "always ACK" and msg == [NAK]:
            msg = [ACK]
        if self.name == "no EOT" and msg == [EOT]:
            self.free = rig.cycle
            return
        if self.name == "ETB always" and msg[-1] == "lrc":
            msg = msg[:-2] + [ETB, "lrc"]
        if self.name == "early":
            lo = hi = lo - 3 * self.b
        if self.name == "slow":
            lo = hi = hi + 0.1 * self.ms
        yield from super().tx(rig, msg, lo, hi)

    def rx(self, rig, deadline=math.inf):
        if self.name == "never times out" and deadline - rig.cycle > 100 * self.ms:
            deadline = math.inf
        return (yield from super().rx(rig, deadline))


def one():
    return short_script(1, 0x01)


WRONG = [("always ACK", header_errors), ("always ACK", data_errors), ("no EOT", one), ("ETB always", read_long), ("early", one), ("slow", one), ("never times out", lambda: timeout_script(0)),
         ("never times out", lambda: timeout_script(6)), ("deaf to parity", not_for_us),
         ("deaf to parity", header_errors), ("deaf to parity", data_errors), ("no wait after ENQ", one),
         ("no wait after ENQ", not_for_us)]


@pytest.mark.parametrize("name,make", WRONG, ids=["%s-%d" % (n.replace(" ", "_"), i) for i, (n, _) in enumerate(WRONG)])
def test_directnet_selfcheck_wrong(name, make):
    s = make()
    rig = Bench(SLOW)
    rig.send([s.addr])
    master = Master(s)
    rig.models = [Wrong(name), master, Host(s)]
    rig.run(lambda r: master.done)
    with pytest.raises(AssertionError):
        assert_exchange(rig, master, s)


@pj.need_sigrok()
def test_directnet_selfcheck_sigrok(tmp_path):
    """sigrok's uart decoder agrees with this judge's on the model's lines,
    also at the ends of the edge limit, and not on a broken copy."""
    s = short_script(6, 0x0C)
    for skew in (-1.0, 0.0, 1.0):
        rig, master = run_model(s, SLOW, skew=skew)
        r = assert_exchange(rig, master, s)
        for pin, chars in ((TX, r.tx), (RX, r.rx)):
            got, bad = sigrok_bytes(tmp_path / "m.vcd", SLOW, rig.edges(pin), rig.cycle)
            assert not bad and got == bytes(c.byte for c in chars)
        broken = broken_copies(rig.edges(RX), rig.edges(TX), SLOW)["data bit"]
        got, bad = sigrok_bytes(tmp_path / "b.vcd", SLOW, broken, rig.cycle)
        assert bad and got != bytes(c.byte for c in r.tx)


@pytest.mark.parametrize("text", ["        halt\n", "        set 21\n        halt\n"], ids=["halt", "idle_high"])
def test_directnet_selfcheck_null(text, tmp_path):
    null = tmp_path / "null.s"
    null.write_text(text)
    s = short_script(1, 0x01)
    rig, master = run_fw(s, SLOW, str(null))
    with pytest.raises(AssertionError):
        assert_exchange(rig, master, s)


# --------------------------------------------------------------- the RTL run

def rtl_case(clk_hz=RTL_CLK_HZ):
    """One read of two bytes. The host cannot answer a request here, so the
    data is in the inbox behind the station address from the start."""
    data = [0x4E, 0x83]
    s = Script(0x2B, 80)
    s.read(data)
    s.ops = [("wait", 1.0) if o[0] == "wait" else o for o in s.ops]
    b, ms = clk_hz / BAUD, clk_hz / 1000.0
    chars = sum(len(o[1]) if o[0] == "send" else o[1] for o in s.ops if o[0] != "wait")
    waits = sum(1 for o in s.ops if o[0] == "wait")
    # The slowest firmware TASK.md allows: four answers at their latest, six
    # gaps at their longest; then 3000 cycles and more for the last outbox byte.
    cycles = int((chars * CHAR + 6 * GAP_MAX) * b + (2.0 + waits + 4 * REPLY_MAX_MS) * ms) + 4000
    master = Master(s)

    def check(rig):
        assert_exchange(rig, master, s)

    path = pj.fw_path(FW)
    need = words_of(path) if os.path.exists(path) else 512
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=[s.addr, *data], models=[master], cycles=cycles,
                pins={"rx": RX, "tx": TX}, check=check, max_words=512 if need > 256 else 256, drain=True)


def test_directnet_rtl_case():
    case = rtl_case()
    assert os.path.exists(pj.fw_path(FW)), "no firmware: %s does not exist" % pj.fw_path(FW)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
