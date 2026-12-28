"""Judge of round 2, R2-10: iso7816_t0, the card (UICC) side of ISO 7816-3's
answer to reset and T = 0 protocol, as ETSI TS 102 221 V15.0.0 prints it
(facts.md: SKR10.x, KR10.x).

The firmware is the card. The judge is the terminal: it supplies CLK and RST,
reads the ATR, sends command headers and data, obeys the procedure bytes, asks
for repetitions and sends characters with bad parity. After the run a second,
passive reader (decode_wire) works on the recorded edges of I/O, CLK and RST
alone and must read the same exchange.

  Terminal     the other side on the pins (works on the Rig interface only)
  card_core    what the task sheet asks of the firmware, bytes only
  CardModel    the same on the pins, for the self-checks (no firmware)
  decode_wire  the judge's decoder; check_* compare and measure
"""

import bisect
import collections
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/iso7816_t0.s"
IO, CLK, RST = 4, 11, 12        # uio4, ui3, ui4
F = 372                         # clock cycles per etu, the default (KR10.2, KR10.3)
RTL_CLK_HZ = 14_318_180         # four times 3.579545 MHz: CLK is 4 core cycles
F_STD = 3_579_545               # 9622 bit/s
T_START = 300                   # core cycles before the first CLK edge

# The task sheet's limits (etu unless said otherwise)
TOL = 0.05                      # allowance on intervals and on the error signal
EDGE = 0.2                      # KR10.6
GAP_MIN = 12.0                  # KR10.7
GAP_CARD = 14.0                 # sheet: card character after card character
GAP_TURN = 17.0                 # sheet: card character after a terminal character
REP_MIN, REP_MAX = 12.8, 16.0   # KR10.10: 2 etu after the look at 11 +- 0.2; sheet
ERR_LO, ERR_HI = 10.3, 10.7     # KR10.9
ERR_LEN = (1.0, 2.0)            # KR10.9
ATR_CLK = (400, 1200)           # KR10.12 (lower limit); sheet (upper limit), CLK cycles
HOST_LAG = 3.0                  # sheet: late host
GIVE_UP = 40.0                  # sheet: the terminal's patience

# Instructions whose data goes from the terminal to the card, and from the
# card to the terminal (KR10.18, table 10.5; the transfers by their names).
INS_IN = (0xA4, 0xD6, 0xDC, 0xA2, 0xDB, 0x20, 0x24, 0x88, 0x10, 0xC2, 0x14)
INS_OUT = (0xF2, 0xB0, 0xB2, 0xCB, 0x84, 0x12, 0x78, 0xC0)
CLA8 = (0xF2, 0xCB, 0xDB, 0x10, 0xC2, 0x12, 0x14, 0x78)


# ------------------------------------------------------------ the character

def encode(byte, inverse, bad=None):
    """The ten line levels of a character: start, 8 data bits, even parity
    (KR10.4, KR10.5). `bad` (1..9) flips one of data and parity bits."""
    bits = [(byte >> i) & 1 for i in range(8)]
    parity = sum(bits) & 1
    if inverse:                                 # b8 first, logical 1 is state L
        wire = [1 - b for b in reversed(bits)] + [1 - parity]
    else:                                       # b1 first, logical 1 is state H
        wire = bits + [parity]
    if bad:
        wire[bad - 1] ^= 1
    return [0] + wire


def decode_char(levels, inverse):
    """(byte, parity good) of ten line levels."""
    w = levels[1:]
    if inverse:
        w = [1 - v for v in w]
        byte = sum(b << (7 - i) for i, b in enumerate(w[:8]))
    else:
        byte = sum(b << i for i, b in enumerate(w[:8]))
    return byte, sum(w) % 2 == 0


def convention(levels):
    """False (direct), True (inverse) or None, from TS's ten levels (KR10.11)."""
    for inv, ts in ((False, 0x3B), (True, 0x3F)):
        if decode_char(levels, inv) == (ts, True) and levels[0] == 0:
            return inv
    return None


def xor(data):
    x = 0
    for b in data:
        x ^= b
    return x


class AtrReader:
    """Takes an ATR a byte at a time; done after the last one (KR10.13)."""

    def __init__(self):
        self.data = []
        self.k = 0
        self.other = False              # a protocol other than T = 0 indicated
        self.ifc = 0                    # interface bytes left in this group
        self.td = False                 # the group ends with a TD
        self.stage = "ts"
        self.done = False
        self.tck_ok = True

    def _group(self, y):
        self.ifc = bin(y & 7).count("1")
        self.td = bool(y & 8)
        self._next()

    def _next(self):
        if self.ifc:
            self.stage = "if"
        elif self.td:
            self.stage = "td"
        elif self.k:
            self.stage = "hist"
        elif self.other:
            self.stage = "tck"
        else:
            self.done = True

    def take(self, b):
        self.data.append(b)
        s = self.stage
        if s == "ts":
            self.stage = "t0"
        elif s == "t0":
            self.k = b & 15
            self._group(b >> 4)
        elif s == "if":
            self.ifc -= 1
            self._next()
        elif s == "td":
            self.other |= bool(b & 15)
            self._group(b >> 4)
        elif s == "hist":
            self.k -= 1
            self._next()
        elif s == "tck":
            self.done = True
            self.tck_ok = xor(self.data[1:]) == 0


# ------------------------------------------------------------ the messages

Apdu = collections.namedtuple("Apdu", "cla ins p1 p2 data le records resp sw")
# records: one list of steps per command header the terminal will send;
# steps: ("null",) ("out", bytes) ("out1", byte) ("in", n) ("in1",) ("sw", a, b)
Session = collections.namedtuple("Session", "atr tck apdus")    # atr without TCK


def step_bytes(s):
    k = s[0]
    if k == "null":
        return b"\x00"
    if k == "out":
        return b"\x01" + bytes(s[1])
    if k == "out1":
        return bytes([2, s[1]])
    if k == "in":
        return b"\x03"
    if k == "in1":
        return b"\x04"
    return bytes([5, s[1], s[2]])


def atr_bytes(s):
    return bytes([len(s.atr) | (0x80 if s.tck else 0)]) + s.atr


def host_stream(sessions):
    out = b""
    for s in sessions:
        out += atr_bytes(s)
        for a in s.apdus:
            for r in a.records:
                out += b"".join(step_bytes(x) for x in r)
    return out


def late_chunks(sessions, rng):
    """[(outbox bytes that must be there, etu to wait then, bytes), ...]: a
    host that answers each header, and each step, only when it is reached."""
    out, n = [], 0
    for s in sessions:
        out.append((n, 0, atr_bytes(s)))
        for a in s.apdus:
            for r in a.records:
                n += 5
                for x in r:
                    b = step_bytes(x)
                    if x[0] == "out" and len(b) > 3:
                        cut = rng.randrange(2, len(b) - 1)
                        out.append((n, rng.uniform(3, 25), b[:cut]))
                        out.append((n, 12 * cut + rng.uniform(4, 20), b[cut:]))
                    else:
                        out.append((n, rng.uniform(3, 25), b))
                    n += x[1] if x[0] == "in" else x[0] == "in1"
    return out


