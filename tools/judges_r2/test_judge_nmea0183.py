"""Hidden judge, round 2 protocol R2-7: nmea0183 (docs/ROUND2.md).

Keyer plays the serial port of a GPS receiver: it listens to NMEA 0183 input
messages on ui3 and answers queries (PSRF103, Mode 1) with NMEA sentences on
uo5. The judge plays the other end: a peer that sends messages on ui3, waits
for the end of each answer it is owed, and goes on. Facts are the KR7 rows of
facts.md; the limits marked "judge's own" there are in TASK.md too.

The wire is decoded here from the recorded edges alone (uart_read, sentences),
written from the source; sigrok's uart decoder reads the same line and must
give the same bytes. The host's side is the outbox: for each `$PSRF` message
the characters after `$PSRF` and before `*`, then a verdict byte.

Most tests run at 2.4 MHz (RTL_CLK_HZ) with the wire at its real 9600 baud:
a character is 62,500 cycles at 60 MHz. The decode and timing tests run short
exchanges at 60 and 50 MHz as well.
"""

import collections
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

for _d in (os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),
           os.path.expanduser("~/Desktop/keyer-round2/tools")):
    if os.path.exists(os.path.join(_d, "proto_judge.py")):
        sys.path.insert(0, _d)
        break
import proto_judge as pj  # noqa: E402

FW = "round2/nmea0183.s"
RX = 11                         # ui3: the peer's line into Keyer
TX = 21                         # uo5: Keyer's line
BAUD = 9600                     # KR7.1
RTL_CLK_HZ = 2_400_000          # 250 cycles a bit
MAX_WORDS = 512

HIGH_MS = 0.5                   # TX is high by then, and stays high until the first reply
CHAR_BITS = 9.85                # least distance of two start edges of a reply
FIRST_MS = 2.0                  # the peer's first start bit
SILENCE_MS = 5.0                # query's end to reply
PAUSE_MS = 0.2                  # between two characters of a reply
EDGE_TOL = 0.10                 # of a bit: each edge of a character, from its start edge
TAIL_MS = 7.0                   # recorded after the last message: longer than SILENCE_MS

ACCEPTED, BAD_CHECKSUM, BAD_PARAMETER = 0x80, 0x81, 0x82
NAMES = {0: "GGA", 1: "GLL", 2: "GSA", 3: "GSV", 4: "RMC", 5: "VTG", 8: "ZDA"}   # KR7.12
MAX_SENTENCE = 82               # KR7.9, with "$" and CR LF
# what the peer and the host put inside a sentence
CHARS = "".join(chr(c) for c in range(0x20, 0x7F) if chr(c) not in "$*!\\^~")


# ---------------------------------------------------------------- sentences

def checksum(body):
    """KR7.7: exclusive OR of the lower 7 bits of each character after "$"
    and before "*", as two hexadecimal characters."""
    x = 0
    for ch in body:
        x ^= ord(ch) & 0x7F
    return "%02X" % x


def sentence(body, with_checksum=True):
    return "$" + body + ("*" + checksum(body) if with_checksum else "") + "\r\n"


# One message of the peer: the characters it sends, the bytes the host must
# get, the host's data for the reply (None: no reply), the reply on the wire,
# and the pause before the message in bits (0: straight after the last one).
Msg = collections.namedtuple("Msg", "wire report data reply gap")


def other(body, gap=0, wire=None, verdict=ACCEPTED):
    """A message that gets no reply. `body` is what stands between "$" and
    "*"; `wire` replaces the characters sent."""
    wire = sentence(body) if wire is None else wire
    report = [ord(c) for c in body[4:]] + [verdict] if body.startswith("PSRF") else []
    return Msg(wire, report, None, None, gap)


def query(msg, data, ck=1, gap=0):
    body = "PSRF103,%02d,01,00,%02d" % (msg, ck)
    return Msg(sentence(body), [ord(c) for c in body[4:]] + [ACCEPTED], data,
               sentence("GP" + NAMES[msg] + "," + data, bool(ck)), gap)


def host_bytes(msgs):
    return [ord(c) for m in msgs if m.data is not None for c in m.data + "\r"]


# ---------------------------------------------------------------- the peer

