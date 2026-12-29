"""Hidden judge of R2-31, psi5: Keyer as a PSI5 sensor in synchronous mode
(PSI5 Technical Specification V2.1 Base Standard; ids KR31.<n> are rows of
facts.md).

The judge plays the ECU: it puts the sync pulses on ui3 (present = 1, absent
= 0, the "tooth gap" method), sends commands of frame formats 1 to 3, and
reads the sensor's Manchester current frames on uo5 with its own decoder,
from the recorded edges alone. No sigrok decoder knows PSI5.

What is judged:
- content: one frame for each sync pulse and none without one; start bits,
  Manchester code, parity or CRC; payloads in order; RC/RD1/RD2 after each
  command to this sensor; the reports in the outbox;
- timing: bit time, clock deviation inside a frame, mark/space ratio, start
  of the frame in its time slot;
- broken copies of a recording fail; the judge's own sensor passes at both
  ends of every limit, and wrong sensors fail.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/psi5.s"
SYNC = 11                  # ui3: the receiver's comparator on the supply line
DATA = 21                  # uo5: 1 = the sensor sinks the higher current
RTL_CLK_HZ = 10_000_000    # 500 us a sync period: the long runs and the RTL run
MAX_WORDS = 512

T_FIRST = 1000.0           # us, the first sync period starts here
T_TRIG_MAX = 7.0           # us, pulse edge on the pin after the period's start
T_FALL = (16.0, 35.0)      # us, its fall (KR31.27, KR31.28)
TBIT = (7.6, 8.4)          # us (KR31.7)
CLOCK_DEV = 0.01           # KR31.8
DUTY = (0.47, 0.53)        # KR31.9
CT = 0.05                  # transmitter clock tolerance (KR31.10)
TTOL = 3.0                 # us, trigger detection delay (KR31.31)
ROUND = 1.1                # cycles: TASK.md's one clock cycle, and the rounding of a mean

READY, RC_OK, RC_ERR, NIBBLE = 0x1E7, 0x1E1, 0x1E2, 0x210
E_FRAMING, E_CRC, E_FC, E_RANGE, E_WP = 1, 2, 4, 5, 6
REG_RESET = (0x00, 0x00, 0x4B, 0x06)       # registers 0, 1 writable; 2, 3 not


# ------------------------------------------------------------ the protocol

def bits_of(v, n):
    """n bits of v, least significant first (KR31.13)."""
    return [(v >> i) & 1 for i in range(n)]


def value_of(bits):
    return sum(b << i for i, b in enumerate(bits))


def crc3(bits):
    """[C2, C1, C0]: g = 1 + x + x^3, start 111, the bits in the order sent,
    then three zeros (KR31.15 to KR31.17)."""
    c0 = c1 = c2 = 1
    for b in list(bits) + [0, 0, 0]:
        c0, c1, c2 = b ^ c2, c0 ^ c2, c1
    return [c2, c1, c0]


def check_bits(payload, crc):
    return crc3(payload) if crc else [sum(payload) & 1]


def sensor_bits(value, k, crc):
    """The bits of a sensor frame: S1 S2, D0.. D[k-1], parity or C2 C1 C0."""
    d = bits_of(value, k)
    return [0, 0] + d + check_bits(d, crc)


def frame_format(saddr, fc):
    """(bits of the register address, bits of the data) of an ECU frame
    (KR31.21, KR31.22); (0, 0) is the short frame."""
    if saddr in (0, 7) or fc & 4:
        return 0, 0
    return (2, 8) if fc & 2 else (8, 8)


def ecu_body(saddr, fc, radr=0, data=0):
    na, nd = frame_format(saddr, fc)
    return bits_of(saddr, 3) + bits_of(fc, 3) + bits_of(radr, na) + bits_of(data, nd)


def ecu_bits(body_and_crc):
    """0 1 0, then a sync bit 1 before each group of three bits (KR31.20)."""
    out = [0, 1, 0]
    for i in range(0, len(body_and_crc), 3):
        out += [1] + body_and_crc[i:i + 3]
    return out


def slot_starts(ms, period_min=495.0):
    """Nominal start of each slot in units of 0.5 us, by KR31.33's formulas,
    for frames of ms[i] bits; None if they do not fit the sync period."""
    out, base = [], 44.0
    for m in ms:
        ns = -(-round(base / (1 - CT) * 2 * 1000) // 1000)
        out.append(int(ns))
        end = ns / 2 * (1 + CT) + 10.0 + m * 8.0 * (1 + CT)
        base = end + 8.4
    return out if base < period_min - 3.0 else None


# ------------------------------------------------------------ scenarios

class Scenario:
    """One run: a bit for each sync period, and what the sensor must do in it:
    None (no pulse, no frame), "data" (the host's next payload, or Sensor
    Ready when there is none) or a 10-bit code."""

    def __init__(self, addr, k, crc, start, words, seed, period=500.0):
        assert 1 <= addr <= 6 and 10 <= k <= 28 and 93 <= start <= 700
        self.addr, self.k, self.crc, self.start = addr, k, crc, start
        self.words, self.period = list(words), period
        self.rng = random.Random(seed)
        self.bits, self.exp, self.reports = [], [], []
        self.due = []                             # the period by whose end each report is out
        self.reg = list(REG_RESET)
        self.ones(self.rng.randrange(3, 7))

    def ones(self, n):
        self.bits += [1] * n
        self.exp += ["data"] * n
        return self

    def missing(self, n):
        self.bits += [0] * n
        self.exp += [None] * n
        return self

    def run_of_ones(self):
        n = 0
        while n < len(self.bits) and self.bits[-1 - n]:
            n += 1
        return n

    def lead_in(self, start):
        """The start condition: ("z", n) n absent pulses, ("o",) pulses until
        exactly 31 in a row (or as many as there are); ("z-",) and ("o-",) are
        one short in such a way that no reading of the source accepts them."""
        if start[0] == "z":
            assert 5 <= start[1] <= 12
            self.missing(start[1])
        elif start[0] == "o":
            self.ones(max(0, 31 - self.run_of_ones()))
        elif start[0] == "z-":
            self.missing(3)
        elif start[0] == "o-":
            self.missing(1)
            self.ones(30)
        return start[0] in "zo"

    def execute(self, saddr, fc, radr, data):
        """(error number or None, [RD1, RD2] nibbles) of a good frame."""
        if saddr == 7:
            return (None, [0]) if fc == 0 else (E_FC, None)
        if fc & 4:
            if fc != 4:
                return E_FC, None
            self.reg[0] = self.reg[1] = 0
            return None, [0]
        if radr > 3:
            return E_RANGE, None
        if fc & 1:
            if radr > 1:
                return E_WP, None
            self.reg[radr] = data
        v = self.reg[radr]
        return None, [v & 15, v >> 4]

    def command(self, saddr, fc, radr=0, data=0, start=("z", 5), fault=None):
        """fault: None, ("crc", i) flips bit i of register address, data and
        CRC; ("sync", i) leaves out the i-th sync bit counted from the one
        after the function code."""
        accepted = self.lead_in(start)
        na, nd = frame_format(saddr, fc)
        body = ecu_body(saddr, fc, radr, data)
        body = body + crc3(body)
        if fault and fault[0] == "crc":
            body[6 + fault[1] % (len(body) - 6)] ^= 1
        frame = ecu_bits(body)
        if fault and fault[0] == "sync":
            # the first one from there on that leaves no five 0s in a row
            at = list(range(11, len(frame), 4))
            tries = [frame[:p] + [0] + frame[p + 1:] for p in (at + at)[fault[1] % len(at):]]
            frame = next(f for f in tries if "00000" not in "".join(map(str, f)))
        assert "00000" not in "".join(map(str, frame)), "the frame holds a start condition"
        self.bits += frame
        self.exp += ["data" if b else None for b in frame]
        n = 3 if na else 2
        mine = accepted and saddr in (self.addr, 7)
        if not mine:
            self.ones(n)
            return self
        if fault:
            err, rd = (E_CRC if fault[0] == "crc" else E_FRAMING), None
        else:
            err, rd = self.execute(saddr, fc, radr, data)
        if err is not None:
            rd = [err, 0][:n - 1]
        codes = [RC_ERR if err is not None else RC_OK] + [NIBBLE | v for v in rd]
        self.bits += [1] * n
        self.exp += codes
        self.reports += [saddr | fc << 3 | (0x40 if err is not None else 0),
                         value_of(body[6:6 + na]), value_of(body[6 + na:6 + na + nd])]
        self.due.append(len(self.bits))
        return self

    # what follows from it
    def host_bytes(self):
        out = [self.addr, self.k | (0x80 if self.crc else 0), self.start & 255, self.start >> 8]
        for w in self.words:
            out += [(w >> s) & 255 for s in (0, 8, 16, 24)]
        return out

    def expected(self):
        """One entry for each sync pulse: ("word", payload) or ("code", c)."""
        out, words = [], iter(self.words)
        for b, e in zip(self.bits, self.exp):
            if b:
                if e == "data":
                    w = next(words, None)
                    out.append(("code", READY) if w is None else ("word", w))
                else:
                    out.append(("code", e))
        return out

    def pulses_us(self):
        """[(rise, fall)] of the sync pulses in us."""
        rng = random.Random(self.start * 1000 + len(self.bits))
        out = []
        for i, b in enumerate(self.bits):
            if b:
                t0 = T_FIRST + i * self.period
                out.append((t0 + rng.choice((0.0, T_TRIG_MAX, rng.uniform(0, T_TRIG_MAX))),
                            t0 + rng.choice(T_FALL + (rng.uniform(*T_FALL),))))
        return out

    def end_us(self):
        return T_FIRST + len(self.bits) * self.period - 8.0


def ecu_model(sc, clk_hz):
    ev = []
    for a, b in sc.pulses_us():
        ev += [(int(round(a * clk_hz / 1e6)), 1), (int(round(b * clk_hz / 1e6)), 0)]
    state = {"i": 0}

    def model(rig):
        i = state["i"]
        while i < len(ev) and rig.cycle >= ev[i][0]:
            rig.set_ext(SYNC, ev[i][1])
            i += 1
        state["i"] = i
    return model


def words_for(rng, n, k, first=()):
    """Payloads of k bits. The top ten are in the ranges for sensor data and
    for initialisation, -512 to +480 (KR31.18); the rest is free."""
    out = [(c & 0x3FF) << (k - 10) | rng.getrandbits(k - 10) for c in first]
    while len(out) < n:
        out.append((rng.randint(-512, 480) & 0x3FF) << (k - 10) | rng.getrandbits(k - 10))
    return out[:n]


# Figure 29's initialisation sequence, then the ends of the data range, 0, -1.
INIT = (0x200, 0x214, 0x201, 0x211, 0x202, 0x21B, 0x1E0, 0x220, 0x000, 0x3FF, 0x155, 0x2AA)
S1, S2, S3 = slot_starts([13, 13, 13])      # PSI5-P10P-500/3L: 46.5, 186.0, 340.0 us


def sc_p10(seed=1):
    rng = random.Random(seed)
    sc = Scenario(1, 10, False, S1, words_for(rng, 60, 10, INIT), seed)
    sc.ones(8)
    sc.command(1, 1, 0x00, 0xA7, start=("z", 5)).ones(2)
    sc.command(1, 2, 0x00, 0x3C, start=("z", 8))
    sc.command(7, 0, start=("z", 5))
    sc.ones(6)
    return sc


def sc_crc28(seed=2):
    rng = random.Random(seed)
    sc = Scenario(6, 28, True, S1, words_for(rng, 70, 28, (0x3FF, 0x000)), seed, period=495.0)
    sc.command(6, 3, 1, 0x5E, start=("z", 12))
    sc.command(6, 0, 1, 0xFF, start=("o",))
    sc.command(6, 4, start=("z", 6)).ones(1)
    sc.command(6, 2, 1, 0x00, start=("z", 5))
    sc.ones(3)
    return sc


def sc_slot3(seed=3):
    rng = random.Random(seed)
    sc = Scenario(3, 10, False, S3, words_for(rng, 200, 10), seed, period=505.0)
    sc.command(5, 1, 0, 0x91, start=("z", 5))                 # another sensor's
    sc.command(3, 1, 0, 0x33, start=("z-",)).ones(1)          # no start condition
    sc.command(3, 0, 0, 0x00, start=("z", 12))                # still 0
    sc.command(3, 2, 2, 0xFF, start=("z", 5))                 # a constant
    sc.ones(3)
    return sc


def sc_small(k, crc, start, period):
    """A few payloads and one short command, for the broken copies."""
    rng = random.Random(k)
    sc = Scenario(5, k, crc, start, words_for(rng, 9, k), k, period=period)
    return sc.command(5, 4, start=("z", 5)).ones(4)


SMALL = [(10, False, S1, 505.0), (28, True, S1, 495.0), (10, False, S3, 500.0), (17, True, S2, 495.0)]


def sc_errors(crc, seed=4):
    """Each fault once, and that a refused write wrote nothing."""
    rng = random.Random(seed)
    a, k = (2, 16) if crc else (4, 10)
    sc = Scenario(a, k, crc, S2, words_for(rng, 70, k), seed, period=500.0)
    sc.command(a, 1, 0, 0x6D, start=("z", 5), fault=("crc", rng.randrange(8, 16)))   # data
    sc.command(a, 0, 0, 0xFF, start=("z", 5))
    sc.command(a, 3, 1, 0xB6, start=("z", 6), fault=("sync", rng.randrange(1, 4)))
    sc.command(a, 2, 1, 0xFF, start=("z", 5))
    sc.command(a, 4, start=("z", 5), fault=("crc", rng.randrange(3)))                # C2 C1 C0
    sc.command(a, 5 + rng.randrange(3), start=("z", 5))
    sc.command(a, 1, 4 + rng.randrange(252), 0xA5, start=("z", 5))
    sc.command(a, 3, 2 + rng.randrange(2), 0xA5, start=("z", 5))
    sc.ones(3)
    return sc


def sc_random(seed, n=11):
    """A sensor of random address, payload length, check and slot, and n random
    commands of every kind, good, faulty, for others, or without a start."""
    rng = random.Random(1000 + seed)
    addr = rng.randrange(1, 7)
    if seed == 0:
        k, crc, start = 10, False, S3
    else:
        k, crc, start = (28, 11, 10, 27, 20, 13)[seed % 6], bool(seed % 3), S2
    sc = Scenario(addr, k, crc, start, words_for(rng, rng.randrange(150, 260), k), seed,
                  period=(495.0, 505.0, 500.0)[seed % 3])
    kinds = ["wr_x", "rd_x", "wr_l", "rd_l", "exec1", "run", "crc", "sync", "other", "setadr",
             "z-", "o-", "fc", "bfc", "range", "wp"]
    todo = rng.sample(kinds, len(kinds))
    for i in range(n):
        kind = todo[(i + seed * n) % len(todo)] if i % 3 else rng.choice(("wr_x", "rd_x", "wr_l", "rd_l"))
        start = ("z", rng.randrange(5, 13)) if rng.random() < 0.75 else ("o",)
        if rng.random() < 0.6:
            sc.ones(rng.randrange(0, 5))
        d, lo, any_r = rng.randrange(256), rng.randrange(2), rng.randrange(4)
        rw = rng.choice(((0, any_r), (1, lo), (2, any_r), (3, lo)))
        if kind in ("wr_x", "wr_l"):
            sc.command(addr, 1 if kind == "wr_x" else 3, lo, d, start)
        elif kind in ("rd_x", "rd_l"):
            sc.command(addr, 0 if kind == "rd_x" else 2, any_r, d, start)
        elif kind == "exec1":
            sc.command(addr, 4, start=start)
        elif kind == "run":
            sc.command(7, 0, start=start)
        elif kind == "crc":
            sc.command(addr, rw[0], rw[1], d, start, fault=("crc", rng.randrange(100)))
        elif kind == "sync":
            sc.command(addr, rw[0], rw[1], d | 0x24, start, fault=("sync", rng.randrange(2, 100)))
        elif kind == "other":
            o = rng.choice([x for x in range(1, 7) if x != addr])
            sc.command(o, rng.randrange(8), lo, d, start)
        elif kind == "setadr":
            sc.command(0, addr, start=start)
        elif kind in ("z-", "o-"):
            sc.command(addr, 1, lo, d, start=(kind,))
        elif kind == "fc":
            sc.command(addr, rng.randrange(5, 8), start=start)
        elif kind == "bfc":
            sc.command(7, rng.randrange(1, 8), start=start)
        elif kind == "range":
            sc.command(addr, rng.randrange(2), rng.randrange(4, 256), d, start)
        elif kind == "wp":
            sc.command(addr, rng.choice((1, 3)), rng.randrange(2, 4), d, start)
    sc.command(addr, 0, 0, 0, ("z", 5))
    sc.command(addr, 2, 1, 0, ("z", 5))
    return sc.ones(3)


# ------------------------------------------------------------ the decoder

class Frame:
    def __init__(self, mids, bits, bounds):
        self.mids, self.bits, self.bounds = mids, bits, bounds     # bounds: {i: edge after bit i}

    @property
    def tbit(self):
        return (self.mids[-1] - self.mids[0]) / (len(self.mids) - 1)

    @property
    def first(self):
        """Start of S1's bit cell, half a bit before its rising edge."""
        return self.mids[0] - self.tbit / 2

    @property
    def last_edge(self):
        return max([self.mids[-1]] + list(self.bounds.values()))


