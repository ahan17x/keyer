"""Hidden judge, round 2 no. 4: `mavlink`, MAVLink serial framing.

The firmware is one MAVLink 2 component on a 57,600 baud 8N1 serial port. It
receives MAVLink 2 and MAVLink 1 packets on ui3, checks each against its
CRC-16/MCRF4XX with the message's CRC_EXTRA, reports them to the host, and
answers every COMMAND_LONG meant for it with a COMMAND_ACK. At the same time
it frames and sends the messages the host hands it. Both kinds of packet leave
on uo5 under one sequence counter.

No sigrok decoder reads MAVLink, so this file holds its own: `chars` turns the
recorded edges into characters, `Deframer` the characters into packets, both
written from the sources in facts.md (KR4.n). Where sigrok can help (the UART
characters) test_mavlink_sigrok requires the same bytes from its decoder.

The other side is `Peer`, a model on the pins. The self-checks run the same
peer and the same checks against `SoftRig`, a component written in Python
from the task sheet, at the sheet's limits, and against faulty copies of it.
"""

import collections
import os
import random
import re
import struct
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/mavlink.s"
RX, TX = 11, 21                       # ui3, uo5
BAUD = 57600                          # KR4.24
RTL_CLK_HZ = 10_000_000               # the RTL run and the long decode tests; the wire stays at 57,600

# the sheet's own limits (not MAVLink's)
EDGE_TOL = 0.05                       # of a bit, each edge against the 57,600 grid from its start bit
HIGH_BY_MS = 0.1                      # TX high after reset
CHAR_GAP_MS = 1.0                     # idle between two characters of one packet
ACK_MS = 3.0                          # command end (or the end of a packet in the way) to the ACK
HOST_GAP_MS = 3.0                     # between two host packets while requests wait
REPORT_MS = 2.0                       # packet end to its status byte
ACK_BEHIND = 2                        # host packets that may start between a command's end and its ACK
RETRY_MS = 20.0                       # the other side's time-out before it repeats a command

# the numbers in the sheet's .equ lines
SYSID, COMPID, CMD_OK = 1, 100, 2500

V1, V2 = 0xFE, 0xFD
HEARTBEAT, COMMAND_LONG, COMMAND_ACK, ENCAPSULATED_DATA, TUNNEL = 0, 76, 77, 131, 385
EXTRA = {HEARTBEAT: 50, COMMAND_LONG: 152, ENCAPSULATED_DATA: 223, TUNNEL: 147}   # KR4.13: the ids the sheet names
EXTRA_ACK = 143
ACCEPTED, UNSUPPORTED = 0, 3
GOOD, BAD = 0, 1


def bit_cycles(clk_hz):
    return clk_hz / BAUD


def ms(clk_hz, t):
    return int(round(clk_hz * t / 1000.0))


# ---------------------------------------------------------------- packets

def crc16(data, crc=0xFFFF):
    """CRC-16/MCRF4XX: polynomial 0x1021 reflected, start 0xFFFF, no final
    XOR, least significant bit first (KR4.9, KR4.10). Bit by bit."""
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8408 if crc & 1 else 0)
    return crc


def packet(ver, seq, sysid, compid, msgid, payload, extra, incompat=0, compat=0, tail=b""):
    """One packet as the serialization page lays it out (KR4.1 to KR4.8)."""
    if ver == V2:
        body = bytes([len(payload), incompat, compat, seq, sysid, compid]) + struct.pack("<I", msgid)[:3]
    else:
        body = bytes([len(payload), seq, sysid, compid, msgid])
    body += bytes(payload)
    return bytes([ver]) + body + struct.pack("<H", crc16(body + bytes([extra]))) + bytes(tail)


def truncate(payload):
    """MAVLink 2: zero bytes at the end are not sent; the first byte always is (KR4.6)."""
    n = len(payload)
    while n > 1 and payload[n - 1] == 0:
        n -= 1
    return bytes(payload[:n])


def command_long(params, command, target_system, target_component, confirmation):
    """COMMAND_LONG in wire order (KR4.15), 33 bytes; params is 28 raw bytes."""
    return bytes(params) + struct.pack("<HBBB", command, target_system, target_component, confirmation)


def command_ack(ver, command, result, target_system, target_component):
    """COMMAND_ACK in wire order (KR4.16): MAVLink 1 has no extension fields (KR4.17)."""
    if ver == V1:
        return struct.pack("<HB", command, result)
    return truncate(struct.pack("<HBBiBB", command, result, 0, 0, target_system, target_component))


Char = collections.namedtuple("Char", "start end byte ok")            # cycles; end = the stop bit's end
Packet = collections.namedtuple("Packet", "ver incompat compat seq sysid compid msgid payload extra start end raw")


class Deframer:
    """Characters in, packets out. Every byte must belong to a packet. The
    CRC_EXTRA is read back from the wire: `extra` is the one byte value that
    makes the checksum right, or None when no value does."""

    def __init__(self):
        self.buf, self.packets, self.problems = [], [], []

    def push(self, c):
        if not c.ok:
            self.problems.append("character at cycle %d has no stop bit" % c.start)
        if not self.buf and c.byte not in (V1, V2):
            self.problems.append("byte 0x%02X at cycle %d is outside any packet" % (c.byte, c.start))
            return
        self.buf.append(c)
        if len(self.buf) < 3:
            return
        v2 = self.buf[0].byte == V2
        n = self.buf[1].byte
        head = 10 if v2 else 6
        sig = 13 if v2 and self.buf[2].byte & 1 else 0
        if len(self.buf) < head + n + 2 + sig:
            return
        b = bytes(x.byte for x in self.buf)
        end = head + n
        base = crc16(b[1:end])
        got = b[end] | b[end + 1] << 8
        extra = [e for e in range(256) if crc16([e], base) == got]
        if v2:
            inc, com, seq, sysid, compid = b[2:7]
            msgid = b[7] | b[8] << 8 | b[9] << 16
        else:
            inc = com = 0
            seq, sysid, compid, msgid = b[2:6]
        self.packets.append(Packet(b[0], inc, com, seq, sysid, compid, msgid, b[head:end],
                                   extra[0] if extra else None, self.buf[0].start, self.buf[-1].end, b))
        self.buf = []


def chars(edges, clk_hz, t_end):
    """The characters on a line, from its edges alone: 8N1, idle high, least
    significant bit first (KR4.24, KR4.25). Decoding starts when the line is
    first high; a falling edge in the idle state is a start bit; each bit is
    read in its middle."""
    T = bit_cycles(clk_hz)
    out, i, n = [], 0, len(edges)
    k = next((j for j, (_, v) in enumerate(edges) if v), None)
    if k is None:
        return []
    free = edges[k][0]
    for c, v in edges[k:]:
        if v or c < free:
            continue
        if c + 9.5 * T > t_end:
            break
        bits = []
        for b in range(10):                       # the sample times only rise, so i only moves on
            while i + 1 < n and edges[i + 1][0] <= c + (b + 0.5) * T:
                i += 1
            bits.append(edges[i][1])
        out.append(Char(c, int(round(c + 10 * T)), sum(b << j for j, b in enumerate(bits[1:9])),
                        bits[0] == 0 and bits[9] == 1))
        free = c + 9.5 * T
    return out


# ---------------------------------------------------------------- what the sheet asks of the receiver

