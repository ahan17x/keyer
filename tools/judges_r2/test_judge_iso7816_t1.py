"""Judge for round 2, order 8: iso7816_t1, the ISO/IEC 7816-3 T=1 block
protocol as ETSI TS 102 221 V15.0.0 clauses 7.2.1 and 7.2.3 define it.

Keyer is the card (UICC). The judge's models are the terminal (it supplies
CLK, sends the first block and every block after an answer, makes errors and
asks for repeats) and the host behind the card (it reads the outbox and
supplies the answers). The verdict is read from the recorded pads: decode()
turns the edges of I/O into characters and blocks, the etu is taken from the
recorded edges of CLK, and Oracle works out from the terminal's blocks *as
decoded* what the card had to answer. Rows KR8.n are facts.md's.

- fits: 60 and 50 MHz, at most 512 words, no LATE, UNBOUNDED or LIMIT line;
- decodes: every block of the card is the one the source requires, and both
  hosts have the other's bytes;
- timing: bit edges, character spacing, block guard and waiting time;
- errors: invalid blocks get the R-block (or the repeated S-block) required;
- broken: an edited recording does not decode to the same;
- self-checks without firmware.
"""

import bisect
import collections
import functools
import os
import random
import re
import subprocess
import sys

import pytest

for _p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),):
    if os.path.exists(os.path.join(_p, "proto_judge.py")):
        sys.path.insert(0, _p)
import proto_judge as pj  # noqa: E402

FW = "round2/iso7816_t1.s"
IO = 4                      # uio4: contact C7, open drain with the judge's pull-up
CLK = 11                    # ui3: contact C3, from the terminal
MAX_LEN = 254               # KR8.13
CLOCKS_PER_ETU = (372, 64, 32)      # rate byte 0, 1, 2: F/D = 372/1, 512/8, 512/16 (KR8.4, KR8.5)
IFSD0 = 32                  # KR8.13
BGT = 22                    # etu, KR8.10
CWT = 12                    # etu: 11 + 2**CWI with CWI = 0 (KR8.9, KR8.12)
BWT_CLOCKS = 960 * 372      # BWI = 0; BWT = 11 etu + 2**BWI * 960 * 372 / f (KR8.11, KR8.12)
START_CLOCKS = 1500         # CLK periods from the start of a run to the first block
FAULTY = r"^\s*(LATE|UNBOUNDED|LIMIT)\b"      # a line of --check-timing's report, waived or not
SPLIT = 17                  # etu between leading edges: more is a new block (12 < 17 < 22)

RESYNCH, IFS, ABORT, WTX, RESP = 0xC0, 0xC1, 0xC2, 0xC3, 0x20


# ---------------------------------------------------------------- blocks

def lrc(data):
    x = 0
    for b in data:
        x ^= b
    return x


def block(pcb, inf=b"", nad=0, length=None, edc=None):
    b = bytes([nad, pcb, len(inf) if length is None else length]) + bytes(inf)
    return b + bytes([lrc(b) if edc is None else edc])


def parity(b):
    return bin(b).count("1") & 1


def chars(data, flip=()):
    """[(byte, parity bit)]: even parity, wrong at the indices in flip."""
    return [(b, parity(b) ^ (1 if i in flip else 0)) for i, b in enumerate(data)]


class Bad(Exception):
    """The run or the recording is not what the source requires."""


# ---------------------------------------------------------------- the terminal