def read_frames(edges, clk_hz):
    """(frames, problems) from a pin's edge list. A bit's value is the
    direction of the edge in the middle of its cell: rising 0, falling 1
    (KR31.4). An edge at a cell boundary only prepares the next one."""
    t = 8e-6 * clk_hz
    frames, bad = [], []
    if edges[0][1] != 0:
        bad.append("the line is high at the start of the recording")
    e = edges[1:] if edges[0][0] == 0 else list(edges)
    i = 0
    while i < len(e):
        if e[i][1] != 1:
            i += 1                      # only after a problem: look for the next rise
            continue
        mids, bits, bounds = [e[i][0]], [0], {}
        i += 1
        while i < len(e):
            gap = (e[i][0] - mids[-1]) / t
            if gap > 1.3:
                break
            if gap < 0.3:
                bad.append("cycle %d: an edge %.2f bit after a bit's middle" % (e[i][0], gap))
                i += 1
                break
            if gap < 0.7:
                if len(bits) - 1 in bounds:
                    bad.append("cycle %d: two edges at one bit boundary" % e[i][0])
                    i += 1
                    break
                bounds[len(bits) - 1] = e[i][0]
            else:
                mids.append(e[i][0])
                bits.append(0 if e[i][1] else 1)
            i += 1
        if e[i - 1][1] != 0:
            bad.append("cycle %d: the line stays high after bit %d" % (e[i - 1][0], len(bits)))
        frames.append(Frame(mids, bits, bounds))
    return frames, bad


