"""Hidden judge of R2-25, `iec1107`: a tariff device (electricity meter) of
IEC 62056-21 / IEC 61107, protocol mode C. TASK.md is what the firmware's
writer has; facts.md holds the sources (KR25.n).

The judge plays the reading head (HHU) on the meter's RX pin, reacting to
what the meter sends. The recording of both pins is then read by `monitor`,
a decoder of the wire written from the standard: it finds the baud rate from
the messages on the wire, as a real line monitor would, and never looks at
what was sent. The expected content comes from the session script.

- fits, decodes (60 and 50 MHz, and sessions with a baud rate change at a
  lower clock), timing, errors, broken copies;
- self-checks with no firmware: the source's worked frames, the judge's own
  meter (SoftMeter) at both ends and in the middle of every limit, faulty
  meters that must fail, and a firmware that only halts.
"""

import bisect
import collections
import math
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/iec1107.s"
TX = 4                      # uio4, meter -> HHU
RX = 11                     # ui3, HHU -> meter
LOW_CLK = 1_536_000         # 80 cycles a bit at 19200 Bd
RTL_CLK_HZ = LOW_CLK
CYC_RTL = 175_000
MAX_WORDS = 512

BAUD = (300, 600, 1200, 2400, 4800, 9600, 19200)       # code 0..6 (KR25.7, 8)
SOH, STX, ETX, EOT, ACK, NAK, CR, LF = 0x01, 0x02, 0x03, 0x04, 0x06, 0x15, 0x0D, 0x0A
CRLF = b"\r\n"
ADDRESS = b"10203"          # the device address of TASK.md

# host interface (TASK.md section 3)
END, BREAK = 0x80, 0x81                       # inbox
EV_GOOD, EV_BAD, EV_REPEAT, EV_READ, EV_PROG = 0x80, 0x81, 0x82, 0xC0, 0xD0      # outbox

# limits (TASK.md section 5)
FIRST_MS = 2.0              # the first request starts this long after reset
TR_WIDTH_MS = 4.0           # tr is n * 10 ms to n * 10 + 4 ms
TT_MS = (1500.0, 2200.0)    # no option message: the readout starts here
N_SYNC, Q_MIN, M_RATE = 0.05, 0.90, 0.002
GAP_UNITS = 4.0             # longest idle time between characters of one message
END_TOL = 0.05              # units: how well the end of the HHU's message is known
TA_MS = 1500.0              # a longer silence ends an unfinished message
REPEAT_MS = 2250.0          # after a readout: NAK until 1500 ms, a new request from 2300 ms


# ---------------------------------------------------------------- characters

def even(v):
    """The parity bit of a 7-bit character: even parity (KR25.3)."""
    return bin(v & 0x7F).count("1") & 1


def bcc(body):
    """ISO 1155 longitudinal parity over the characters after the first SOH
    or STX up to and including ETX (KR25.9, 10)."""
    x = 0
    for b in body:
        x ^= b & 0x7F
    return x


def block(start, body):
    """A framed block: SOH or STX, body, ETX, BCC."""
    b = bytes(body) + bytes([ETX])
    return bytes([start]) + b + bytes([bcc(b)])


def plain(data):
    return [(b & 0x7F, even(b)) for b in data]


def char_edges(v, p, unit, rng=None, dist=0.0, qmin=0.0):
    """[(offset, level), ...] of one character: start bit, 7 data bits least
    significant first, parity, stop bit. Transitions after the start edge are
    displaced by up to dist units, elements kept at qmin units or more."""
    bits = [0] + [(v >> i) & 1 for i in range(7)] + [p, 1]
    out = [(0, 0)]
    last = 0.0
    lv = 0
    for k in range(1, 10):
        if bits[k] == lv:
            continue
        lv = bits[k]
        d = 0.0
        if dist:
            d = rng.uniform(-dist, dist) if dist > 0.2 else rng.choice((-dist, dist, rng.uniform(-dist, dist)))
        pos = max(k + d, last + qmin)
        last = pos
        off = pos * unit
        off = int(math.floor(off)) if d > 0 else int(math.ceil(off)) if d < 0 else int(round(off))
        out.append((off, lv))
    return out


# ---------------------------------------------------------------- the session script

Step = collections.namedtuple("Step", "chars code wait gaps reply rcode window quiet")


class Session:
    """What the HHU sends and what a right meter answers, what the host puts
    into the inbox and what must come out of the outbox."""

    def __init__(self, init, z, n, seed=0, name="", dist=0.07, qmin=0.86, rate=0.0, hhu_ms=20.0):
        self.init, self.z, self.n = init, z, n
        self.name = name
        self.dist, self.qmin, self.rate, self.hhu_ms = dist, qmin, rate, hhu_ms
        self.seed = seed
        self.rng = random.Random("iec1107 %s %d" % (name, seed))
        self.host = [init, z, n]
        self.steps = []
        self.expect = []            # (line, code, ((value, parity ok), ...), window or None)
        self.out = []               # outbox tokens
        self.code = init

    # one HHU message and the meter's answer
    def step(self, chars, code, reply=None, rcode=None, window=None, wait=None, gaps=None, quiet=None):
        if chars:
            self.expect.append((RX, code, tuple((v, p == even(v)) for v, p in chars), None))
        rcode = code if rcode is None else rcode
        if reply is not None:
            window = window or (self.n * 10.0, self.n * 10.0 + TR_WIDTH_MS)
            self.expect.append((TX, rcode, tuple((b, True) for b in reply), window))
        self.steps.append(Step(chars, code, self.hhu_ms if wait is None else wait, gaps or {}, reply,
                               rcode, window, self.n * 10.0 + 30.0 if quiet is None else quiet))

    def request(self, addr=b"", ident=None, damage=None, **kw):
        """/ ? address ! CR LF. With ident (XXX, tail) the meter must answer;
        without it must stay silent."""
        chars = plain(b"/?" + addr + b"!" + CRLF)
        if damage is not None:
            v, p = chars[damage]
            chars[damage] = (v, p ^ 1)
        self.code = self.init
        if ident is None:
            self.step(chars, self.init, **kw)
            return
        xxx, tail = ident
        text = xxx + b"%d" % self.z + tail
        self.host += list(text) + [END]
        self.step(chars, self.init, b"/" + text + CRLF, **kw)

    def option(self, zc, y, content, v=b"0", **kw):
        """ACK V Z Y CR LF and the first answer after it (KR25.13 to 15)."""
        ok = v == b"0"
        prog = ok and y == b"1" and zc in (b"0", b"%d" % self.z)
        read = ok and y == b"0" and zc == b"%d" % self.z
        new = self.z if (prog or read) and zc == b"%d" % self.z else self.init
        self.out.append(("ev", (EV_PROG if prog else EV_READ) | new))
        self.host += list(content) + [END]
        reply = block(SOH, b"P0" + bytes([STX]) + content) if prog else block(STX, content)
        self.step(plain(bytes([ACK]) + v + zc + y + CRLF), self.init, reply, new, **kw)
        self.code = new

    def no_option(self, content):
        self.out.append(("ev", EV_READ | self.init))
        self.host += list(content) + [END]
        self.step([], self.init, block(STX, content), window=TT_MS)

    def repeat(self, content, **kw):
        """NAK after a readout: the block once more (KR25.17)."""
        self.out.append(("ev", EV_REPEAT))
        self.host += list(content) + [END]
        self.step(plain([NAK]), self.code, block(STX, content), **kw)

    def command(self, body, answer=b"", **kw):
        """A good command. answer b"": ACK; bytes: a data or error message;
        None: the meter breaks (wrong password)."""
        msg = block(SOH, body)
        self.out.append(("ok", msg[:-1]))
        if answer is None:
            self.host += [BREAK]
            reply = block(SOH, b"B0")
        else:
            self.host += list(answer) + [END]
            reply = block(STX, answer) if answer else bytes([ACK])
        self.step(plain(msg), self.code, reply, **kw)

    def damaged(self, body, how, **kw):
        """A command with a protocol error: NAK."""
        self.out.append(("bad",))
        self.step(damage(plain(block(SOH, body)), how, self.rng), self.code, bytes([NAK]), **kw)

    def truncated(self, body, keep):
        """The first characters of a command, then nothing: no answer."""
        chars = plain(block(SOH, body))[:keep]
        self.step(chars, self.code, quiet=TA_MS + 150.0)

    def brk(self):
        msg = block(SOH, b"B0")
        self.out.append(("ok", msg[:-1]))
        self.step(plain(msg), self.code)