class Terminal:
    """CLK, and the terminal's side of I/O. `script(t)` is a generator over
    the helpers below. Runs on the Rig interface only."""

    def __init__(self, clk_hz, rate, f_hz, ifsc, script, seed=1, jitter=0.0, spacing=(11.0, 11.8), bgt=(22.05, 30)):
        self.ifsc = ifsc
        self.half = clk_hz / (2.0 * f_hz)
        self.etu = CLOCKS_PER_ETU[rate] * clk_hz / f_hz
        self.bwt = 11 * self.etu + BWT_CLOCKS * clk_hz / f_hz
        self.start = START_CLOCKS * clk_hz / f_hz
        self.rng = random.Random(seed)
        self.jitter, self.spacing, self.bgt = jitter, spacing, bgt
        self.k = 0
        self.clk_next = 0
        self.wake = 0
        self.rig = None
        self.sent, self.fail, self.done, self.electrical = [], None, False, None
        self.lead = None                # the last leading edge on the line, either side's
        self.ns = 0                     # N(S) of the next I-block the terminal sends
        self.nr = 0                     # N(S) of the next I-block it expects
        self.gen = self._run(script)

    @property
    def next(self):
        return min(self.clk_next, self.wake)

    def __call__(self, rig):
        c = rig.cycle
        if c >= self.clk_next:
            rig.set_ext(CLK, self.k & 1)
            self.k += 1
            self.clk_next = int(round(self.k * self.half))
        if c >= self.wake and not self.done:
            self.rig = rig
            try:
                self.wake = next(self.gen)
            except StopIteration:
                self.done, self.wake = True, float("inf")
                rig.set_ext(IO, 1)

    def _run(self, script):
        self.rig.set_ext(IO, 1)
        yield int(self.start)
        try:
            yield from script(self)
        except Bad as e:
            self.fail = str(e)

    def _look(self, sending):
        d, v = self.rig.driven(IO), self.rig.level(IO)
        if d and v and not self.electrical:
            self.electrical = "the card drives I/O high at cycle %d" % self.rig.cycle
        if d and sending and not self.electrical:
            self.electrical = "the card drives I/O at cycle %d, while the terminal sends" % self.rig.cycle
        return v

    def send(self, cs, bgt=None, stop=None):
        """Send the characters cs (at most `stop` of them), the first one
        `bgt` etu after the last leading edge on the line."""
        now = self.rig.cycle
        t0 = now + 2 if self.lead is None else \
            max(now + 2, self.lead + (bgt or self.rng.uniform(*self.bgt)) * self.etu)
        cs = cs[:stop]
        self.sent.append(list(cs))
        for i, (b, p) in enumerate(cs):
            self.lead = t0
            bits = [0] + [(b >> k) & 1 for k in range(8)] + [p, 1]
            for n, v in enumerate(bits):
                j = self.rng.choice((-1, 1)) * self.jitter if n else 0
                yield int(round(t0 + (n + j) * self.etu))
                self.rig.set_ext(IO, v)
                if n < 10:
                    yield int(t0 + (n + 0.5) * self.etu)
                    self._look(True)
            t0 = t0 + self.rng.uniform(*self.spacing) * self.etu

    def recv(self):
        """The card's next block as bytes; Bad if it does not come within BWT
        or is not a valid block."""
        out, ok, limit = [], True, self.lead + self.bwt
        while True:
            while self._look(False):
                if self.rig.cycle > limit:
                    raise Bad("no answer within BWT to the terminal's block %d" % len(self.sent) if not out else
                              "the card's answer to block %d stops after %d characters" % (len(self.sent), len(out)))
                yield self.rig.cycle + 2
            t0 = self.lead = self.rig.cycle
            v = 0
            for n in range(1, 10):
                yield int(t0 + (n + 0.5) * self.etu)
                v |= self._look(False) << (n - 1)
            ok = ok and parity(v & 0xFF) == v >> 8
            out.append(v & 0xFF)
            yield int(t0 + 10.4 * self.etu)
            if len(out) >= 4 and len(out) == out[2] + 4:
                break
            limit = t0 + (CWT + 2) * self.etu
        if not ok or lrc(out) or out[0]:
            raise Bad("the card's answer to block %d is invalid: %s" % (len(self.sent), bytes(out).hex()))
        return bytes(out)

    # exchanges
    def xfer(self, data, flip=(), **kw):
        yield from self.send(chars(data, flip), **kw)
        return (yield from self.recv())

    def want(self, got, *pcb):
        if got[1] not in pcb:
            raise Bad("answer %s to the terminal's block %d; PCB %s expected" %
                      (got.hex(), len(self.sent), " or ".join("%02x" % p for p in pcb)))

    def iblock(self, inf, more=False):
        return block(self.ns << 6 | (0x20 if more else 0), inf)

    def answer(self, r, spoil_wtx=0):
        """Follow S(WTX request)s until the block r is something else."""
        while r[1] == WTX:
            if spoil_wtx:
                spoil_wtx -= 1
                b = block(WTX | RESP, r[3:-1])
                r = yield from self.xfer(b[:-1] + bytes([b[-1] ^ 0x10]))
                self.want(r, WTX)
                continue
            r = yield from self.xfer(block(WTX | RESP, r[3:-1]))
        return r

    def push(self, inf):
        """Send a command: chained I-blocks of IFSC bytes, then the rest
        (KR8.25). Returns the card's answer to the last."""
        while len(inf) > self.ifsc:
            r = yield from self.xfer(self.iblock(inf[:self.ifsc], True))
            inf = inf[self.ifsc:]
            self.ns ^= 1
            self.want(r, 0x80 | self.ns << 4)
        r = yield from self.xfer(self.iblock(inf))
        self.ns ^= 1
        return r

    def pull(self, r):
        """Take the answer that starts with the I-block r, all its chain."""
        r = yield from self.answer(r)
        self.want(r, self.nr << 6, self.nr << 6 | 0x20)
        self.nr ^= 1
        while r[1] & 0x20:
            r = yield from self.xfer(block(0x80 | self.nr << 4))
            r = yield from self.answer(r)
            self.want(r, self.nr << 6, self.nr << 6 | 0x20)
            self.nr ^= 1

    def command(self, inf):
        r = yield from self.push(inf)
        yield from self.pull(r)


# ---------------------------------------------------------------- the host

def parse(out):
    """Split the outbox bytes into records: [(name, ...)], bytes left over."""
    ev, i = [], 0
    while i < len(out):
        t = out[i]
        if t in (0x00, 0x20):
            if len(out) < i + 2 or len(out) < i + 3 + out[i + 1]:
                break
            n = out[i + 1]
            ev.append(("I", t, bytes(out[i + 2:i + 2 + n]), out[i + 2 + n] == 0))
            i += 3 + n
        elif t == IFS:
            if len(out) < i + 2:
                break
            ev.append((t, out[i + 1]))
            i += 2
        elif t in (0x80, 0x90, RESYNCH, ABORT, WTX | RESP):
            ev.append((t,))
            i += 1
        else:
            raise Bad("outbox byte %d is %02x, no record starts so" % (i, t))
    return ev, bytes(out[i:])


def command_bytes(item):
    """An item of a response as the card's host sends it."""
    if item[0] == "WTX":
        return bytes([WTX, item[1]])
    return bytes([0x20 if item[1] else 0x00, len(item[2])]) + item[2]


class Host:
    """The card's host: answers the outbox records from `responses`, a list
    of responses, each a list of items ("I", more, data) or ("WTX", n)."""

    def __init__(self, rate, ifsc, responses, etu, seed=2, delay=(0, 20)):
        self.responses, self.etu, self.delay = responses, etu, delay
        self.rng = random.Random(seed)
        self.seen = self.events = 0
        self.r, self.i = -1, 0
        self.due = []
        self.next = 0
        self.setup, self.started = [rate, ifsc], False

    def __call__(self, rig):
        c = rig.cycle
        if c < self.next:
            return
        self.next = c + 64
        if not self.started:
            self.started = True
            rig.send(self.setup)
        while self.due and self.due[0][0] <= c:
            rig.send(self.due.pop(0)[1])
        out = rig.out[0]
        if len(out) == self.seen:
            return
        self.seen = len(out)
        try:
            ev, _ = parse(out)
        except Bad:
            return                      # judged afterwards
        for e in ev[self.events:]:
            self.event(e, c)
        self.events = len(ev)

    def event(self, e, c):
        if e[0] == "I":
            if not e[3] or e[1]:
                return
            self.r, self.i = self.r + 1, 0
        elif e[0] in (0x90, WTX | RESP):
            self.i += 1
        elif e[0] != 0x80:
            return
        if 0 <= self.r < len(self.responses) and self.i < len(self.responses[self.r]):
            self.due.append((c + self.rng.uniform(*self.delay) * self.etu,
                             command_bytes(self.responses[self.r][self.i])))


# ---------------------------------------------------------------- the wire

Char = collections.namedtuple("Char", "at byte ok problem moves")   # cycles; moves: edges in etu


def etu_of(clk_edges, rate):
    """Core cycles in one etu, from the recorded CLK alone."""
    up = [c for c, v in clk_edges[1:] if v]
    if len(up) < 1000:
        raise Bad("CLK has only %d rising edges" % len(up))
    return CLOCKS_PER_ETU[rate] * (up[-1] - up[0]) / (len(up) - 1.0)


