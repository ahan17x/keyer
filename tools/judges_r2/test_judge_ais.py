"""Hidden judge for R2-32, `ais`: one AIS base station on one VHF data link
channel, bit level and data link layer (Recommendation ITU-R M.1371-5,
Annex 2; FCS as in ITU-T X.25, 2.2.7.4).

The firmware is the station. The judge plays the channel: the other
stations' bursts on RXD (the NRZI signal of the demodulator), the start of
the station's own reserved slots on SLOT, and the host on thread 0's
FIFOs. It reads TXD (NRZI, to the GMSK modulator) and PTT (RF power on).

No sigrok decoder exists for AIS, so the judge holds its own (decode_burst),
written from the source and fed with the recorded edges only.
"""

import functools
import math
import os
import random
import re
import sys

import pytest

for _p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),):
    if os.path.exists(os.path.join(_p, "proto_judge.py")):
        sys.path.insert(0, _p)
import proto_judge as pj  # noqa: E402

FW = "round2/ais.s"
TXD, PTT = 21, 22                 # uo5, uo6
RXD, SLOT = 11, 12                # ui3, ui4
RTL_CLK_HZ = 2_400_000            # 250 cycles a bit: the wire timing stays real
MMSI = 2320001                    # the sheet's default for the station's own MMSI

BAUD = 9600                       # KR32.1
PPM = 50e-6                       # KR32.1
SLOT_BITS = 256                   # KR32.9
RAMP = 8                          # KR32.10: slot start to the training sequence
SYNC_S = 52e-6                    # KR32.12: base station
OFF_MIN_S, OFF_MAX_S = 104e-6, 1104e-6   # KR32.11: T3 to T4, from the last edge
GUARD_BITS = 4.8                  # 0.5 ms
STEADY_BITS = 10                  # RXD steady before an own slot after noise or a cut burst: 1.04 ms
RECORD_S = 2e-3                   # end flag to the end of the outbox record
FLAG = [0, 1, 1, 1, 1, 1, 1, 0]
DLE, GOOD, BAD = 0x10, 0x03, 0x04
RX_JIT_S = 5e-6


def tol(clk):
    """How far an edge may lie from the bit grid, in cycles."""
    return max(0.5e-6 * clk, 3.0)


# ------------------------------------------------------------------ frames

def crc16(data):
    """X.25 2.2.7.4: x^16 + x^12 + x^5 + 1, preset to ones, first bit first."""
    reg = 0xFFFF
    for b in lsb_bits(data):
        reg = (reg >> 1) ^ (0x8408 if (reg ^ b) & 1 else 0)
    return reg


def lsb_bits(data):
    return [(b >> i) & 1 for b in data for i in range(8)]


def fcs(data):
    """The two FCS octets in the order sent: ones complement of the
    remainder, the highest term first."""
    v = crc16(data) ^ 0xFFFF
    return bytes([v & 0xFF, v >> 8])


def stuff(bits):
    out, ones = [], 0
    for b in bits:
        out.append(b)
        ones = ones + 1 if b else 0
        if ones == 5:
            out.append(0)
            ones = 0
    return out


def content(data):
    return stuff(lsb_bits(bytes(data) + fcs(data)))


def burst_bits(data, first=0):
    return [(first + i) & 1 for i in range(24)] + FLAG + content(data) + FLAG


def slots_for(data):
    return math.ceil((RAMP + len(burst_bits(data))) / SLOT_BITS)


def destuff(bits):
    """Bits up to and with the closing flag's six ones -> (data bits, index
    of the bit after the flag), or (None, reason)."""
    out, ones = [], 0
    for i, b in enumerate(bits):
        if b:
            ones += 1
            if ones == 7:
                return None, "seven ones in a row at bit %d (abort)" % i
            out.append(1)
        else:
            if ones == 6:
                return out[:-7], i + 1       # drop the flag's 0111111
            if ones != 5:
                out.append(0)
            ones = 0
    return None, "no end flag"


def octets(bits):
    return bytes(sum(b << k for k, b in enumerate(bits[i:i + 8])) for i in range(0, len(bits), 8))


# ------------------------------------------------------- AIS messages used

def addressed(mid, src, seq, dst, rest, repeat=0, retx=0):
    """Tables 54 and 61: ID 6, repeat 2, source 30, sequence 2, destination
    30, retransmit 1, spare 1, then the data."""
    v = (mid << 66) | (repeat << 64) | (src << 34) | (seq << 32) | (dst << 2) | (retx << 1)
    return v.to_bytes(9, "big") + bytes(rest)


def ack_of(msg, own):
    """Table 56 with one destination: ID 7 (13), repeat 0, own MMSI, spare
    0, the source of the message and its sequence number; None if the
    message asks this station for nothing."""
    if len(msg) < 9 or (msg[0] >> 2) not in (6, 12):
        return None
    v = int.from_bytes(msg[:9], "big")
    if (v >> 2) & 0x3FFFFFFF != own:
        return None
    src, seq = (v >> 34) & 0x3FFFFFFF, (v >> 32) & 3
    a = (((msg[0] >> 2) + 1) << 66) | (own << 34) | (src << 2) | seq
    return a.to_bytes(9, "big")


# --------------------------------------------------- the judge's receivers

def levels_at(edges):
    """A lookup of the level at rising times (a cursor over an edge list)."""
    i = [0]

    def f(t):
        while i[0] + 1 < len(edges) and edges[i[0] + 1][0] <= t:
            i[0] += 1
        return edges[i[0]][1]
    return f