def rises(sync_edges):
    return [c for c, v in sync_edges if v == 1]


def assign(frames, sync, sc, clk_hz):
    """(frame of each pulse or None, problems): a frame belongs to the last
    pulse before it, and must begin within that pulse's sync period."""
    per = sc.period * clk_hz / 1e6
    out, bad, j = [None] * len(sync), [], -1
    for f in frames:
        while j + 1 < len(sync) and sync[j + 1] <= f.mids[0]:
            j += 1
        if j < 0 or f.mids[0] - sync[j] > 0.95 * per:
            bad.append("cycle %d: a frame without a sync pulse" % f.mids[0])
        elif out[j] is not None:
            bad.append("cycle %d: a second frame after sync pulse %d" % (f.mids[0], j))
        else:
            out[j] = f
    return out, bad


def read_payload(f, k, crc):
    """(payload, None) or (None, reason)."""
    n = 2 + k + (3 if crc else 1)
    if len(f.bits) != n:
        return None, "%d bits, not %d" % (len(f.bits), n)
    if f.bits[:2] != [0, 0]:
        return None, "start bits %s" % f.bits[:2]
    d = f.bits[2:2 + k]
    if f.bits[2 + k:] != check_bits(d, crc):
        return None, "wrong %s" % ("CRC" if crc else "parity")
    return value_of(d), None