def transport(a):
    """The terminal's transport layer (KR10.14 to KR10.17), bytes only: yields
    ("send", bytes) or ("recv",) and is sent the byte; returns (data, SW1 SW2)."""
    case4 = a.data is not None and a.le is not None
    out = a.data
    hdr = [a.cla, a.ins, a.p1, a.p2, len(out) if out else (a.le or 0) & 0xFF]
    resp, kept = b"", None
    while True:
        yield ("send", bytes(hdr))
        sending = out is not None
        left = len(out) if sending else (hdr[4] or 256)
        pos = 0
        while True:
            b = yield ("recv",)
            if b == 0x60:
                continue
            if b in (hdr[1], hdr[1] ^ 0xFF):
                n = left if b == hdr[1] else 1
                if n > left or left == 0:
                    raise ProtocolError("procedure byte %02x with no data left" % b)
                if sending:
                    yield ("send", out[pos:pos + n])
                    pos += n
                else:
                    for _ in range(n):
                        resp += bytes([(yield ("recv",))])
                left -= n
                continue
            if b >> 4 not in (6, 9):
                raise ProtocolError("byte %02x is no procedure byte for INS %02x" % (b, hdr[1]))
            break
        sw = bytes([b, (yield ("recv",))])
        sent_all, out = sending and left == 0, None
        if sw[0] == 0x61:
            hdr = [a.cla & 0x0F, 0xC0, 0, 0, sw[1]]
        elif sw[0] == 0x6C:
            hdr = hdr[:4] + [sw[1]]
        elif case4 and sent_all and kept is None and (sw[0] in (0x62, 0x63) or
                                                      (sw[0] >> 4 == 9 and sw != b"\x90\x00")):
            kept = sw
            hdr = [a.cla & 0x0F, 0xC0, 0, 0, 0]
        else:
            return resp, (kept if kept and sw == b"\x90\x00" else sw)


class ProtocolError(Exception):
    pass


def card_core():
    """The card of the task sheet, bytes only: yields ("host",), ("send", b),
    ("recv",), ("push", b), ("reset",) (wait for the next reset or header)."""
    n = yield ("host",)
    while True:
        x = 0
        for i in range(n & 0x7F):
            b = yield ("host",)
            x ^= b if i else 0
            yield ("send", b)
        if n & 0x80:
            yield ("send", x)
        while True:
            if (yield ("idle",)):           # a warm reset before the header
                n = yield ("host",)
                break
            h = []
            for _ in range(5):
                h.append((yield ("recv",)))
                yield ("push", h[-1])
            left = h[4]
            while True:
                c = yield ("host",)
                if c == 0:
                    yield ("send", 0x60)
                elif c == 5:
                    yield ("send", (yield ("host",)))
                    yield ("send", (yield ("host",)))
                    break
                else:
                    yield ("send", h[1] if c & 1 else h[1] ^ 0xFF)
                    if c < 3:
                        left = left or 256
                    for _ in range(left if c & 1 else 1):
                        if c < 3:
                            yield ("send", (yield ("host",)))
                        else:
                            yield ("push", (yield ("recv",)))
                        left -= 1


def transcript(sessions):
    """The error-free exchange, worked out from bytes alone: for each session
    the list of (role, byte), role "C" card or "T" terminal; and the outbox."""
    host = collections.deque(host_stream(sessions))
    card, rx, tx = card_core(), collections.deque(), collections.deque()
    outbox, ans, state = [], None, {"reset": False}

    def pump():
        """Runs the card until it needs a character or a reset."""
        nonlocal ans, op
        while True:
            k = op[0]
            if k == "host":
                ans = host.popleft()
            elif k == "send":
                tx.append(op[1])
                ans = None
            elif k == "push":
                outbox.append(op[1])
                ans = None
            elif k == "recv":
                if not rx:
                    return
                ans = rx.popleft()
            elif k == "idle":
                if state["reset"]:
                    state["reset"], ans = False, True
                elif rx:
                    ans = False
                else:
                    return
            op = card.send(ans)

    op = next(card)
    out = []
    for i, s in enumerate(sessions):
        if i:
            state["reset"] = True
        pump()
        log = [("C", b) for b in tx]
        tx.clear()
        for a in s.apdus:
            t, v = transport(a), None
            try:
                while True:
                    o = t.send(v)
                    v = None
                    if o[0] == "send":
                        log += [("T", b) for b in o[1]]
                        rx.extend(o[1])
                    else:
                        pump()
                        v = tx.popleft()
                        log.append(("C", v))
            except StopIteration as e:
                assert e.value == (a.resp, a.sw), "the judge's plan is inconsistent"
            pump()
            assert not tx, "the judge's plan leaves card bytes unread"
        out.append(log)
    assert not host, "the judge's plan leaves host bytes unread"
    return out, outbox


# random content ------------------------------------------------------------

ATR_A2 = bytes.fromhex("3B9711801F468031A073BE2100")            # KR10.22, TCK A2
ATR_ED = bytes.fromhex("3F971180B1FE001F468031A073BE2100")      # KR10.23, TCK ED


def random_atr(rng, inverse, size=None):
    """A valid ATR without its TCK: (bytes, whether a TCK follows). TA1 is 11
    or absent (372 clocks per etu, 1), TC1 is 0 or 255 (no extra guard time),
    TA2 is absent (no specific mode)."""
    while True:
        k = rng.randrange(16)
        out, other = [0x3F if inverse else 0x3B, 0], False
        prev, y, group = 1, rng.randrange(16), 1        # index of the byte that holds Y
        protos = [0] + [p for p in (1, 15) if rng.random() < 0.6]
        if size == 33:
            k, y, protos = 15, 15, [0, 1, 15, 15]
        while True:
            last = group > len(protos)
            y = y & 7 if last else y
            if group == 2:
                y &= 14                                 # no TA2
            if group == 1:
                out[1] = y << 4 | k
            else:
                out[prev] = y << 4 | protos[group - 2]
                other |= protos[group - 2] != 0
            if size == 33 and last:
                y = 0
                out[prev] &= 15
            if y & 1:
                out.append(0x11 if group == 1 else rng.randrange(256))
            if y & 2:
                out.append(0 if group == 1 else rng.randrange(256))
            if y & 4:
                out.append(rng.choice((0, 255)) if group == 1 else rng.randrange(1, 256))
            if not y & 8:
                break
            prev = len(out)
            out.append(0)
            group += 1
            y = 15 if size == 33 else rng.randrange(16)
        out += [rng.randrange(256) for _ in range(k)]
        if (size is None and len(out) + other <= 20) or len(out) + other == size:
            return bytes(out), other


def splits(rng, data, mode):
    """Steps that carry n bytes (data out, or a count in) under INS and its
    complement, with NULLs in between; mode "all" is one INS."""
    n = data if isinstance(data, int) else len(data)
    out = isinstance(data, bytes)
    steps, i = [], 0
    ones = 0 if mode == "all" else rng.randrange(1, min(n, 4) + 1)
    for _ in range(ones):
        if rng.random() < 0.3:
            steps.append(("null",))
        steps.append(("out1", data[i]) if out else ("in1",))
        i += 1
    if rng.random() < 0.3:
        steps.append(("null",))
    if i < n:
        steps.append(("out", data[i:]) if out else ("in", n - i))
    if rng.random() < 0.3:
        steps.append(("null",))
    return steps


def random_sw(rng):
    """SW1 SW2 other than a request for more ('61', '6C') or a NULL."""
    if rng.random() < 0.4:
        return b"\x90\x00"
    return bytes([rng.choice((0x64, 0x65, 0x67, 0x69, 0x6A, 0x6B, 0x6D, 0x6E, 0x6F)), rng.randrange(256)])


