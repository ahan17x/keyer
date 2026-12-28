"""Hidden judge for R2-11, `tmc_uart`: the slave end of Trinamic's single-wire
UART (TMC2209 datasheet Rev. 1.03, chapter 4). Keyer is the TMC2209, this
file is the master and the other nodes on the wire. Facts: facts.md (KR11.n).

No sigrok decoder reads the datagrams, so listen() below decodes the recorded
line from its edges alone: baud rate from each sync nibble (KR11.5), 8N1
characters, datagram lengths, CRC (KR11.12), the glitch, 63-bit and 12-bit
rules (KR11.7, 8, 9). It is never told what was sent. sigrok's uart decoder
reads the characters a second time where the line keeps one rate.

A Plan is the master's side of a run: its edges, and what a TMC2209 must
answer. A Capture is what came back: the line, when the slave drove it, and
the bytes for the host. check() holds every rule of TASK.md; the firmware's
runs and the judge's own model of a slave go through the same check().
"""

import collections
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/tmc_uart.s"
LINE, MS1, MS2 = 4, 11, 12              # uio4 = PDN_UART, ui3 = address bit 0, ui4 = bit 1
MAX_WORDS = 512
F_IC = 12_000_000                       # KR11.10: the IC's own clock; 16 cycles of it are the glitch limit
W_REGS = (0x00, 0x01, 0x03, 0x04, 0x07, 0x10, 0x11, 0x13, 0x14, 0x22, 0x40, 0x42, 0x6C, 0x70)
R_REGS = (0x00, 0x01, 0x05, 0x06, 0x07, 0x12, 0x41, 0x6A, 0x6B, 0x6C, 0x6F, 0x70, 0x71, 0x72)
IFCNT, SLAVECONF = 0x02, 0x03
MASTER = 0xFF

# TASK.md's tolerances, in bit times of the master
START_TOL, START_REL = 1.0, 0.03         # reply start against SENDDELAY D: 1 + 3 % of D
EDGE_TOL = 0.25                         # an edge inside a reply character
CHAR_MIN, CHAR_MAX = 9.7, 12.0          # start bit to start bit inside a reply
OFF_MIN, OFF_MAX = 3.0, 5.0             # driver off after the reply's last stop bit
REPLY_SLOT = 110                        # the master is silent D + this after a request
RECOVER = 14                            # the master's idle after an error (the source: 12)
TAIL = 6000                             # cycles after the last slot
LEAD_US = 150                           # idle line before the first datagram


def crc8(data):
    """KR11.12, the datasheet's C routine, line by line."""
    crc = 0
    for byte in data:
        for _ in range(8):
            if (crc >> 7) ^ (byte & 1):
                crc = ((crc << 1) ^ 0x07) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
            byte >>= 1
    return crc


def with_crc(*b):
    return bytes(b) + bytes([crc8(b)])


def delay_bits(slaveconf):
    """KR11.11: 0,1 -> 8; 2,3 -> 3*8; ... 14,15 -> 15*8 bit times."""
    return 8 * (((slaveconf >> 8) & 0xF) | 1)


def start_tol(delay):
    return START_TOL + START_REL * delay


def be(v):
    return list(int(v).to_bytes(4, "big"))


# ---------------------------------------------------------------- the line decoder

Gram = collections.namedtuple("Gram", "t0 bit data starts end dev fit")
# bit: measured on the sync nibble as the IC does; fit: the mean over every edge of the datagram
Event = collections.namedtuple("Event", "kind t")
Heard = collections.namedtuple("Heard", "grams events chars")


def listen(edges, clk_hz, t_end):
    """Decode a line [(cycle, level), ...]. Returns Heard(grams, events,
    chars): the correct datagrams, the errors (crc, sync, framing, timeout,
    glitch) and bursts skipped while waiting for 12 idle bit times, and every
    character read as (start cycle, value)."""
    falls = [c for (c, v), p in zip(edges[1:], edges) if v == 0 and p[1] == 1]
    rises = [c for (c, v), p in zip(edges[1:], edges) if v == 1 and p[1] == 0]
    if edges[0][1] == 0:
        return Heard([], [Event("low at the start", 0)], [])

    import bisect
    times = [c for c, _ in edges]

    def level(t):
        return edges[bisect.bisect_right(times, t) - 1][1]

    def next_of(lst, t):
        i = bisect.bisect_left(lst, t)
        return lst[i] if i < len(lst) else None

    grams, events, chars = [], [], []
    good_bit = None                              # bit time of the last correct datagram
    t = 0
    while True:
        f0 = next_of(falls, t)
        if f0 is None:
            return Heard(grams, events, chars)
        r0 = next_of(rises, f0)
        if r0 is None:
            events.append(Event("stuck low", f0))
            return Heard(grams, events, chars)
        err, resume, bit = None, None, good_bit
        if r0 - f0 < 16 * clk_hz / F_IC:         # KR11.8
            err, resume = "glitch", r0
            if bit is None:
                raise AssertionError("a glitch at cycle %d before any datagram" % f0)
        else:
            f1 = next_of(falls, r0)
            f2 = next_of(falls, f1 + 1) if f1 is not None else None
            if f2 is None:
                events.append(Event("no sync", f0))
                return Heard(grams, events, chars)
            bit = (f2 - f0) / 4.0                # KR11.5: start bit to the fall from bit 2 to bit 3
            r1 = next_of(rises, f1)
            if any(abs(e - f0 - k * bit) > EDGE_TOL * bit for e, k in ((r0, 1), (f1, 2), (r1, 3))):
                err, resume = "sync", f0 + 10 * bit
            else:
                span = 63 * (good_bit or bit)    # KR11.7
                data, starts, dev, s = [], [], 0.0, f0
                cycles_sum, bits_sum = 0, 0
                need = 4
                while True:
                    starts.append(s)
                    frame = [level(s + (k + 0.5) * bit) for k in range(10)]
                    for c in times[bisect.bisect_right(times, s):bisect.bisect_left(times, s + 9.6 * bit)]:
                        x = (c - s) / bit
                        dev = max(dev, abs(x - round(x)))
                        cycles_sum += c - s
                        bits_sum += round(x)
                    end = s + 10 * bit
                    value = sum(b << i for i, b in enumerate(frame[1:9]))
                    chars.append((s, value))
                    if frame[0] != 0 or frame[9] != 1:
                        err, resume = "framing", end
                        break
                    data.append(value)
                    if len(data) == 3 and (data[1] == MASTER or data[2] & 0x80):
                        need = 8
                    if len(data) == need:
                        if crc8(data[:-1]) == data[-1]:
                            grams.append(Gram(f0, bit, bytes(data), starts, end, dev,
                                              cycles_sum / bits_sum))
                            good_bit = bit
                            t = s + 9.5 * bit
                        else:
                            err, resume = "crc", end
                        break
                    n = next_of(falls, s + 9.5 * bit)
                    if n is None or n - s > span:
                        err, resume = "timeout", s + span
                        break
                    s = n
        if err is None:
            continue
        events.append(Event(err, f0))
        # KR11.9: wait until the line has been idle for 12 bit times
        t, skipped = resume, False
        while True:
            f = next_of(falls, t)
            if f is None or f - t >= 12 * bit:
                break
            if not skipped:
                events.append(Event("skipped", f))
                skipped = True
            t = next_of(rises, f)
            if t is None:
                return Heard(grams, events, chars)


