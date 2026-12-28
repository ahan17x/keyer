"""Judge of round 2's `localtalk` (R2-23): Keyer as one node of a LocalTalk
link (Inside AppleTalk, 2nd edition: chapter 1, appendices A and B), LLAP
over SDLC frames in FM-0 at 230.4 kbit/s, sending and receiving.

The firmware owns three logic signals: TXD and TXEN to an RS-422 driver and
RXD from the receiver. `Bus` below is everything else on the line: the pair
itself (TXD while TXEN is 1, a peer's level while a peer drives, else 1) and
the other nodes. `read_line` is the judge's own FM-0 and SDLC decoder; it
sees only the recorded edges of TXD and TXEN. `verify` then holds every
frame against the limits of TASK.md and the content against the scenario.
sigrok has no FM-0 or SDLC decoder, so there is no second reader.

The self-checks run the same scenarios on `SimNode`, a Python node with
every limit of TASK.md as a parameter, and edited copies of its recording.
"""

import collections
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/localtalk.s"
TXD, TXEN, RXD = 21, 22, 11          # uo5, uo6, ui3
RATE = 230400                        # KR23.2
NODE = 0x2A                          # the sheet's default NODE_ID
RTL_CLK_HZ = 40_000_000

ENQ, ACK, RTS, CTS = 0x81, 0x82, 0x84, 0x85      # KR23.12
FLAG = [0, 1, 1, 1, 1, 1, 1, 0]                  # KR23.5
GOOD, BAD, SENT, GAVE_UP = 0x01, 0x00, 0x10, 0x11

IFG_US = 200.0                       # KR23.15
IDG_US = 400.0                       # KR23.14
SLOT_US = 100.0                      # KR23.17
ATTEMPTS = 32                        # KR23.18
GRACE_US = 20.0                      # sheet: a dialog this young may be missed
WAIT_US = 700.0                      # sheet: 200 for the missing CTS + 400 + 100 to spare, plus the slots
CELL_TOL = 0.06                      # sheet: an edge within its cell, in bits
RATE_TOL = 0.01                      # sheet: a frame's mean bit time
PEER_REPLY_US = (10.0, 190.0)        # sheet: when a peer's answer comes
PEER_RATE, PEER_JITTER_NS = 0.005, 200.0


class WireError(AssertionError):
    pass


# ------------------------------------------------------------ frame check

def fcs16(data):
    """The FCS as SDLC hardware runs it, least significant bit first
    (KR23.8, KR23.9): preset to ones, complemented. Its low byte goes first."""
    c = 0xFFFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ (0x8408 if c & 1 else 0)
    return c ^ 0xFFFF


def with_fcs(packet):
    f = fcs16(packet)
    return bytes(packet) + bytes([f & 0xFF, f >> 8])


def book_remainder(bits):
    """Inside AppleTalk B-22 as printed: x16+x12+x5+1, dividend preset to
    ones, x15 on the left. A good frame leaves 0001110100001111 (KR23.10)."""
    r = 0xFFFF
    for b in bits:
        top = (r >> 15) ^ b
        r = ((r << 1) & 0xFFFF) ^ (0x1021 if top else 0)
    return r


# ------------------------------------------------------------ the encoder

def lsb_bits(data):
    return [(b >> i) & 1 for b in data for i in range(8)]


def stuff(bits):
    out, ones = [], 0
    for b in bits:
        out.append(b)
        ones = ones + 1 if b else 0
        if ones == 5:
            out.append(0)
            ones = 0
    return out


def frame_bits(packet, flags=2, abort=15, flip=(), cut=None):
    """The bits of a whole frame. `flip`: bit numbers of packet + FCS turned
    over after the FCS was made; `cut`: stop after that many line bits of the
    packet and go straight to the abort sequence (no closing flag)."""
    body = lsb_bits(with_fcs(packet))
    for i in flip:
        body[i] ^= 1
    body = stuff(body)
    if cut is not None:
        return FLAG * flags + body[:cut] + [0] + [1] * abort
    return FLAG * flags + body + FLAG + [1] * abort


def fm0(bits, level):
    """[(time in bits, level)]: a transition at the start of every cell, one
    more in the middle of a 0 (KR23.3). The first cell starts at `level`."""
    out = []
    for i, b in enumerate(bits):
        out.append((float(i), level))
        level ^= 1
        if not b:
            out.append((i + 0.5, level))
            level ^= 1
    return out


# ------------------------------------------------------------ the decoder

Burst = collections.namedtuple("Burst", "on off level edges")      # one time TXEN is 1
Frame = collections.namedtuple("Frame", "on off flags packet fcs_ok dst_end abort mean cells pulse burst")
Cell = collections.namedtuple("Cell", "start bit mid")


def bursts_of(txd, txen):
    """The recording cut into the times the driver is on. TXD while TXEN is 0
    is on nobody's line and is ignored."""
    out, on = [], None
    for c, v in txen:
        if v:
            on = c
        elif on is not None:
            lv = [x for x in txd if x[0] <= on][-1][1]
            out.append(Burst(on, c, lv, [x[0] for x in txd if on < x[0] < c]))
            on = None
    if on is not None:
        raise WireError("driver: TXEN is still 1 at the end of the recording (on since cycle %d)" % on)
    return out


def edges_of(bursts):
    """The inverse of bursts_of: (txd, txen) edge lists."""
    txen, txd = [(0, 0)], [(0, 0)]
    for b in bursts:
        txen += [(b.on, 1), (b.off, 0)]
        lv = b.level
        if txd[-1][1] != lv:
            txd.append((b.on, lv))
        for e in b.edges:
            lv ^= 1
            txd.append((e, lv))
    return txd, txen


def read_frame(b, bit, tol=CELL_TOL):
    """One burst as an SDLC frame in FM-0, from its edges alone."""
    e = b.edges
    where = "frame at cycle %d" % b.on
    first = next((i for i in range(len(e) - 1) if abs((e[i + 1] - e[i]) / bit - 1) <= tol), None)
    if first is None:
        raise WireError("%s: no cell of one bit time, so no flag" % where)
    # The first full cell is the first 1 of the first flag; before it is the
    # flag's 0, whose opening transition shows only if the level changed.
    if first < 1 or abs((e[first] - e[first - 1]) / bit - 0.5) > tol:
        raise WireError("%s: the first flag's 0 has no transition in the middle of its cell" % where)
    if first > 2 or (first == 2 and abs((e[first] - e[0]) / bit - 1) > tol):
        raise WireError("%s: transitions before the first flag" % where)
    start = e[0] if first == 2 else e[first] - bit
    if start < b.on - tol * bit:
        raise WireError("%s: TXEN rises inside the first flag" % where)
    if start - b.on > 2.1 * bit:
        raise WireError("%s: TXEN is on %.2f bit times before the first flag" % (where, (start - b.on) / bit))
    cells = [Cell(start, 0, e[first - 1])]
    pos, i = e[first], first + 1
    while i < len(e):
        d = (e[i] - pos) / bit
        if abs(d - 1) <= tol:
            cells.append(Cell(pos, 1, None))
            pos, i = e[i], i + 1
        elif abs(d - 0.5) <= tol and i + 1 < len(e) and abs((e[i + 1] - pos) / bit - 1) <= tol:
            cells.append(Cell(pos, 0, e[i]))
            pos, i = e[i + 1], i + 2
        else:
            raise WireError("%s: cell %d has an edge %.3f bit times after its start (0.5 or 1 +/- %.2f)"
                            % (where, len(cells), d, tol))
    if (b.off - pos) / bit > 1.25:
        raise WireError("%s: no transition in the last %.2f bit times" % (where, (b.off - pos) / bit))
    bits = [c.bit for c in cells]
    at = [c.start for c in cells] + [pos]
    flags = 0
    while bits[8 * flags:8 * flags + 8] == FLAG:
        flags += 1
    data, n, ones, i, dst_end = [], 0, 0, 8 * flags, None
    while True:
        if i >= len(bits):
            raise WireError("%s: ends without a closing flag" % where)
        if ones == 5:
            if bits[i] == 0:
                ones, i = 0, i + 1
                continue
            if i + 1 >= len(bits) or bits[i + 1]:
                raise WireError("%s: seven 1s inside the frame (an abort)" % where)
            break
        data.append(bits[i])
        n += 1
        ones = ones + 1 if bits[i] else 0
        if n == 8:
            dst_end = at[i + 1]
        i += 1
    data = data[:-6]                                 # the closing flag's 0 and five of its 1s
    flag_end = at[i + 2]
    if any(b_ == 0 for b_ in bits[i + 2:]):
        raise WireError("%s: a 0 after the closing flag, in the abort sequence" % where)
    if len(data) % 8:
        raise WireError("%s: %d bits between the flags, not whole bytes" % (where, len(data)))
    raw = bytes(sum(data[k + j] << j for j in range(8)) for k in range(0, len(data), 8))
    if len(raw) < 5:
        raise WireError("%s: only %d bytes between the flags" % (where, len(raw)))
    ok = with_fcs(raw[:-2]) == raw
    # the book's own test of the same bits, as a second opinion
    if ok != (book_remainder(data) == 0x1D0F):
        raise WireError("%s: the two FCS checks disagree" % where)
    return Frame(b.on, b.off, flags, raw[:-2], ok, dst_end, (b.off - flag_end) / bit,
                 (pos - cells[0].start) / len(cells) / bit, cells, None, b)


