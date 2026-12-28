"""Hidden judge of round 2, R2-21 `e1_hdb3`: one end of an E1 line.

The device under test is the terminal of a 2048 kbit/s line: it sends a
G.704 framed signal coded in HDB3 (G.703 Annex A.1) on TP/TN with the host's
bytes in time slots 1 and 2, and at the same time receives such a signal on
RP/RN, finds frame alignment by G.706 4.1.2, hands time slots 1 and 2 to the
host (outbox 1) and answers a loss of alignment with the remote alarm
(bit A, G.704 Table 5A). Fact ids KR21.n are rows of facts.md.

No sigrok decoder reads HDB3, so the decoder here is the judge's own. It
works on the recorded edges alone:

  pulses()   edges -> marks (rise, fall, sign)
  slice_()   marks -> one of +, -, 0 for every unit interval
  unhdb3()   -> bits, refusing whatever the coding rule does not allow
  deframe()  bits -> frames (bit A and time slots 1 and 2), refusing any
             other content of time slot 0 and of time slots 3 to 31

The far end (FarEnd) is a model on RP/RN. What the receiver may and must
deliver follows from what the far end sent (segments()), for every device
the task sheet allows. Device is such a device in Python: the self-checks run
it at both ends and in the middle of every limit.
"""

import bisect
import collections
import functools
import math
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/e1_hdb3.s"
TP, TN = 4, 5                    # uio4, uio5: positive and negative pulse out
RP, RN = 11, 12                  # ui3, ui4: positive and negative pulse in
MAX_WORDS = 512

RATE = 2_048_000                 # bit/s (KR21.1)
PPM = 50                         # KR21.2
W_MIN, W_MAX = 219e-9, 269e-9    # pulse width at half amplitude (KR21.4)
RATIO = (0.95, 1.05)             # positive to negative width (KR21.5)
JIT_WIDE, JIT_HIGH = 1.5, 0.2    # UI peak to peak (KR21.6)
FRAME = 256                      # bits (KR21.12)
FAS = (0, 0, 1, 1, 0, 1, 1)      # bits 2 to 8 (KR21.13)

# the task sheet's own limits, in frames of 125 us
LOCK = 12                        # signal good -> alignment, A = 0, pairs
LOCK_SIM = 20                    # the same with the FAS simulated in slot 1
ALARM = 8                        # third wrong FAS -> A = 1
CUT_ALARM = 6 + ALARM            # line dead -> A = 1
CUT_PAIRS = 8                    # pairs after the line went dead: one of any value, then 00 00
OUT_LATE = 2                     # end of a frame -> its pair in outbox 1
SEND_LATE = 3                    # a message arrives -> its first byte's frame starts
QUIET_S = 20e-6                  # reset -> TP and TN both driven low
FIRST_S = 250e-6                 # reset -> first pulse


class Bad(AssertionError):
    """The recording is not what the task sheet asks for."""


def need(cond, msg, *a):
    if not cond:
        raise Bad(msg % a if a else msg)


# ---------------------------------------------------------------- the code

def hdb3(bits, last=-1, odd=False):
    """Encode bits: a list of +1, -1, 0. `last` is the sign of the mark
    before, `odd` whether an odd number of B marks was sent since the last
    V (KR21.8, KR21.9)."""
    out = []
    i = 0
    n = len(bits)
    while i < n:
        if bits[i]:
            last = -last
            odd = not odd
            out.append(last)
            i += 1
        elif i + 4 <= n and not any(bits[i:i + 4]):
            if odd:                                  # 000V
                out += [0, 0, 0, last]
            else:                                    # B00V
                last = -last
                out += [last, 0, 0, last]
            odd = False
            i += 4
        else:
            out.append(0)
            i += 1
    return out


def unhdb3(sym):
    """Decode +1/-1/0 to bits. Raises Bad for a violation that is not the V
    of 000V or B00V, for four spaces in a row, and for an even number of B
    marks between two V marks."""
    bits = [1 if s else 0 for s in sym]
    last = 0
    marks = None                      # B marks since the last V; None before the first V
    for i, s in enumerate(sym):
        if not s:
            need(i < 3 or any(sym[i - 3:i + 1]), "four spaces in a row at bit %d", i)
            continue
        if s != last:
            last = s
            if marks is not None:
                marks += 1
            continue
        # a violation: V
        need(i >= 3 and not sym[i - 1] and not sym[i - 2],
             "bipolar violation at bit %d is not the V of 000V or B00V", i)
        need(marks is None or marks % 2 == 1,
             "%s B marks between two V marks at bit %d (must be odd)", marks, i)
        bits[i] = bits[i - 3] = 0
        marks = 0
    return bits


# ---------------------------------------------------------------- the wire

Mark = collections.namedtuple("Mark", "rise fall sign")


def pulses(p, n, clk):
    """Marks of a pair of edge lists, from the first moment both lines are
    low; the mark cut off by the end of the recording is dropped."""
    ev = sorted([(c, 0, v) for c, v in p] + [(c, 1, v) for c, v in n])
    lv = [None, None]
    t0 = None
    marks = []
    rise = [None, None]
    i = 0
    while i < len(ev):
        c = ev[i][0]
        was = list(lv)
        while i < len(ev) and ev[i][0] == c:
            lv[ev[i][1]] = ev[i][2]
            i += 1
        if t0 is None:
            if lv == [0, 0]:
                t0 = c
            continue
        need(lv != [1, 1], "TP and TN are both high at cycle %d", c)
        for k in (0, 1):
            if lv[k] and not was[k]:
                rise[k] = c
            elif was[k] and not lv[k]:
                marks.append(Mark(rise[k], c, 1 if k == 0 else -1))
    need(t0 is not None, "TP and TN are never both low")
    need(t0 <= QUIET_S * clk, "TP and TN are both low only from cycle %d (limit %.0f us)",
         t0, QUIET_S * 1e6)
    marks.sort()
    need(marks, "no pulse on TP or TN")
    need(marks[0].rise <= FIRST_S * clk, "the first pulse is at cycle %d (limit %.0f us)",
         marks[0].rise, FIRST_S * 1e6)
    return marks


def slice_(marks, clk):
    """(symbols, bit index of each mark): the unit interval of every mark
    from the distance to the mark before, which must be a whole number of
    unit intervals to within a quarter."""
    ui = clk / RATE
    sym = [marks[0].sign]
    at = [0]
    for a, b in zip(marks, marks[1:]):
        d = (b.rise - a.rise) / ui
        k = int(round(d))
        need(k >= 1 and abs(d - k) <= 0.25,
             "pulses at cycles %d and %d are %.2f unit intervals apart", a.rise, b.rise, d)
        need(k <= 4, "%d spaces in a row after cycle %d", k - 1, a.rise)
        sym += [0] * (k - 1) + [b.sign]
        at.append(at[-1] + k)
    return sym, at