def heard(data, sysid, compid, cmd_ok):
    """(records, acks) that the sheet requires for the bytes `data` on RX,
    whole packets at a time. An ack is (version, payload)."""
    records, acks, i = [], [], 0
    while i < len(data):
        if data[i] not in (V1, V2):
            i += 1
            continue
        ver, n = data[i], data[i + 1]
        if ver == V2 and data[i + 2]:
            i += 3                      # discarded; what follows holds no start marker
            continue
        head = 10 if ver == V2 else 6
        pkt = data[i:i + head + n + 2]
        assert len(pkt) == head + n + 2, "the judge's own traffic ends inside a packet"
        if ver == V2:
            seq, src, comp = pkt[4:7]
            ids = pkt[7:10]
        else:
            seq, src, comp = pkt[2:5]
            ids = bytes([pkt[5], 0, 0])
        payload = pkt[head:head + n]
        msgid = int.from_bytes(ids, "little")
        good = msgid in EXTRA and crc16(pkt[1:head + n] + bytes([EXTRA[msgid]])) == int.from_bytes(pkt[-2:], "little")
        records.append(bytes([ver, n, seq, src, comp]) + ids + payload + bytes([GOOD if good else BAD]))
        if good and msgid == COMMAND_LONG:
            command, ts, tc, _ = struct.unpack("<HBBB", (payload + bytes(33 - n))[28:33])
            if ts == 0 or (ts == sysid and tc in (0, compid)):
                acks.append((ver, command_ack(ver, command, ACCEPTED if command == cmd_ok else UNSUPPORTED, src, comp)))
        i += len(pkt)
    return records, acks


# ---------------------------------------------------------------- traffic

Item = collections.namedtuple("Item", "data gap records acks")        # gap: character times of idle before it


class Scenario:
    """The traffic of one run: what the other side sends (`items`), what the
    host asks for (`requests`: (ms, msgid, extra, payload)), and what must
    come of it."""

    def __init__(self, seed, sysid=SYSID, compid=COMPID, cmd_ok=CMD_OK):
        self.rng = random.Random(seed)
        self.sysid, self.compid, self.cmd_ok = sysid, compid, cmd_ok
        self.items, self.requests = [], []
        self.seq = self.rng.randrange(256)

    # the other side
    def raw(self, data, gap=None, want=None):
        """want: "good", "bad", "none" (no record) or "ack" (good and answered)."""
        rec, acks = heard(data, self.sysid, self.compid, self.cmd_ok)
        kind = "none" if not rec else "bad" if rec[0][-1] else "ack" if acks else "good"
        assert len(rec) <= 1 and (want is None or kind == want), (kind, want, data.hex())
        self.items.append(Item(bytes(data), self.rng.choice((0, 0, 0, 1, 3, 12)) if gap is None else gap, rec, acks))

    def sender(self):
        return self.rng.choice(((255, 190), (self.rng.randrange(1, 256), self.rng.randrange(1, 256))))

    def pkt(self, ver, msgid, payload, extra=None, src=None, untrimmed=False, **kw):
        src = src or self.sender()
        self.seq = (self.seq + 1) & 0xFF
        if ver == V2 and not untrimmed:
            payload = truncate(payload)
        return packet(ver, self.seq, src[0], src[1], msgid, payload, EXTRA[msgid] if extra is None else extra, **kw)

    def bytes_(self, n, avoid=()):
        return bytes(self.rng.choice([v for v in range(256) if v not in avoid]) for _ in range(n))

    def heartbeat(self, ver=V2):
        return self.pkt(ver, HEARTBEAT, self.bytes_(8) + b"\x03")

    def command(self, ver=V2, target=None, command=None, confirmation=0, params=None, src=None, **kw):
        command = self.cmd_ok if command is None else command
        ts, tc = target if target is not None else (self.sysid, self.compid)
        params = self.bytes_(28) if params is None else params
        src = src or self.sender()
        self.last = dict(params=params, src=src)
        return self.pkt(ver, COMMAND_LONG, command_long(params, command, ts, tc, confirmation), src=src, **kw)

    def again(self, ver=V2):
        """The other side saw no COMMAND_ACK in time: it repeats its last command, confirmation up by one (KR4.19)."""
        self.raw(self.command(ver, confirmation=1, **self.last), gap=QUIET, want="ack")

    def other_id(self, mine):
        return self.rng.choice([v for v in range(1, 256) if v != mine])

    def random_item(self):
        r, ver = self.rng, self.rng.choice((V2, V2, V1))
        what = r.randrange(8)
        if what == 0:
            self.raw(self.heartbeat(ver), want="good")
        elif what in (1, 2):
            self.raw(self.command(ver, command=r.choice((self.cmd_ok, r.randrange(1, 65536)))), want="ack")
        elif what == 3:
            self.raw(self.command(ver, target=r.choice(((self.sysid, 0), (0, 0), (0, self.other_id(self.compid))))),
                     want="ack")
        elif what == 4:
            self.raw(self.command(ver, target=r.choice(((self.other_id(self.sysid), self.compid),
                                                        (self.sysid, self.other_id(self.compid)),
                                                        (self.other_id(self.sysid), 0)))), want="good")
        elif what in (5, 6):
            self.raw(self.pkt(V2, TUNNEL, self.bytes_(r.randrange(1, 40)), compat=r.choice((0, r.randrange(256)))),
                     want="good")
        else:
            self.raw(self.pkt(V2, ENCAPSULATED_DATA, self.bytes_(r.randrange(1, 40))), want="good")

    # the host
    def ask(self, payload, msgid=None, extra=None, at_ms=0.0):
        while msgid is None or msgid == COMMAND_ACK:
            msgid = self.rng.choice((self.rng.randrange(256), self.rng.randrange(1 << 24)))
        payload = bytearray(payload)
        if len(payload) > 1 and payload[-1] == 0:
            payload[-1] = 0xFF          # the host hands payloads over already truncated
        self.requests.append((at_ms, msgid, self.rng.randrange(256) if extra is None else extra, bytes(payload)))

    def host_bytes(self):
        return [(t, bytes([len(p)]) + struct.pack("<I", i)[:3] + bytes([x]) + p) for t, i, x, p in self.requests]

    # what must come of it
    def records(self):
        return [r for it in self.items for r in it.records]

    def acks(self):
        return [a for it in self.items for a in it.acks]

    def cycles_limit(self, clk_hz):
        """Twice each wait the sheet allows, on top of the time on the wire."""
        T = bit_cycles(clk_hz)
        rx = sum(len(it.data) + it.gap + 2 for it in self.items)
        tx = sum(12 + len(p) for _, _, _, p in self.requests) + 22 * len(self.acks())
        idle = 2 * ACK_MS * (len(self.requests) + len(self.acks()) + 2) + max([t for t, *_ in self.requests] or [0])
        return int((rx + tx) * 10 * T * 1.02) + ms(clk_hz, idle)


def scn_mixed(seed, peer=6, host=5, longest=40, **kw):
    s = Scenario(seed, **kw)
    s.raw(s.command(V2), want="ack")
    for _ in range(peer):
        s.random_item()
    s.raw(s.command(V1, command=s.rng.randrange(1, 65536)), want="ack")
    s.ask(s.bytes_(8) + b"\x03", HEARTBEAT, 50)
    for i in range(host):
        s.ask(s.bytes_(s.rng.choice((0, 1, 2, s.rng.randrange(3, longest)))), at_ms=0 if i < 3 else 6.0 * i)
    return s