def read_line(txd, txen, bit):
    """Every frame the node sent, each with the synchronization pulse (a
    burst of at most 8 bit times) that came just before it."""
    out, pulse = [], None
    for b in bursts_of(txd, txen):
        if b.off - b.on <= 8 * bit:
            if pulse is not None:
                raise WireError("pulse: two synchronization pulses and no frame between them, cycle %d" % b.on)
            pulse = b
            continue
        out.append(read_frame(b, bit)._replace(pulse=pulse))
        pulse = None
    if pulse is not None:
        raise WireError("pulse: a synchronization pulse with no frame after it, cycle %d" % pulse.on)
    return out


# ------------------------------------------------------------ the line and the peers

# one burst of a peer; packet is None for a pulse and for a damaged frame
Sent = collections.namedtuple("Sent", "on off frame packet yielded")


class Bus:
    """The pair and every other node. A callable model (rig interface). It
    acts at self.next at the latest, or when TXD or TXEN changes."""

    def __init__(self, clk, sc):
        self.clk, self.bit = clk, clk / RATE
        self.sc = sc
        self.node = sc.node
        self.rng = random.Random(sc.seed + 1000)
        self.plan = collections.deque(sc.plan)
        self.p = 0                   # TXEN, TXD as last seen
        self.on = None               # the node's burst: (cycle, level, edges)
        self.val = None              # what a peer drives (None: released)
        self.tx = collections.deque()        # (cycle, value)
        self.init_at = None          # start of a dialog a peer may still give up
        self.gave_way = False
        self.last = 0                # last time the line did anything
        self.log = []                # Sent
        self.clash = []              # cycles where both sides drove
        self.lvl = None
        self.waiting = False
        self.done = False
        self.c = 0
        self.gen = self.main()
        self.due = next(self.gen)
        self.next = 0

    def us(self, x):
        return x * self.clk / 1e6

    # --- called every cycle
    def __call__(self, rig):
        c = rig.cycle
        p = (rig.m.uo_out >> 5) & 3
        if p == self.p and c < self.next and self.lvl is not None:
            return
        self.c = c
        if p != self.p:
            self.node_edge(c, p)
        while self.tx and c >= self.tx[0][0]:
            self.val = self.tx.popleft()[1]
            self.last = c
        if not self.done and c >= self.due:
            self.resume(None)
        self.next = min(self.tx[0][0] if self.tx else 1 << 60, 1 << 60 if self.done else self.due)
        lv = (p & 1) if p & 2 else (1 if self.val is None else self.val)
        if lv != self.lvl:
            self.lvl = lv
            rig.set_ext(RXD, lv)

    def resume(self, value):
        self.waiting = False
        try:
            self.due = self.gen.send(value)
        except StopIteration:
            self.done = True

    def node_edge(self, c, p):
        was, self.p = self.p, p
        if (p & 2) and not (was & 2):
            self.on = (c, p & 1, [])
            if self.tx:
                if self.init_at is not None and c - self.init_at <= self.us(GRACE_US):
                    self.give_way(c)
                else:
                    self.clash.append(c)
        elif (p & 2) and (p ^ was) & 1:
            self.on[2].append(c)
        elif (was & 2) and not (p & 2):
            on, lv, e = self.on
            self.on = None
            self.last = c
            if c - on > 8 * self.bit:
                try:
                    f = read_frame(Burst(on, c, lv, e), self.bit, tol=0.12)
                except WireError:
                    f = None
                if f is not None and f.fcs_ok and f.packet[0] != self.node:
                    self.heard(f)
        if p & 2:
            self.last = c

    def give_way(self, c):
        """Two dialogs began within a few microseconds: the peer steps back
        at once, so the node's frame is whole on the line."""
        self.tx.clear()
        self.val = None
        self.gave_way = True
        self.log = [s for s in self.log if s.on < c]
        if self.log and self.log[-1].off > c:
            self.log[-1] = self.log[-1]._replace(off=c, yielded=True)

    # --- a peer's transmitter
    def send(self, t0, packet, flags=2, pulse=None, abort=None, flip=(), cut=None, init=False):
        """Queue a frame (after a pulse of `pulse` = (on, idle) bit times).
        Returns the cycle its driver goes off."""
        r = self.rng
        t = t0
        if pulse:
            self.tx.append((int(t), 0))
            self.tx.append((int(t + pulse[0] * self.bit), None))
            self.log.append(Sent(int(t), int(t + pulse[0] * self.bit), False, None, False))
            t += sum(pulse) * self.bit
        bits = frame_bits(packet, flags, abort or r.randrange(12, 19), flip, cut)
        cell = self.bit * r.choice((1 - PEER_RATE, 1.0, 1 + PEER_RATE, r.uniform(1 - PEER_RATE, 1 + PEER_RATE)))
        jit = r.choice((0.0, PEER_JITTER_NS)) * self.clk / 1e9
        off = int(t + len(bits) * cell)
        for x, v in fm0(bits, r.randrange(2)):
            self.tx.append((max(int(t), int(round(t + x * cell + (r.uniform(-jit, jit) if x else 0)))), v))
        self.tx.append((off, None))
        whole = not flip and cut is None
        self.log.append(Sent(int(t), off, True, bytes(packet) if whole else None, False))
        self.init_at = int(t0) if init else None
        self.next = min(self.next, self.tx[0][0])
        return off

    def answer(self, packet, **kw):
        """A frame that follows another within the interframe gap: its
        address byte ends 10 us (at the least, start) to 190 us after."""
        r = self.rng
        pulse = r.choice((None, None, (r.uniform(1.1, 2), r.uniform(2.1, 3))))
        flags = r.choice((2, 2, 3)) if pulse is None else 2
        need = (sum(pulse) if pulse else 0) + 8 * flags + 9
        lo, hi = PEER_REPLY_US
        hi -= need * 1.006 * 1e6 / RATE
        gap = r.choice((lo, hi, r.uniform(lo, hi)))
        return self.send(self.c + self.us(gap), packet, flags, pulse, **kw)

    # --- what the peers do about the node's frames
    def heard(self, f):
        dst, src, typ = f.packet[:3]
        if typ in (CTS, ACK):
            if self.waiting:
                self.resume(f)
            return
        if typ != RTS:
            return
        act = self.plan.popleft() if self.plan else None
        if dst == 0xFF:
            if act == "noise":
                self.send(self.c + self.us(60), bytes([0xFF, 0x70, RTS]), 2, (1.5, 2.5))
        elif act == "silent" or dst in self.sc.dead:
            pass
        elif act == "bad":
            self.answer(bytes([src, dst, CTS]), flip=(self.rng.choice(HARM),))
        else:
            self.answer(bytes([src, dst, CTS]))

    # --- the script: a generator that yields the cycle to be woken at
    def pause(self, us):
        yield self.c + self.us(us)

    def finish(self):
        while self.tx:
            yield self.tx[-1][0] + 1

    def initiate(self, packet, gap=None, **kw):
        """Wait for an idle line as LLAP does, then a pulse and the frame."""
        r = self.rng
        while True:
            need = self.us(IDG_US + 10 + (r.randrange(4) * SLOT_US if gap is None else gap))
            while self.tx or self.on or self.c < self.last + need:
                yield max(self.c + 50, (self.tx[-1][0] if self.tx else self.last) + need)
            self.gave_way = False
            self.send(self.c, packet, r.choice((2, 2, 3, 4)), (r.uniform(1.1, 2), r.uniform(2.1, 3)), init=True, **kw)
            yield from self.finish()
            self.init_at = None
            if not self.gave_way:
                return

    def reply(self, us=500):
        """The node's CTS or ACK, or None after `us`."""
        end = self.c + self.us(us)
        while self.c < end or self.on:
            self.waiting = True
            f = yield (end if self.c < end else self.c + 100)
            self.waiting = False
            if f is not None:
                return f

    def main(self):
        yield self.us(self.sc.start_us)
        first = True
        for it in self.sc.items:
            kind, a = it[0], it[1:]
            if first:                      # the line has been idle since long before the reset
                self.last = -self.us(1000)
                first = False
            if kind == "pause":
                yield from self.pause(a[0])
            elif kind == "enq":
                yield from self.initiate(bytes([self.node, a[0], ENQ]))
                yield from self.reply()
            elif kind == "raw":            # one frame that must get no answer
                yield from self.initiate(a[0], **a[1])
                yield from self.reply()
            elif kind == "rts_only":
                yield from self.initiate(bytes([self.node, a[0], RTS]))
                yield from self.reply()
            elif kind == "dir":            # directed to the node: RTS, its CTS, data
                src, packet, kw = a
                yield from self.initiate(bytes([self.node, src, RTS]))
                f = yield from self.reply()
                if f is not None and f.packet == bytes([src, self.node, CTS]):
                    self.answer(packet, **kw)
                    yield from self.finish()
            elif kind == "bc":
                yield from self.initiate(bytes([0xFF, a[0], RTS]))
                yield from self.pause(205)
                if not self.on:
                    self.send(self.c, a[1])
                    yield from self.finish()
            elif kind == "other":          # a dialog of two peers
                x, y, packet, gap = a
                yield from self.initiate(bytes([y, x, RTS]), gap=gap)
                self.answer(bytes([x, y, CTS]))
                yield from self.finish()
                self.answer(packet)
                yield from self.finish()
            else:
                raise ValueError(kind)