class Peer:
    """The other end of the line, a model on the Rig interface. Sends the
    messages in order at a bit time of (1 + err)/9600 s. After a message that
    is owed a reply it listens to TX until the reply's LF, waits out its stop
    bit and 2 bits more, and goes on; when TX is silent for longer than
    SILENCE_MS allows it goes on too, and the checks find what is missing."""

    def __init__(self, msgs, clk_hz, err=0.0):
        self.msgs = list(msgs)
        self.clk = clk_hz
        self.nom = clk_hz / BAUD
        self.bit = self.nom * (1 + err)
        self.edges = collections.deque()
        self.k = -1                 # the message being sent
        self.idle = False           # RX was put high
        self.next = 0
        self.end = 0.0              # end of the last stop bit sent
        self.state = "gap"
        self.free = clk_hz * FIRST_MS / 1000
        self.done_at = None

    def ms(self, v):
        return v * self.clk / 1000

    def _load(self, start):
        self.k += 1
        t = float(start)
        level = 1
        for ch in self.msgs[self.k].wire:
            for i, v in enumerate([0] + [(ord(ch) >> j) & 1 for j in range(8)] + [1]):
                if v != level:
                    self.edges.append((int(round(t + i * self.bit)), v))
                    level = v
            t += 10 * self.bit
        self.end = t
        self.state = "send"

    def __call__(self, rig):
        if not self.idle:
            rig.set_ext(RX, 1)
            self.idle = True
        c = rig.cycle
        if c < self.next or self.done_at is not None:
            return
        if self.state == "gap":
            if self.k + 1 == len(self.msgs):
                self.done_at = c
                return
            start = self.free + self.msgs[self.k + 1].gap * self.bit
            self._load(max(start, c))
            self.next = self.edges[0][0]
            if c < self.next:
                return
        if self.state == "send":
            while self.edges and self.edges[0][0] <= c:
                rig.set_ext(RX, self.edges.popleft()[1])
            if self.edges:
                self.next = self.edges[0][0]
                return
            # the last edge is the rise into LF's stop bit
            self.free = self.end
            if self.msgs[self.k].reply is None:
                # the next message may follow without a pause
                self.state = "gap"
                self.next = int(self.end) - 2
                return
            self.state = "hunt"
            self.quiet = c + self.ms(SILENCE_MS) + 12 * self.nom
            self.count = self.bad = 0
            return
        if self.state == "hunt":                     # for a start bit
            if rig.level(TX) == 0:
                self.t0, self.n, self.val = c, 0, 0
                self.state, self.next = "bits", int(c + 1.5 * self.nom)
            elif c > self.quiet:
                self.free, self.state = c, "gap"
            return
        if self.state == "bits":
            v = rig.level(TX)
            if self.n < 8:
                self.val |= v << self.n
                self.n += 1
                self.next = int(self.t0 + (self.n + 1.5) * self.nom)
                return
            if self.val == 0x0A and v:
                self.free, self.state = self.t0 + 12 * self.nom, "gap"
                self.next = int(self.free)
            elif self.count > 2 * MAX_SENTENCE or self.bad > 3:       # babble, or a line stuck low
                self.free, self.state = c, "gap"
            else:
                self.count += 1
                self.bad += not v
                self.state = "hunt"
                self.quiet = c + self.ms(SILENCE_MS) + 12 * self.nom


# ---------------------------------------------------------------- the decoder

class Line:
    """Level of an edge list at a time, for increasing times."""

    def __init__(self, edges):
        self.e, self.i = edges, 0

    def at(self, t):
        while self.i + 1 < len(self.e) and self.e[self.i + 1][0] <= t:
            self.i += 1
        while self.i and self.e[self.i][0] > t:
            self.i -= 1
        return self.e[self.i][1]


def uart_read(edges, clk_hz, t_end):
    """([(byte, start cycle)], problems): 8 data bits, no parity, one stop
    bit, least significant bit first, idle high (KR7.2, KR7.3), sampled in the
    middle of each bit at 9600 baud. Reading begins when the line is first
    high."""
    bit = clk_hz / BAUD
    out, problems = [], []
    ln = Line(edges)
    first = next((c for c, v in edges if v), None)
    if first is None:
        return [], ["the line is never high"]
    free = first
    for c, v in edges:
        if v or c < free or c <= first:
            continue
        if c + 9.5 * bit > t_end:
            problems.append("a character at cycle %d is cut off by the end of the run" % c)
            break
        if ln.at(c + 0.5 * bit):
            problems.append("a low pulse shorter than half a bit at cycle %d" % c)
            continue
        val = sum(ln.at(c + (k + 1.5) * bit) << k for k in range(8))
        if not ln.at(c + 9.5 * bit):
            problems.append("no stop bit in the character at cycle %d" % c)
        out.append((val, c))
        free = c + 9.5 * bit
    return out, problems


def sentences(chars):
    """([(text with its checksum field and CR LF, index of its first
    character)], problems) from uart_read's bytes: KR7.5 to KR7.9. A checksum
    that is there must be right; whether it should be there is the caller's
    to compare."""
    out, problems = [], []
    i = 0
    data = [b for b, _ in chars]
    while i < len(data):
        if data[i] != ord("$"):
            problems.append("byte %02x outside a sentence" % data[i])
            i += 1
            continue
        j = i
        while j < len(data) and data[j] != 0x0A:
            j += 1
        raw = data[i:j + 1]
        text = "".join(map(chr, raw))
        if j == len(data) or raw[-2:] != [0x0D, 0x0A]:
            problems.append("%r does not end in CR LF" % text)
        elif len(raw) > MAX_SENTENCE:
            problems.append("%r is %d characters long" % (text, len(raw)))
        else:
            body = text[1:-2]
            if any(not 0x20 <= ord(ch) <= 0x7E for ch in body) or "$" in body:
                problems.append("%r holds a character that no sentence has" % text)
            if "*" in body:
                body, _, ck = body.partition("*")
                if ck != checksum(body):
                    problems.append("%r: the checksum is %s" % (text, checksum(body)))
        out.append((text, i))
        i = j + 1
    return out, problems


def sigrok_bytes(rig, pin, edges=None):
    """The same line read by sigrok's uart decoder: (bytes, problems)."""
    with tempfile.TemporaryDirectory() as d:
        vcd = rig.vcd(os.path.join(d, "l.vcd"), {"l": pin}, edges={"l": edges} if edges else None, res_ns=1000)
        anns = pj.decode(vcd, ["uart:rx=l:baudrate=%d" % BAUD])
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text]
    return [int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2], problems


# ---------------------------------------------------------------- the checks

def wire_problems(rig, msgs, edges=None, t_end=None):
    """What is wrong with the sentences on TX."""
    chars, bad = uart_read(edges or rig.edges(TX), rig.clk_hz, rig.cycle if t_end is None else t_end)
    got, bad2 = sentences(chars)
    got = [s for s, _ in got]
    want = [m.reply for m in msgs if m.reply is not None]
    bad = bad + bad2
    if got != want:
        for i in range(max(len(got), len(want))):
            g = got[i] if i < len(got) else None
            w = want[i] if i < len(want) else None
            if g != w:
                bad.append("reply %d of %d on TX: got %r, should be %r" % (i + 1, len(want), g, w))
                break
    return bad