def content_problems(edges, sync, sc, clk_hz):
    """Everything on the wire but the times."""
    want = sc.expected()
    if len(sync) != len(want):
        return ["the recording has %d sync pulses, not %d" % (len(sync), len(want))]
    frames, bad = read_frames(edges, clk_hz)
    got, more = assign(frames, sync, sc, clk_hz)
    bad += more
    for j, (f, (kind, v)) in enumerate(zip(got, want)):
        if f is None:
            bad.append("no frame after sync pulse %d (cycle %d)" % (j, sync[j]))
            continue
        p, why = read_payload(f, sc.k, sc.crc)
        if why:
            bad.append("frame after sync pulse %d (cycle %d): %s" % (j, sync[j], why))
        elif kind == "word" and p != v:
            bad.append("frame after sync pulse %d: payload %#x, the host's next is %#x" % (j, p, v))
        elif kind == "code" and p >> (sc.k - 10) != v:
            bad.append("frame after sync pulse %d: code %#x in the top ten bits, should be %#x"
                       % (j, p >> (sc.k - 10), v))
    return bad


def start_window(sc):
    """us from the sync edge on the pin to the frame's start (KR31.33)."""
    ns = sc.start / 2
    return ns * (1 - CT), ns * (1 + CT) + TTOL


def timing_problems(edges, sync, sc, clk_hz):
    """The source's limits on the edges; one clock cycle of rounding each."""
    us = clk_hz / 1e6
    frames, bad = read_frames(edges, clk_hz)
    got, more = assign(frames, sync, sc, clk_hz)
    bad += more
    lo, hi = start_window(sc)
    seen = 0
    for j, f in enumerate(got):
        if f is None or len(f.mids) < 5:
            bad.append("no whole frame after sync pulse %d" % j)
            continue
        seen += 1
        n, t, at = len(f.mids) - 1, f.tbit, "frame after sync pulse %d: " % j
        span = f.mids[-1] - f.mids[0]
        if not TBIT[0] * us * n - ROUND <= span <= TBIT[1] * us * n + ROUND:
            bad.append(at + "bit time %.3f us" % (t / us))
        for i in range(n):
            d = f.mids[i + 1] - f.mids[i]
            if abs(d - t) > CLOCK_DEV * t + ROUND:
                bad.append(at + "bit %d lasts %.3f us, the frame's mean is %.3f" % (i + 1, d / us, t / us))
        for i, b in f.bounds.items():
            d = f.mids[i + 1] - f.mids[i] if i < n else t     # both parts of d are then judged
            if not DUTY[0] * d - ROUND <= b - f.mids[i] <= DUTY[1] * d + ROUND:
                bad.append(at + "the edge after bit %d's middle comes at %.3f of the bit time" % (i, (b - f.mids[i]) / d))
        s = f.first - sync[j]
        if not lo * us - ROUND <= s <= hi * us + ROUND:
            bad.append(at + "starts %.2f us after the pulse, not %.2f to %.2f" % (s / us, lo, hi))
    if not seen:
        bad.append("no frame at all")
    return bad