DAMAGES = ("parity", "data1", "data2", "bcc", "bccparity", "sum", "swap")


def damage(chars, how, rng):
    """A block with an error the parity bits or the BCC show: `parity` (a
    parity bit), `data1` (one data bit), `data2` (two data bits of one
    character: only the BCC shows it), `bcc` (two bits of the BCC), `bccparity`
    (the BCC's parity bit), `sum` (the sum modulo 128 in the BCC's place),
    `swap` (the same bit in two characters: the BCC is right, parity shows it)."""
    c = list(chars)
    ctl = (SOH, STX, ETX, EOT)
    inner = [i for i in range(1, len(c) - 2) if c[i][0] != STX]
    last = len(c) - 1
    if how == "parity":
        i = rng.choice(inner)
        c[i] = (c[i][0], c[i][1] ^ 1)
    elif how in ("data1", "data2"):
        while True:
            i = rng.choice(inner)
            m = sum(1 << b for b in rng.sample(range(7), 1 if how == "data1" else 2))
            if c[i][0] ^ m not in ctl:
                break
        c[i] = (c[i][0] ^ m, c[i][1])
    elif how == "swap":
        while True:
            i, j = rng.sample(inner, 2)
            m = 1 << rng.randrange(7)
            if c[i][0] ^ m not in ctl and c[j][0] ^ m not in ctl:
                break
        for k in (i, j):
            c[k] = (c[k][0] ^ m, c[k][1])
    elif how == "bcc":
        v = c[last][0] ^ sum(1 << b for b in rng.sample(range(7), 2))
        c[last] = (v, even(v))
    elif how == "bccparity":
        c[last] = (c[last][0], c[last][1] ^ 1)
    elif how == "sum":
        v = sum(x for x, _ in c[1:last]) & 0x7F
        if v == c[last][0]:
            v ^= 0x41
        c[last] = (v, even(v))
    else:
        raise ValueError(how)
    return c


# ---------------------------------------------------------------- random content (KR25.20 to 23)

PRINTABLE = bytes(range(0x20, 0x7F))
ID_CHARS = bytes(b for b in PRINTABLE if b not in b"()/!")
VAL_CHARS = bytes(b for b in PRINTABLE if b not in b"()*/!")
IDENT_CHARS = bytes(b for b in PRINTABLE if b not in b"/!")


def pick(rng, chars, n):
    return bytes(rng.choice(chars) for _ in range(n))


def dataset(rng, vmax=32):
    unit = b"*" + pick(rng, VAL_CHARS, rng.randrange(1, 17)) if rng.random() < 0.5 else b""
    return b"%s(%s%s)" % (pick(rng, ID_CHARS, rng.randrange(1, 17)),
                          pick(rng, VAL_CHARS, rng.randrange(0, vmax + 1)), unit)


def readout(rng, size):
    """A data block of about `size` characters: lines of at most 78, then the
    end `! CR LF`."""
    out = b""
    while len(out) + 3 < size:
        line = dataset(rng)
        while rng.random() < 0.3:
            more = dataset(rng)
            if len(line + more) <= 76:
                line += more
        out += line + CRLF
    return out + b"!" + CRLF


def ident(rng, fast, size=None):
    """(XXX, tail): three letters of the manufacturer, the third in lower
    case for a fast device, and 0 to 16 characters."""
    x = pick(rng, b"ABCDEFGHIJKLMNOPQRSTUVWXYZ", 3)
    if fast:
        x = x[:2] + x[2:].lower()
    return x, pick(rng, IDENT_CHARS, rng.randrange(0, 17) if size is None else size)


# the worked session of the EM4TII+ manual, 4.2.9 (KR25.26)
LEM_READOUT = CRLF.join([
    b"1-0:1.8.0*255(000021363.4*kWh)", b"1-0:2.8.0*255(000023003.4*kWh)",
    b"1-0:3.8.0*255(000011706.6*kvarh)", b"1-0:4.8.0*255(000023727.3*kvarh)",
    b"0-0:F.F.0*255(00000000)", b"1-0:0.0.1*255()", b"1-0:0.2.0*255(12300000)",
    b"1-0:0.9.1*255(092925)", b"1-0:0.9.2*255(211207)", b"0-0:C.1.0*255(11268799)",
    b"0-0:C.72.1*255()", b"0-0:C.72.2*255()", b"1-0:0.8.4*255(5*min)",
    b"1-0:0.3.0*255(6.00*Imp/kWh)", b"1-0:0.2.1*1(21090343)", b"1-0:0.2.1*50(21090343)",
    b"0-0:C.90.2*255(574C16C9)", b"1-0:C.1.9*255(LU_LE_8251202100021)", b"!"]) + CRLF
LEM_FRAMES = [      # (first character, body, printed BCC)
    (SOH, b"B0", b"q"), (SOH, b"P0\x02()", b"`"), (SOH, b"P1\x02(00000000)", b"a"),
    (SOH, b"R5\x020.9.1()", b"_"), (STX, b"0.9.1(093153)", b"7"), (SOH, b"R5\x020.9.2()", b"\\"),
    (STX, b"0.9.2(211207)", b">"),
    (SOH, b"W5\x021-0:0.9.129*255(2112070933054922)(00000000)", b"X"),
    (SOH, b"R5\x02P.01(2112030920;2112031140)", b","), (SOH, b"R5\x020:1.8.0()", b"T"),
    (STX, b"0:1.8.0(001623154.7*kWh)", b"`"), (STX, LEM_READOUT, b"\x1c")]


# ---------------------------------------------------------------- live players

class Player:
    """A line model written as a generator that yields the cycle it next
    wants to run in. It uses only rig.cycle, rig.level and rig.set_ext."""

    def __init__(self, clk_hz):
        self.clk = clk_hz
        self.wake = -1
        self.gen = None
        self.done = False

    def __call__(self, rig):
        if rig.cycle < self.wake:
            return
        if self.gen is None:
            self.gen = self.play(rig)
        while self.wake <= rig.cycle:
            try:
                self.wake = next(self.gen)
            except StopIteration:
                self.done = True
                self.wake = float("inf")

    def ms(self, ms):
        return ms * self.clk / 1000.0

    def unit(self, code):
        return self.clk / BAUD[code]

    def recv(self, rig, pin, code, deadline=None):
        """One character: (value, parity ok, start cycle), or None when no
        start edge came until the deadline."""
        u = self.unit(code)
        step = max(1, int(u / 40))
        while rig.level(pin):
            if deadline is not None and rig.cycle > deadline:
                return None
            yield rig.cycle + step
        c0 = rig.cycle - step / 2.0
        bits = []
        for k in range(1, 10):
            yield int(c0 + (k + 0.5) * u)
            bits.append(rig.level(pin))
        v = sum(b << i for i, b in enumerate(bits[:7]))
        return v, bits[7] == even(v) and bits[8] == 1, c0

    def send(self, rig, put, v, p, unit, rng=None, dist=0.0, qmin=0.0, length=10.0):
        """One character starting now; returns when the next may start."""
        c0 = rig.cycle
        for off, lv in char_edges(v, p, unit, rng, dist, qmin):
            yield c0 + off
            put(lv)
        yield c0 + int(round(length * unit))