# ------------------------------------------------------------ scenarios

def field(rng, n, fill=None):
    """A data field of n bytes: the length in the low ten bits of the first
    two, most significant first, the other six bits random (KR23.13)."""
    head = [(rng.randrange(64) << 2) | (n >> 8), n & 0xFF]
    rest = [rng.randrange(256) if fill is None else fill[i % len(fill)] for i in range(n - 2)]
    return bytes(head + rest)


class Scenario:
    """What the host queues (`sends`: (dst, type, data)), what the peers do
    (`items`), how they answer each RTS of the node in turn (`plan`), and
    from those what must be seen."""

    def __init__(self, name, node=NODE, sends=(), items=(), plan=(), dead=(), seed=1, start_us=60, strict=False):
        self.name, self.node, self.seed = name, node, seed
        self.sends, self.items, self.plan = list(sends), list(items), list(plan)
        self.dead, self.start_us, self.strict = set(dead), start_us, strict

    @property
    def inbox(self):
        return b"".join(bytes([d, t]) + data for d, t, data in self.sends)

    def expected(self):
        """(frames the node starts, frames it answers with, records)."""
        starts, replies, recs, codes = [], [], [], []
        plan = collections.deque(self.plan)
        for d, t, data in self.sends:
            for k in range(ATTEMPTS):
                starts.append(bytes([d, self.node, RTS]))
                act = plan.popleft() if plan else None
                if act not in ("silent", "bad", "noise") and d not in self.dead:
                    starts.append(bytes([d, self.node, t]) + data)
                    codes.append(SENT)
                    break
            else:
                codes.append(GAVE_UP)
        for it in self.items:
            if it[0] == "enq":
                replies.append(bytes([it[1], self.node, ACK]))
            elif it[0] == "rts_only":
                replies.append(bytes([it[1], self.node, CTS]))
            elif it[0] == "dir":
                replies.append(bytes([it[1], self.node, CTS]))
                p, kw = it[2], it[3]
                good = not kw.get("flip") and kw.get("cut") is None and 5 <= len(p) <= 603
                recs.append((GOOD, with_fcs(p)) if good else (BAD, None))
            elif it[0] == "bc":
                recs.append((GOOD, with_fcs(it[2])))
        return starts, replies, recs, codes

    def limit_us(self):
        t = 3000.0 + self.start_us
        starts, _, _, _ = self.expected()
        for p in starts:
            t += 2200 + (len(p) + 12) * 40
        for it in self.items:
            t += 2600 + sum(len(x) * 40 for x in it if isinstance(x, bytes))
        return t


# Bits of a control frame (header and FCS) to damage: not the address, which
# would make it somebody else's, nor the top bit of the type (bit 23), which
# would make it a data frame.
HARM = [i for i in range(8, 40) if i != 23]


def scenario(name):
    rng = random.Random("localtalk " + name)
    N = {"send": 0x2A, "receive": 0xFE, "both": 0x1F, "errors": 0x7D}.get(name, NODE)
    peer = lambda: rng.choice([x for x in range(1, 255) if x != N])        # noqa: E731
    typ = lambda: rng.randrange(1, 0x80)                                   # noqa: E731

    def data_to(dst, src, n, fill=None, t=None):
        return bytes([dst, src, t or typ()]) + field(rng, n, fill)

    def dirn(n, fill=None, **kw):
        s = peer()
        return ("dir", s, data_to(N, s, n, fill), kw)

    if name == "send":
        sends = [(peer(), 0x01, field(rng, 2)), (0xFE, 0x7F, field(rng, 20, [0xFF])),
                 (peer(), 0x7E, field(rng, 17, [0x7E, 0x7D, 0x00])), (0xFF, typ(), field(rng, 12)),
                 (peer(), typ(), field(rng, 48))]
        return Scenario(name, N, sends, seed=2)
    if name == "receive":
        s = peer()
        items = [dirn(2), ("enq", N), dirn(24, [0xFF]), ("bc", s, data_to(0xFF, s, 11)),
                 ("other", 0x11, 0x3F, data_to(0x3F, 0x11, 9), None), ("enq", peer()),
                 dirn(18, [0x7E, 0x7D, 0x5E, 0x5D]), dirn(3), ("other", 0x7E, 0xFD, data_to(0xFD, 0x7E, 5), None),
                 dirn(57)]
        return Scenario(name, N, items=items, seed=3)
    if name == "both":
        s = peer()
        sends = [(peer(), typ(), field(rng, 9)), (0xFF, typ(), field(rng, 31)), (peer(), typ(), field(rng, 4)),
                 (peer(), typ(), field(rng, 22))]
        items = [dirn(13), ("enq", N), ("other", 0x21, 0x22, data_to(0x22, 0x21, 14), 0), dirn(28),
                 ("bc", s, data_to(0xFF, s, 6)), dirn(5)]
        return Scenario(name, N, sends, items, seed=4)
    if name == "long_out":
        return Scenario(name, N, [(peer(), typ(), field(rng, 600)), (peer(), typ(), field(rng, 257))], seed=5)
    if name == "long_in":
        return Scenario(name, N, items=[dirn(600), dirn(601), dirn(7)], seed=6)
    if name == "defer":
        # The peers talk while the node waits to send: from reset, and in the
        # back-off after RTS frames nobody answers.
        sends = [(peer(), typ(), field(rng, 6)), (peer(), typ(), field(rng, 8))]
        items = [("other", 0x31, 0x32, data_to(0x32, 0x31, 20), 0), dirn(6),
                 ("other", 0x32, 0x31, data_to(0x31, 0x32, 8), 0), ("other", 0x33, 0x31, data_to(0x31, 0x33, 3), 0),
                 ("other", 0x32, 0x33, data_to(0x33, 0x32, 5), 0), ("pause", 600),
                 ("other", 0x31, 0x32, data_to(0x32, 0x31, 5), 0)]
        return Scenario(name, N, sends, items, plan=["silent"] * 4 + ["ok", "silent", "silent"], seed=7, start_us=150)
    if name == "retries":
        dead = 0x66
        return Scenario(name, N, [(dead, typ(), field(rng, 21)), (0xFF, typ(), field(rng, 5))], dead=[dead], seed=8,
                        strict=True)
    if name == "errors":
        s = peer()
        ctl = lambda t, **kw: ("raw", bytes([N, s, t]), kw)                # noqa: E731
        items = [ctl(RTS, flip=(rng.choice(HARM),)), ctl(ENQ, flip=(30,)), ctl(RTS, flip=(3,)),
                 ("raw", bytes([N ^ 0x40, s, RTS]), {}), ("raw", bytes([N ^ 0x01, s, ENQ]), {}),
                 ctl(0x83), ctl(0x86), ctl(CTS), ctl(ACK),
                 dirn(19, flip=(24 + rng.randrange(16, 19 * 8),)), dirn(6, flip=(24 + 48 + 5,)),
                 dirn(16, cut=90), dirn(15), ("rts_only", peer()),
                 ("dir", s, bytes([N, s, typ()]), {}), ("dir", s, bytes([N, s, typ(), 0x04]), {}), dirn(8)]
        sends = [(peer(), typ(), field(rng, 10)), (0xFF, typ(), field(rng, 7)), (peer(), typ(), field(rng, 3))]
        return Scenario(name, N, sends, items, plan=["bad", "ok", "noise", "ok", "silent", "bad", "ok"], seed=9)
    if name == "small":
        return Scenario(name, N, [(0x47, 0x02, field(rng, 9)), (0xFF, 0x01, field(rng, 5))],
                        [dirn(6), ("enq", N)], seed=10)
    if name == "rtl":
        return Scenario(name, N, [(0x47, 0x02, field(rng, 4))], [dirn(3)], seed=11)
    raise KeyError(name)


