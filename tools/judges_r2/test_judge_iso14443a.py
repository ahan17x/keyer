"""Hidden judge, round 2 no. 22: `iso14443a`, the card (PICC) side of ISO/IEC
14443 Type A at fc/128, baseband (TASK.md; facts.md has the sources).

Keyer is the card. RX (ui3) is the demodulated carrier envelope: 1 carrier,
0 pause (modified Miller, reader to card). LM (uo5) switches the load: 1
loaded (Manchester on an fc/16 subcarrier, card to reader). `Pcd` plays the
reader on the pins from a script. Everything judged is read back from the
recorded edges: `decode_pcd` and `decode_picc` are written from the standard,
and `Card` is the standard's state diagram (14443-3:2001 figure 6), run on
the frames decoded from RX. No sigrok decoder reads the card's direction;
sigrok's `miller` decoder cross-checks the reader's waveform of this file.
"""

import bisect
import functools
import math
import os
import random
import sys

import pytest

for _d in (os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),):
    if os.path.exists(os.path.join(_d, "proto_judge.py")):
        sys.path.insert(0, _d)
import proto_judge as pj  # noqa: E402

FW = "round2/iso14443a.s"
MAX_WORDS = 512
RX, LM = 11, 21                 # ui3, uo5
FC = 13_560_000                 # Hz, KR22.1
FC_TOL = 7_000                  # Hz, KR22.1
FDT_TOL_NS = 400.0              # KR22.9: 0 to +0,4 us
EDGE_TOL_FC = 2.0               # TASK R3: 2/fc, this judge's figure
N_MIN, N_MAX = 9, 16            # KR22.8; the upper end is this judge's
FIELD_NS = 10_000               # the field comes on
READY_NS = 100_000              # the first command, after that
SILENT_NS = 200_000             # reader waits this long for an answer
HALT_NS = 1_200_000             # ... after HLTA (the source: 1 ms), KR22.18
ATQA = (0x01, 0x00)
SAK = 0x00


class Bad(AssertionError):
    """What the wire or the outbox shows is wrong."""


def need(ok, msg, *a):
    if not ok:
        raise Bad(msg % a if a else msg)


# ------------------------------------------------- bytes, parity, CRC, frames

def lsb(v, n=8):
    return [(v >> i) & 1 for i in range(n)]


def val(bits):
    return sum(b << i for i, b in enumerate(bits))


def odd(bits):
    return 1 ^ (sum(bits) & 1)


def crc_a(data):
    """x^16 + x^12 + x^5 + 1, initial 6363, not inverted, LSB first (KR22.13);
    returned as the two bytes in the order sent."""
    c = 0x6363
    for b in data:
        for i in range(8):
            f = (c ^ (b >> i)) & 1
            c = (c >> 1) ^ (0x8408 if f else 0)
    return [c & 0xFF, c >> 8]


def std(data, crc=True):
    """Standard frame: each byte LSB first and odd parity (KR22.11)."""
    data = list(data) + (crc_a(data) if crc else [])
    out = []
    for b in data:
        out += lsb(b) + [odd(lsb(b))]
    return out


def short(v):
    return lsb(v, 7)


def cl1(uid):
    return list(uid) + [functools.reduce(lambda a, b: a ^ b, uid)]