class HHU(Player):
    """The reading head. It sends each step's message, waits for the meter's
    answer and goes on; it stops at the first answer that does not come."""

    def __init__(self, sess, clk_hz):
        Player.__init__(self, clk_hz)
        self.s = sess
        self.fail = None

    def play(self, rig):
        s = self.s
        rng = random.Random("hhu %d" % s.seed)

        def put(v):
            rig.set_ext(RX, v)
        put(1)
        last = self.ms(FIRST_MS) - self.ms(s.steps[0].wait)
        for i, st in enumerate(s.steps):
            if st.chars:
                u = self.unit(st.code) * (1 + s.rate)
                yield max(rig.cycle, int(math.ceil(last + self.ms(st.wait))))
                for k, (v, p) in enumerate(st.chars):
                    yield from self.send(rig, put, v, p, u, rng, s.dist, s.qmin)
                    last = rig.cycle
                    if k in st.gaps:
                        yield int(last + self.ms(st.gaps[k]))
            if st.reply is None:
                last += self.ms(st.quiet)
                yield int(last)
                continue
            lim = last + self.ms(st.window[1] + 40)
            end = yield from self.reply(rig, st.rcode, lim)
            if end is None:
                self.fail = "step %d of %d: no whole answer from the meter at %d Bd (HHU sent %r)" % (
                    i + 1, len(s.steps), BAUD[st.rcode], bytes(v for v, _ in st.chars))
                return
            last = end
        yield int(last + self.ms(5))

    def reply(self, rig, code, lim):
        """The end of the meter's answer: a line up to LF, a block up to the
        character after ETX, or one character. None: it stopped short."""
        u = self.unit(code)
        first = prev = None
        while True:
            ch = yield from self.recv(rig, TX, code, lim)
            if ch is None:
                return None
            v, _, c0 = ch
            lim = c0 + 25 * u
            first = v if first is None else first
            if (first == ord("/") and v == LF) or (first in (SOH, STX) and prev == ETX) or \
                    first not in (ord("/"), SOH, STX):
                return c0 + 10 * u
            prev = v


class SoftMeter(Player):
    """A meter in Python, on FakeRig only: the self-checks' right device, with
    its timing set anywhere in the limits, and faulty ones (`flaw`)."""

    def __init__(self, clk_hz, tr=0.5, tt=0.5, dist=0.0, rate=0.0, gap=0.0, flaw=None):
        Player.__init__(self, clk_hz)
        self.tr, self.tt, self.dist, self.rate, self.gap, self.flaw = tr, tt, dist, rate, gap, flaw
        self.rng = random.Random(7)

    def text(self, rig):
        out = []
        while rig.inq[0] < 0x80:
            out.append(rig.inq.popleft())
        return bytes(out), rig.inq.popleft()

    def reply(self, rig, data, code, end, n):
        f = self.flaw
        u = self.unit(code) * (1 + self.rate)
        lo, wid = n * 10.0, TR_WIDTH_MS
        t = self.ms(lo + self.tr * wid)
        if f == "fast20" and n > 2:
            t = self.ms(20 + self.tr * wid)
        yield max(rig.cycle, int(math.ceil(end + t)))
        for i, b in enumerate(data):
            p = even(b) ^ (1 if f == "oddtx" else 0)
            yield from self.send(rig, rig.put, b, p, u, self.rng, self.dist, 1 - 2 * self.dist if self.dist else 0,
                                 10.0 + (self.gap if i + 1 < len(data) else 0))
        return rig.cycle

    def frame(self, start, body):
        b = bytearray(block(start, body))
        if self.flaw == "sumtx":
            b[-1] = sum(b[1:-1]) & 0x7F
        elif self.flaw == "stxbcc":
            b[-1] ^= start
        return bytes(b)

    def match(self, addr):
        if self.flaw == "anyaddr":
            return True
        if self.flaw == "zeros":
            return addr in (b"", ADDRESS)
        return addr == b"" or addr.lstrip(b"0") == ADDRESS

    def play(self, rig):
        f = self.flaw
        rig.put(1)
        init, z, n = (rig.inq.popleft() for _ in range(3))
        while True:
            # sign-on
            buf, good = b"", True
            while True:
                v, ok, c0 = yield from self.recv(rig, RX, init)
                if v == ord("/"):
                    buf, good = b"", True
                buf += bytes([v])
                good = good and (ok or f == "noparity")
                if v == LF:
                    break
            if not (good and buf[:2] == b"/?" and buf[-3:] == b"!\r\n" and self.match(buf[2:-3])):
                continue
            end = c0 + 10 * self.unit(init)
            text, _ = self.text(rig)
            end = yield from self.reply(rig, b"/" + text + CRLF, init, end, n)
            # option
            tt = TT_MS[0] + 1 + self.tt * (TT_MS[1] - TT_MS[0] - 2)
            tt = 1300 if f == "tt" else tt
            ch = yield from self.recv(rig, RX, init, end + self.ms(tt))
            code, prog = init, False
            if ch is None:
                end = end + self.ms(tt - n * 10.0 - self.tr * TR_WIDTH_MS)
            else:
                msg = bytes([ch[0]])
                while msg[-1] != LF:
                    v, ok, c0 = yield from self.recv(rig, RX, init)
                    msg += bytes([v])
                end = c0 + 10 * self.unit(init)
                if len(msg) < 6:
                    continue
                same = msg[2] == ord("0") + z
                prog = msg[1] == 0x30 and msg[3] == 0x31 and (same or msg[2] == 0x30)
                if same and (prog or msg[1:4:2] == b"00"):
                    code = z
                if f == "always_z":
                    code = z
                if f == "never_z":
                    code = init
                if f == "reserved" and same:
                    code = z
            rig.push((EV_PROG if prog else EV_READ) | code)
            content, _ = self.text(rig)
            if not prog:
                while True:
                    end = yield from self.reply(rig, self.frame(STX, content), code, end, n)
                    ch = yield from self.recv(rig, RX, code, end + self.ms(1700))
                    if ch is None or f == "norepeat":
                        break
                    if ch[0] == NAK:
                        rig.push(EV_REPEAT)
                        content, _ = self.text(rig)
                        end = ch[2] + 10 * self.unit(code)
                continue
            end = yield from self.reply(rig, self.frame(SOH, b"P0\x02" + content), code, end, n)
            while True:
                body, good, x, prev = b"", True, 0, None
                while True:
                    v, ok, c0 = yield from self.recv(rig, RX, code)
                    if v == SOH and prev != ETX and not (body and f == "noresync"):
                        body, good, x = b"\x01", ok, 0
                        rig.push(v)
                    elif body and prev == ETX:
                        good = good and (ok or f == "noparity")
                        want = sum(body[1:]) & 0x7F if f == "sumrx" else x
                        good = good and (v == want or f == "nobcc")
                        break
                    elif body:
                        good = good and (ok or f == "noparity")
                        body += bytes([v])
                        x ^= v
                        rig.push(v)
                    prev = v
                end = c0 + 10 * self.unit(code)
                if not good:
                    rig.push(EV_BAD)
                    if f == "silentbad":
                        continue
                    end = yield from self.reply(rig, bytes([ACK if f == "ackbad" else NAK]), code, end, n)
                    continue
                rig.push(EV_GOOD)
                if body[1:3] == b"B0":
                    if f == "ackbreak":
                        yield from self.reply(rig, bytes([ACK]), code, end, n)
                    break
                ans, how = self.text(rig)
                if how == BREAK:
                    yield from self.reply(rig, self.frame(SOH, b"B0"), code, end, n)
                    break
                data = self.frame(STX, ans) if ans else bytes([ACK])
                end = yield from self.reply(rig, data, code, end, n)