def report_problems(rig, msgs):
    """What is wrong with the bytes the host got."""
    want = [b for m in msgs for b in m.report]
    bad = []
    if list(rig.out[0]) != want:
        g, pos = list(rig.out[0]), 0
        for i, m in enumerate(msgs):
            if g[pos:pos + len(m.report)] != m.report:
                bad.append("outbox 0, message %d %r: got %r, should be %r" % (
                    i + 1, m.wire, bytes(g[pos:pos + len(m.report) + 4]), bytes(m.report)))
                break
            pos += len(m.report)
        else:
            bad.append("outbox 0: %d bytes too many: %r" % (len(g) - len(want), bytes(g[len(want):][:40])))
    if rig.out[1]:
        bad.append("outbox 1 is not empty: %r" % bytes(rig.out[1][:40]))
    return bad


def timing_problems(rig, msgs):
    """TASK.md's limits, measured on the recorded edges of TX and RX."""
    clk, bit = rig.clk_hz, rig.clk_hz / BAUD
    ms = clk / 1000
    e = rig.edges(TX)
    bad = []
    high = next((c for c, v in e if v), None)
    if high is None:
        return ["TX is never high"]
    if high > HIGH_MS * ms:
        bad.append("TX goes high %.3f ms after the start, limit %.1f ms" % (high / ms, HIGH_MS))
    chars, more = uart_read(e, clk, rig.cycle)
    bad += more
    falls = [c for c, v in e if v == 0 and c > high]
    if falls and falls[0] < FIRST_MS * ms:
        bad.append("TX falls %.3f ms after the start, before any query" % (falls[0] / ms))
    # each edge of a character on its place in the 9600 baud grid
    starts = [c for _, c in chars]
    pos = 0
    for n, c0 in enumerate(starts):
        while pos < len(e) and e[pos][0] < c0:
            pos += 1
        lim = c0 + 9.5 * bit
        j = pos
        while j < len(e) and e[j][0] < lim:
            off = (e[j][0] - c0) / bit
            if abs(off - round(off)) > EDGE_TOL:
                bad.append("character %d: an edge %.3f bits after its start edge" % (n + 1, off))
            j += 1
        if n + 1 < len(starts) and starts[n + 1] - c0 < CHAR_BITS * bit:
            bad.append("character %d starts %.3f bits after the one before" % (n + 2, (starts[n + 1] - c0) / bit))
    # turn-around: from the start of the stop bit of the query's LF (its last
    # rise on RX) to the reply's first start edge
    rx = rig.edges(RX)
    rchars, _ = uart_read(rx, clk, rig.cycle)
    ends = []
    for b, c0 in rchars:
        if b == 0x0A:
            ends.append(max(c for c, v in rx if v and c0 < c < c0 + 9.5 * bit))
    got, _ = sentences(chars)
    owed = [ends[i] for i, m in enumerate(msgs) if m.reply is not None and i < len(ends)]
    if len(owed) != len(got):
        bad.append("%d replies to %d queries" % (len(got), len(owed)))
    for i, ((text, a), t_lf) in enumerate(zip(got, owed)):
        turn = (starts[a] - t_lf) / ms
        if turn < 0:
            bad.append("reply %d starts %.3f ms before the query's LF has its stop bit" % (i + 1, -turn))
        if turn > SILENCE_MS:
            bad.append("reply %d starts %.2f ms after the query, limit %.1f" % (i + 1, turn, SILENCE_MS))
        for k in range(a + 1, a + len(text)):
            quiet = (starts[k] - starts[k - 1] - 10 * bit) / ms
            if quiet > PAUSE_MS:
                bad.append("reply %d: %.2f ms of silence before character %d" % (i + 1, quiet, k - a + 1))
    # the verdict byte comes after the LF, not after the checksum
    if len(ends) == len(msgs) and not report_problems(rig, msgs):
        pos = 0
        for i, m in enumerate(msgs):
            pos += len(m.report)
            if m.report and rig.out_at[0][pos - 1] < ends[i] - 9.2 * bit:
                bad.append("the verdict of message %d is pushed before its LF" % (i + 1))
    return bad


def all_problems(rig, msgs):
    return wire_problems(rig, msgs) + report_problems(rig, msgs) + timing_problems(rig, msgs)


def show(problems):
    return "%d problems:\n  %s" % (len(problems), "\n  ".join(problems[:6]))


# ---------------------------------------------------------------- the messages

def rnd_text(rng, n, chars=CHARS):
    return "".join(rng.choice(chars) for _ in range(n))


def rnd_data(rng, msg):
    """Data fields shaped like the source's tables 1-3 to 1-13, with random
    values and some fields empty."""
    d = lambda n: rnd_text(rng, n, "0123456789")              # noqa: E731
    t = d(6) + "." + d(3)
    lat, lon = d(4) + "." + d(4) + "," + rng.choice("NS"), d(5) + "." + d(4) + "," + rng.choice("EW")
    if msg == 0:
        return "%s,%s,%s,%d,%s,%s.%s,%s.%s,M,-%s.%s,M,,0000" % (
            t, lat, lon, rng.randrange(3), d(2), d(1), d(1), d(2), d(1), d(2), d(1))
    if msg == 1:
        return "%s,%s,%s,%s,%s" % (lat, lon, t, rng.choice("AV"), rng.choice("ADE"))
    if msg == 2:
        n = rng.randrange(13)
        return "A,%d,%s,%s.%s,%s.%s,%s.%s" % ((rng.randrange(1, 4), ",".join([d(2)] * n + [""] * (12 - n)))
                                              + tuple(d(1) for _ in range(6)))
    if msg == 3:
        return "%d,%d,%s," % (rng.randrange(1, 4), rng.randrange(1, 4), d(2)) + ",".join(
            "%s,%s,%s,%s" % (d(2), d(2), d(3), rng.choice([d(2), ""])) for _ in range(rng.randrange(1, 5)))
    if msg == 4:
        return "%s,%s,%s,%s,%s.%s,%s.%s,%s,,,%s" % (t, rng.choice("AV"), lat, lon, d(1), d(2), d(3), d(2), d(6),
                                                 rng.choice("ADE"))
    if msg == 5:
        return "%s.%s,T,,M,%s.%s,N,%s.%s,K,%s" % (d(3), d(2), d(1), d(2), d(1), d(1), rng.choice("ADE"))
    return "%s,%s,%s,20%s,00,00" % (d(6), d(2), d(2), d(2))