def hear(edges, clk, t_end, fcs_checked=True):
    """What a plain receiver takes from an NRZI line, noise and all: sample
    in the middle of each bit, counted from the last edge. Returns [(octets
    with FCS, cycle of the last sample)] of the frames with a good FCS."""
    T = clk / BAUD
    samples = []
    for (c0, v), (c1, _) in zip(edges, edges[1:] + [(t_end, 0)]):
        k = 0.5
        while c0 + k * T < c1:
            samples.append((c0 + k * T, v))
            k += 1
    good, prev, ones, cur, on = [], samples[0][1], 0, [], False
    for t, v in samples[1:]:
        bit, prev = int(v == prev), v
        if bit:
            ones += 1
            cur.append(1)
            if ones >= 7:
                on = False
            continue
        if ones == 6:
            d = cur[:-7]
            if on and len(d) >= 32 and len(d) % 8 == 0 and (crc16(octets(d)) == 0xF0B8 or not fcs_checked):
                good.append((octets(d), t))
            on, cur = True, []
        elif ones != 5:
            cur.append(0)
        if ones > 6:
            cur = []
        ones = 0
    return good


def grid(ks, es, clk):
    """The bit grid that fits the edges best with a rate inside 9600 bit/s
    +- 50 ppm: (origin, period, largest distance of an edge from it)."""
    def spread(T):
        d = [e - k * T for k, e in zip(ks, es)]
        return max(d) - min(d), (max(d) + min(d)) / 2
    lo, hi = clk / BAUD / (1 + PPM), clk / BAUD / (1 - PPM)
    for _ in range(100):                     # spread is convex in T
        a, b = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if spread(a)[0] <= spread(b)[0]:
            hi = b
        else:
            lo = a
    T = (lo + hi) / 2
    s, org = spread(T)
    return org, T, s / 2


class Bad(AssertionError):
    pass


def need(ok, text, *args):
    if not ok:
        raise Bad(text % args if args else text)


def decode_burst(edges, clk):
    """One burst from the edges [(cycle, level)] of TXD while PTT is high.
    Returns (data, grid origin = start of the start flag, T, last edge)."""
    T0 = clk / BAUD
    need(len(edges) > 2, "PTT high but TXD has only %d edges", len(edges))
    es = [c for c, _ in edges]
    ks, bits = [0], []
    for a, b in zip(es, es[1:]):
        n = int(round((b - a) / T0))
        need(n >= 1 and abs(b - a - n * T0) <= 0.25 * T0,
             "TXD pulse of %.2f bit at cycle %d", (b - a) / T0, a)
        bits += [0] + [1] * (n - 1)          # a zero is a change of level
        ks.append(ks[-1] + n)
    bits.append(0)
    i = next((j for j in range(len(bits) - 7) if bits[j:j + 8] == FLAG), None)
    need(i is not None, "no start flag (first bits %s)", bits[:48])
    # A training sequence that begins with 1 shows its first edge at bit 2.
    need(i in (23, 24) and all(b == j & 1 for j, b in enumerate(bits[:i])),
         "training sequence is not 24 alternating bits: %s before the flag", bits[:i])
    data, end = destuff(bits[i + 8:])
    need(data is not None, "frame: %s", end)
    need(i + 8 + end == len(bits), "%d bits after the end flag", len(bits) - i - 8 - end)
    need(len(data) % 8 == 0, "%d bits between the flags, not whole octets", len(data))
    frame = octets(data)
    need(len(frame) > 2, "empty frame")
    need(crc16(frame) == 0xF0B8, "wrong FCS on %s", frame.hex())
    need(frame[-2:] == fcs(frame[:-2]), "FCS octets")
    org, T, off = grid(ks, es, clk)
    need(off <= tol(clk), "edges up to %.2f us off any 9600 bit/s +- 50 ppm bit grid (limit %.2f)",
         off * 1e6 / clk, tol(clk) * 1e6 / clk)
    return frame[:-2], org + i * T, T, es[-1]


def bursts(txd, ptt, clk, t_end):
    """All bursts of a recording: [(PTT rise, PTT fall, data, flag start)]."""
    out = []
    used = 0
    for c, n, v in pj.pulses(ptt, t_end):
        if not v:
            continue
        need(c + n < t_end, "PTT still high at the end of the run")
        inside = [e for e in txd[1:] if c <= e[0] <= c + n]
        used += len(inside)
        data, flag, _, last = decode_burst(inside, clk)
        need(OFF_MIN_S * clk <= c + n - last <= OFF_MAX_S * clk,
             "PTT falls %.1f us after the last edge of TXD (limits %d to %d)",
             (c + n - last) * 1e6 / clk, OFF_MIN_S * 1e6, OFF_MAX_S * 1e6)
        out.append((c, c + n, data, flag))
    need(used == len(txd) - 1, "TXD changed %d times while PTT was low", len(txd) - 1 - used)
    return out


def records(stream):
    """The outbox stream -> [(good, octets, index of its last byte)]."""
    out, cur, i = [], bytearray(), 0
    while i < len(stream):
        b = stream[i]
        if b != DLE:
            cur.append(b)
        else:
            if i + 1 == len(stream):
                break
            i += 1
            c = stream[i]
            if c == DLE:
                cur.append(DLE)
            else:
                need(c in (GOOD, BAD), "outbox: 10 %02x at byte %d", c, i)
                out.append((c == GOOD, bytes(cur), i))
                cur = bytearray()
        i += 1
    return out