def decode(edges, etu, t_end):
    """The blocks on I/O: [[Char, ...], ...], from the edges and the etu."""
    at = [c for c, _ in edges]

    def level(t):
        return edges[max(0, bisect.bisect_right(at, t) - 1)][1]
    if level(0) != 1:
        raise Bad("I/O is not high at the start")
    out, i = [], 0
    while i < len(edges):
        t0, v = edges[i]
        if v:
            i += 1
            continue
        if t0 + 10.5 * etu > t_end:
            raise Bad("the recording ends inside a character")
        s = [level(t0 + (n + 0.5) * etu) for n in range(11)]
        b = sum(x << k for k, x in enumerate(s[1:9]))
        problem = "no start bit" if s[0] else "low in the guard time" if not s[10] else None
        j = i + 1
        while j < len(edges) and edges[j][0] < t0 + 10.5 * etu:
            j += 1
        moves = [(edges[k][0] - t0) / etu for k in range(i + 1, j)]
        out.append(Char(t0, b, s[9] == parity(b), problem, moves))
        i = j
    blocks = []
    for ch in out:
        if blocks and ch.at - blocks[-1][-1].at <= SPLIT * etu:
            blocks[-1].append(ch)
        else:
            blocks.append([ch])
    return blocks


def show(blk):
    return bytes(c.byte for c in blk).hex() + ("" if all(c.ok for c in blk) else " (parity error)")


class Oracle:
    """What the card must answer, from the terminal's decoded blocks and the
    responses its host holds (KR8.17 to KR8.32)."""

    def __init__(self, responses, ifsc):
        self.responses, self.ifsc = responses, ifsc
        self.vs = 0                 # N(S) of the card's next new I-block
        self.exp = 0                # N(S) expected from the terminal
        self.chain = False          # the last I-block had M = 1 and is not acknowledged
        self.r, self.i = -1, 0
        self.asked = None           # INF of an S(WTX request) without its response
        self.last_r = None
        self.events, self.answers, self.commands = [], [], []

    def judge(self, blk):
        """(valid, codes an R-block may carry)."""
        d = [c.byte for c in blk]
        if len(d) < 4 or len(d) != d[2] + 4:
            return False, (1, 2)
        if lrc(d) or not all(c.ok for c in blk):
            return False, (1,)
        pcb, n = d[1], d[2]
        good = d[0] == 0 and n <= self.ifsc
        if pcb & 0x80 == 0:
            good = good and not pcb & 0x1F and pcb >> 6 & 1 == self.exp
        elif pcb & 0x40 == 0:
            good = good and pcb & 0x2F in (0, 1, 2) and n == 0
        else:
            good = good and (pcb, n) in ((RESYNCH, 0), (IFS, 1), (ABORT, 0), (WTX | RESP, 1))
            good = good and (pcb != WTX | RESP or self.asked is not None)
        return good, (2,)

    def item(self):
        try:
            it = self.responses[self.r][self.i]
        except IndexError:
            raise Bad("the judge's host has no answer for the terminal's block") from None
        if it[0] == "WTX":
            self.asked = bytes([it[1]])
            return {WTX}, self.asked
        self.chain = it[1]
        self.vs ^= 1
        self.answers.append(it[2])
        return {(self.vs ^ 1) << 6 | (0x20 if it[1] else 0)}, it[2]

    def answer(self, blk):
        """(allowed PCBs, INF) of the card's answer to the terminal's block."""
        good, codes = self.judge(blk)
        d = [c.byte for c in blk]
        if self.asked is not None and not (good and d[1] == WTX | RESP):
            return {WTX}, self.asked                            # KR8.30
        if not good:
            return {0x80 | self.exp << 4 | c for c in codes}, b""
        pcb, inf = d[1], bytes(d[3:-1])
        if pcb & 0x80 == 0:
            self.exp ^= 1
            self.events.append(("I", pcb & 0x20, inf, True))
            self.commands.append(inf)
            if pcb & 0x20:
                self.last_r = 0x80 | self.exp << 4
                return {self.last_r}, b""
            self.r, self.i = self.r + 1, 0
            return self.item()
        if pcb & 0x40 == 0:
            if pcb >> 4 & 1 == self.vs ^ 1:                     # the last I-block again
                self.events.append((0x80,))
                self.vs ^= 1
                self.answers.pop()
                return self.item()
            if self.chain:
                self.events.append((0x90,))
                self.i += 1
                return self.item()
            if self.last_r is None:
                raise Bad("the judge's terminal asks for a block never sent")
            return {self.last_r}, b""
        if pcb == WTX | RESP:
            self.asked = None
            self.events.append((WTX | RESP,))
            self.i += 1
            return self.item()
        self.events.append((pcb, d[3]) if pcb == IFS else (pcb,))
        if pcb != IFS:
            self.chain = False
        if pcb == RESYNCH:
            self.vs = self.exp = 0
        return {pcb | RESP}, inf