# The source's input messages (KR7.14), as printed.
SOURCE_INPUT = ["$PSRF100,0,9600,8,1,0*0C", "$PSRF102,9600,8,1,0*12", "$PSRF103,00,01,00,01*25", "$PSRF105,1*3E",
                "$PSRF105,0*3F", "$PSRF106,178*32", "$PSRF112,140,6,1*3B"]
# Printed with a checksum that the source's own rule does not give (KR7.16):
# (as printed, the checksum by the rule).
SOURCE_WRONG = [("$PSRF101,-2686700,-4304200,3851624,96000,497260,921,12,3*1C", "2F"),
                ("$PSRF104,37.3875111,-121.97232,0,96000,237759,1946,12,1*07", "06"),
                ("$PSRF150,1*3F", "3E"), ("$PSRF150,0*3E", "3F"),
                ("$GPMSS,55,27,318.0,100,1,*57", "7B"), ("$GPMSK,318.0,A,100,M,2,*45", "69")]
# The source's output sentences (KR7.15). Where the PDF's text layer shows
# blanks in empty fields (GSA, RMC) the checksum holds without them.
SOURCE_OUTPUT = ["$GPGGA,002153.000,3342.6618,N,11751.3858,W,1,10,1.2,27.0,M,-34.2,M,,0000*5E",
                 "$GPGLL,3723.2475,N,12158.3416,W,161229.487,A,A*41",
                 "$GPGSA,A,3,07,02,26,27,09,04,15,,,,,,1.8,1.0,1.5*33",
                 "$GPGSV,2,1,07,07,79,048,42,02,51,062,43,26,36,256,42,27,27,138,42*71",
                 "$GPGSV,2,2,07,09,23,313,42,04,19,159,41,15,12,041,42*41",
                 "$GPRMC,161229.487,A,3723.2475,N,12158.3416,W,0.13,309.62,120598,,*10",
                 "$GPVTG,309.62,T, ,M,0.13,N,0.2,K,A*23",
                 "$GPZDA,181813,14,10,2003,00,00*4F"]


def data_of(text):
    """The host's data for a source sentence: after the address and comma, before "*"."""
    return text[7:text.index("*")]


def msgs_source():
    """Every PSRF input message the source prints; its query for GGA is
    answered with the source's own GGA sentence, and further queries with the
    others. PSRF101 and PSRF104 go out with the right checksum, and PSRF101
    also as printed, which a receiver must refuse."""
    out = []
    for s in SOURCE_INPUT:
        if s.startswith("$PSRF103"):
            out.append(query(0, data_of(SOURCE_OUTPUT[0]), gap=5))
            assert out[-1].wire == s + "\r\n" and out[-1].reply == SOURCE_OUTPUT[0] + "\r\n"
        else:
            out.append(other(s[1:-3], wire=s + "\r\n"))
    for s, _ in SOURCE_WRONG[:2]:
        out.append(other(s[1:-3]))
    s = SOURCE_WRONG[0][0]
    out.append(other(s[1:-3], wire=s + "\r\n", verdict=BAD_CHECKSUM))
    for msg, s in ((5, SOURCE_OUTPUT[6]), (8, SOURCE_OUTPUT[7]), (2, SOURCE_OUTPUT[2])):
        out.append(query(msg, data_of(s), gap=1))
        assert out[-1].reply == s + "\r\n"
    return out


def msgs_queries(ck):
    """Every sentence that can be asked for, with checksum on or off."""
    rng = random.Random(70 + ck)
    return [query(m, rnd_data(rng, m), ck, gap=rng.choice([0, 0, 3.7, 12])) for m in rng.sample(sorted(NAMES), 7)]


def msgs_random(seed):
    """Commands, settings, near misses of the query, other sentences on the
    line and stray characters, in random order, with queries among them."""
    rng = random.Random(seed)
    out = []
    for i in range(16):
        gap = rng.choice([0, 0, 0, 1.3, 6.2, 25])
        kind = i % 8
        if kind in (0, 5):
            m = rng.choice(sorted(NAMES))
            out.append(query(m, rnd_data(rng, m), rng.randrange(2), gap))
        elif kind == 1:                                       # SetRate: accepted, no reply
            out.append(other("PSRF103,%02d,00,%02d,%02d" % (rng.choice(sorted(NAMES)), rng.choice([0, 1, 5, 60, 99, 100, 255]),
                                                          rng.randrange(2)), gap))
        elif kind == 2:                                       # the fields of a query under another MID
            out.append(other("PSRF%s,%02d,01,00,01" % (rng.choice(["102", "113", "130", "203", "301"]),
                                                      rng.choice(sorted(NAMES))), gap))
        elif kind == 3:                                       # another talker's sentence
            out.append(other("GP%s,%s" % (rng.choice(sorted(NAMES.values())), rnd_text(rng, rng.randrange(1, 20))), gap))
        elif kind == 4:                                       # other proprietary addresses
            out.append(other(rng.choice(["PSRG", "PSTF", "PGRF", "ASRF", "PPSR", "PSR"])
                             + "103,00,01,00,01", gap))
        elif kind == 6:                                       # stray characters before the "$"
            m = other("PSRF105,%d" % rng.randrange(2), gap)
            out.append(m._replace(wire=rnd_text(rng, rng.randrange(1, 6)) + m.wire))
        else:
            out.append(other("PSRF%d,%s" % (rng.choice([100, 101, 102, 104, 105, 106, 107, 108, 110, 112, 200]),
                                            rnd_text(rng, rng.randrange(1, 40))), gap))
    return out