TxFrame = collections.namedtuple("TxFrame", "t a ts1 ts2")     # t: cycle of bit 3; a: None in FAS frames


def byte(bits):
    return functools.reduce(lambda v, b: v * 2 + b, bits, 0)


def deframe(bits, at, marks, clk):
    """The complete frames sent, from the first pulse on, which is bit 1 of
    a frame."""
    ui = clk / RATE
    need(len(bits) >= 2 * FRAME, "only %d bits sent", len(bits))
    first = 0 if tuple(bits[1:8]) == FAS else 1
    where = dict(zip(at, marks))

    def cycle(i):                    # a mark at or before bit i, carried on
        j = i
        while j not in where:
            j -= 1
        return where[j].rise + (i - j) * ui
    out = []
    for f in range(len(bits) // FRAME):
        b = bits[f * FRAME:(f + 1) * FRAME]
        need(b[0] == 1, "frame %d sent: bit 1 is 0", f)
        a = None
        if f % 2 == first:
            need(tuple(b[1:8]) == FAS, "frame %d sent: bits 2 to 8 are %s, not the frame alignment "
                 "signal 0011011", f, "".join(map(str, b[1:8])))
        else:
            need(b[1] == 1, "frame %d sent: bit 2 is 0 in a frame without the alignment signal", f)
            need(all(b[3:8]), "frame %d sent: bits 4 to 8 are %s, not 11111", f,
                 "".join(map(str, b[3:8])))
            a = b[2]
        for ts in range(3, 32):
            need(all(b[8 * ts:8 * ts + 8]), "frame %d sent: time slot %d is 0x%02X, not 0xFF",
                 f, ts, byte(b[8 * ts:8 * ts + 8]))
        out.append(TxFrame(cycle(f * FRAME + 2), a, byte(b[8:16]), byte(b[16:24])))
    return out


def read_wire(p, n, clk, end):
    """(marks, bit indices, frames) of a recording of TP and TN."""
    marks = pulses(p, n, clk)
    sym, at = slice_(marks, clk)
    need(end - marks[-1].rise <= 6 * clk / RATE, "the signal stops at cycle %d of %d",
         marks[-1].rise, end)
    return marks, at, deframe(unhdb3(sym), at, marks, clk)


# ---------------------------------------------------------------- timing

def fit(marks, at):
    """(cycles per bit, deviation of each rise from the best line, cycles)"""
    n = len(at)
    mx = sum(at) / n
    my = sum(m.rise for m in marks) / n
    sxx = sum((x - mx) ** 2 for x in at)
    sxy = sum((x - mx) * (m.rise - my) for x, m in zip(at, marks))
    s = sxy / sxx
    return s, [m.rise - my - s * (x - mx) for x, m in zip(at, marks)]


def biquad(x, b, a):
    y = []
    x1 = x2 = y1 = y2 = 0.0
    for v in x:
        w = b[0] * v + b[1] * x1 + b[2] * x2 - a[0] * y1 - a[1] * y2
        x2, x1, y2, y1 = x1, v, y1, w
        y.append(w)
    return y


def lowpass(x, f=100e3):
    """Third-order Butterworth (60 dB a decade, KR21.7) at the bit rate."""
    k = math.tan(math.pi * f / RATE)
    x = biquad(x, (k / (1 + k), k / (1 + k), 0), ((k - 1) / (k + 1), 0))
    d = 1 + k + k * k
    return biquad(x, (k * k / d, 2 * k * k / d, k * k / d),
                  (2 * (k * k - 1) / d, (1 - k + k * k) / d))


def highpass(x, f=18e3):
    """First order (KR21.7)."""
    k = math.tan(math.pi * f / RATE)
    return biquad(x, (1 / (1 + k), -1 / (1 + k), 0), ((k - 1) / (k + 1), 0))


def jitter(marks, at):
    """(wide, high): peak-to-peak jitter in UI, below 100 kHz and from 18 to
    100 kHz. The deviation in a space is interpolated between marks; the
    filters settle for one frame."""
    s, dev = fit(marks, at)
    x = []
    for (i, j), (u, v) in zip(zip(at, at[1:]), zip(dev, dev[1:])):
        x += [(u + (v - u) * q / (j - i)) / s for q in range(j - i)]
    lo = lowpass(x)
    hi = highpass(lo)
    pp = [max(y[FRAME:]) - min(y[FRAME:]) for y in (lo, hi)]
    return pp[0], pp[1]


def check_timing(marks, at, clk):
    for m in marks:
        w = (m.fall - m.rise) / clk
        need(W_MIN <= w <= W_MAX, "the pulse at cycle %d is %.1f ns wide (219 to 269)",
             m.rise, w * 1e9)
    mean = [0, 0]
    for k, s in enumerate((1, -1)):
        ws = [m.fall - m.rise for m in marks if m.sign == s]
        need(ws, "no %s pulse", "positive" if s > 0 else "negative")
        mean[k] = sum(ws) / len(ws)
    r = mean[0] / mean[1]
    need(RATIO[0] <= r <= RATIO[1], "mean width ratio of positive to negative pulses %.3f", r)
    ppm = (clk / fit(marks, at)[0] / RATE - 1) * 1e6
    need(abs(ppm) <= PPM, "the bit rate is %+.1f ppm from 2048 kbit/s (limit 50)", ppm)
    wide, high = jitter(marks, at)
    need(wide <= JIT_WIDE, "jitter below 100 kHz is %.3f UI peak to peak (limit 1.5)", wide)
    need(high <= JIT_HIGH, "jitter from 18 to 100 kHz is %.3f UI peak to peak (limit 0.2)", high)


# ---------------------------------------------------------------- the far end

def frame_bits(fas_frame, ts1, ts2, others, si=1, a=0, sa=0x1F, bad=None):
    """One received frame. bad: the FAS bit (2 to 8) sent inverted."""
    if fas_frame:
        b = [si] + list(FAS)
        if bad:
            b[bad - 1] ^= 1
    else:
        b = [si, 1, a] + [(sa >> i) & 1 for i in range(4, -1, -1)]
    for v in [ts1, ts2] + list(others):
        b += [(v >> i) & 1 for i in range(7, -1, -1)]
    return b


def simulations(bits, first_bit, fas0):
    """Places where the FAS pattern stands outside time slot 0, or in a
    wrong FAS: [(frame, bit in frame), ...]."""
    out = []
    for i in range(first_bit, len(bits) - 6):
        if bits[i] == 0 and bits[i + 1] == 0 and tuple(bits[i:i + 7]) == FAS:
            f, b = divmod(i, FRAME)
            if not (b == 1 and f % 2 == fas0):
                out.append((f, b))
    return out


class Conn:
    """One stretch of far-end signal: starts at a cycle, in the middle of
    frame 0 at bit `first_bit`, and lasts to the last frame, or `cut` bits
    before it. ppm, width and jitter are the signal's."""

    def __init__(self, clk, start, rng, frames, first_bit=0, fas0=0, busy=False, ones=False,
                 pay=None, bad=(), ppm=0.0, width="nominal", jit=None, cut=0, sim=False):
        self.clk, self.start, self.first_bit, self.fas0 = clk, start, first_bit, fas0
        self.sim, self.cut = sim, cut
        self.pairs = []
        self.good = []                      # None: not a FAS frame; else whether it is right
        bits = []
        for f in range(frames):
            is_fas = f % 2 == fas0
            wrong = is_fas and f in bad
            for _ in range(1000):
                if ones:
                    ts1, ts2 = 0xFF, 0xFF
                elif pay is not None:
                    ts1, ts2 = pay[2 * f % len(pay)], pay[(2 * f + 1) % len(pay)]
                else:
                    ts1, ts2 = rng.randrange(256), rng.randrange(256)
                if sim:
                    ts1 = 0x1B              # x0011011, the FAS, bit 2 = 0
                fill = [rng.choice((0, 0, rng.randrange(256), rng.randrange(256), 0xFF))
                        for _ in range(29)] if busy else [0xFF] * 29
                b = frame_bits(is_fas, ts1, ts2, fill, si=rng.randrange(2) if busy else 1,
                               a=rng.randrange(2) if busy else 0,
                               sa=rng.randrange(32) if busy else 0x1F,
                               bad=rng.choice((3, 4, 5, 6, 7, 8)) if wrong else None)
                tail = bits[-8:]
                extra = [s for s in simulations(tail + b, 0, 0)
                         if s[0] * FRAME + s[1] - len(tail) not in ((1,) if is_fas and not wrong else ())]
                if sim:
                    extra = [s for s in extra if s[0] * FRAME + s[1] - len(tail) != 9]
                if not extra:
                    break
                need(pay is None, "the fixed payload simulates the FAS")
            else:
                raise RuntimeError("no frame without a simulated FAS found")
            bits += b
            self.pairs.append((ts1, ts2))
            self.good.append((not wrong) if is_fas else None)
        self.bits = bits
        sent = bits[first_bit:len(bits) - cut]
        self.ui = clk / RATE / (1 + ppm * 1e-6)
        self.jit = jit
        self.n = len(sent)
        sym = hdb3(sent, last=rng.choice((1, -1)), odd=rng.random() < 0.5)
        half = 0.5 * clk / RATE
        self.lead = next(i for i, s in enumerate(sym) if s)      # the first mark
        self.events = []                    # (cycle, RP, RN)
        for i, s in enumerate(sym):
            if s:
                r = self.t(i)
                r0 = int(round(r))
                f0 = {"nominal": int(round(r + half)),
                      "narrow": r0 + int(math.ceil(W_MIN * clk)),
                      "wide": r0 + int(math.floor(W_MAX * clk))}[width]
                self.events.append((r0, int(s > 0), int(s < 0)))
                self.events.append((f0, 0, 0))

    def t(self, i):
        """Cycle at which bit i of the sent stretch starts."""
        x = 0.0
        if self.jit:
            pp, hz = self.jit
            x = pp / 2 * math.sin(2 * math.pi * hz * i / RATE)
        return self.start + (i + x) * self.ui

    def frame_t(self, f, bit=0):
        return self.t(f * FRAME + bit - self.first_bit)

    @property
    def end(self):
        return self.t(self.n)


class FarEnd:
    """The model on RP and RN."""

    def __init__(self, conns):
        self.conns = conns
        self.ev = [e for c in conns for e in c.events]
        assert all(a[0] < b[0] for a, b in zip(self.ev, self.ev[1:]))
        self.i = 0

    def __call__(self, rig):
        c = rig.cycle
        while self.i < len(self.ev) and self.ev[self.i][0] <= c:
            _, p, n = self.ev[self.i]
            rig.set_ext(RP, p)
            rig.set_ext(RN, n)
            self.i += 1


# What a receiver that follows the task sheet does with the far end's signal.
#   conn   the stretch; lo, hi: the first and last frame its pairs may start
#   t_lo   earliest cycle at which it can be aligned; t_hi: latest for A = 0
#   last   last frame whose pair must come; how: "loss" (frame last + 1, the
#          one with the third wrong FAS, may come too), "cut" (up to
#          CUT_PAIRS pairs may follow: any value, then zeros) or "end"
#   t_loss the cycle before which A stays 0; t_alarm: from which A is 1
Seg = collections.namedtuple("Seg", "conn lo hi t_lo t_hi last how t_loss t_alarm")


def segments(conns):
    out = []
    for c in conns:
        fr = FRAME * c.clk / RATE
        limit = LOCK_SIM if c.sim else LOCK
        nf = len(c.good)
        whole = nf - 1 if c.cut else nf      # frames sent whole
        f = c.fas0
        if f == 0 and c.first_bit > 1:
            f = 2                            # its FAS was not (all) sent
        while True:
            run0 = f                         # find two right FAS in a row
            while f + 2 < whole and not (c.good[f] and c.good[f + 2]):
                f += 2
                run0 = f
            if f + 2 >= whole:
                break
            since = 0 if run0 <= 2 and not any(g is False for g in c.good[:run0]) else run0
            lo = f + 2
            hi = since + limit
            t_lo = c.frame_t(lo, 7)
            t_hi = c.frame_t(max(since, 1), 0) + limit * fr if since else c.start + limit * fr
            f = lo
            wrong = 0
            while f < whole and wrong < 3:
                wrong = 0 if c.good[f] else wrong + 1
                f += 2
            if wrong == 3:
                m = f - 2
                assert m > hi, "a loss inside the time allowed for alignment"
                t = c.frame_t(m, 7)
                out.append(Seg(c, lo, hi, t_lo, t_hi, m - 1, "loss", t, t + ALARM * fr))
                continue
            out.append(Seg(c, lo, hi, t_lo, t_hi, whole - 1, "cut", c.end, c.end + CUT_ALARM * fr))
            break
    return out


def check_pairs(out, segs, clk, end, late=0):
    """The bytes of outbox 1 are the pairs of the frames received in
    alignment. `late`: cycles the host needs on top of OUT_LATE frames."""
    fr = FRAME * clk / RATE
    out = bytes(out)
    at = {0}                                  # how much of out may be used up
    for k, s in enumerate(segs):
        if s.t_lo > end:
            break
        pair = [bytes(p) for p in s.conn.pairs]
        ended = [f for f in range(len(pair)) if s.conn.frame_t(f + 1) <= end]
        due = [f for f in ended if s.conn.frame_t(f + 1) + OUT_LATE * fr + late <= end]
        last_due = min(s.last, due[-1] if due else -1)
        open_end = s.conn.frame_t(s.last + 1) + (CUT_PAIRS + OUT_LATE) * fr + late > end
        nxt = set()
        for a in at:
            for f0 in range(s.lo, min(s.hi, len(pair) - 1) + 1):
                must = b"".join(pair[f0:last_due + 1])
                if out[a:a + len(must)] != must:
                    continue
                e = a + len(must)
                nxt.add(e)
                top = s.last + (1 if s.how == "loss" else 0)
                more = b"".join(pair[max(f0, last_due + 1):top + 1])
                n = 0
                while n < len(more) and out[e:e + n + 1] == more[:n + 1]:
                    n += 1
                    if n % 2 == 0 or open_end:
                        nxt.add(e + n)
                if s.how == "cut" and s.conn.end <= end:
                    base = e + n
                    for g in range(1, 2 * CUT_PAIRS + 1):
                        if base + g > len(out) or g > 2 and out[base + g - 1]:
                            break             # no pulses: every bit after the cut is 0
                        if g % 2 == 0 or open_end:
                            nxt.add(base + g)
        need(nxt, "outbox 1 does not hold the pairs of stretch %d of the received signal: from byte "
             "%s on it reads %s; the frames from %d on carried %s", k, sorted(at)[:4],
             out[min(at):min(at) + 24].hex(" ", 2), s.lo,
             b"".join(pair[s.lo:s.lo + 12]).hex(" ", 2))
        at = nxt
    need(len(out) in at, "outbox 1 holds %d bytes; after the pairs of the received frames it should "
         "stop at one of %s: ... %s", len(out), sorted(at)[-6:], out[-16:].hex(" ", 2))


def check_alarm(frames, segs, end):
    """Bit A of the frames sent: 1 until alignment, 0 while aligned, 1 again
    after a loss, one change in each window the limits leave."""
    wins = []                                 # (from, to, value after)
    for s in segs:
        wins.append((s.t_lo, s.t_hi, 0))
        wins.append((s.t_loss, s.t_alarm, 1))
    a = [(f.t, f.a) for f in frames if f.a is not None]
    val = 1
    edge = 0.0
    for lo, hi, new in wins + [(end, end, None)]:
        for t, v in a:
            if edge < t < lo:
                need(v == val, "bit A is %d at cycle %d; it should be %d there", v, t, val)
        inside = [v for t, v in a if lo <= t <= hi]
        if new is not None:
            need(inside == sorted(inside, reverse=(new == 0)),
                 "bit A changes more than once between cycles %d and %d: %s", lo, hi, inside)
            val = new
        edge = hi


def check_sent(frames, msgs, clk):
    """Time slots 1 and 2 carry the host's messages [(cycle, bytes)] in
    order, with 0xFF around them and never inside one, each from at most
    SEND_LATE frames after it arrived."""
    got = b"".join(bytes((f.ts1, f.ts2)) for f in frames)
    assert all(m[0] != 0xFF for _, m in msgs)
    rx = b"\xff*" + b"\xff*".join(b"(" + re.escape(bytes(m)) + b")" for _, m in msgs) + b"\xff*"
    hit = re.fullmatch(rx, got, re.S)
    need(hit is not None, "time slots 1 and 2 carried %s; the host sent %s", got.hex(" ", 2),
         " | ".join(bytes(m).hex(" ", 2) for _, m in msgs))
    for k, (c, _) in enumerate(msgs):
        t = frames[hit.start(k + 1) // 2].t
        late = (t - max(c, frames[0].t)) / (FRAME * clk / RATE)
        need(late <= SEND_LATE + 0.01, "message %d starts %.1f frames after the host gave it", k, late)


# ---------------------------------------------------------------- scenarios

class Scene:
    """One run: the host's messages [(cycle, bytes)], the first in the inbox
    before the start, the far end's stretches, the length."""

    def __init__(self, clk, frames, msgs, conns):
        self.clk, self.msgs, self.conns = clk, msgs, conns
        self.end = int(frames * FRAME * clk / RATE)
        self.segs = segments(conns)

    def host(self):
        todo = collections.deque(self.msgs[1:])

        def model(rig):
            if todo and rig.cycle >= todo[0][0]:
                for b in todo.popleft()[1]:
                    need(rig.m.host_inbox_push(0, b), "the inbox is still full of bytes the host "
                         "sent long before cycle %d", rig.cycle)
        return model


ZEROS = [0, 0, 0, 0, 0, 0, 1, 0, 0, 0x80, 0, 0x10, 0x08, 0, 0x01, 0x80, 0x11, 0x08, 0x42, 0x21,
         0x84, 0x10, 0xFF, 0x00, 0x0F, 0xF0, 0x00, 0x00, 0x7F, 0xFE, 0x20, 0x04, 0x55, 0xAA]
GROUPS = ("short", "busy", "zeros", "simulated0", "simulated1")


@functools.lru_cache(None)
def scene(name, clk):
    rng = random.Random("e1_hdb3 " + name)
    fr = int(FRAME * clk / RATE)
    rb = lambda n: bytes(rng.randrange(256) for _ in range(n))  # noqa: E731
    if name == "short":           # short messages with idle between; the far end is all ones
        msgs = [(0, rb(1)), (8 * fr, rb(5)), (16 * fr + 999, rb(16)), (30 * fr + 77, rb(2))]
        return Scene(clk, 38, msgs, [Conn(clk, 3000, rng, 45, first_bit=rng.randrange(3, 250))])
    if name == "busy":            # a long message; every slot of the far end in use, +50 ppm
        return Scene(clk, 40, [(0, rb(60))],
                     [Conn(clk, 5 * fr + 123, rng, 45, first_bit=rng.randrange(3, 250), fas0=1,
                           busy=True, ppm=PPM, width="narrow")])
    if name == "zeros":           # zeros and lone ones both ways, -50 ppm
        return Scene(clk, 40, [(0, bytes(ZEROS[:16] + ZEROS)[:52])],
                     [Conn(clk, 500, rng, 45, first_bit=100, pay=ZEROS, ppm=-PPM, width="wide")])
    if name.startswith("simulated"):    # slot 1 carries the FAS pattern in every frame
        k = int(name[-1])
        return Scene(clk, 42, [(0, bytes([0x1B, 0x1B, 0x9B, 0x9B] * 6) + rb(8))],
                     [Conn(clk, 1000, rng, 45, first_bit=5, fas0=k, sim=True)])
    if name.startswith("jitter"):
        pp, hz = {"jitter2k4": (1.5, 2.4e3), "jitter18k": (0.2, 18e3),
                  "jitter100k": (0.2, 100e3)}[name]
        return Scene(clk, 36, [(0, rb(16))],
                     [Conn(clk, 2000, rng, 40, first_bit=77, busy=True, jit=(pp, hz))])
    if name == "wrongfas":
        # right for 16 frames; two wrong FAS; right; one wrong; right; ten
        # wrong (20 frames); right again
        bad = (16, 18, 24, 30, 32, 34, 36, 38, 40, 42, 44, 46, 48)
        return Scene(clk, 68, [(0, rb(16)), (40 * fr, rb(10))],
                     [Conn(clk, 700, rng, 75, bad=bad)])
    if name == "dead":            # the line goes dead for 20 frames, then another phase
        a = Conn(clk, 700, rng, 19, first_bit=9, cut=rng.randrange(20, 230))
        b = Conn(clk, int(a.end) + 20 * fr + 1234, rng, 40, first_bit=177, fas0=1, busy=True)
        return Scene(clk, 62, [(0, rb(16)), (45 * fr, rb(12))], [a, b])
    if name == "rtl":
        return Scene(clk, 22, [(0, b"E1\x00\x00\x00\x00\x10\x01\x80\x00\xff\x1b\x55\x08\x00\x7e")],
                     [Conn(clk, 400, rng, 30, first_bit=30, busy=True)])
    raise KeyError(name)


Rec = collections.namedtuple("Rec", "clk p n out end")


def record(sc, path):
    rig = pj.Rig(path, sc.clk, max_words=MAX_WORDS)
    first = list(sc.msgs[0][1])
    for b in first[:16]:
        assert rig.m.host_inbox_push(0, b)
    rig.send(first[16:])
    rig.add(sc.host())
    rig.add(FarEnd(sc.conns))
    rig.run(cycles=sc.end)
    return Rec(sc.clk, rig.edges(TP), rig.edges(TN), list(rig.out[1]), rig.cycle)


@functools.lru_cache(None)
def fw_run(name, clk):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "the firmware %s does not exist" % path
    return record(scene(name, clk), path)


def check_all(rec, sc, timing=False, late=0):
    marks, at, frames = read_wire(rec.p, rec.n, rec.clk, rec.end)
    check_sent(frames, sc.msgs, rec.clk)
    check_alarm(frames, sc.segs, rec.end)
    check_pairs(rec.out, sc.segs, rec.clk, rec.end, late)
    if timing:
        check_timing(marks, at, rec.clk)


# ---------------------------------------------------------------- broken copies

def flipped(edges, c0, c1):
    """pj.invert on the few edges around [c0, c1): it looks through the whole
    list for every edge, which takes a second on a recording of this length."""
    cs = [c for c, _ in edges]
    i = max(bisect.bisect_left(cs, c0) - 2, 0)
    j = bisect.bisect_right(cs, c1) + 2
    part = pj.invert(edges[i:j], c0, c1)
    part[0] = (edges[i][0], part[0][1])
    return edges[:i] + part + edges[j:]


def broken_wire(rec, sc):
    """[(name, Rec), ...]: copies of a right recording that no device may
    make. Each edit is placed on the recording's own marks and set from the
    limit itself."""
    clk = rec.clk
    ui = clk / RATE
    marks, at, frames = read_wire(rec.p, rec.n, clk, rec.end)
    sym, _ = slice_(marks, clk)
    out = []

    def edit(name, line, c0, c1, base=rec):
        out.append((name, base._replace(**{line: flipped(getattr(base, line), c0, c1)})))
    mid = len(marks) // 2
    # a mark of each kind: an ordinary one, a V
    plain = next(i for i in range(mid, len(marks)) if marks[i].sign != marks[i - 1].sign)
    vio = next(i for i in range(10, len(marks)) if marks[i].sign == marks[i - 1].sign)
    for what, i in (("mark", plain), ("V", vio)):
        m = marks[i]
        line, other = ("p", "n") if m.sign > 0 else ("n", "p")
        edit("%s dropped" % what, line, m.rise, m.fall)
        r = rec._replace(**{line: flipped(getattr(rec, line), m.rise, m.fall)})
        edit("%s of the other sign" % what, other, m.rise, m.fall, r)
    m = marks[plain]
    line, other = ("p", "n") if m.sign > 0 else ("n", "p")
    edit("both lines high", other, m.rise, m.fall)
    long_ = m.rise + int(math.floor(W_MAX * clk)) + 1
    short = m.rise + int(math.ceil(W_MIN * clk)) - 1
    edit("a pulse too long", line, m.fall, long_)
    edit("a pulse too short", line, short, m.fall)
    # the whole signal at 60 ppm off, up and down, whatever its own rate is
    s = fit(marks, at)[0]
    for sign in (1, -1):
        q = clk / RATE / (1 + sign * 60e-6) / s
        out.append(("%+d ppm" % (60 * sign), remake(rec, marks, [m.rise * q for m in marks])))
    # every positive pulse at the lower width limit, every negative at the upper
    e = {"p": [], "n": []}
    for k, w in (("p", math.ceil(W_MIN * clk)), ("n", math.floor(W_MAX * clk))):
        src = getattr(rec, k)
        e[k] = [x for x in src if x[0] < marks[0].rise]
        for m in marks:
            if (m.sign > 0) == (k == "p"):
                e[k] += [(m.rise, 1), (m.rise + w, 0)]
    out.append(("width ratio", rec._replace(**e)))
    # jitter of 0.6 UI peak to peak at 45 kHz on top: at least 0.3 is left
    # in the band, whatever 0.2 the device has of its own
    out.append(("jitter", remake(rec, marks, [m.rise + 0.3 * ui * math.sin(
        2 * math.pi * 45e3 * i / RATE) for m, i in zip(marks, at)])))
    return out


def remake(rec, marks, rises):
    """The recording with every mark moved to a new place, its width kept."""
    q = int(min(QUIET_S * rec.clk, rises[0]) / 2)
    e = {1: [(0, 1), (q, 0)], -1: [(0, 1), (q, 0)]}
    for m, r in zip(marks, rises):
        r = int(round(r))
        e[m.sign] += [(r, 1), (r + m.fall - m.rise, 0)]
    return rec._replace(p=e[1], n=e[-1], end=int(round(rises[-1])) + 20)


def recode(rec, change):
    """The recording with its bits changed by change(bits) and coded again,
    on the same time grid."""
    marks, at, _ = read_wire(rec.p, rec.n, rec.clk, rec.end)
    bits = unhdb3(slice_(marks, rec.clk)[0])
    change(bits)
    sym = hdb3(bits, last=-marks[0].sign)
    grid = dict(zip(at, marks))
    ui = rec.clk / RATE
    new = []
    base = 0
    for i, s in enumerate(sym):
        if i in grid:
            base = i
        if s:
            r = grid[base].rise + int(round((i - base) * ui))
            new.append(Mark(r, r + 14 * rec.clk // 60_000_000 + 1, s))
    q = int(min(QUIET_S * rec.clk, new[0].rise) / 2)
    e = {1: [(0, 1), (q, 0)], -1: [(0, 1), (q, 0)]}
    for m in new:
        e[m.sign] += [(m.rise, 1), (m.fall, 0)]
    return rec._replace(p=e[1], n=e[-1])


def broken_content(rec, sc):
    """Copies whose line code is right and whose content is not, and copies
    of the outbox with a byte changed, lost, or twice."""
    marks, at, frames = read_wire(rec.p, rec.n, rec.clk, rec.end)
    out = []
    first = 0 if frames[0].a is None else 1
    aligned = next(i for i, f in enumerate(frames) if f.a == 0)

    def flip(f, bit):
        def change(b):
            b[f * FRAME + bit - 1] ^= 1
        return change
    # frames[aligned + 2] is well inside the aligned time or in its window's end
    seg = sc.segs[0]
    inside = next(i for i, f in enumerate(frames) if f.a is not None and f.t > seg.t_hi)
    early = next(i for i, f in enumerate(frames) if f.a == 1)
    out.append(("A = 1 while aligned", recode(rec, flip(inside, 3))))
    out.append(("A = 0 before alignment", recode(rec, flip(early, 3))))
    out.append(("a FAS bit", recode(rec, flip(first + 6 + 1, 5))))
    out.append(("bit 2", recode(rec, flip(inside, 2))))
    out.append(("bit 1", recode(rec, flip(inside, 1))))
    out.append(("time slot 31", recode(rec, flip(aligned, 256))))
    pay = b"".join(bytes((f.ts1, f.ts2)) for f in frames)
    k = pay.index(bytes(sc.msgs[0][1]))
    out.append(("a payload bit", recode(rec, flip(k // 2 + 1, 9 + 8 * (k % 2)))))
    n = 2 * (len(rec.out) // 4)
    o = rec.out
    out.append(("a received byte changed", rec._replace(out=o[:n] + [o[n] ^ 0x10] + o[n + 1:])))
    out.append(("a received pair lost", rec._replace(out=o[:n] + o[n + 2:])))
    out.append(("a received pair twice", rec._replace(out=o[:n] + o[n - 2:])))
    out.append(("a received byte lost", rec._replace(out=o[:n] + o[n + 1:])))
    return out


def must_fail(copies, sc, late=0):
    for name, r in copies:
        with pytest.raises(Bad):
            check_all(r, sc, timing=True, late=late)
            pytest.fail("the broken copy '%s' passes" % name)


# ---------------------------------------------------------------- the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_e1_hdb3_fits(clk_hz):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "the firmware %s does not exist" % path
    _, _, words = pj.assemble(path, clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, bad


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("group", GROUPS)
def test_e1_hdb3_decodes(group, clk_hz):
    check_all(fw_run(group, clk_hz), scene(group, clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("group", ("jitter2k4", "jitter18k", "jitter100k"))
def test_e1_hdb3_jitter_tolerance(group, clk_hz):
    check_all(fw_run(group, clk_hz), scene(group, clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_e1_hdb3_timing(clk_hz):
    rec = fw_run("short", clk_hz)
    marks, at, _ = read_wire(rec.p, rec.n, rec.clk, rec.end)
    check_timing(marks, at, clk_hz)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("group", ("wrongfas", "dead"))
def test_e1_hdb3_errors(group, clk_hz):
    check_all(fw_run(group, clk_hz), scene(group, clk_hz))


def test_e1_hdb3_broken():
    rec, sc = fw_run("short", pj.CLOCKS[0]), scene("short", pj.CLOCKS[0])
    check_all(rec, sc, timing=True)
    must_fail(broken_wire(rec, sc) + broken_content(rec, sc), sc)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """22 frames: the host's 16 bytes out, a busy far end in, both checked."""
    sc = scene("rtl", clk_hz)

    def check(rig):
        rec = Rec(rig.clk_hz, rig.edges(TP), rig.edges(TN), list(rig.out[1]), sc.end)
        check_all(rec, sc, timing=True, late=4500)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(sc.msgs[0][1]),
                models=[FarEnd(sc.conns)], cycles=sc.end, max_words=rtl_words(),
                drain=True, pins={"tp": TP, "tn": TN, "rp": RP, "rn": RN}, check=check)


def rtl_words():
    """256 when the firmware as it stands fits a 256-word tile, else 512."""
    try:
        pj.assemble(pj.fw_path(FW), pj.CLOCKS[0])
        return 256
    except Exception:                 # no file yet, or past word 255
        return MAX_WORDS


def test_e1_hdb3_rtl_case():
    case = rtl_case()
    assert os.path.exists(pj.fw_path(case["fw"])), "the firmware %s does not exist" % pj.fw_path(case["fw"])
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                 max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


# ---------------------------------------------------------------- self-checks

Dev = collections.namedtuple("Dev", "name ppm wp wn start quiet wobble lock alarm deliver")
# ppm of the bit rate; widths in ns of positive and negative pulses; cycle of
# the first pulse and of both lines low, as fractions of their limits; wobble
# (UI, Hz) of the edges; how late in its window it aligns, raises A and stops
# delivering (0 earliest, 1 latest)
DEVICES = (
    Dev("middle", 0, 244, 244, 0.5, 0.5, (0, 1), 0.5, 0.5, 0.5),
    Dev("low end", -49, 219, 219, 0.02, 0.0, (0, 1), 0, 0, 0),
    Dev("high end", 49, 269, 269, 0.99, 0.99, (0, 1), 1, 1, 1),
    Dev("ratio low", 0, 233.4, 244, 0.5, 0.5, (0, 1), 0, 1, 1),
    Dev("ratio high", 0, 244, 233.4, 0.5, 0.5, (0, 1), 1, 0, 0),
    Dev("jitter high", 0, 244, 244, 0.3, 0.5, (0.17, 45e3), 0.5, 1, 0),
    Dev("jitter slow", 0, 244, 244, 0.3, 0.5, (1.3, 1e3), 1, 0.5, 1),
)


def device(d, sc):
    """A recording of a device that does what the task sheet asks, at the
    place `d` in every limit."""
    clk = sc.clk
    ui = clk / RATE / (1 + d.ppm * 1e-6)
    fr = FRAME * clk / RATE
    t0 = max(int(d.start * FIRST_S * clk), 40)
    q = int(min(d.quiet * QUIET_S * clk, t0 - 10))
    nf = int((sc.end - t0) / (FRAME * ui)) + 2
    # receive side: when A is 0, and the pairs
    out = []
    zero = []
    for s in sc.segs:
        f0 = s.lo + int(d.lock * (min(s.hi, len(s.conn.pairs) - 1) - s.lo))
        down = s.t_lo + d.lock * (s.t_hi - s.t_lo)
        up = s.t_loss + d.alarm * (s.t_alarm - s.t_loss)
        zero.append((down, up))
        for f in range(f0, len(s.conn.pairs)):
            if f > s.last + (1 if s.how == "loss" and d.deliver >= 0.5 else 0):
                break
            if s.conn.frame_t(f + 1) + d.deliver * OUT_LATE * fr <= sc.end:
                out += s.conn.pairs[f]
        if s.how == "cut" and s.conn.end + d.deliver * CUT_ALARM * fr < sc.end:
            out += ([0xA5, 0x5A] + [0] * (2 * CUT_PAIRS))[:2 * int(d.deliver * CUT_PAIRS)]
    # send side
    todo = [(c, list(m)) for c, m in sc.msgs]
    bits = []
    for f in range(nf):
        t = t0 + f * FRAME * ui
        a = 0 if any(lo <= t and t + 3 * ui <= hi for lo, hi in zero) else 1
        pair = []
        for _ in range(2):
            while todo and not todo[0][1]:
                todo.pop(0)
            pair.append(todo[0][1].pop(0) if todo and (
                todo[0][0] <= t - ui * 40 - d.deliver * 1.8 * fr
                or todo[0][0] == 0 and f >= int(3 * d.deliver)) else 0xFF)
        bits += frame_bits(f % 2 == 0, pair[0], pair[1], [0xFF] * 29, a=a)
    e = {1: [(0, 1), (q, 0)] if q else [(0, 0)], -1: [(0, 1), (q, 0)] if q else [(0, 0)]}
    pp, hz = d.wobble
    owe = {1: 0.0, -1: 0.0}           # widths are whole cycles, right on average
    for i, s in enumerate(hdb3(bits)):
        if s:
            r = int(round(t0 + (i + pp / 2 * math.sin(2 * math.pi * hz * i / RATE)) * ui))
            want = (d.wp if s > 0 else d.wn) * 1e-9 * clk + owe[s]
            w = min(max(int(round(want)), math.ceil(W_MIN * clk)), math.floor(W_MAX * clk))
            owe[s] = 0.0 if d.wp == d.wn else want - w
            e[s] += [(c, v) for c, v in ((r, 1), (r + w, 0)) if c < sc.end]
    return Rec(clk, e[1], e[-1], out, sc.end)


def test_e1_hdb3_selfcheck_vectors():
    """G.703 prints the rule and no example. The rule's four cases written
    out by hand, encoder and decoder, then every string of 12 bits and long
    random ones, against the properties the rule states."""
    def sym(s):
        return [{"+": 1, "-": -1, "0": 0}[c] for c in s]
    for bits, last, odd, want in (
            ("0000", -1, True, "000-"),                  # odd number of B since V: 000V
            ("0000", -1, False, "+00+"),                 # even: B00V
            ("1010000", -1, False, "+0-+00+"),           # two ones: B00V
            ("10000", -1, False, "+000+"),               # one: 000V
            ("100000000", -1, False, "+000+-00-"),       # V alternate: + then -
            ("1000010000", -1, False, "+000+-000-"),
            ("0001", -1, False, "000+")):
        b = [int(c) for c in bits]
        assert hdb3(b, last, odd) == sym(want), (bits, want)
    # the task sheet's worked example
    b = frame_bits(True, 0x00, 0x00, [0xFF] * 29)[:28]
    assert hdb3(b) == sym("+00-+0-+" "000+-00-" "+00+-00-" "+-+-")
    assert byte(frame_bits(True, 0, 0, [])[:8]) == 0x9B
    assert byte(frame_bits(False, 0, 0, [])[:8]) == 0xDF
    assert byte(frame_bits(False, 0, 0, [], a=1)[:8]) == 0xFF
    rng = random.Random(7)
    cases = [[(v >> i) & 1 for i in range(12)] for v in range(4096)]
    cases += [[int(rng.random() < p) for _ in range(3000)] for p in (0.05, 0.2, 0.5, 0.9)]
    for b in cases:
        b = [1, 1] + b + [1]
        s = hdb3(b)
        assert unhdb3(s) == b
        vs = [s[i] for i in range(len(s)) if s[i] and s[i] == next(
            (x for x in reversed(s[:i]) if x), 0)]
        assert all(x == -y for x, y in zip(vs, vs[1:])), "V marks do not alternate"
        assert abs(sum(s)) <= 2
    # what the decoder must refuse
    for bad in ("+0+", "++", "+-0000+", "+000++00+", "+000+000+", "+000+-+00+"):
        with pytest.raises(Bad):
            unhdb3(sym(bad))


SCENES = GROUPS + ("jitter2k4", "jitter18k", "jitter100k", "wrongfas", "dead", "rtl")


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_e1_hdb3_selfcheck_model(clk_hz):
    """Right devices at both ends and in the middle of every limit pass."""
    for name in SCENES:
        sc = scene(name, clk_hz)
        for d in DEVICES:
            late = 4500 if name == "rtl" else 0
            try:
                check_all(device(d, sc), sc, timing=True, late=late)
            except Bad as e:
                raise AssertionError("%s, device '%s': %s" % (name, d.name, e))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("dev", DEVICES, ids=lambda d: d.name.replace(" ", "_"))
def test_e1_hdb3_selfcheck_model_broken(dev, clk_hz):
    sc = scene("short", clk_hz)
    rec = device(dev, sc)
    must_fail(broken_wire(rec, sc) + broken_content(rec, sc), sc)


def wrong_segs(sc):
    """[(name, segments)] of receivers that break a rule of the task sheet."""
    fr = FRAME * sc.clk / RATE
    s0, s1 = sc.segs
    never = sc.end * 2
    out = [("never raises A again", [s0._replace(t_loss=never, t_alarm=never), s1]),
           ("raises A too late", [s0._replace(t_loss=s0.t_alarm + 3 * fr, t_alarm=s0.t_alarm + 3 * fr), s1]),
           ("raises A with no cause", [s0._replace(t_loss=s0.t_loss - 3 * fr, t_alarm=s0.t_loss - 3 * fr), s1]),
           ("aligns before the second FAS", [s0, s1._replace(t_lo=s1.t_lo - 3 * fr, t_hi=s1.t_lo - 3 * fr)]),
           ("clears A too late", [s0, s1._replace(t_lo=s1.t_hi + 3 * fr, t_hi=s1.t_hi + 3 * fr)]),
           ("never aligns again", [s0]),
           ("first pairs too late", [s0, s1._replace(lo=s1.hi + 2, hi=s1.hi + 2)]),
           ("first pairs too early", [s0, s1._replace(lo=s1.lo - 2, hi=s1.lo - 2)])]
    if s0.how == "loss":
        c = s0.conn
        out += [("delivers after the loss", [s0._replace(last=s0.last + 3), s1]),
                ("gives up after two wrong FAS",
                 [s0._replace(last=17, t_loss=c.frame_t(18, 7), t_alarm=c.frame_t(18, 7)),
                  s0._replace(lo=22, hi=22, t_lo=c.frame_t(22, 7), t_hi=c.frame_t(22, 7)), s1])]
    return out


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("group", ("wrongfas", "dead"))
def test_e1_hdb3_selfcheck_model_errors(group, clk_hz):
    """A receiver that breaks one rule about alignment and alarm fails, at
    every place in the other limits."""
    sc = scene(group, clk_hz)
    for name, segs in wrong_segs(sc):
        for d in DEVICES[:3]:
            liar = Scene(sc.clk, 1, sc.msgs, [])
            liar.end, liar.segs = sc.end, segs
            with pytest.raises(Bad):
                check_all(device(d, liar), sc)
                pytest.fail("'%s' passes (%s)" % (name, d.name))


def align(bits, start, restart):
    """The first bit of the frame in which G.706 4.1.2 recovers alignment.
    restart: where the search goes on after a failure, in bits past the
    simulated FAS's place."""
    i = start
    while i + 2 * FRAME + 7 <= len(bits):
        if tuple(bits[i:i + 7]) == FAS:
            if bits[i + FRAME] == 1 and tuple(bits[i + 2 * FRAME:i + 2 * FRAME + 7]) == FAS:
                return i + 2 * FRAME - 1
            i += restart
        else:
            i += 1
    return None


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_e1_hdb3_selfcheck_farend(clk_hz):
    """The far end's own signal, read back from RP and RN with the judge's
    decoder: right code, the frames meant, the FAS simulated only where the
    task sheet says; and G.706's search, from every bit of the first two
    frames, aligns to the true frame inside LOCK or LOCK_SIM with four frames
    to spare for bit A."""
    for name in SCENES:
        for c in scene(name, clk_hz).conns:
            p = [(0, 0)]
            n = [(0, 0)]
            for t, a, b in c.events:
                p.append((t, a))
                n.append((t, b))
            marks = [m for e, s in ((p, 1), (n, -1))
                     for m in (Mark(a[0], b[0], s) for a, b in zip(e, e[1:]) if a[1] and not b[1])]
            marks.sort()
            sym, _ = slice_(marks, clk_hz)
            bits = unhdb3(sym)
            sent = c.bits[c.first_bit:len(c.bits) - c.cut]
            assert len(sent) - 4 <= c.lead + len(bits) <= len(sent)
            # the first V has no mark before it to be told by
            assert bits[8:] == sent[c.lead + 8:c.lead + len(bits)], name
            sims = simulations(c.bits, 0, c.fas0)
            assert all(b == 9 for _, b in sims) if c.sim else not sims, (name, sims[:3])
            limit = (LOCK_SIM if c.sim else LOCK) - 4
            if name in ("wrongfas", "dead"):
                continue
            for s in range(2 * FRAME):
                got = align(c.bits, s, 2 * FRAME + 1)
                assert got is not None and got % FRAME == 0 and got // FRAME % 2 == c.fas0
                assert got - s <= limit * FRAME, (name, s, got)


def test_e1_hdb3_selfcheck_jitter():
    """The jitter filters: sinusoids inside and outside the band, and the
    bound the task sheet gives (edges within 0.06 UI of an even grid)."""
    n = 40 * FRAME
    ui = 60e6 / RATE

    def meas(pp, hz):
        at = list(range(0, n))
        marks = [Mark((i + pp / 2 * math.sin(2 * math.pi * hz * i / RATE)) * ui, 0, 1) for i in at]
        return jitter(marks, at)
    w, h = meas(1.0, 45e3)
    assert 0.95 < w < 1.01 and 0.90 < h < 0.95
    w, h = meas(1.0, 18e3)
    assert 0.68 < h < 0.73
    w, h = meas(1.0, 1e3)
    assert 0.95 < w < 1.2 and h < 0.07
    w, h = meas(1.0, 400e3)
    assert w < 0.03 and h < 0.03
    imp = [1.0] + [0.0] * 20000
    l1 = sum(abs(v) for v in highpass(lowpass(imp)))
    assert 1.4 < l1 and 2 * 0.06 * l1 <= JIT_HIGH, l1


def test_e1_hdb3_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for name in ("short", "rtl"):
        sc = scene(name, pj.CLOCKS[0])
        with pytest.raises(Bad):
            check_all(record(sc, str(null)), sc)
    # and the far end's pulses do reach the two input pads as meant
    sc = scene("short", pj.CLOCKS[1])
    rig = pj.Rig(str(null), sc.clk)
    rig.add(FarEnd(sc.conns))
    rig.run(cycles=20000)
    ev = [e for e in sc.conns[0].events if e[0] < 20000]
    for pin, k in ((RP, 1), (RN, 2)):
        want = [(0, 0)]
        for e in ev:
            if e[k] != want[-1][1]:
                want.append((e[0], e[k]))
        got = rig.edges(pin)
        assert len(got) == len(want) and all(g[1] == w[1] and 0 <= g[0] - w[0] <= 1
                                             for g, w in zip(got, want))