# ------------------------------------------------------------ the rules

class Rec:
    """A recording: the node's two pins, the RXD pad, what the peers logged,
    the two outboxes."""

    def __init__(self, sc, clk, txd, txen, rxd, bus, out):
        self.sc, self.clk, self.bit = sc, clk, clk / RATE
        self.txd, self.txen, self.rxd = txd, txen, rxd
        self.log, self.clash, self.done = list(bus.log), list(bus.clash), bus.done
        self.out = {t: list(b) for t, b in out.items()}

    def us(self, cyc):
        return cyc * 1e6 / self.clk

    def frames(self):
        return read_line(self.txd, self.txen, self.bit)

    def edited(self, bursts=None, txd=None, out=None):
        r = object.__new__(Rec)
        r.__dict__.update(self.__dict__)
        if bursts is not None:
            r.txd, r.txen = edges_of(sorted(bursts))
        if txd is not None:
            r.txd = txd
        if out is not None:
            r.out = out
        return r


def records(out):
    """An outbox's bytes as [(code, bytes before it)]."""
    got, cur, esc = [], bytearray(), 0
    for b in out:
        if esc == 1:
            if b not in (0x5E, 0x5D):
                raise WireError("outbox: 0x7D followed by 0x%02X" % b)
            cur.append(b ^ 0x20)
            esc = 0
        elif esc == 2:
            if b not in (GOOD, BAD, SENT, GAVE_UP):
                raise WireError("outbox: 0x7E followed by 0x%02X, not a code of the sheet" % b)
            got.append((b, bytes(cur)))
            cur, esc = bytearray(), 0
        elif b == 0x7D:
            esc = 1
        elif b == 0x7E:
            esc = 2
        else:
            cur.append(b)
    if cur or esc:
        raise WireError("outbox: %d bytes after the last record (%s)" % (len(cur), bytes(cur[:20]).hex()))
    return got


def name_of(p):
    k = {RTS: "RTS", CTS: "CTS", ENQ: "ENQ", ACK: "ACK"}.get(p[2], "data")
    return "%s %02X>%02X%s" % (k, p[1], p[0], " (%d bytes)" % len(p) if k == "data" else "")


def names(ps):
    return "[" + ", ".join(name_of(p) for p in ps[:14]) + (", ... %d" % len(ps) if len(ps) > 14 else "") + "]"


def check_wire(rec):
    """Every rule of the sheet about the line. Returns the node's frames."""
    bit, us = rec.bit, rec.us
    frames = rec.frames()
    node = rec.sc.node
    if rec.clash:
        raise WireError("carrier: the node turned its driver on at %.1f us while a peer was sending"
                        % us(rec.clash[0]))
    # when each peer burst was last heard: its last transition on RXD
    heard = []
    for s in rec.log:
        e = [c for c, _ in rec.rxd if s.on <= c <= s.off + 3]
        heard.append((s, e[-1] if e else s.off))
    starts = []
    prev, failed = None, 0                           # the node's frame before; attempts that failed
    for f in frames:
        who = "%s at %.1f us" % (name_of(f.packet), us(f.on))
        if not f.fcs_ok:
            raise WireError("FCS: wrong in the frame at %.1f us" % us(f.on))
        if f.packet[1] != node:
            raise WireError("%s: the source is not the node's ID %02X" % (who, node))
        if f.flags < 2:
            raise WireError("flags: %d before the address, at least 2 needed: %s" % (f.flags, who))
        if not 11.75 <= f.abort <= 18.25:
            raise WireError("abort: %.2f bit times of 1s after the closing flag, 12 to 18 needed: %s" % (f.abort, who))
        if abs(f.mean - 1) > RATE_TOL:
            raise WireError("rate: mean bit time %.4f of 4.3403 us: %s" % (f.mean, who))
        t0 = f.on                                    # when the node took the line
        if f.pulse is not None:
            p = f.pulse
            t0 = p.on
            if p.level or p.edges:
                raise WireError("pulse: TXD is not 0 all through it: %s" % who)
            w = (p.off - p.on) / bit
            if not 1.0 <= w <= 4.05:
                raise WireError("pulse: %.2f bit times long, 1 to 4 needed: %s" % (w, who))
            if (f.on - p.off) / bit <= 2.0:
                raise WireError("pulse: idle for only %.2f bit times after it, more than 2 needed: %s"
                                % ((f.on - p.off) / bit, who))
        before = [(s, e) for s, e in heard if s.on < f.on and not s.yielded]
        for s, _ in before:
            if t0 < s.off - 1 and s.on < t0 - us_c(rec, GRACE_US):
                raise WireError("carrier: starts %.1f us before a peer's driver is off: %s" % (us(s.off - t0), who))
        typ, dst = f.packet[2], f.packet[0]
        if typ in (CTS, ACK):
            want = RTS if typ == CTS else ENQ
            last = [s for s, _ in before if s.frame and s.off <= t0 + 1][-1:]
            if not last or last[0].packet != bytes([node, dst, want]) or (prev and prev.on > last[0].on):
                raise WireError("dialog: nobody asked for this %s" % who)
            gap = us(f.dst_end - last[0].off)
            if gap >= IFG_US:
                raise WireError("IFG: address byte ends %.1f us after the frame it answers, under 200 needed: %s"
                                % (gap, who))
        elif typ == RTS:
            if f.pulse is None:
                raise WireError("pulse: no synchronization pulse before the %s" % who)
            if us(f.dst_end - t0) >= IFG_US:
                raise WireError("IFG: address byte ends %.1f us after the pulse began, under 200 needed: %s"
                                % (us(f.dst_end - t0), who))
            edge = t0 - us_c(rec, GRACE_US)
            idle = max([0] + [e for s, e in heard if s.on < edge] + ([prev.off] if prev else []))
            if us(t0 - idle) < IDG_US:
                raise WireError("IDG: only %.1f us of idle line before the %s" % (us(t0 - idle), who))
            # two RTS running to one address: the first attempt failed
            again = starts and starts[-1] == f.packet
            failed = failed + 1 if again and failed < ATTEMPTS - 1 else 0
            # L is 2 at the least after a deferral and doubles with each failure;
            # where nobody else talks (strict) there was none
            top = WAIT_US + SLOT_US * (min(2 ** (failed + (0 if rec.sc.strict else 1)), 16) - 1)
            if us(t0 - idle) > top:
                raise WireError("back-off: %.0f us of idle line before the %s after %d failed attempts, at most %.0f"
                                % (us(t0 - idle), who, failed, top))
            starts.append(f.packet)
        elif typ < 0x80:
            if prev is None or prev.packet != bytes([dst, node, RTS]):
                raise WireError("dialog: no RTS to %02X just before the %s" % (dst, who))
            since = [s for s, _ in before if s.on > prev.on]
            starts.append(f.packet)
            if dst == 0xFF:
                if since:
                    raise WireError("dialog: the line was busy after the broadcast RTS: %s" % who)
                gap = us(t0 - prev.off)
                if not IFG_US <= gap < IDG_US:
                    raise WireError("IFG: broadcast data starts %.1f us after its RTS, 200 to 400 needed: %s"
                                    % (gap, who))
            else:
                cts = [s for s in since if s.frame]
                if len(cts) != 1 or cts[0].packet != bytes([node, dst, CTS]):
                    raise WireError("dialog: no CTS came for the %s" % who)
                gap = us(f.dst_end - cts[0].off)
                if gap >= IFG_US:
                    raise WireError("IFG: address byte ends %.1f us after the CTS, under 200 needed: %s" % (gap, who))
        else:
            raise WireError("dialog: a node in this role never sends type %02X" % typ)
        prev = f
    return frames