def msgs_limits():
    """The shortest and longest contents, all with no pause between messages."""
    rng = random.Random(82)
    long_in = "PSRF101," + rnd_text(rng, MAX_SENTENCE - 14)
    out = [other("PSRF110,"), query(3, "0"), other(long_in), other("PSRF107," + "}" * 9),
           query(0, rnd_text(rng, MAX_SENTENCE - 12)), other("PSRF104," + rnd_text(rng, 30)),
           query(4, rnd_text(rng, MAX_SENTENCE - 12), ck=0), other(long_in), query(8, ",", ck=0), query(1, ",")]
    assert max(len(m.wire) for m in out) == max(len(m.reply or "") for m in out) == MAX_SENTENCE
    # every high digit 0 to 7 and every low digit 0 to F of a reply's checksum
    for hi, lo in zip(list(range(8)) * 2, range(16)):
        base, want = "GPVTG,", hi << 4 | lo
        while True:
            t = rnd_text(rng, 3)
            if int(checksum(base + t), 16) == want:
                break
        out.append(query(5, t, gap=1))
    return out


def flip(rng, body, i):
    """body with one to three bits of character i changed, into another
    character that has no meaning of its own."""
    while True:
        ch = chr(ord(body[i]) ^ rng.randrange(1, 128))
        if ch in CHARS:
            return body[:i] + ch + body[i + 1:]


def msgs_errors(seed):
    """Damaged messages and queries out of range, each with a good query
    somewhere behind it: no reply, the verdict to the host, and on with it."""
    rng = random.Random(seed)
    q = lambda m=0, mode=1, ck=1: "PSRF103,%02d,%02d,00,%02d" % (m, mode, ck)     # noqa: E731
    out = []

    def damaged(body, how):
        gap = rng.choice([0, 0, 2.5, 11])
        good = sentence(body)
        if how == "data":                                     # a character of the content
            b = flip(rng, body, rng.randrange(7, len(body)))
            return other(b, gap, "$" + b + good[-5:], BAD_CHECKSUM)
        if how == "none":                                     # KR7.8: no checksum at all
            return other(body, gap, sentence(body, False), BAD_CHECKSUM)
        ck = good[-4:-2]
        while ck == good[-4:-2]:
            new = rng.choice("0123456789ABCDEF")
            ck = new + ck[1] if how == "high" else ck[0] + new
        return other(body, gap, good[:-4] + ck + "\r\n", BAD_CHECKSUM)

    def good():
        m = rng.choice(sorted(NAMES))
        return query(m, rnd_data(rng, m)[:rng.randrange(1, 25)], rng.randrange(2), rng.choice([0, 4.4]))

    for how in ("data", "high", "low", "none"):
        out.append(damaged(q(rng.choice(sorted(NAMES))), how))
        out.append(damaged("PSRF106,%d" % rng.randrange(1000), how))
        out.append(good())
    for body in (q(6), q(7), q(9), q(rng.randrange(10, 100)), q(0, 2), q(0, rng.randrange(3, 100)), q(1, 11), q(8, 1, 2),
                 q(5, 1, 10), q(rng.choice([7, 9]), 0)):
        out.append(other(body, rng.choice([0, 0, 3]), verdict=BAD_PARAMETER))
        if rng.randrange(3) == 0:
            out.append(good())
    out.append(damaged(q(7), "low"))                          # both faults: the checksum counts
    out.append(good())
    out.append(damaged(q(1), "data"))                         # the run ends on a refusal
    return out


def msgs_short(which):
    """The short exchanges of the runs at 60 and 50 MHz."""
    if which == "a":
        return [other("PSRF105,1"), query(8, "181813,14")]
    return [other("PSRF105,0", wire="$PSRF105,0*3E\r\n", verdict=BAD_CHECKSUM), query(3, "2,1,07", ck=0, gap=4)]


# ---------------------------------------------------------------- running

def run_fw(msgs, clk_hz=RTL_CLK_HZ, err=0.0, path=None):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)
    peer = rig.add(Peer(msgs, clk_hz, err))
    rig.send(host_bytes(msgs))
    tail = rig.cycles(TAIL_MS * 1e6)
    # long enough for replies as slow as TASK.md allows; the run normally ends
    # TAIL_MS after the peer's last message or the last reply
    chars = sum(len(m.wire) + len(m.reply or "") for m in msgs)
    limit = (FIRST_MS + 2 * TAIL_MS) / 1000 * clk_hz + clk_hz * (
        (chars * 10.2 + sum(m.gap + 4 for m in msgs)) / BAUD
        + (2 * SILENCE_MS + PAUSE_MS * MAX_SENTENCE) / 1000 * sum(1 for m in msgs if m.reply))
    rig.run(until=lambda r: peer.done_at is not None and r.m.cycle >= peer.done_at + tail, limit=int(limit))
    return rig