def scn_long(seed):
    """The longest payload both ways, at the same time, and a command straight after it."""
    s = Scenario(seed)
    s.raw(s.pkt(V2, ENCAPSULATED_DATA, s.bytes_(254) + b"\xfd"), gap=0, want="good")
    s.raw(s.command(V2), gap=0, want="ack")
    s.ask(s.bytes_(254) + b"\xfe")
    s.ask(s.bytes_(3))
    return s


def scn_lengths(seed):
    """Payload lengths at the edges, truncation, start markers as data, both versions."""
    s = Scenario(seed)
    r = s.rng
    s.raw(s.pkt(V1, ENCAPSULATED_DATA, s.bytes_(200) + bytes(55)), gap=0, want="good")     # version 1 sends the zeros
    s.raw(s.pkt(V2, ENCAPSULATED_DATA, s.bytes_(254) + b"\x01"), gap=0, want="good")
    s.raw(s.pkt(V2, HEARTBEAT, bytes(9)), gap=0, want="good")                              # one zero byte is left
    s.raw(s.pkt(V2, HEARTBEAT, b""), gap=0, want="good")
    s.raw(s.pkt(V2, TUNNEL, bytes([V2, V1] * 66 + [V2])), gap=0, want="good")
    s.raw(s.pkt(V2, TUNNEL, s.bytes_(40) + bytes(20), untrimmed=True), gap=0, want="good")  # not trimmed: still valid
    me = (s.sysid, s.compid)
    for target, command, conf, n in ((me, s.cmd_ok, 7, 33), (me, 511, 0, 32), ((s.sysid, 0), s.cmd_ok, 0, 31),
                                     ((0, 0), s.cmd_ok, 0, 30), ((0, 0), 183, 0, 29), ((0, 0), 1, 3, 33)):
        p = s.command(V2, target, command, conf)
        assert p[1] == n
        s.raw(p, gap=r.choice((0, 2)), want="ack")
    s.raw(s.command(V2, me, s.cmd_ok, 0, untrimmed=True), gap=0, want="ack")
    s.raw(s.command(V1, me, s.cmd_ok, 0, params=bytes(28)), gap=0, want="ack")
    for n in (0, 1, 2, 253, 254, 255, 0, 1):
        s.ask(s.bytes_(n))
    s.ask(b"\x00")                                                                          # a payload of zeros keeps one byte
    s.ask(bytes([V2, V1] * 20 + [V2]), msgid=0xFEFDFE, extra=0xFD)
    return s


def scn_rate(seed, more=8):
    """Back to back packets, for a peer whose clock is off."""
    s = Scenario(seed)
    s.raw(s.pkt(V2, TUNNEL, s.bytes_(15 * more)), gap=0, want="good")
    for ver in (V1, V2, V2):
        s.raw(s.heartbeat(ver), gap=0, want="good")
    s.raw(s.pkt(V2, ENCAPSULATED_DATA, bytes([0xFF, 0x00, 0x55, 0xAA] * (2 * more) + [0x80])), gap=0, want="good")
    s.raw(s.command(V2), gap=0, want="ack")
    for _ in range(more - 1):
        s.random_item()
    s.raw(s.command(V1), want="ack")
    for _ in range(more):
        s.ask(s.bytes_(s.rng.randrange(40)))
    return s


def scn_wrap(seed):
    """More than 256 packets on TX, so the sequence number goes round."""
    s = Scenario(seed)
    for i in range(256):
        s.ask(s.bytes_(i % 7 == 0))
    for i in range(12):
        s.raw(s.command(V2 if i % 3 else V1, command=s.rng.randrange(65536)), gap=s.rng.randrange(60), want="ack")
    return s


def scn_timing(seed):
    s = Scenario(seed)
    for n in (20, 0, 1, 30, 12):
        s.ask(s.bytes_(n))
    return s


def scn_answers(seed):
    """Two commands on a line that is otherwise idle."""
    s = Scenario(seed)
    s.raw(s.command(V2), want="ack")
    s.raw(s.command(V1), want="ack")
    return s


def flip(data, i, mask):
    b = bytearray(data)
    b[i] ^= mask
    return bytes(b)


def plain(make, start):
    """A packet from make() whose bytes from `start` on hold no start marker
    (a receiver that lets go of it there finds nothing in the rest)."""
    for _ in range(100000):
        p = make()
        if not any(b in (V1, V2) for b in p[start:]):
            return p
    raise AssertionError("no such packet")


QUIET = RETRY_MS * BAUD / 10000.0        # the time-out in character times
ERRORS = ("damage", "refused", "unknown")


def scn_errors(seed, group):
    s = Scenario(seed)
    r = s.rng

    if group == "damage":
        for ver in (V2, V1):
            head = 10 if ver == V2 else 6
            at = {"param": head + r.randrange(28), "command": head + 28, "seq": 4 if ver == V2 else 2,
                  "compid": 6 if ver == V2 else 4, "crc low": -2, "crc high": -1}
            for where in ("param", "command", "seq", "compid", "crc low", "crc high", "extra"):
                if where == "extra":         # a sender with another definition of the message (KR4.12)
                    p = s.command(ver, extra=EXTRA[COMMAND_LONG] ^ (1 << r.randrange(8)))
                else:
                    p = flip(s.command(ver), at[where], 1 << r.randrange(8))
                s.raw(p, gap=0, want="bad")
                if where in ("param", "crc high"):
                    s.again(ver)
                else:
                    s.raw(s.heartbeat(ver), gap=0, want="good")
        p = plain(lambda: s.command(V2), 10)
        s.raw(flip(p, 1, 0x20), gap=0, want="bad")                       # length 32 read as 0
        s.again()
        p = plain(lambda: s.command(V2), 1)
        s.raw(flip(p, 0, 0x80), gap=0, want="none")                      # the start marker itself is hit
        s.again()
    elif group == "refused":
        for flags in (0x01, 0x02, 0x80, 0x41):
            tail = 13 if flags & 1 else 0                                 # a signature (KR4.8)
            s.raw(plain(lambda: s.command(V2, incompat=flags, tail=s.bytes_(tail, (V1, V2))), 2), gap=0, want="none")
            if flags in (0x01, 0x80):
                s.again()
            else:
                s.raw(s.heartbeat(V2), gap=0, want="good")
        for flags in (0x01, 0x80, 0xFF):
            s.raw(s.command(V2, compat=flags), gap=0, want="ack")        # compatibility flags change nothing (KR4.4)
        s.raw(s.bytes_(5, (V1, V2)), gap=0, want="none")                 # noise between packets
        s.raw(s.command(V1), gap=0, want="ack")
    else:
        for msgid in (COMMAND_LONG | 0x0100, COMMAND_LONG | 0x010000, TUNNEL & 0xFF, TUNNEL | 0x010000, 0x800000, 255):
            pay = command_long(s.bytes_(28), s.cmd_ok, s.sysid, s.compid, 1)
            s.raw(s.pkt(V2, msgid, pay, extra=EXTRA.get(msgid & 0xFF, EXTRA[TUNNEL])), gap=0, want="bad")
            s.raw(s.heartbeat(r.choice((V1, V2))), gap=0, want="good")
        s.raw(s.pkt(V1, TUNNEL & 0xFF, s.bytes_(20), extra=EXTRA[TUNNEL]), gap=0, want="bad")
        s.raw(s.command(V2), gap=0, want="ack")
    for _ in range(3):
        s.ask(s.bytes_(r.randrange(30)))
    return s