def nvb(nbits):
    return ((2 + nbits // 8) << 4) | (nbits % 8)


def anticoll(cl, nbits, sel=0x93):
    """Part 1 of the split frame: SEL, NVB and nbits (0..39) of UID CL1. A
    whole last byte has its parity bit, a split one none (KR22.12)."""
    full, part = divmod(nbits, 8)
    return std([sel, nvb(nbits)] + cl[:full], crc=False) + (lsb(cl[full])[:part] if part else [])


def anticoll_answer(cl, nbits):
    """Part 2; None is the parity bit of the split byte, which the reader
    ignores (KR22.12)."""
    full, part = divmod(nbits, 8)
    head = lsb(cl[full])[part:] + [None] if part else []
    return head + std(cl[full + (1 if part else 0):], crc=False)


def select(cl):
    return std([0x93, 0x70] + cl)


HLTA = std([0x50, 0x00])
REQA, WUPA = short(0x26), short(0x52)


# ------------------------------------------------------- reader to card (RX)

def pause_slots(bits):
    """Half-bit indices (64/fc) at which a pause starts, S = bit 0 (KR22.4,
    KR22.5): X at 2k + 1, Z at 2k, Y none. End of communication is a logic 0
    and a Y."""
    out = [0]
    prev = 0                        # S counts as a 0: "first bit after S is 0" is Z
    for k, b in enumerate(list(bits) + [0], start=1):
        if b:
            out.append(2 * k + 1)
        elif prev == 0:
            out.append(2 * k)
        prev = b
    return out


def decode_pcd(edges, clk_hz):
    """Frames on RX from its edges alone: [dict(bits, start, end, last)], start
    the first pause's fall, end the last pause's rise, last the last data
    bit."""
    half = 64.0 * clk_hz / FC
    us = clk_hz / 1e6
    pauses = []
    for (c0, v0), (c1, _) in zip(edges, edges[1:]):
        if v0 == 0 and c0 > 0:
            need(1.9 * us <= c1 - c0 <= 3.1 * us, "RX: pause of %d cycles at %d", c1 - c0, c0)
            pauses.append((c0, c1))
    groups = []
    for p in pauses:
        if groups and p[0] - groups[-1][-1][0] < 4.5 * half:
            groups[-1].append(p)
        else:
            groups.append([p])
    frames = []
    for g in groups:
        slots = {0}
        s = 0
        for a, b in zip(g, g[1:]):
            d = (b[0] - a[0]) / half
            need(abs(d - round(d)) < 0.2 and round(d) >= 2, "RX: pauses %.2f half bits apart at %d",
                 d, b[0])
            s += int(round(d))
            slots.add(s)
        # The last pause is the X of a last bit 1, or the Z of the end's logic 0.
        nbits = (s - 1) // 2 if s & 1 else s // 2 - 1
        bits, prev = [], 0
        for k in range(1, nbits + 2):
            x, z = (2 * k + 1) in slots, 2 * k in slots
            need(not (x and z), "RX: two pauses in one bit at %d", g[0][0])
            b = 1 if x else 0
            if not x:
                need(z == (prev == 0), "RX: wrong sequence for a 0 at %d", g[0][0])
            bits.append(b)
            prev = b
        need(nbits >= 1 and bits[-1] == 0, "RX: no frame at %d", g[0][0])
        bits = bits[:-1]
        frames.append(dict(bits=bits, start=g[0][0], end=g[-1][1], last=bits[-1]))
    return frames


# ------------------------------------------------------- card to reader (LM)

def decode_picc(edges, clk_hz):
    """Frames on LM from its edges alone: [dict(bits, t0, end, marks)]. A bit is
    8 subcarrier periods; loaded pulses in the first four are a 1 (D), in the
    last four a 0 (E), none is the end (F) (KR22.6, KR22.7). marks is
    [(cycle, place in 1/fc)] of every edge."""
    sub = 16.0 * clk_hz / FC
    need(edges[0] == (0, 0), "LM is not low from reset")
    need(edges[-1][1] == 0, "LM is left high from cycle %d", edges[-1][0])
    pulses = [(a[0], b[0]) for a, b in zip(edges, edges[1:]) if a[1] == 1]
    groups = []
    for p in pulses:
        if groups and p[0] - groups[-1][-1][0] < 13 * sub:      # at most 9 inside a frame
            groups[-1].append(p)
        else:
            groups.append([p])
    frames = []
    for g in groups:
        t0 = g[0][0]
        slot, slots, marks = 0, [0], []
        for i, (r, f) in enumerate(g):
            if i:
                d = (r - g[i - 1][0]) / sub
                need(abs(d - round(d)) < 0.35 and round(d) >= 1,
                     "LM: subcarrier pulses %.2f periods apart at cycle %d", d, r)
                slot += int(round(d))
                slots.append(slot)
            need(f - r < 0.95 * sub, "LM: loaded for %d cycles at cycle %d", f - r, r)
            marks += [(r, 16 * slot), (f, 16 * slot + 8)]
        have = set(slots)
        bits = []
        for k in range(slot // 8 + 1):
            first = sum((8 * k + i) in have for i in range(4))
            second = sum((8 * k + 4 + i) in have for i in range(4))
            need((first, second) in ((4, 0), (0, 4)),
                 "LM: bit %d of the frame at cycle %d has %d + %d subcarrier periods, not 4 + 0 or 0 + 4",
                 k, t0, first, second)
            bits.append(1 if first else 0)
        need(bits[0] == 1, "LM: the frame at cycle %d does not begin with sequence D", t0)
        frames.append(dict(bits=bits[1:], t0=t0, end=g[-1][1], marks=marks))
    return frames


# --------------------------------------------------- the card by the standard

class Card:
    """14443-3:2001 figure 6 for a single size UID (KR22.14 to KR22.18), with
    TASK's host records."""

    def __init__(self, uid, replies):
        self.cl = cl1(uid)
        self.replies = [list(r) for r in replies]
        self.state, self.star = "IDLE", False
        self.out = []

    def _drop(self):
        self.state = "HALT" if self.star else "IDLE"

    def frame(self, bits):
        """(answer bits or None, whether n is fixed at 9)."""
        st = self.state
        n = len(bits)
        if st in ("IDLE", "HALT"):
            if n == 7 and (val(bits) == 0x52 or (val(bits) == 0x26 and st == "IDLE")):
                self.star = st == "HALT"
                self.state = "READY"
                return std(ATQA, crc=False), True
            return None, True
        full = [bits[i:i + 9] for i in range(0, n - n % 9, 9)]
        data = [val(b[:8]) for b in full]
        parity = all(b[8] == odd(b[:8]) for b in full)
        if st == "READY":
            if parity and len(data) >= 2 and data[0] == 0x93:
                if data[1] == 0x70 and n == 81 and data[2:7] == self.cl and data[7:] == crc_a(data[:7]):
                    self.state = "ACTIVE"
                    return std([SAK]), True
                k = 8 * (len(data) - 2) + n % 9
                if k < 40 and data[1] == nvb(k):
                    if data[2:] + [val(bits[n - n % 9:])] == \
                            self.cl[:k // 8] + [self.cl[k // 8] & ((1 << (k % 8)) - 1)]:
                        return anticoll_answer(self.cl, k), True
            self._drop()
            return None, True
        for b in data:                                          # ACTIVE
            self.out += [0x01, b]
        if not (parity and n % 9 == 0 and len(data) >= 3 and data[-2:] == crc_a(data[:-2])):
            self.out += [0x02, 0x01]
            self._drop()
            return None, False
        if data[0] == 0x50:
            self.out += [0x02, 0x02]
            self.state = "HALT"
            return None, False
        self.out += [0x02, 0x00]
        return std(self.replies.pop(0)), False


# ------------------------------------------------------------- the reader

class Pcd:
    """The reader on the pins, a model for Rig.models. steps: [(bits, answer
    expected)]; the second item is only used by the judge. gaps: extra time in
    1/fc over the least delay after an answer (KR22.10), taken in turn."""

    def __init__(self, steps, clk_hz, fc=FC, pause_ns=2500.0, gaps=(0,)):
        self.steps, self.clk, self.fc = steps, clk_hz, fc
        self.per = clk_hz / float(fc)
        self.width = pause_ns * clk_hz / 1e9
        self.gaps = gaps
        self.i = 0
        self.plan = None                    # [(cycle, level)] of the frame being sent
        self.field = self._cyc(FIELD_NS)
        self.next = self.field + self._cyc(READY_NS)
        self.wait_from = None
        self.high = None
        self.start = None
        self.level = 0
        self.done = False

    def _cyc(self, ns):
        return int(math.ceil(ns * self.clk / 1e9))

    def _load(self, c):
        bits = self.steps[self.i][0]
        self.plan = []
        for s in pause_slots(bits):
            t = c + s * 64 * self.per
            self.plan += [(int(round(t)), 0), (int(round(t + self.width)), 1)]
        self.start = c
        self.plan.reverse()

    def __call__(self, rig):
        c = rig.cycle
        if self.done:
            return
        if self.plan:
            while self.plan and c >= self.plan[-1][0]:
                rig.set_ext(RX, self.plan.pop()[1])
            if not self.plan:
                self.wait_from, self.high = c, None
                self.i += 1
            return
        if self.wait_from is None:
            if self.level == 0:
                self.level = 1 if c >= self.field else 0
                rig.set_ext(RX, self.level)
            if c >= self.next:
                self._load(c)
                self(rig)
            return
        if rig.level(LM):
            self.high = c
            return
        prev = self.steps[self.i - 1][0]
        if self.high is not None:
            t = self.high + 1 + (1172 + self.gaps[self.i % len(self.gaps)]) * self.per
        else:
            t = self.wait_from + self._cyc(HALT_NS if prev == HLTA else SILENT_NS)
        if len(prev) == 7:                      # KR22.10: 7000/fc between request starts
            t = max(t, self.start + 7010 * self.per)
        if c >= t:
            if self.i == len(self.steps):
                self.done = True
            else:
                self._load(int(math.ceil(t)) if c < t else c)
                self(rig)

    def bound(self, replies):
        """Cycles that any allowed run stays under."""
        fc = 0.0
        for bits, _ in self.steps:
            fc += 128 * (len(bits) + 3) + max(7010, (SILENT_NS if bits != HLTA else HALT_NS) * 0.01356)
            fc += 128 * (N_MAX + 50) + 1172 + max(self.gaps)
        fc += sum(128 * 9 * (len(r) + 2) for r in replies)
        return int((FIELD_NS + READY_NS) * self.clk / 1e9 + fc * self.per * 1.01) + 20_000


# ---------------------------------------------------------------- the runs

def uid_of(rng):
    """A single size UID by table 10: uid0 '08' or 'x0' to 'x7' (KR22.17)."""
    u0 = rng.choice([0x08, rng.randrange(16) << 4 | rng.randrange(8)])
    return [u0] + [rng.randrange(256) for _ in range(3)]


def payload(rng, n):
    """Random bytes; the first is not one TASK keeps for commands."""
    while True:
        p = [rng.randrange(256) for _ in range(n)]
        if p[0] not in (0x50, 0x93, 0x95, 0x97):
            return p


def flip(bits, *at):
    return [b ^ (i in at) for i, b in enumerate(bits)]


def other(uid):
    return [uid[0], uid[1] ^ 0x10, uid[2], uid[3]]


def script(name):
    """(uid, steps, replies, reader parameters). Each step's second item is the
    answer figure 6 calls for, written down by hand; `Card` must agree."""
    rng = random.Random("iso14443a " + name)
    uid = uid_of(rng)
    cl = cl1(uid)
    st, rep = [], []

    def ex(n, m, data=None, reply=None):
        st.append((std(data or payload(rng, n)), True))
        rep.append(reply or [rng.randrange(256) for _ in range(m)])

    def on(cmd=REQA):
        st.append((cmd, True))
        st.append((select(cl), True))

    if name == "session":
        par = dict(fc=FC - FC_TOL, pause_ns=3000.0, gaps=(0, 10, 700))
        st += [(REQA, True), (anticoll(cl, 0), True), (anticoll(cl, 11), True), (anticoll(cl, 24), True),
               (select(cl), True)]
        ex(1, 1)
        for _ in range(4):
            ex(rng.randrange(2, 20), rng.randrange(2, 20))
        ex(4, 4, data=[0x00] * 4, reply=[0x00] * 4)
        ex(4, 4, data=[0xFF] * 4, reply=[0xFF] * 4)
        ex(3, 3, data=[0x26, 0x55, 0xAA], reply=[0x55, 0xAA, 0x01])
        st += [(HLTA, False), (REQA, False), (WUPA, True), (anticoll(cl, 39), True), (select(cl), True)]
        ex(7, 16)
        st += [(HLTA, False)]
    elif name == "short":
        par = dict(fc=FC + FC_TOL, pause_ns=2000.0, gaps=(0,))
        st += [(WUPA, True), (anticoll(cl, 0), True), (select(cl), True)]
        for _ in range(8):
            ex(rng.randrange(1, 5), rng.randrange(1, 5))
        st += [(HLTA, False)]
    elif name in ("splits_even", "splits_odd"):
        par = dict(fc=FC + (FC_TOL if name == "splits_odd" else 0), pause_ns=2400.0, gaps=(0, 300))
        st.append((REQA, True))
        ks = list(range(0 if name == "splits_even" else 1, 40, 2))
        rng.shuffle(ks)
        st += [(anticoll(cl, k), True) for k in ks]
        st.append((select(cl), True))
    elif name == "long":                                 # whole frames of 256 bytes, KR22.19
        par = dict(fc=FC, pause_ns=2500.0, gaps=(0,))
        on()
        ex(254, 254)
        ex(1, 1)
    elif name == "err_ready":
        par = dict(fc=FC, pause_ns=2800.0, gaps=(0, 50))
        probe = [(anticoll(cl, 0), False), (REQA, True)]        # it fell back to IDLE
        st.append((REQA, True))
        good = select(cl)
        st += [(flip(good, 9 * 7 + 2, 9 * 7 + 8), False)] + probe      # CRC wrong, parity right
        st += [(flip(good, 9 * 4 + 3), False)] + probe                # a data bit
        st += [(flip(good, 9 * 3 + 8), False)] + probe                # a parity bit alone
        st += [(flip(anticoll(cl, 16), 9 * 2 + 5), False)] + probe
        st += [(flip(anticoll(cl, 0), 17), False)] + probe
        k = rng.randrange(20, 40)
        wrong = list(anticoll(cl, k))
        wrong[-1] ^= 1
        if k % 8 == 0:                                                   # keep the parity right
            wrong[-2] ^= 1
        st += [(wrong, False)] + probe                                  # not matched
        st += [(select(cl1(other(uid))), False)] + probe
        st += [(std([0x93, 0x70] + cl[:4] + [cl[4] ^ 0x81]), False)] + probe   # BCC
        st += [(REQA, False)] + [(REQA, True), (WUPA, False)] + probe
        st += [(HLTA, False)] + probe
        st += [(short(0x15), False)] + probe + [(good, True)]
        ex(3, 2)
    elif name == "err_active":
        par = dict(fc=FC - FC_TOL, pause_ns=2200.0, gaps=(0,))
        st += [(select(cl), False), (std([0x26, 0x13, 0x77]), False), (HLTA, False), (short(0x15), False)]
        on()
        ex(5, 3)
        d = std(payload(rng, 6))
        back = [(std(payload(rng, 3)), False)]                       # not selected any more
        st += [(flip(d, 9 * 7 + 4, 9 * 7 + 8), False)] + back          # CRC
        on()
        st += [(flip(d, 9 * 2 + 1), False)] + back                    # a data bit
        on(WUPA)
        st += [(flip(d, 9 * 7 + 8), False)] + back                    # the last parity bit
        on()
        st += [(flip(d, 1, 8), False)] + back                          # first byte, parity right
        on()
        st += [(flip(HLTA, 9 * 3 + 0, 9 * 3 + 8), False)]              # a bad HLTA does not halt
        on()
        st += [(REQA, False)]
        on()
        st += [(anticoll(cl, 0), False)]
        on()
        ex(2, 5)
    elif name == "err_halt":
        par = dict(fc=FC + FC_TOL, pause_ns=2500.0, gaps=(0, 120))
        on()
        ex(2, 2)
        st += [(HLTA, False), (REQA, False), (anticoll(cl, 0), False), (select(cl), False),
               (std(payload(rng, 4)), False)]
        on(WUPA)
        st += [(flip(std(payload(rng, 2)), 12), False), (REQA, False)]     # ACTIVE* falls to HALT
        st += [(WUPA, True), (anticoll(cl, 0), True), (flip(select(cl), 40), False),
               (REQA, False)]                                              # READY* falls to HALT
        on(WUPA)
        ex(3, 3)
        st += [(HLTA, False), (REQA, False)]
    elif name == "rtl":
        par = dict(fc=FC, pause_ns=2500.0, gaps=(0,))
        on()
        ex(2, 2)
    else:
        raise KeyError(name)
    return uid, st, rep, par


def inbox_of(uid, replies):
    out = list(uid)
    for r in replies:
        out += [len(r)] + r
    return out


def run_fw(name, clk_hz, path=None):
    return _run(name, clk_hz, path or pj.fw_path(FW))


@functools.lru_cache(maxsize=None)             # the timing test judges the same runs
def _run(name, clk_hz, path):
    uid, steps, replies, par = script(name)
    rig = pj.Rig(path, clk_hz, max_words=MAX_WORDS)
    rig.send(inbox_of(uid, replies))
    pcd = rig.add(Pcd(steps, clk_hz, **par))
    need(rig.run(until=lambda r: pcd.done, limit=pcd.bound(replies)),
         "the reader is still at step %d of %d after %d cycles: LM modulates without end",
         pcd.i, len(steps), rig.cycle)
    rig.run(cycles=3000)
    return rig


# --------------------------------------------------------------- the verdict

def check_frame_times(f, clk_hz):
    """TASK R3: all edges of an answer lie within 2/fc of the grid that starts
    at its first edge and runs at one frequency within 13.56 MHz +- 7 kHz.
    One cycle is added for the recording's own step."""
    tol = EDGE_TOL_FC * clk_hz / FC + 1.0
    lo, hi = clk_hz / float(FC + FC_TOL), clk_hz / float(FC - FC_TOL)
    lo0, hi0 = lo, hi
    for t, u in f["marks"][1:]:
        a, b = (t - f["t0"] - tol) / u, (t - f["t0"] + tol) / u
        lo, hi = max(lo, a), min(hi, b)
        need(lo <= hi, "answer at cycle %d: the edge at cycle %d (%d/fc into it) is at %.0f, allowed %.1f to "
             "%.1f, or no one bit rate fits it and the edges before it", f["t0"], t, u, t - f["t0"],
             u * lo0 - tol, u * hi0 + tol)


def check_fdt(p, f, fixed, clk_hz, fc):
    """TASK R2 (KR22.8, KR22.9), from the last pause's end to the first edge."""
    per = clk_hz / float(fc)
    d = f["t0"] - p["end"]
    base = (84 if p["last"] else 20) * per
    tol = FDT_TOL_NS * clk_hz / 1e9
    n = int(math.floor((d + 1.0 - base) / (128 * per)))
    late = d - base - 128 * n * per
    need(n == N_MIN if fixed else N_MIN <= n <= N_MAX,
         "frame delay %d cycles after the pause ending at cycle %d (last bit %d): n = %d", d, p["end"],
         p["last"], n)
    need(-1.0 <= late <= tol + 1.0, "frame delay after the pause ending at cycle %d is %.1f cycles past "
         "(%d * 128 + %d)/fc, allowed 0 to %.1f", p["end"], late, n, 84 if p["last"] else 20, tol)


def verdict(name, rx, lm, out, clk_hz, timing=True):
    """Judge one recording: raises Bad, or returns (reader frames, answers by
    reader frame)."""
    uid, steps, replies, par = script(name)
    sent = decode_pcd(rx, clk_hz)
    need(len(sent) == len(steps), "%d reader frames on RX, %d planned", len(sent), len(steps))
    for i, (p, (bits, _)) in enumerate(zip(sent, steps)):
        need(p["bits"] == bits, "reader frame %d on RX is not the one planned", i)
    got = decode_picc(lm, clk_hz)
    answers = [None] * len(sent)
    ends = [p["start"] for p in sent[1:]] + [float("inf")]
    j = 0
    for i, p in enumerate(sent):
        while j < len(got) and got[j]["t0"] < ends[i]:
            need(got[j]["t0"] > p["end"] and answers[i] is None and got[j]["end"] < ends[i],
                 "LM: modulation at cycle %d is not one answer after reader frame %d", got[j]["t0"], i)
            answers[i] = got[j]
            j += 1
    card = Card(uid, replies)
    for i, (p, a) in enumerate(zip(sent, answers)):
        state = card.state + ("*" if card.star else "")
        want, fixed = card.frame(p["bits"])
        assert (want is not None) == steps[i][1], "judge: script %s step %d" % (name, i)
        if want is None:
            need(a is None, "reader frame %d (%s) in state %s: answered at cycle %s, must be silent",
                 i, show(p["bits"]), state, a and a["t0"])
            continue
        need(a is not None, "reader frame %d (%s) in state %s: no answer", i, show(p["bits"]), state)
        need(len(a["bits"]) == len(want) and all(w is None or w == g for w, g in zip(want, a["bits"])),
             "reader frame %d (%s) in state %s: answer bits %s, should be %s", i, show(p["bits"]), state,
             text(a["bits"]), text(want))
        if timing:
            check_fdt(p, a, fixed, clk_hz, par["fc"])
            check_frame_times(a, clk_hz)
    assert not card.replies, "judge: replies left"
    need(list(out) == card.out, "outbox %s, should be %s", bytes(out).hex(), bytes(card.out).hex())
    return sent, answers


def text(bits):
    return "".join("x" if b is None else str(b) for b in bits)


def show(bits):
    if len(bits) == 7:
        return "short %02X" % val(bits)
    n = len(bits)
    s = " ".join("%02X" % val(bits[i:i + 8]) for i in range(0, min(n - n % 9, 90), 9))
    return s + (" + %d bits" % (n % 9) if n % 9 else "") + (" ..." if n > 90 else "")


def judge_rig(name, rig, timing=True):
    return verdict(name, rig.edges(RX), rig.edges(LM), rig.out[0], rig.clk_hz, timing)


# ------------------------------------------------------------- broken copies

def _invert(edges, c0, c1):
    """pj.invert, given only the edges around the place (its cost grows with
    the square of their number)."""
    i = max(0, bisect.bisect_left(edges, (c0, -1)) - 1)
    j = bisect.bisect_right(edges, (c1, 2))
    mid = pj.invert([(0, edges[i][1])] + edges[i + 1:j], c0, c1)
    assert mid[0] == (0, edges[i][1])
    out = edges[:i + 1] + mid[1:]
    return out + (edges[j:] if j < len(edges) and edges[j][1] != out[-1][1] else edges[j + 1:])


def _replace(lm, a, marks):
    """lm with answer a's edges replaced by marks [(cycle, level)]."""
    keep = [e for e in lm if not a["t0"] <= e[0] <= a["end"]]
    return sorted(keep + marks)


def _edges_of(a):
    return [(t, 1 - i % 2) for i, (t, _) in enumerate(a["marks"])]


def _shift(lm, a, t0):
    d = t0 - a["t0"]
    return _replace(lm, a, [(t + d, v) for t, v in _edges_of(a)])


def broken_copies(name, rx, lm, out, clk_hz, sent, answers):
    """[(what, rx, lm, out)]: each is wrong whatever allowed device made the
    recording; the limits, not the device's own edges, place the timing
    ones."""
    _, steps, _, par = script(name)
    per = clk_hz / float(par["fc"])
    us = clk_hz / 1e6
    idx = {"req": 0, "sel": next(i for i, s in enumerate(steps) if len(s[0]) == 81 and s[1])}
    idx["data"] = next(i for i in range(idx["sel"] + 1, len(steps)) if steps[i][1])
    long_ = max((i for i in range(len(steps)) if answers[i]), key=lambda i: len(answers[i]["bits"]))
    mute = next(i for i, s in enumerate(steps) if not s[1])
    res = []

    def add(what, r=rx, l=lm, o=out):
        res.append((what, r, l, o))

    for key, i in sorted(idx.items()):
        a, p = answers[i], sent[i]
        m = a["marks"]
        mid = next(j for j in range(0, len(m), 2) if m[j][1] >= 128 * 5)     # a pulse in bit 5 or later
        add(key + ": a subcarrier pulse missing", l=_invert(lm, m[mid][0], m[mid + 1][0]))
        k = 3                                                              # data bit 2: D for E
        burst = [j for j in range(0, len(m), 2) if m[j][1] // 128 == k]
        move = 64 if a["bits"][k - 1] else -64
        e = lm
        for j in burst:
            e = _invert(e, m[j][0], m[j + 1][0])
            e = _invert(e, m[j][0] + int(round(move * per)), m[j + 1][0] + int(round(move * per)))
        add(key + ": one bit inverted", l=e)
        f = [list(x) for x in _edges_of(a)]
        f[3][0] = m[4][0] - 2                                              # loaded until the next pulse
        add(key + ": one edge late", l=_replace(lm, a, [tuple(x) for x in f]))
        base = p["end"] + ((84 if p["last"] else 20) + 9 * 128) * per
        add(key + ": frame delay too short", l=_shift(lm, a, int(base - 0.25 * us)))
        add(key + ": frame delay too long", l=_shift(lm, a, int(math.ceil(base + 0.65 * us))))
        add(key + ": n = 8", l=_shift(lm, a, int(base - 128 * per + 0.2 * us)))
        add(key + ": n = 17", l=_shift(lm, a, int(base + 8 * 128 * per + 0.2 * us)))
        add(key + ": no answer", l=_replace(lm, a, []))
        g = [c for c, v in rx if p["start"] < c < p["end"]]                  # rise, fall, ..., fall
        q = 2 * (len(g) // 4) + 1
        add(key + ": a pause missing on RX", r=_invert(rx, g[q], g[q + 1]))
    a = answers[long_]
    last_t, last_u = a["marks"][-1]
    rate = (last_t - a["t0"]) / last_u                                     # cycles per 1/fc, as recorded
    for what, x in (("slow", 0.998), ("fast", 1.002)):
        k = clk_hz / (FC * x) / rate
        add("bit rate too " + what, l=_replace(lm, a, [(a["t0"] + int(round((t - a["t0"]) * k)), v)
                                                         for t, v in _edges_of(a)]))
    a = answers[0]
    d = sent[mute]["end"] + int(round(1236 * per)) - a["t0"]
    add("an answer where silence is due", l=sorted(lm + [(t + d, v) for t, v in _edges_of(a)]))
    if out:
        add("a received byte changed", o=out[:1] + [out[1] ^ 0x10] + out[2:])
        add("a record missing", o=out[:-2])
    return res


def all_broken(name, rx, lm, out, clk_hz):
    sent, answers = verdict(name, rx, lm, out, clk_hz)
    n = 0
    for what, r, l, o in broken_copies(name, rx, lm, out, clk_hz, sent, answers):
        try:
            verdict(name, r, l, o, clk_hz)
        except Bad:
            n += 1
            continue
        raise AssertionError("the broken copy '%s' was accepted" % what)
    return n


# ---------------------------------------------------------- firmware tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_iso14443a_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    # keytiming.py starts each finding's line with its status, waived or not
    assert not any(line.split()[:1] in (["LATE"], ["UNBOUNDED"], ["LIMIT"]) for line in report.splitlines()), report


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ("session", "short", "splits_even", "splits_odd", "long"))
def test_iso14443a_decodes(name, clk_hz):
    judge_rig(name, run_fw(name, clk_hz), timing=False)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ("session", "short", "splits_odd", "long"))
def test_iso14443a_timing(name, clk_hz):
    judge_rig(name, run_fw(name, clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ("err_ready", "err_active", "err_halt"))
def test_iso14443a_errors(name, clk_hz):
    judge_rig(name, run_fw(name, clk_hz))


def test_iso14443a_broken():
    rig = run_fw("session", pj.CLOCKS[0])
    assert all_broken("session", rig.edges(RX), rig.edges(LM), rig.out[0], rig.clk_hz) >= 30


# ------------------------------------------------- self-checks, no firmware

class Bench:
    """A Rig without Keyer: a reader, a card in Python, and the two lines,
    recorded as Rig records them."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.now = {RX: 0, LM: 0}
        self.rec = {RX: [(0, 0)], LM: [(0, 0)]}

    def level(self, pin):
        return self.now[pin]

    def set_ext(self, pin, v):
        if self.now[pin] != v:
            self.now[pin] = v
            self.rec[pin].append((self.cycle, v))

    def run(self, pcd, dev, limit):
        while not pcd.done:
            pcd(self)
            dev(self)
            self.cycle += 1
            assert self.cycle < limit, "bound() is too small"


class Device:
    """A right card at a chosen place inside every limit: fdt_ns late, bit
    clock f, n for ACTIVE answers, and edges after the first pushed to
    +-jit/fc by a pattern."""

    def __init__(self, uid, replies, clk_hz, fc_pcd, fdt_ns=200.0, f=FC, n=9, jit=0.0, seed=1,
                 card=Card):
        self.card = card(uid, replies)
        self.clk, self.fc, self.fdt, self.f, self.n, self.jit = clk_hz, fc_pcd, fdt_ns, f, n, jit
        self.rng = random.Random(seed)
        self.last = 0
        self.edges = [(0, 1)]
        self.plan = []
        self.end = 5.5 * 64 * clk_hz / FC

    def __call__(self, rig):
        c = rig.cycle
        v = rig.level(RX)
        if v != self.last:
            self.last = v
            self.edges.append((c, v))
        if self.plan:
            if c >= self.plan[-1][0]:
                rig.set_ext(LM, self.plan.pop()[1])
        elif len(self.edges) > 2 and v and c - self.edges[-1][0] > self.end:
            p, = decode_pcd(self.edges, self.clk)
            self.edges = [(0, 1)]
            bits, fixed = self.card.frame(p["bits"])
            if bits is not None:
                self._answer(p, bits, 9 if fixed else self.n)
        elif len(self.edges) == 2 and self.edges[1][1] == 1:
            self.edges = [(0, 1)]                       # the field came on

    def _answer(self, p, bits, n):
        t0 = p["end"] + (128 * n + (84 if p["last"] else 20)) * self.clk / float(self.fc)
        t0 = int(round(t0 + self.fdt * self.clk / 1e9))
        for k, b in enumerate([1] + bits):
            for i in range(4):
                for h in (0, 8):
                    u = 128 * k + (0 if b else 64) + 16 * i + h
                    j = self.rng.choice((-self.jit, self.jit)) if u else 0.0
                    self.plan.append((int(round(t0 + (u / float(self.f) + j / FC) * self.clk)), 1 if h == 0 else 0))
        self.plan.reverse()


def bench(name, clk_hz, **dev):
    uid, steps, replies, par = script(name)
    b = Bench(clk_hz)
    pcd = Pcd(steps, clk_hz, **par)
    card = Device(uid, replies, clk_hz, par["fc"], **dev)
    b.run(pcd, card, pcd.bound(replies))
    return b.rec[RX], b.rec[LM], card.card.out


CORNERS = [dict(), dict(fdt_ns=0.0, f=FC - FC_TOL, n=9, jit=EDGE_TOL_FC),
           dict(fdt_ns=FDT_TOL_NS, f=FC + FC_TOL, n=16, jit=EDGE_TOL_FC),
           dict(fdt_ns=0.0, f=FC + FC_TOL, n=16, jit=1.0),
           dict(fdt_ns=FDT_TOL_NS, f=FC - FC_TOL, n=12, jit=EDGE_TOL_FC, seed=2)]


def test_iso14443a_selfcheck_vectors():
    """The sources' worked examples, both ways through encoder and decoder."""
    def bits(s):
        return [int(c) for c in s if c in "01"]
    # FCD 14443-3 annex B (the CRC as '1EA0' and 'CF26', low byte first on the wire)
    assert crc_a([0, 0]) == [0xA0, 0x1E] and crc_a([0x12, 0x34]) == [0x26, 0xCF]
    b1 = bits("00000000 1 00000000 1 00000101 1 01111000 1")
    b2 = bits("01001000 1 00101100 0 01100100 0 11110011 1")
    assert std([0, 0]) == b1 and std([0x12, 0x34]) == b2
    # figures 6.2, 6.4 and 6.5
    assert REQA == bits("0110010")
    cl = cl1([0x32, 0x10, 0xAB, 0xCD])
    assert cl[4] == 0x44
    f64_1, f64_2 = bits("11001001 1 00000010 0 01001100 0 00001000 0"), bits("11010101 0 10110011 0 00100010 1")
    f65_1, f65_2 = bits("11001001 1 10100100 0 01001"), "100x" + "000010000110101010101100110001000101"
    assert anticoll(cl, 16) == f64_1 and anticoll_answer(cl, 16) == f64_2
    assert anticoll(cl, 5) == f65_1 and text(anticoll_answer(cl, 5)) == f65_2
    # annex A: NVB '24' and 36 bits left after a collision at bit 4
    a = anticoll([0x88, 1, 2, 3, 0x88], 4)
    assert val(a[9:17]) == 0x24 and a[18:] == bits("0001")
    # table 6.1: 9 * 128 + 84 = 1236, + 20 = 1172
    assert N_MIN * 128 + 84 == 1236 and N_MIN * 128 + 20 == 1172
    # sequences of REQA by 8.1.3: S Z, 0 Z, 1 X, 1 X, 0 Y, 0 Z, 1 X, 0 Y, end 0 Z, Y
    assert pause_slots(REQA) == [0, 2, 5, 7, 10, 13, 16]
    for clk in pj.CLOCKS:
        for f in (b1, b2, REQA, f64_1, f65_1, WUPA, HLTA):
            e = [(0, 0), (600, 1)]
            for s in pause_slots(f):
                t = 5000 + s * 64.0 * clk / FC
                e += [(int(round(t)), 0), (int(round(t + 2.5 * clk / 1e6)), 1)]
            g, = decode_pcd(e, clk)
            assert g["bits"] == f and g["last"] == f[-1]
        for f in (b1, b2, f64_2):
            d = Device([1, 2, 3, 4], [], clk, FC)
            d._answer(dict(end=1000, last=1), f, 9)
            g, = decode_picc([(0, 0)] + d.plan[::-1], clk)
            assert g["bits"] == f


@pytest.mark.parametrize("name", ("session", "short", "splits_even", "splits_odd", "err_ready", "err_active",
                                  "err_halt", "rtl"))
def test_iso14443a_selfcheck_scripts(name):
    """The judge's own card passes every script at both clocks."""
    for clk in pj.CLOCKS:
        verdict(name, *bench(name, clk), clk_hz=clk)


@pytest.mark.parametrize("corner", range(1, len(CORNERS)))
def test_iso14443a_selfcheck_long(corner):
    clk = pj.CLOCKS[corner % 2]
    rec = bench("long", clk, **CORNERS[corner])
    verdict("long", *rec, clk_hz=clk)


@pytest.mark.parametrize("corner", range(len(CORNERS)))
def test_iso14443a_selfcheck_model(corner):
    """Right cards at the ends and the middle of every limit pass, and every
    broken copy of each is caught."""
    for clk in pj.CLOCKS:
        rec = bench("session", clk, **CORNERS[corner])
        assert all_broken("session", *rec, clk_hz=clk) >= 30


def test_iso14443a_selfcheck_outside():
    """Cards just outside a limit fail, each for its own reason."""
    clk = pj.CLOCKS[0]
    for name, dev in (("short", dict(fdt_ns=-60.0)), ("short", dict(fdt_ns=460.0)), ("short", dict(n=8)),
                      ("short", dict(n=17)), ("short", dict(jit=3.0)),
                      ("long", dict(f=FC - 2 * FC_TOL)), ("long", dict(f=clk / 566.0 * 128)),
                      ("long", dict(f=clk / 567.0 * 128))):
        rec = bench(name, clk, **dev)
        with pytest.raises(Bad):
            verdict(name, *rec, clk_hz=clk)


class NoFallback(Card):
    def _drop(self):
        pass


class NoStar(Card):
    def _drop(self):
        self.state = "IDLE"


class NeverHalts(Card):
    def frame(self, bits):
        got = Card.frame(self, bits)
        if self.state == "HALT":
            self.state = "IDLE"
        return got


class NoParity(Card):
    """Checks the CRC only."""

    def frame(self, bits):
        n = len(bits)
        return Card.frame(self, [b if i % 9 != 8 or n == 7 else odd(bits[i - 8:i]) for i, b in enumerate(bits)])


class NoCrc(Card):
    """Checks parity only."""

    def frame(self, bits):
        ok = all(bits[i + 8] == odd(bits[i:i + 8]) for i in range(0, len(bits) - 8, 9))
        if ok and len(bits) >= 27 and (self.state == "ACTIVE" or len(bits) == 81):
            bits = std([val(bits[i:i + 8]) for i in range(0, len(bits) - 18, 9)])
        return Card.frame(self, bits)


class NoBcc(Card):
    def frame(self, bits):
        if self.state == "READY" and len(bits) == 81 and val(bits[:8]) == 0x93:
            data = [val(bits[i:i + 8]) for i in range(0, 81, 9)]
            if data[7:] == crc_a(data[:7]):
                bits = std([0x93, 0x70] + data[2:6] + self.cl[4:])
        return Card.frame(self, bits)


class AnyUid(Card):
    """Answers an anticollision frame that does not match."""

    def frame(self, bits):
        if self.state == "READY" and 18 < len(bits) < 72 and val(bits[:8]) == 0x93:
            k = 8 * ((val(bits[9:17]) >> 4) - 2) + (val(bits[9:17]) & 7)
            bits = anticoll(self.cl, k)
        return Card.frame(self, bits)


@pytest.mark.parametrize("card, name", ((NoFallback, "err_ready"), (NoFallback, "err_active"), (NoStar, "err_halt"),
                                        (NeverHalts, "session"), (NeverHalts, "err_halt"), (NoParity, "err_ready"),
                                        (NoParity, "err_active"), (NoCrc, "err_ready"), (NoCrc, "err_active"),
                                        (NoBcc, "err_ready"), (AnyUid, "err_ready")))
def test_iso14443a_selfcheck_wrong_cards(card, name):
    """Cards with one check or one state change left out fail."""
    try:
        rec = bench(name, pj.CLOCKS[0], card=card)
    except IndexError:                  # it answered more frames than there are answers for
        return
    with pytest.raises(Bad):
        verdict(name, *rec, clk_hz=pj.CLOCKS[0])


@pj.need_sigrok()
def test_iso14443a_selfcheck_sigrok(tmp_path):
    """sigrok's miller decoder reads the reader's waveform of this file as the
    frames planned (its strings hold the start bit and the end's logic 0)."""
    for name in ("session", "err_ready"):
        for clk in pj.CLOCKS:
            rx, _, _ = bench(name, clk)
            vcd = pj.write_vcd(tmp_path / ("%s%d.vcd" % (name, clk)), clk, {"rx": rx}, rx[-1][0] + clk // 5000)
            anns = pj.decode(vcd, ["miller:data=rx:baudrate=%d" % round(FC / 128)])
            got = [t.replace(" ", "") for t in pj.texts(anns, "Bitstrings")]
            assert got == ["0" + text(b) + "0" for b, _ in script(name)[1]], pj.rows(anns)


def test_iso14443a_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for name in ("session", "err_active"):
        rig = run_fw(name, pj.CLOCKS[0], str(null))
        with pytest.raises(Bad, match="no answer"):
            judge_rig(name, rig, timing=False)


# -------------------------------------------------------------------- RTL

def rtl_case(clk_hz=60_000_000):
    """REQA, SELECT with the known UID (allowed by 6.4.3.1) and one exchange
    of two bytes each way."""
    uid, steps, replies, par = script("rtl")
    pcd = Pcd(steps, clk_hz, **par)
    try:
        words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=MAX_WORDS)[2]
    except OSError:                     # no firmware yet: the run itself will say so
        words = MAX_WORDS

    def check(rig):
        need(pcd.done, "the reader stopped at step %d of %d", pcd.i, len(steps))
        judge_rig("rtl", rig)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox_of(uid, replies), models=[pcd], drain=True,
                cycles=int(RTL_NS * clk_hz / 1e9), pins={"rx": RX, "lm": LM},
                max_words=512 if words > 256 else 256, check=check)


RTL_NS = 2_880_000


def test_iso14443a_rtl_case():
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