class FakeRig:
    """Rig's interface without a chip: two players on two wires, jumping from
    event to event."""

    vcd = pj.Rig.vcd

    def __init__(self, clk_hz, sess, meter):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.lv = {TX: 1, RX: 1}
        self.log = {TX: [(0, 1)], RX: [(0, 1)]}
        self.inq = collections.deque(sess.host)
        self.out = {0: [], 1: []}
        self.meter, self.hhu = meter, HHU(sess, clk_hz)
        self.m = self

    def level(self, pin):
        return self.lv[pin]

    def _set(self, pin, v):
        if self.lv[pin] != v:
            self.lv[pin] = v
            self.log[pin].append((self.cycle, v))

    def set_ext(self, pin, v):
        self._set(pin, 1 if v else 0)

    def put(self, v):
        self._set(TX, v)

    def push(self, b):
        self.out[0].append(b)

    def edges(self, pin):
        return list(self.log[pin])

    def run(self):
        while not self.hhu.done:
            self.meter(self)
            self.hhu(self)
            self.cycle = int(max(self.cycle + 1, min(self.meter.wake, self.hhu.wake if not self.hhu.done else 0)))
        return self


# ---------------------------------------------------------------- the wire decoder

Char = collections.namedtuple("Char", "start v ok")
Msg = collections.namedtuple("Msg", "line code chars start end whole")


class Line:
    """The characters of one pin, from its edges alone."""

    def __init__(self, edges):
        self.c = [c for c, _ in edges]
        self.v = [v for _, v in edges]

    def level(self, c):
        i = bisect.bisect_right(self.c, c) - 1
        return self.v[max(i, 0)]

    def next(self, t, unit):
        """The first character whose start edge is at t or later. The entry at
        cycle 0 is the level the recording begins with, not an edge: a new Rig
        shows RX low there until the HHU model first runs."""
        i = max(1, bisect.bisect_left(self.c, t))
        while i < len(self.c) and self.v[i] != 0:
            i += 1
        if i >= len(self.c):
            return None
        c0 = self.c[i]
        b = [self.level(c0 + (k + 0.5) * unit) for k in range(10)]
        v = sum(x << k for k, x in enumerate(b[1:8]))
        return Char(c0, v, b[0] == 0 and b[8] == even(v) and b[9] == 1)


def monitor(rx, tx, clk, init):
    """[Msg, ...]: every message on the two lines, in order. The rate is the
    initial one until an option message that repeats the Z of the meter's
    identification selects it (KR25.13, 14), and again after a break (KR25.16)
    or when a readout is not followed by a repeat request in time."""
    lines = {RX: Line(rx), TX: Line(tx)}
    t = {RX: 0.0, TX: 0.0}
    code, zc, reset_at = init, None, None
    msgs = []

    def peek(cd):
        u = clk / BAUD[cd]
        a, b = lines[RX].next(t[RX], u), lines[TX].next(t[TX], u)
        if a is None or (b is not None and b.start < a.start):
            return TX, b
        return RX, a

    while True:
        line, ch = peek(code)
        if ch is None:
            return msgs
        if reset_at is not None and ch.start > reset_at:
            code, reset_at = init, None
            line, ch = peek(code)
        u = clk / BAUD[code]
        chars, whole = [], False
        first = ch.v
        while True:
            chars.append(ch)
            t[line] = ch.start + 9.5 * u
            if (first == ord("/") or (first == ACK and line == RX)) and ch.v == LF:
                whole = True
            elif first in (SOH, STX):
                whole = len(chars) > 1 and chars[-2].v == ETX
            elif first not in (ord("/"), ACK) or (first == ACK and line == TX):
                whole = True
            if whole:
                break
            l2, nx = peek(code)
            if nx is None or l2 != line or nx.start > ch.start + 10 * u + TA_MS * clk / 1000.0 or \
                    (nx.v == SOH and first in (SOH, STX) and ch.v != ETX):
                break
            ch = nx
        m = Msg(line, code, tuple(chars), chars[0].start, chars[-1].start + 10 * u, whole)
        msgs.append(m)
        vals = bytes(c.v for c in chars)
        if line == TX and first == ord("/"):
            zc = vals[4:5]
        elif line == RX and first == ACK and whole and len(vals) == 6:
            if vals[1:2] == b"0" and vals[2:3] == zc and vals[3:4] in (b"0", b"1"):
                code = int(zc)
        elif line == TX and first == STX and whole and vals[-5:-2] == b"!\r\n":
            reset_at = m.end + REPEAT_MS * clk / 1000.0
        elif vals[:4] == bytes([SOH]) + b"B0" + bytes([ETX]) and whole and all(c.ok for c in chars) \
                and vals[4] == bcc(vals[1:4]):
            code, reset_at = init, None
        if not (line == TX and first == STX):
            reset_at = None


def outbox(out):
    """The outbox stream as tokens; the characters of a block with no status
    (its message was never finished) are dropped at the next SOH."""
    toks, buf = [], None
    for b in out:
        if b == SOH:
            buf = [b]
        elif b < 0x80:
            if buf is None:
                toks.append(("stray", b))
            else:
                buf.append(b)
        elif b == EV_GOOD:
            toks.append(("ok", bytes(buf or [])))
            buf = None
        elif b == EV_BAD:
            toks.append(("bad",))
            buf = None
        else:
            toks.append(("ev", b))
    return toks


# ---------------------------------------------------------------- the checks

def show(line, code, chars):
    return "%s at %d Bd: %r%s" % ("meter" if line == TX else "HHU", BAUD[code], bytes(v for v, _ in chars),
                                  "" if all(ok for _, ok in chars) else " (parity or stop bit wrong)")


def content_problems(msgs, sess, out=None):
    """The decoded recording against the session script, and the outbox."""
    bad = []
    got = [(m.line, m.code, tuple((c.v, c.ok) for c in m.chars)) for m in msgs]
    want = [e[:3] for e in sess.expect]
    for i in range(max(len(got), len(want))):
        g = got[i] if i < len(got) else None
        w = want[i] if i < len(want) else None
        if g != w:
            bad.append("message %d: expected %s; on the wire %s" % (
                i + 1, show(*w) if w else "nothing more", show(*g) if g else "nothing"))
            break
    for m in msgs:
        v = [c.v for c in m.chars]
        if m.line == TX and v[0] in (SOH, STX) and not (m.whole and v[-1] == bcc(v[1:-1])):
            bad.append("the meter's block %r: BCC wrong or missing" % bytes(v))
    for a, b in zip(msgs, msgs[1:]):
        if a.line != b.line and b.start < a.end - 1:
            bad.append("the meter and the HHU send at the same time near cycle %d" % b.start)
    if out is not None:
        toks = outbox(out)
        if toks != sess.out:
            k = next((i for i, (a, b) in enumerate(zip(toks, sess.out)) if a != b), min(len(toks), len(sess.out)))
            bad.append("outbox entry %d: expected %r, got %r" % (k + 1, sess.out[k:k + 1], toks[k:k + 1]))
    return bad