def scn_error_short(seed):
    """One damaged command and its repeat, for the full clock."""
    s = Scenario(seed)
    s.raw(flip(s.command(V2), 20, 0x10), gap=0, want="bad")
    s.again()
    s.ask(s.bytes_(10))
    return s


# ---------------------------------------------------------------- the other side of the line

class Peer:
    """Sends a scenario's items on RX at `rate` times 57,600 baud and listens
    on TX. After a command that must be answered it is silent until the
    COMMAND_ACK has ended, plus one character time (it gives up after
    `patience` ms). log: [(first start bit, end of the last stop bit, item)]."""

    def __init__(self, clk_hz, items, rate=1.0, start_ms=1.0, patience=200.0):
        self.T = bit_cycles(clk_hz)
        self.R = self.T / rate
        self.items = items
        self.log = []
        self.patience = ms(clk_hz, patience)
        self.n = 0
        self.events = collections.deque()
        self.free = ms(clk_hz, start_ms)    # when the line may be used again
        self.waiting = None                 # the cycle in which it gives up on an answer
        self.gave_up = False
        self.begun = False
        self.wake = self.poll = 0
        self.dec = Deframer()
        self.state, self.sum, self.t0 = "down", 0, 0
        self.acks = self.wanted = 0

    @property
    def done(self):
        return (self.begun and not self.gave_up and not self.events and not self.waiting
                and self.n >= len(self.items))

    def __call__(self, rig):
        c = rig.cycle
        if c < self.wake:
            return
        if not self.begun:
            rig.set_ext(RX, 1)
            self.begun = True
        while c >= self.poll:
            self.listen(rig, c)
        while self.events and self.events[0][0] <= c:
            rig.set_ext(RX, self.events.popleft()[1])
        if not self.events and not self.gave_up:
            if self.waiting:
                if self.acks >= self.wanted:
                    self.free = self.dec.packets[-1].end + 10 * self.T
                    self.waiting = None
                elif c > self.waiting:
                    self.gave_up = True
            if not self.waiting and self.n < len(self.items):
                it = self.items[self.n]
                self.n += 1
                self.load(it, max(c + 1, self.free + it.gap * 10 * self.R))
        self.wake = min(self.poll, self.events[0][0]) if self.events else self.poll

    def load(self, it, at):
        level = 1
        for k, b in enumerate(it.data):
            for j, v in enumerate([0] + [(b >> i) & 1 for i in range(8)] + [1]):
                if v != level:
                    self.events.append((int(round(at + (10 * k + j) * self.R)), v))
                    level = v
        self.free = at + 10 * len(it.data) * self.R
        self.log.append((int(round(at)), int(round(self.free)), it))
        self.events.append((int(self.free) - 8, 1))      # the last stop bit is over before the next step
        if it.acks:
            self.wanted += len(it.acks)
            self.waiting = int(self.free) + self.patience

    def listen(self, rig, c):
        T, v = self.T, rig.level(TX)
        if self.state == "down":
            self.state = "idle" if v else "down"
            self.poll = c + T / 16
        elif self.state == "idle":
            if v:
                self.poll = c + T / 16
            else:
                self.state, self.sum, self.t0 = 0, 0, c
                self.poll = c + 1.5 * T
        elif self.state < 8:
            self.sum |= v << self.state
            self.state += 1
            self.poll = self.t0 + (1.5 + self.state) * T
        else:
            self.dec.push(Char(self.t0, self.t0 + 10 * T, self.sum, v == 1))
            self.acks = sum(p.msgid == COMMAND_ACK for p in self.dec.packets)
            self.state = "idle" if v else "down"
            self.poll = c + T / 16


class HostSide:
    """Hands the requests to the inbox at their times."""

    def __init__(self, clk_hz, host_bytes):
        self.q = collections.deque((ms(clk_hz, t), b) for t, b in host_bytes)

    def __call__(self, rig):
        while self.q and rig.cycle >= self.q[0][0]:
            rig.send(self.q.popleft()[1])


# ---------------------------------------------------------------- a run and its checks

Run = collections.namedtuple("Run", "clk edges t_end out out_at log sc peer")


def drive(rig, sc, rate=1.0):
    clk = rig.clk_hz
    peer = rig.add(Peer(clk, sc.items, rate))
    if sc.requests:
        rig.add(HostSide(clk, sc.host_bytes()))
    packets, report = len(sc.requests) + len(sc.acks()), sum(map(len, sc.records()))
    limit = sc.cycles_limit(clk)
    chunk = ms(clk, 0.25)
    while rig.cycle < limit:
        rig.run(cycles=chunk)
        if peer.gave_up or (peer.done and len(peer.dec.packets) >= packets
                            and len(rig.out[0]) + len(rig.out[1]) >= report):
            break
    rig.run(cycles=ms(clk, 2 * REPORT_MS))
    tid = report_outbox(rig)
    return Run(clk, rig.edges(TX), rig.cycle, bytes(rig.out[tid]), list(rig.out_at[tid]), peer.log, sc, peer)


def report_outbox(rig):
    """The thread whose outbox carries the reports."""
    assert not (rig.out[0] and rig.out[1]), "bytes came from both outboxes"
    return 1 if rig.out[1] else 0


def run_fw(sc, clk_hz, rate=1.0, symbols=None):
    return drive(pj.Rig(pj.fw_path(FW), clk_hz, symbols, max_words=512), sc, rate)


def check_line(edges, clk_hz, t_end):
    """The character layer of TX against the sheet; returns the characters."""
    T = bit_cycles(clk_hz)
    high = next((c for c, v in edges if v), None)
    assert high is not None, "TX (uo5) never goes high: the firmware sends nothing"
    assert high <= ms(clk_hz, HIGH_BY_MS), "TX goes high %d cycles after reset, later than %g ms" % (high, HIGH_BY_MS)
    cs = chars(edges, clk_hz, t_end)
    assert cs, "TX never sends a character"
    assert cs[0].start - high >= 10 * T * 0.99, "the first start bit comes less than one character time after TX goes high"
    assert edges[-1][1] == 1, "TX does not end idle (high)"
    bad = [c for c in cs if not c.ok]
    assert not bad, "the character at cycle %d has no stop bit" % bad[0].start
    i = 0
    for n, c in enumerate(cs):
        while edges[i][0] < c.start:
            i += 1
        j = i
        while j < len(edges) and edges[j][0] < c.start + 9.5 * T:
            off = (edges[j][0] - c.start) / T
            assert abs(off - round(off)) <= EDGE_TOL, (
                "an edge %.3f bits into the character at cycle %d is not on the %d baud grid" % (off, c.start, BAUD))
            j += 1
        if n + 1 < len(cs):
            assert cs[n + 1].start - c.start >= (10 - EDGE_TOL) * T, (
                "the stop bit of the character at cycle %d is short" % c.start)
    return cs


def deframe(cs, clk_hz):
    """The packets in a list of characters; any byte outside a packet, any
    open packet and any pause inside one is an error."""
    d = Deframer()
    for a, b in zip([None] + cs[:-1], cs):
        if a and d.buf:
            assert b.start - a.end <= ms(clk_hz, CHAR_GAP_MS), (
                "%.2f ms of idle inside the packet at cycle %d" % (1000.0 * (b.start - a.end) / clk_hz, d.buf[0].start))
        d.push(b)
    assert not d.problems, d.problems[:3]
    assert not d.buf, "TX ends inside a packet that began at cycle %d" % d.buf[0].start
    return d.packets