def make_apdu(rng, kind, n=None, m=None, mode=None):
    """One command. kinds: 1 no data; 2 out; "2x" out through 6C; "2y" out
    through 6C, 61 and GET RESPONSE; 3 in; "3a" in, refused at the header; 4 in
    then out through 61; "4w" in, a warning, then out (TS 102 221 C.1.1 to C.1.7)."""
    rb = lambda c: bytes(rng.randrange(256) for _ in range(c))      # noqa: E731
    n = n or rng.randrange(1, 9)
    m = m or rng.randrange(1, 9)
    mode = mode or rng.choice(("all", "split"))
    ins = rng.choice(INS_IN if str(kind)[0] in "134" else INS_OUT[:-1])
    cla = (0x80 if ins in CLA8 else 0) | rng.randrange(4)
    p1, p2 = rng.randrange(256), rng.randrange(256)
    sw, ok = random_sw(rng), ("sw", 0x90, 0)
    end = ("sw", sw[0], sw[1])
    nul = [("null",)] * rng.choice((0, 0, 1, 2))
    if kind == 1:
        return Apdu(cla, ins, p1, p2, None, None, [nul + [end]], b"", sw)
    if kind == 2:
        d = rb(n)
        return Apdu(cla, ins, p1, p2, None, n, [nul + splits(rng, d, mode) + [end]], d, sw)
    if kind == "2x":
        d = rb(n)
        return Apdu(cla, ins, p1, p2, None, 256, [nul + [("sw", 0x6C, n)], splits(rng, d, mode) + [end]], d, sw)
    if kind == "2y":
        d, e = rb(n), rb(m)
        return Apdu(cla, ins, p1, p2, None, 256,
                    [[("sw", 0x6C, n + m)], [("sw", 0x61, n)], splits(rng, d, mode) + [("sw", 0x61, m)],
                     splits(rng, e, "all") + [ok]], d + e, b"\x90\x00")
    d = rb(n)
    if kind == 3:
        return Apdu(cla, ins, p1, p2, d, None, [nul + splits(rng, n, mode) + [end]], b"", sw)
    if kind == "3a":
        w = bytes([rng.choice((0x67, 0x69, 0x6A, 0x98)), rng.randrange(256)])
        return Apdu(cla, ins, p1, p2, d, None, [nul + [("sw", w[0], w[1])]], b"", w)
    e = rb(m)
    if kind == 4:
        return Apdu(cla, ins, p1, p2, d, 256, [nul + splits(rng, n, mode) + [("sw", 0x61, m)],
                                               splits(rng, e, mode) + [end]], e, sw)
    w = bytes([rng.choice((0x62, 0x63, 0x91, 0x9F)), rng.randrange(256)])
    return Apdu(cla, ins, p1, p2, d, 256, [splits(rng, n, mode) + [("sw", w[0], w[1])], [("sw", 0x6C, m)],
                                           splits(rng, e, mode) + [ok]], e, w)


def session(rng, kinds, inverse, atr=None, size=None):
    a, tck = (atr, True) if atr else random_atr(rng, inverse, size)
    return Session(a, tck, [k if isinstance(k, Apdu) else make_apdu(rng, k) for k in kinds])


def warm(rng, first, kinds):
    """The session after a warm reset: the same ATR (KR10.21), other commands."""
    return [first, first._replace(apdus=[make_apdu(rng, k) for k in kinds])]


# ------------------------------------------------------------ the pins

class Stepper:
    """Runs a generator that yields the cycle it wants to go on at."""

    def _start(self):
        self.wake, self.gen, self.done = 0, self._guard(), False

    def _guard(self):
        try:
            yield from self.main()
        except ProtocolError as e:
            self.problems.append(str(e))
        self.done = True
        while True:
            yield float("inf")


class Terminal(Stepper):
    """The terminal: CLK, RST and its end of I/O. rig.set_ext gives the level
    of everything outside the chip, pull-up included, so its 0 wins over a
    released pad and a 0 from the card wins over its 1."""

    def __init__(self, clk_hz, f, sessions, seed=0, duty=0.5, jitter=0.19, corrupt=None,
                 reject=None, gap=(12.0, 16.0)):
        self.p = clk_hz / f                     # core cycles per CLK cycle
        self.etu = F * self.p
        self.poll = max(1, int(self.p / 2))
        self.sessions, self.duty, self.jitter, self.gap = sessions, duty, jitter, gap
        self.corrupt = dict(corrupt or {})      # terminal character number: bad attempts first
        self.reject = dict(reject or {})        # card character number: error signals first
        self.rng = random.Random(seed)
        self.problems = []
        self.results = []                       # (data, SW) of every command
        self.atrs = []
        self.nt = self.nc = 0                   # characters so far, terminal and card
        self.high = 0                           # CLK edges at which the card drove I/O high
        self.clk_k, self.clk_v, self.next_clk = 0, 0, T_START
        self._start()

    def __call__(self, rig):
        c = rig.cycle
        if c >= self.next_clk:
            self.clk_v ^= 1
            rig.set_ext(CLK, self.clk_v)
            if self.clk_v:
                self.next_clk = T_START + (self.clk_k + self.duty) * self.p
            else:
                self.clk_k += 1
                self.next_clk = T_START + self.clk_k * self.p
            if rig.driven(IO) and rig.level(IO):
                self.high += 1
        if c >= self.wake:
            self.rig, self.c = rig, c
            self.wake = next(self.gen)

    def main(self):
        rig, rnd = self.rig, self.rng
        rig.set_ext(CLK, 0)
        rig.set_ext(RST, 0)
        rig.set_ext(IO, 1)
        for i, s in enumerate(self.sessions):
            if i:
                yield self.last + rnd.uniform(15, 20) * self.etu
                self.rig.set_ext(RST, 0)
                yield self.c + rnd.uniform(410, 700) * self.p
            else:
                yield T_START + 420 * self.p
            self.rig.set_ext(RST, 1)
            self.last = self.free = self.c
            self.inverse = None
            atr = AtrReader()
            while not atr.done:
                atr.take((yield from self.receive()))
            self.atrs.append(bytes(atr.data))
            if not atr.tck_ok:
                self.problems.append("wrong TCK in the ATR %s" % bytes(atr.data).hex())
            for a in s.apdus:
                t, v = transport(a), None
                try:
                    while True:
                        o = t.send(v)
                        v = None
                        if o[0] == "send":
                            for b in o[1]:
                                yield from self.send(b)
                        else:
                            v = yield from self.receive()
                except StopIteration as e:
                    self.results.append(e.value)
        yield self.last + 14 * self.etu

    def receive(self):
        """One character from the card, asking for repetitions as planned."""
        etu, k = self.etu, self.nc
        asks = self.reject.get(k, 0)
        self.nc += 1
        for _ in range(8):
            limit = max(self.c, self.last) + GIVE_UP * etu
            yield self.free
            while self.rig.level(IO):
                if self.c > limit:
                    raise ProtocolError("the terminal gave up: no character from the card for %d etu "
                                        "(card character %d)" % (GIVE_UP, k))
                yield self.c + self.poll
            t0 = self.last = self.c
            lv = []
            for n in range(10):
                yield t0 + (n + 0.5) * etu
                lv.append(self.rig.level(IO))
            if self.inverse is None:
                self.inverse = convention(lv)
                if self.inverse is None:
                    raise ProtocolError("the first character's levels %s are no TS" % "".join("LH"[v] for v in lv))
            b, good = decode_char(lv, self.inverse)
            if not good or lv[0]:
                self.problems.append("card character %d (%02x) has bad parity or no start bit" % (k, b))
            elif not asks:
                self.free = t0 + 10.6 * etu
                return b
            asks -= 1 if asks else 0
            # the error signal: low at 10.5 +- 0.2 for 1 to 2 etu (KR10.9)
            a = self.rng.uniform(10.32, 10.68)
            yield t0 + a * etu
            self.rig.set_ext(IO, 0)
            yield t0 + (a + self.rng.choice((1.02, 1.98, self.rng.uniform(1.02, 1.98)))) * etu
            self.rig.set_ext(IO, 1)
            self.free = self.c + 4                  # the pad is high again
        raise ProtocolError("card character %d was never good" % k)

    def send(self, byte):
        """One character to the card, again if the card signals an error."""
        etu, rnd, k = self.etu, self.rng, self.nt
        bad = self.corrupt.get(k, 0)
        self.nt += 1
        t0 = self.last + (self.gap[0] if rnd.random() < 0.4 else rnd.uniform(*self.gap)) * etu
        for _ in range(8):
            yield t0
            if not self.rig.level(IO):
                raise ProtocolError("I/O is low when the terminal wants to send (character %d)" % k)
            t0 = self.last = self.c
            lv = encode(byte, self.inverse, rnd.randrange(1, 10) if bad else None)
            self.rig.set_ext(IO, 0)
            for n in range(1, 11):
                j = rnd.choice((-1, 1, rnd.uniform(-1, 1))) * self.jitter
                yield t0 + (n + j) * etu
                self.rig.set_ext(IO, lv[n] if n < 10 else 1)
            yield t0 + 11 * etu
            low = not self.rig.level(IO)
            self.free = self.c
            if not low:
                if bad:
                    self.problems.append("no error signal for bad parity (terminal character %d)" % k)
                return
            if not bad:
                self.problems.append("an error signal for a good character (terminal character %d)" % k)
            bad -= 1 if bad else 0
            t0 += rnd.uniform(13.02, 15) * etu
        raise ProtocolError("terminal character %d was never taken" % k)