def timing_problems(msgs, sess, edges, clk):
    """The meter's edges and pauses against TASK.md section 5. One cycle of
    rounding is allowed on an edge."""
    bad = []
    pos = [c for c, _ in edges]
    fit = collections.defaultdict(list)
    for m in msgs:
        if m.line != TX:
            continue
        u = clk / BAUD[m.code]
        for i, ch in enumerate(m.chars):
            a = bisect.bisect_left(pos, ch.start)
            stop = m.chars[i + 1].start if i + 1 < len(m.chars) else ch.start + 9.95 * u
            offs = [c - ch.start for c in pos[a:bisect.bisect_left(pos, stop)]]
            offs = [o for o in offs if o < 9.95 * u]
            for o in offs[1:]:
                k = round(o / u)
                fit[m.code].append((k, o - k * u))
                if abs(o - k * u) > (N_SYNC + k * M_RATE) * u + 1:
                    bad.append("edge %.3f units after the start edge at cycle %d" % (o / u, ch.start))
            for x, y in zip(offs, offs[1:]):
                if y - x < Q_MIN * u - 1:
                    bad.append("an element of %.3f units in the character at %d" % ((y - x) / u, ch.start))
            if i + 1 < len(m.chars):
                n = m.chars[i + 1].start - ch.start
                if n - offs[-1] < Q_MIN * u - 1 or n < (9 + Q_MIN) * u - 1:
                    bad.append("the character at %d is %.3f units long" % (ch.start, n / u))
                if n > (10 + GAP_UNITS) * u + 1:
                    bad.append("%.2f units idle after the character at %d" % (n / u - 10, ch.start))
    for code, pts in fit.items():
        u = clk / BAUD[code]
        km = sum(k for k, _ in pts) / len(pts)
        dm = sum(d for _, d in pts) / len(pts)
        sxx = sum((k - km) ** 2 for k, _ in pts)
        if len(pts) < 8 or not sxx:
            continue
        b = sum((k - km) * (d - dm) for k, d in pts) / sxx
        res = sum((d - dm - b * (k - km)) ** 2 for k, d in pts) / (len(pts) - 2)
        err = 3 * math.sqrt(res / sxx)                # the measurement's own spread
        if abs(b) > M_RATE * u + err + 1 / 9.0:       # one cycle of rounding over a character
            bad.append("the meter's rate is off by %.2f %% at %d Bd" % (-100 * b / u, BAUD[code]))
    if len(msgs) != len(sess.expect):
        bad.append("%d messages on the wire, %d expected: pauses not checked" % (len(msgs), len(sess.expect)))
        return bad
    for i, (m, e) in enumerate(zip(msgs, sess.expect)):
        if m.line != TX:
            continue
        lo, hi = e[3]
        gap = (m.start - msgs[i - 1].end) * 1000.0 / clk
        tol = END_TOL * 1000.0 / BAUD[msgs[i - 1].code]
        if gap < lo - tol or gap > hi + tol:
            bad.append("the meter's message %d starts after %.3f ms, not %g to %g ms" % (i + 1, gap, lo, hi))
    return bad


def sigrok_problems(msgs, edges, clk, path):
    """The same characters from sigrok's uart decoder: the meter's messages
    of one rate, cut out of the recording and set close together."""
    bad = []
    pos = [c for c, _ in edges]
    for code in sorted({m.code for m in msgs if m.line == TX}):
        u = clk / BAUD[code]
        at, new, want = int(5 * u), [(0, 1)], []
        for m in msgs:
            if m.line != TX or m.code != code:
                continue
            a, b = bisect.bisect_left(pos, m.start), bisect.bisect_left(pos, m.end - 0.05 * u)
            new += [(c - int(m.start) + at, v) for c, v in edges[a:b]]
            at += int(m.end - m.start + 5 * u)
            want += [c.v for c in m.chars]
        anns = pj.decode(pj.write_vcd(path, clk, {"tx": new}, at),
                         ["uart:rx=tx:baudrate=%d:data_bits=7:parity=even" % BAUD[code]])
        got = [int(x, 16) for x in pj.texts(anns, "RX data") if len(x) == 2]
        if got != want:
            bad.append("sigrok reads %r at %d Bd, not %r" % (bytes(got), BAUD[code], bytes(want)))
        wrong = [a for a in anns if "arning" in a.row or "rror" in a.text or "err" in a.row]
        if wrong:
            bad.append("sigrok: %r" % (wrong[:3],))
    return bad


# ---------------------------------------------------------------- sessions

def fast_readout(seed, margin=False):
    """One readout at 19200 Bd throughout, the EM920's setting (KR25.8). With
    margin, the HHU's edges are displaced by up to 40 % of a unit (KR25.5)."""
    s = Session(6, 6, 2, seed, "fast_readout", **(dict(dist=0.40, qmin=0.30) if margin else dict(rate=0.002)))
    r = s.rng
    s.request(b"000" + ADDRESS, ident(r, True, 6))
    s.option(b"6", b"0", readout(r, 60))
    return s


def fast_prog(seed):
    """A programming session at 19200 Bd: a damaged command, the same command
    whole, a break."""
    s = Session(6, 6, 2, seed, "fast_prog", rate=-0.002)
    r = s.rng
    s.request(b"", ident(r, True, 3))
    s.option(b"6", b"1", b"()")
    body = b"R1\x02" + dataset(r, 8)
    s.damaged(body, "data2")
    s.command(body, dataset(r, 12))
    s.brk()
    return s


def slow_readout(seed):
    """300 Bd, then 19200: requests to other addresses, an upper-case
    identification with 200 ms, a long block, a repeat."""
    s = Session(0, 6, 20, seed, "slow_readout", rate=0.002)
    r = s.rng
    s.request(b"1020")
    s.request(b"000010203", ident(r, False, 16))
    s.option(b"6", b"0", LEM_READOUT, wait=300)
    s.repeat(LEM_READOUT + readout(r, 300), wait=1450)
    return s


def address_session(seed):
    """Requests that are not for this meter get no answer; leading zeros do
    not count; an empty readout."""
    s = Session(5, 5, 3, seed, "address", rate=-0.002)
    r = s.rng
    for a in (b"1020", b"102030", b"10204", b"0", b"00000", b"1", b"20203", b"10203 ", b"a10203", b" 10203",
              b"1020300", b"SAT", pick(r, b"0123456789ABCxyz ", 32), b"1" + ADDRESS, b"100203"):
        s.request(a)
    s.request(b"0" * 27 + ADDRESS, ident(r, True, 0))
    s.option(b"5", b"1", b"()")
    s.brk()
    s.request(ADDRESS, ident(r, True, 16))
    s.option(b"5", b"0", b"!" + CRLF)
    return s