# ------------------------------------------------------------ runs

def run_fw(sc, clk_hz, path=None):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)
    rig.send(sc.host_bytes())
    rig.add(ecu_model(sc, clk_hz))
    rig.run(cycles=rig.cycles(sc.end_us() * 1000))
    return rig


def require(problems, what=""):
    assert not problems, "%s%d problems, the first: %s" % (what, len(problems), "; ".join(problems[:4]))


def require_reports(out, sc):
    assert list(out[0]) == sc.reports, "reports in thread 0's outbox: %s, expected %s" % (
        bytes(out[0]).hex(" "), bytes(sc.reports).hex(" "))
    assert not out[1], "thread 1's outbox is not empty: %s" % bytes(out[1]).hex(" ")


def judge_content(sc, clk_hz):
    rig = run_fw(sc, clk_hz)
    require(content_problems(rig.edges(DATA), rises(rig.edges(SYNC)), sc, clk_hz))
    require_reports(rig.out, sc)
    for i, period in enumerate(sc.due):
        late = rig.ns(rig.out_at[0][3 * i + 2]) / 1000 - (T_FIRST + (period + 1) * sc.period)
        assert late <= 0, "report %d is complete %.0f us too late" % (i, late)
    return rig


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_psi5_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    # and as it stands, with the source's own CLK_HZ
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW), "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    lines = [ln for ln in (report + "\n" + p.stdout).splitlines()
             if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not lines, "\n".join(lines)
    pj.assemble(pj.fw_path(FW), RTL_CLK_HZ, max_words=MAX_WORDS)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("make", [sc_p10, sc_crc28, sc_slot3])
def test_psi5_decodes(make, clk_hz):
    judge_content(make(), clk_hz)


@pytest.mark.parametrize("seed", range(6))
def test_psi5_decodes_long(seed):
    """Long random runs at the low clock; the wire's times are the real ones."""
    sc = sc_random(seed)
    rig = judge_content(sc, RTL_CLK_HZ)
    require(timing_problems(rig.edges(DATA), rises(rig.edges(SYNC)), sc, RTL_CLK_HZ))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("make", [sc_p10, sc_crc28, sc_slot3])
def test_psi5_timing(make, clk_hz):
    sc = make()
    del sc.bits[60:], sc.exp[60:]                 # the times need no whole scenario
    rig = run_fw(sc, clk_hz)
    require(timing_problems(rig.edges(DATA), rises(rig.edges(SYNC)), sc, clk_hz))


@pytest.mark.parametrize("clk_hz,crc", [(pj.CLOCKS[0], True), (pj.CLOCKS[1], False)])
def test_psi5_errors(clk_hz, crc):
    judge_content(sc_errors(crc), clk_hz)


# ------------------------------------------------------------ broken copies

def draw(bits, mids, t):
    """The edges of a frame whose bits have their middles at mids."""
    ev = [(mids[0] - t / 2, bits[0])]
    for i, (b, m) in enumerate(zip(bits, mids)):
        ev += [(m, 1 - b), ((m + mids[i + 1]) / 2 if i + 1 < len(mids) else m + t / 2,
                            bits[i + 1] if i + 1 < len(mids) else 0)]
    out = []
    for c, v in ev:
        if v != (out[-1][1] if out else 0):
            out.append((int(round(c)), v))
    return out


def splice(edges, c0, c1, new):
    """The recording with the edges from c0 to c1 replaced by new."""
    out = [x for x in edges if x[0] < c0] + list(new) + [x for x in edges if x[0] > c1]
    return sorted(out)


def with_frame(edges, f, new):
    return splice(edges, f.mids[0], f.last_edge, new)


def broken_content(edges, sync, sc, clk_hz):
    """{name: edges}: copies whose content is wrong whatever the times were."""
    frames, _ = read_frames(edges, clk_hz)
    got, _ = assign(frames, sync, sc, clk_hz)
    want = sc.expected()
    j = next(i for i, (kind, _) in enumerate(want) if kind == "word" and i > 0)
    r = next(i for i, (kind, v) in enumerate(want) if kind == "code" and v in (RC_OK, RC_ERR))
    f, g = got[j], got[r]
    t, out = f.tbit, {}
    cell = [int(round(f.mids[5] + s * t / 2)) for s in (-1, 1)]
    out["a bit cell inverted"] = pj.invert(edges, *cell)
    out["half a bit cell inverted"] = pj.invert(edges, f.mids[5], cell[1])
    flip = list(f.bits)
    flip[5] ^= 1
    out["one payload bit wrong"] = with_frame(edges, f, draw(flip, f.mids, t))
    n = 2 + sc.k
    out["another payload, check right"] = with_frame(
        edges, f, draw(flip[:n] + check_bits(flip[2:n], sc.crc), f.mids, t))
    chk = list(f.bits)
    chk[-1] ^= 1
    out["the last check bit wrong"] = with_frame(edges, f, draw(chk, f.mids, t))
    out["the frame inverted"] = with_frame(edges, f, draw([1 - b for b in f.bits], f.mids, t))
    out["a frame left out"] = with_frame(edges, f, [])
    # The other return code, and the response one frame late.
    other = sensor_bits((want[r][1] ^ RC_OK ^ RC_ERR) << (sc.k - 10), sc.k, sc.crc)
    out["the other return code"] = with_frame(edges, g, draw(other, g.mids, g.tbit))
    out["data in place of the return code"] = with_frame(
        edges, g, draw(sensor_bits(READY << (sc.k - 10), sc.k, sc.crc), g.mids, g.tbit))
    # A frame in the first period without a pulse, a whole period after a frame.
    z = sc.bits.index(0)
    before = got[sum(sc.bits[:z]) - 1]
    shift = int(round(sc.period * clk_hz / 1e6))
    out["a frame without a pulse"] = sorted(
        edges + draw(before.bits, [m + shift for m in before.mids], before.tbit))
    return out


