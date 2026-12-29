"""Hidden judge for round 2, R2-28 `crsf`: Keyer as the flight controller
(address 0xC8) on CRSF's dual-wire full-duplex UART, 416666 baud 8N1.

The judge's Python tester plays the R/C receiver on ui3 (Keyer's RX) and
listens on uo5 (Keyer's TX). It sends frames of every length, requests, and
damaged frames, back to back and while Keyer is sending; the host gives Keyer
frames to send. The verdict is taken from the recorded edges of both lines
and the outbox bytes alone:

- chars()     the UART layer: 8N1, every edge against its place;
- frames()    the CRSF layer of Keyer's line: sync, length, CRC-8 0xD5;
- expected()  what the frames seen on Keyer's RX line require of it: the
              records for the host and the replies;
- judge()     compares, and measures the limits TASK.md gives.

Fact ids KR28.n are in facts.md, the sheet's own limits are marked "sheet".
"""

import collections
import functools
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/crsf.s"
RX, TX = 11, 21                 # ui3, uo5
BAUD = 416666                   # KR28.1
CHAR = 10                       # bits of an 8N1 character

# Limits of the sheet (TASK.md), in seconds. The source gives none of them.
EDGE = 120e-9                   # an edge inside a character
GAP = 24e-6                     # idle between two characters of a frame
RISE = 100e-6                   # TX high after reset
SETTLE = 24e-6                  # TX high before the first start bit
REPLY = 2e-3                    # reply after its request
NEXT = 100e-6                   # a waiting host frame after the line is free
RESYNC = 250e-6                 # idle the tester leaves after a damaged frame
FIRST = 200e-6                  # the tester's first start bit

SYNC = 0xC8
ME = 0xC8
LEN_MIN, LEN_MAX = 2, 62        # KR28.6
# KR28.5, KR28.10: 0x00, 0xC8 and the device addresses the source lists.
SYNCS = frozenset([0x00, 0x0E, 0x10, 0x12, 0x13, 0x14, 0x80] + list(range(0x90, 0x98)) +
                  [0xC0, 0xC2, 0xC4, 0xC8, 0xCC, 0xCE, 0xEA, 0xEB, 0xEC, 0xED, 0xEE])
# Listed as reserved or dynamic: neither accepted nor refused, never sent.
UNSURE = frozenset(list(range(0x20, 0x80)) + [0x8A, 0xB0, 0xB2, 0xCA, 0xF0, 0xF2])
NOSYNC = sorted(set(range(256)) - SYNCS - UNSURE)
PING, INFO, ENTRY, READ, WRITE = 0x28, 0x29, 0x2B, 0x2C, 0x2D
REPLIES = (INFO, ENTRY, WRITE)

INFO_DATA = (b"Keyer\0" + bytes.fromhex("0001E240") + bytes.fromhex("00000514") +
             bytes.fromhex("00020103") + bytes([1, 0]))
ROOT_DATA = bytes([0, 0x0B]) + b"ROOT\0" + bytes([1, 0xFF])
NVALUES = 4


def param_data(value):
    return bytes([0, 0x09]) + b"Mode\0" + b"0;1;2;3\0" + bytes([value, 0, NVALUES - 1, 0, 0])


# ------------------------------------------------------------------ codec

def crc8(data, poly=0xD5):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ poly) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def frame(body, sync=SYNC):
    """sync, length, type and payload (`body`), CRC."""
    return bytes([sync, len(body) + 1]) + bytes(body) + bytes([crc8(body)])


def reply_to(body, value):
    """(the reply's frame or None, the parameter's value afterwards)."""
    t = body[0]
    if t == PING and len(body) >= 3 and body[1] in (ME, 0x00):
        return frame(bytes([INFO, body[2], ME]) + INFO_DATA), value
    if t == READ and len(body) >= 5 and body[1] == ME:
        n = body[3]
        data = ROOT_DATA if n == 0 else param_data(value) if n == 1 else bytes([0, 0x7F])
        return frame(bytes([ENTRY, body[2], ME, n, 0]) + data), value
    if t == WRITE and len(body) >= 5 and body[1] == ME and body[3] == 1 and body[4] < NVALUES:
        return frame(bytes([WRITE, body[2], ME, 1, body[4]])), body[4]
    return None, value


Char = collections.namedtuple("Char", "start byte")
Frame = collections.namedtuple("Frame", "start end raw at")     # at: each character's start


def bit(clk):
    return clk / BAUD


def chars(edges, clk, t_end, tol=None):
    """The characters of one line from its edges: ([Char], [problem]). `tol`:
    seconds an edge may be off its place (None: not checked)."""
    T = bit(clk)
    lim = None if tol is None else tol * clk + 0.5
    out, bad = [], []
    i = next((k for k, (_, v) in enumerate(edges) if v == 1), len(edges))   # low from reset
    n = len(edges)
    while i < n:
        if edges[i][1] == 1:
            i += 1
            continue
        c0 = edges[i][0]
        if c0 + CHAR * T > t_end:
            bad.append(("wire", "a character begun at %d is cut by the end of the run" % c0))
            break
        level, j, bits = 0, i + 1, []
        for k in range(CHAR):
            while j < n and edges[j][0] <= c0 + (k + 0.5) * T:
                level = edges[j][1]
                j += 1
            bits.append(level)
        if lim is not None:
            for c, v in edges[i + 1:j]:
                d = c - c0
                off = d - round(d / T) * T
                if abs(off) > lim:
                    bad.append(("timing", "edge %d cycles off its place in the character at %d" % (off, c0)))
        if bits[0] != 0 or bits[9] != 1:
            bad.append(("wire", "framing error in the character at %d" % c0))
            while j < n and edges[j][1] == 0:
                j += 1
            i = j
            continue
        out.append(Char(c0, sum(b << k for k, b in enumerate(bits[1:9]))))
        if j < n and lim is not None and edges[j][0] < c0 + CHAR * T - lim:
            bad.append(("timing", "stop bit of the character at %d is short" % c0))
        i = j
    return out, bad