class LateHost:
    """Feeds thread 0's inbox only when the firmware has got that far."""

    def __init__(self, term, chunks):
        self.term, self.chunks, self.due, self.at = term, collections.deque(chunks), None, []

    def __call__(self, rig):
        if not self.chunks:
            return
        n, wait, data = self.chunks[0]
        if self.due is None:
            if len(rig.out[0]) >= n:
                self.due = rig.cycle + wait * self.term.etu
        elif rig.cycle >= self.due:
            rig.send(data)
            self.at.append(rig.cycle)
            self.chunks.popleft()
            self.due = None


# ------------------------------------------------------------ the reference card

class StubMachine:
    """Enough of keyersim.Machine for pj.Rig, with a Python card for firmware."""

    def __init__(self, card):
        self.cycle, self.ext_uio, self.ext_ui = 0, 0xFF, 0
        self.uio_oe = self.uio_out = 0
        self.inbox, self.outbox = collections.deque(), collections.deque()
        self.card = card
        card.m = self

    def pad(self):
        return ((self.uio_out & self.uio_oe) | (self.ext_uio & ~self.uio_oe & 0xFF)) | self.ext_ui << 8

    def step(self):
        if self.cycle >= self.card.wake:
            self.card.wake = next(self.card.gen)
        self.cycle += 1

    def host_inbox_push(self, tid, b):
        if tid or len(self.inbox) >= 16:
            return False
        self.inbox.append(b)
        return True

    def host_outbox_pop(self, tid):
        return self.outbox.popleft() if not tid and self.outbox else None


class CardModel(Stepper):
    """card_core on the pins. `at` places everything inside the task sheet's
    limits: "early", "late" or "mid"; `fault` breaks one rule."""

    def __init__(self, clk_hz, f, at="mid", fault=None, seed=0):
        self.p = clk_hz / f
        self.etu = F * self.p * (1.03 if fault == "slow" else 1.0)
        self.poll = max(1, int(self.p / 2))
        self.at, self.fault, self.rng, self.problems = at, fault, random.Random(seed), []
        self.count = 0
        self._start()

    def pick(self, lo, hi):
        return {"early": lo, "late": hi, "mid": self.rng.uniform(lo, hi)}[self.at]

    def pull(self, low):
        drive = low or self.fault == "push_pull"
        self.m.uio_oe = self.m.uio_oe & ~16 | (16 if drive else 0)
        self.m.uio_out = 0 if low else 16

    def lv(self, pin=IO):
        return self.m.pad() >> pin & 1

    def main(self):
        m, core = self.m, card_core()
        yield 4
        if self.fault == "reset_low":
            yield T_START + 100
            self.pull(True)
            yield T_START + 200
            self.pull(False)
        op, inv, first = next(core), None, True
        t_rst, self.last, self.turn = 0, None, False
        while True:
            ans, k = None, op[0]
            if k == "host":
                while not m.inbox:
                    yield m.cycle + self.poll
                ans = m.inbox.popleft()
            elif k == "push":
                m.outbox.append(op[1])
            elif k == "idle":
                while self.lv(RST) and self.lv():
                    yield m.cycle + self.poll
                ans = not self.lv(RST)
                first = first or ans
            elif k == "send":
                if first:
                    while not self.lv(RST):
                        yield m.cycle + self.poll
                    t_rst, inv, first = m.cycle, op[1] == 0x3F, False
                    hi = 1300 if self.fault == "late_atr" else ATR_CLK[1] - 4
                    lo = 300 if self.fault == "early_atr" else ATR_CLK[0] + 2
                    t = t_rst + self.pick(lo, hi) * self.p
                else:
                    hi = GAP_TURN if self.turn else GAP_CARD
                    lo = 11.8 if self.fault == "short_gap" else GAP_MIN
                    t = self.last + self.pick(lo, hi + (1 if self.fault == "long_gap" else 0)) * self.etu
                yield from self.send(op[1], inv, max(t, m.cycle))
            else:
                ans = yield from self.receive(inv)
            op = core.send(ans)

    def send(self, byte, inv, t0):
        self.count += 1
        lv = encode(byte, inv, 3 if self.fault == "parity" and self.count == 9 else None)
        if self.fault == "wrong_byte" and self.count == 9:
            lv = encode(byte ^ 0x18, inv)
        self.turn = False
        while True:
            yield t0
            self.last = t0
            for n, v in enumerate(lv):
                j = {"early": -0.19, "late": 0.19, "mid": self.rng.uniform(-0.19, 0.19)}[self.at] if n else 0
                j = 0.3 if self.fault == "edge" and n else j
                yield t0 + (n + j) * self.etu
                self.pull(not v)
            yield t0 + (10 + self.pick(-0.19, 0.19)) * self.etu
            self.pull(False)
            yield t0 + (11 + self.pick(-0.19, 0.19)) * self.etu
            if self.lv() or self.fault == "no_repeat":
                return
            t0 += self.pick(REP_MIN + 0.02, REP_MAX) * self.etu

    def receive(self, inv):
        while True:
            yield (self.last or 0) + 10.8 * self.etu if not self.turn else self.m.cycle
            while self.lv():
                yield self.m.cycle + 1
            t0 = self.last = self.m.cycle
            lv = []
            for n in range(10):
                yield t0 + (n + 0.5 + self.pick(-0.19, 0.19)) * self.etu
                lv.append(self.lv())
            byte, good = decode_char(lv, inv)
            self.turn = True
            if good or self.fault == "no_signal":
                yield t0 + 10.5 * self.etu
                return byte
            a = self.pick(ERR_LO + 0.01, ERR_HI - 0.01) + (0.15 if self.fault == "late_signal" else 0)
            yield t0 + a * self.etu
            self.pull(True)
            yield t0 + (a + (2.3 if self.fault == "long_signal" else self.pick(1.01, 1.99))) * self.etu
            self.pull(False)