# ------------------------------------------------------------- the channel

class Air:
    """A run laid out on the TDMA grid, in bits from reset: bursts of other
    stations, own slots, host messages; and what must come of it."""

    def __init__(self, clk, own=MMSI, origin=2, seed=0):
        self.clk, self.own = clk, own
        self.T = clk / BAUD
        self.rng = random.Random(seed)
        self.t = origin                   # start of the next free slot
        self.toggles = []                 # RXD, in bits
        self.events = []                  # (cycle, function name, argument)
        self.marks = []                   # what each own slot must carry
        self.good = []                    # (octets with FCS, cycle of the flag's end)
        self.quiet = 9.6                  # RXD must not move before this
        self.ack, self.host_q = None, []

    def cyc(self, bits):
        return int(round(bits * self.T))

    # other stations
    def rx(self, data, corrupt=None, delay=None, ppm=None, first=None):
        rng = self.rng
        data = bytes(data)
        first = rng.randrange(2) if first is None else first
        ppm = rng.choice((-50, 0, 50)) if ppm is None else ppm
        body = content(data)
        kind, n = corrupt or (None, 0)
        if kind in ("data", "fcs"):       # one bit wrong, before stuffing
            b = lsb_bits(data + fcs(data))
            b[n if kind == "data" else len(data) * 8 + n] ^= 1
            body = stuff(b)
        elif kind == "cell":              # one bit cell at the wrong level
            body[n] ^= 1
            body[n + 1] ^= 1
        elif kind == "drop":
            del body[n]
        bits = [(first + i) & 1 for i in range(24)] + FLAG + body + FLAG
        if kind == "cut":                 # the transmitter goes away
            bits = bits[:32 + n]
        nsl = math.ceil((RAMP + len(bits)) / SLOT_BITS)
        room = nsl * SLOT_BITS - RAMP - len(bits) - GUARD_BITS - 0.2
        if room < 0:
            nsl, room = nsl + 1, room + SLOT_BITS
        d = min(rng.uniform(0, 14) if delay is None else delay, room)
        t0 = self.t + RAMP + d
        assert t0 >= self.quiet, "judge: RXD too early"
        jit = RX_JIT_S * BAUD
        for i, b in enumerate(bits):
            if not b:
                self.toggles.append(t0 + i * (1 + ppm * 1e-6) + rng.uniform(-jit, jit))
        end = t0 + len(bits) * (1 + ppm * 1e-6)
        if corrupt is None:
            self.good.append((data + fcs(data), self.cyc(end)))
            a = ack_of(data, self.own)
            if a:
                assert self.ack is None, "judge: two messages to acknowledge"
                self.ack = a
        self.t += nsl * SLOT_BITS
        self.quiet = end if kind != "cut" else end + STEADY_BITS
        return self

    def noise(self, slots=1):
        """No carrier: the demodulator puts out noise."""
        t, end = max(self.t, self.quiet + 1), self.t + slots * SLOT_BITS
        while True:
            t += self.rng.uniform(0.3, 1) if self.rng.random() < .6 else self.rng.uniform(1, 9)
            if t > end - STEADY_BITS:
                break
            self.toggles.append(t)
        self.t, self.quiet = end, end - STEADY_BITS
        return self

    def idle(self, slots=1):
        self.t += slots * SLOT_BITS
        return self

    # this station
    def host(self, msg, at=None):
        """Handed over 20 bits (2 ms) before the next slot starts, or at
        `at` bits from there."""
        t = self.t + (-20 if at is None else at)
        self.host_q.append(bytes(msg))
        self.events.append((max(0, self.cyc(t)), "host", bytes([len(msg)]) + bytes(msg)))
        return self

    def mark(self, slots=1):
        t = self.t
        assert t * 1e3 / BAUD >= 2.0 and t - self.quiet >= GUARD_BITS - 0.01, "judge: slot too early"
        if self.ack:
            want, self.ack = self.ack, None
        elif self.host_q:
            want = self.host_q.pop(0)
        else:
            want = None
        self.marks.append(want)
        if want is not None:
            slots = max(slots, slots_for(want))
            self.quiet = t + RAMP + len(burst_bits(want)) + 0.5 + 9.6
        self.events.append((self.cyc(t), "slot", 1))
        self.events.append((self.cyc(t + 9.6), "slot", 0))
        self.t += slots * SLOT_BITS
        return self

    # running
    @property
    def cycles(self):
        return self.cyc(max(self.t, self.quiet + 2) + 24)

    def rxd(self):
        """RXD as an edge list; toggles of one jittered pair keep their order."""
        cs, out = sorted(self.cyc(t) for t in self.toggles), [(0, 0)]
        for c in cs:
            out.append((max(c, out[-1][0] + 1), 1 - out[-1][1]))
        return out

    def slot(self):
        return [(0, 0)] + [(c, v) for c, k, v in sorted(self.events, key=lambda e: e[0]) if k == "slot"]

    def model(self, host=True):
        ev = [(c, 0, RXD, v) for c, v in self.rxd()[1:]]
        ev += [(c, 0, SLOT, v) for c, v in self.slot()[1:]]
        if host:
            ev += [(c, 1, 0, v) for c, k, v in self.events if k == "host"]
        ev.sort(key=lambda e: e[0])
        ev.append((1 << 60, 0, 0, 0))
        pos = [0]

        def f(rig):
            now = rig.m.cycle if isinstance(rig, pj.Rig) else rig.cycle
            while ev[pos[0]][0] <= now:
                _, k, pin, v = ev[pos[0]]
                if k:
                    rig.send(v)
                else:
                    rig.set_ext(pin, v)
                pos[0] += 1
        return f

    def check(self, rig, timed=True):
        check(self, rig.edges(TXD), rig.edges(PTT), rig.edges(SLOT), rig.out[0],
              rig.out_at[0] if timed else None, rig.cycle)