# ---------------------------------------------------------------- the master

class Plan:
    """The master's schedule at one clock for a slave of address `addr`, and
    what a TMC2209 does with it. Gaps are in bit times. Every edge is put on
    the nearest clock cycle."""

    def __init__(self, clk_hz, addr, seed, baud):
        self.clk, self.addr, self.rng = clk_hz, addr, random.Random(seed)
        self.edges = [(0, 1)]
        self.bit = clk_hz / baud
        self.last_good = None                    # the rate of the last correct datagram
        self.t = clk_hz * LEAD_US / 1e6          # when the next datagram may start
        self.grams = []                          # every correct datagram on the wire, replies included
        self.errors = collections.Counter()
        self.inbox, self.out = [], []
        self.replies = []                        # (end of request, bit, D, bytes)
        self.baits = []                          # requests that must stay unanswered: (end, bit, addr, reg)
        self.count, self.delay = 0, 8
        self.sent_chars = 0

    # wire
    def rate(self, baud):
        """The next datagram's rate, never below a fifth of the last one's
        (KR11.6: not below 15 %)."""
        new = self.clk / baud
        assert self.last_good is None or new <= 5.0001 * self.last_good, "rate falls too far for the source"
        self.bit = new

    def _edge(self, t, v):
        if self.edges[-1][1] != v:
            c = int(round(t))
            assert c > self.edges[-1][0]
            self.edges.append((c, v))

    def _chars(self, data, gaps):
        """Send characters; gaps[i] = start-to-start distance after character
        i. Returns (start, end of the last stop bit)."""
        s = t0 = self.t
        for i, b in enumerate(data):
            bits = [0] + [(b >> k) & 1 for k in range(8)] + [1]
            for k, v in enumerate(bits):
                self._edge(s + k * self.bit, v)
            self.sent_chars += 1
            end = s + 10 * self.bit
            if i < len(data) - 1:
                s += gaps[i] * self.bit
        self.t = end
        return t0, end

    def _gaps(self, n, how):
        """Start-to-start distances. "tight": 10 each. "loose": 10 to 60, not
        after a change of rate (the 63 bit times may be counted in the old
        rate's bits, KR11.7)."""
        if how == "loose" and (self.last_good is None or abs(self.bit / self.last_good - 1) < 1e-9):
            return [self.rng.choice((10, 10.5, self.rng.uniform(10, 60), 60)) for _ in range(n)]
        return [10] * n

    def idle(self, bits):
        self.t += bits * self.bit

    def _nib(self):
        return self.rng.choice((0, 0, 0xF, self.rng.randrange(16))) << 4 | 0x5    # KR11.3

    def _reg(self, regs):
        return self.rng.choice(regs)

    # correct datagrams
    def write(self, reg=None, value=None, how="tight", after=None):
        """A write to this slave: taken, counted, passed to the host."""
        reg = self._reg(W_REGS) if reg is None else reg
        value = self.rng.getrandbits(32) if value is None else value
        d = with_crc(self._nib(), self.addr, 0x80 | reg, *be(value))
        self._chars(d, self._gaps(8, how))
        self.last_good = self.bit
        self.grams.append(d)
        self.out += [0x80 | reg] + be(value)
        self.count = (self.count + 1) & 0xFF
        if reg == SLAVECONF:
            self.delay = delay_bits(value)
        self.idle(self.rng.uniform(4, 20) if after is None else after)

    def read(self, reg=None, value=None, how="tight"):
        """A read of this slave: answered from the host's bytes, or from the
        datagram counter for IFCNT."""
        reg = self._reg(R_REGS) if reg is None else reg
        d = with_crc(self._nib(), self.addr, reg)
        _, end = self._chars(d, self._gaps(4, how))
        self.last_good = self.bit
        if reg == IFCNT:
            value = self.count
        else:
            value = self.rng.getrandbits(32) if value is None else value
            self.inbox += be(value)
        r = with_crc(0x05, MASTER, reg, *be(value))
        self.grams += [d, r]
        self.replies.append((end, self.bit, self.delay, r))
        self.out.append(reg)
        self.idle(self.delay + REPLY_SLOT + self.rng.uniform(0, 10))

    # traffic for other nodes
    def _other(self):
        return self.rng.choice([a for a in range(4) if a != self.addr])

    def other_write(self, bait=False):
        dest = self._other()
        if bait:                                 # its data bytes are a whole request to this slave
            data = list(with_crc(0x05, self.addr, IFCNT))
        else:
            data = be(self.rng.getrandbits(32))
        d = with_crc(self._nib(), dest, 0x80 | self._reg(W_REGS), *data)
        s, _ = self._chars(d, self._gaps(8, "tight"))
        if bait:
            self.baits.append((s + 70 * self.bit, self.bit, IFCNT))
        self.last_good = self.bit
        self.grams.append(d)
        self.idle(self.rng.uniform(RECOVER, 30))

    def other_read(self):
        """Another node is read and answers after 3 * 8 bit times (KR11.13)."""
        reg = self._reg(R_REGS)
        d = with_crc(self._nib(), self._other(), reg)
        _, end = self._chars(d, self._gaps(4, "tight"))
        self.baits.append((end, self.bit, reg))
        self.idle(24)
        r = with_crc(0x05, MASTER, reg, *be(self.rng.getrandbits(32)))
        self._chars(r, self._gaps(8, "tight"))
        self.last_good = self.bit
        self.grams += [d, r]
        self.idle(self.rng.uniform(RECOVER, 30))

    # errors: all at the rate of the last correct datagram
    def _err(self, kind):
        assert self.last_good is not None and abs(self.bit / self.last_good - 1) < 1e-9
        self.errors[kind] += 1

    def _any(self, is_write):
        if is_write:
            return with_crc(self._nib(), self.addr, 0x80 | self._reg(W_REGS), *be(self.rng.getrandbits(32)))
        return with_crc(self._nib(), self.addr, self._reg(R_REGS + (IFCNT,)))

    def bad_crc(self, is_write, where=None, after=None):
        """1 to 3 wrong bits, outside the sync nibble and the RW bit. `where`
        names one byte to hit with one bit: "nibble" (reserved bits), "crc"."""
        self._err("crc")
        d = bytearray(self._any(is_write))
        n = len(d)
        if where == "nibble":
            bits = [self.rng.randrange(4, 8)]
        elif where == "crc":
            bits = [8 * (n - 1) + self.rng.randrange(8)]
        else:
            free = [k for k in range(4, 8 * n) if k != 23]
            bits = self.rng.sample(free, self.rng.randrange(1, 4))
        for k in bits:
            d[k // 8] ^= 1 << (k % 8)
        assert crc8(d[:-1]) != d[-1]
        _, end = self._chars(d, self._gaps(n, "tight"))
        if not is_write:
            self.baits.append((end, self.bit, d[2] & 0x7F))
        self.idle(self.rng.uniform(RECOVER, 30) if after is None else after)

    def _early(self, is_write):
        """A correct datagram that starts 2 to 6 bit times after an error, so
        inside the 12 bit times the line must be idle for: lost."""
        self._err("skipped")
        d = self._any(is_write)
        _, end = self._chars(d, self._gaps(len(d), "tight"))
        if not is_write:
            self.baits.append((end, self.bit, d[2]))
        self.idle(self.rng.uniform(RECOVER, 30))

    def early_after_crc(self, is_write):
        self.bad_crc(self.rng.random() < 0.5, after=self.rng.uniform(2, 6))
        self._early(is_write)

    def glitch(self, us=None, after=None):
        """A low pulse of 0.2 to 1.0 us on the idle line."""
        self._err("glitch")
        us = self.rng.uniform(0.2, 1.0) if us is None else us
        self._edge(self.t, 0)
        self.t += us * self.clk / 1e6
        self._edge(self.t, 1)
        self.idle(self.rng.uniform(RECOVER, 30) if after is None else after)

    def early_after_glitch(self, is_write):
        self.glitch(after=self.rng.uniform(2, 6))
        self._early(is_write)

    def cut(self, is_write, n=None):
        """The first n characters of a datagram, then nothing: the next one
        starts at least 80 bit times after the last start bit."""
        self._err("timeout")
        d = self._any(is_write)
        n = self.rng.randrange(1, len(d)) if n is None else n
        self._chars(d[:n], self._gaps(n, "tight"))
        self.idle(self.rng.uniform(70, 100))

    def split(self):
        """A write whose character n + 1 starts 68 to 73 bit times after
        character n (KR11.7: longer than 63 resets). The first character
        after the pause has 5 in its low nibble. The next datagram starts at
        least 90 bit times after the end."""
        self._err("timeout")
        self._err("skipped")
        n = self.rng.randrange(3, 7)
        d = bytearray(self._any(True))
        d[n] = (d[n] & 0xF0) | 0x5
        if n == 3:
            d[4] |= 0x80                         # so that what follows is not a request to this slave
        d[7] = crc8(d[:7])
        gaps = [10] * 7
        gaps[n - 1] = self.rng.uniform(68, 73)
        self._chars(d, gaps)
        self.idle(self.rng.uniform(90, 110))

    # the run
    @property
    def cycles(self):
        return int(self.t) + TAIL

    def model(self):
        """The master and the address straps as a Rig model. The master
        drives the line through a resistor (KR11.15), so the slave's driver
        wins on the pad."""
        edges, pos = self.edges, [0]
        first = [True]

        def step(rig):
            if first[0]:
                first[0] = False
                rig.set_ext(LINE, 1)
                rig.set_ext(MS1, self.addr & 1)
                rig.set_ext(MS2, self.addr >> 1)
            c = rig.cycle
            while pos[0] < len(edges) and edges[pos[0]][0] <= c:
                rig.set_ext(LINE, edges[pos[0]][1])
                pos[0] += 1
        return step


Capture = collections.namedtuple("Capture", "edges drives out t_end")


# ---------------------------------------------------------------- the checks

def hexes(grams):
    return [g.hex() for g in grams]


def check_content(cap, plan):
    """The line holds the master's correct datagrams, the right reply to each
    read of this slave and nothing else; the host got its bytes."""
    h = listen(cap.edges, plan.clk, cap.t_end)
    got, want = hexes(g.data for g in h.grams), hexes(plan.grams)
    if got != want:
        i = next((k for k, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
        raise AssertionError("datagram %d on the line: expected %s, read %s (%d expected, %d read, errors %s)"
                             % (i, want[i] if i < len(want) else "none", got[i] if i < len(got) else "none",
                                len(want), len(got), h.events[:6]))
    seen = collections.Counter(e.kind for e in h.events)
    assert seen == plan.errors, "errors on the line: the master made %s, read %s" % (dict(plan.errors), dict(seen))
    assert list(cap.out) == plan.out, "outbox: expected %s, got %s" % (bytes(plan.out).hex(" "),
                                                                       bytes(cap.out).hex(" "))
    return h


def check_replies(cap, plan):
    """Reply start against SENDDELAY, bit times against the request's rate,
    character spacing. Read from the line alone: the delay is followed
    through the SLAVECONF writes, the bit time is the request's."""
    h = listen(cap.edges, plan.clk, cap.t_end)
    delay, spans = 8, []
    for g, nxt in zip(h.grams, h.grams[1:] + [None]):
        if g.data[1] != plan.addr:
            continue
        if g.data[2] & 0x80:
            if g.data[2] == 0x80 | SLAVECONF:
                delay = delay_bits(int.from_bytes(g.data[3:7], "big"))
            continue
        assert nxt is not None and nxt.data[1] == MASTER, "no reply to the request at cycle %d" % g.t0
        bit = g.fit
        g_end = g.starts[-1] + 10 * bit
        wait = (nxt.t0 - g_end) / bit
        assert abs(wait - delay) <= start_tol(delay), \
            "reply starts %.2f bit times after the request at cycle %d, SENDDELAY is %d" % (wait, g.t0, delay)
        for a, b in zip(nxt.starts, nxt.starts[1:]):
            assert CHAR_MIN <= (b - a) / bit <= CHAR_MAX, \
                "reply characters %.2f bit times apart at cycle %d" % ((b - a) / bit, a)
        for s in nxt.starts:
            for c, _ in cap.edges:
                x = (c - s) / bit
                if 0 < x < 9.5:
                    assert abs(x - round(x)) <= EDGE_TOL, \
                        "edge %.2f bit times into the reply character at cycle %d" % (x, s)
        spans.append((g_end, nxt.t0, nxt.starts[-1] + 10 * bit, bit))
    assert len(spans) == len(plan.replies)
    return spans


def check_driver(cap, plan, spans):
    """The slave drives the line once for each reply, from after the request
    until four bit times after the last stop bit, and never else."""
    assert len(cap.drives) == len(spans), "the slave drove the line %d times for %d replies: %s" % (
        len(cap.drives), len(spans), cap.drives[:6])
    for (on, off), (req_end, start, end, bit) in zip(cap.drives, spans):
        assert on >= req_end - 1, "driver on at cycle %d, inside the request that ends at %d" % (on, req_end)
        assert on <= start, "driver on at cycle %d, after the reply's start at %d" % (on, start)
        assert off is not None, "driver on at cycle %d and never off" % on
        x = (off - end) / bit
        assert OFF_MIN <= x <= OFF_MAX, "driver off %.2f bit times after the last stop bit (cycle %d)" % (x, off)


def check(cap, plan):
    check_content(cap, plan)
    check_driver(cap, plan, check_replies(cap, plan))


# ---------------------------------------------------------------- running a firmware

def run_fw(plan, path=None, device=None):
    rig = pj.Rig(path or pj.fw_path(FW), plan.clk, max_words=MAX_WORDS)
    drives = []

    def watch(r):
        d = r.driven(LINE)
        if d != bool(drives and drives[-1][1] is None):
            if d:
                drives.append([r.cycle, None])
            else:
                drives[-1][1] = r.cycle

    rig.add(plan.model())
    if device:
        rig.add(device)
    rig.add(watch)
    rig.send(plan.inbox)
    rig.run(cycles=plan.cycles)
    return rig, Capture(rig.edges(LINE), [tuple(d) for d in drives], rig.out[0], rig.cycle)


# ---------------------------------------------------------------- plans

def plan_mixed(clk, baud, addr, seed, n=14):
    """Reads, writes, SENDDELAY changes and other nodes' traffic."""
    p = Plan(clk, addr, seed, baud)
    p.write(value=0)
    p.read(value=0xFFFFFFFF)
    p.write(reg=0x10, value=int.from_bytes(with_crc(0x05, addr, 0x06), "big"))   # a request as data
    p.read(IFCNT)
    p.other_write(bait=True)
    p.other_read()
    for _ in range(n):
        x = p.rng.random()
        how = p.rng.choice(("tight", "loose"))
        if x < 0.33:
            p.write(how=how)
        elif x < 0.60:
            p.read(how=how)
        elif x < 0.72:
            p.read(IFCNT, how=how)
        elif x < 0.84:
            p.write(SLAVECONF, how=how)
        elif x < 0.92:
            p.other_write(bait=p.rng.random() < 0.5)
        else:
            p.other_read()
    p.write(value=0xFFFFFFFF, how="loose")
    p.read(value=0, how="loose")
    p.read(IFCNT)
    return p


def plan_rate(clk, baud, seed):
    p = Plan(clk, seed % 4, seed, baud)
    p.write()
    p.read()
    p.write()
    p.read(IFCNT)
    return p


def plan_rates(clk, addr, seed):
    """A new rate for every datagram: down by at most five, up at will."""
    p = Plan(clk, addr, seed, 500_000)
    p.write()
    p.read()
    baud = 500_000.0
    for b in (100_000, 20_000, 9_600, 500_000, 137_500, 28_800):
        baud = float(b)
        p.rate(baud)
        p.read(p.rng.choice((IFCNT, None)))
    for _ in range(10):
        baud = 10 ** p.rng.uniform(4.6, 5.69897)
        baud = max(baud, 0.21 * p.clk / p.last_good)
        p.rate(baud)
        p.write(how="loose") if p.rng.random() < 0.5 else p.read(p.rng.choice((IFCNT, None, None)))
    p.read(IFCNT)
    return p


def plan_delays(clk, baud, addr, seed):
    """All sixteen SENDDELAY values, the other bits of SLAVECONF random."""
    p = Plan(clk, addr, seed, baud)
    p.read(IFCNT)                                # 8 bit times after reset
    values = list(range(16))
    p.rng.shuffle(values)
    for v in values:
        p.write(SLAVECONF, (p.rng.getrandbits(32) & 0xFFFFF0FF) | v << 8)
        p.read(p.rng.choice((IFCNT, None)))
    return p


ERRORS = ("crc", "early", "glitch", "timeout")


def plan_errors(clk, baud, addr, seed, kind):
    p = Plan(clk, addr, seed, baud)
    p.write()
    p.read(IFCNT)

    def ok():
        """The slave is back: it takes the next datagram, and it counted
        nothing meanwhile."""
        if p.rng.random() < 0.5:
            p.read(IFCNT)
        else:
            p.write()
            p.read()

    if kind == "crc":
        for w, where in ((True, "crc"), (False, "crc"), (True, "nibble"), (False, "nibble"),
                         (True, None), (False, None), (True, None), (False, None)):
            p.bad_crc(w, where)
            ok()
    elif kind == "early":
        for w in (True, False):
            p.early_after_crc(w)
            ok()
            p.early_after_glitch(w)
            ok()
    elif kind == "glitch":
        for us in (0.2, 1.0, None, None, None):
            p.glitch(us)
            ok()
        p.glitch(after=RECOVER)
        p.glitch(after=RECOVER)
        ok()
    else:
        for w, n in ((True, 1), (True, 7), (True, None), (False, 1), (False, 3), (False, 2)):
            p.cut(w, n)
            ok()
        for _ in range(4):
            p.split()
            ok()
    p.read(IFCNT)
    return p


def plan_counter(clk, seed):
    """More than 256 writes at the highest rate, the shortest spacing the
    sheet allows: the counter passes 255."""
    p = Plan(clk, 1, seed, 500_000)
    for i in range(262):
        p.write(after=4)
        if i in (0, 126, 127, 254, 255, 256):
            p.read(IFCNT)
    p.read(IFCNT)
    return p


# ---------------------------------------------------------------- tests of the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tmc_uart_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    for line in report.splitlines():             # a waived one counts too
        assert line.split()[:1] not in (["LATE"], ["UNBOUNDED"], ["LIMIT"]), report
    if clk_hz == 60_000_000:                     # without -D the file is the 60 MHz program
        with open(pj.fw_path(FW)) as f:
            assert pj.keyerasm.to_list(pj.keyerasm.assemble(f.read())[0]) == \
                pj.assemble(pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)[0]


@pytest.mark.parametrize("baud,addr", ((500_000, 0), (500_000, 1), (500_000, 2), (500_000, 3), (115_200, 0),
                                       (115_200, 3)))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tmc_uart_decodes(clk_hz, baud, addr):
    plan = plan_mixed(clk_hz, baud, addr, 100 + addr + baud % 97)
    _, cap = run_fw(plan)
    check(cap, plan)


RATES = (9_000, 9_600, 19_200, 38_400, 57_600, 115_200, 250_000, 500_000)


@pytest.mark.parametrize("baud", RATES)
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tmc_uart_decodes_rate(clk_hz, baud):
    """Every rate from the first datagram after reset."""
    plan = plan_rate(clk_hz, baud, 200 + RATES.index(baud))
    _, cap = run_fw(plan)
    check(cap, plan)


@pytest.mark.parametrize("seed", (1, 2))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tmc_uart_decodes_rate_changes(clk_hz, seed):
    plan = plan_rates(clk_hz, seed, 300 + seed)
    _, cap = run_fw(plan)
    check(cap, plan)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tmc_uart_decodes_counter(clk_hz):
    plan = plan_counter(clk_hz, 400)
    _, cap = run_fw(plan)
    check(cap, plan)


@pytest.mark.parametrize("clk_hz,baud", ((60_000_000, 500_000), (50_000_000, 500_000), (50_000_000, 115_200)))
def test_tmc_uart_timing(clk_hz, baud):
    plan = plan_delays(clk_hz, baud, 2, 500)
    _, cap = run_fw(plan)
    check(cap, plan)


@pytest.mark.parametrize("kind", ERRORS)
@pytest.mark.parametrize("clk_hz,baud", ((60_000_000, 500_000), (50_000_000, 500_000), (60_000_000, 115_200)))
def test_tmc_uart_errors(clk_hz, baud, kind):
    plan = plan_errors(clk_hz, baud, ERRORS.index(kind), 600 + ERRORS.index(kind), kind)
    _, cap = run_fw(plan)
    check(cap, plan)


def sigrok_bytes(path, clk_hz, edges, t_end, baud):
    """(bytes, problems) of the whole line, by sigrok's uart decoder."""
    vcd = pj.write_vcd(path, clk_hz, {"line": edges}, t_end)
    anns = pj.decode(vcd, ["uart:rx=line:baudrate=%d" % baud])
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text]
    return [int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2], problems


def check_sigrok(cap, plan, baud, path):
    want = [b for g in plan.grams for b in g]
    assert [b for _, b in listen(cap.edges, plan.clk, cap.t_end).chars] == want
    got, problems = sigrok_bytes(path, plan.clk, cap.edges, cap.t_end, baud)
    assert not problems, problems[:5]
    assert got == want, "sigrok's uart decoder read %s" % bytes(got).hex(" ")


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tmc_uart_decodes_sigrok(clk_hz, tmp_path):
    plan = plan_mixed(clk_hz, 115_200, 3, 700, n=8)
    _, cap = run_fw(plan)
    check(cap, plan)
    check_sigrok(cap, plan, 115_200, tmp_path / "l.vcd")


def broken_copies(cap, plan):
    """Copies of a good capture with one bit of a reply inverted: a data bit,
    a CRC bit, a stop bit, the start bit of a middle character."""
    end, bit, _, r = plan.replies[0]
    h = listen(cap.edges, plan.clk, cap.t_end)
    g = next(g for g in h.grams if g.data[1] == MASTER and g.t0 > end)
    out = []
    for ch, k in ((3, 4), (7, 1), (2, 9), (5, 0)):
        c0 = int(round(g.starts[ch] + k * bit))
        out.append(cap._replace(edges=pj.invert(cap.edges, c0, int(round(c0 + bit)))))
    return out


def test_tmc_uart_broken():
    plan = plan_rate(pj.CLOCKS[0], 115_200, 800)
    _, cap = run_fw(plan)
    check(cap, plan)
    for c in broken_copies(cap, plan):
        with pytest.raises(AssertionError):
            check_content(c, plan)


# ---------------------------------------------------------------- self-checks, no firmware

def model_slave(plan, start=0.0, rate=1.0, gap=10.0, off=4.0, fault=None):
    """A slave written from TASK.md, as a waveform laid over the master's.
    start: added to SENDDELAY, in units of its tolerance; rate: its bit time over the
    master's; gap: start to start in its own bits; off: driver off after the
    last stop bit, in the master's bits. `fault` names one wrong behaviour."""
    edges = [e for e in plan.edges]
    drives, extra = [], []
    out = list(plan.out)
    jobs = [(e, b, d, r) for e, b, d, r in plan.replies]
    if fault == "answers what it must not":
        assert plan.baits
        e, b, reg = plan.baits[0]
        jobs.append((e, b, 8, with_crc(0x05, MASTER, reg, 0, 0, 0, 0)))
    for i, (end, bit, delay, r) in enumerate(sorted(jobs)):
        r = bytearray(r)
        if fault == "crc" and i == 0:
            r[7] ^= 0x10
        if fault == "msb first":
            r = bytearray(int("{:08b}".format(b)[::-1], 2) for b in r)
        if fault == "low byte first":
            r[3:7] = r[3:7][::-1]
            r[7] = crc8(r[:7])
        if fault == "address":
            r[1] = plan.addr
            r[7] = crc8(r[:7])
        if fault == "delay ignored":
            delay = 8
        if fault == "counter" and r[2] == IFCNT:
            r[6] = (r[6] + 1) & 0xFF
            r[7] = crc8(r[:7])
        if fault == "no reply" and i == 1:
            continue
        t0 = end + (delay + start * start_tol(delay)) * bit
        b = bit * rate
        s = t0
        for ch, v in enumerate(r):
            level = 1
            for k, x in enumerate([0] + [(v >> j) & 1 for j in range(8)] + [1]):
                if x != level:
                    extra.append((int(round(s + k * b)), x))
                    level = x
            last = s
            s += gap * b
        stop = last + 10 * bit
        on = int(t0 - 2 * bit) if fault != "drives in the request" else int(end - 3 * bit)
        drives.append((on, None if fault == "never off" else int(round(stop + off * bit))))
    if fault == "passes a rejected write":
        out += [0x80, 0, 0, 0, 0]
    if fault == "drives at reset":
        drives.insert(0, (10, 50))
    line = sorted(edges + extra)
    clean = [line[0]]
    for c, v in line[1:]:
        if v != clean[-1][1]:
            clean.append((c, v))
    return Capture(clean, drives, out, plan.cycles)


class LiveSlave:
    """A slave in Python on the pads, cycle by cycle, written from TASK.md: it
    sees only the line (two cycles late), the straps and the inbox, and puts
    its driver on the pad of a halted core. It stands for a plain correct
    firmware: its bit time is cut to whole cycles, it sees edges every second
    cycle, samples in mid-bit and counts its delays from there."""

    def __init__(self, ignore_recovery=False, ignore_glitch=False, ignore_pause=False):
        self.no_rec, self.no_glitch, self.no_pause = ignore_recovery, ignore_glitch, ignore_pause
        self.seen = [1, 1]
        self.gen = None

    def __call__(self, rig):
        if self.gen is None:
            self.rig = rig
            self.gen = self.life()
            next(self.gen)
        self.seen = [self.seen[1], rig.level(LINE)]
        self.v = self.seen[0]
        next(self.gen)

    def until(self, t):
        while self.rig.cycle < t:
            yield

    def edge(self, v, t_max=None):
        """Wait for level v, looked at every second cycle; False at t_max."""
        while True:
            if self.rig.cycle % 2 == 0:
                if self.v == v:
                    return True
                if t_max is not None and self.rig.cycle >= t_max:
                    return False
            yield

    def idle12(self, bit):
        if self.no_rec:
            return
        t = self.rig.cycle
        while self.rig.cycle < t + 12 * bit:
            if self.v == 0:
                t = self.rig.cycle
            yield

    def bits(self, t0, bit, first):
        v = 0
        for k in range(first, 10):
            yield from self.until(t0 + (2 * k + 1) * bit // 2)
            v |= self.v << k
        return v

    def life(self):
        rig, count, delay, last = self.rig, 0, 8, None
        yield
        while True:
            yield from self.edge(1)
            yield from self.edge(0)
            t0 = rig.cycle
            if not self.no_glitch:
                if (yield from self.edge(1, t0 + 16 * rig.clk_hz // F_IC)):
                    yield from self.idle12(last)
                    continue
            for _ in range(2):
                yield from self.edge(1)
                yield from self.edge(0)
            bit = (rig.cycle - t0) // 4
            v = yield from self.bits(t0, bit, 4)
            data, need, ok = [(v >> 1) & 0xF0 | 5], 4, bool(v >> 9)
            while ok and len(data) < need:
                yield from self.edge(1)
                if not (yield from self.edge(0, None if self.no_pause else t0 + 63 * (last or bit))):
                    ok = False
                    break
                t0 = rig.cycle
                v = yield from self.bits(t0, bit, 0)
                ok = bool(v >> 9)
                data.append((v >> 1) & 0xFF)
                if len(data) == 3 and (data[1] == MASTER or data[2] & 0x80):
                    need = 8
            if not ok or crc8(data[:-1]) != data[-1]:
                yield from self.idle12(last or bit)
                continue
            last = bit
            if data[1] != rig.level(MS1) + 2 * rig.level(MS2):
                yield from self.idle12(bit)
                continue
            rig.out[0].append(data[2])
            if data[2] & 0x80:
                rig.out[0].extend(data[3:7])
                count = (count + 1) & 0xFF
                if data[2] == 0x80 | SLAVECONF:
                    delay = delay_bits(int.from_bytes(bytes(data[3:7]), "big"))
                continue
            inbox = rig.m.threads[0].inbox
            value = [0, 0, 0, count] if data[2] == IFCNT else [inbox.popleft() for _ in range(4)]
            t = rig.cycle + delay * bit
            yield from self.until(t - bit)
            rig.m.uio_out |= 1 << LINE
            rig.m.uio_oe |= 1 << LINE
            for b in with_crc(0x05, MASTER, data[2], *value):
                for x in [0] + [(b >> k) & 1 for k in range(8)] + [1]:
                    yield from self.until(t)
                    rig.m.uio_out = rig.m.uio_out & ~(1 << LINE) | x << LINE
                    t += bit
            yield from self.until(t + 4 * bit)
            rig.m.uio_oe &= ~(1 << LINE)


def all_plans(clk):
    yield "mixed", plan_mixed(clk, 500_000, 1, 11)
    yield "slow", plan_rate(clk, 9_000, 12)
    yield "rates", plan_rates(clk, 1, 301)
    yield "rates", plan_rates(clk, 2, 302)
    yield "delays", plan_delays(clk, 115_200, 2, 500)
    yield "counter", plan_counter(clk, 400)
    for k in ERRORS:
        yield k, plan_errors(clk, 500_000, 3, 14, k)
        yield k, plan_errors(clk, 115_200, 0, 15, k)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tmc_uart_selfcheck_model(clk_hz):
    """A slave that keeps the sheet passes every plan, also at the sheet's
    limits; one just past a limit, or with one wrong behaviour, fails."""
    for name, plan in all_plans(clk_hz):
        check(model_slave(plan), plan)
        for kw in (dict(start=-0.98), dict(start=0.98), dict(rate=0.975), dict(rate=1.025),
                   dict(gap=11.6, rate=1.02), dict(off=3.1), dict(off=4.9),
                   dict(start=0.95, gap=11.7, rate=1.02, off=4.9)):
            check(model_slave(plan, **kw), plan)
    for name, plan in all_plans(clk_hz):
        for kw in (dict(start=-1.1), dict(start=1.1), dict(rate=0.965), dict(rate=1.035), dict(gap=12.2),
                   dict(off=2.8), dict(off=5.2)):
            with pytest.raises(AssertionError):
                check(model_slave(plan, **kw), plan)
        for fault in ("crc", "msb first", "address", "counter", "no reply", "drives in the request",
                      "never off", "passes a rejected write", "drives at reset"):
            with pytest.raises(AssertionError):
                check(model_slave(plan, fault=fault), plan)
    for plan in (plan_mixed(clk_hz, 500_000, 1, 11), plan_errors(clk_hz, 115_200, 0, 15, "crc"),
                 plan_errors(clk_hz, 500_000, 0, 15, "early")):
        with pytest.raises(AssertionError):
            check(model_slave(plan, fault="answers what it must not"), plan)
    plan = plan_delays(clk_hz, 115_200, 2, 500)
    for fault in ("delay ignored", "low byte first"):
        with pytest.raises(AssertionError):
            check(model_slave(plan, fault=fault), plan)
    plan = plan_rate(clk_hz, 115_200, 800)
    cap = model_slave(plan)
    for c in broken_copies(cap, plan):
        with pytest.raises(AssertionError):
            check_content(c, plan)


def test_tmc_uart_selfcheck_all_runs():
    """Every plan the firmware tests use holds for the model slave, and the
    master's side of it is what the source allows."""
    plans = []
    for clk in pj.CLOCKS:
        plans += [plan_mixed(clk, b, a, 100 + a + b % 97) for b in (500_000, 115_200) for a in range(4)]
        plans += [plan_rate(clk, b, 200 + i) for i, b in enumerate(RATES)]
        plans += [plan_rates(clk, s, 300 + s) for s in (1, 2)]
        plans += [plan_delays(clk, b, 2, 500) for b in (500_000, 115_200)]
        plans += [plan_errors(clk, b, i, 600 + i, k) for b in (500_000, 115_200)
                  for i, k in enumerate(ERRORS)]
        plans += [plan_mixed(clk, 115_200, 3, 700, n=8), plan_counter(clk, 400), plan_rate(clk, 115_200, 800)]
    for p in plans:
        check(model_slave(p), p)
        assert p.replies and p.out and p.cycles < 6_000_000
        # without the slave, the line must not already hold the replies
        with pytest.raises(AssertionError):
            check_content(Capture(p.edges, [], p.out, p.cycles), p)


@pj.need_sigrok()
def test_tmc_uart_selfcheck_sigrok(tmp_path):
    for clk in pj.CLOCKS:
        plan = plan_mixed(clk, 115_200, 3, 700, n=8)
        cap = model_slave(plan)
        check_sigrok(cap, plan, 115_200, tmp_path / "m.vcd")
        with pytest.raises(AssertionError):
            check_sigrok(broken_copies(cap, plan)[0], plan, 115_200, tmp_path / "b.vcd")


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tmc_uart_selfcheck_live(clk_hz, tmp_path):
    """The whole path of the firmware tests with a slave that reacts on the
    pads: a plain correct one passes; one without the 12-bit recovery, the
    glitch limit or the 63-bit limit fails the test made for it."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")

    def go(plan, **kw):
        _, cap = run_fw(plan, str(null), LiveSlave(**kw))
        check(cap, plan)
        return cap

    go(plan_mixed(clk_hz, 500_000, 1, 11))
    go(plan_delays(clk_hz, 500_000, 2, 500))
    go(plan_rates(clk_hz, 1, 301))
    for i, k in enumerate(ERRORS):
        go(plan_errors(clk_hz, 500_000, i, 600 + i, k))
    for k, kw in (("early", dict(ignore_recovery=True)), ("glitch", dict(ignore_glitch=True)),
                  ("timeout", dict(ignore_pause=True))):
        i = ERRORS.index(k)
        with pytest.raises(AssertionError):
            go(plan_errors(clk_hz, 500_000, i, 600 + i, k), **kw)


# Trinamic's published reflected table of the same CRC (KR11.16), its first 16 entries
TABLE16 = (0x00, 0x91, 0xE3, 0x72, 0x07, 0x96, 0xE4, 0x75, 0x0E, 0x9F, 0xED, 0x7C, 0x09, 0x98, 0xEA, 0x7B)


def test_tmc_uart_selfcheck_vectors():
    """The source prints no example datagram. What it does fix: the CRC
    (checked against Trinamic's own table, and the CRC-8 check value 0xF4 of
    x^8+x^2+x+1 with the bytes bit-reversed), and the length of a write at
    250 kBaud, 320 us (KR11.14)."""
    def rev(b):
        return int("{:08b}".format(b)[::-1], 2)
    for i, t in enumerate(TABLE16):
        assert crc8([i]) == rev(t)
    assert crc8([rev(b) for b in b"123456789"]) == 0xF4
    # TASK.md's four printed datagrams
    for text in ("05 00 02 8F", "A5 01 12 C1", "05 02 83 00 00 02 00 3B", "05 FF 06 21 00 01 40 F9"):
        d = bytes.fromhex(text)
        assert crc8(d[:-1]) == d[-1]
    clk = 60_000_000
    p = Plan(clk, 2, 1, 250_000)
    t0, end = p._chars(bytes.fromhex("05 02 83 00 00 02 00 3B"), [10] * 8)
    assert abs((end - t0) * 1e6 / clk - 320) < 1e-6
    g, = listen(p.edges, clk, end + 100).grams
    assert g.data.hex() == "0502830000 02003b".replace(" ", "") and g.bit == 240 and g.dev < 0.01
    # the first character, by hand: 0x05 is 0 1010 0000 1 on the line
    lv = [v for k in range(10) for v in [[e[1] for e in p.edges if e[0] <= t0 + (k + 0.5) * 240][-1]]]
    assert lv == [0, 1, 0, 1, 0, 0, 0, 0, 0, 1]
    assert [delay_bits(v << 8) for v in range(16)] == [8, 8, 24, 24, 40, 40, 56, 56, 72, 72, 88, 88, 104, 104,
                                                       120, 120]


def test_tmc_uart_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for plan in (plan_rate(pj.CLOCKS[0], 500_000, 1), plan_errors(pj.CLOCKS[0], 500_000, 1, 2, "crc")):
        _, cap = run_fw(plan, str(null))
        with pytest.raises(AssertionError):
            check_content(cap, plan)
        with pytest.raises(AssertionError):
            check_content(cap._replace(out=plan.out), plan)      # the line alone fails too


# ---------------------------------------------------------------- the RTL run

def plan_rtl(clk_hz):
    p = Plan(clk_hz, 2, 900, 250_000)
    p.write(SLAVECONF, 0x00000200)               # 3 * 8 bit times from here on
    p.read(0x6F, 0xC01F0005)
    p.bad_crc(True)
    p.read(IFCNT)
    return p


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """A SENDDELAY write, a read answered from the inbox, a write with a wrong
    CRC, and a read of the datagram counter, at 250 kBaud."""
    plan = plan_rtl(clk_hz)

    def chk(rig):
        cap = Capture(rig.edges(LINE), [], rig.out[0], rig.cycle)
        check_content(cap, plan)
        check_replies(cap, plan)

    try:
        pj.assemble(pj.fw_path(FW), clk_hz, max_words=256)
        words = 256
    except ValueError:
        words = MAX_WORDS
    return dict(fw=FW, clk_hz=clk_hz, inbox=list(plan.inbox), models=[plan.model()], cycles=plan.cycles,
                pins={"pdn_uart": LINE}, max_words=words, drain=True, check=chk)


def test_tmc_uart_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