# ------------------------------------------------------------ the decoder

class Char:
    """One character on the wire: start (cycle), line levels, the largest edge
    deviation in etu, the error signal as (start, length) in etu or None."""
    __slots__ = ("t", "lv", "dev", "err", "byte", "good", "role", "again")

    def __init__(self, t, lv, dev, err):
        self.t, self.lv, self.dev, self.err = t, lv, dev, err
        self.byte = self.good = self.role = None
        self.again = False                      # the repeat of a signalled character


Wire = collections.namedtuple("Wire", "p etu sessions problems")
WireSession = collections.namedtuple("WireSession", "rst inverse chars taken")


def decode_wire(io, clk, rst):
    """Reads the recorded edges and nothing else. The etu is 372 periods of
    the recorded CLK; the convention comes from TS; characters whose error
    signal is seen are dropped (KR10.9); the rest is read as an ATR and then as
    commands (KR10.13 to KR10.15). taken: [(role, byte), ...]."""
    problems = []
    t_end = clk[-1][0] + 1                      # CLK runs to the end of the run
    rises = [c for c, v in clk if v and c]
    if len(rises) < 400:
        return Wire(None, None, [], ["no CLK in the recording"])
    p = (rises[-1] - rises[0]) / (len(rises) - 1)
    etu = F * p
    times = [c for c, _ in io]

    def level(t):
        return io[bisect.bisect_right(times, t) - 1][1]

    ups = [c for c, v in rst if v]
    downs = [c for c, v in rst if not v and c]
    sessions, before = [], 0
    for up in ups:
        end = next((d for d in downs if d > up), t_end)
        if any(not v and before <= c < up for c, v in io) or not level(up):
            problems.append("I/O low while RST is low, before cycle %d" % up)
        before = end
        chars, pos = [], up
        while True:
            i = bisect.bisect_left(times, pos)
            while i < len(io) and (io[i][1] or not i):
                i += 1
            if i >= len(io) or io[i][0] >= end:
                break
            t0 = io[i][0]
            if t0 + 11.25 * etu > end:
                problems.append("a character is cut off at cycle %d" % t0)
                break
            lv = [level(t0 + (n + 0.5) * etu) for n in range(10)]
            dev, j = 0.0, i + 1
            while j < len(io) and io[j][0] < t0 + 10.25 * etu:
                x = (io[j][0] - t0) / etu
                dev = max(dev, abs(x - round(x)))
                j += 1
            if lv[0] or not level(t0 + 10.25 * etu):
                problems.append("no character frame at cycle %d" % t0)
            err, pos = None, t0 + 10.25 * etu
            if not level(t0 + 11 * etu) and level(t0 + 10.25 * etu):
                f = bisect.bisect_right(times, t0 + 11 * etu) - 1
                r = io[f + 1][0] if f + 1 < len(io) else t_end
                err = ((io[f][0] - t0) / etu, (r - io[f][0]) / etu)
                pos = r
            chars.append(Char(t0, lv, dev, err))
        sessions.append(_read_session(up, chars, problems))
    return Wire(p, etu, sessions, problems)


def _read_session(up, chars, problems):
    if not chars:
        problems.append("no answer to the reset at cycle %d" % up)
        return WireSession(up, None, [], [])
    inv = convention(chars[0].lv)
    if inv is None:
        problems.append("the first character is no TS: %s" % "".join("LH"[v] for v in chars[0].lv))
        inv = False
    good = []
    again = None                                # the character a repeat must equal
    pending = False
    for c in chars:
        c.byte, c.good = decode_char(c.lv, inv)
        c.again = pending
        if again is not None and c.good and c.byte != again:
            problems.append("cycle %d: %02x where %02x was to be repeated" % (c.t, c.byte, again))
        pending, again = bool(c.err), (c.byte if c.err and c.good else again if c.err else None)
        if not c.err:
            if not c.good:
                problems.append("cycle %d: bad parity in %02x and no error signal" % (c.t, c.byte))
            good.append(c)
    if pending:
        problems.append("a signalled character is not repeated")
    # the ATR, then the commands
    atr, it = AtrReader(), iter(good)
    try:
        while not atr.done:
            c = next(it)
            c.role = "C"
            atr.take(c.byte)
        if not atr.tck_ok:
            problems.append("wrong TCK in the ATR %s" % bytes(atr.data).hex())
        while True:
            c = next(it, None)
            if c is None:
                break
            c.role, h = "T", [c.byte]
            for _ in range(4):
                c = next(it)
                c.role = "T"
                h.append(c.byte)
            if h[1] not in INS_IN + INS_OUT:
                problems.append("cycle %d: INS %02x is not in the judge's table" % (c.t, h[1]))
                break
            data_role = "T" if h[1] in INS_IN else "C"
            left = h[4] or (256 if data_role == "C" else 0)
            while True:
                c = next(it)
                c.role = "C"
                if c.byte == 0x60:
                    continue
                if c.byte in (h[1], h[1] ^ 0xFF) and left:
                    n = left if c.byte == h[1] else 1
                    left -= n
                    for _ in range(n):
                        next_ = next(it)
                        next_.role = data_role
                    continue
                if c.byte >> 4 not in (6, 9):
                    problems.append("cycle %d: %02x is no procedure byte for INS %02x" % (c.t, c.byte, h[1]))
                sw2 = next(it)
                sw2.role = "C"
                break
    except StopIteration:
        problems.append("the exchange stops in the middle")
    role = None                                 # a dropped character has its repeat's role
    for c in reversed(chars):
        role = c.role = c.role or role
    return WireSession(up, inv, chars, [(c.role, c.byte) for c in good])


# ------------------------------------------------------------ the checks

def wire_of(rig, io=None):
    return decode_wire(io or rig.edges(IO), rig.edges(CLK), rig.edges(RST))


def show(log):
    out, role = [], None
    for r, b in log:
        if r != role:
            out.append("%s:" % r)
            role = r
        out.append("%02x" % b)
    return " ".join(out[:120])


def check_wire(w, sessions):
    want, _ = transcript(sessions)
    assert not w.problems, "the wire: %s" % "; ".join(w.problems[:5])
    assert len(w.sessions) == len(want), "%d answers to %d resets" % (len(w.sessions), len(want))
    for got, exp in zip(w.sessions, want):
        assert got.taken == exp, "the wire carries\n  %s\nnot\n  %s" % (show(got.taken), show(exp))


