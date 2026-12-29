"""Hidden judge for R2-37 `ltc`: EBU longitudinal time-and-control code (LTC),
25 pictures/s, 2000 bit/s (EBU Tech 3097-E, 3rd edition, part A).

The firmware is two independent halves running at once:
- a time-code generator on uo5: a message in thread 0's inbox (N, the time
  address of the first word, four bytes of user data a word) makes N
  consecutive 80-bit code words, bi-phase mark, the time counting up by one
  picture a word on the 24-hour clock, bit 59 worked out by the firmware;
- a time-code reader on ui3: the judge's Line plays another generator (either
  polarity, joined anywhere, every timing error the source allows) and every
  whole word comes out of an outbox as 9 bytes. Words that lost their sync
  word or a part of themselves must not come out.

No sigrok decoder reads LTC. The judge's own decoder of uo5 (read_line) works
on the recorded edges alone.

Fact ids (KR37.n) are those of facts.md.
"""

import functools
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/ltc.s"
TX = 21                     # uo5, the generator's code signal
RX = 11                     # ui3, the reader's code signal
RTL_CLK_HZ = 1_000_000      # one word is 40 ms; the wire timing stays real
SLOW = RTL_CLK_HZ           # the long decode tests run at this clock too

SYNC = [0, 0] + [1] * 12 + [0, 1]           # bits 64 to 79 (KR37.8)
CELL_US = 500                                # KR37.3, KR37.12
ERR_US = 2.5                                 # KR37.13, KR37.14
WORD_US = 40000                              # KR37.4: one picture
WORD_ERR_US = 2.5                            # TASK.md's own figure
GAP_MIN_US = 2000                            # between two messages (TASK.md)
START_US = 10000                             # a message's first edge (TASK.md)
REPORT_US = 2000                             # a word's 9 bytes (TASK.md)
BREAK_US = 990                               # no edge for this long: a break


# ---------------------------------------------------------------- the code word

def word_bits(time, user):
    """The 80 bits of a code word. time = [pp, ss, mm, hh], each byte the low
    digit in bits 3:0 and the high digit with its flags in bits 7:4; user =
    four bytes, byte k the binary groups 2k+1 (bits 3:0) and 2k+2 (7:4).
    Bit 59 is worked out here (KR37.9), whatever time holds in its place."""
    bits = []
    for t, u in zip(time, user):
        for nib in (t & 15, u & 15, t >> 4, u >> 4):
            bits += [(nib >> i) & 1 for i in range(4)]
    bits[59] = 0
    zeros = sum(1 for i, b in enumerate(bits) if i != 59 and b == 0)
    bits[59] = zeros & 1
    return bits + SYNC


def word_bytes(bits):
    """Bits 0 to 63 as the reader reports them: 8 bytes, bit 0 first, the
    lower-numbered bit in the lower position."""
    return bytes(sum(bits[8 * k + i] << i for i in range(8)) for k in range(8))


def status(bits):
    return sum(1 for b in bits if b == 0) & 1