def frames(chs, clk):
    """The CRSF frames of Keyer's line: ([Frame], [problem])."""
    T = bit(clk)
    out, bad = [], []
    i = 0
    while i < len(chs):
        if chs[i].byte != SYNC:
            bad.append(("wire", "0x%02X at %d where a sync byte 0xC8 is due" % (chs[i].byte, chs[i].start)))
            i += 1
            continue
        if i + 1 >= len(chs) or not LEN_MIN <= chs[i + 1].byte <= LEN_MAX:
            bad.append(("wire", "no valid length after the sync byte at %d" % chs[i].start))
            i += 1
            continue
        g = chs[i:i + 2 + chs[i + 1].byte]
        raw = bytes(c.byte for c in g)
        if len(g) < 2 + raw[1]:
            bad.append(("wire", "the frame at %d is cut short" % g[0].start))
            break
        for a, b in zip(g, g[1:]):
            idle = b.start - a.start - CHAR * T
            if idle > GAP * clk + 1:
                bad.append(("timing", "%.1f us idle inside the frame at %d" % (idle / clk * 1e6, g[0].start)))
        if crc8(raw[2:-1]) != raw[-1]:
            bad.append(("wire", "wrong CRC in the frame at %d: %s" % (g[0].start, raw.hex())))
        out.append(Frame(g[0].start, g[-1].start + CHAR * T, raw, [c.start for c in g]))
        i += len(g)
    return out, bad


def expected(chs, clk):
    """What the characters on Keyer's RX line require: (records, replies).
    A record is a list of byte values (None: any); a reply is (start of the
    request's CRC byte, its end, frame)."""
    T = bit(clk)
    cut = 100e-6 * clk

    def apart(k):               # idle after character k, or the end
        return k + 1 >= len(chs) or chs[k + 1].start - chs[k].start - CHAR * T > cut

    def skip(k):                # past the next idle time
        while not apart(k):
            k += 1
        return k + 1

    records, replies, value, i = [], [], 0, 0
    while i < len(chs):
        if chs[i].byte not in SYNCS:
            i = skip(i)
            continue
        if apart(i):
            i += 1
            continue
        n = chs[i + 1].byte
        if not LEN_MIN <= n <= LEN_MAX:
            i = skip(i + 1)
            continue
        got, k = [], i + 1
        while len(got) < n and not apart(k):
            k += 1
            got.append(chs[k].byte)
        if len(got) < n:
            keep = got[:n - 1]
            records.append([n] + keep + [None] * (n - 1 - len(keep)) + [0])
        else:
            ok = crc8(got[:-1]) == got[-1]
            records.append([n] + got[:-1] + [1 if ok else 0])
            if ok:
                r, value = reply_to(bytes(got[:-1]), value)
                if r:
                    replies.append((chs[k].start, chs[k].start + CHAR * T, r))
        i = k + 1
    return records, replies


# ------------------------------------------------------------------ verdict

def judge(clk, t_end, tx_edges, rx_edges, out0, out1, sent, host):
    """Every departure from TASK.md, as (kind, text). `sent`: the bytes the
    tester was to send; `host`: [(cycle given, LEN+type+payload bytes)]."""
    bad = []
    T = bit(clk)
    us = lambda c: c / clk * 1e6        # noqa: E731
    # the line before the first character
    if len(tx_edges) < 2 or tx_edges[1][1] != 1:
        return [("wire", "TX (uo5) never goes high")]
    rise = 0 if tx_edges[0][1] else tx_edges[1][0]
    if rise > RISE * clk + 1:
        bad.append(("timing", "TX goes high only %.1f us after reset" % us(rise)))
    tc, b = chars(tx_edges, clk, t_end, EDGE)
    bad += b
    if tc and tc[0].start - rise < SETTLE * clk - 1:
        bad.append(("timing", "TX high for only %.1f us before the first start bit" % us(tc[0].start - rise)))
    if tx_edges[-1][1] != 1:
        bad.append(("wire", "TX is left low"))
    tf, b = frames(tc, clk)
    bad += b
    rc, b = chars(rx_edges, clk, t_end)
    bad += [("run", "tester's line: " + t) for _, t in b]
    if bytes(c.byte for c in rc) != bytes(sent):
        bad.append(("run", "the run ended before the tester had sent everything"))
    records, replies = expected(rc, clk)

    # replies: content, order and time
    got = [f for f in tf if f.raw[2] in REPLIES]
    for k in range(max(len(got), len(replies))):
        if k >= len(got):
            bad.append(("content", "reply %d missing: %s" % (k, replies[k][2].hex())))
            break
        if k >= len(replies):
            bad.append(("content", "a reply nobody asked for: %s" % got[k].raw.hex()))
            break
        crc_at, end, want = replies[k]
        if got[k].raw != want:
            bad.append(("content", "reply %d is %s, due %s" % (k, got[k].raw.hex(), want.hex())))
            break
        if got[k].start < crc_at + 9 * T * 0.99:
            bad.append(("timing", "reply %d starts before its request has ended" % k))
        if got[k].start - end > REPLY * clk + 1:
            bad.append(("timing", "reply %d late: %.1f us after its request" % (k, us(got[k].start - end))))
    # the host's frames
    own = [f for f in tf if f.raw[2] not in REPLIES]
    for k in range(max(len(own), len(host))):
        if k >= len(own):
            bad.append(("content", "host frame %d missing: %s" % (k, host[k][1].hex())))
            break
        if k >= len(host):
            bad.append(("content", "a frame the host never gave: %s" % own[k].raw.hex()))
            break
        want = frame(host[k][1][1:])
        if own[k].raw != want:
            bad.append(("content", "host frame %d is %s, due %s" % (k, own[k].raw.hex(), want.hex())))
            break
    ends = {f.start: (tf[i - 1].end if i else (RISE + SETTLE) * clk) for i, f in enumerate(tf)}
    for k, (f, h) in enumerate(zip(own, host)):
        wait = f.start - max(h[0], ends[f.start])
        if wait > NEXT * clk + 1:
            bad.append(("timing", "host frame %d waits %.1f us with the line free" % (k, us(wait))))
    # the outbox
    if out0 and out1:
        bad.append(("host", "bytes in both outboxes"))
    out = list(out0) + list(out1)
    i = 0
    for k, r in enumerate(records):
        g = out[i:i + len(r)]
        if len(g) < len(r) or any(w is not None and w != x for w, x in zip(r, g)):
            bad.append(("host", "record %d is %s, due %s" % (
                k, bytes(g).hex(), "".join("??" if w is None else "%02x" % w for w in r))))
            break
        i += len(r)
    else:
        if i < len(out):
            bad.append(("host", "%d bytes too many in the outbox: %s" % (len(out) - i, bytes(out[i:]).hex())))
    return bad