def broken_times(edges, sync, sc, clk_hz):
    """{name: edges}: copies with the right content outside one limit. Each
    edit is placed from the limit, not from where the firmware was."""
    us = clk_hz / 1e6
    frames, _ = read_frames(edges, clk_hz)
    got, _ = assign(frames, sync, sc, clk_hz)
    j = len(sync) // 2
    f, n = got[j], len(got[j].mids)
    lo, hi = start_window(sc)
    past = max(3, 0.05 * us)                      # cycles beyond a limit
    t, out = f.tbit, {}

    def even(first, tb):
        return [first + (i + 0.5) * tb for i in range(n)]

    def put(mids, tb):
        return with_frame(edges, f, draw(f.bits, mids, tb))

    mid_start = sync[j] + (lo + hi) / 2 * us
    out["starts too early"] = put(even(sync[j] + lo * us - past, t), t)
    out["starts too late"] = put(even(sync[j] + hi * us + past, t), t)
    for name, tb in (("bit time too long", TBIT[1] * us + past / 4), ("bit time too short", TBIT[0] * us - past / 4)):
        out[name] = put(even(mid_start, tb), tb)
    m = even(mid_start, t)
    m[7] = m[6] + t * (1 + CLOCK_DEV) + past
    out["one bit too long"] = put(m, t)
    # A half bit past each end of the mark/space ratio: S1's high part.
    for name, h in (("high part too long", DUTY[1] * t + past), ("high part too short", DUTY[0] * t - past)):
        new = draw(f.bits, even(mid_start, t), t)
        assert new[1][1] == 0
        new[1] = (int(round(new[0][0] + h)), 0)
        out[name] = with_frame(edges, f, new)
    return out


def require_broken(edges, sync, sc, clk_hz):
    for name, e in broken_content(edges, sync, sc, clk_hz).items():
        assert content_problems(e, sync, sc, clk_hz), "a broken copy reads as the original: " + name
    for name, e in broken_times(edges, sync, sc, clk_hz).items():
        assert timing_problems(e, sync, sc, clk_hz), "a broken copy keeps the limits: " + name


@pytest.mark.parametrize("small", SMALL[:3])
def test_psi5_broken(small):
    clk = pj.CLOCKS[0]
    sc = sc_small(*small)
    rig = run_fw(sc, clk)
    e, s = rig.edges(DATA), rises(rig.edges(SYNC))
    require(content_problems(e, s, sc, clk), "the unbroken recording: ")
    require_broken(e, s, sc, clk)


# ------------------------------------------------------------ self-checks