def check(air, txd, ptt, slot, out, out_at, t_end):
    """Everything the sheet asks of a run."""
    clk = air.clk
    marks = [c for c, v in slot if v and c > 0]
    assert len(marks) == len(air.marks), "judge: %d slot marks recorded" % len(marks)
    sent = bursts(txd, ptt, clk, t_end)
    left = list(sent)
    for i, (m, want) in enumerate(zip(marks, air.marks)):
        nxt = marks[i + 1] if i + 1 < len(marks) else t_end
        here = [b for b in left if m <= b[0] < nxt]
        left = [b for b in left if b not in here]
        if want is None:
            need(not here, "slot %d: %d burst(s) with nothing to send (first %s)", i, len(here),
                 here[0][2].hex() if here else "")
            continue
        need(len(here) == 1, "slot %d: %d bursts, expected one of %d octets", i, len(here), len(want))
        on, _, data, flag = here[0]
        need(data == want, "slot %d: sent %s, expected %s", i, data.hex(), want.hex())
        need(on - m <= SYNC_S * clk, "slot %d: PTT rises %.1f us after the slot start (limit 52)",
             i, (on - m) * 1e6 / clk)
        off = (flag - m) / clk - 32 / BAUD
        need(abs(off) <= SYNC_S, "slot %d: start flag %.1f us from slot start + 3.333 ms (limit 52)",
             i, off * 1e6)
    need(not left, "%d burst(s) outside the station's own slots", len(left))
    recs = [r for r in records(out) if r[0]]
    got, want = [r[1] for r in recs], [g[0] for g in air.good]
    need(got == want, "good records %s, expected %s", [g.hex() for g in got], [w.hex() for w in want])
    if out_at is not None:
        for (_, _, i), (_, end) in zip(recs, air.good):
            need(out_at[i] <= end + RECORD_S * clk, "record complete %.2f ms after the end flag (limit 2)",
                 (out_at[i] - end) * 1e3 / clk)


def sane(air):
    """The judge's own channel carries what it says: a plain receiver finds
    the good messages and nothing else (noise and damaged bursts included)."""
    heard = [d for d, _ in hear(air.rxd(), air.clk, air.cycles)]
    assert heard == [g[0] for g in air.good], "judge: the channel is not what it should be"
    return air


# --------------------------------------------------------------- scenarios

def rand(rng, n):
    return bytes(rng.randrange(256) for _ in range(n))


def mmsi(rng):
    return rng.randrange(1, 1 << 30)


def sc_addressed(clk, own=MMSI):
    """Messages 6 and 12 to this station, to its near neighbours and to
    nobody; every sequence number, repeat indicator and retransmit flag."""
    a = Air(clk, own, seed=11)
    r = a.rng
    for i, n in enumerate((2, 30, 8, 117)):
        a.rx(addressed((6, 12)[i & 1], mmsi(r), i, own, rand(r, n), repeat=3 - i, retx=(i >> 1) & 1)).mark()
    for bit in (0, 7, 8, 21, 22, 29):                 # one bit of the address differs
        a.rx(addressed(6, mmsi(r), r.randrange(4), own ^ (1 << bit), rand(r, 3)))
    a.mark()
    a.rx(addressed(8, mmsi(r), 0, own, rand(r, 5)))   # a broadcast is never acknowledged
    a.rx(addressed(7, mmsi(r), 1, own, b""))          # nor is an acknowledgement
    a.rx(addressed(14, own, 2, own, rand(r, 4))).mark()
    return a.rx(addressed(12, 0x3FFFFFFF, 3, own, rand(r, 6))).mark().mark()


def sc_receive(clk, own=MMSI):
    """Every kind of length and content, with noise between the bursts."""
    a = Air(clk, own, seed=22).noise(1)
    r = a.rng
    for d in (rand(r, 7), b"\xff" * 21, b"\x00" * 21, b"\x10" * 12 + b"\x10\x03\x10\x04", b"\x7e" * 20,
              rand(r, 53), b"\x20" + b"\x10\x03" * 5):
        a.rx(d)
        if r.random() < .7:
            a.noise(1)
    a.rx(rand(r, 126)).rx(b"\x20" + b"\xff" * 125).noise(1)
    a.rx(addressed(6, mmsi(r), 2, own, b"\x10\x10" + rand(r, 6))).mark()
    return a


def sc_transmit(clk, own=MMSI):
    """Host messages of every kind; slots with nothing to send."""
    a = Air(clk, own, origin=24, seed=33)
    r = a.rng
    a.mark()
    for d in (rand(r, 7), b"\xff" * 21, b"\x00" * 21, b"\x7e" * 9, rand(r, 53), b"\x1f" * 16):
        a.host(d).mark()
    a.host(rand(r, 126)).host(rand(r, 10), at=-20).mark().mark()   # two waiting at once
    a.host(b"\xff" * 126).mark().idle()                            # the most stuffing there is
    a.mark().host(rand(r, 12), at=30 - 256).mark().mark()          # handed over early in an unused slot
    return a