def verify(io, clk, t_end, rate, ifsc, responses, sent, out):
    """Everything but the timing: decode the pads, compare each block of the
    card with the Oracle's, the terminal's blocks with what it sent, and the
    outbox with the terminal's blocks. Returns (blocks, etu, oracle)."""
    etu = etu_of(clk, rate)
    blocks = decode(io, etu, t_end)
    for b in blocks:
        for c in b:
            if c.problem:
                raise Bad("character at cycle %d: %s" % (c.at, c.problem))
    o = Oracle(responses, ifsc)
    for k, b in enumerate(blocks):
        if k % 2 == 0:
            if k // 2 >= len(sent) or [(c.byte, c.ok) for c in b] != [(x, p == parity(x)) for x, p in sent[k // 2]]:
                raise Bad("block %d on the line (%s) is not the terminal's block %d (%s): the card is out of turn, "
                          "or disturbs it" % (k, show(b), k // 2 + 1,
                                              bytes(x for x, _ in sent[k // 2]).hex() if k // 2 < len(sent) else "none"))
            if k + 1 == len(blocks):
                raise Bad("no answer to the terminal's block %d (%s)" % (k // 2 + 1, show(b)))
            pcbs, inf = o.answer(b)
        else:
            want = [block(p, inf) for p in sorted(pcbs)]
            d = bytes(c.byte for c in b)
            if d not in want or not all(c.ok for c in b):
                raise Bad("answer to the terminal's block %d (%s): the card sent %s; required: %s" % (
                    k // 2 + 1, show(blocks[k - 1]), show(b), " or ".join(w.hex() for w in want)))
    if len(blocks) != 2 * len(sent):
        raise Bad("%d blocks on the line, %d expected" % (len(blocks), 2 * len(sent)))
    ev, rest = parse(list(out))
    ev = [e for e in ev if e[0] != "I" or e[3]]                 # records marked bad do not count
    if ev != o.events or rest:
        n = next((i for i, (a, b) in enumerate(zip(ev, o.events)) if a != b), min(len(ev), len(o.events)))
        raise Bad("outbox record %d is %s; expected %s (%d records of %d, %d bytes left over)" % (
            n, ev[n:n + 1], o.events[n:n + 1], len(ev), len(o.events), len(rest)))
    return blocks, etu, o


def timing(blocks, etu, rate, who=1):
    """KR8.2, KR8.8 to KR8.11 on the card's blocks (who = 1) or the
    terminal's (who = 0, for the self-check of the model)."""
    bwt = 11 + BWT_CLOCKS / float(CLOCKS_PER_ETU[rate])
    n = 0
    for k, b in enumerate(blocks):
        if k % 2 != who:
            continue
        if k:
            gap = (b[0].at - blocks[k - 1][-1].at) / etu
            if not BGT < gap < bwt:
                raise Bad("block %d starts %.2f etu after the last character before it; 22 < d < %.0f" % (k, gap, bwt))
        for i, c in enumerate(b):
            for x in c.moves:
                if abs(x - round(x)) > 0.2 or not 1 <= round(x) <= 10:
                    raise Bad("block %d character %d: an edge %.3f etu after the leading edge" % (k, i, x))
                n += 1
            if i:
                d = (c.at - b[i - 1].at) / etu
                if not 11 <= d < CWT:
                    raise Bad("block %d: characters %d and %d are %.2f etu apart; 11 <= d < 12" % (k, i - 1, i, d))
    if n < 10:
        raise Bad("only %d edges to measure" % n)


# ---------------------------------------------------------------- sessions

def rnd(rng, n):
    return bytes(rng.randrange(256) for _ in range(n))


def split(data, sizes):
    """A response as chained I items: the given sizes, then the rest."""
    items = []
    for n in sizes:
        items.append(("I", True, data[:n]))
        data = data[n:]
    return items + [("I", False, data)]


def s_basic(rng):
    """Short: one APDU, a chained command, a chained answer."""
    a, b = rnd(rng, 4), rnd(rng, 6)
    resp = [[("I", False, b"\x90\x00")], split(rnd(rng, 6) + b"\x90\x00", [5])]

    def script(t):
        yield from t.command(a)
        yield from t.command(b)
    return 4, script, resp


def s_long(rng):
    """The longest and the shortest I-blocks, both ways, after an IFS."""
    a, b = rnd(rng, MAX_LEN), rnd(rng, 1)
    resp = [[("I", False, rnd(rng, MAX_LEN))], [("I", False, b"")], [("I", False, rnd(rng, 1))]]

    def script(t):
        t.want((yield from t.xfer(block(IFS, bytes([MAX_LEN])))), IFS | RESP)
        yield from t.command(a)
        yield from t.command(b)
        yield from t.command(b"")
    return MAX_LEN, script, resp


def s_control(rng):
    """Every S-block, repeats asked for with R-blocks, and more after
    S(RESYNCH)."""
    ifsc = 7
    d = [rnd(rng, n) for n in (5, 15, 7, 12, 14, 3, 8)]
    resp = [[("I", False, rnd(rng, 5))],
            [("WTX", 1), ("I", False, rnd(rng, 3))],
            split(rnd(rng, 70), [32, 31]),
            split(rnd(rng, 40), [20, 10]),
            [("WTX", 3), ("WTX", 200)] + split(rnd(rng, 20), [9]),
            split(rnd(rng, 30), [16]),
            [("I", False, rnd(rng, 7))]]

    def script(t):
        t.want((yield from t.xfer(block(IFS, bytes([IFSD0])))), IFS | RESP)
        r = yield from t.push(d[0])
        for code in (1, 2):                                 # the last block again, twice (KR8.22)
            r2 = yield from t.xfer(block(0x80 | t.nr << 4 | code))
            t.want(r2, r[1])
        yield from t.pull(r2)
        yield from t.command(d[1])                          # chained; S(WTX)
        r = yield from t.push(d[2])
        t.want(r, t.nr << 6 | 0x20)
        t.nr ^= 1
        r = yield from t.xfer(block(0x80 | t.nr << 4))      # the second piece of a chain,
        t.want(r, t.nr << 6 | 0x20)
        r = yield from t.xfer(block(0x80 | t.nr << 4 | 1))  # again,
        yield from t.pull(r)                                # and the rest
        r = yield from t.xfer(t.iblock(d[3][:ifsc], True))  # the R-block of a chain again (KR8.23)
        t.ns ^= 1
        t.want(r, 0x80 | t.ns << 4)
        t.want((yield from t.xfer(block(0x80 | t.nr << 4 | 1))), 0x80 | t.ns << 4)
        r = yield from t.push(d[3][ifsc:])
        t.want(r, t.nr << 6 | 0x20)
        t.nr ^= 1
        t.want((yield from t.xfer(block(ABORT))), ABORT | RESP)     # the terminal stops the card's chain
        yield from t.command(d[4])
        r = yield from t.push(d[5])
        t.want(r, t.nr << 6 | 0x20)
        t.want((yield from t.xfer(block(RESYNCH))), RESYNCH | RESP)
        t.ns = t.nr = 0
        for v in (100, 254):
            t.want((yield from t.xfer(block(IFS, bytes([v])))), IFS | RESP)
        yield from t.command(d[6])
    return ifsc, script, resp


def s_random(rng, exchanges=5, longest=45):
    ifsc = rng.randrange(5, 33)
    cmds, resp = [], []
    for _ in range(exchanges):
        cmds.append(rnd(rng, rng.randrange(0, longest)))
        ans = rnd(rng, rng.randrange(0, longest))
        cuts, left = [], len(ans)
        while left > IFSD0 or (left > 1 and rng.random() < 0.3):
            cuts.append(rng.randrange(1, min(left, IFSD0) + 1))
            left -= cuts[-1]
        resp.append(([("WTX", rng.randrange(1, 256))] if rng.random() < 0.25 else []) + split(ans, cuts))

    def script(t):
        for cmd in cmds:
            yield from t.command(cmd)
    return ifsc, script, resp


def s_tiny(rng):
    a = rnd(rng, 3)
    resp = [[("I", False, rnd(rng, 2))]]

    def script(t):
        yield from t.command(a)
    return 32, script, resp


def spoiled(rng, good):
    """Corrupted copies of the I-block `good`: (name, characters)."""
    n = len(good)
    k = rng.randrange(3, n - 1)
    one = 1 << rng.randrange(8)
    yield "a data bit, parity right", chars(good[:k] + bytes([good[k] ^ one]) + good[k + 1:])
    yield "a parity bit in INF", chars(good, {k})
    yield "the parity bit of the EDC", chars(good, {n - 1})
    yield "the parity bit of the NAD", chars(good, {0})
    yield "the EDC", chars(good[:-1] + bytes([good[-1] ^ one]))
    yield "NAD 01", chars(block(good[1], good[3:-1], nad=0x01))
    yield "wrong N(S)", chars(block(good[1] ^ 0x40, good[3:-1]))
    yield "a PCB that is RFU", chars(block(0xC5, good[3:-1]))
    yield "LEN too large", chars(good[:2] + bytes([good[2] + 3]) + good[3:])
    yield "stops in INF", chars(good)[:-3]
    yield "stops after NAD", chars(good)[:1]
    small = good[:2] + bytes([2]) + good[3:]                 # looks complete early, then goes on
    if lrc(small[:6]) == 0:
        small = small[:5] + bytes([small[5] ^ 1]) + small[6:]
    yield "LEN too small", chars(small)


def s_errors(rng):
    """Every way to spoil an I-block, first as the first block of all."""
    first, rest = rnd(rng, 6), rnd(rng, 7)
    resp = [[("I", False, rnd(rng, 4))], [("I", False, rnd(rng, 3))]]

    def script(t):
        for cmd in (first, rest):                           # expected N(S) = 0, then 1
            good = t.iblock(cmd)
            for _, cs in spoiled(rng, good):
                yield from t.send(cs)
                t.want((yield from t.recv()), *(0x80 | t.ns << 4 | c for c in (1, 2)))
            yield from t.command(cmd)
    return 32, script, resp


def s_errors2(rng):
    """LEN over IFSC, and 'FF'; errors in R- and S-blocks, in a chain and after a WTX."""
    ifsc = 5
    resp = [split(rnd(rng, 9), [5]), [("WTX", 2), ("I", False, rnd(rng, 3))], [("I", False, b"\x6a\x82")]]
    c = [rnd(rng, n) for n in (7, 5, 5)]

    def spoil(b):
        return b[:-1] + bytes([b[-1] ^ 1 << rng.randrange(8)])

    def script(t):
        for n in (ifsc + 1, 255):                                   # LEN > IFSC (KR8.26)
            t.want((yield from t.xfer(block(0x00, rnd(rng, n)))), 0x82)
        t.want((yield from t.xfer(spoil(block(IFS, b"\x40")))), 0x81)
        t.want((yield from t.xfer(block(IFS, b"\x40"))), IFS | RESP)
        r = yield from t.push(c[0])
        t.want(r, 0x20)
        t.nr ^= 1
        t.want((yield from t.xfer(spoil(block(0x90)))), 0x81)       # a spoiled R-block, then the good one
        r = yield from t.xfer(block(0x90))
        t.want(r, 0x40)
        t.want((yield from t.xfer(block(0x91), {1})), 0x81)
        t.want((yield from t.xfer(block(0x91))), 0x40)              # the last I-block, though an R-block came since
        t.nr ^= 1
        r = yield from t.push(c[1])
        r = yield from t.answer(r, spoil_wtx=2)
        yield from t.pull(r)
        yield from t.command(c[2])
    return ifsc, script, resp


SESSIONS = dict(basic=s_basic, long=s_long, control=s_control, random=s_random, tiny=s_tiny,
                errors=s_errors, errors2=s_errors2)


class Run:
    """One session on a rig, and what the checks read."""

    def __init__(self, name, clk_hz, rate, f_hz, seed, path=None, card=None, **term):
        # string seeds: the same content whatever PYTHONHASHSEED is
        self.ifsc, script, self.responses = SESSIONS[name](random.Random("%s %d" % (name, seed)))
        self.rate = rate
        self.t = Terminal(clk_hz, rate, f_hz, self.ifsc, script, seed=seed, **term)
        host = Host(rate, self.ifsc, self.responses, self.t.etu, seed=seed)
        if card is None:
            rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=512)
        else:
            rig = Bench(clk_hz)
            card.attach(rig, self.t.etu)
        self.rig = rig
        rig.add(self.t)
        rig.add(host)
        # 300 M cycles never pass: the terminal gives up after one BWT
        rig.run(until=lambda r: self.t.done, limit=300_000_000)
        rig.run(cycles=int(max(30 * self.t.etu, 3000)))
        self.io, self.clk, self.t_end = rig.edges(IO), rig.edges(CLK), rig.cycle

    def verify(self, io=None):
        r = verify(io or self.io, self.clk, self.t_end, self.rate, self.ifsc, self.responses, self.t.sent,
                   self.rig.out[0])
        if self.t.electrical:
            raise Bad(self.t.electrical)
        if self.t.fail:
            raise Bad(self.t.fail)
        return r

    def check(self):
        try:
            return self.verify()
        except Bad as e:
            pytest.fail("%s%s" % (e, "" if not self.t.fail else " [the terminal: %s]" % self.t.fail))

    def check_timing(self):
        blocks, etu, _ = self.check()
        try:
            timing(blocks, etu, self.rate)
        except Bad as e:
            pytest.fail(str(e))


@functools.lru_cache(maxsize=2)
def fw_run(name, clk_hz, rate, f_hz, seed, **term):
    assert os.path.exists(pj.fw_path(FW)), "no firmware: %s does not exist" % pj.fw_path(FW)
    return Run(name, clk_hz, rate, f_hz, seed, **term)


# ---------------------------------------------------------------- the firmware's tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_iso7816_t1_fits(clk_hz):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    _, _, words = pj.assemble(path, clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not re.search(FAULTY, report, re.M), report


def test_iso7816_t1_fits_default():
    """Without -D the file is a 60 MHz program: the same words, checked."""
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    asm = os.path.join(os.path.dirname(os.path.abspath(pj.__file__)), "keyerasm.py")
    p = subprocess.run([sys.executable, asm, path, "--check-timing"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0 and not re.search(FAULTY, p.stdout, re.M), p.stdout + p.stderr
    with open(path) as f:
        words, _, _ = pj.keyerasm.assemble(f.read())
    assert pj.keyerasm.to_list(words) == pj.assemble(path, 60_000_000, max_words=512)[0], ".equ CLK_HZ is not 60000000"


DECODES = [("basic", 0, 5_000_000, 1), ("long", 2, 5_000_000, 2), ("control", 2, 5_000_000, 3),
           ("random", 2, 4_000_000, 4), ("random", 1, 3_579_545, 43), ("tiny", 1, 1_000_000, 6)]


@pytest.mark.parametrize("name,rate,f_hz,seed", DECODES)
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_iso7816_t1_decodes(clk_hz, name, rate, f_hz, seed):
    run = fw_run(name, clk_hz, rate, f_hz, seed)
    _, _, o = run.check()
    # the same content once more, whole, without the protocol: APDU bytes both ways
    got = b"".join(e[2] for e in parse(run.rig.out[0])[0] if e[0] == "I" and e[3])
    assert got == b"".join(o.commands)


def sigrok_bytes(run, tmp):
    """The characters sigrok's uart decoder reads on I/O: 8 bits, even
    parity, least significant bit first, at f / (F/D)."""
    etu = etu_of(run.clk, run.rate)
    vcd = run.rig.vcd(os.path.join(str(tmp), "io.vcd"), {"io": IO}, t_end=run.t_end)
    anns = pj.decode(vcd, ["uart:rx=io:baudrate=%d:parity=even" % round(run.rig.clk_hz / etu)])
    errors = [a for a in anns if "arity error" in a.text.lower() or "rame error" in a.text.lower()]
    return bytes(int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2), errors


@pj.need_sigrok()
@pytest.mark.parametrize("name,rate,f_hz,seed", [("tiny", 0, 5_000_000, 7), ("random", 2, 5_000_000, 8)])
def test_iso7816_t1_decodes_sigrok(name, rate, f_hz, seed, tmp_path):
    run = fw_run(name, pj.CLOCKS[0], rate, f_hz, seed)
    blocks, _, _ = run.check()
    got, errors = sigrok_bytes(run, tmp_path)
    assert not errors, errors[:5]
    assert got == b"".join(bytes(c.byte for c in b) for b in blocks)


TIMING = [(60_000_000, "random", 2, 5_000_000, 14, 0.19), (50_000_000, "random", 2, 5_000_000, 14, 0.19),
          (60_000_000, "tiny", 0, 5_000_000, 12, 0.19), (50_000_000, "tiny", 0, 5_000_000, 12, 0.19),
          (60_000_000, "tiny", 0, 1_000_000, 13, 0.0)]


@pytest.mark.parametrize("clk_hz,name,rate,f_hz,seed,jitter", TIMING)
def test_iso7816_t1_timing(clk_hz, name, rate, f_hz, seed, jitter):
    """The card's edges, with a terminal at its own limits: edges 0.19 etu
    off, 22 etu of block guard time, characters 11 to 11.95 etu apart."""
    fw_run(name, clk_hz, rate, f_hz, seed, jitter=jitter, spacing=(11.0, 11.95), bgt=(22.02, 22.5)).check_timing()


@pytest.mark.parametrize("name,seed", [("errors", 21), ("errors2", 22)])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_iso7816_t1_errors(clk_hz, name, seed):
    fw_run(name, clk_hz, 2, 5_000_000, seed).check_timing()


def breaks(run):
    """Edited copies of the I/O recording that must not verify: a bit of the
    card's first answer inverted, one after the other."""
    blocks, etu, _ = run.verify()
    b = blocks[1]
    for ch, bit in ((1, 7), (len(b) - 1, 3), (3, 1), (0, 9)):
        c0 = b[ch].at + bit * etu
        yield (ch, bit), pj.invert(run.io, int(c0), int(c0 + etu))


def test_iso7816_t1_broken():
    run = fw_run("tiny", pj.CLOCKS[0], 2, 5_000_000, 31)
    run.check()
    for where, io in breaks(run):
        with pytest.raises(Bad):
            run.verify(io)
            pytest.fail("the copy with character %d bit %d inverted still verifies" % where)


# ---------------------------------------------------------------- self-checks: no firmware

class Bench:
    """The Rig interface without a core: a Python card (RefCard) drives I/O.
    Jumps from one model's next moment to the next."""

    edges, vcd, ns, cycles = pj.Rig.edges, pj.Rig.vcd, pj.Rig.ns, pj.Rig.cycles

    def __init__(self, clk_hz):
        self.clk_hz, self.cycle = clk_hz, 0
        self.ext = {IO: 1, CLK: 0}
        self.low = self.high = False            # the card drives I/O low / high
        self.models, self.out, self.inbox = [], {0: [], 1: []}, collections.deque()
        self.trace = [(0, self.pads())]
        self.m = self

    def pads(self):
        return self.level(IO) << IO | self.ext[CLK] << CLK

    def level(self, pin):
        if pin == IO and (self.low or self.high):
            return 0 if self.low else 1
        return self.ext[pin]

    def driven(self, pin):
        return self.low or self.high

    def set_ext(self, pin, v):
        self.ext[pin] = 1 if v else 0

    def send(self, data, tid=0):
        self.inbox.extend(data)

    def add(self, m):
        self.models.append(m)

    def run(self, cycles=None, until=None, limit=None):
        end = self.cycle + int(cycles if until is None else limit)
        while self.cycle < end:
            if until is not None and until(self):
                return True
            for m in self.models:
                if self.cycle >= m.next:
                    m(self)
            p = self.pads()
            if p != self.trace[-1][1]:
                self.trace.append((self.cycle, p))
            self.cycle = int(min(end, max(self.cycle + 1, min(m.next for m in self.models))))
        return until is None or bool(until(self))


class RefCard:
    """A card in Python, by the task sheet, for the self-checks. `fault`
    names one thing it does wrong; `space`, `guard` and `jitter` put its own
    timing at the limits."""

    def __init__(self, fault=None, space=11.5, guard=25.0, jitter=0.0):
        self.fault, self.space, self.guard, self.jitter = fault, space, guard, jitter
        self.next = 0
        self.rng = random.Random(9)

    def attach(self, rig, etu):
        self.rig, self.etu = rig, etu
        self.gen = self.main()
        rig.add(self)

    def __call__(self, rig):
        self.next = next(self.gen)

    def pop(self):
        while not self.rig.inbox:
            yield self.rig.cycle + 16
        return self.rig.inbox.popleft()

    def receive(self):
        """Characters until the block is whole or the line is silent."""
        out, ok, limit = [], True, float("inf")
        out_ = self.rig.out[0]
        rec = None
        while True:
            while self.rig.level(IO):
                if self.rig.cycle > limit:
                    if rec is not None:
                        out_ += [0] * max(0, rec - max(0, len(out) - 3))
                    return out, ok, rec
                yield self.rig.cycle + 2
            t0 = self.lead = self.rig.cycle
            v = 0
            for n in range(1, 10):
                yield int(t0 + (n + 0.5) * self.etu)
                v |= self.rig.level(IO) << (n - 1)
            ok = ok and parity(v & 0xFF) == v >> 8
            out.append(v & 0xFF)
            if len(out) == 3 and not out[1] & 0x80 and out[2] < 255:
                rec = out[2]
                out_ += [out[1] & 0x20, rec]
            elif rec is not None and 3 < len(out) <= rec + 3:
                out_.append(out[-1] ^ (self.fault == "outbox"))
            yield int(t0 + 10.3 * self.etu)
            limit = t0 + (13 if len(out) < 3 or len(out) != out[2] + 4 or lrc(out) or not ok else 0) * self.etu

    def char(self, b, t0, flip=0):
        for n, v in enumerate([0] + [(b >> k) & 1 for k in range(8)] + [parity(b) ^ flip, 1]):
            j = self.rng.choice((-1, 1)) * self.jitter if n else 0
            if self.fault == "edge" and n == 5:
                j = 0.3
            yield int(round(t0 + (n + j) * self.etu))
            self.rig.low = not v
            self.rig.high = bool(v) and self.fault == "push-pull" and n < 10

    def transmit(self, pcb, inf=b"", guard=None):
        f = self.fault
        d = bytearray(block(pcb, inf))
        if f == "edc":
            d[-1] ^= 0x40
        t0 = max(self.rig.cycle + 1, self.lead + (21.8 if f == "guard" else self.guard) * self.etu)
        for i, b in enumerate(d):
            self.lead = t0
            yield from self.char(b, t0, f == "parity" and i == 2)
            t0 += (12.2 if f == "slow" and i == 1 else 10.7 if f == "fast" and i == 1 else self.space) * self.etu

    def main(self):
        f, out = self.fault, self.rig.out[0]
        yield from self.pop()
        ifsc = yield from self.pop()
        vs = exp = 0
        chain, last_r, wtx = False, 0x80, None
        while True:
            d, ok, rec = yield from self.receive()
            if f == "mute":
                yield float("inf")
            bad = 0
            if len(d) < 4 or len(d) != d[2] + 4:
                bad = 2
            elif lrc(d) or (not ok and f != "ignore parity"):
                bad = 1
            else:
                p, n = d[1], d[2]
                if d[0] or n > ifsc and f != "ifsc":
                    bad = 2
                elif not p & 0x80:
                    bad = 0 if p in (exp << 6, exp << 6 | 0x20) else 2
                elif not p & 0x40:
                    bad = 0 if not n and p & 0x2F < 3 else 2
                elif (p, n) not in ((0xC0, 0), (0xC1, 1), (0xC2, 0)) and not (p == 0xE3 and wtx is not None):
                    bad = 2
            if rec is not None:
                out.append(1 if bad and f != "verdict" else 0)
            if wtx is not None and (bad or d[1] != 0xE3) and f != "wtx":
                yield from self.transmit(WTX, wtx)
                continue
            if bad:
                last_r = 0x80 | (exp ^ (f == "nr")) << 4 | (3 - bad if f == "code" else bad)
                yield from self.transmit(last_r)
                continue
            p = d[1]
            if not p & 0x80:
                exp ^= 1
                if p & 0x20:
                    last_r = 0x80 | exp << 4
                    yield from self.transmit(last_r)
                    continue
            elif not p & 0x40:
                if p >> 4 & 1 == vs ^ 1:
                    out.append(0x80)
                    vs ^= 1 if f != "repeat" else 0
                elif chain:
                    out.append(0x90)
                else:
                    yield from self.transmit(last_r)
                    continue
            elif p == 0xE3:
                wtx = None
                out.append(0xE3)
            else:
                out += [p] + list(d[3:-1])
                if p != 0xC1:
                    chain = False
                if p == 0xC0 and f != "resynch":
                    vs = exp = 0
                yield from self.transmit(p | 0x20, bytes(d[3:-1]))
                continue
            c = yield from self.pop()
            if c == WTX:
                wtx = bytes([(yield from self.pop())])
                yield from self.transmit(WTX, wtx)
                continue
            inf = bytearray()
            for _ in range((yield from self.pop())):
                inf.append((yield from self.pop()))
            if f == "inf" and inf:
                inf[-1] ^= 1
            chain = bool(c)
            yield from self.transmit(vs << 6 | c, inf)
            if f != "ns":
                vs ^= 1


def test_iso7816_t1_selfcheck_vectors():
    """The printed blocks: USB-IF's CCID 1.1, 9.5.1 (S(IFS) request and
    response, LRC included), through the encoder, the line code and the
    decoder; the characters TS = '3B' as RM0091 draws it; ETSI TS 102 221's
    PCB coding; NXP AN10207's chaining example."""
    assert block(IFS, b"\xfe", nad=0x12) == bytes.fromhex("12c101fe2c")
    assert block(IFS | RESP, b"\xfe", nad=0x21) == bytes.fromhex("21e101fe3f")
    # (H) LHHL HHH LLH is '3B' in direct convention: start, 8 bits, parity
    line = [1 if ch == "H" else 0 for ch in "LHHLHHHLLH"]
    assert [0] + [(0x3B >> k) & 1 for k in range(8)] + [parity(0x3B)] == line
    # through the terminal's transmitter and the decoder, both blocks as sent
    for hexa in ("12c101fe2c", "21e101fe3f"):
        def script(t, data=bytes.fromhex(hexa)):
            yield from t.send(chars(data))
        t = Terminal(60_000_000, 0, 5_000_000, 32, script)
        b = Bench(60_000_000)
        b.add(t)
        b.run(until=lambda r: t.done, limit=10_000_000)
        b.run(cycles=20 * t.etu)
        blocks = decode(b.edges(IO), etu_of(b.edges(CLK), 0), b.cycle)
        assert [show(x) for x in blocks] == [hexa]
        assert lrc(bytes.fromhex(hexa)) == 0
    # I(0,1), its R(1), I(1,0): NAD 20, 90, 40 in AN10207 9.2.4
    o = Oracle([[("I", False, b"\x90\x00")]], 2)

    def wire(d):
        return [Char(0, x, True, None, []) for x in d]
    assert o.answer(wire(block(0x20, b"ab"))) == ({0x90}, b"")
    assert o.answer(wire(block(0x40, b"c"))) == ({0x00}, b"\x90\x00")
    assert CWT == 11 + 2 ** 0


LIMITS = [dict(), dict(space=11.02, guard=22.05, jitter=0.19), dict(space=11.97, guard=60.0, jitter=0.0)]


@pytest.mark.parametrize("card", range(len(LIMITS)))
def test_iso7816_t1_selfcheck_model(card):
    """The reference card, also at the sheet's limits, passes every session's
    checks; the terminal keeps its own limits."""
    cases = [(n, r, f, s, {}) for n, r, f, s in DECODES] + \
        [(n, 2, 5_000_000, s, {}) for n, s in (("errors", 21), ("errors2", 22))] + \
        [(n, r, f, s, dict(jitter=j, spacing=(11.0, 11.95), bgt=(22.02, 22.5))) for _, n, r, f, s, j in TIMING[::2]]
    clk = pj.CLOCKS[card % 2]
    for name, rate, f_hz, seed, term in cases:
        run = Run(name, clk, rate, f_hz, seed, card=RefCard(**LIMITS[card]), **term)
        run.check_timing()
        blocks, etu, _ = run.verify()
        if name not in ("errors", "errors2"):           # the terminal keeps the limits as well
            timing(blocks, etu, rate, who=0)


FAULTS = {"edge": "etu after", "guard": "22 < d", "slow": "apart", "fast": "apart", "push-pull": "drives",
          "edc": "sent", "parity": "sent", "mute": "no answer", "inf": "sent", "ns": "sent", "nr": "sent",
          "code": "sent", "ignore parity": "sent", "verdict": "sent", "outbox": "outbox", "repeat": "sent", "wtx": "sent",
          "resynch": "sent", "ifsc": "sent"}


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_iso7816_t1_selfcheck_faults(fault):
    """A card with one fault fails in one of the sessions, for that reason."""
    said = []
    for name, seed in (("errors2", 22), ("control", 3), ("errors", 21)) if fault != "mute" else (("tiny", 1),):
        run = Run(name, pj.CLOCKS[0], 2, 5_000_000, seed, card=RefCard(fault))
        try:
            blocks, etu, _ = run.verify()
            timing(blocks, etu, 2)
        except Bad as e:
            said.append(str(e))
            break
    assert said and FAULTS[fault] in said[0], said


def test_iso7816_t1_selfcheck_broken():
    run = Run("tiny", pj.CLOCKS[0], 2, 5_000_000, 31, card=RefCard())
    run.verify()
    n = 0
    for where, io in breaks(run):
        with pytest.raises(Bad):
            run.verify(io)
        n += 1
    assert n == 4


@pj.need_sigrok()
def test_iso7816_t1_selfcheck_sigrok(tmp_path):
    run = Run("control", pj.CLOCKS[0], 2, 5_000_000, 3, card=RefCard())
    blocks, _, _ = run.verify()
    got, errors = sigrok_bytes(run, tmp_path)
    assert not errors and got == b"".join(bytes(c.byte for c in b) for b in blocks)


def test_iso7816_t1_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    run = Run("tiny", 20_000_000, 2, 5_000_000, 31, path=str(null))
    with pytest.raises(Bad, match="no answer"):
        run.verify()


# ---------------------------------------------------------------- the RTL

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """Rate 2 at CLK 5 MHz: a first block with a wrong EDC, its R(0), the
    block again, the card's answer (in the inbox from the start), read from
    the pads; the outbox is drained."""
    rate, f_hz = 2, 5_000_000
    cmd, resp = b"\xa5\x0f", [[("I", False, b"\x90\x5a")]]

    def script(t):
        good = t.iblock(cmd)
        t.want((yield from t.xfer(good[:-1] + bytes([good[-1] ^ 0x08]))), 0x81)
        yield from t.command(cmd)
    t = Terminal(clk_hz, rate, f_hz, 32, script, seed=7, spacing=(11.0, 11.4), bgt=(22.05, 23))

    def check(rig):
        try:
            blocks, etu, _ = verify(rig.edges(IO), rig.edges(CLK), rig.cycle, rate, 32, resp, t.sent,
                                    rig.out[0])
            timing(blocks, etu, rate)
        except Bad as e:
            raise AssertionError(str(e)) from None
        assert not t.electrical, t.electrical
        assert not t.fail, t.fail
        assert t.done, "the exchange is not over at the end of the run"

    # characters: 6 + 4 + 6 + 6; the terminal's gap 23; 40 etu for each answer
    etus = (6 + 6) * 11.4 + (4 + 6) * 12 + 23 + 2 * 40
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=[rate, 32] + list(command_bytes(resp[0][0])), models=[t],
                cycles=int(t.start + etus * t.etu + 6000), pins={"io": IO, "clk": CLK}, check=check,
                drain=True, max_words=512)


def run_case(case, rig):
    """rtl_case() the way test/test_catalogue.py runs it."""
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_iso7816_t1_rtl_case():
    assert os.path.exists(pj.fw_path(FW)), "no firmware: %s does not exist" % pj.fw_path(FW)
    case = rtl_case()
    run_case(case, pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                          max_words=case["max_words"]))


def test_iso7816_t1_selfcheck_rtl_case():
    """The reference card, as slow as the sheet allows, passes the RTL case
    within its cycles; a card with a fault does not."""
    for clk_hz in pj.CLOCKS:
        case = rtl_case(clk_hz)
        assert len(case["inbox"]) <= 16 and case["cycles"] < 170_000
        for fault in (None, "code", "inf"):
            case = rtl_case(clk_hz)
            rig, card = Bench(clk_hz), RefCard(fault, space=11.95, guard=40.0)
            card.attach(rig, case["models"][0].etu)
            if fault is None:
                run_case(case, rig)
            else:
                with pytest.raises(AssertionError):
                    run_case(case, rig)