class Sensor:
    """The judge's own sensor, written from TASK.md's rules: it sees only the
    times of the sync pulses and the host's bytes. `place`, `tbit`, `duty` and
    `wobble` put it anywhere inside the limits; `bug` makes it a wrong one."""

    def __init__(self, sc, clk_hz, place=0.5, tbit=8.0, duty=0.5, wobble=0.0, bug=None):
        b = sc.host_bytes()
        self.addr, self.k, self.crc = b[0], b[1] & 31, b[1] >> 7
        self.start = b[2] | b[3] << 8
        self.words = [value_of(sum((bits_of(x, 8) for x in b[i:i + 4]), [])) for i in range(4, len(b), 4)]
        self.clk, self.bug = clk_hz, bug
        self.place, self.tbit, self.duty, self.wobble = place, tbit, duty, wobble
        self.reg = list(REG_RESET)
        self.zeros = self.ones = 0
        self.hunt, self.frame = [], None
        self.resp, self.out, self.edges = [], [], [(0, 0)]

    def run(self, sync):
        last = None
        for c in sync:
            t = c * 1e6 / self.clk
            if last is not None:
                for _ in range(int(round((t - last) / 500.0)) - 1):
                    self.bit(0)
            last = t
            code = self.resp.pop(0) if self.resp else None      # decided before this pulse
            self.bit(1)
            self.send(t, self.payload(code))
        return self

    def payload(self, code):
        if code is None:
            if self.words:
                return self.words.pop(0)
            code = READY
        elif self.bug == "response eats a payload" and self.words:
            self.words.pop(0)
        return code << (self.k - 10)

    def send(self, t, value):
        lo, hi = self.start / 2 * 0.95, self.start / 2 * 1.05 + 3.0
        if self.bug == "slot counted from S1's edge":
            lo = hi = self.start / 2 * 0.95 - 4.5
        k, crc = self.k, self.crc
        bits = sensor_bits(value, k, crc)
        if self.bug == "msb first":
            bits = [0, 0] + bits[2:2 + k][::-1] + check_bits(bits[2:2 + k][::-1], crc)
        elif self.bug == "odd parity or CRC from 000":
            bits[-1] ^= 1
        elif self.bug == "crc sent C0 first" and crc:
            bits[-3:] = bits[-3:][::-1]
        elif self.bug == "ones rise":
            bits = [1 - b for b in bits]
        n, tb = len(bits), self.tbit
        first = t + lo + self.place * (hi - lo) + tb / 2
        mids = [first]
        for i in range(n - 1):                    # +, -, +, - and a zero sum
            w = 0 if i == n - 2 and n % 2 == 0 else (1 if i % 2 == 0 else -1)
            mids.append(mids[-1] + tb * (1 + w * self.wobble))
        lvl = 0
        for i, b in enumerate(bits):
            if lvl != b:                          # only for the "ones rise" bug's first cell
                self.edge(mids[i] - tb / 2, b)
            self.edge(mids[i], 1 - b)
            lvl = 1 - b
            nxt = bits[i + 1] if i + 1 < n else 0
            if nxt != lvl:
                # the high part of a cell lasts duty * tb: `lvl` is that part's level
                h = self.duty if lvl else 1 - self.duty
                gap = (mids[i + 1] - mids[i]) if i + 1 < n else tb
                self.edge(mids[i] + h * gap, nxt)
                lvl = nxt

    def edge(self, t_us, v):
        self.edges.append((int(round(t_us * self.clk / 1e6)), v))

    def bit(self, b):
        """One sync period's bit: the start condition, then the frame."""
        if self.frame is not None:
            self.frame.append(b)
            self.count(b)
            self.decode()
            return
        # The start bits 0 1 0 after at least five 0s or at least 31 1s.
        self.hunt.append((b, self.zeros, self.ones))
        self.hunt = self.hunt[-3:]
        self.count(b)
        if [x[0] for x in self.hunt] == [0, 1, 0]:
            z, o = self.hunt[0][1:]
            need = 30 if self.bug == "30 ones start a command" else 31
            zneed = 3 if self.bug == "four zeros start a command" else 5
            if z >= zneed or o >= need:
                self.frame, self.hunt = [0, 1, 0], []

    def count(self, b):
        self.zeros, self.ones = (0, self.ones + 1) if b else (self.zeros + 1, 0)

    def decode(self):
        f = self.frame
        if len(f) < 12:
            return
        saddr, fc = value_of(f[4:7]), value_of(f[8:11])
        na, nd = frame_format(saddr, fc)
        n = 9 + na + nd
        if len(f) < 3 + n + (n + 2) // 3:
            return
        self.frame = None
        if self.bug == "ones counted from the command's end":
            self.ones = 0
        body = [b for i, b in enumerate(f[3:]) if i % 4]
        syncs = f[3::4]
        if saddr not in (self.addr, 7) and self.bug != "answers for others":
            return
        radr, data = value_of(body[6:6 + na]), value_of(body[6 + na:6 + na + nd])
        err, v = None, 0
        if 0 in syncs and self.bug != "sync bits not checked":
            err = E_FRAMING
        elif crc3(body[:-3]) != body[-3:] and self.bug != "command CRC not checked":
            err = E_CRC
        if err is None or self.bug == "a bad write is done":
            e2, v = self.act(saddr, fc, radr, data)
            err = e2 if err is None else err
        rd = [err, 0] if err is not None else [v & 15, v >> 4]
        if self.bug == "high nibble first" and err is None:
            rd = rd[::-1]
        self.resp = ([RC_ERR if err is not None else RC_OK] + [NIBBLE | x for x in rd])[:3 if na else 2]
        self.out += [saddr | fc << 3 | (0x40 if err is not None else 0), radr, data]

    def act(self, saddr, fc, radr, data):
        if saddr == 7:
            return (None if fc == 0 else E_FC), 0
        if fc & 4:
            if fc == 4:
                self.reg[0] = self.reg[1] = 0
            return (None if fc == 4 else E_FC), 0
        if radr > 3:
            return E_RANGE, 0
        if fc & 1:
            if radr > 1:
                return E_WP, 0
            self.reg[radr] = data
        return None, self.reg[radr]


def sync_cycles(sc, clk_hz):
    return [int(round(a * clk_hz / 1e6)) + 1 for a, _ in sc.pulses_us()]


ALL = [sc_p10, sc_crc28, sc_slot3, lambda: sc_errors(True), lambda: sc_errors(False)]


def psi5_problems(sensor, sync, sc, clk):
    e = sensor.edges
    bad = content_problems(e, sync, sc, clk) + timing_problems(e, sync, sc, clk)
    if sensor.out != sc.reports:
        bad.append("reports %s, expected %s" % (sensor.out, sc.reports))
    return bad