def prog_session(init, z, seed, count=3, zc=None, n=2, tail=None):
    """A programming session with random commands and all kinds of answer."""
    s = Session(init, z, n, seed, "prog%d%d" % (init, z), rate=(0.002, -0.002, 0.0)[seed % 3])
    r = s.rng
    s.request(r.choice((b"", ADDRESS, b"0" + ADDRESS)), ident(r, n < 20, tail))
    s.option(zc or b"%d" % z, b"1", b"(%s)" % pick(r, VAL_CHARS, r.randrange(0, 17)))
    s.command(b"P1\x02(%s)" % pick(r, VAL_CHARS, r.randrange(1, 9)))
    for k in range(count):
        kind = k % 4
        if kind == 0:
            s.command(b"R1\x02" + dataset(r), dataset(r, 32))
        elif kind == 1:
            s.command(b"W1\x02" + dataset(r, 128 if count > 3 else 32))
        elif kind == 2:
            s.command(b"R1\x02" + dataset(r), b"(ER%02d)" % r.randrange(100))
        else:
            s.command(b"R%d\x02" % r.randrange(1, 3) + dataset(r), dataset(r, 128) + dataset(r, 128))
    s.brk()
    return s


def option_session(which, seed):
    """Option messages that do not select the offered rate, or the mode."""
    init, z = (2 if which == "none" else 4, 6)
    s = Session(init, z, 2, seed, "option" + which)
    r = s.rng
    if which == "zero":                           # rate refused: programming at the initial rate
        s.request(b"", ident(r, True))
        s.option(b"0", b"1", b"(%s)" % pick(r, VAL_CHARS, 5))
        s.command(b"P1\x02(1)")
        s.command(b"R1\x02" + dataset(r), dataset(r))
        s.brk()
        s.request(b"", ident(r, True))            # and the next session may accept it
        s.option(b"6", b"1", b"()")
        s.command(b"P1\x02(2)", None)             # wrong password: the meter breaks
        s.request(b"", ident(r, True))
        s.option(b"0", b"0", readout(r, 60))      # readout at the initial rate
    elif which == "other":                        # a Z that was not offered: readout, initial rate
        s.request(b"", ident(r, True))
        s.option(b"5", b"1", readout(r, 60))
        s.repeat(readout(r, 30))
        s.request(b"", ident(r, True), wait=2300)
        s.option(b"6", b"%d" % r.randrange(2, 6), readout(r, 60))          # reserved Y
    else:                                         # no option message at all
        s.request(b"", ident(r, True))
        s.option(b"6", b"1", b"()", wait=1480)    # begun in time, whole after 1500 ms
        s.brk()
        s.request(b"", ident(r, True))
        s.no_option(readout(r, 60))
    return s


def window_session(n, seed):
    s = Session(5, 6, n, seed, "window%d" % n)
    r = s.rng
    s.request(b"", ident(r, n < 20))
    if n > 100:                                   # close to the longest answer time, 1500 ms
        s.option(b"6", b"0", readout(r, 40))
        return s
    s.option(b"6", b"1", b"()")
    s.command(b"P1\x02(12345678)")
    s.damaged(b"R1\x021.8.0()", "bcc")
    s.command(b"R1\x021.8.0()", b"(%s)" % pick(r, VAL_CHARS, 20), gaps={4: 1400.0} if n == 2 else None)
    s.brk()
    return s


def error_session(kinds, seed):
    s = Session(3, 6, 2, seed, "error")
    r = s.rng
    s.request(ADDRESS, damage=r.randrange(1, 8))          # a parity error: no answer
    s.request(ADDRESS, ident(r, True))
    s.option(b"6", b"1", b"()")
    s.damaged(b"P1\x02(00000000)", kinds[0])
    s.command(b"P1\x02(00000000)")
    for how in kinds:
        body = r.choice((b"R1\x02", b"W1\x02")) + dataset(r)
        s.damaged(body, how)
        s.command(body, r.choice((b"", dataset(r))))
    s.damaged(b"B0", "data2" if seed % 2 else "bcc")      # a damaged break ends nothing
    s.command(b"R1\x02" + dataset(r), dataset(r))
    s.brk()
    s.request(b"", ident(r, True))                        # and the good one does
    s.option(b"6", b"1", b"()")
    s.brk()
    return s


def truncated_session(seed):
    s = Session(6, 6, 2, seed, "truncated")
    r = s.rng
    s.request(b"", ident(r, True, 2))
    s.option(b"6", b"1", b"()")
    body = b"W1\x02" + dataset(r)
    s.truncated(body, r.randrange(3, len(body)))
    s.command(body)
    s.brk()
    return s


RATE_PAIRS = ((0, 6), (1, 5), (2, 4), (3, 3), (4, 2), (5, 1), (6, 0))


def rate_session(init, z):
    return prog_session(init, z, 10 + init, count=(1, 1, 2, 3, 4, 5, 5)[min(init, z) if z < init else z],
                        tail=4 if init == 0 else None)


# ---------------------------------------------------------------- running

def run_ms(sess):
    """An upper bound of the session's length."""
    t = FIRST_MS + 10
    for st in sess.steps:
        t += len(st.chars) * 10.1 * 1000 / BAUD[st.code] + st.wait + sum(st.gaps.values())
        t += st.quiet if st.reply is None else st.window[1] + 45 + len(st.reply) * 21000.0 / BAUD[st.rcode]
    return t


def run_fw(sess, clk_hz, path=None):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)
    rig.set_ext(RX, 1)
    rig.trace[0] = (0, rig.m.pad())
    hhu = rig.add(HHU(sess, clk_hz))
    rig.send(sess.host)
    end = int(run_ms(sess) * clk_hz / 1000)
    while not hhu.done and rig.cycle < end:
        rig.run(cycles=4000)
    rig.hhu = hhu
    return rig


def analyse(rig, sess):
    return monitor(rig.edges(RX), rig.edges(TX), rig.clk_hz, sess.init)


def judge_content(rig, sess):
    bad = content_problems(analyse(rig, sess), sess, rig.out[0])
    fail = getattr(rig, "hhu", None) and rig.hhu.fail
    assert not bad and not fail, "\n".join(bad[:4] + ([fail] if fail else []))


def judge_timing(rig, sess):
    bad = timing_problems(analyse(rig, sess), sess, rig.edges(TX), rig.clk_hz)
    assert not bad, "%d timing problems:\n%s" % (len(bad), "\n".join(bad[:6]))


# ---------------------------------------------------------------- tests of the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_iec1107_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    faults = [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not faults, "\n".join(faults)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("make", (fast_readout, fast_prog))
def test_iec1107_decodes(make, clk_hz):
    sess = make(1 if clk_hz == pj.CLOCKS[0] else 2)
    judge_content(run_fw(sess, clk_hz), sess)


@pytest.mark.parametrize("init,z", RATE_PAIRS)
def test_iec1107_decodes_rates(init, z):
    """Every initial rate and every offered rate, at the low clock."""
    sess = rate_session(init, z)
    judge_content(run_fw(sess, LOW_CLK), sess)


def test_iec1107_decodes_long():
    sess = slow_readout(3)
    judge_content(run_fw(sess, LOW_CLK), sess)


def test_iec1107_decodes_address():
    sess = address_session(4)
    judge_content(run_fw(sess, LOW_CLK), sess)


@pytest.mark.parametrize("which", ("zero", "other", "none"))
def test_iec1107_decodes_option(which):
    sess = option_session(which, 5)
    rig = run_fw(sess, LOW_CLK)
    judge_content(rig, sess)
    judge_timing(rig, sess)