def sc_mixed(clk, own=MMSI):
    """Acknowledgements before host messages; bursts right before and right
    after this station's own."""
    a = Air(clk, own, seed=44).noise(1)
    r = a.rng
    for i in range(4):
        n = (8, 60, 2, 5)[i]
        a.host(rand(r, 9 + 7 * i), at=20)
        a.rx(addressed((12, 6)[i & 1], mmsi(r), 3 - i, own, rand(r, n)), delay=14, ppm=50)
        a.mark()                                      # the acknowledgement
        a.rx(rand(r, 12), delay=0)                    # the slot directly after
        a.mark()                                      # the host message
        if i & 1:
            a.noise(1)
    return a.mark()


def sc_errors(clk, own=MMSI):
    """Damaged messages to this station: no record, no acknowledgement. A
    good one after each is taken and acknowledged."""
    a = Air(clk, own, seed=55)
    r = a.rng
    for i, c in enumerate((("data", 100), ("data", 3), ("fcs", 0), ("fcs", 15), ("cell", 90), ("drop", 60),
                           ("cut", 100), ("cut", 60))):
        a.rx(addressed((6, 12)[i & 1], mmsi(r), i & 3, own, rand(r, 6 + i)), corrupt=c)
        if i % 3 == 2:
            a.noise(1)
        a.mark()
        a.rx(addressed((12, 6)[i & 1], mmsi(r), (i + 1) & 3, own, rand(r, 4))).mark()
    # a good message waiting for its slot is not lost when a damaged one follows
    a.rx(addressed(6, mmsi(r), 1, own, rand(r, 4)))
    a.rx(addressed(6, mmsi(r), 2, own, rand(r, 4)), corrupt=("data", 80))
    a.mark().mark()
    # a damaged message leaves a waiting host message alone
    a.host(rand(r, 11), at=20)
    a.rx(addressed(12, mmsi(r), 2, own, rand(r, 9)), corrupt=("fcs", 7)).mark().mark()
    return a


def sc_answer(clk, own=MMSI):
    """The short run at full clock: one message in, its acknowledgement."""
    a = Air(clk, own, origin=2, seed=66)
    return a.rx(addressed(6, 211378120, 2, own, rand(a.rng, 8)), ppm=50, delay=3).mark()


def sc_long(clk, own=MMSI):
    """The run for the bit rate: a message of the greatest length."""
    a = Air(clk, own, origin=24, seed=77)
    return a.host(rand(a.rng, 126)).mark()


def sc_two_slots(clk, own=MMSI):
    a = Air(clk, own, origin=24, seed=88)
    return a.host(rand(a.rng, 36)).mark()


GROUPS = dict(addressed=sc_addressed, receive=sc_receive, transmit=sc_transmit, mixed=sc_mixed)


@functools.lru_cache(maxsize=None)
def run_fw(name, clk, own=MMSI):
    air = sane(globals()["sc_" + name](clk, own))
    rig = start(pj.fw_path(FW), air)
    rig.run(cycles=air.cycles)
    return air, rig


def start(path, air):
    if not os.path.exists(path):
        pytest.fail("no firmware: %s does not exist" % path)
    rig = pj.Rig(path, air.clk, {} if air.own == MMSI else {"MMSI": air.own}, max_words=512)
    rig.add(air.model())
    return rig


# ------------------------------------------------------------ the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ais_fits(clk_hz):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    pj.assemble(path, clk_hz, max_words=512)
    ok, text = pj.check_timing(path, clk_hz)
    assert ok, text
    assert not re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", text), text
    pj.assemble(path, RTL_CLK_HZ, max_words=512)


def test_ais_fits_default_clock():
    import subprocess
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    text = p.stdout + p.stderr
    assert p.returncode == 0 and not re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", text), text


@pytest.mark.parametrize("name", sorted(GROUPS))
def test_ais_decodes(name):
    """The long runs, at RTL_CLK_HZ: the wire timing is the real one."""
    air, rig = run_fw(name, RTL_CLK_HZ)
    air.check(rig)


def test_ais_decodes_other_mmsi():
    air, rig = run_fw("addressed", RTL_CLK_HZ, 987654321)
    air.check(rig)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ais_decodes_full_clock(clk_hz):
    air, rig = run_fw("answer", clk_hz)
    air.check(rig)


@pytest.mark.parametrize("name,clk_hz", [("two_slots", 60_000_000), ("long", 50_000_000),
                                         ("long", RTL_CLK_HZ)])
def test_ais_timing(name, clk_hz):
    """Slot start to PTT and start flag, the bit grid and its rate over the
    whole burst, end flag to PTT off. 50 MHz is where a whole number of
    cycles a bit (5208) is 64 ppm off."""
    air, rig = run_fw(name, clk_hz)
    air.check(rig)


def test_ais_errors():
    air, rig = run_fw("errors", RTL_CLK_HZ)
    air.check(rig)