def show(m):
    return "(v%d id %d extra %d payload %s)" % (1 if m[0] == V1 else 2, m[1], m[2], m[3].hex())


def check_packets(pk, sc):
    """Content: headers, one sequence count, the host's messages, the acknowledgements."""
    for p in pk:
        assert p.extra is not None, "no CRC_EXTRA makes the checksum of %s right" % p.raw.hex()
        assert (p.sysid, p.compid) == (sc.sysid, sc.compid), (
            "sender %d/%d in %s, not %d/%d" % (p.sysid, p.compid, p.raw.hex(), sc.sysid, sc.compid))
        assert p.incompat == 0 and p.compat == 0, "flags are set in %s" % p.raw.hex()
    for a, b in zip(pk, pk[1:]):
        assert b.seq == (a.seq + 1) & 0xFF, "sequence number %d follows %d" % (b.seq, a.seq)
    for name, sent, want in (
            ("host message", [(p.ver, p.msgid, p.extra, p.payload) for p in pk if p.msgid != COMMAND_ACK],
             [(V2, i, x, p) for _, i, x, p in sc.requests]),
            ("COMMAND_ACK", [(p.ver, p.msgid, p.extra, p.payload) for p in pk if p.msgid == COMMAND_ACK],
             [(v, COMMAND_ACK, EXTRA_ACK, p) for v, p in sc.acks()])):
        for n, (g, w) in enumerate(zip(sent, want)):
            assert g == w, "%s %d: sent %s, wanted %s" % (name, n, show(g), show(w))
        assert len(sent) == len(want), "%d %ss on TX, %d wanted" % (len(sent), name, len(want))


def check_acks_prompt(pk, run):
    acks = [p for p in pk if p.msgid == COMMAND_ACK]
    ends = [end for _, end, it in run.log for _ in it.acks]
    for p, end in zip(acks, ends):
        assert p.start >= end - bit_cycles(run.clk), "a COMMAND_ACK starts before its command has ended"
        before = [q for q in pk if q.start < p.start]
        clear = max([end] + [q.end for q in before[-1:]])
        assert p.start - clear <= ms(run.clk, ACK_MS), (
            "a COMMAND_ACK starts %.2f ms after its command and the packet before it" % (1000.0 * (p.start - clear) / run.clk))
        assert sum(q.start > end for q in before) <= ACK_BEHIND, (
            "more than %d host packets go out between a command and its COMMAND_ACK" % ACK_BEHIND)


def check_report_bytes(out, sc):
    """The outbox holds the reports `sc` asks for, all of them and nothing
    else. Returns the index of each report's last byte."""
    pos, last = 0, []
    for n, r in enumerate(sc.records()):
        got = out[pos:pos + len(r)]
        assert got == r, "report %d: %s, wanted %s" % (n, got.hex(), r.hex())
        pos += len(r)
        last.append(pos - 1)
    assert out[pos:] == b"", "the outbox holds more than the reports: %s" % out[pos:].hex()
    return last


def check_reports(run):
    ends = [end for _, end, it in run.log if it.records]
    for n, (i, end) in enumerate(zip(check_report_bytes(run.out, run.sc), ends)):
        late = run.out_at[i] - end
        assert late <= ms(run.clk, REPORT_MS), "report %d ends %.2f ms after its packet" % (n, 1000.0 * late / run.clk)


def check(run):
    """Every check a run must pass. Returns the packets on TX."""
    pk = deframe(check_line(run.edges, run.clk, run.t_end), run.clk)
    check_packets(pk, run.sc)
    assert run.peer.done, "the other side is still waiting"
    check_acks_prompt(pk, run)
    check_reports(run)
    return pk


def check_no_loafing(pk, clk_hz):
    for a, b in zip(pk, pk[1:]):
        assert b.start - a.end <= ms(clk_hz, HOST_GAP_MS), (
            "%.2f ms of idle after the packet at cycle %d with a request waiting" % (1000.0 * (b.start - a.end) / clk_hz, a.start))


# ---------------------------------------------------------------- the firmware's tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mavlink_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not re.search(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


def test_mavlink_fits_plain():
    """--check-timing with no -D, at the file's own CLK_HZ (60 MHz), and the names the sheet asks for."""
    _, syms, _ = pj.assemble(pj.fw_path(FW), pj.CLOCKS[0], max_words=512)
    assert [syms.get(n) for n in ("SYSID", "COMPID", "CMD_OK")] == [SYSID, COMPID, CMD_OK]
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW), "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert not re.search(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", p.stdout, re.M), p.stdout