@pj.need_sigrok()
def test_iec1107_decodes_sigrok(tmp_path):
    """The character layer once more, by sigrok's uart decoder."""
    sess = prog_session(3, 6, 6, count=5)
    rig = run_fw(sess, LOW_CLK)
    judge_content(rig, sess)
    bad = sigrok_problems(analyse(rig, sess), rig.edges(TX), rig.clk_hz, tmp_path / "s.vcd")
    assert not bad, "\n".join(bad)


def test_iec1107_timing():
    """The meter's edges and pauses at 60 MHz, with an HHU at the limit a
    receiver must stand."""
    sess = fast_readout(7, margin=True)
    rig = run_fw(sess, pj.CLOCKS[0])
    judge_content(rig, sess)
    judge_timing(rig, sess)


@pytest.mark.parametrize("n", (2, 20, 149))
def test_iec1107_timing_reaction(n):
    sess = window_session(n, 8)
    rig = run_fw(sess, LOW_CLK)
    judge_content(rig, sess)
    judge_timing(rig, sess)


@pytest.mark.parametrize("part", (0, 1))
def test_iec1107_errors(part):
    sess = error_session(DAMAGES[:4] if part == 0 else DAMAGES[4:], 20 + part)
    judge_content(run_fw(sess, LOW_CLK), sess)


def test_iec1107_errors_truncated():
    sess = truncated_session(9)
    judge_content(run_fw(sess, LOW_CLK), sess)


# ---------------------------------------------------------------- broken copies

def shift(edges, c0, c1, d):
    """The edges in [c0, c1) moved by d cycles."""
    return sorted((c + d if c0 <= c < c1 else c, v) for c, v in edges)


def broken_copies(rig, sess):
    """[(name, 'content' or 'timing', TX edges), ...]: each wrong for any
    firmware TASK.md allows. Every edit is placed from a character's own
    start edge and the limit itself, not from where the firmware put the
    edge it moves."""
    clk = rig.clk_hz
    e = rig.edges(TX)
    pos = [c for c, _ in e]
    msgs = monitor(rig.edges(RX), e, clk, sess.init)
    tx = [(i, m) for i, m in enumerate(msgs) if m.line == TX]
    blk = next(m for _, m in tx if m.chars[0].v == STX)
    ack = next(m for _, m in tx if m.chars[0].v == ACK)
    nak = next(m for _, m in tx if m.chars[0].v == NAK)
    out = []

    def flip(m, i, ks, src=e):
        u = clk / BAUD[m.code]
        for k in ks:
            c = m.chars[i].start
            src = pj.invert(src, int(c + (k + 0.1) * u), int(c + (k + 0.9) * u))
        return src
    mid = len(blk.chars) // 2
    out.append(("one data bit", "content", flip(blk, mid, (3,))))
    out.append(("two data bits, parity right", "content", flip(blk, mid, (2, 5))))
    out.append(("the parity bit", "content", flip(blk, mid, (8,))))
    out.append(("two bits of the BCC", "content", flip(blk, len(blk.chars) - 1, (1, 4))))
    out.append(("a stop bit low", "content", flip(blk, mid, (9,))))
    # ACK (0000110, parity 0) and NAK (0010101, parity 1) differ in bits 0, 1, 4 and parity
    out.append(("ACK turned into NAK", "content", flip(ack, 0, (1, 2, 5, 8))))
    out.append(("NAK turned into ACK", "content", flip(nak, 0, (1, 2, 5, 8))))
    out.append(("NAK missing", "content", [x for x in e if not nak.start <= x[0] < nak.end]))
    ms = clk / 1000.0
    for name, side in (("too early", 0), ("too late", 1)):
        i, m = tx[2]
        lim = sess.expect[i][3][side] + (-0.5, 0.5)[side]
        d = int(msgs[i - 1].end + lim * ms - m.start)
        out.append(("an answer 0.5 ms " + name, "timing", shift(e, m.start, m.end, d)))
    # one edge 0.09 units after its nominal place
    u = clk / BAUD[blk.code]
    for sgn, name in ((1, "late"), (-1, "early")):
        c0 = blk.chars[mid].start
        j = next(j for j in range(bisect.bisect_right(pos, c0), len(pos)))
        k = round((pos[j] - c0) / u)
        new = list(e)
        new[j] = (int(c0 + k * u + sgn * (0.09 * u + 1.5)), e[j][1])
        out.append(("one edge 0.09 units " + name, "timing", new))
    # the whole block 0.6 % off the rate, each edge on its nominal place for that rate
    for f, name in ((1.006, "slow"), (0.994, "fast")):
        new = []
        for c, v in e:
            for _, m in tx:
                if m.start <= c < m.end:
                    um = clk / BAUD[m.code]
                    ch = max(x.start for x in m.chars if x.start <= c)
                    k = round((c - ch) / um)
                    c = int(round(ch + k * um * f))
                    break
            new.append((c, v))
        out.append(("0.6 % " + name, "timing", new))
    # a stop bit of 0.8 units, and 11 units idle between two characters
    nxt = blk.chars[mid + 1].start
    for units, name in ((9.8, "a stop bit cut to 0.8 units"), (21.0, "11 units idle inside a block")):
        d = int(blk.chars[mid].start + units * u) - nxt
        out.append((name, "timing", shift(e, nxt, blk.end, d)))
    return out


def surviving(rig, sess):
    """The broken copies that the checks do not catch."""
    left = []
    for name, kind, edges in broken_copies(rig, sess):
        msgs = monitor(rig.edges(RX), edges, rig.clk_hz, sess.init)
        bad = content_problems(msgs, sess) if kind == "content" else \
            timing_problems(msgs, sess, edges, rig.clk_hz)
        if not bad:
            left.append(name)
    return left


def broken_session():
    return window_session(3, 11)


def test_iec1107_broken():
    sess = broken_session()
    rig = run_fw(sess, LOW_CLK)
    judge_content(rig, sess)
    judge_timing(rig, sess)
    left = surviving(rig, sess)
    assert not left, "broken copies that passed: %s" % left


# ---------------------------------------------------------------- self-checks

def test_iec1107_selfcheck_vectors():
    """The worked frames of the EM4TII+ manual (KR25.26): encoder and wire
    decoder give the printed BCC. The character STX with even parity 1 and
    ETX with 0 are the standard's figure 8 (KR25.3)."""
    assert even(STX) == 1 and even(ETX) == 0
    for start, body, printed in LEM_FRAMES:
        assert block(start, body)[-1:] == printed, body
    clk = LOW_CLK
    at, e, want = 1000, [(0, 1)], []
    for start, body, printed in LEM_FRAMES:
        for b in bytes([start]) + body + b"\x03" + printed:
            e += [(at + o, v) for o, v in char_edges(b, even(b), clk / 19200)]
            at += 800
            want.append(b)
        at += 5000
    line, t, got = Line(e), 0, []
    while True:
        ch = line.next(t, clk / 19200)
        if ch is None:
            break
        assert ch.ok
        got.append(ch.v)
        t = ch.start + 9.5 * 80
    assert got == want
    # one character by hand: 'q' = 71h, 1000111 least significant bit first, parity 0
    assert char_edges(0x71, even(0x71), 100) == [(0, 0), (100, 1), (200, 0), (500, 1), (800, 0), (900, 1)]