def broken_copies(air, txd, ptt, slot, t_end):
    """[(name, txd, ptt)]: copies of the recording of a run whose first
    burst answers its first slot, each wrong for any device the sheet
    allows. Placed from the recording's own events and the limits."""
    clk = air.clk
    T = clk / BAUD
    J = tol(clk)
    m = next(c for c, v in slot if v and c > 0)
    on, off, _, flag = bursts(txd, ptt, clk, t_end)[0]
    ins = [c for c, _ in txd[1:] if on <= c <= off]
    last = ins[-1]
    after = {c: [d for d in ins if d >= c] for c in ins}
    fend = flag + 8 * T
    data = [c for c in ins if fend + 9 * T < c < last - 40 * T]
    fcs_e = [c for c in ins if last - 23 * T < c < last - 9 * T]
    out = []

    def moved(f, edges):
        return [edges[0]] + [(int(round(f(c))), v) for c, v in edges[1:]]

    def cell(name, c):
        out.append((name, pj.invert(txd, c, c + int(round(T))), ptt))
    cell("a data bit cell", data[len(data) // 2])
    cell("the first data bits", next(c for c in ins if c > fend - 0.5 * T))
    cell("an FCS bit cell", fcs_e[len(fcs_e) // 2])
    cell("a training bit cell", ins[5])
    # the start flag: a change of level in the middle of its six ones
    mid = int(round(flag + 4 * T))
    out.append(("the start flag", pj.invert(txd, mid, mid + int(round(T))), ptt))
    # one more bit after the end flag
    out.append(("a bit after the end flag", pj.invert(txd, last + int(round(T)), t_end), ptt))
    # the end flag's last edge missing
    out.append(("no end flag", pj.invert(txd, last, t_end), ptt))
    # the whole burst late, early
    for name, want in (("late", SYNC_S * clk + 3 * J), ("early", -SYNC_S * clk - 3 * J)):
        d = m + 32 * T + want - flag
        out.append(("the burst %s in its slot" % name, moved(lambda c: c + d if c <= off else c, txd),
                    moved(lambda c: c + d if on < c <= off else c, ptt)))
    # one edge off the grid, in the middle of the burst
    ks = [round((c - flag) / T) for c in ins]
    org, Tg, _ = grid(ks, ins, clk)
    i = len(ins) // 2
    for s in (1, -1):
        w = org + ks[i] * Tg + s * 3.2 * J
        out.append(("one edge off the grid (%+d)" % s,
                    moved(lambda c: w if c == ins[i] else c, txd), ptt))
    # the rate past 50 ppm by what the edge tolerance could hide
    span = ks[-1] - ks[0]
    for s in (1, -1):
        Tw = T * (1 + s * PPM) + s * 2.6 * J / span
        out.append(("bit rate off (%+d)" % s,
                    moved(lambda c: ins[0] + (c - ins[0]) * Tw / Tg + 0 if c in after else c, txd),
                    moved(lambda c: c + (last - ins[0]) * (Tw / Tg - 1) if c == off else c, ptt)))
    # PTT
    us = clk * 1e-6
    for name, at_on, at_off in (("PTT on late", m + SYNC_S * clk + 3 * us, off),
                                ("PTT off early", on, last + OFF_MIN_S * clk - 3 * us),
                                ("PTT off late", on, last + OFF_MAX_S * clk + 3 * us)):
        out.append((name, txd, moved(lambda c: at_on if c == on else at_off if c == off else c, ptt)))
    out.append(("no burst", pj.invert(txd, 0, 0)[:1], [ptt[0]]))
    return out


def refuse_all(air, txd, ptt, slot, out, out_at, t_end):
    check(air, txd, ptt, slot, out, out_at, t_end)       # the original is right
    for name, x, p in broken_copies(air, txd, ptt, slot, t_end):
        with pytest.raises(Bad):
            check(air, x, p, slot, out, out_at, t_end)
            pytest.fail("the broken copy passes: %s" % name)


@pytest.mark.parametrize("name", ["answer", "long"])
def test_ais_broken(name):
    air, rig = run_fw(name, RTL_CLK_HZ)
    refuse_all(air, rig.edges(TXD), rig.edges(PTT), rig.edges(SLOT), rig.out[0], rig.out_at[0], rig.cycle)


# ------------------------------------------------- self-checks, no firmware

def bitstr(s):
    return [int(c) for c in s if c in "01"]


def test_ais_selfcheck_vectors():
    """ITU-T X.25 Appendix I: four frames as transmitted, first bit first,
    inserted zeros included; V.42 / X.25 receiver remainder; Table 17's
    order of the bits; Table 56 by hand."""
    for data, wire in ((b"\x03\x3f", "0111 1110 1100 0000 1111 10100 1101 1010 0011 0111 0111 1110"),
                       (b"\x01\x73", "0111 1110 1000 0000 1100 1110 1100 0001 1110 1010 0111 1110"),
                       (b"\x01\x3f", "0111 1110 1000 0000 1111 10100 1101 0111 11011 1011 0111 1110"),
                       (b"\x03\x73", "0111 1110 1100 0000 1100 1110 1100 1100 0010 0110 0111 1110")):
        w = bitstr(wire)
        assert FLAG + content(data) + FLAG == w, wire
        d, end = destuff(w[8:])
        assert end == len(w) - 8 and octets(d) == data + fcs(data)
        # x15 .. x0 of the remainder, 0001 1101 0000 1111, first bit = x15
        assert [(crc16(octets(d)) >> k) & 1 for k in range(16)] == bitstr("0001 1101 0000 1111")
    # Table 17: P1..P5 = T(6) D(1) I(1) M(27) N(2) and three unused zeros;
    # byte 1 is sent I D T..T with the last bit of T first.
    v = (0b100000 << 34) | (1 << 33) | (0 << 32) | (1 << 5 << 0)
    b = v.to_bytes(5, "big")
    assert lsb_bits(b[:1]) == [0, 1, 0, 0, 0, 0, 0, 1]      # I, D, T (last to first)
    # an acknowledgement from Table 56, field by field
    msg = addressed(6, 211378120, 2, 2320001, b"\x00\x40")
    a = ack_of(msg, 2320001)
    f = "".join(format(x, "08b") for x in a)
    assert len(f) == 72
    assert [int(f[i:j], 2) for i, j in ((0, 6), (6, 8), (8, 38), (38, 40), (40, 70), (70, 72))] == \
        [7, 0, 2320001, 0, 211378120, 2]


class Station:
    """A right station made of Python, or a wrong one (`fault`): it hears
    RXD's edges only, and draws TXD and PTT at the places the sheet allows."""

    def __init__(self, air, off=0.0, ppm=0.0, jitter="none", on=10e-6, tail=500e-6, first=0, late=1e-3,
                 fault=None):
        self.air, self.fault = air, fault
        clk = air.clk
        T = clk / BAUD / (1 + ppm * 1e-6)
        J = tol(clk) - 0.51
        rng = random.Random(5)
        out, at = [], []
        heard = hear(air.rxd(), clk, air.cycles, fault != "acks damaged")
        todo = [(t, "rx", d) for d, t in heard]
        todo += [(c, "host", v[1:]) for c, k, v in air.events if k == "host"]
        todo += [(c, "slot", None) for c, v in air.slot()[1:] if v]
        acks, host = [], []
        txd, ptt = [(0, 0)], [(0, 0)]
        for c, kind, d in sorted(todo, key=lambda x: x[0]):
            if kind == "rx":
                if crc16(d) != 0xF0B8:          # "acks damaged": reports it rightly, answers it
                    a = self.answer(d[:-2])
                    acks += [a] if a else []
                    continue
                rec = d if fault != "records without the FCS" else d[:-2]
                esc = b"".join(b"\x10\x10" if b == DLE and fault != "no escape" else bytes([b]) for b in rec)
                out += list(esc + bytes([DLE, GOOD]))
                at += [int(c + T / 2 + late * clk)] * (len(esc) + 2)
                a = self.answer(d[:-2])
                if a:
                    acks.append(a)
            elif kind == "host":
                host.append(d)
            else:
                q = (host or acks) if fault == "host first" else (acks or host)
                if not q:
                    continue
                self.burst(c, q.pop(0), txd, ptt, T, J, rng, off, jitter, on, tail, first)
        self.txd, self.ptt, self.out, self.at = txd, ptt, out, at

    def answer(self, d):
        f, own = self.fault, self.air.own
        if f == "never acks":
            return None
        if f == "acks everything addressed":
            return ack_of(d, (int.from_bytes(d[5:9], "big") >> 2) if len(d) >= 9 else 0)
        if f == "compares 24 bits of the address" and len(d) >= 9:
            return ack_of(d[:8] + bytes([(d[8] & 3) | ((own << 2) & 0xFC)]) + d[9:], own)
        a = ack_of(d, own)
        if a and f == "always Message 7":
            a = bytes([7 << 2]) + a[1:]
        if a and f == "copies the repeat indicator":
            a = bytes([a[0] | (d[0] & 3)]) + a[1:]
        if a and f == "loses the sequence number":
            a = a[:8] + bytes([a[8] & 0xFC])
        return a

    def burst(self, c, data, txd, ptt, T, J, rng, off, jitter, on, tail, first):
        f = self.fault
        clk = self.air.clk
        bits = burst_bits(data, first)
        body = lsb_bits(data + fcs(data))
        if f == "no stuffing":
            bits = bits[:32] + body + FLAG
        elif f == "FCS not inverted":
            v = crc16(data)
            bits = bits[:32] + stuff(lsb_bits(data + bytes([v & 255, v >> 8]))) + FLAG
        elif f == "FCS octets swapped":
            bits = bits[:32] + stuff(lsb_bits(data + fcs(data)[::-1])) + FLAG
        elif f == "most significant bit first":
            rev = bytes(int(format(b, "08b")[::-1], 2) for b in data + fcs(data))
            bits = bits[:32] + stuff(lsb_bits(rev)) + FLAG
        elif f == "stuffs after six":
            o, n = [], 0
            for b in body:
                o.append(b)
                n = n + 1 if b else 0
                if n == 6:
                    o.append(0)
                    n = 0
            bits = bits[:32] + o + FLAG
        elif f == "change of level on a one":
            bits = [1 - b for b in bits]
        elif f == "32 training bits":
            bits = [first, 1 - first] * 4 + bits
        t0 = c + (32 / BAUD + off) * clk - (len(bits) - len(bits[24:])) * T
        lv = txd[-1][1]
        ptt.append((int(math.ceil(c + on * clk)), 1))
        n = 0
        for i, b in enumerate(bits):
            if not b:
                j = {"none": 0, "plus": J, "alternate": J if n & 1 else -J, "random": rng.uniform(-J, J)}[jitter]
                lv ^= 1
                n += 1
                txd.append((int(round(t0 + i * T + j)), lv))
        ptt.append((int(math.ceil(txd[-1][0] + tail * clk)), 0))

    def args(self):
        return self.txd, self.ptt, self.air.slot(), self.out, self.at, self.air.cycles


EDGE = 51.0e-6                    # inside the 52 us by the model's own rounding
DEVICES = [dict(),
           dict(off=EDGE, ppm=49.9, jitter="alternate", on=EDGE, tail=OFF_MAX_S - 1e-6, first=1, late=1.8e-3),
           dict(off=-EDGE, ppm=-49.9, jitter="random", on=0.0, tail=OFF_MIN_S + 1e-6, first=0, late=0.0),
           dict(off=EDGE, ppm=-49.9, jitter="random", on=0.0, tail=OFF_MIN_S + 1e-6, first=1),
           dict(off=-EDGE, ppm=49.9, jitter="alternate", on=EDGE, tail=OFF_MAX_S - 1e-6, first=0),
           dict(off=20e-6, ppm=20, jitter="plus", on=30e-6, tail=300e-6, first=1)]


@pytest.mark.parametrize("clk_hz", (RTL_CLK_HZ,) + pj.CLOCKS)
def test_ais_selfcheck_model(clk_hz):
    """Right stations at both ends and in the middle of every limit pass
    every run; every broken copy of each is refused."""
    for name in sorted(GROUPS) + ["errors", "answer", "long", "two_slots"]:
        air = sane(globals()["sc_" + name](clk_hz))
        for dev in DEVICES:
            s = Station(air, **dev)
            check(air, *s.args())
            if name in ("answer", "long", "two_slots"):
                refuse_all(air, *s.args())
    air = sane(sc_addressed(clk_hz, 987654321))
    check(air, *Station(air).args())


@pytest.mark.parametrize("fault,name", [
    ("never acks", "answer"), ("acks everything addressed", "addressed"),
    ("compares 24 bits of the address", "addressed"), ("always Message 7", "addressed"),
    ("copies the repeat indicator", "addressed"), ("loses the sequence number", "addressed"),
    ("acks damaged", "errors"), ("host first", "mixed"), ("no stuffing", "transmit"),
    ("stuffs after six", "transmit"), ("FCS not inverted", "answer"), ("FCS octets swapped", "answer"),
    ("most significant bit first", "answer"), ("change of level on a one", "answer"),
    ("32 training bits", "answer"), ("no escape", "receive"), ("records without the FCS", "answer")])
def test_ais_selfcheck_wrong_station(fault, name):
    air = sane(globals()["sc_" + name](RTL_CLK_HZ))
    with pytest.raises(Bad):
        check(air, *Station(air, fault=fault).args())


@pytest.mark.parametrize("dev,text", [
    (dict(off=53.5e-6), "start flag"), (dict(off=-53.5e-6), "start flag"), (dict(on=54e-6), "PTT rises"),
    (dict(tail=102e-6), "PTT falls"), (dict(tail=1107e-6), "PTT falls"), (dict(late=2.2e-3), "record"),
    (dict(ppm=64.0), "bit grid"), (dict(ppm=-64.0), "bit grid")])
def test_ais_selfcheck_limits(dev, text):
    """Just past each limit is refused for that reason. 64 ppm is what a
    fixed 5208 cycles a bit gives at 50 MHz."""
    air = sc_long(50_000_000) if "late" not in dev else sc_answer(50_000_000)
    with pytest.raises(Bad, match=text):
        check(air, *Station(air, **dev).args())


def test_ais_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for name in ("answer", "two_slots"):
        air = sane(globals()["sc_" + name](RTL_CLK_HZ))
        rig = start(str(null), air)
        rig.run(cycles=air.cycles)
        # the machine's pads showed the channel as laid out (a cycle later)
        for pin, want in ((RXD, air.rxd()), (SLOT, air.slot())):
            got = rig.edges(pin)
            assert [v for _, v in got] == [v for _, v in want]
            assert all(abs(a[0] - b[0]) <= 1 for a, b in zip(got, want))
        assert rig.pending() or air.good
        with pytest.raises(Bad, match="expected one of"):
            air.check(rig)


# ------------------------------------------------------------- the RTL run

def _max_words():
    try:
        words, _, _ = pj.assemble(pj.fw_path(FW), RTL_CLK_HZ, max_words=512)
    except OSError:
        return 512
    return 512 if max((i for i, w in enumerate(words) if w), default=0) > 255 else 256


def rtl_air(clk_hz):
    """A host message waits in the inbox, a Message 6 arrives; the first own
    slot carries its acknowledgement, the second the host message."""
    a = Air(clk_hz, origin=-8)
    a.host(bytes.fromhex("20008d8c04f87e"), at=8)
    a.rx(addressed(6, 211378120, 2, MMSI, b"\x10\xff"), ppm=50, delay=10)
    return sane(a.mark().mark())


def rtl_case(clk_hz=pj.CLOCKS[0]):
    air = rtl_air(clk_hz)
    inbox = [b for _, k, v in air.events if k == "host" for b in v]
    end = air.quiet + 2         # PTT off at the latest; the host had the record a slot before

    def chk(rig):
        check(air, rig.edges(TXD), rig.edges(PTT), rig.edges(SLOT), rig.out[0], None, rig.cycle)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox, models=[air.model(host=False)],
                cycles=air.cyc(end), pins={"txd": TXD, "ptt": PTT, "rxd": RXD, "slot": SLOT},
                max_words=_max_words(), drain=True, check=chk)


def test_ais_selfcheck_rtl_case():
    """The RTL run's own numbers, and a right station through its check."""
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] <= 160_000, case["cycles"]
    air = rtl_air(RTL_CLK_HZ)
    s = Station(air)
    check(air, s.txd, s.ptt, air.slot(), s.out, None, case["cycles"])


def test_ais_rtl_case():
    case = rtl_case(RTL_CLK_HZ)
    path = pj.fw_path(case["fw"])
    if not os.path.exists(path):
        pytest.fail("no firmware: %s does not exist" % path)
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