# ------------------------------------------------------------------ the tester

Item = collections.namedtuple("Item", "data gaps before request")
# gaps: idle bits before each character after the first; before: idle seconds
# before the first; request: Keyer must answer it


class Listener:
    """A UART receiver run cycle by cycle: feed the level, get (start, byte)."""

    def __init__(self, T):
        self.T, self.prev, self.t0, self.k, self.sh, self.at = T, 0, None, 0, 0, 0

    def step(self, c, v):
        if self.t0 is None:
            if self.prev and not v:
                self.t0, self.k, self.sh, self.at = c, 0, 0, c + 0.5 * self.T
            self.prev = v
            return None
        self.prev = v
        if c < self.at:
            return None
        k, self.k = self.k, self.k + 1
        self.at += self.T
        if 1 <= k <= 8:
            self.sh |= v << (k - 1)
        elif k == 9:
            t0, self.t0 = self.t0, None
            return (t0, self.sh) if v else None
        return None


class Tester:
    """The R/C receiver: plays its items on ui3; a request waits until the one
    before it is answered (or 3.6 ms have passed). Everything else goes on."""
    __test__ = False

    def __init__(self, clk, items, rate=1.0):
        self.clk, self.items = clk, list(items)
        self.T = bit(clk) / rate
        self.ev = collections.deque()
        self.i = 0
        self.free = FIRST * clk         # when the line is free for the next item
        self.waiting = None             # give up on a reply at this cycle
        self.ear = Listener(bit(clk))
        self.buf = []
        self.seen = 0                   # host frames heard
        self.begun = False

    @property
    def done(self):
        return self.i >= len(self.items) and not self.ev and self.waiting is None

    def __call__(self, rig):
        c = rig.cycle
        if not self.begun:
            self.begun = True
            rig.set_ext(RX, 1)
        ch = self.ear.step(c, rig.level(TX))
        if ch:
            self.hear(ch[1], c)
        if self.waiting is not None and c > self.waiting:
            self.waiting = None
        if self.ev:
            if c >= self.ev[0][0]:
                rig.set_ext(RX, self.ev.popleft()[1])
        elif self.i < len(self.items):
            it = self.items[self.i]
            if not (it.request and self.waiting is not None) and c + 2 >= self.free + it.before * self.clk:
                self.i += 1
                self.play(it, max(c + 2, self.free + it.before * self.clk))

    def play(self, it, t):
        lv = 1
        for k, b in enumerate(it.data):
            if k:
                t += it.gaps[k - 1] * self.T
            for j, v in enumerate([0] + [(b >> n) & 1 for n in range(8)] + [1]):
                if v != lv:
                    self.ev.append((int(round(t + j * self.T)), v))
                    lv = v
            t += CHAR * self.T
        self.free = t
        if it.request:
            self.waiting = t + 3.6e-3 * self.clk

    def hear(self, b, c):
        self.buf.append(b)
        if self.buf[0] != SYNC:
            self.buf = []
        elif len(self.buf) >= 3 and len(self.buf) == self.buf[1] + 2:
            if self.buf[2] in REPLIES:
                self.waiting = None
            else:
                self.seen += 1
            self.buf = []


def item(data, before=0.0, request=False, gaps=None):
    return Item(bytes(data), gaps or [0] * (len(data) - 1), before, request)


OTHERS = sorted(SYNCS - {0x00, ME})
ORIGINS = OTHERS + [0x20, 0x55, 0x7F]


def background(rng, n):
    """The body of a frame with length n that Keyer must not answer."""
    b = bytearray(rng.randrange(256) for _ in range(n - 1))
    if rng.random() < 0.15 and n >= 7:
        b[0] = rng.choice((PING, READ, WRITE))
    if b[0] in (PING, READ, WRITE):
        if n < 7:
            b[0] = 0x1E
        else:
            b[1] = rng.choice(OTHERS)
    return bytes(b)