@pytest.mark.parametrize("seed", (1, 2))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mavlink_decodes(clk_hz, seed):
    check(run_fw(scn_mixed(seed + (10 if clk_hz == pj.CLOCKS[1] else 0)), clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mavlink_decodes_long(clk_hz):
    check(run_fw(scn_long(20), clk_hz))


def test_mavlink_decodes_lengths():
    check(run_fw(scn_lengths(30), RTL_CLK_HZ))


@pytest.mark.parametrize("ids", ((217, 33, 0xC3A7), (255, 1, 0x0085)))
def test_mavlink_decodes_ids(ids):
    """The same source with other identities and another known command."""
    sc = scn_mixed(40 + ids[1], 14, 5, sysid=ids[0], compid=ids[1], cmd_ok=ids[2])
    check(run_fw(sc, RTL_CLK_HZ, symbols=dict(zip(("SYSID", "COMPID", "CMD_OK"), ids))))


def test_mavlink_decodes_wrap():
    pk = check(run_fw(scn_wrap(50), RTL_CLK_HZ))
    assert len(pk) > 256


@pytest.mark.parametrize("rate", (0.99, 1.01))
@pytest.mark.parametrize("clk_hz,more", ((pj.CLOCKS[0], 2), (RTL_CLK_HZ, 8)))
def test_mavlink_decodes_rate(clk_hz, more, rate):
    check(run_fw(scn_rate(60, more), clk_hz, rate))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mavlink_timing(clk_hz):
    """The grid, stop bits, idle before the first character and pauses are in
    check() for every run. Here also: requests that wait go out without a
    long pause, and an idle line answers a command in time."""
    pk = check(run_fw(scn_timing(70), clk_hz))
    assert len(pk) == 5
    check_no_loafing(pk, clk_hz)
    check(run_fw(scn_answers(71), clk_hz))


@pytest.mark.parametrize("group", ERRORS)
def test_mavlink_errors(group):
    check(run_fw(scn_errors(80, group), RTL_CLK_HZ))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mavlink_errors_clock(clk_hz):
    check(run_fw(scn_error_short(90), clk_hz))


def sigrok_bytes(path, clk_hz, edges, t_end):
    pj.write_vcd(path, clk_hz, {"tx": edges}, t_end)
    anns = pj.decode(path, ["uart:rx=tx:baudrate=%d" % BAUD])
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text]
    return bytes(int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2), problems


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mavlink_sigrok(clk_hz, tmp_path):
    """The pinned uart decoder reads the same characters off TX."""
    run = run_fw(scn_mixed(5, 1, 2), clk_hz)
    pk = check(run)
    got, problems = sigrok_bytes(tmp_path / "tx.vcd", clk_hz, run.edges, run.t_end)
    assert not problems, problems[:5]
    assert got == b"".join(p.raw for p in pk)


def content(edges, clk_hz, t_end):
    """What a listener takes from TX, with the CRC_EXTRA each checksum fits."""
    d = Deframer()
    for c in chars(edges, clk_hz, t_end):
        d.push(c)
    return [(p.ver, p.seq, p.sysid, p.compid, p.msgid, p.payload, p.extra) for p in d.packets]


def check_broken(run, pk):
    """Copies of the recording with one bit inverted: in the header, the
    payload and the checksum of a packet. None reads as the same content, and
    each fails the checks."""
    T = bit_cycles(run.clk)
    good = content(run.edges, run.clk, run.t_end)
    p = max(pk, key=lambda q: len(q.payload))
    cs = [c for c in chars(run.edges, run.clk, run.t_end) if p.start <= c.start < p.end]
    for which, bit in ((4, 0), (len(cs) // 2, 3), (len(cs) - 1, 7), (len(cs) - 2, 2)):
        at = cs[which].start + (1 + bit) * T
        broken = pj.invert(run.edges, int(round(at)), int(round(at + T)))
        assert content(broken, run.clk, run.t_end) != good
        with pytest.raises(AssertionError):
            check(run._replace(edges=broken))


def test_mavlink_broken():
    run = run_fw(scn_mixed(6, 2, 2), pj.CLOCKS[0])
    check_broken(run, check(run))


# ---------------------------------------------------------------- a component in Python, for the self-checks

class SoftRig:
    """A component written from the task sheet, with Rig's interface, stepped
    a fortieth of a bit at a time. `quirks` are deliberate departures: some
    that the sheet allows (speed, skew, char_gap, ack_wait, behind, host_wait,
    up to its limits), the others faults."""

    def __init__(self, clk_hz, sysid=SYSID, compid=COMPID, cmd_ok=CMD_OK, **quirks):
        self.clk_hz, self.q = clk_hz, quirks
        self.ids = (sysid, compid, cmd_ok)
        self.T = bit_cycles(clk_hz)
        self.R = self.T / quirks.get("speed", 1.0)
        self.dt = max(1, int(self.T / 40))
        self.cycle, self.models = 0, []
        self.ext = 0
        self.out, self.out_at = {0: [], 1: []}, {0: [], 1: []}
        self.inbox = collections.deque()
        high = ms(clk_hz, quirks.get("high", 0.02))
        self.tx = [(0, 0), (high, 1)]
        self.tx_i = 0
        self.tx_free = high + (10 if not quirks.get("hasty") else 2) * self.T
        self.seq = quirks.get("seq", 0)
        self.todo = collections.deque()      # acks: (not before, version, payload)
        self.passed = 0
        self.rs, self.rsum, self.rt0, self.rpoll = "idle", 0, 0, 1
        self.pkt = []

    def add(self, m):
        self.models.append(m)
        return m

    def send(self, data, tid=0):
        self.inbox.extend(data)

    def set_ext(self, pin, v):
        assert pin == RX
        self.ext = v

    def level(self, pin):
        assert pin == TX
        while self.tx_i + 1 < len(self.tx) and self.tx[self.tx_i + 1][0] <= self.cycle:
            self.tx_i += 1
        return self.tx[self.tx_i][1]

    def edges(self, pin):
        return [e for e in self.tx if e[0] <= self.cycle]

    def run(self, cycles):
        end = self.cycle + cycles
        while self.cycle < end:
            for m in self.models:
                m(self)
            self.receive()
            self.transmit()
            self.cycle += self.dt

    # line in
    def receive(self):
        c, T = self.cycle, self.T
        if c < self.rpoll:
            return
        if self.rs == "idle":
            if self.ext:
                return
            self.rs, self.rsum, self.rt0, self.rpoll = 0, 0, c, c + 1.5 * T
        elif self.rs < 8:
            self.rsum |= self.ext << self.rs
            self.rs += 1
            self.rpoll = self.rt0 + (1.5 + self.rs) * T
        else:
            self.rs, self.rpoll = "idle", c
            self.byte(self.rsum)

    def push(self, *bs):
        for b in bs:
            self.out[1].append(b)
            self.out_at[1].append(self.cycle)

    def byte(self, b):
        q, p = self.q, self.pkt
        if not p and (b not in (V1, V2) or (b == V1 and q.get("no_v1"))):
            return
        p.append(b)
        v2, n = p[0] == V2, len(p)
        head = 10 if v2 else 6
        if v2 and b and ((n == 3 and not q.get("ignore_flags")) or (n == 4 and q.get("refuse_compat"))):
            self.pkt = []
            return
        if n == head:
            seq, src, comp = p[4:7] if v2 else p[2:5]
            self.push(p[0], p[1], seq, src, comp, *(p[7:10] if v2 else (p[5], 0, 0)))
        if head < n <= head + p[1]:
            self.push(b)
        if n < 2 or n < head + p[1] + 2:
            return
        self.pkt = []
        msgid = ((p[7] | p[8] << 8 | p[9] << 16) if v2 else p[5]) & q.get("id_mask", 0xFFFFFF)
        good = msgid in EXTRA
        if good and not q.get("no_check"):
            c = crc16(bytes(p[0 if q.get("crc_with_magic") else 1:-2])
                      + (b"" if q.get("no_extra_rx") else bytes([EXTRA[msgid]])))
            mask = 0xFF if q.get("crc_half") else 0xFFFF
            good = c & mask == (p[-2] | p[-1] << 8) & mask
        self.push(GOOD if good or q.get("status_good") else BAD)
        if msgid != COMMAND_LONG or not (good or q.get("ack_bad")):
            return
        pay = p[head:-2] + [0xFF if q.get("no_zero_fill") else 0] * 33
        me, comp, cmd = self.ids
        ts, tc = pay[30], pay[31]
        if q.get("no_broadcast"):
            mine = (ts, tc) == (me, comp)
        else:
            mine = ts == 0 or (ts == me and tc in (0, comp))
        if not mine and not q.get("any_target"):
            return
        command = pay[28] | pay[29] << 8
        src, scomp = p[5:7] if v2 else p[3:5]
        if q.get("ack_own_id"):
            src, scomp = me, comp
        ver = p[0] if not q.get("ack_v2") else V2
        res = ACCEPTED if command == cmd or q.get("accept_all") else UNSUPPORTED
        ack = command_ack(ver, command, res, src, scomp)
        if q.get("ack_short"):
            ack = ack[:3]
        self.todo.append((self.cycle + 0.5 * self.T + ms(self.clk_hz, q.get("ack_wait", 0.1)), ver, ack))
        self.passed = 0

    # line out
    def transmit(self):
        if self.cycle < self.tx_free:
            return
        if self.todo and (self.passed >= self.q.get("behind", 0) or not self.inbox):
            if self.cycle >= self.todo[0][0]:
                _, ver, pay = self.todo.popleft()
                self.launch(ver, COMMAND_ACK, pay, EXTRA_ACK)
                if self.q.get("ack_twice"):
                    self.todo.append((self.cycle, ver, pay))
                    self.q["ack_twice"] = 0
        elif self.inbox:
            n, a, b, c, extra = (self.inbox.popleft() for _ in range(5))
            pay = bytes(self.inbox.popleft() for _ in range(n))
            self.passed += 1
            self.launch(V2, a | b << 8 | c << 16, pay, extra)

    def launch(self, ver, msgid, pay, extra):
        q = self.q
        data = bytearray(packet(ver, self.seq, self.ids[0], self.ids[1], msgid, pay, extra))
        if q.get("crc_swap"):
            data[-2], data[-1] = data[-1], data[-2]
        if q.get("no_extra_tx"):
            data[-2:] = struct.pack("<H", crc16(data[1:-2]))
        if q.get("magic_tx"):
            data[-2:] = struct.pack("<H", crc16(bytes(data[:-2]) + bytes([extra])))
        if not (q.get("seq_split") and msgid == COMMAND_ACK):
            self.seq = (self.seq + 1) % q.get("seq_mod", 256)
        t, level = self.cycle + 1.0, 1
        for k, b in enumerate(data):
            if q.get("msb_first"):
                b = int("{:08b}".format(b)[::-1], 2)
            for j, v in enumerate([0] + [(b >> i) & 1 for i in range(8)] + [1]):
                if v != level:
                    skew = q.get("skew", 0) * self.T * (1 if j % 2 else -1) if j else 0
                    self.tx.append((int(round(t + j * self.R + skew)), v))
                    level = v
            t += (10 - q.get("short_stop", 0)) * self.R
            if k == 1:
                t += ms(self.clk_hz, q.get("char_gap", 0))
        self.tx_free = t + ms(self.clk_hz, q.get("host_wait", 0))


def soft(sc, clk_hz=RTL_CLK_HZ, rate=1.0, **quirks):
    return drive(SoftRig(clk_hz, sc.sysid, sc.compid, sc.cmd_ok, **quirks), sc, rate)


# ---------------------------------------------------------------- self-checks, no firmware

# Frames printed by others. The first four are test constants of the MAVLink
# project's rust-mavlink (KR4.20 to KR4.22); the rest come from a serial
# capture of a Pixhawk 4 Mini in the same repository (KR4.23).
FRAME_HEARTBEAT_V2 = bytes.fromhex("fd 09 00 00 ef 01 02 00 00 00 05 00 00 00 02 03 59 03 03 2e 73")
FRAME_HEARTBEAT_V1 = bytes.fromhex("fe 09 ef 01 02 00 05 00 00 00 02 03 59 03 03 1f 50")
FRAME_COMMAND_V2 = bytes.fromhex("fd 1e 00 00 00 00 32 4c 00 00 00 00 e6 42 00 40 9c 45" + " 00" * 20 + " ff 01 bc c3")
FRAME_SIGNED = bytes.fromhex("fd 09 01 00 ef 01 02 00 00 00 05 00 00 00 02 03 59 03 03 c9 8b"
                             " 00 ff ff ff ff ff ff 27 18 b1 68 cc f5")
CAPTURED = (("fd090000a8010100000000000403020c3d0003ca98", 50), ("fd090000df010100000000000403020c3d00030256", 50),
            ("fd0d00008901016f00000000000000000000203a319f168e86", 34), ("fd090000a20101040000e769d105000000005fdaa4", 237))


def line_of(data, clk_hz, lead=20):
    """The edges of a byte string on an idle line, exact bit times."""
    T = bit_cycles(clk_hz)
    e, t = [(0, 1)], lead * T
    for b in data:
        for j, v in enumerate([0] + [(b >> i) & 1 for i in range(8)] + [1]):
            if e[-1][1] != v:
                e.append((int(round(t + j * T)), v))
        t += 10 * T
    return e, int(t + 20 * T)


def test_mavlink_selfcheck_vectors():
    assert crc16(b"123456789") == 0x6F91                                          # KR4.10
    hb = struct.pack("<IBBBBB", 5, 2, 3, 0x59, 3, 3)
    assert packet(V2, 239, 1, 2, HEARTBEAT, hb, 50) == FRAME_HEARTBEAT_V2
    assert packet(V1, 239, 1, 2, HEARTBEAT, hb, 50) == FRAME_HEARTBEAT_V1
    assert packet(V2, 239, 1, 2, HEARTBEAT, hb, 50, incompat=1, tail=FRAME_SIGNED[-13:]) == FRAME_SIGNED
    cmd = command_long(struct.pack("<7f", 115, 5000, 0, 0, 0, 0, 0), 511, 0, 0, 0)
    assert packet(V2, 0, 0, 50, COMMAND_LONG, truncate(cmd), 152) == FRAME_COMMAND_V2
    frames = [(FRAME_HEARTBEAT_V2, 50), (FRAME_HEARTBEAT_V1, 50), (FRAME_COMMAND_V2, 152), (FRAME_SIGNED, 50)]
    frames += [(bytes.fromhex(h), x) for h, x in CAPTURED]
    for clk in pj.CLOCKS + (RTL_CLK_HZ,):
        e, t_end = line_of(b"".join(f for f, _ in frames), clk)
        pk = deframe(check_line(e, clk, t_end), clk)
        assert [(p.raw, p.extra) for p in pk] == frames
    rec, acks = heard(FRAME_COMMAND_V2, 1, 100, 2500)
    assert rec[0][-1] == GOOD and acks == [(V2, bytes([0xFF, 0x01, 3, 0, 0, 0, 0, 0, 0, 50]))]
    assert heard(FRAME_SIGNED[:21], 1, 100, 2500) == ([], [])
    # the sheet's own examples
    assert heard(FRAME_HEARTBEAT_V2, 1, 100, 2500)[0] == [bytes.fromhex("fd09ef010200000005000000020359030300")]
    assert heard(FRAME_HEARTBEAT_V1, 1, 100, 2500)[0] == [bytes.fromhex("fe09ef010200000005000000020359030300")]
    assert packet(V2, 0, 1, 100, COMMAND_ACK, acks[0][1], 143).hex() == "fd0a00000001644d0000ff010300000000000032c9e3"
    assert packet(V1, 1, 1, 100, COMMAND_ACK, command_ack(V1, 511, 3, 255, 190), 143).hex() == "fe030101644dff0103a765"


@pj.need_sigrok()
def test_mavlink_selfcheck_sigrok(tmp_path):
    clk = pj.CLOCKS[0]
    data = FRAME_HEARTBEAT_V2 + FRAME_COMMAND_V2 + bytes(range(256))
    e, t_end = line_of(data, clk)
    got, problems = sigrok_bytes(tmp_path / "m.vcd", clk, e, t_end)
    assert got == data and not problems
    assert bytes(c.byte for c in chars(e, clk, t_end)) == data


ALL = [("mixed%d" % n, lambda n=n: scn_mixed(n)) for n in (1, 2, 11, 12)]
ALL += [("sigrok", lambda: scn_mixed(5, 1, 2)), ("long", lambda: scn_long(20)), ("lengths", lambda: scn_lengths(30)),
        ("timing", lambda: scn_timing(70)), ("rate2", lambda: scn_rate(60, 2)), ("rate8", lambda: scn_rate(60)), ("wrap", lambda: scn_wrap(50)),
        ("short", lambda: scn_error_short(90)),
        ("answers", lambda: scn_answers(71)),
        ("ids73", lambda: scn_mixed(73, 14, 5, sysid=217, compid=33, cmd_ok=0xC3A7)),
        ("ids41", lambda: scn_mixed(41, 14, 5, sysid=255, compid=1, cmd_ok=0x0085))]
ALL += [(g, lambda g=g: scn_errors(80, g)) for g in ERRORS]


@pytest.mark.parametrize("name,make", ALL, ids=[n for n, _ in ALL])
def test_mavlink_selfcheck_model(name, make):
    check(soft(make()))
    if name.startswith("rate"):
        check(soft(make(), rate=0.99))
        check(soft(make(), rate=1.01))


@pytest.mark.parametrize("quirks", (
    dict(speed=1.004), dict(speed=0.996), dict(skew=0.043), dict(char_gap=0.95, speed=1.002), dict(ack_wait=2.8),
    dict(behind=2), dict(host_wait=2.8), dict(seq=200), dict(high=0.099)), ids=lambda q: "-".join(q))
def test_mavlink_selfcheck_limits(quirks):
    """The sheet's limits, almost reached: all of this must pass."""
    for sc in (scn_mixed(3, 5, 8), scn_timing(70)):
        run = soft(sc, **quirks)
        pk = check(run)
        if not sc.items:
            check_no_loafing(pk, run.clk)
    for rate in (0.99, 1.01):
        check(soft(scn_rate(61), rate=rate, **quirks))


def _mixed():
    return scn_mixed(1, 24, 6)


def _err(group):
    return lambda: scn_errors(80, group)


FAULTS = (
    (dict(speed=1.02), _mixed), (dict(speed=0.98), _mixed), (dict(skew=0.08), _mixed), (dict(char_gap=1.3), _mixed),
    (dict(short_stop=0.2), _mixed), (dict(high=0.15), _mixed), (dict(hasty=1), _mixed), (dict(msb_first=1), _mixed),
    (dict(ack_wait=3.3), _mixed), (dict(behind=3), lambda: scn_wrap(51)), (dict(crc_swap=1), _mixed),
    (dict(no_extra_tx=1), _mixed), (dict(magic_tx=1), _mixed), (dict(crc_with_magic=1), _mixed),
    (dict(no_extra_rx=1), _mixed), (dict(no_v1=1), _mixed), (dict(seq_split=1), _mixed),
    (dict(seq_mod=255), lambda: scn_wrap(50)), (dict(any_target=1), _mixed), (dict(accept_all=1), _mixed),
    (dict(ack_own_id=1), _mixed), (dict(ack_v2=1), _mixed), (dict(ack_short=1), _mixed), (dict(ack_twice=1), _mixed),
    (dict(no_broadcast=1), lambda: scn_lengths(30)), (dict(no_zero_fill=1), lambda: scn_lengths(30)),
    (dict(ignore_flags=1), _err("refused")), (dict(refuse_compat=1), _err("refused")),
    (dict(no_check=1), _err("damage")), (dict(crc_half=1), _err("damage")), (dict(ack_bad=1), _err("damage")),
    (dict(status_good=1), _err("damage")), (dict(id_mask=0xFFFF), _err("unknown")), (dict(id_mask=0xFF), _err("unknown")),
)


@pytest.mark.parametrize("quirks,make", FAULTS, ids=["-".join(q) + str(i) for i, (q, _) in enumerate(FAULTS)])
def test_mavlink_selfcheck_faults(quirks, make):
    """A component with one fault does not pass (without one the same traffic does)."""
    with pytest.raises(AssertionError) as e:
        check(soft(make(), **quirks))
    print(quirks, "->", str(e.value).splitlines()[0][:150])


def test_mavlink_selfcheck_broken():
    check(soft(_mixed()))
    run = soft(scn_mixed(6, 2, 2))
    check_broken(run, check(run))
    slow = soft(scn_timing(70), host_wait=3.3)
    with pytest.raises(AssertionError, match="request waiting"):
        check_no_loafing(check(slow), slow.clk)
    # a report byte changed, one missing, one too many, one late
    n = len(run.out)
    for out, at in ((flip(run.out, 9, 1), run.out_at), (run.out[:-1], run.out_at[:-1]),
                    (run.out + b"\0", run.out_at + [run.t_end]),
                    (run.out, run.out_at[:n - 1] + [run.log[-1][1] + ms(run.clk, REPORT_MS) + 1])):
        with pytest.raises(AssertionError):
            check_reports(run._replace(out=out, out_at=at))


def test_mavlink_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    sc = scn_mixed(1, 0, 0)
    with pytest.raises(AssertionError, match="never goes high"):
        check(drive(pj.Rig(str(null), RTL_CLK_HZ, max_words=512), sc))
    case = rtl_case(RTL_CLK_HZ)
    with pytest.raises(AssertionError, match="never goes high"):
        case["check"](run_case(case, str(null)))


# ---------------------------------------------------------------- the RTL case

def rtl_scenario():
    """One command (31 payload bytes: the zeros of the target component and
    the confirmation are cut off) while an 11-byte host message goes out."""
    s = Scenario(100)
    s.raw(s.command(V2, target=(SYSID, 0), src=(255, 190)), gap=0, want="ack")
    s.ask(bytes(range(0x30, 0x3B)), msgid=0x01FEFD, extra=0xA5)
    return s


def _max_words():
    """512 if the firmware as it stands needs more than 256 words."""
    try:
        pj.assemble(pj.fw_path(FW), RTL_CLK_HZ)
        return 256
    except (ValueError, OSError):
        return 512


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """For the RTL and the bench. It is under 200,000 cycles at RTL_CLK_HZ,
    which this module names for the RTL run. "drain": the bench's host empties
    both outboxes over SPI during the run, into rig.out. The report must be
    whole: it ends at most REPORT_MS after the command, which leaves the host
    over 5 ms (52,000 cycles at 10 MHz) to read it. Every call builds a new
    scenario and a new Peer, since a Peer keeps state."""
    sc = rtl_scenario()
    inbox = sc.host_bytes()[0][1]
    assert len(inbox) <= 16
    on_wire = int((len(sc.items[0].data) + 22) * 10 * bit_cycles(clk_hz))
    cycles = ms(clk_hz, 1.0) + on_wire + ms(clk_hz, ACK_MS + 0.5)

    def check_(rig):
        check_packets(deframe(check_line(rig.edges(TX), rig.clk_hz, cycles), rig.clk_hz), sc)
        check_report_bytes(bytes(rig.out[report_outbox(rig)]), sc)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(inbox), models=[Peer(clk_hz, sc.items)], cycles=cycles,
                pins={"rx": RX, "tx": TX}, max_words=_max_words(), drain=True, check=check_)


def run_case(case, path=None):
    rig = pj.Rig(path or pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    return rig


def test_mavlink_rtl_case():
    case = rtl_case(RTL_CLK_HZ)
    case["check"](run_case(case))


@pytest.mark.parametrize("ack_wait", (0.1, 2.8))
def test_mavlink_selfcheck_rtl_case(ack_wait):
    """The RTL case's traffic and check on the Python component."""
    case = rtl_case(RTL_CLK_HZ)
    assert case["cycles"] < 200_000
    rig = SoftRig(RTL_CLK_HZ, ack_wait=ack_wait)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    assert len(content(rig.edges(TX), RTL_CLK_HZ, rig.cycle)) == 2
    # the report wrong, short, missing, too long, or spread over both outboxes
    good = list(rig.out[1])
    for out in ({0: [], 1: list(flip(good, 9, 1))}, {0: [], 1: good[:-1] + [BAD]}, {0: [], 1: good[:-1]},
                {0: [], 1: []}, {0: [], 1: good + [0]}, {0: good[:9], 1: good[9:]}):
        rig.out = out
        with pytest.raises(AssertionError, match="report 0|more than the reports|both outboxes"):
            case["check"](rig)
    rig.out = {0: good, 1: []}
    case["check"](rig)
    # every call has its own peer, unused so far
    a, b = rtl_case(RTL_CLK_HZ)["models"][0], rtl_case(RTL_CLK_HZ)["models"][0]
    assert case["drain"] and a is not b and a is not case["models"][0] and not (a.begun or a.n or a.log)