def check_content(rig, term, sessions):
    """Both ends and the wire agree with what was to be sent."""
    _, outbox = transcript(sessions)
    assert not term.high, "the card drove I/O high (%d CLK edges)" % term.high
    assert not term.problems, "the terminal: %s" % "; ".join(term.problems[:5])
    assert term.done, "the run ended before the terminal was done"
    want = [(a.resp, a.sw) for s in sessions for a in s.apdus]
    assert term.results == want, "the terminal's responses %s, not %s" % (term.results, want)
    assert term.atrs == [s.atr + (bytes([xor(s.atr[1:])]) if s.tck else b"") for s in sessions]
    assert rig.out[0] == outbox, "outbox %s, not %s" % (bytes(rig.out[0]).hex(), bytes(outbox).hex())
    check_wire(wire_of(rig), sessions)


def check_timing(w, late=None):
    """The card's limits, measured on the edges. Returns what it measured."""
    seen = collections.Counter()
    for s in w.sessions:
        prev = None
        for c in s.chars:
            where = "%s character at cycle %d" % (c.role, c.t)
            if c.role == "T":
                if c.err:
                    seen["signals"] += 1
                    a, n = c.err
                    assert ERR_LO - TOL <= a <= ERR_HI + TOL, "%s: error signal at %.3f etu" % (where, a)
                    assert ERR_LEN[0] - TOL <= n <= ERR_LEN[1] + TOL, "%s: error signal of %.3f etu" % (where, n)
            else:
                assert c.dev <= EDGE, "%s: an edge %.3f etu off its place" % (where, c.dev)
                seen["card"] += 1
                if prev is None:
                    n = (c.t - s.rst) / w.p
                    assert ATR_CLK[0] - 2 <= n <= ATR_CLK[1] + 2, "TS %.0f CLK cycles after RST rose" % n
                else:
                    gap = (c.t - prev.t) / w.etu
                    if c.again:
                        seen["repeats"] += 1
                        lo, hi = REP_MIN, REP_MAX + TOL
                    else:
                        lo, hi = GAP_MIN - TOL, (GAP_TURN if prev.role == "T" else GAP_CARD) + TOL
                    if late and gap > hi and not c.again:
                        seen["late"] += 1
                        i = bisect.bisect_right(late, c.t) - 1
                        assert i >= 0 and (c.t - late[i]) / w.etu <= HOST_LAG + TOL, \
                            "%s: %.3f etu after the last one and not within %g etu of the host's byte" % (
                                where, gap, HOST_LAG)
                    else:
                        assert lo <= gap <= hi, "%s: %.3f etu after the last one, not %g to %g" % (where, gap, lo, hi)
            prev = c
    return seen


# ------------------------------------------------------------ runs

def run(clk_hz, f, sessions, path=None, card=None, late=False, **kw):
    """Runs the firmware (or the reference card) against the terminal."""
    if card is not None:
        rig = pj.Rig.__new__(pj.Rig)
        rig.clk_hz, rig.m, rig.host_gap, rig.models = clk_hz, StubMachine(card), pj.HOST_GAP, []
        rig.feed = {0: collections.deque(), 1: collections.deque()}
        rig._next_push, rig.out, rig.out_at = {0: 0, 1: 0}, {0: [], 1: []}, {0: [], 1: []}
        rig.trace = [(0, rig.m.pad())]
    else:
        rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=512)
    term = rig.add(Terminal(clk_hz, f, sessions, **kw))
    if late:
        host = rig.add(LateHost(term, late_chunks(sessions, random.Random(kw.get("seed", 0)))))
        term.host_at = host.at
    else:
        rig.send(host_stream(sessions))
    want, _ = transcript(sessions)
    n = sum(map(len, want)) + sum(term.corrupt.values()) + sum(term.reject.values())
    limit = T_START + int((60 * len(sessions) + (60 if late else 20) * n) * term.etu)
    while not term.done and rig.cycle < limit:
        rig.run(cycles=2000)
    return rig, term


def content(name):
    """{name: (clk_hz, f, sessions, options)}: the messages of the tests."""
    r = random.Random("iso7816_t0/" + name)
    full = {
        # 60 and 50 MHz, the standard rate, 5 MHz and 1 MHz
        "60_std": lambda: (60_000_000, F_STD, [session(r, [1, "2x", 3], False, ATR_A2)], {}),
        "60_4": lambda: (60_000_000, F_STD, [Session(b"\x3f\x00", False, [make_apdu(r, 4), make_apdu(r, 2)])], {}),
        "50_std": lambda: (50_000_000, F_STD, [session(r, [3, "2x"], True, ATR_ED)], {}),
        "50_4w": lambda: (50_000_000, F_STD, [Session(b"\x3b\x00", False, [make_apdu(r, "4w"), make_apdu(r, 1)])], {}),
        "60_fast": lambda: (60_000_000, 5_000_000, warm(r, session(r, [2, "3a", 1], False), [3]), dict(duty=0.4)),
        "50_fast": lambda: (50_000_000, 5_000_000, [session(r, ["2y", 3], True)], dict(duty=0.6)),
        "60_slow": lambda: (60_000_000, 1_000_000, [Session(b"\x3b\x00", False, [make_apdu(r, 3, n=2)])], {}),
        # the RTL clock: 4 core cycles per CLK cycle
        "out256": lambda: (RTL_CLK_HZ, F_STD, [session(r, [make_apdu(r, 2, n=256, mode="all")], True)], {}),
        "in255": lambda: (RTL_CLK_HZ, F_STD, [session(r, [make_apdu(r, 3, n=255, mode="all")], False, size=33)], {}),
        "many": lambda: (RTL_CLK_HZ, F_STD, warm(r, session(r, [1, 2, "2x", "2y", 3, "3a", 4, "4w"], False),
                                                  [4, 3]), {}),
        "many_inv": lambda: (RTL_CLK_HZ, F_STD, [session(r, ["4w", 3, 2, "3a", "2y", 4, "2x", 1], True, size=33)],
                             dict(gap=(12.0, 30.0))),
        "clean": lambda: (RTL_CLK_HZ, F_STD, [session(r, [4, "2x"], False, ATR_A2)], {}),
        "clean_inv": lambda: (RTL_CLK_HZ, F_STD, [session(r, [3, 2], True, ATR_ED)], {}),
        "late": lambda: (RTL_CLK_HZ, F_STD, [session(r, [make_apdu(r, 2, n=6, mode="all"), 4, 1], False)],
                         dict(late=True)),
        # bad parity from the terminal, error signals from the terminal
        "err_60": lambda: (60_000_000, 5_000_000, [Session(b"\x3b\x00", False, [make_apdu(r, 3, n=4), make_apdu(r, 1)])],
                           dict(corrupt={0: 1, 4: 2, 6: 1}, reject={0: 1, 1: 1, 2: 1, 3: 2, 5: 1})),
        "err_50": lambda: (50_000_000, 5_000_000, [Session(b"\x3f\x00", False, [make_apdu(r, 2, n=4)])],
                           dict(corrupt={1: 3, 2: 1}, reject={0: 2, 2: 1, 4: 3, 7: 1})),
        "err_many": lambda: _errors(r, False),
        "err_inv": lambda: _errors(r, True),
    }
    return full[name]()


def _errors(r, inverse):
    """About every fifth character wrong once to three times, both ways."""
    s = warm(r, session(r, [4, 2, 3, "2x"], inverse), [3, 4])
    want, _ = transcript(s)
    n = {k: sum(x == k for log in want for x, _ in log) for k in "CT"}
    pick = {k: {i: r.choice((1, 1, 2, 3)) for i in range(n[k]) if r.random() < 0.2} for k in "CT"}
    return RTL_CLK_HZ, F_STD, s, dict(corrupt=pick["T"], reject=pick["C"])