def us_c(rec, us):
    return us * rec.clk / 1e6


def check_content(rec, frames):
    """Both ways: what the node put on the line, and what it told its host."""
    starts, replies, recs, codes = rec.sc.expected()
    got_r = [f.packet for f in frames if f.packet[2] in (CTS, ACK)]
    got_s = [f.packet for f in frames if f.packet[2] not in (CTS, ACK)]
    if got_r != replies:
        raise WireError("answers: %s, expected %s" % (names(got_r), names(replies)))
    if got_s != starts:
        k = next((i for i, (a, b) in enumerate(zip(got_s, starts)) if a != b), min(len(got_s), len(starts)))
        raise WireError("sent: %d frames %s, expected %d %s; first difference at %d"
                        % (len(got_s), names(got_s), len(starts), names(starts), k))
    if not rec.done:
        raise WireError("the peers never got the line for all their dialogs")
    rx, tx = [], []
    for t in (0, 1):
        r = records(rec.out[t])
        a, b = [x for x in r if x[0] in (GOOD, BAD)], [x for x in r if x[0] in (SENT, GAVE_UP)]
        if a and rx or b and tx:
            raise WireError("outbox: one kind of record comes from both outboxes")
        rx, tx = rx or a, tx or b
    if [c for c, _ in tx] != codes or any(d for _, d in tx):
        raise WireError("outbox: results of the host's packets %s, expected %s"
                        % ([(hex(c), d.hex()) for c, d in tx], [hex(c) for c in codes]))
    if [c for c, _ in rx] != [c for c, _ in recs]:
        raise WireError("outbox: received records end in %s, expected %s"
                        % ([hex(c) for c, _ in rx], [hex(c) for c, _ in recs]))
    for i, ((_, g), (c, w)) in enumerate(zip(rx, recs)):
        if c == GOOD and g != w:
            raise WireError("outbox: received packet %d is %s, expected %s" % (i, g[:40].hex(), w[:40].hex()))


def check_backoff(rec, frames):
    """The random part of the wait (only for the scenario where nobody
    answers and nobody else talks): whole slots of 100 us, not always the
    same number. check_wire has held each wait against its limits."""
    gaps = [rec.us(f.pulse.on - p.off) for p, f in zip(frames, frames[1:]) if p.packet == f.packet]
    low = min(gaps)
    for g in gaps:
        off = (g - low + SLOT_US / 2) % SLOT_US - SLOT_US / 2
        if abs(off) > 8:
            raise WireError("back-off: waits of %.1f and %.1f us do not differ by whole slots of 100 us" % (low, g))
    slots = {round((g - low) / SLOT_US) for g in gaps}
    if len(slots) < 5:
        raise WireError("back-off: only %d different waits in %d attempts, not random" % (len(slots), len(gaps) + 1))


def verify(rec):
    frames = check_wire(rec)
    check_content(rec, frames)
    if rec.sc.strict:
        check_backoff(rec, frames)
    return frames


# ------------------------------------------------------------ running the firmware

def codes_in(out):
    """How many records an outbox holds (an escaped 0x7E never appears)."""
    return sum(1 for b in out if b == 0x7E)


def run_fw(name, clk, path=None):
    sc = scenario(name)
    rig = pj.Rig(path or pj.fw_path(FW), clk, symbols={"NODE_ID": sc.node}, max_words=512)
    bus = rig.add(Bus(clk, sc))
    rig.send(sc.inbox)
    _, _, recs, codes = sc.expected()
    end = rig.cycles(sc.limit_us() * 1e3)
    step = rig.cycles(200e3)
    while rig.cycle < end:
        rig.run(step)
        if bus.done and codes_in(rig.out[0]) + codes_in(rig.out[1]) >= len(recs) + len(codes) and not rig.pending():
            break
        if rig.halted(0) and rig.halted(1):
            break
    rig.run(rig.cycles(1.2e6))                       # nothing more may come
    return Rec(sc, clk, rig.edges(TXD), rig.edges(TXEN), rig.edges(RXD), bus, rig.out)


# ------------------------------------------------------------ the tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_localtalk_fits(clk_hz):
    for node in (NODE, 0x01, 0xFE):
        _, syms, words = pj.assemble(pj.fw_path(FW), clk_hz, {"NODE_ID": node}, max_words=512)
        assert words <= 512
        assert syms.get("NODE_ID") == node
    _, syms, _ = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)
    assert syms.get("NODE_ID") == NODE, "NODE_ID is not 0x2A by default"
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", report), report