def request(rng, kind):
    """The body of a request to Keyer; some have fields it does not know."""
    org = rng.choice(ORIGINS)
    if kind == "ping":
        b = [PING, ME, org]
    elif kind == "call":
        b = [PING, 0x00, org]
    elif kind == "root":
        b = [READ, ME, org, 0, 0]
    elif kind == "read":
        b = [READ, ME, org, 1, 0]
    elif kind == "beyond":
        b = [READ, ME, org, rng.randrange(2, 256), 0]
    else:
        b = [WRITE, ME, org, 1, int(kind[-1])]
    if rng.random() < 0.3:
        b += [rng.randrange(256) for _ in range(rng.randrange(1, 6))]
    return bytes(b)


KINDS = ["read", "ping", "write2", "call", "read", "root", "write3", "beyond", "read", "write1", "ping",
         "read", "write0", "read", "beyond"]


def host_frame(rng, n):
    """n bytes for the inbox: LEN = n, a type that is not a reply's, payload."""
    t = rng.choice([x for x in range(256) if x not in REPLIES])
    return bytes([n, t] + [rng.randrange(256) for _ in range(n - 2)])


def script(name):
    """(items, [(seconds, host frame)], the tester's rate)."""
    rng = random.Random("crsf " + name)
    items, host, rate = [], [], 1.0
    if name in ("short", "slow", "fast"):
        rate = {"short": 1.0, "slow": 0.99, "fast": 1.01}[name]
        syncs = [0xC8] + sorted(SYNCS)
        rng.shuffle(syncs)
        kinds = KINDS if name == "short" else KINDS[:9]
        lens = [2, 3, 24, 4, 2, 5, 12, 7]
        # requests to others: no reply, and the value stays
        other = [[PING, 0xEA, 0xEE], [WRITE, 0xEE, 0xEA, 1, 1], [READ, 0xEC, 0xEA, 1, 0]]
        for k, kind in enumerate(kinds):
            third = bytes(other[k // 2 % 3]) if k % 2 == 0 else background(rng, rng.randrange(2, 14))
            for body, req in ((request(rng, kind), True), (background(rng, lens[k % len(lens)]), False),
                              (third, False)):
                f = frame(body, syncs.pop() if syncs else rng.choice(sorted(SYNCS)))
                gaps = [rng.choice((0, 0, 0, rng.random() * 9.8)) for _ in f[1:]]
                items.append(item(f, rng.choice((0, 0, rng.random() * 60e-6, 150e-6)), req,
                                  gaps if rng.random() < 0.6 else None))
        host = [(0.0, host_frame(rng, 2)), (0.0, host_frame(rng, 5))]
        host += [(0.6e-3 * k, host_frame(rng, rng.choice((2, 3, 9, 14, 20)))) for k in range(1, 14)]
    elif name == "long":                # both lines full, requests in between
        for k, kind in enumerate(("write3", "read", "call", "beyond", "root", "write2", "read")):
            items.append(item(frame(request(rng, kind)), 0, True))
            for n in ((62,), (61, 24), (24, 24, 40), (62, 3), (24,), (50, 2), (24,))[k]:
                items.append(item(frame(background(rng, n))))
        host = [(0.0, host_frame(rng, n)) for n in (62, 62, 24, 61, 2, 62, 40, 62, 33)]
    elif name == "errors":
        items = damaged(rng)
        host = [(0.9e-3 * k, host_frame(rng, 6 + k)) for k in range(6)]
    return items, host, rate


def damaged(rng):
    """Requests and other frames, each fault followed by something whole."""
    items, late = [], RESYNC

    def good(kind, before=0.0):
        items.append(item(frame(request(rng, kind)), before, True))

    def flip(f, k):
        f = bytearray(f)
        f[k] ^= 1 << rng.randrange(8)
        return bytes(f)

    good("write2")
    # one wrong bit in the CRC byte, the value, the payload: refused, and the
    # frame behind it, with no idle time between, is taken
    w = bytes([WRITE, ME, 0xEA, 1, 1])
    items.append(item(frame(w)[:-1] + bytes([frame(w)[-1] ^ 0x10])))
    good("read")
    items.append(item(flip(frame(w), 6)))
    p = frame(bytes([PING, ME, 0xEC]))
    items.append(item(flip(p, len(p) - 1)))
    good("read")
    f = frame(background(rng, 24))
    items.append(item(flip(f, 9)))
    items.append(item(frame(background(rng, 5))))
    # the CRC of the wrong bytes (sync and length in it), and the 0xBA one
    items.append(item(p[:-1] + bytes([crc8(p[:-1])])))
    items.append(item(p[:-1] + bytes([crc8(p[2:-1], 0xBA)])))
    good("ping")
    # a length out of range: the whole of it is dropped, a frame inside too
    for k, n in enumerate((0, 1, 63, 64, 255, 200, 128)):
        tail = p if k % 2 else bytes(rng.randrange(256) for _ in range(rng.randrange(1, 12)))
        items.append(item(bytes([rng.choice((0xC8, 0x00, 0xEA)), n]) + tail))
        if k in (1, 3, 5):
            good("read", late)
        else:
            items.append(item(frame(background(rng, 4 + k)), late))
    # not a sync byte
    for k in range(4):
        items.append(item(bytes([rng.choice(NOSYNC)]) + (p if k % 2 else p[1:])))
        items.append(item(frame(background(rng, 3 + k)), late))
    # frames cut short: after the sync byte, the length, inside, before the CRC
    f = frame(bytes([WRITE, ME, 0xEE, 1, 3]))
    for n, kind in ((1, "read"), (2, "ping"), (5, "read"), (len(f) - 1, "read")):
        items.append(item(f[:n]))
        good(kind, late)
    items.append(item(frame(background(rng, 62))[:20]))
    items.append(item(frame(background(rng, 24)), late))
    good("write1")
    good("read")
    return items


Run = collections.namedtuple("Run", "clk t_end tx rx out0 out1 sent host")


def play(rig, name, clk):
    """Run one script on a rig (the golden model, or the judge's own device)."""
    items, host, rate = script(name)
    t = rig.add(Tester(clk, items, rate))
    queue = collections.deque((int(s * clk), h) for s, h in host)
    given = list(queue)

    def feeder(r):
        while queue and r.cycle >= queue[0][0]:
            r.send(queue.popleft()[1])

    rig.add(feeder)
    sent = b"".join(i.data for i in items)
    # an upper limit: everything in turn, with each reply at its latest
    limit = (FIRST + sum(len(i.data) * 2.5 * CHAR / BAUD + i.before + i.request * 3.6e-3 for i in items) +
             sum(len(h) + 2 for _, h in host) * 2 * CHAR / BAUD + 2e-3) * clk
    rig.run(until=lambda r: t.done and t.seen >= len(host), limit=int(limit))
    rig.run(cycles=int(500e-6 * clk))
    return Run(clk, rig.cycle, rig.edges(TX), rig.edges(RX), list(rig.out[0]), list(rig.out[1]), sent, given)


@functools.lru_cache(maxsize=None)
def fw_run(clk, name, path=None):
    p = path or pj.fw_path(FW)
    assert os.path.exists(p), "no firmware: %s does not exist" % p
    rig = pj.Rig(p, clk, max_words=512)
    rig.set_ext(RX, 1)
    return play(rig, name, clk)


def told(bad, n=6):
    return "\n".join("%s: %s" % b for b in bad[:n])


# ------------------------------------------------------------------ broken copies

def shift(edges, c0, d):
    """The recording with everything from cycle c0 on d cycles later."""
    return [(c + d if c >= c0 else c, v) for c, v in edges]


def broken_copies(run):
    """{name: (kind the judge must report, Run)}, each placed from the
    recording's own characters and the limit itself (FB-075)."""
    clk, T = run.clk, bit(run.clk)
    tc, _ = chars(run.tx, clk, run.t_end)
    tf, _ = frames(tc, clk)
    rc, _ = chars(run.rx, clk, run.t_end)
    _, replies = expected(rc, clk)
    own = next(f for f in tf if f.raw[2] not in REPLIES and len(f.raw) > 6)
    rep = next(f for f in tf if f.raw[2] in REPLIES)
    at = lambda s, k: int(round(s + k * T))     # noqa: E731
    out = {}

    def tx(name, kind, edges, grow=0):
        out[name] = (kind, run._replace(tx=edges, t_end=run.t_end + grow))

    s = own.at[4]
    tx("data bit", "wire", pj.invert(run.tx, at(s, 4), at(s, 5)))
    s = rep.at[5]
    tx("reply bit", "wire", pj.invert(run.tx, at(s, 1), at(s, 2)))
    tx("stop bit", "wire", pj.invert(run.tx, at(own.at[3], 9), at(own.at[3], 10)))
    # an edge inside a character 60 ns past the limit
    s = own.at[0]                               # 0xC8: rises at bit 4 (data bit 3)
    e = next(c for c, v in run.tx if v == 1 and s + 3.5 * T < c < s + 4.5 * T)
    tx("edge", "timing", [(int(s + 4 * T + (EDGE + 60e-9) * clk) if c == e else c, v) for c, v in run.tx])
    # idle inside a frame, 1 us past the limit
    a, b = own.at[2], own.at[3]
    d = int(a + CHAR * T + (GAP + 1e-6) * clk) - b
    tx("gap", "timing", shift(run.tx, b, d), d)
    # the first reply 5 us past the limit
    d = int(replies[0][1] + (REPLY + 5e-6) * clk) - rep.start
    tx("late", "timing", shift(run.tx, rep.start, d), d)
    # high too late, and too short before the first start bit
    rise = run.tx[1][0]
    d = int((RISE + 2e-6) * clk) - rise
    tx("rise", "timing", shift(run.tx, 1, d), d)
    first = tc[0].start
    tx("settle", "timing", [(first - int((SETTLE - 2e-6) * clk) if c == rise and k == 1 else c, v)
                            for k, (c, v) in enumerate(run.tx)])
    # a frame gone, a reply gone, the line upside down
    for name, f in (("no frame", own), ("no reply", rep)):
        tx(name, "content", [x for x in run.tx if not f.start <= x[0] < f.end - 0.5 * T])
    tx("polarity", "wire", [(c, 1 - v) for c, v in run.tx])
    which = "out1" if run.out1 else "out0"
    o = list(getattr(run, which))
    for name, x in (("record byte", o[:2] + [o[2] ^ 4] + o[3:]), ("record lost", o[:3] + o[4:]),
                    ("record more", o + [0]), ("record none", [])):
        out[name] = ("host", run._replace(**{which: x}))
    n = o[0]
    out["status"] = ("host", run._replace(**{which: o[:n] + [o[n] ^ 1] + o[n + 1:]}))
    return out


def assert_broken(run):
    copies = broken_copies(run)
    assert len(copies) == 16
    for name, (kind, r) in copies.items():
        bad = judge(*r)
        assert any(k == kind for k, _ in bad), "broken copy '%s' passes: %s" % (name, bad[:3])


# ------------------------------------------------------------------ the firmware's tests

def timing_report(clk=None):
    """keyerasm --check-timing on the file as it is, or with -D CLK_HZ."""
    if clk:
        return pj.check_timing(pj.fw_path(FW), clk)
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW), "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


@pytest.mark.parametrize("clk", pj.CLOCKS + (None,))
def test_crsf_fits(clk):
    p = pj.fw_path(FW)
    assert os.path.exists(p), "no firmware: %s does not exist" % p
    with open(p) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,?\s*60_?000_?000\b", f.read(), re.M), ".equ CLK_HZ, 60000000 missing"
    if clk:
        _, _, words = pj.assemble(p, clk, max_words=512)
        assert words <= 512
    ok, report = timing_report(clk)
    assert ok, report
    assert not re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


@pytest.mark.parametrize("clk", pj.CLOCKS)
@pytest.mark.parametrize("name", ["short", "long", "slow", "fast"])
def test_crsf_decodes(clk, name):
    bad = judge(*fw_run(clk, name))
    assert not bad, told(bad)


def sigrok_bytes(run, path):
    vcd = pj.write_vcd(path, run.clk, {"tx": run.tx}, run.t_end)
    anns = pj.decode(vcd, ["uart:rx=tx:baudrate=%d" % BAUD])
    faults = [a for a in anns if "arning" in a.row or "rror" in a.text]
    return bytes(int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2), faults


@pj.need_sigrok()
@pytest.mark.parametrize("clk", pj.CLOCKS)
def test_crsf_sigrok(clk, tmp_path):
    """The UART layer again, read by sigrok's uart decoder."""
    run = fw_run(clk, "short")
    got, faults = sigrok_bytes(run, tmp_path / "tx.vcd")
    tc, _ = chars(run.tx, clk, run.t_end)
    assert tc and not faults, faults[:5]
    assert got == bytes(c.byte for c in tc)


@pytest.mark.parametrize("clk", pj.CLOCKS)
def test_crsf_timing(clk):
    """The limits on the edges, with both lines full."""
    run = fw_run(clk, "long")
    bad = [b for b in judge(*run) if b[0] in ("timing", "run")]
    assert not bad, told(bad)
    tc, bad = chars(run.tx, clk, run.t_end, EDGE)
    due = sum(len(h) + 2 for _, h in run.host)
    assert not bad and len(tc) > due, "only %d characters on TX, the host's frames alone need %d" % (len(tc), due)


@pytest.mark.parametrize("clk", pj.CLOCKS)
def test_crsf_errors(clk):
    bad = judge(*fw_run(clk, "errors"))
    assert not bad, told(bad)


def test_crsf_broken():
    run = fw_run(pj.CLOCKS[0], "short")
    bad = judge(*run)
    assert not bad, told(bad)
    assert_broken(run)


# ------------------------------------------------------------------ the RTL case

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """A write, a damaged ping behind it and an RC frame (type 0x16, 22 bytes)
    while Keyer sends a host frame and its answer to the write."""
    clk = clk_hz
    rng = random.Random("crsf rtl")
    ping = bytearray(frame(bytes([PING, 0x00, 0xEA])))
    ping[-1] ^= 0x01
    items = [item(frame(bytes([WRITE, ME, 0xEA, 1, 2])), 0, True), item(ping),
             item(frame(bytes([0x16] + [rng.randrange(256) for _ in range(22)])))]
    host = [host_frame(rng, 15)]
    words = 512
    try:
        words = 512 if pj.assemble(pj.fw_path(FW), clk, max_words=512)[2] > 256 else 256
    except (OSError, ValueError):
        pass
    # the write ends at 392 us; its reply starts by 2.392 ms and takes at most
    # 8 characters with 7 full gaps, 0.36 ms
    cycles = int(2.9e-3 * clk)

    def check(rig):
        run = Run(clk, cycles, rig.edges(TX), rig.edges(RX), list(rig.out[0]), list(rig.out[1]),
                  b"".join(i.data for i in items), [(0, h) for h in host])
        bad = judge(*run)
        assert not bad, told(bad)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(b"".join(host)), models=[Tester(clk, items)],
                cycles=cycles, pins={"rx": RX, "tx": TX}, max_words=words, drain=True, check=check)