def all_sessions():
    out = [fast_readout(1), fast_readout(2), fast_prog(1), fast_prog(2), slow_readout(3), address_session(4),
           prog_session(3, 6, 6, count=5), fast_readout(7, margin=True), broken_session(), truncated_session(9),
           error_session(DAMAGES[:4], 20), error_session(DAMAGES[4:], 21)]
    out += [option_session(w, 5) for w in ("zero", "other", "none")]
    out += [window_session(n, 8) for n in (2, 20, 149)]
    out += [rate_session(i, z) for i, z in RATE_PAIRS]
    return out


# (tr, tt) in their windows, edge distortion, rate, idle units between characters
DEVICES = ((0.5, 0.5, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.002, 0.0), (1.0, 1.0, 0.0, -0.002, GAP_UNITS),
           (0.0, 1.0, N_SYNC, 0.0, 0.0), (1.0, 0.0, N_SYNC, 0.0, 3.3), (0.2, 0.7, 0.01, 0.0015, 0.0))


def model_run(sess, clk, dev=DEVICES[0], flaw=None):
    tr, tt, dist, rate, gap = dev
    return FakeRig(clk, sess, SoftMeter(clk, tr, tt, dist, rate, gap, flaw)).run()


@pytest.mark.parametrize("dev", range(len(DEVICES)))
def test_iec1107_selfcheck_model(dev):
    """Right devices at both ends and in the middle of every limit pass every
    check, in every session."""
    for sess in all_sessions():
        clocks = pj.CLOCKS if sess.name in ("fast_readout", "fast_prog") else (LOW_CLK,)
        for clk in clocks:
            rig = model_run(sess, clk, DEVICES[dev])
            judge_content(rig, sess)
            judge_timing(rig, sess)
            assert rig.cycle <= run_ms(sess) * clk / 1000, (sess.name, rig.cycle * 1000 / clk, run_ms(sess))


@pytest.mark.parametrize("dev", range(len(DEVICES)))
def test_iec1107_selfcheck_broken(dev):
    """Every broken copy of every right device is caught."""
    sess = broken_session()
    rig = model_run(sess, LOW_CLK, DEVICES[dev])
    assert not surviving(rig, sess)


FLAWS = {       # a faulty meter and the session that must catch it
    "oddtx": lambda: fast_readout(1), "sumtx": lambda: fast_readout(1), "stxbcc": lambda: fast_readout(1),
    "anyaddr": lambda: address_session(4), "zeros": lambda: address_session(4),
    "noparity": lambda: error_session(DAMAGES[:4], 20), "nobcc": lambda: error_session(DAMAGES[:4], 20),
    "sumrx": lambda: error_session(DAMAGES[4:], 21), "ackbad": lambda: error_session(DAMAGES[4:], 21),
    "silentbad": lambda: error_session(DAMAGES[:4], 20), "ackbreak": lambda: fast_prog(1),
    "always_z": lambda: option_session("zero", 5), "never_z": lambda: prog_session(3, 6, 6),
    "reserved": lambda: option_session("other", 5), "tt": lambda: option_session("none", 5),
    "norepeat": lambda: slow_readout(3), "fast20": lambda: window_session(20, 8),
    "noresync": lambda: truncated_session(9)}


@pytest.mark.parametrize("flaw", sorted(FLAWS))
def test_iec1107_selfcheck_flaws(flaw):
    sess = FLAWS[flaw]()
    rig = model_run(sess, LOW_CLK, flaw=flaw)
    msgs = analyse(rig, sess)
    assert content_problems(msgs, sess, rig.out[0]) or timing_problems(msgs, sess, rig.edges(TX), LOW_CLK), flaw
    # and the same session passes with the flaw gone
    rig = model_run(sess, LOW_CLK)
    judge_content(rig, sess)


@pj.need_sigrok()
def test_iec1107_selfcheck_sigrok(tmp_path):
    sess = prog_session(3, 6, 6, count=5)
    for dev in DEVICES[:3]:
        rig = model_run(sess, LOW_CLK, dev)
        msgs = analyse(rig, sess)
        assert not sigrok_problems(msgs, rig.edges(TX), LOW_CLK, tmp_path / "m.vcd")


def test_iec1107_selfcheck_null(tmp_path):
    """A firmware that only halts fails."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    sess = fast_readout(1)
    rig = run_fw(sess, LOW_CLK, str(null))
    with pytest.raises(AssertionError):
        judge_content(rig, sess)
    assert rig.hhu.fail
    case = rtl_case(RTL_CLK_HZ, str(null))
    rig = pj.Rig(str(null), case["clk_hz"], max_words=case["max_words"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=60_000)
    with pytest.raises(AssertionError):
        case["check"](rig)


# ---------------------------------------------------------------- the RTL run

def rtl_session():
    """Sign-on, programming mode, operand, break, all at 19200 Bd."""
    s = Session(6, 6, 2, 30, "rtl")
    s.request(b"", (b"SAt", b""))
    s.option(b"6", b"1", b"()")
    s.brk()
    return s


def rtl_case(clk_hz=RTL_CLK_HZ, path=None):
    """One short session that goes through address, option, BCC in both
    directions and the break, at the low clock."""
    clk = min(clk_hz, RTL_CLK_HZ)
    sess = rtl_session()
    _, _, words = pj.assemble(path or pj.fw_path(FW), clk, max_words=MAX_WORDS)

    def check(rig):
        msgs = monitor(rig.edges(RX), rig.edges(TX), rig.clk_hz, sess.init)
        bad = content_problems(msgs, sess, rig.out[0]) + timing_problems(msgs, sess, rig.edges(TX), rig.clk_hz)
        assert not bad, "\n".join(bad[:4])

    # the slowest right meter's session ends 6000 cycles earlier (selfcheck_rtl_case); then the outbox is emptied
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(sess.host), models=[HHU(sess, clk)],
                cycles=CYC_RTL, pins={"tx": TX, "rx": RX}, check=check, drain=True,
                max_words=512 if words > 256 else 256)


class OnRig:
    """SoftMeter's wires on pj.Rig, whose chip only halts and leaves uio4 to
    the outside."""

    def __init__(self, rig, sess, meter):
        self.rig, self.meter = rig, meter
        self.inq = collections.deque(sess.host)

    cycle = property(lambda self: self.rig.cycle)

    def level(self, pin):
        return self.rig.level(pin)

    def put(self, v):
        self.rig.set_ext(TX, v)

    def push(self, b):
        self.rig.out[0].append(b)

    def __call__(self, rig):
        self.meter(self)


@pytest.mark.parametrize("dev", (0, 3))
def test_iec1107_selfcheck_rig(tmp_path, dev):
    """The same players on the harness the firmware runs on."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    sess = rtl_session()
    rig = pj.Rig(str(null), LOW_CLK)
    hhu = rig.add(HHU(sess, LOW_CLK))
    rig.add(OnRig(rig, sess, SoftMeter(LOW_CLK, *DEVICES[dev])))
    rig.run(cycles=int(run_ms(sess) * LOW_CLK / 1000))      # through the silence after the break
    assert hhu.done and not hhu.fail
    judge_content(rig, sess)
    judge_timing(rig, sess)


def test_iec1107_selfcheck_rtl_case():
    """The case's inbox fits, and the slowest right meter ends in time."""
    sess = rtl_session()
    assert len(sess.host) <= 16
    for dev in DEVICES:
        rig = model_run(sess, LOW_CLK, dev)
        judge_content(rig, sess)
        judge_timing(rig, sess)
        last = max(m.end for m in analyse(rig, sess))
        assert last + 6000 <= CYC_RTL, last


def test_iec1107_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                 max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