def bcd(v):
    return (v // 10) << 4 | v % 10


def time_bytes(h, m, s, p, lock=0, iso=0):
    """[pp, ss, mm, hh] with the colour-lock flag (bit 11) and binary group
    flag 27; bits 10, 43 and 58 are zero (KR37.6, KR37.10, KR37.11)."""
    return [bcd(p) | lock << 7, bcd(s) | iso << 7, bcd(m), bcd(h)]


def tick(hmsp):
    """The next picture's time (25 pictures, 24-hour clock)."""
    h, m, s, p = hmsp
    n = ((h * 60 + m) * 60 + s) * 25 + p + 1
    n %= 24 * 3600 * 25
    return (n // 90000, n // 1500 % 60, n // 25 % 60, n % 25)


class Msg:
    """One message to the generator: its inbox bytes and the words due."""

    def __init__(self, hmsp, users, lock=0, iso=0):
        assert 1 <= len(users) <= 255
        self.hmsp, self.users, self.lock, self.iso = hmsp, users, lock, iso
        self.data = [len(users)] + time_bytes(*hmsp, lock, iso) + [b for u in users for b in u]
        self.words = []
        t = hmsp
        for u in users:
            self.words.append(word_bits(time_bytes(*t, lock, iso), u))
            t = tick(t)


def rand_time(rng):
    return (rng.randrange(24), rng.randrange(60), rng.randrange(60), rng.randrange(25))


def rand_user(rng):
    return [rng.choice((0x00, 0xFF, rng.randrange(256), rng.randrange(256), rng.randrange(256)))
            for _ in range(4)]


def rand_msg(rng, n, hmsp=None):
    return Msg(hmsp or rand_time(rng), [rand_user(rng) for _ in range(n)], rng.randrange(2), rng.randrange(2))


def rand_word(rng):
    return word_bits(time_bytes(*rand_time(rng), rng.randrange(2), rng.randrange(2)), rand_user(rng))


# ---------------------------------------------------------------- the judge's decoder (uo5)

class Run:
    """Cells between two breaks: clock edges, the mid edge or None, the bits,
    the levels after the clock edges, and the closing edge (or None)."""

    def __init__(self):
        self.clocks, self.mids, self.bits, self.levels, self.closing, self.last = [], [], [], [], None, None

    def words(self):
        return [self.bits[i:i + 80] for i in range(0, len(self.bits), 80)]


def read_line(edges, clk):
    """(runs, problems) from a recording [(cycle, level), ...] alone. The
    first edge after a break starts a cell (KR37.1): no edge for 375 us or
    more makes a zero, two intervals under 375 us a one, 750 us a break."""
    us = clk / 1e6
    e = edges[1:]
    runs, problems = [], []
    i = 0
    while i < len(e):
        r = Run()
        while True:
            c, lv = e[i]
            d = e[i + 1][0] - c if i + 1 < len(e) else None
            if d is None or d >= 750 * us:                       # nothing follows: the closing edge
                if r.bits:
                    r.closing = c
                else:
                    problems.append("a lone edge at cycle %d" % c)
                r.last = c
                i += 1
                break
            r.clocks.append(c)
            r.levels.append(lv)
            if d < 125 * us:
                problems.append("an interval of %d cycles at %d" % (d, c))
            if d >= 375 * us:
                r.bits.append(0)
                r.mids.append(None)
                i += 1
                continue
            r.bits.append(1)
            r.mids.append(e[i + 1][0])
            d2 = e[i + 2][0] - e[i + 1][0] if i + 2 < len(e) else None
            if d2 is None or d2 >= 750 * us:                     # ends inside its last cell
                r.last = e[i + 1][0]
                i += 2
                break
            if d2 >= 375 * us:
                problems.append("no clock transition after the 'one' at cycle %d" % c)
            i += 2
        if r.bits:
            runs.append(r)
    return runs, problems


def show(bits):
    if len(bits) != 80:
        return "%d bits %s" % (len(bits), "".join(map(str, bits)))
    b = word_bytes(bits)
    return "%02x:%02x:%02x:%02x user %s sync %s bit59 %d" % (
        ((b[7] & 15) << 4 | b[6] & 15), ((b[5] & 15) << 4 | b[4] & 15), ((b[3] & 15) << 4 | b[2] & 15),
        ((b[1] & 15) << 4 | b[0] & 15), " ".join("%02x" % (b[2 * k] >> 4 | b[2 * k + 1] & 0xF0) for k in range(4)),
        "".join(map(str, bits[64:])), bits[59])


def tx_problems(edges, clk, msgs):
    """What is wrong with the content of the generator's line."""
    runs, bad = read_line(edges, clk)
    bad = list(bad)
    if len(runs) != len(msgs):
        bad.append("%d runs of code words on uo5 for %d messages" % (len(runs), len(msgs)))
    for k, r in enumerate(runs):
        words = r.words()
        for n, w in enumerate(words):
            if len(w) != 80:
                bad.append("run %d ends after %d bits of a word" % (k, len(w)))
                continue
            if w[64:] != SYNC:
                bad.append("run %d word %d: bits 64-79 are %s" % (k, n, "".join(map(str, w[64:]))))
            if w.count(0) & 1:
                bad.append("run %d word %d: an odd number of zeros" % (k, n))
            if r.levels[80 * n] != r.levels[0]:
                bad.append("run %d word %d starts in the other direction (KR37.9)" % (k, n))
        if k < len(msgs):
            want = msgs[k].words
            if len(words) != len(want):
                bad.append("run %d has %d words, want %d" % (k, len(words), len(want)))
            for n, (g, w) in enumerate(zip(words, want)):
                if g != w:
                    bad.append("run %d word %d: read %s, want %s" % (k, n, show(g), show(w)))
    return bad


def limits(clk, nominal_us, err_us):
    """The first and last whole cycle count inside nominal +- err."""
    lo, hi = (nominal_us - err_us) * clk / 1e6, (nominal_us + err_us) * clk / 1e6
    return -int(-lo // 1), int(hi // 1)


def tx_timing(edges, clk, ready):
    """What is wrong with the generator's timing. ready[k] = the cycle by
    which message k's first nine bytes were in the inbox."""
    runs, bad = read_line(edges, clk)
    bad = list(bad)
    us = clk / 1e6
    c_lo, c_hi = limits(clk, CELL_US, ERR_US)
    m_lo, m_hi = limits(clk, CELL_US / 2, ERR_US)
    w_lo, w_hi = limits(clk, WORD_US, WORD_ERR_US)
    if len(runs) != len(ready):
        bad.append("%d runs of code words for %d messages" % (len(runs), len(ready)))
    prev = None
    for k, r in enumerate(runs):
        ends = r.clocks[1:] + ([r.closing] if r.closing is not None else [])
        for i, (a, b) in enumerate(zip(r.clocks, ends)):
            if not c_lo <= b - a <= c_hi:
                bad.append("run %d bit %d: a clock period of %.2f us (500 +- 2.5)" % (k, i, (b - a) / us))
        for i, (a, m) in enumerate(zip(r.clocks, r.mids)):
            if m is not None and not m_lo <= m - a <= m_hi:
                bad.append("run %d bit %d: the 'one' transition after %.2f us (250 +- 2.5)" % (k, i, (m - a) / us))
        marks = (r.clocks + ([r.closing] if r.closing is not None else []))[::80]
        for i, (a, b) in enumerate(zip(marks, marks[1:])):
            if not w_lo <= b - a <= w_hi:
                bad.append("run %d word %d lasts %.2f us (40000 +- 2.5)" % (k, i, (b - a) / us))
        if prev is not None and r.clocks[0] - prev < GAP_MIN_US * us:
            bad.append("run %d starts %.1f us after the last edge (at least 2000)" % (k, (r.clocks[0] - prev) / us))
        if k < len(ready):
            if r.clocks[0] - max(ready[k], prev or 0) > START_US * us:
                bad.append("run %d starts %.1f us after it could (at most 10000)"
                           % (k, (r.clocks[0] - max(ready[k], prev or 0)) / us))
        prev = r.last
    return bad


# ---------------------------------------------------------------- the other generator (ui3)

class Line:
    """The code signal on ui3, built cell by cell with the source's largest
    timing errors, and the reports due. `jitter`: none, plus, minus, random."""

    def __init__(self, clk, rng, jitter="random", level=0):
        self.clk, self.rng, self.jitter = clk, rng, jitter
        self.us = clk / 1e6
        self.lim = int(ERR_US * self.us)
        self.cell = int(round(CELL_US * self.us))
        assert self.cell % 2 == 0
        self.edges = [(0, level)]
        self.t = 0
        self.open = False           # cells were sent since the last rest
        self.due = []               # (9 bytes, earliest cycle, the word's end)

    def _toggle(self, c):
        self.edges.append((c, self.edges[-1][1] ^ 1))

    def _err(self):
        j = self.jitter
        return {"none": 0, "plus": self.lim, "minus": -self.lim}.get(
            j, self.rng.choice((-self.lim, self.lim, self.rng.randint(-self.lim, self.lim))))

    def rest(self, us):
        """The line stays still (after the clock edge that ends the last cell)."""
        if self.open:
            self._toggle(self.t)
            self.open = False
        self.t += int(round(us * self.us))
        return self

    def cells(self, bits, no_clock=(), no_mid=()):
        """Bit cells; the transitions named are left out. Returns the cycle
        of the last cell's 'one' transition (or its start)."""
        self.open = True
        last = self.t
        for i, b in enumerate(bits):
            last = self.t
            if i not in no_clock:
                self._toggle(self.t)
            if b:
                last = self.t + self.cell // 2 + self._err()
                if i not in no_mid:
                    self._toggle(last)
            self.t += self.cell + self._err()
        return last

    def word(self, bits, report=True, hold=None, no_clock=()):
        """A code word; report: whether the reader must give it. hold=(a, b):
        the line does not move from cell a's start until cell b's."""
        nc, nm = set(no_clock), set()
        if hold:
            nc |= set(range(hold[0], hold[1]))
            nm |= set(range(hold[0], hold[1]))
        last = self.cells(bits, nc, nm)
        if report:
            self.due.append((word_bytes(bits) + bytes([status(bits)]), last, self.t))
        return self

    def tail(self, bits, n, mid=False):
        """The last n cells of a word: the line is joined inside it. With mid
        the first transition is the middle one of a 'one'."""
        part = bits[80 - n:]
        assert 16 <= n < 80 and (not mid or part[0] == 1)
        self.cells(part, (0,) if mid else ())
        return self


class Player:
    """Plays a Line on a ui pin, through the Rig interface only."""

    def __init__(self, edges, pin=RX):
        self.edges, self.pin, self.i, self.next = edges, pin, 0, 0

    def __call__(self, rig):
        c = rig.cycle
        while c >= self.next:
            rig.set_ext(self.pin, self.edges[self.i][1])
            self.i += 1
            self.next = self.edges[self.i][0] if self.i < len(self.edges) else float("inf")


def rx_problems(out, due, at=None, clk=None):
    """What is wrong with the reader's reports. out = {0: [...], 1: [...]}."""
    bad = []
    if out[0] and out[1]:
        return ["bytes in both outboxes (%d and %d): the reports come from one" % (len(out[0]), len(out[1]))]
    t = 0 if out[0] else 1
    got = [bytes(out[t][i:i + 9]) for i in range(0, len(out[t]), 9)]
    want = [d[0] for d in due]
    if got != want:
        n = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
        bad.append("%d reports (%d bytes), want %d; the first difference is report %d: got %s, want %s" % (
            len(got), len(out[t]), len(want), n, got[n].hex() if n < len(got) else "none",
            want[n].hex() if n < len(want) else "none"))
    elif at is not None:
        for i, (_, first, end) in enumerate(due):
            a, b = at[t][9 * i], at[t][9 * i + 8]
            if a < first:
                bad.append("report %d starts %d cycles before the word's last transition" % (i, first - a))
            if b > end + REPORT_US * clk / 1e6:
                bad.append("report %d is complete %.0f us after the word's end (at most 2000)"
                           % (i, (b - end) * 1e6 / clk))
    return bad


# ---------------------------------------------------------------- the cases

def published_word():
    """ITU-R BR.780-2, figure 3b, the 25-frame example, read off the drawn
    waveform (KR37.18)."""
    return [int(c) for c in "1001100101000111100110001011001110010100101001111100111001000001" "0011111111111101"]


def line_basic(clk, seed, words=2, tail=20, mid=False, jitter="random", level=0):
    rng = random.Random(seed)
    ln = Line(clk, rng, jitter, level).rest(2000)
    if tail:
        w = rand_word(rng)
        while mid and w[80 - tail] != 1:
            w = rand_word(rng)
        ln.tail(w, tail, mid)
    for _ in range(words):
        ln.word(rand_word(rng))
    return ln.rest(3000)


def case_fast(clk):
    """At 60 and 50 MHz: over midnight, and a line joined 20 bits before a word."""
    rng = random.Random(3701)
    msgs = [Msg((23, 59, 59, 24), [rand_user(rng), rand_user(rng)], 1, 1)]
    return msgs, [], line_basic(clk, 3702)


ROLL = [(0, 0, 0, 0), (0, 0, 0, 9), (12, 34, 56, 19), (1, 2, 3, 24), (4, 5, 9, 24), (7, 8, 59, 24),
        (3, 9, 59, 24), (8, 59, 59, 24), (9, 59, 59, 24), (19, 59, 59, 24), (22, 59, 59, 24), (23, 59, 59, 23)]


def case_roll(clk):
    """Every carry of the time address, two or three words each."""
    rng = random.Random(3710)
    msgs = [rand_msg(rng, 3 if h[0] == 23 else 2, h) for h in ROLL]
    ln = Line(clk, rng, "plus", 1).rest(2500)
    ln.word(published_word())
    t = (23, 59, 59, 20)
    for _ in range(12):                                  # a reader follows consecutive words
        ln.word(word_bits(time_bytes(*t, 1, 0), rand_user(rng)))
        t = tick(t)
    ln.rest(5000)
    ln.jitter = "minus"
    w = rand_word(rng)
    while w[33] != 1:
        w = rand_word(rng)
    ln.tail(w, 47, True)                                  # joined in the middle of a 'one'
    for _ in range(8):
        ln.word(rand_word(rng))
    return msgs, [], ln.rest(3000)


def case_random(clk):
    """Random messages of 1 to 9 words; two more sent while the generator is
    idle; the reader's line joined at several places."""
    rng = random.Random(3720)
    msgs = [rand_msg(rng, n) for n in (1, 1, 5, 9, 1, 4)]
    msgs.append(Msg((0, 0, 0, 0), [[0, 0, 0, 0]]))
    msgs.append(Msg((15, 55, 55, 15), [[255] * 4] * 2, 1, 1))
    late = [rand_msg(rng, 3), rand_msg(rng, 2)]
    ln = Line(clk, rng, "random", 0).rest(2000)
    for n, mid in ((16, False), (79, False), (64, True), (0, False), (31, True)):
        if n:
            w = rand_word(rng)
            while mid and w[80 - n] != 1:
                w = rand_word(rng)
            ln.tail(w, n, mid)
        for _ in range(rng.randrange(2, 6)):
            ln.word(rand_word(rng))
        ln.rest(rng.randrange(2000, 9000))
    return msgs, late, ln.rest(1000)


def case_long(clk):
    """The longest message, 255 words, over a minute and an hour."""
    rng = random.Random(3730)
    return [rand_msg(rng, 255, (9, 59, 55, 3))], [], line_basic(clk, 3731, 40, 0, level=1)


def case_err_sync(clk):
    """Each of the 16 sync bits wrong in turn: that word is not reported, the
    next one is."""
    rng = random.Random(3740)
    ln = Line(clk, rng, "random", 0).rest(2000)
    ln.word(rand_word(rng))
    for i in range(16):
        w = rand_word(rng)
        w[64 + i] ^= 1
        ln.word(w, report=False).word(rand_word(rng))
    return [rand_msg(rng, 2)], [], ln.rest(3000)


def case_err_bits(clk):
    """One bit of 0 to 63 wrong: the number of zeros is odd and the report
    says so (status 1)."""
    rng = random.Random(3750)
    ln = Line(clk, rng, "random", 1).rest(2000)
    for i in (0, 63, 59, 7, 8, 31, 32, 48) + tuple(rng.sample(range(64), 6)):
        w = rand_word(rng)
        w[i] ^= 1
        assert status(w) == 1
        ln.word(w).word(rand_word(rng))
    return [rand_msg(rng, 2)], [], ln.rest(3000)


def two_zeros(w):
    return next((i for i in range(20, 60) if w[i] == 0 and w[i + 1] == 0), None)


def case_err_breaks(clk):
    """Words that lose a part: drop-outs inside a word and over a word's end,
    one lost clock transition, cells cut out. None is reported, the next
    whole word is."""
    rng = random.Random(3760)
    ln = Line(clk, rng, "random", 0).rest(2000)
    ln.word(rand_word(rng))
    for a, b in ((30, 34), (1, 5), (40, 64), (5, 60), (56, 63)):
        ln.word(rand_word(rng), report=False, hold=(a, b)).word(rand_word(rng))
    ln.word(rand_word(rng), report=False, hold=(50, 80)).word(rand_word(rng))
    ln.word(rand_word(rng), report=False, hold=(72, 80)).word(rand_word(rng)).word(rand_word(rng))
    w = rand_word(rng)
    while w[37] != 1:
        w = rand_word(rng)
    # the line comes back with the middle transition of a 'one'
    ln.cells(w, set(range(20, 38)), set(range(20, 37)))
    ln.word(rand_word(rng))
    for _ in range(3):
        w = rand_word(rng)
        while two_zeros(w) is None:
            w = rand_word(rng)
        ln.word(w, report=False, no_clock=(two_zeros(w) + 1,)).word(rand_word(rng))
    for a, n in ((10, 1), (33, 8), (1, 40)):
        w = rand_word(rng)
        ln.cells(w[:a] + w[a + n:])
        ln.word(rand_word(rng))
    ln.word(rand_word(rng))
    return [rand_msg(rng, 2)], [], ln.rest(3000)


def case_rtl(clk):
    rng = random.Random(3770)
    msgs = [rand_msg(rng, 2, (19, 59, 59, 24))]
    return msgs, [], line_basic(clk, 3771, 2, 16, level=1)


CASES = {"fast": case_fast, "roll": case_roll, "random": case_random, "long": case_long,
         "err_sync": case_err_sync, "err_bits": case_err_bits, "err_breaks": case_err_breaks, "rtl": case_rtl}


# ---------------------------------------------------------------- running

def tx_time_us(msgs):
    """The longest the generator may take over messages queued together."""
    return sum(START_US + len(m.words) * WORD_US for m in msgs)


@functools.lru_cache(maxsize=None)
def recording(name, clk, path=None):
    """(rig, messages, ready, line): one case on the golden model."""
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("the firmware %s does not exist" % path, pytrace=False)
    msgs, late, line = CASES[name](clk)
    rig = pj.Rig(path, clk, max_words=512)
    rig.add(Player(line.edges))
    us = clk / 1e6
    ready = []
    for m in msgs:
        rig.send(m.data)
        ready.append(9 * pj.HOST_GAP)
    end = tx_time_us(msgs) * us
    for m in late:                          # sent 7 ms after the last word at its latest
        rig.run(cycles=int(end + 7000 * us) - rig.cycle)
        rig.send(m.data)
        ready.append(rig.cycle + 9 * pj.HOST_GAP)
        end = rig.cycle + tx_time_us([m]) * us
    end = max(end, line.t) + 5000 * us
    rig.run(cycles=int(end) - rig.cycle)
    return rig, msgs + late, ready, line


def check_content(name, clk):
    rig, msgs, _, line = recording(name, clk)
    bad = tx_problems(rig.edges(TX), clk, msgs)
    assert not bad, "generator (uo5): " + "; ".join(bad[:6])
    bad = rx_problems(rig.out, line.due, rig.out_at, clk)
    assert not bad, "reader (ui3): " + "; ".join(bad[:6])


# ---------------------------------------------------------------- the firmware's tests

def test_ltc_fits():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "the firmware %s does not exist" % path
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    reports = [("no -D", p.returncode == 0, p.stdout + p.stderr)]
    for clk in pj.CLOCKS:
        _, _, words = pj.assemble(path, clk, max_words=512)
        assert words <= 512
        reports.append((clk,) + pj.check_timing(path, clk))
    for what, ok, report in reports:
        assert ok, "%s: %s" % (what, report)
        faults = [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
        assert not faults, "%s: %s" % (what, "\n".join(faults))
    pj.assemble(path, SLOW, max_words=512)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ltc_decodes(clk_hz):
    check_content("fast", clk_hz)


@pytest.mark.parametrize("name", ["roll", "random", "long"])
def test_ltc_decodes_slow_clock(name):
    check_content(name, SLOW)


@pytest.mark.parametrize("name,clk_hz", [("fast", pj.CLOCKS[0]), ("fast", pj.CLOCKS[1]), ("random", SLOW),
                                         ("roll", SLOW)])
def test_ltc_timing(name, clk_hz):
    rig, _, ready, _ = recording(name, clk_hz)
    bad = tx_timing(rig.edges(TX), clk_hz, ready)
    assert not bad, "; ".join(bad[:6])


@pytest.mark.parametrize("name", ["err_sync", "err_bits", "err_breaks"])
def test_ltc_errors(name):
    check_content(name, SLOW)


# ---------------------------------------------------------------- broken copies

FAR = 1 << 60


def flip_from(edges, c):
    """The level inverted from cycle c on: an edge at c goes away, or a new
    one appears there; every other edge stays where it is."""
    return [x for x in pj.invert(edges, c, FAR) if x[0] < FAR]


def content_copies(edges, clk):
    """(name, copy): one transition removed or added, at the recording's own
    edges or a quarter into the source's middle window."""
    r = read_line(edges, clk)[0][0]
    out = []
    for name, span in (("data", range(1, 64)), ("sync", range(64, 79))):
        one = next(i for i in span if r.bits[i] == 1)
        zero = next(i for i in span if r.bits[i] == 0)
        out.append((name + ": a 'one' loses its middle transition", flip_from(edges, r.mids[one])))
        out.append((name + ": a 'zero' gains one", flip_from(edges, r.clocks[zero] + int(250 * clk / 1e6))))
        out.append((name + ": a clock transition is lost", flip_from(edges, r.clocks[zero])))
    return out


def timing_copies(edges, clk, ready):
    """(name, copy): each limit just broken, placed from the edge before it
    and the limit, never from where the firmware put the edge itself."""
    runs = read_line(edges, clk)[0]
    r = runs[0]
    us = clk / 1e6
    out = []
    lo, hi = limits(clk, CELL_US, ERR_US)
    for i in (1, 40, 79):
        a, c = r.clocks[i - 1], r.clocks[i]
        out.append(("clock period %d too long" % i, pj.invert(edges, c, a + hi + 1)))
        out.append(("clock period %d too short" % i, pj.invert(edges, a + lo - 1, c)))
    lo, hi = limits(clk, CELL_US / 2, ERR_US)
    for i in (next(i for i in range(64) if r.bits[i]), 70, 79):
        a, c = r.clocks[i], r.mids[i]
        out.append(("'one' %d too late" % i, pj.invert(edges, c, a + hi + 1)))
        out.append(("'one' %d too early" % i, pj.invert(edges, a + lo - 1, c)))
    long_run = next((q for q in runs if len(q.bits) >= 160), None)
    if long_run is not None:                  # 6.5 us a word: over 40 ms + 2.5 us from 40 ms - 2.5 us
        for name, f in (("slow", 1 + 6.5 / WORD_US), ("fast", 1 - 6.5 / WORD_US)):
            out.append(("every word %s by 6.5 us" % name, [(int(round(c * f)), v) for c, v in edges]))
    first = r.clocks[0]
    move = max(ready[0], 0) + int(START_US * us) + 1 - first
    out.append(("the first message starts late", [edges[0]] + [(c + move, v) for c, v in edges[1:]]))
    if len(runs) > 1:
        move = runs[0].last + int(GAP_MIN_US * us) - 1 - runs[1].clocks[0]
        out.append(("a gap under 2 ms", [(c + (move if c >= runs[1].clocks[0] else 0), v) for c, v in edges]))
    return out


def check_copies(edges, clk, msgs, ready):
    sent = [m.words for m in msgs]
    assert [r.words() for r in read_line(edges, clk)[0]] == sent
    for name, copy in content_copies(edges, clk):
        assert [r.words() for r in read_line(copy, clk)[0]] != sent, name
        assert tx_problems(copy, clk, msgs), name
    for name, copy in timing_copies(edges, clk, ready):
        assert tx_timing(copy, clk, ready), name


def test_ltc_broken():
    rig, msgs, ready, line = recording("random", SLOW)
    bad = tx_problems(rig.edges(TX), SLOW, msgs) + tx_timing(rig.edges(TX), SLOW, ready)
    assert not bad, "; ".join(bad[:6])
    check_copies(rig.edges(TX), SLOW, msgs, ready)
    bad = rx_problems(rig.out, line.due)
    assert not bad, bad
    t = 0 if rig.out[0] else 1
    for i in (0, 8, len(rig.out[t]) - 1):
        out = {t: list(rig.out[t]), 1 - t: []}
        out[t][i] ^= 1
        assert rx_problems(out, line.due)


# ---------------------------------------------------------------- self-checks, no firmware

def device(msgs, clk, late=0, cell=None, first_us=50, gap_us=4000, closing=True):
    """A right generator's edges: cell(i) = (clock period error, 'one' error)
    in cycles for the i-th cell of a run."""
    us = clk / 1e6
    n, lv = int(CELL_US * us), 0
    e, t = [(0, 0)], int(first_us * us)
    ready = []
    for k, m in enumerate(msgs):
        if late and k >= len(msgs) - late:
            t += int(20000 * us)
            ready.append(t - int(first_us * us))
        else:
            ready.append(9 * pj.HOST_GAP if clk == SLOW else 0)
        bits = [b for w in m.words for b in w]
        for i, b in enumerate(bits):
            dc, dm = cell(i) if cell else (0, 0)
            lv ^= 1
            e.append((t, lv))
            if b:
                lv ^= 1
                e.append((t + n // 2 + dm, lv))
            t += n + dc
        if closing:
            lv ^= 1
            e.append((t, lv))
        t = e[-1][0] + int(gap_us * us)
    return e, ready


def devices(clk):
    """Right generators at both ends and in the middle of every limit."""
    q = int(ERR_US * clk / 1e6)
    rng = random.Random(7)
    walk = [rng.randint(-q, q) for _ in range(40)]
    return {
        "nominal": {},
        "alternate, long first": dict(cell=lambda i: (q if i % 2 == 0 else -q, q if i % 3 else -q)),
        "alternate, short first": dict(cell=lambda i: (-q if i % 2 == 0 else q, -q), closing=False),
        "long words, latest": dict(cell=lambda i: (q if i % 80 == 39 else 0, q), first_us=10000, gap_us=10000),
        "short words, earliest": dict(cell=lambda i: (-q if i % 80 == 0 else 0, -q), first_us=1, gap_us=2000,
                                      closing=False),
        "random": dict(cell=lambda i: (walk[i % 80 % 40] * (1 if i % 80 < 40 else -1), walk[i % 37])),
    }


def reader(edges, clk, half_us=375, break_us=760, strict=True, check_sync=True, need=80, parity=True):
    """A reader written from TASK.md's rules, for the self-checks: the
    reports, and the cycle of each. The options cover the freedom TASK.md
    leaves (and, in the self-check, the mistakes it does not)."""
    us = clk / 1e6
    out, at = [], []
    last, pend, hist, n = None, False, [], 0
    for c, _ in edges[1:]:
        d = None if last is None else c - last
        last = c
        if d is None or d >= break_us * us:
            pend, hist, n = False, [], 0
            continue
        if d < half_us * us:
            if not pend:
                pend = True
                continue
            bit = 1
        else:
            if pend and strict:
                hist, n = [], 0
            bit = 0
        pend = False
        hist = (hist + [bit])[-80:]
        n += 1
        if hist[-16:] == SYNC or (not check_sync and n == 80):
            if n >= need and len(hist) == 80:
                out += list(word_bytes(hist)) + [status(hist) if parity else 0]
                at += [c + 1] * 9
            n = 0
    return out, at


class FakeRig:
    """A finished run made of a right device's edges and reports."""

    def __init__(self, clk, edges, out, at):
        self.clk_hz, self._e, self.out, self.out_at = clk, edges, {0: [], 1: out}, {0: [], 1: at}

    def edges(self, pin):
        assert pin == TX
        return self._e


def test_ltc_selfcheck_vectors():
    # EBU 3097-E figure 1: 1 0 1 1 0 1 1 0, the first edge rising (KR37.2)
    ln = Line(SLOW, random.Random(0), "none", 0).rest(1000)
    ln.cells([1, 0, 1, 1, 0, 1, 1, 0])
    ln.rest(2000)
    halves = "".join(str([v for c, v in ln.edges if c <= 1000 + 250 * h + 125][-1]) for h in range(16))
    assert halves == "10" "11" "01" "01" "00" "10" "10" "11"
    runs, bad = read_line(ln.edges, SLOW)
    assert not bad and [r.bits for r in runs] == [[1, 0, 1, 1, 0, 1, 1, 0]]
    # ITU-R BR.780-2 figure 3b: a whole 25-frame word, 23:59:59 picture 29
    w = published_word()
    assert w[64:] == SYNC and status(w) == 0
    users = [0xE9, 0xC1, 0xE2, 0x87]
    assert word_bits([0x29, 0x59 | 0x80, 0x59, 0x23], users) == w
    assert word_bytes(w).hex() == "99e219cd29e57382"
    # the drawn transitions: half (S) and whole (W) intervals from bit 0's start
    drawn = ("SSWWSSSSWWSSWSSWWWSSSSSSSSWWSSSSWWWSSWSSSSWWSSSSSSWWSSWSSWWSSWSSWWSSSSSSSSSSWWSSSSSSWWSSWWWWWSS"
             "WWSSSSSSSSSSSSSSSSSSSSSSSSWSS")
    ln = Line(SLOW, random.Random(0), "none", 0).rest(1000).word(w).rest(2000)
    iv = [b[0] - a[0] for a, b in zip(ln.edges[1:], ln.edges[2:])]
    assert "".join("S" if d == 250 else "W" for d in iv) == drawn
    assert reader(ln.edges, SLOW)[0] == list(word_bytes(w)) + [0]
    # every bit place of EBU 3097-E figure 2 (KR37.5 to KR37.7), written out here again
    place = {"p": [0, 1, 2, 3, 8, 9], "s": [16, 17, 18, 19, 24, 25, 26], "m": [32, 33, 34, 35, 40, 41, 42],
             "h": [48, 49, 50, 51, 56, 57]}
    weight = [1, 2, 4, 8, 10, 20, 40]
    rng = random.Random(5)
    for _ in range(300):
        h, m, s, p = rand_time(rng)
        lock, iso, u = rng.randrange(2), rng.randrange(2), rand_user(rng)
        b = word_bits(time_bytes(h, m, s, p, lock, iso), u)
        for k, v in (("p", p), ("s", s), ("m", m), ("h", h)):
            assert sum(w * b[i] for w, i in zip(weight, place[k])) == v
        assert (b[11], b[27], b[10], b[43], b[58]) == (lock, iso, 0, 0, 0)
        groups = [sum(b[8 * g + 4 + i] << i for i in range(4)) for g in range(8)]
        assert [groups[2 * k] | groups[2 * k + 1] << 4 for k in range(4)] == u
        odd = sum(1 for i in range(64) if i != 59 and b[i] == 0) & 1
        assert b[59] == odd and status(b) == 0
    assert tick((23, 59, 59, 24)) == (0, 0, 0, 0) and tick((9, 59, 59, 24)) == (10, 0, 0, 0)


@pytest.mark.parametrize("clk", [SLOW, pj.CLOCKS[0], pj.CLOCKS[1]])
def test_ltc_selfcheck_model(clk):
    names = ["roll", "random", "rtl"] if clk == SLOW else ["fast"]
    for name in names:
        msgs, late, _ = CASES[name](clk)
        for what, kw in devices(clk).items():
            e, ready = device(msgs + late, clk, len(late), **kw)
            assert not tx_problems(e, clk, msgs + late), (name, what)
            assert not tx_timing(e, clk, ready), (name, what)
            check_copies(e, clk, msgs + late, ready)


@pytest.mark.parametrize("name,clk", [("fast", c) for c in pj.CLOCKS] + [
    (n, SLOW) for n in ("roll", "random", "long", "err_sync", "err_bits", "err_breaks", "rtl")])
def test_ltc_selfcheck_reader(name, clk):
    """The reports due are what any reader made to TASK.md's rules gives,
    wherever it puts the thresholds TASK.md leaves open; readers that skip a
    rule give something else in the case made for it."""
    line = CASES[name](clk)[2]
    iv = [(b[0] - a[0]) * 1e6 / clk for a, b in zip(line.edges, line.edges[1:])][1:]
    assert all(244.9 <= d <= 255.1 or 497.4 <= d <= 502.6 or d >= BREAK_US for d in iv), "an interval TASK.md rules out"
    assert line.edges[1][0] >= 2000 * clk / 1e6
    for half in (256, 375, 497):
        for brk in (503, 760, 989):
            for strict in (True, False):
                out, at = reader(line.edges, clk, half, brk, strict)
                bad = rx_problems({0: [], 1: out}, line.due, {0: [], 1: at}, clk)
                assert not bad, (half, brk, strict, bad)
    late = [c + 2001 * clk // 1000000 for c in at]
    assert rx_problems({0: [], 1: out}, line.due, {0: [], 1: late}, clk)
    wrong = {"err_sync": dict(check_sync=False), "err_bits": dict(parity=False), "err_breaks": dict(need=16)}
    if name in wrong:
        assert rx_problems({0: [], 1: reader(line.edges, clk, **wrong[name])[0]}, line.due)


def test_ltc_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs, ready, line = recording("rtl", SLOW, str(null))
    assert tx_problems(rig.edges(TX), SLOW, msgs)
    assert tx_timing(rig.edges(TX), SLOW, ready)
    assert rx_problems(rig.out, line.due)
    # and the Player put the line on ui3 as built (a line that rests high is
    # high from the first cycle on)
    got = [c for c, _ in rig.edges(RX) if c > 1]
    want = [c for c, _ in line.edges][1:]
    assert len(got) == len(want) and all(0 <= g - w <= 1 for g, w in zip(got, want))


# ---------------------------------------------------------------- the RTL case

def needs_512():
    try:
        pj.assemble(pj.fw_path(FW), RTL_CLK_HZ, max_words=256)
        return False
    except FileNotFoundError:
        return False
    except ValueError:
        return True


def rtl_case(clk_hz=RTL_CLK_HZ):
    """Two words out (19:59:59:24 and 20:00:00:00) and two words in, joined
    16 bits before the first, at RTL_CLK_HZ. The host reads both outboxes."""
    msgs, _, line = CASES["rtl"](clk_hz)
    us = clk_hz / 1e6
    inbox = [b for m in msgs for b in m.data]
    assert len(inbox) <= 16

    def check(rig):
        bad = tx_problems(rig.edges(TX), rig.clk_hz, msgs) + tx_timing(rig.edges(TX), rig.clk_hz, [0] * len(msgs))
        assert not bad, "generator (uo5): " + "; ".join(bad[:6])
        bad = rx_problems(rig.out, line.due)
        assert not bad, "reader (ui3): " + "; ".join(bad[:6])

    cycles = int(max(tx_time_us(msgs) * us, line.due[-1][2] + REPORT_US * us + 9 * 2000) + 5000)
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox, models=[Player(line.edges)], cycles=cycles,
                pins={"ltc_out": TX, "ltc_in": RX}, max_words=512 if needs_512() else 256, drain=True, check=check)


def test_ltc_selfcheck_rtl_check():
    """The RTL case's check passes a right device and fails a broken one."""
    case = rtl_case()
    assert case["cycles"] < 150_000
    msgs, _, line = case_rtl(SLOW)
    e, _ = device(msgs, SLOW)
    out, at = reader(line.edges, SLOW)
    case["check"](FakeRig(SLOW, e, out, at))
    with pytest.raises(AssertionError):
        case["check"](FakeRig(SLOW, content_copies(e, SLOW)[0][1], out, at))
    with pytest.raises(AssertionError):
        case["check"](FakeRig(SLOW, e, out[:-1], at))


def test_ltc_rtl_case():
    """rtl_case() on the golden model, the way the RTL bench runs it."""
    path = pj.fw_path(FW)
    assert os.path.exists(path), "the firmware %s does not exist" % path
    case = rtl_case()
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