def play(name, seed=5, **who):
    clk_hz, f, sessions, kw = content(name)
    if "at" in who:
        who["card"] = CardModel(clk_hz, f, who.pop("at"), who.pop("fault", None))
    rig, term = run(clk_hz, f, sessions, seed=seed, **kw, **who)
    return rig, term, sessions


def judge(rig, term, sessions):
    check_content(rig, term, sessions)
    return check_timing(wire_of(rig), getattr(term, "host_at", None))


def sigrok_bytes(path, rig, inverse, f):
    """The characters sigrok's uart decoder reads. Inverse convention: most
    significant bit first and every level inverted but the start bit's, so
    even parity shows as odd and the byte is the complement."""
    opt = "parity=odd:bit_order=msb-first" if inverse else "parity=even:bit_order=lsb-first"
    anns = pj.decode(rig.vcd(path, {"io": IO}), ["uart:rx=io:baudrate=%d:data_bits=8:%s" % (round(f / F), opt)])
    bad = [a for a in anns if "arning" in a.row or "reak" in a.row or "rror" in a.text]
    data = [int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2]
    return [b ^ 0xFF for b in data] if inverse else data, bad


# ------------------------------------------------------------ the firmware tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_iso7816_t0_fits(clk_hz):
    path = pj.fw_path(FW)
    _, _, words = pj.assemble(path, clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not re.search(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


@pytest.mark.parametrize("name", ["60_std", "60_4", "50_std", "50_4w", "60_fast", "50_fast", "60_slow",
                                  "out256", "in255", "many", "many_inv", "late"])
def test_iso7816_t0_decodes(name):
    check_content(*play(name))


@pj.need_sigrok()
@pytest.mark.parametrize("name", ["clean", "clean_inv"])
def test_iso7816_t0_sigrok(name, tmp_path):
    rig, term, sessions = play(name)
    check_content(rig, term, sessions)
    got, bad = sigrok_bytes(tmp_path / "io.vcd", rig, sessions[0].atr[0] == 0x3F, F_STD)
    assert not bad, bad[:5]
    want = [b for log in transcript(sessions)[0] for _, b in log]
    assert got == want, "sigrok reads %s, not %s" % (bytes(got).hex(), bytes(want).hex())


@pytest.mark.parametrize("name", ["60_std", "50_fast", "60_slow", "many", "late", "err_60", "err_many"])
def test_iso7816_t0_timing(name):
    rig, term, _ = play(name, seed=6)
    w = wire_of(rig)
    assert not w.problems, w.problems[:5]
    seen = check_timing(w, getattr(term, "host_at", None))
    assert seen["card"] > 4
    assert name != "late" or seen["late"] > 2
    if name.startswith("err"):
        assert seen["signals"] == sum(term.corrupt.values()) and seen["repeats"] == sum(term.reject.values())


@pytest.mark.parametrize("name", ["err_60", "err_50", "err_many", "err_inv"])
def test_iso7816_t0_errors(name):
    """Bad parity is signalled and the character not used; a character the
    terminal signals is sent again."""
    seen = judge(*play(name))
    _, _, _, kw = content(name)
    assert seen["signals"] == sum(kw["corrupt"].values())
    assert seen["repeats"] == sum(kw["reject"].values())


def broken_copies(rig, sessions):
    """Edited recordings: one bit of the last data or status character that
    has a neighbour; two bits (good parity); an error signal added."""
    w = wire_of(rig)
    check_wire(w, sessions)
    c, etu = w.sessions[0].chars[-2], w.etu
    e = rig.edges(IO)
    at = lambda a, b, x: pj.invert(x, int(c.t + a * etu), int(c.t + b * etu))        # noqa: E731
    return [at(3, 4, e), at(3, 5, e), at(10.5, 12, e)]


def check_broken(rig, sessions):
    want, _ = transcript(sessions)
    for i, e in enumerate(broken_copies(rig, sessions)):
        w = wire_of(rig, e)
        assert [s.taken for s in w.sessions] != want, "broken copy %d reads the same" % i
        with pytest.raises(AssertionError):
            check_wire(w, sessions)


def test_iso7816_t0_broken():
    rig, _, sessions = play("clean")
    check_broken(rig, sessions)


# ------------------------------------------------------------ self-checks

def test_iso7816_t0_selfcheck_vectors():
    # TS 102 230-1 6.1.1.4.2 b, e and h: ATRs printed with their check bytes
    assert xor(ATR_A2[1:]) == 0xA2 and xor(ATR_ED[1:]) == 0xED
    for atr in (ATR_A2 + b"\xa2", b"\x3f" + ATR_A2[1:] + b"\xa2", ATR_ED + b"\xed"):
        rd = AtrReader()
        for i, b in enumerate(atr):
            assert not rd.done, i
            rd.take(b)
        assert rd.done and rd.tck_ok
    # TS 102 221 annex D example 1 needs a check byte too (T = 15 indicated)
    rd = AtrReader()
    for b in bytes.fromhex("3B9795801F428031A073BE2115"):
        rd.take(b)
    assert not rd.done and rd.stage == "tck"
    # the two conventions: the parity rule of TS 102 221 7.2.1 on TS itself
    assert "".join("LH"[v] for v in encode(0x3B, False)) == "LHHLHHHLLH"
    assert "".join("LH"[v] for v in encode(0x3F, True)) == "LHHLLLLLLH"
    assert convention(encode(0x3B, False)) is False and convention(encode(0x3F, True)) is True
    assert convention(encode(0x3B, True)) is None
    for inv in (False, True):
        for b in range(256):
            assert decode_char(encode(b, inv), inv) == (b, True)
            for i in range(1, 10):
                assert not decode_char(encode(b, inv, i), inv)[1]
    # TS 102 221 annex C.1.1 to C.1.7: the exchanges, byte for byte
    d = bytes.fromhex("55AA0F00F0FF00F0FF00F0FF")       # TS 102 230-2 6.5.2.2.2
    ok = ("sw", 0x90, 0)
    h = lambda s: bytes.fromhex(s)                      # noqa: E731
    cases = [
        (Apdu(0, 0x20, 1, 2, None, None, [[ok]], b"", b"\x90\0"), ">00200102 00 <9000"),
        (Apdu(0, 0xB0, 1, 2, None, 256, [[("sw", 0x6C, 12)], [("out", d), ok]], d, b"\x90\0"),
         ">00B0010200 <6C0C >00B001020C <B0" + d.hex() + "9000"),
        (Apdu(0, 0xD6, 1, 2, d, None, [[("in", 12), ok]], b"", b"\x90\0"), ">00D601020C <D6 >" + d.hex() + "<9000"),
        (Apdu(1, 0xA4, 1, 2, d[:2], 256, [[("in", 2), ("sw", 0x61, 12)], [("out", d), ok]], d, b"\x90\0"),
         ">01A4010202 <A4 >55AA <610C >01C000000C <C0" + d.hex() + "9000"),
        (Apdu(0, 0xB0, 1, 2, None, 256, [[("sw", 0x6C, 12)], [("sw", 0x61, 8)], [("out", d[:8]), ("sw", 0x61, 4)],
                                         [("out", d[8:]), ok]], d, b"\x90\0"),
         ">00B0010200 <6C0C >00B001020C <6108 >00C0000008 <C0" + d[:8].hex() + "6104 >00C0000004 <C0"
         + d[8:].hex() + "9000"),
        (Apdu(0, 0xA4, 1, 2, d[:2], 256, [[("in", 2), ("sw", 0x61, 8)], [("out", d[:8]), ("sw", 0x61, 4)],
                                          [("out", d[8:]), ok]], d, b"\x90\0"),
         ">00A4010202 <A4 >55AA <6108 >00C0000008 <C0" + d[:8].hex() + "6104 >00C0000004 <C0" + d[8:].hex() + "9000"),
        (Apdu(0, 0xA4, 1, 2, d[:2], 256, [[("in", 2), ("sw", 0x62, 0x83)], [("sw", 0x6C, 12)], [("out", d), ok]],
              d, b"\x62\x83"),
         ">00A4010202 <A4 >55AA <6283 >00C0000000 <6C0C >00C000000C <C0" + d.hex() + "9000"),
    ]
    for a, text in cases:
        want = []                               # ">" the terminal sends, "<" the card
        for part in text.replace(" ", "").replace(">", " T").replace("<", " C").split():
            want += [(part[0], b) for b in h(part[1:])]
        got = transcript([Session(b"\x3b\0", False, [a])])[0][0][2:]
        assert got == want, "%s\n%s" % (show(got), show(want))
    # and the pins, for all of them at once
    s = [Session(ATR_A2, True, [a for a, _ in cases])]
    judge(*run(RTL_CLK_HZ, F_STD, s, card=CardModel(RTL_CLK_HZ, F_STD), seed=1), s)


@pytest.mark.parametrize("name", ["clean", "late", "err_many", "60_fast"])
@pytest.mark.parametrize("at", ["early", "late"])
def test_iso7816_t0_selfcheck_model(at, name):
    """The reference card at both ends of the sheet's limits passes every
    check the firmware must pass, and broken copies of it fail."""
    rig, term, sessions = play(name, at=at)
    judge(rig, term, sessions)
    if name == "clean":
        check_broken(rig, sessions)


@pytest.mark.parametrize("name", ["60_std", "60_4", "50_std", "50_4w", "50_fast", "60_slow", "out256", "in255",
                                  "clean_inv", "many", "many_inv", "err_60", "err_50", "err_inv"])
def test_iso7816_t0_selfcheck_messages(name):
    judge(*play(name, at="mid"))


FAULTS = {                      # fault: (at, what the wire check says, what the timing check says)
    "parity": ("mid", "wire", None), "wrong_byte": ("mid", "the wire carries", None),
    "no_signal": ("mid", "no error signal", None), "no_repeat": ("mid", "was to be repeated", None),
    "slow": ("mid", "wire", "off its place"), "edge": ("mid", None, "off its place"),
    "late_signal": ("late", None, "error signal at"), "long_signal": ("mid", None, "error signal of"),
    "short_gap": ("early", None, "after the last one, not"), "long_gap": ("late", None, "after the last one, not"),
    "early_atr": ("early", None, "CLK cycles after RST rose"), "late_atr": ("late", None, "CLK cycles after RST rose"),
}


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_iso7816_t0_selfcheck_faults(fault):
    """A card that breaks one rule fails, on the recorded edges alone, and at
    the check that is about that rule."""
    at, wire, timing = FAULTS[fault]
    rig, term, sessions = play("err_many", at=at, fault=fault)
    w = wire_of(rig)
    if wire:
        with pytest.raises(AssertionError, match=wire):
            check_wire(w, sessions)
        with pytest.raises(AssertionError):
            check_content(rig, term, sessions)
    if timing:
        with pytest.raises(AssertionError, match=timing):
            check_timing(w)


@pytest.mark.parametrize("fault, says", [("push_pull", "drove I/O high"), ("reset_low", "low while RST is low")])
def test_iso7816_t0_selfcheck_line(fault, says):
    """A card that drives the line high, or pulls it during reset, fails."""
    with pytest.raises(AssertionError, match=says):
        check_content(*play("clean", at="mid", fault=fault))


@pj.need_sigrok()
@pytest.mark.parametrize("name", ["clean", "clean_inv"])
def test_iso7816_t0_selfcheck_sigrok(name, tmp_path):
    rig, _, sessions = play(name, at="late")
    got, bad = sigrok_bytes(tmp_path / "io.vcd", rig, sessions[0].atr[0] == 0x3F, F_STD)
    assert not bad, bad[:5]
    assert got == [b for log in transcript(sessions)[0] for _, b in log]


def test_iso7816_t0_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, term, sessions = play("clean", path=str(null))
    with pytest.raises(AssertionError):
        check_content(rig, term, sessions)
    with pytest.raises(AssertionError):
        check_wire(wire_of(rig), sessions)
    case = rtl_case()
    with pytest.raises(AssertionError):
        case["check"](run_case(case, str(null)))


# ------------------------------------------------------------ the RTL case

def rtl_case(clk_hz=RTL_CLK_HZ):
    """A reset, the two-character ATR 3B 00 and a case 1 command: header in,
    90 00 out. CLK is a quarter of the core clock, at most 5 MHz."""
    f = min(5_000_000, clk_hz / 4)
    a = Apdu(0x00, 0x24, 0xA5, 0x1E, None, None, [[("sw", 0x90, 0x00)]], b"", b"\x90\x00")
    sessions = [Session(b"\x3b\x00", False, [a])]
    term = Terminal(clk_hz, f, sessions, seed=3, gap=(12.0, 12.0))
    # the latest end the sheet allows: ATR, gap to the header, 5 characters,
    # turn-round, SW2 and its 10 etu; then 3000 cycles for the host
    etus = GAP_CARD + 12 + 4 * 12 + GAP_TURN + GAP_CARD + 11.5 + 5 * TOL
    cycles = int(T_START + (420 + ATR_CLK[1] + 4) * term.p + etus * term.etu + 3000)

    try:
        pj.assemble(pj.fw_path(FW), clk_hz, max_words=256)
        max_words = 256
    except (OSError, ValueError):               # past word 255, or a self-check without a firmware
        max_words = 512

    def check(rig):
        w = wire_of(rig)
        check_wire(w, sessions)
        check_timing(w)
        assert list(rig.out[0]) == transcript(sessions)[1], "outbox %s" % bytes(rig.out[0]).hex()

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(host_stream(sessions)), models=[term], cycles=cycles,
                pins={"io": IO, "clk": CLK, "rst": RST}, max_words=max_words, drain=True, check=check)


def run_case(case, path=None):
    rig = pj.Rig(path or pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                 max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    return rig


def test_iso7816_t0_rtl_case():
    case = rtl_case()
    assert case["cycles"] < 200_000 and len(case["inbox"]) <= 16
    case["check"](run_case(case))


def test_iso7816_t0_selfcheck_rtl_case():
    """The RTL case with the reference card, at both ends of the limits."""
    for at in ("early", "late"):
        case = rtl_case()
        rig = pj.Rig.__new__(pj.Rig)
        rig.clk_hz, rig.m = case["clk_hz"], StubMachine(CardModel(case["clk_hz"], case["clk_hz"] / 4, at))
        rig.host_gap, rig.models = 0, list(case["models"])
        rig.feed = {0: collections.deque(case["inbox"]), 1: collections.deque()}
        rig._next_push, rig.out, rig.out_at = {0: 0, 1: 0}, {0: [], 1: []}, {0: [], 1: []}
        rig.trace = [(0, rig.m.pad())]
        rig.run(cycles=case["cycles"])
        case["check"](rig)