FORBIDDEN = r"^\s*(LATE|UNBOUNDED|LIMIT)\b"       # a line's status, waived or not


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nmea0183_fits(clk_hz):
    path = pj.fw_path(FW)
    _, _, words = pj.assemble(path, clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not re.search(FORBIDDEN, report, re.M), report
    pj.assemble(path, RTL_CLK_HZ, max_words=MAX_WORDS)


def test_nmea0183_fits_check_timing_default():
    """--check-timing with no -D."""
    path = pj.fw_path(FW)
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    text = p.stdout + p.stderr
    assert p.returncode == 0, text
    assert not re.search(FORBIDDEN, text, re.M), text


GROUPS = {"source": (msgs_source, 0.0), "queries_ck": (lambda: msgs_queries(1), 0.015),
          "queries_nock": (lambda: msgs_queries(0), -0.015), "random1": (lambda: msgs_random(1), 0.015),
          "random2": (lambda: msgs_random(2), -0.015), "limits": (msgs_limits, -0.015)}


def check_decodes(rig, msgs):
    bad = wire_problems(rig, msgs) + report_problems(rig, msgs)
    assert not bad, show(bad)
    got, problems = sigrok_bytes(rig, TX)
    assert not problems, problems[:5]
    want = [ord(c) for m in msgs if m.reply for c in m.reply]
    assert got == want, "sigrok's uart decoder reads %r, should be %r" % (bytes(got), bytes(want))


@pj.need_sigrok()
@pytest.mark.parametrize("which", ["a", "b"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_nmea0183_decodes(clk_hz, which):
    msgs = msgs_short(which)
    check_decodes(run_fw(msgs, clk_hz, 0.015 if which == "a" else -0.015), msgs)


@pj.need_sigrok()
@pytest.mark.parametrize("group", sorted(GROUPS))
def test_nmea0183_decodes_long(group):
    make, err = GROUPS[group]
    msgs = make()
    check_decodes(run_fw(msgs, err=err), msgs)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_nmea0183_timing(clk_hz):
    msgs = msgs_queries(1) if clk_hz == RTL_CLK_HZ else msgs_short("a")
    rig = run_fw(msgs, clk_hz)
    bad = timing_problems(rig, msgs)
    assert not bad, show(bad)
    bad = wire_problems(rig, msgs)            # so that nothing measured is not a pass
    assert not bad, show(bad)


@pytest.mark.parametrize("seed,err", [(11, 0.015), (12, -0.015)])
def test_nmea0183_errors(seed, err):
    msgs = msgs_errors(seed)
    rig = run_fw(msgs, err=err)
    bad = wire_problems(rig, msgs) + report_problems(rig, msgs)
    assert not bad, show(bad)


def broken_copies(rig):
    """Edited copies of TX: a data bit of a character of the content, and one
    of the checksum, inverted."""
    e = rig.edges(TX)
    chars, _ = uart_read(e, rig.clk_hz, rig.cycle)
    text = "".join(chr(b) for b, _ in chars)
    bit = rig.clk_hz / BAUD
    for i, k in ((8, 0), (text.index("*") + 2, 2)):
        c = chars[i][1]
        yield pj.invert(e, int(round(c + (k + 1) * bit)), int(round(c + (k + 2) * bit)))


@pj.need_sigrok()
def test_nmea0183_broken():
    msgs = [query(8, "181813,14,10,2003,00,00")]
    rig = run_fw(msgs)
    assert not wire_problems(rig, msgs), show(wire_problems(rig, msgs))
    for copy in broken_copies(rig):
        bad = wire_problems(rig, msgs, copy)
        assert any("the checksum is" in b for b in bad) and any("should be" in b for b in bad), bad
        assert sigrok_bytes(rig, TX, copy)[0] != [ord(c) for c in msgs[0].reply]


# ---------------------------------------------------------------- the RTL case

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """One query and its reply. Runs at RTL_CLK_HZ. The host empties the
    outboxes during the run ("drain")."""
    msgs = [query(8, "181813,14")]
    try:
        pj.assemble(pj.fw_path(FW), clk_hz)
        words = 256
    except (ValueError, OSError):
        words = MAX_WORDS
    chars = len(msgs[0].wire) + len(msgs[0].reply)
    # the start, the characters, the turn-around, and time for the host's last
    # byte (the outbox report is all due by the query's end)
    cycles = int(clk_hz * ((FIRST_MS + SILENCE_MS + PAUSE_MS * len(msgs[0].reply)) / 1000 + (chars * 10.1 + 5) / BAUD)) + 3000

    def check(rig):
        bad = wire_problems(rig, msgs, t_end=cycles) + report_problems(rig, msgs)
        assert not bad, show(bad)
        if pj.sigrok_ready():
            got, problems = sigrok_bytes(rig, TX)
            assert not problems and got == [ord(c) for c in msgs[0].reply], (problems[:5], bytes(got))

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=host_bytes(msgs), models=[Peer(msgs, clk_hz)],
                cycles=cycles, pins={"rx": RX, "tx": TX}, max_words=words, drain=True, check=check)


@pj.need_sigrok()
def test_nmea0183_rtl_case():
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 170_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


# ---------------------------------------------------------------- self-checks

class FakeRig:
    """The Rig interface with no chip: a Python device drives TX."""

    def __init__(self, clk_hz):
        self.clk_hz, self.cycle = clk_hz, 0
        self.lv = {RX: 0, TX: 0}
        self.rec = {RX: [(0, 0)], TX: [(0, 0)]}
        self.out, self.out_at = {0: [], 1: []}, {0: [], 1: []}

    def level(self, pin):
        return self.lv[pin]

    def set_ext(self, pin, v):
        if v != self.lv[pin]:
            self.lv[pin] = v
            r = self.rec[pin]
            if r[-1][0] == self.cycle:
                r.pop()
            if not r or r[-1][1] != v:
                r.append((self.cycle, v))

    def edges(self, pin):
        return list(self.rec[pin])

    def vcd(self, path, pins, edges=None, res_ns=None):
        return pj.Rig.vcd(self, path, pins, edges, res_ns, t_end=self.cycle)

    def push(self, b, tid=0):
        self.out[tid].append(b)
        self.out_at[tid].append(self.cycle)


class Device:
    """A receiver in Python that keeps TASK.md, as slow or as fast as it
    allows, or breaks one rule of it (`fault`). It reads RX with its own
    sampler and does not use the judge's message objects."""

    def __init__(self, data, clk_hz, err=0.0, turn_ms=0.05, quiet_ms=0.0, high_ms=0.1, fault=None):
        self.data, self.clk, self.fault = [bytes(d, "ascii") for d in data], clk_hz, fault
        self.rbit, self.tbit = clk_hz / BAUD, clk_hz / BAUD * (1 + err)
        self.turn, self.quiet, self.high = (int(v * clk_hz / 1000) for v in (turn_ms, quiet_ms, high_ms))
        self.next, self.t0, self.sent = 0, None, collections.deque()
        self.buf = None
        self.up = False

    def __call__(self, rig):
        c = rig.cycle
        if not self.up:
            if c >= self.high:
                self.up = True
                rig.set_ext(TX, 0 if self.fault == "idle_low" else 1)
        if self.sent and self.sent[0][0] <= c:
            v = self.sent.popleft()[1]
            rig.set_ext(TX, v ^ (self.fault == "idle_low"))
        if c < self.next:
            return
        if self.t0 is None:
            if rig.level(RX) == 0 and c > 10:
                self.t0, self.n, self.v = c, 0, 0
                self.next = int(c + 1.5 * self.rbit)
            return
        if self.n < 8:
            self.v |= rig.level(RX) << self.n
            self.n += 1
            self.next = int(self.t0 + (self.n + 1.5) * self.rbit)
            return
        assert rig.level(RX) == 1
        self.t0 = None
        self.char(rig, self.v)

    def char(self, rig, v):
        if v == 0x24:
            self.buf = b""
        elif self.buf is not None:
            self.buf += bytes([v])
            if len(self.buf) > 4 and self.buf[:4] == b"PSRF" and b"*" not in self.buf and v != 0x0D and v != 0x0A:
                rig.push(v)
            if self.fault == "early_verdict" and self.buf[-3:-2] == b"*":
                rig.push(0x80)
            if v == 0x0A:
                self.line(rig, self.buf[:-2])
                self.buf = None

    def line(self, rig, raw):
        body, star, ck = raw.partition(b"*")
        if body[:4] != b"PSRF" and self.fault != "any_address":
            return
        x = 0
        for b in body:
            x ^= b
        f = body.split(b",")
        verdict = 0x80 if (star and ck == b"%02X" % x) or self.fault == "no_check" else 0x81
        if self.fault == "missing_ok" and not star:
            verdict = 0x80
        names = {b"00": b"GGA", b"01": b"GLL", b"02": b"GSA", b"03": b"GSV", b"04": b"RMC", b"05": b"VTG", b"08": b"ZDA"}
        if verdict == 0x80 and f[0] == b"PSRF103" and self.fault != "no_range" and (
                f[1] not in names or f[2] not in (b"00", b"01") or f[4] not in (b"00", b"01")):
            verdict = 0x82
        if self.fault != "early_verdict":
            rig.push(verdict)
        if verdict != 0x80 and self.fault == "reply_to_bad" and f[0] == b"PSRF103" and f[1] in names:
            verdict = 0x80
        if verdict != 0x80 or f[0] != b"PSRF103" and self.fault != "any_mid" or len(f) < 5:
            return
        if f[2] != b"01" and self.fault != "reply_to_setrate" or not self.data:
            return
        s = b"GP" + names.get(f[1], b"GGA") + b"," + self.data.pop(0)
        x = 0
        for b in s[1:] if self.fault == "short_xor" else s:
            x ^= b
        if f[4] == b"01" or self.fault == "always_checksum":
            s += b"*" + (b"%02x" if self.fault == "lower_case" else b"%02X") % x
        s = b"$" + s + (b"\n" if self.fault == "no_cr" else b"\r\n")
        t = rig.cycle + self.turn
        for b in s:
            if self.fault == "msb_first":
                b = int("{:08b}".format(b)[::-1], 2)
            for k, v in enumerate([0] + [b >> i & 1 for i in range(8)] + [1]):
                self.sent.append((int(round(t + k * self.tbit)), v))
            t += 10 * self.tbit + self.quiet


def run_device(msgs, clk_hz=RTL_CLK_HZ, peer_err=0.0, **kw):
    rig = FakeRig(clk_hz)
    peer = Peer(msgs, clk_hz, peer_err)
    dev = Device([m.data for m in msgs if m.data is not None], clk_hz, **kw)
    tail = int(TAIL_MS * clk_hz / 1000)
    limit = clk_hz * 30
    while rig.cycle < limit and not (peer.done_at is not None and rig.cycle >= peer.done_at + tail):
        peer(rig)
        dev(rig)
        rig.cycle += 1
    return rig


def test_nmea0183_selfcheck_vectors():
    """The source's printed messages through the judge's encoder and decoder."""
    for s in SOURCE_INPUT + SOURCE_OUTPUT:
        body, ck = s[1:-3], s[-2:]
        assert checksum(body) == ck and sentence(body) == s + "\r\n", s
        bits = [0, 1, 1]
        for ch in s + "\r\n":
            bits += [0] + [ord(ch) >> i & 1 for i in range(8)] + [1]
        bits += [1, 1]
        edges = [(i * 250, v) for i, v in enumerate(bits) if i == 0 or bits[i - 1] != v]
        chars, bad = uart_read(edges, RTL_CLK_HZ, len(bits) * 250)
        got, bad2 = sentences(chars)
        assert not bad and not bad2 and [t for t, _ in got] == [s + "\r\n"]
    # the six misprints: a second reading of the rule agrees with checksum()
    for s, ck in SOURCE_WRONG:
        x = 0
        for b in s[1:-3].encode("ascii"):
            x ^= b
        assert "%02X" % x == ck == checksum(s[1:-3]) != s[-2:]
    # a wrong checksum is found, and so is a missing CR
    for t in ("$PSRF105,1*3F\r\n", "$PSRF105,1*3e\r\n", "$PSRF105,1*3E\n"):
        assert sentences([(ord(c), 0) for c in t])[1]


SELF_GROUPS = dict(GROUPS, errors1=(lambda: msgs_errors(11), 0.015), errors2=(lambda: msgs_errors(12), -0.015))


@pj.need_sigrok()
@pytest.mark.parametrize("group", sorted(SELF_GROUPS))
def test_nmea0183_selfcheck_model(group):
    """A device that keeps TASK.md passes every check."""
    make, err = SELF_GROUPS[group]
    msgs = make()
    rig = run_device(msgs, peer_err=err)
    bad = all_problems(rig, msgs)
    assert not bad, show(bad)
    check_decodes(rig, msgs)
    # sigrok reads the peer's own line as what was meant to be sent
    got, problems = sigrok_bytes(rig, RX)
    assert not problems and got == [ord(c) for m in msgs for c in m.wire]


@pj.need_sigrok()
@pytest.mark.parametrize("kw", [dict(err=0.01, turn_ms=4.9, high_ms=0.49), dict(err=-0.01, turn_ms=0.0, high_ms=0.0),
                                dict(err=0.0, quiet_ms=0.19)], ids=["slow", "fast", "gaps"])
def test_nmea0183_selfcheck_limits(kw):
    """So does one at the limits TASK.md gives."""
    msgs = msgs_queries(1)[:3] + msgs_errors(11)[:6]
    rig = run_device(msgs, **kw)
    bad = all_problems(rig, msgs)
    assert not bad, show(bad)
    check_decodes(rig, msgs)


@pj.need_sigrok()
def test_nmea0183_selfcheck_rtl():
    """The slowest device that TASK.md allows ends inside the RTL case's run."""
    case = rtl_case(RTL_CLK_HZ)
    rig = FakeRig(RTL_CLK_HZ)
    peer, = case["models"]
    dev = Device([bytes(case["inbox"][:-1]).decode()], RTL_CLK_HZ, err=0.01, turn_ms=4.9, quiet_ms=0.19, high_ms=0.49)
    while rig.cycle < case["cycles"]:
        peer(rig)
        dev(rig)
        rig.cycle += 1
    case["check"](rig)
    rig.out[0].pop()
    with pytest.raises(AssertionError):
        case["check"](rig)


@pj.need_sigrok()
def test_nmea0183_selfcheck_broken():
    msgs = [query(8, "181813,14,10,2003,00,00")]
    rig = run_device(msgs)
    for copy in broken_copies(rig):
        bad = wire_problems(rig, msgs, copy)
        assert any("the checksum is" in b for b in bad) and any("should be" in b for b in bad), bad
        assert sigrok_bytes(rig, TX, copy)[0] != [ord(c) for c in msgs[0].reply]


WIRE, REPORT, TIMING = wire_problems, report_problems, timing_problems


@pytest.mark.parametrize("name,check,kw", [
    ("idle_low", WIRE, {}), ("msb_first", WIRE, {}), ("lower_case", WIRE, {}), ("short_xor", WIRE, {}),
    ("no_cr", WIRE, {}), ("always_checksum", WIRE, {}), ("no_check", WIRE, {}), ("missing_ok", WIRE, {}),
    ("no_range", WIRE, {}), ("reply_to_bad", WIRE, {}), ("reply_to_setrate", WIRE, {}), ("any_mid", WIRE, {}),
    ("no_check", REPORT, {}), ("missing_ok", REPORT, {}), ("no_range", REPORT, {}), ("any_address", REPORT, {}),
    ("early_verdict", TIMING, {}),
    ("late", TIMING, dict(turn_ms=5.1)), ("gaps", TIMING, dict(quiet_ms=0.22)), ("early", TIMING, dict(turn_ms=-0.06)),
    ("slow bits", TIMING, dict(err=0.013)), ("fast bits", TIMING, dict(err=-0.013)),
    ("high late", TIMING, dict(high_ms=0.55))])
def test_nmea0183_selfcheck_faults(name, check, kw):
    """A device that breaks one rule fails the check that is there for it."""
    msgs = ([query(0, "1,2"), query(1, "3,4", ck=0), other("PSRF203,00,01,00,01"), other("PSRF103,00,00,05,01"),
             other("GPGGA,1")] + msgs_errors(11))
    if name == "early_verdict":
        msgs = [other("PSRF105,1"), query(0, "1,2")]
    rig = run_device(msgs, fault=None if kw else name, **kw)
    assert check(rig, msgs)


@pj.need_sigrok()
def test_nmea0183_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    msgs = [other("PSRF105,1"), query(8, "181813,14")]
    rig = run_fw(msgs, path=str(null))
    assert wire_problems(rig, msgs) and report_problems(rig, msgs) and timing_problems(rig, msgs)
    assert not sigrok_bytes(rig, TX)[0]