@pytest.mark.parametrize("name", ["send", "receive", "both", "long_out", "long_in"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_localtalk_decodes(clk_hz, name):
    verify(run_fw(name, clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_localtalk_timing(clk_hz):
    """Waiting for the line: peers talk while the node wants to send."""
    verify(run_fw("defer", clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_localtalk_retries(clk_hz):
    """Nobody answers: 32 attempts with the back-off, then the next packet."""
    verify(run_fw("retries", clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_localtalk_errors(clk_hz):
    verify(run_fw("errors", clk_hz))


def test_localtalk_broken():
    rec = run_fw("small", pj.CLOCKS[0])
    frames = verify(rec)
    for what, copy, pattern in broken_copies(rec, frames):
        with pytest.raises(WireError, match=pattern):
            verify(copy)
            pytest.fail("the copy '%s' passed" % what)


# ------------------------------------------------------------ edited copies

def moved(b, dt):
    dt = int(round(dt))
    return b._replace(on=b.on + dt, off=b.off + dt, edges=[e + dt for e in b.edges])


def edits(rec, frames, legal):
    """Copies of a recording with one thing at a time put a little inside
    (legal) or a little outside a limit. Every place comes from the
    recording's events and the limit, never from where the node put it."""
    bit, node = rec.bit, rec.sc.node
    c_us = lambda x: us_c(rec, x)                                          # noqa: E731
    allb = bursts_of(rec.txd, rec.txen)
    cts = next(f for f in frames if f.packet[2] == CTS)
    rts = next(f for f in frames if f.packet[2] == RTS and f.packet[0] != 0xFF)
    data = next(f for f in frames if f.packet[2] < 0x80 and f.packet[0] != 0xFF)
    bdat = next(f for f in frames if f.packet[2] < 0x80 and f.packet[0] == 0xFF)

    def swap(*pairs, after=None, dt=0):
        """The recording with some bursts replaced (None: removed), and with
        everything on the line from cycle `after` on moved by dt cycles, so
        that one limit is touched and the gaps behind it stay as they were."""
        d = dict((o.on, n) for o, n in pairs)
        dt = int(round(dt))
        late = lambda c: after is not None and c >= after                  # noqa: E731
        out = []
        for b in allb:
            n = d.get(b.on, b)
            if n is not None:
                out.append(moved(n, dt) if late(b.on) else n)
        r = rec.edited(out)
        r.log = [x._replace(on=x.on + dt, off=x.off + dt) if late(x.on) else x for x in rec.log]
        r.rxd = [(c + dt, v) if late(c) else (c, v) for c, v in rec.rxd]
        return r

    def slide(f, dt):
        return swap(after=(f.pulse or f).on, dt=dt)

    def peer_before(f, kind):
        return [s for s in rec.log if s.packet and s.on < f.on and s.packet[2] == kind and s.packet[0] == node][-1]

    def tail(f, n):
        """The abort sequence made n bit times long, its cells kept in step."""
        end = f.off - f.abort * bit
        keep = [e for e in f.burst.edges if e <= end + 0.3 * bit]
        k = 1
        while k < n - 0.02:
            keep.append(int(round(end + k * bit)))
            k += 1
        off = int(round(end + n * bit))
        return swap((f.burst, f.burst._replace(off=off, edges=keep)), after=f.off, dt=off - f.off)

    def pulse(f, width=None, gap=None):
        p = f.pulse
        w = (p.off - p.on) if width is None else width * bit
        off = p.off if gap is None else f.on - gap * bit
        return swap((p, p._replace(on=int(round(off - w)), off=int(round(off)))))

    def stretched(f, mean):
        k, b = mean / f.mean, f.burst
        z = lambda e: int(round(b.on + (e - b.on) * k))                    # noqa: E731
        return swap((b, b._replace(off=z(b.off), edges=[z(e) for e in b.edges])), after=b.off, dt=z(b.off) - b.off)

    idle_since = lambda f: max([0] + [s.off for s in rec.log if s.on < f.on]            # noqa: E731
                               + [b.off for b in allb if b.off < f.pulse.on])
    first = rts.pulse
    out = []
    a = lambda n, v, pat: out.append((n, v, pat))                          # noqa: E731
    req, clear = peer_before(cts, RTS), peer_before(data, CTS)
    prts = next(f for f in frames if f.packet[2] == RTS and f.packet[0] == 0xFF)
    if legal:
        a("CTS address ends at 199.5 us", slide(cts, req.off + c_us(199.5) - cts.dst_end), None)
        a("data address ends at 199.5 us", slide(data, clear.off + c_us(199.5) - data.dst_end), None)
        a("abort of 12", tail(cts, 12), None)
        a("abort of 18", tail(rts, 18), None)
        a("pulse of 1.05", pulse(rts, width=1.05), None)
        a("idle of 2.1 after the pulse", pulse(rts, gap=2.1), None)
        a("RTS after 405 us of idle", slide(rts, idle_since(rts) + c_us(405) - first.on), None)
        a("RTS address 199 us after the pulse began", swap((first, moved(first, rts.dst_end - c_us(199) - first.on)),
                                                           ) if first.on - c_us(100) > idle_since(rts) + c_us(400)
          else rec, None)
        a("broadcast data at 201 us", slide(bdat, prts.off + c_us(201) - (bdat.pulse or bdat).on), None)
        a("broadcast data at 398 us", slide(bdat, prts.off + c_us(398) - (bdat.pulse or bdat).on), None)
        a("mean bit time 0.991", stretched(cts, 0.991), None)
        a("mean bit time 1.009", stretched(cts, 1.009), None)
        return out
    a("CTS address ends at 201 us", slide(cts, req.off + c_us(201) - cts.dst_end), "IFG")
    a("CTS before the RTS has ended", slide(cts, req.off - c_us(3) - (cts.pulse or cts).on), "carrier")
    a("no CTS", swap((cts.burst, None), *([(cts.pulse, None)] if cts.pulse else [])), "answers")
    a("data address ends at 201 us", slide(data, clear.off + c_us(201) - data.dst_end), "IFG")
    a("abort of 11.5", tail(cts, 11.5), "abort")
    a("abort of 18.6", tail(rts, 18.6), "abort")
    a("no pulse", swap((first, None)), "pulse")
    a("pulse of 0.9", pulse(rts, width=0.9), "pulse")
    a("pulse of 4.3", pulse(rts, width=4.3), "pulse")
    a("idle of 1.9 after the pulse", pulse(rts, gap=1.9), "pulse")
    a("RTS after 392 us of idle", slide(prts, idle_since(prts) + c_us(392) - prts.pulse.on), "IDG")
    a("RTS address 201 us after the pulse began", pulse(rts, gap=(rts.on - rts.dst_end + c_us(201)) / bit), "IFG")
    a("broadcast data at 195 us", slide(bdat, prts.off + c_us(195) - (bdat.pulse or bdat).on), "IFG")
    a("broadcast data at 402 us", slide(bdat, prts.off + c_us(402) - (bdat.pulse or bdat).on), "IFG")
    a("mean bit time 0.985", stretched(cts, 0.985), "rate|cell|flag")
    a("mean bit time 1.015", stretched(cts, 1.015), "rate|cell|flag")
    # one flag only: the driver comes on where the last flag starts
    k = 8 * (rts.flags - 1)
    at = rts.cells[k].start
    b = rts.burst
    a("one flag", swap((b, b._replace(on=int(at), level=b.level ^ (len([e for e in b.edges if e <= at]) & 1),
                                      edges=[e for e in b.edges if e > at]))), "flags")
    # a middle edge at 0.59 of its cell
    z = next(c for c in data.cells[8 * data.flags + 30:] if c.bit == 0)
    db = data.burst
    a("a middle edge at 0.59", swap((db, db._replace(edges=[int(round(z.start + 0.59 * bit)) if e == z.mid else e
                                                            for e in db.edges]))), "cell")
    # a 1 of the data field made a 0: the line turned over from mid-cell on
    one = next(c for c in data.cells[8 * data.flags + 40:] if c.bit == 1)
    a("one data bit turned over", rec.edited(txd=pj.invert(rec.txd, int(one.start + 0.5 * bit), data.off + 1)),
      "FCS|abort|frame|bytes")
    # the same content with a right FCS but one other data byte
    p = bytearray(data.packet)
    p[-1] ^= 0x10
    t = [int(round(data.on + x * bit)) for x, _ in fm0(frame_bits(p), 0)]
    end = data.on + int(len(frame_bits(p)) * bit)
    a("another data byte, right FCS", swap((db, Burst(data.on, end, 0, t[1:])), after=data.off, dt=end - data.off),
      "sent")
    o = {k: list(v) for k, v in rec.out.items()}
    w = 0 if any(c in (GOOD, BAD) for c, _ in records(o[0])) else 1
    i = next(i for i, v in enumerate(o[w]) if v == 0x7E and o[w][i + 1] == GOOD)
    a("a received byte wrong", rec.edited(out={**o, w: o[w][:i - 1] + [0x33 if o[w][i - 1] != 0x33 else 0x34]
                                               + o[w][i:]}), "outbox")
    a("a record missing", rec.edited(out={**o, w: o[w][i + 2:]}), "outbox")
    return out


def broken_copies(rec, frames):
    return edits(rec, frames, legal=False)


# ------------------------------------------------------------ a node in Python

class FakeRig:
    """The Rig interface with SimNode in the chip's place. It jumps from
    event to event instead of stepping every cycle."""

    edges = pj.Rig.edges
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, clk):
        self.clk_hz, self.cycle, self.m = clk, 0, self
        self.uo_out, self.rxd = 0, 0
        self.trace = [(0, 0)]
        self.out = {0: [], 1: []}

    def pad(self):
        return (self.uo_out << 16) | (self.rxd << RXD)

    def set_ext(self, pin, v):
        assert pin == RXD
        self.rxd = 1 if v else 0

    def note(self):
        if self.pad() != self.trace[-1][1]:
            self.trace.append((self.cycle, self.pad()))


class SimNode:
    """A right LLAP node for the self-checks. Parameters are the freedoms the
    sheet leaves; `extreme` pushes them to one end or the other."""

    P = dict(lead=0.5, level=0, flags=2, abort=15, pulse=1.5, idle=2.5, scale=1.0, jitter=0.0, late=None,
             reply_pulse=False, wait=1.0, miss=200.0, bc=210.0, split=True, attempts=ATTEMPTS, sense=0.0,
             fault=None)

    def __init__(self, rig, clk, sc, seed=0, **p):
        self.p = dict(self.P, **p)
        self.rig, self.clk, self.bit, self.sc = rig, clk, clk / RATE, sc
        self.rng = random.Random(seed)
        self.q = [bytes([d, t]) + x for d, t, x in sc.sends]
        self.ev = collections.deque()
        self.rx, self.rxl = [], 1            # edges since the line went quiet
        self.quiet = 0                       # last transition heard, or own end
        self.c = self.defers = 0
        self.gen = self.main()
        self.due = next(self.gen)

    @property
    def next(self):
        return min(self.ev[0][0] if self.ev else 1 << 60, self.due)

    def us(self, x):
        return x * self.clk / 1e6

    def __call__(self, c, rxd):
        self.c = c
        woke = False
        if rxd != self.rxl:
            self.rxl = rxd
            if not (self.rig.uo_out >> 6) & 1 and not self.ev and c > self.quiet + 2:
                self.rx.append(c)
                self.quiet = c
                woke = True
        while self.ev and c >= self.ev[0][0]:
            _, txd, en = self.ev.popleft()
            self.rig.uo_out = (txd << 5) | (en << 6)
            self.quiet = c
        if (woke or c >= self.due) and not self.ev:
            self.due = self.gen.send(woke)

    def put(self, t0, packet, pulse):
        """Queue a frame; t0 is when the node takes the line."""
        p, t = self.p, t0
        if pulse:
            self.ev.append((int(t), 0, 1))
            self.ev.append((int(round(t + p["pulse"] * self.bit)), 0, 0))
            t = round(t + p["pulse"] * self.bit) + p["idle"] * self.bit
        lv = p["level"]
        self.ev.append((int(t), lv, 1))
        t += p["lead"] * self.bit
        bits = frame_bits(packet, p["flags"], p["abort"])
        cell = self.bit * p["scale"]
        for x, v in fm0(bits, lv ^ (1 if p["lead"] else 0)):
            j = self.rng.uniform(-1, 1) * p["jitter"] if x else 0
            self.ev.append((int(round(t + (x + j) * cell)), v, 1))
        self.ev.append((int(round(t + len(bits) * cell)), 0, 0))

    def soon(self, packet):
        """When to take the line for an answer: at once, or as late as the
        address byte allows."""
        pulse = self.p["reply_pulse"]
        early = self.quiet + 1.6 * self.bit
        if self.p["late"] is None:
            return early, pulse
        n = len(stuff(lsb_bits(packet[:1])))
        need = self.p["lead"] + (8 * self.p["flags"] + n) * self.p["scale"]
        need += self.p["pulse"] + self.p["idle"] if pulse else 0
        return max(early, self.quiet + self.us(self.p["late"]) - need * self.bit), pulse

    def push(self, code, data=b"", box=1):
        o = self.rig.out[box if self.p["split"] else 0]
        for b in data:
            o.extend([0x7D, b ^ 0x20] if b in (0x7D, 0x7E) else [b])
        o.extend([0x7E, code])

    def listen(self):
        """Take in what was heard once the line is quiet: a frame, or None."""
        while self.c < self.quiet + 1.5 * self.bit:
            yield self.quiet + 1.5 * self.bit
        e, self.rx = self.rx, []
        if len(e) < 20:
            return None
        return self.parse(e)

    def parse(self, e):
        """The peer's edges as line bits, by the time since the last cell
        start, then flags and stuffing. Returns (bytes, whole)."""
        bits, pos, i, seen = [], e[0], 1, False
        # find a full cell to know where cells start
        k = next((j for j in range(len(e) - 1) if (e[j + 1] - e[j]) > 0.75 * self.bit), None)
        if k is None:
            return None
        pos, i = e[k], k + 1
        while i < len(e):
            if e[i] - pos > 0.75 * self.bit:
                bits.append(1)
                pos, i = e[i], i + 1
            else:
                bits.append(0)
                if i + 1 >= len(e):
                    break
                pos, i = e[i + 1], i + 2
        sr, ones, cur, seen = [], 0, [], False
        for b in bits:
            sr = (sr + [b])[-8:]
            if sr == FLAG:
                if seen and len(cur) > 7:
                    body = cur[:-7]
                    raw = bytes(sum(body[x + y] << y for y in range(8)) for x in range(0, len(body) - 7, 8))
                    return raw, len(body) % 8 == 0
                seen, cur, ones = True, [], 0
                continue
            if ones >= 6 and b and seen and len(cur) > 7:       # seven 1s: aborted
                raw = bytes(sum(cur[x + y] << y for y in range(8)) for x in range(0, len(cur) - 7, 8))
                return raw, False
            if ones == 5 and not b:
                ones = 0
                continue
            ones = ones + 1 if b else 0
            cur.append(b)
        return None

    def take(self, got):
        """Answer or deliver a frame. Returns its type if it is good and ours."""
        me = self.sc.node
        if got is None:
            return None
        raw, whole = got
        ok = whole and len(raw) >= 5 and (with_fcs(raw[:-2]) == raw or self.p["fault"] == "gullible")
        if self.p["fault"] == "anyone" and ok and raw[2] in (RTS, ENQ):
            me = raw[0]
        if len(raw) >= 3 and raw[0] in (me, 0xFF) and raw[2] < 0x80:
            self.push(GOOD if ok and 5 <= len(raw) - 2 <= 603 else BAD, raw)
            return None
        if not ok or raw[0] != me:
            return None
        if raw[2] in (RTS, ENQ):
            p = bytes([raw[1], me, CTS if raw[2] == RTS else ACK])
            self.put(*((lambda t: (t[0], p, t[1]))(self.soon(p))))
        return raw[2]

    def main(self):
        far = 1 << 60
        yield 1
        while True:
            if not self.q:
                heard = yield far
                if self.rx:
                    self.take((yield from self.listen()))
                    if self.ev:
                        yield 0
                continue
            pkt, back, tries, sent = self.q.pop(0), 0, 0, False
            while tries < self.p["attempts"] and not sent:
                n = self.rng.randrange(back) if back and self.p["fault"] != "fixed" else 0
                end = self.quiet + self.us(IDG_US + self.p["wait"] + n * SLOT_US)
                blind = self.us(self.p["sense"]) if self.p["fault"] != "rude" else 1 << 60
                while self.c < end and not (self.rx and self.c >= self.rx[0] + blind):
                    yield min(end, self.rx[0] + blind) if self.rx else end
                if self.rx and self.c >= self.rx[0] + blind:     # defer
                    self.defers += 1
                    back = max(back, 2)
                    self.take((yield from self.listen()))
                    if self.ev:
                        yield 0
                    continue
                rts = bytes([pkt[0], self.sc.node, RTS])
                self.rx = []
                self.put(self.c + 1, rts, self.p["fault"] != "pulseless")
                yield 0
                end = self.quiet + self.us(IFG_US)
                clear = busy = False
                while not clear and (self.c < end or self.rx):
                    if not self.rx:
                        yield end
                        continue
                    busy = True              # a pulse alone (None) is not an answer yet
                    clear = self.take((yield from self.listen())) == CTS and pkt[0] != 0xFF
                data = bytes([pkt[0], self.sc.node]) + pkt[1:]
                clear = clear or self.p["fault"] == "blind" and pkt[0] != 0xFF
                if clear:
                    t, pulse = self.soon(data)
                    self.put(t, data, pulse)
                elif pkt[0] == 0xFF and not busy:
                    self.put(self.quiet + self.us(self.p["bc"]), data, self.p["reply_pulse"])
                else:
                    tries += 1
                    back = min(max(back * 2, 2), 16)
                    self.quiet = max(self.quiet, end - self.us(IFG_US) + self.us(self.p["miss"]))
                    continue
                yield 0
                sent = True
            self.push(SENT if sent else GAVE_UP, box=0)


def run_sim(name, clk, seed=0, **p):
    sc = scenario(name)
    rig = FakeRig(clk)
    bus = Bus(clk, sc)
    node = rig.node = SimNode(rig, clk, sc, seed, **p)
    _, _, recs, codes = sc.expected()
    end = rig.cycles(sc.limit_us() * 1e3)
    while rig.cycle < end:
        before = (rig.uo_out, rig.rxd)
        node(rig.cycle, rig.rxd)
        bus(rig)
        rig.note()
        if bus.done and codes_in(rig.out[0]) + codes_in(rig.out[1]) >= len(recs) + len(codes):
            end = min(end, rig.cycle + rig.cycles(1.2e6))
        if (rig.uo_out, rig.rxd) != before:
            rig.cycle += 1
        else:
            rig.cycle = min(end, max(rig.cycle + 1, int(min(node.next, bus.next)) + 1))
    rec = Rec(sc, clk, rig.edges(TXD), rig.edges(TXEN), rig.edges(RXD), bus, rig.out)
    rec.defers = node.defers
    return rec


SIMS = {
    "middle": {},
    "early": dict(lead=0, level=1, flags=2, abort=12, pulse=1.05, idle=2.1, scale=0.9905, wait=0.5, miss=0.0, bc=200.5),
    "late": dict(lead=2.0, level=1, flags=3, abort=18, pulse=3.95, idle=6.0, scale=1.0095, late=199.0, wait=280.0, miss=0.0,
                 bc=398.0, split=False),
    "rough": dict(lead=1.0, jitter=0.025, reply_pulse=True, late=198.0, wait=30.0),
}


# ------------------------------------------------------------ the self-checks

def test_localtalk_selfcheck_vectors():
    # Inside AppleTalk B-22 prints one constant, the remainder of any good frame
    rng = random.Random(5)
    for n in (3, 5, 40, 603):
        p = bytes(rng.randrange(256) for _ in range(n))
        assert book_remainder(lsb_bits(with_fcs(p))) == int("0001110100001111", 2)
        q = bytearray(with_fcs(p))
        q[n // 2] ^= 0x04
        assert book_remainder(lsb_bits(q)) != 0x1D0F
        # x15 of the FCS field is transmitted first: the remainder over the
        # packet alone, complemented, is the field read in line order
        r = book_remainder(lsb_bits(p)) ^ 0xFFFF
        assert lsb_bits(with_fcs(p))[-16:] == [(r >> (15 - i)) & 1 for i in range(16)]
    # RFC 1662 C.2: rows of its table, and its good final value 0xf0b8
    def entry(b):
        for _ in range(8):
            b = (b >> 1) ^ (0x8408 if b & 1 else 0)
        return b
    assert [entry(i) for i in range(8)] == [0x0000, 0x1189, 0x2312, 0x329B, 0x4624, 0x57AD, 0x6536, 0x74BF]
    assert [entry(i) for i in range(248, 256)] == [0x7BC7, 0x6A4E, 0x58D5, 0x495C, 0x3DE3, 0x2C6A, 0x1EF1, 0x0F78]
    assert fcs16(with_fcs(b"Inside AppleTalk")) ^ 0xFFFF == 0xF0B8
    # Figure A-1: 1 1 0 1 0 starting high
    assert fm0([1, 1, 0, 1, 0], 1) == [(0.0, 1), (1.0, 0), (2.0, 1), (2.5, 0), (3.0, 1), (4.0, 0), (4.5, 1)]
    # the frames of the sheet
    assert with_fcs(bytes.fromhex("2a1784")).hex() == SHEET_RTS
    assert with_fcs(bytes.fromhex("172a85")).hex() == SHEET_CTS
    assert with_fcs(bytes.fromhex("472a020006deadbeef")).hex() == SHEET_DATA
    # encoder to decoder, every length of flag and abort, both levels
    for flags in (2, 3, 5):
        for abort in (12, 15, 18):
            for level in (0, 1):
                p = bytes(rng.randrange(256) for _ in range(rng.randrange(3, 30))) + b"\xff\xff\x7e"
                bits = frame_bits(p, flags, abort)
                e = [int(round(100 + x * 260)) for x, _ in fm0(bits, level)]
                f = read_frame(Burst(100, 100 + 260 * len(bits), level, e[1:]), 260.0)
                assert (f.packet, f.fcs_ok, f.flags, round(f.abort)) == (p, True, flags, abort)


SHEET_RTS, SHEET_CTS, SHEET_DATA = "2a178438ac", "172a85bac2", "472a020006deadbeef733b"


@pytest.mark.parametrize("sim", sorted(SIMS))
def test_localtalk_selfcheck_model(sim):
    """A right node, with its freedoms in the middle and at both ends, passes
    every check; copies just inside each limit pass, just outside fail."""
    for clk in pj.CLOCKS + (RTL_CLK_HZ,):
        for name in ("send", "receive", "both", "long_out", "long_in", "defer", "retries", "errors", "small", "rtl"):
            verify(run_sim(name, clk, **SIMS[sim]))
    for clk in pj.CLOCKS:
        rec = run_sim("small", clk, **SIMS[sim])
        frames = verify(rec)
        for what, copy, _ in edits(rec, frames, legal=True):
            try:
                verify(copy)
            except WireError as e:
                pytest.fail("%s: the legal copy '%s' was refused: %s" % (sim, what, e))
        for what, copy, pattern in broken_copies(rec, frames):
            with pytest.raises(WireError, match=pattern):
                verify(copy)
                pytest.fail("%s: the copy '%s' passed" % (sim, what))


def test_localtalk_selfcheck_collisions():
    """A node that takes 17 us to notice a pulse sometimes starts together
    with a peer. The sheet allows that, the peer steps back, all is well."""
    met = 0
    for wait in range(8, 40, 2):
        rec = run_sim("both", pj.CLOCKS[0], seed=wait, wait=wait, sense=17.0)
        verify(rec)
        met += sum(s.yielded for s in rec.log)
    assert met >= 3, "only %d collisions: this check shows nothing" % met


WRONG = {
    # a rule of behaviour broken, where, and what must catch it
    "slow to answer": ("receive", dict(late=230.0), "IFG"),
    "waits 340 us": ("both", dict(wait=-60.0), "IDG"),
    "always the same wait": ("retries", dict(fault="fixed"), "back-off"),
    "waits too long": ("retries", dict(miss=320.0), "back-off"),
    "31 attempts": ("retries", dict(attempts=31), "sent"),
    "no carrier sense": ("defer", dict(fault="rude"), "carrier|IDG"),
    "ignores the FCS": ("errors", dict(fault="gullible"), "answers|dialog|sent|outbox"),
    "answers for others": ("errors", dict(fault="anyone"), "answers|source"),
    "no pulse": ("send", dict(fault="pulseless"), "pulse"),
    "data without a CTS": ("errors", dict(fault="blind"), "dialog"),
    "one flag": ("send", dict(flags=1), "flag"),
    "abort of 8": ("send", dict(abort=8), "abort"),
    "2% slow": ("send", dict(scale=1.02), "rate|cell"),
}


@pytest.mark.parametrize("wrong", sorted(WRONG))
def test_localtalk_selfcheck_wrong_nodes(wrong):
    """Nodes that break one rule of behaviour are caught."""
    name, p, pattern = WRONG[wrong]
    rec = run_sim(name, pj.CLOCKS[0], **p)
    with pytest.raises(WireError, match=pattern):
        verify(rec)


def test_localtalk_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text(".equ CLK_HZ, 60000000\n.equ NODE_ID, 0x2A\n        halt\n")
    for name in ("send", "receive"):
        with pytest.raises(WireError):
            verify(run_fw(name, pj.CLOCKS[0], str(null)))


# ------------------------------------------------------------ the RTL case

def rtl_case(clk_hz=60_000_000):
    """One dialog each way: a peer sends the node five data bytes and the
    node sends the packet its host left in the inbox before the run."""
    clk = clk_hz
    sc = scenario("rtl")
    bus = Bus(clk, sc)
    words = 256
    try:
        words = pj.assemble(pj.fw_path(FW), clk, max_words=512)[2]
    except OSError:
        pass

    def check(rig):
        rec = Rec(sc, clk, rig.edges(TXD), rig.edges(TXEN), rig.edges(RXD), bus, rig.out)
        verify(rec)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(sc.inbox), models=[bus],
                cycles=int(RTL_US * clk / 1e6), pins={"txd": TXD, "txen": TXEN, "rxd": RXD},
                max_words=512 if words > 256 else 256, drain=True, check=check)


RTL_US = 3850                        # the slowest node the sheet allows ends at 3.71 ms


def test_localtalk_rtl_case():
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