def test_crsf_rtl_case():
    p = pj.fw_path(FW)
    assert os.path.exists(p), "no firmware: %s does not exist" % p
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    rig = pj.Rig(p, case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.set_ext(RX, 1)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


# ------------------------------------------------------------------ self-checks

class Device:
    """The judge's own flight controller, a model on the pins: `edge` (how far
    each edge is off, in units of the limit), `gap` (idle inside a frame),
    `wait` (a reply after its request), `idle` (a host frame after the line is
    free), `rise`, all in seconds; `fault` names one thing it does wrong."""

    def __init__(self, clk, edge=0.0, gap=0.0, wait=20e-6, idle=5e-6, rise=1e-6, fault=None):
        self.clk, self.T = clk, bit(clk)
        self.edge, self.gap, self.wait, self.idle, self.fault = edge, gap, wait, idle, fault
        self.rng = random.Random(7)
        self.ear = Listener(self.T)
        self.ev = collections.deque([(int(rise * clk), 1)])
        self.free = (rise + SETTLE) * clk + 1
        self.inbox, self.out = collections.deque(), []
        self.buf, self.skip, self.last, self.value = [], False, 0, 0
        self.reply = None
        self.level = 0

    def send(self, raw, t):
        if self.fault == "crc" and raw[2] not in REPLIES:
            raw = raw[:-1] + bytes([crc8(raw[:-1])])
        lim = int(EDGE * self.clk)
        for k, b in enumerate(raw):
            t = int(round(t))
            bits = [0] + [(b >> n) & 1 for n in range(8)] + [1]
            if self.fault == "msb":
                bits[1:9] = bits[8:0:-1]
            lv = 1
            for j, v in enumerate(bits):
                if v != lv:
                    off = 0 if j == 0 else int(round(self.edge * lim * self.rng.choice((-1, 1))))
                    self.ev.append((int(round(t + j * self.T)) + off, v))
                    lv = v
            t += CHAR * self.T + (int(self.gap * self.clk) if k + 1 < len(raw) else 0)
        self.free = t

    def hear(self, t0, b, c):
        T, clk = self.T, self.clk
        self.last = t0 + CHAR * T
        if self.skip:
            return
        self.buf.append(b)
        n = len(self.buf)
        if n == 1:
            self.skip = b not in ((0xC8,) if self.fault == "sync" else SYNCS)
        elif n == 2:
            self.skip = not LEN_MIN <= b <= (64 if self.fault == "length" else LEN_MAX)
            if not self.skip:
                self.out.append(b)
        elif n < self.buf[1] + 2:
            self.out.append(b)
            if self.fault == "early" and n == self.buf[1] + 1:
                r, _ = reply_to(bytes(self.buf[2:]), self.value)
                self.reply = self.reply or (r and (r, t0 + CHAR * T))
        if self.skip:
            self.buf = []
        elif n >= 2 and n == self.buf[1] + 2:
            body = bytes(self.buf[2:-1])
            ok = crc8(body) == b
            self.out.append(1 if ok or self.fault == "status" else 0)
            if ok or self.fault == "trusting":
                if self.fault == "any" and body[0] == PING:
                    body = bytes([PING, ME]) + body[2:]
                r, self.value = reply_to(body, self.value)
                if self.fault == "forgets":
                    self.value = 0
                if r and self.fault != "early":
                    if self.fault == "origin":
                        r = frame(bytes([r[2], 0xEA]) + r[4:-1])
                    self.reply = (r, self.last + self.wait * clk)
            self.buf = []

    def quiet(self):
        """100 us of idle: whatever was going on is over."""
        if len(self.buf) >= 2 and self.fault != "cut":
            self.out += [0xA5] * (self.buf[1] - 1 - (len(self.buf) - 2)) + [0]
        self.buf, self.skip = [], False

    def step(self, c, rx):
        ch = self.ear.step(c, rx)
        if ch:
            self.hear(ch[0], ch[1], c)
        elif (self.buf or self.skip) and self.ear.t0 is None and c > self.last + 100e-6 * self.clk:
            self.quiet()
        if self.ev:
            if c >= self.ev[0][0]:
                self.level = self.ev.popleft()[1]
        elif self.reply and self.fault != "mute":
            # not before the last bit of the request is in
            if c + 1 >= max(self.reply[1], self.free):
                self.send(self.reply[0], c + 1)
                self.reply = None
        elif self.inbox and len(self.inbox) >= self.inbox[0] and c + 1 >= self.free + self.idle * self.clk:
            if self.fault == "half" and (self.ear.t0 is not None or self.buf):
                return                          # sends only while nothing comes in
            n = self.inbox[0]
            raw = bytes(self.inbox.popleft() for _ in range(n))
            self.send(frame(raw[1:]), c + 1)


class FakeRig:
    """The part of pj.Rig's interface the tester and play() use, round Device."""

    edges = pj.Rig.edges

    def __init__(self, clk, dev):
        self.clk_hz, self.dev, self.cycle, self.rx = clk, dev, 0, 1
        self.models, self.out, self.trace = [], {0: [], 1: dev.out}, [(0, 1 << RX)]

    def add(self, m):
        self.models.append(m)
        return m

    def send(self, data):
        self.dev.inbox.extend(data)

    def level(self, pin):
        return self.dev.level if pin == TX else self.rx

    def set_ext(self, pin, v):
        assert pin == RX
        self.rx = v

    def run(self, cycles=None, until=None, limit=None):
        end = self.cycle + (limit if until else cycles)
        while self.cycle < end and not (until and until(self)):
            for m in self.models:
                m(self)
            self.dev.step(self.cycle, self.rx)
            self.cycle += 1
            p = self.rx << RX | self.dev.level << TX
            if p != self.trace[-1][1]:
                self.trace.append((self.cycle, p))


def own_run(clk, name, **kw):
    return play(FakeRig(clk, Device(clk, **kw)), name, clk)


SOURCE_EXAMPLES = ("C8 07 32 EE 13 13 01 66 06", "C8 07 32 EE 13 13 02 12 8E")     # KR28.14
CRC_ROW = "00 D5 7F AA FE 2B 81 54 29 FC 56 83 D7 02 A8 7D"                       # KR28.9
CMD_ROW = "00 BA CE 74 26 9C E8 52 4C F6 82 38 6A D0 A4 1E"                       # KR28.13


def test_crsf_selfcheck_vectors():
    """The source's CRC tables (first row of each) and its two whole frames,
    through the encoder, the waveform and the decoder."""
    assert bytes(crc8([i]) for i in range(16)) == bytes.fromhex(CRC_ROW)
    assert bytes(crc8([i], 0xBA) for i in range(16)) == bytes.fromhex(CMD_ROW)
    assert crc8([0xFF]) == 0xF9 and crc8([0xFF], 0xBA) == 0x44      # the tables' last entries
    clk = pj.CLOCKS[0]
    for text in SOURCE_EXAMPLES:
        want = bytes.fromhex(text)
        assert frame(want[2:-1]) == want
        assert crc8(want[2:-2], 0xBA) == want[-2]
        d = Device(clk)
        d.ev.clear()
        d.send(want, 5000)
        edges = [(0, 0), (60, 1)] + list(d.ev)
        chs, bad = chars(edges, clk, 60000, EDGE)
        tf, more = frames(chs, clk)
        assert not bad and not more and [f.raw for f in tf] == [want]
        for k in range(len(want)):                      # one wrong bit anywhere
            s = chs[k].start
            c = pj.invert(edges, int(round(s + 3 * bit(clk))), int(round(s + 4 * bit(clk))))
            x, bad = chars(c, clk, 60000, EDGE)
            x, more = frames(x, clk)
            assert bad or more or [f.raw for f in x] != [want]


def test_crsf_selfcheck_sheet():
    """The example frames printed in TASK.md."""
    for text in ("C8 04 28 00 EA 54", "C8 04 28 C8 EA 18", "C8 06 2C C8 EA 01 00 44", "C8 06 2D C8 EA 01 02 8D",
                 "C8 06 2D EA C8 01 02 6F", "C8 08 2B EA C8 09 00 00 7F 23"):
        raw = bytes.fromhex(text)
        assert frame(raw[2:-1]) == raw, "%s: the CRC is %02X" % (text, crc8(raw[2:-1]))
    assert len(reply_to(bytes([PING, 0, 0xEA]), 0)[0]) == 26
    assert len(reply_to(bytes([READ, ME, 0xEA, 1, 0]), 0)[0]) == 28
    assert len(reply_to(bytes([READ, ME, 0xEA, 0, 0]), 0)[0]) == 17


# A right device at each end of every limit and in the middle. A frame with the
# full gap between all its characters is too long to let a reply through in
# time when it is a 64-byte one, so that device plays the scripts without them.
RIGHT = {
    "plain": dict(),
    "least": dict(edge=0.0, gap=0.0, wait=0.0, idle=0.0, rise=0.0),
    "middle": dict(edge=0.5, gap=GAP / 2, wait=REPLY / 2, idle=NEXT / 2, rise=RISE / 2),
    "most": dict(edge=1.0, gap=GAP, wait=REPLY - 1e-7, idle=NEXT - 1e-7, rise=RISE),
}


@pytest.mark.parametrize("clk", pj.CLOCKS)
@pytest.mark.parametrize("right", sorted(RIGHT))
@pytest.mark.parametrize("name", ["short", "errors"])
def test_crsf_selfcheck_model(name, right, clk):
    run = own_run(clk, name, **RIGHT[right])
    bad = judge(*run)
    assert not bad, told(bad)
    assert_broken(run)


@pytest.mark.parametrize("name,kw", [("slow", {}), ("fast", dict(edge=1.0)), ("long", {}), ("long", dict(edge=1.0))])
def test_crsf_selfcheck_model_rates(name, kw):
    run = own_run(pj.CLOCKS[0], name, **kw)
    bad = judge(*run)
    assert not bad, told(bad)
    assert_broken(run)


FAULTS = {"crc": "short", "msb": "short", "sync": "short", "length": "errors", "early": "short",
          "status": "errors", "trusting": "errors", "any": "short", "forgets": "short", "origin": "short",
          "cut": "errors", "mute": "short", "half": "long"}


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_crsf_selfcheck_wrong(fault):
    """A device with one thing wrong does not pass."""
    bad = judge(*own_run(pj.CLOCKS[0], FAULTS[fault], fault=fault))
    assert bad and all(k != "run" for k, _ in bad), bad[:3]


@pj.need_sigrok()
def test_crsf_selfcheck_sigrok(tmp_path):
    run = own_run(pj.CLOCKS[0], "short", **RIGHT["most"])
    got, faults = sigrok_bytes(run, tmp_path / "m.vcd")
    assert not faults and got == bytes(c.byte for c in chars(run.tx, run.clk, run.t_end)[0])


def test_crsf_selfcheck_scripts():
    """The scripts hold what TASK.md says the tester does."""
    for name in ("short", "long", "slow", "fast", "errors"):
        items, host, _ = script(name)
        assert all(0 <= g / BAUD / 0.99 <= GAP for i in items for g in i.gaps)
        assert all(len(h) == h[0] and LEN_MIN <= h[0] <= LEN_MAX and h[1] not in REPLIES for _, h in host)
        for i in items:
            raw = i.data
            whole = len(raw) > 2 and raw[0] in SYNCS and len(raw) == raw[1] + 2 and crc8(raw[2:-1]) == raw[-1]
            answered = whole and reply_to(raw[2:-1], 0)[0] is not None
            assert answered == i.request, (name, raw.hex())
            assert whole or name == "errors"
            assert raw[0] not in UNSURE
            if whole and raw[2] in (PING, READ, WRITE) and not i.request:
                assert raw[3] in OTHERS
    lens = {i.data[1] for n in ("short", "long") for i in script(n)[0]}
    assert {2, 62} <= lens and {i.data[0] for i in script("short")[0]} >= SYNCS


def test_crsf_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    case = rtl_case()
    rig = pj.Rig(str(null), case["clk_hz"], host_gap=0)
    rig.set_ext(RX, 1)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    with pytest.raises(AssertionError):
        case["check"](rig)
    # and a line that is only held high
    high = tmp_path / "high.s"
    high.write_text("        set 21\n        halt\n")
    bad = judge(*fw_run(pj.CLOCKS[0], "short", str(high)))
    assert {"content", "host"} <= {k for k, _ in bad}
    assert "run" not in {k for k, _ in bad}             # the tester's line is all there


def test_crsf_selfcheck_rtl_case():
    """rtl_case's own script on the judge's device, at the latest reply."""
    case = rtl_case()
    for kw in (dict(), RIGHT["least"], RIGHT["middle"], RIGHT["most"]):
        rig = FakeRig(case["clk_hz"], Device(case["clk_hz"], **kw))
        rig.send(case["inbox"])
        rig.add(rtl_case()["models"][0])
        rig.run(cycles=case["cycles"])
        case["check"](rig)