def test_psi5_selfcheck_vectors():
    # Figure 16: 0xAD2C, C2 C1 C0 = 1 0 0 (KR31.17)
    assert "".join(map(str, sensor_bits(0xAD2C, 16, True))) == "000011010010110101100"
    # Figure 15: 0x1E7 with even parity (KR31.12)
    assert sensor_bits(0x1E7, 10, False) == [0, 0, 1, 1, 1, 0, 0, 1, 1, 1, 1, 0, 1]
    # A sensor maker's table of the same CRC (KR31.36)
    for v, c in ((0x000, "110"), (0x0CC, "011"), (0x151, "000"), (0x1E0, "011"), (0x1F4, "010"),
                 (0x220, "100"), (0x275, "111"), (0x333, "001"), (0x3FF, "100")):
        assert "".join(map(str, crc3(bits_of(v, 10)))) == c, hex(v)
    # That maker's short command with sync bits, SAdr 001, FC 100 (KR31.37)
    body = ecu_body(1, 4)
    assert ecu_bits(body + crc3(body)) == [0, 1, 0, 1, 1, 0, 0, 1, 0, 0, 1, 1, 0, 0, 0]
    # Figure 24's lengths (KR31.21)
    for args, n in (((1, 4), 15), ((1, 3, 1, 9), 29), ((1, 1, 1, 9), 37), ((7, 0), 15)):
        body = ecu_body(*args)
        assert len(ecu_bits(body + crc3(body))) == n
    # Figure 15's waveform by hand: edges in half bits, through the decoder.
    halves = "01 01 10 10 10 01 01 10 10 10 10 01 10".replace(" ", "")
    clk = pj.CLOCKS[0]
    e = [(0, 0)]
    for i, v in enumerate(halves + "0"):
        if int(v) != e[-1][1]:
            e.append((600 + i * 240, int(v)))
    frames, bad = read_frames(e, clk)
    assert not bad and len(frames) == 1
    assert read_payload(frames[0], 10, False) == (0x1E7, None)
    assert frames[0].tbit == 480 and frames[0].first == 600
    # The example mode PSI5-P10P-500/3L fits its three slots (KR31.33).
    assert (S1, S2, S3) == (93, 372, 680)
    assert slot_starts([13, 33]) == [93, 372]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_psi5_selfcheck_model(clk_hz):
    """The judge's own sensor passes at both ends and in the middle of every
    limit, and the broken copies of each of these recordings fail."""
    for small in SMALL:
        sc = sc_small(*small)
        sync = sync_cycles(sc, clk_hz)
        for place in (0.0, 0.5, 1.0):
            for tb in (7.6, 8.0, 8.4):
                for duty in (0.47, 0.5, 0.53):
                    for wobble in (0.0, 0.01, -0.01):
                        s = Sensor(sc, clk_hz, place, tb, duty, wobble).run(sync)
                        require(psi5_problems(s, sync, sc, clk_hz),
                                "place %s tbit %s duty %s wobble %s: " % (place, tb, duty, wobble))
                        require_broken(s.edges, sync, sc, clk_hz)


def test_psi5_selfcheck_scenarios():
    """The judge's own sensor passes every scenario, at every clock used."""
    for make in ALL:
        for clk in pj.CLOCKS:
            sc = make()
            sync = sync_cycles(sc, clk)
            for place, tb in ((0.5, 8.0), (0.0, 7.6), (1.0, 8.4)):
                require(psi5_problems(Sensor(sc, clk, place, tb).run(sync), sync, sc, clk))
    kinds = set()
    for seed in range(6):
        sc = sc_random(seed)
        sync = sync_cycles(sc, RTL_CLK_HZ)
        require(psi5_problems(Sensor(sc, RTL_CLK_HZ).run(sync), sync, sc, RTL_CLK_HZ))
        kinds |= {v for k, v in sc.expected() if k == "code"}
    assert {READY, RC_OK, RC_ERR, 0x211, 0x212, 0x214, 0x215, 0x216} <= kinds
    sc = rtl_scenario()
    sync = sync_cycles(sc, RTL_CLK_HZ)
    require(psi5_problems(Sensor(sc, RTL_CLK_HZ).run(sync), sync, sc, RTL_CLK_HZ))


BUGS = ("msb first", "odd parity or CRC from 000", "crc sent C0 first", "ones rise", "slot counted from S1's edge",
        "response eats a payload", "answers for others", "command CRC not checked", "sync bits not checked",
        "a bad write is done", "high nibble first", "30 ones start a command", "four zeros start a command",
        "ones counted from the command's end")


@pytest.mark.parametrize("bug", BUGS)
def test_psi5_selfcheck_bugs(bug):
    """A sensor with one fault fails at least one scenario."""
    caught = []
    for i, make in enumerate(ALL + [lambda s=s: sc_random(s) for s in range(6)]):
        clk = pj.CLOCKS[0] if i < len(ALL) else RTL_CLK_HZ
        sc = make()
        sync = sync_cycles(sc, clk)
        if psi5_problems(Sensor(sc, clk, bug=bug).run(sync), sync, sc, clk):
            caught.append(i)
    assert caught, "no scenario catches: " + bug


def test_psi5_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    sc = sc_p10()
    del sc.bits[30:], sc.exp[30:]
    clk = RTL_CLK_HZ
    rig = run_fw(sc, clk, str(null))
    e, s = rig.edges(DATA), rises(rig.edges(SYNC))
    assert len(s) == len(sc.expected())            # the ECU did its part, and when it should
    assert all(abs(x - y) <= 1 for x, y in zip(s, sync_cycles(sc, clk)))
    assert len(content_problems(e, s, sc, clk)) == len(s)
    assert timing_problems(e, s, sc, clk)
    with pytest.raises(AssertionError):
        require_reports(rig.out, sc)


# ------------------------------------------------------------ the RTL case

def rtl_scenario():
    """Four configuration bytes and three payloads (all the inbox holds), and
    one short command the sensor must refuse: Error, function code."""
    rng = random.Random(31)
    sc = Scenario(2, 16, True, S2, words_for(rng, 3, 16), 31)
    del sc.bits[3:], sc.exp[3:]
    sc.command(2, 5, start=("z", 5))
    return sc.ones(1)


def rtl_case(clk_hz=RTL_CLK_HZ):
    sc = rtl_scenario()
    try:
        pj.assemble(pj.fw_path(FW), clk_hz)
        max_words = 256
    except (ValueError, OSError):
        max_words = MAX_WORDS

    def check(rig):
        e, s = rig.edges(DATA), rises(rig.edges(SYNC))
        require(content_problems(e, s, sc, rig.clk_hz))
        require(timing_problems(e, s, sc, rig.clk_hz))
        require_reports(rig.out, sc)

    # The report is due by the end of the period after the last response;
    # the host then has 10,000 cycles to fetch its three bytes.
    cycles = int(sc.end_us() * clk_hz / 1e6) + 10_000
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=sc.host_bytes(), models=[ecu_model(sc, clk_hz)],
                cycles=cycles, pins={"sync": SYNC, "data": DATA}, max_words=max_words, drain=True, check=check)


def test_psi5_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 170_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                 max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
