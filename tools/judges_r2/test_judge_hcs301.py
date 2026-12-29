"""Hidden judge of round 2 protocol R2-35, `hcs301`: Keyer as a KeeLoq HCS301
code hopping encoder (Microchip DS21143B). KR35.<n> are rows of facts.md.

The firmware is the encoder: it gets the EEPROM contents of one activation
from the host, waits for a button on S0 to S3, debounces and samples the
buttons, counts SYNC up, encrypts, and sends code words on PWM for as long as
a button is held. This file plays the fingers on the buttons (Presser, a
closed loop: it acts at a given bit of a given code word), and the receiver:
`receive` reads code words from the recorded edges alone, with no knowledge of
the rate or the data, and `examine` decrypts them with the key and compares.

No sigrok decoder reads this line, so no test here needs sigrok.
"""

import copy
import os
import random
import subprocess
import sys

import pytest

for _p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),
           "/Users/ahanshah/Desktop/keyer-round2/tools"):
    if os.path.exists(os.path.join(_p, "proto_judge.py")):
        sys.path.insert(0, _p)
        break
import proto_judge as pj  # noqa: E402

FW = "round2/hcs301.s"
S0, VLOW, PWM = 11, 15, 21          # ui3..ui6 = S0..S3, ui7 = supply low, uo5 = PWM
RTL_CLK_HZ = 2_500_000              # the slow clock of the long tests and of the RTL run
LOW = RTL_CLK_HZ

# BSL1:BSL0 -> basic pulse element TE in us (min, typ, max), one word in N (KR35.11, KR35.12)
RATES = {0: (260, 400, 660, 1), 1: (130, 200, 330, 2), 2: (65, 100, 165, 2), 3: (65, 100, 165, 4)}
RISES = 78                          # 12 preamble pulses and 66 data bits (KR35.6 to KR35.8)
WORD_TE = 270                       # preamble 23, header 10, data 198, guard 39 (KR35.10)
REF_TE = 23 + 10 + 65 * 3           # P1 to the rising edge of bit 65
TTD_MS = (10.0, 26.0)               # KR35.13
EDGE_TOL = 0.1                      # TE, the sheet's own limits from here on
CUT_TOL = 0.2
SLOT_TOL = 2.0
STOP_TE = 6                         # typical elements from a new button to a quiet line


# ---------------------------------------------------------------- the cipher and the code word

NLF = 0x3A5C742E


def keeloq_encrypt(x, key, rounds=528):
    """KR35.20, KR35.21."""
    for r in range(rounds):
        i = (x >> 1 & 1) | (x >> 9 & 1) << 1 | (x >> 20 & 1) << 2 | (x >> 26 & 1) << 3 | (x >> 31 & 1) << 4
        x = (x >> 1) | ((x ^ (x >> 16) ^ (key >> (r & 63)) ^ (NLF >> i)) & 1) << 31
    return x


def keeloq_decrypt(x, key, rounds=528):
    """The inverse, KR35.22: the key bit of round r is key[(r - 1) mod 64]."""
    for r in range(rounds, 0, -1):
        i = (x & 1) | (x >> 8 & 1) << 1 | (x >> 19 & 1) << 2 | (x >> 25 & 1) << 3 | (x >> 30 & 1) << 4
        x = (x << 1 & 0xFFFFFFFF) | (((x >> 31) ^ (x >> 15) ^ (key >> ((r - 1) & 63)) ^ (NLF >> i)) & 1)
    return x


def button_code(mask):
    """mask: bit k is S<k>. The code word's order is S3, S0, S1, S2, least
    significant first (KR35.5)."""
    return (mask >> 3 & 1) | (mask & 7) << 1


class Eeprom:
    def __init__(self, key, sync, config, serial, seed):
        self.key, self.sync, self.config, self.serial, self.seed = key, sync, config, serial, seed

    @property
    def bsl(self):
        return self.config >> 13 & 3

    def image(self):
        """The 20 bytes the host sends for one activation."""
        return b"".join(v.to_bytes(n, "little") for v, n in (
            (self.key, 8), (self.sync, 2), (self.config, 2), (self.serial, 4), (self.seed, 4)))

    def updated(self):
        """(SYNC, CONFIG) after the button press (KR35.3, KR35.15)."""
        sync, config = (self.sync + 1) & 0xFFFF, self.config
        if sync == 0:
            config &= ~(1 << 10) if config >> 10 & 1 else ~(1 << 11)
        return sync, config

    def record(self, mask):
        """The 4 bytes the firmware gives the host for one activation."""
        sync, config = self.updated()
        return bytes([button_code(mask), sync & 0xFF, sync >> 8, config >> 8])

    def plaintext(self, mask):
        sync, config = self.updated()
        return button_code(mask) << 28 | (config & 0xFFF) << 16 | sync

    def word(self, mask, vlow, rpt):
        """The 66-bit code word as an integer, bit 0 first on the line."""
        hop = self.seed if mask == 15 else keeloq_encrypt(self.plaintext(mask), self.key)
        return hop | (self.serial & 0xFFFFFFF) << 32 | button_code(mask) << 60 | vlow << 64 | rpt << 65


def rand_eeprom(rng, bsl, **over):
    e = Eeprom(rng.getrandbits(64), rng.getrandbits(16),
               rng.getrandbits(13) | bsl << 13, rng.getrandbits(32), rng.getrandbits(32))
    for k, v in over.items():
        setattr(e, k, v)
    return e


# ---------------------------------------------------------------- the buttons

class Act:
    """One activation. `levels`: [(ms after the press, button mask)], the first
    at 0 and the last no later than 5.5 ms, whose mask is the one sampled.
    `partial`: [(word, rise, mask)], buttons let go while others stay down.
    `end`: ("tap", ms) every button up that long after the press;
    ("release", word, rise, extra) all up `extra` typical elements after that
    rising edge (1 to 78) of that transmitted word; ("add", word, rise, extra)
    the next Act's press happens then, with this one's buttons still down."""

    def __init__(self, ee, levels, end, vlow=0, partial=()):
        self.ee, self.end, self.vlow, self.partial = ee, end, vlow, list(partial)
        self.levels = [(0.0, levels)] if isinstance(levels, int) else list(levels)
        self.mask = self.levels[-1][1]
        assert self.levels[0][0] == 0 and self.levels[-1][0] <= 5.5 and self.mask

    @property
    def te(self):
        return RATES[self.ee.bsl][1] * 1e-6

    @property
    def one_in(self):
        return RATES[self.ee.bsl][3]

    @property
    def words(self):
        return 1 if self.end[0] == "tap" else self.end[1]


INF = float("inf")


class Presser:
    """A model on the Rig interface. Acts on time and on the rising edges it
    sees on PWM; keeps the cycle of every press."""

    def __init__(self, acts, clk_hz, first_ms=2.0, gap_ms=15.0, tail_ms=2.0):
        self.acts, self.clk = acts, clk_hz
        self.gap, self.tail = self.cyc(gap_ms), self.cyc(tail_ms)
        self.i, self.state, self.due = -1, "idle", self.cyc(first_ms)
        self.presses, self.rises, self.v = [], [], 0
        self.done = self.stuck = self.init = False

    def cyc(self, ms):
        return int(round(ms * self.clk / 1000.0))

    def buttons(self, rig, mask):
        for k in range(4):
            rig.set_ext(S0 + k, mask >> k & 1)

    def press(self, rig, c):
        # what an aborted word still sends within the stop limit is not the new word's
        self.old = c + STOP_TE * self.acts[self.i].te * self.clk if self.state == "run" else 0
        self.i += 1
        a = self.acts[self.i]
        self.presses.append(c)
        rig.set_ext(VLOW, a.vlow)
        self.rises, self.state = [], "run"
        self.buttons(rig, a.levels[0][1])
        self.todo = [(c + self.cyc(ms), m) for ms, m in a.levels[1:]]
        self.partial = [((w - 1) * RISES + r, m) for w, r, m in a.partial]
        e = a.end
        self.at = c + self.cyc(e[1]) if e[0] == "tap" else None
        self.trig = None if e[0] == "tap" else (e[1] - 1) * RISES + e[2]
        self.watch(c)

    def watch(self, c):
        """The line may stay quiet this long before the run is given up."""
        a = self.acts[self.i]
        te_max = RATES[a.ee.bsl][2] / 1000.0
        self.quiet = c + self.cyc(40 + (a.one_in + 1) * WORD_TE * te_max)

    def __call__(self, rig):
        # the recording's last entry is the pads as they are now, and cheaper than rig.level()
        c, v = rig.cycle, rig.trace[-1][1] >> PWM & 1
        if not self.init:
            self.init = True
            self.buttons(rig, 0)
            rig.set_ext(VLOW, self.acts[0].vlow)
        rise = v and not self.v
        self.v = v
        if not rise and c < self.due:
            return
        if rise and self.i >= 0 and c > self.old:
            self.rises.append(c)
            self.watch(c)
        if self.state == "idle":
            if c >= self.due:
                if self.i + 1 == len(self.acts):
                    self.done, self.due = True, INF
                    return
                self.press(rig, c)
        if self.state == "run":
            a = self.acts[self.i]
            while self.todo and c >= self.todo[0][0]:
                self.buttons(rig, self.todo.pop(0)[1])
            while self.partial and len(self.rises) >= self.partial[0][0]:
                self.buttons(rig, self.partial.pop(0)[1])
            if self.trig and len(self.rises) >= self.trig:
                self.at, self.trig = self.rises[-1] + int(a.end[3] * a.te * self.clk), None
            if self.at is not None and c >= self.at:
                if a.end[0] == "add":
                    self.press(rig, c)
                else:
                    self.buttons(rig, 0)
                    self.state, self.at = "drain", None
        if self.state == "drain":
            a = self.acts[self.i]
            if len(self.rises) >= a.words * RISES:
                p1, last = self.rises[(a.words - 1) * RISES], self.rises[a.words * RISES - 1]
                self.due = p1 + int((last - p1) / REF_TE * (a.one_in * WORD_TE + 3))
                self.due += self.gap if self.i + 1 < len(self.acts) else self.tail
                self.state = "idle"
                return
        self.due = min([self.quiet] + [t for t, _ in self.todo[:1]] + ([self.at] if self.at is not None else []))
        if c >= self.quiet:
            self.done = self.stuck = True


class Recording:
    """What is judged: the edges of PWM, the presses, the outbox."""

    def __init__(self, clk, edges, presses, out, out_at, t_end):
        self.clk, self.edges, self.presses = clk, edges, presses
        self.out, self.out_at, self.t_end = out, out_at, t_end


def firmware():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("the firmware %s does not exist" % path)
    return path


def run_fw(acts, clk_hz, path=None):
    rig = pj.Rig(path or firmware(), clk_hz, max_words=512)
    for a in acts:
        rig.send(a.ee.image())
    p = rig.add(Presser(acts, clk_hz))
    rig.run(until=lambda r: p.done, limit=int(20 * clk_hz))
    return Recording(clk_hz, rig.edges(PWM), p.presses, bytes(rig.out[0]), rig.out_at[0], rig.cycle)


# ---------------------------------------------------------------- the receiver

def nominal(i):
    """Rising edge i (0 to 77) of a code word, in TE after P1."""
    return 2 * i if i < 12 else 33 + 3 * (i - 12)


class Burst:
    """Pulses with no gap of 20 elements between them. The element of the
    search is the burst's own first pulse: the header is 10 TE, the guard
    time 39 TE or more, at any rate."""

    def __init__(self, pulses):
        self.pulses = pulses                     # [(rise, fall)]
        self.start, self.n = pulses[0][0], len(pulses)
        self.bits, self.te, self.dev, self.faults = [], None, 0.0, []
        if self.n < 2:
            return
        if self.n > RISES:
            self.faults.append("%d pulses in one code word, not %d" % (self.n, RISES))
            return
        self.te = te = (pulses[-1][0] - self.start) / nominal(self.n - 1)
        for i, (r, f) in enumerate(pulses):
            high = (f - r) / te
            cut = i == self.n - 1 and self.n < RISES       # a cut word's last pulse may be short
            if i < 12:
                want = 1
            else:
                want = 1 if high < 1.5 else 2
                if not cut:
                    self.bits.append(1 if want == 1 else 0)          # KR35.9
            off = abs((r - self.start) / te - nominal(i))
            if not cut:
                off = max(off, abs((f - self.start) / te - nominal(i) - want))
            self.dev = max(self.dev, off)
            if off > 0.4:
                self.faults.append("pulse %d of the word is %.2f TE off its place" % (i + 1, off))

    @property
    def whole(self):
        return self.n == RISES and not self.faults

    @property
    def value(self):
        return sum(b << i for i, b in enumerate(self.bits))


def receive(edges, t_end):
    """The bursts of an edge list [(cycle, level), ...]."""
    pulses, up = [], None
    for c, v in edges:
        if v:
            up = c
        elif up is not None:
            pulses.append((up, c))
            up = None
    if up is not None:
        pulses.append((up, t_end))
    out, cur = [], []
    for p in pulses:
        if cur and p[0] - cur[-1][1] > 20 * (cur[0][1] - cur[0][0]):
            out.append(Burst(cur))
            cur = []
        cur.append(p)
    if cur:
        out.append(Burst(cur))
    return out


def examine(rec, acts):
    """[(kind, text)]: every way the recording differs from what the sheet
    asks. Kinds: line, words, content, stop, timing, outbox."""
    bad, ms = [], rec.clk / 1000.0
    say = lambda k, t: bad.append((k, t))        # noqa: E731
    if len(rec.presses) < len(acts):
        say("words", "the run stopped at activation %d of %d: the awaited code word never came"
            % (len(rec.presses), len(acts)))
    e = rec.edges
    if any(v for c, v in e if c < rec.presses[0]):
        say("line", "PWM is high before the first button is pressed")
    # the end of each activation's share of the line: the next press, or the stop limit after an abort
    ends = []
    for i in range(len(rec.presses)):
        if i + 1 == len(rec.presses):
            ends.append(rec.t_end + 1)
        elif acts[i].end[0] == "add":
            lim = rec.presses[i + 1] + STOP_TE * acts[i].te * rec.clk
            ends.append(lim)
            if [v for c, v in e if c <= lim][-1]:
                say("stop", "activation %d: PWM still high %d typical elements after a new button" % (i + 1, STOP_TE))
        else:
            ends.append(rec.presses[i + 1])
    first_rises = []
    for i, press in enumerate(rec.presses):
        a, tag = acts[i], "activation %d: " % (i + 1)
        lo = ends[i - 1] if i else 0
        bursts = receive([(c, v) for c, v in e if lo < c <= ends[i]], min(rec.t_end, ends[i]))
        first_rises.append(bursts[0].start if bursts else None)
        aborted = a.end[0] == "add"
        if len(bursts) != a.words:
            say("words", tag + "%d code words on the line, not %d" % (len(bursts), a.words))
        if bursts:
            d = (bursts[0].start - press) / ms
            if not TTD_MS[0] <= d <= TTD_MS[1]:
                say("timing", tag + "first code word %.3f ms after the button, not 10 to 26" % d)
        t_min, _, t_max, one_in = RATES[a.ee.bsl]
        for n, b in enumerate(bursts):
            tag = "activation %d word %d: " % (i + 1, n + 1)
            for f in b.faults[:3]:
                say("content", tag + f)
            want = a.ee.word(a.mask, a.vlow, 1 if n else 0)
            # A new button after the last pulse of a word (guard or blank) finds the word whole.
            cut_ok = aborted and n + 1 == a.words and a.end[2] < RISES
            if b.whole:
                explain(say, tag, a, b.value, want)
            elif cut_ok and b.te and not b.faults:
                k = len(b.bits)
                if b.n < a.end[2]:
                    say("words", tag + "cut after %d pulses, before the new button" % b.n)
                if b.value != want & ((1 << k) - 1):
                    say("content", tag + "its first %d bits are wrong" % k)
            else:
                say("words", tag + "%d pulses, not %d" % (b.n, RISES))
            if b.te:
                us = b.te / rec.clk * 1e6
                slack = 2e-4 if b.whole else 0.05        # a cut word is measured over less
                if not t_min * (1 - slack) <= us <= t_max * (1 + slack):
                    say("timing", tag + "TE is %.2f us, not %d to %d" % (us, t_min, t_max))
                if b.dev > (EDGE_TOL if b.whole else CUT_TOL):
                    say("timing", tag + "an edge is %.3f TE off its place" % b.dev)
            if n and bursts[n - 1].whole:
                p = bursts[n - 1]
                off = (b.start - p.start) / p.te - one_in * WORD_TE
                if abs(off) > SLOT_TOL:
                    say("timing", tag + "starts %.2f TE from its slot" % off)
    want = b"".join(a.ee.record(a.mask) for a in acts)
    if rec.out != want:
        say("outbox", "outbox %s, not %s" % (rec.out.hex(), want.hex()))
    elif rec.out_at is not None:
        for i, r in enumerate(first_rises):
            if r is not None and rec.out_at[4 * i + 3] > r + 4:
                say("outbox", "activation %d: the record came after the first code word began" % (i + 1))
    return bad


def explain(say, tag, a, got, want):
    """Compare field by field, the hopping code after decryption."""
    for name, lo, n in (("serial number", 32, 28), ("button code", 60, 4), ("VLOW", 64, 1), ("RPT", 65, 1)):
        g, w = got >> lo & ((1 << n) - 1), want >> lo & ((1 << n) - 1)
        if g != w:
            say("content", tag + "%s %x, not %x" % (name, g, w))
    hop = got & 0xFFFFFFFF
    if a.mask == 15:
        if hop != a.ee.seed:
            say("content", tag + "seed %08x, not %08x" % (hop, a.ee.seed))
        return
    plain = keeloq_decrypt(hop, a.ee.key)
    if plain != a.ee.plaintext(a.mask):
        say("content", tag + "hopping code %08x decrypts to %08x, not %08x" % (hop, plain, a.ee.plaintext(a.mask)))


# ---------------------------------------------------------------- the scripts

def bounce(rng, before, after):
    """The buttons that change between two masks chatter for up to 5 ms."""
    t, out = 0.0, [(0.0, after)]
    while True:
        t += rng.uniform(0.2, 0.9)
        if t > 4.0:
            break
        out.append((t, before if out[-1][1] == after else after))
    if out[-1][1] != after:
        out.append((t, after))
    return out


def script(name):
    rng = random.Random("hcs301 " + name)
    ee = lambda bsl, **k: rand_eeprom(rng, bsl, **k)        # noqa: E731
    low = lambda: rng.getrandbits(1)                       # noqa: E731
    if name == "tap":                   # one short press at 100 us
        return [Act(ee(2), 0b0101, ("tap", 16.0), vlow=1)]
    if name == "slow":                  # one word at the slowest rate
        return [Act(ee(0), 0b0010, ("release", 1, 20, 0))]
    if name == "repeat":                # two words, the second with RPT
        return [Act(ee(2), 0b1001, ("release", 2, 30, 0), vlow=1)]
    if name == "stop":                  # a new button in the first word
        return [Act(ee(3), 0b0001, ("add", 1, 25, 0.7)), Act(ee(2), 0b0011, ("tap", 16.0))]
    if name == "rates":
        return [Act(ee(0), 0b0001, ("release", 3, 40, 0), vlow=0), Act(ee(1), 0b0010, ("release", 3, 78, 0.5), vlow=1),
                Act(ee(2), 0b0100, ("release", 4, 13, 1.0), vlow=0), Act(ee(3), 0b1000, ("release", 3, 2, 0), vlow=1)]
    if name in ("buttons_a", "buttons_b"):
        masks = range(1, 9) if name == "buttons_a" else range(9, 16)
        return [Act(ee(2 + m % 2), m, ("tap", 15.5 + m % 5), vlow=low()) for m in masks]
    if name == "chain":                 # one encoder over the ends of its counter, then the other OVR cases
        e, acts = ee(2, sync=0xFFFD, serial=0x80000000), []
        e.config |= 0xC00
        for sync in (None, None, None, None, 0xFFFF, None, 0xFFFF):
            if sync is not None:
                e.sync = sync
            acts.append(Act(copy.copy(e), rng.randrange(1, 15), ("tap", 17.0)))
            e.sync, e.config = e.updated()
        acts.append(Act(ee(3, sync=0xFFFF, config=0x65A5), 0b0011, ("tap", 17.0)))     # OVR0 only
        acts.append(Act(ee(3, sync=0xFFFF, config=0x6BFF), 0b0100, ("tap", 17.0)))     # OVR1 only
        acts.append(Act(ee(3, sync=0x00FF, config=0x6C00), 0b1000, ("tap", 17.0)))     # a carry, no wrap
        return acts
    if name == "content":               # all zeros, all ones, and the seed
        return [Act(ee(3, serial=0, seed=0), 15, ("tap", 16.0)),
                Act(ee(3, serial=0xFFFFFFFF, seed=0xFFFFFFFF), 15, ("tap", 16.0), vlow=1),
                Act(ee(2, key=0, sync=0xFFFF, config=0x4000, serial=0xF0000000), 0b0001, ("release", 2, 1, 0)),
                Act(ee(2, key=2 ** 64 - 1, sync=0xFFFE, config=0x5FFF), 0b1111, ("release", 2, 50, 0))]
    if name == "release":
        return [Act(ee(0), 0b0111, ("release", 2, 78, 12), partial=[(1, 30, 0b0101), (2, 9, 0b0001)]),   # in the guard
                Act(ee(1), 0b1011, ("release", 2, 78, 120), partial=[(1, 78, 0b1000)]),                # while blanked
                Act(ee(3), 0b1110, ("release", 2, 77, 1), partial=[(2, 3, 0b0010)]),
                Act(ee(0), 0b0100, ("tap", 19.0))]
    if name == "abort_a":
        return [Act(ee(0), 0b0001, ("add", 1, 5, 0.3)), Act(ee(1), 0b0101, ("add", 1, 30, 1.7)),
                Act(ee(2), 0b0111, ("add", 2, 69, 2.4)), Act(ee(3), 0b1111, ("release", 2, 40, 0))]
    if name == "abort_b":               # in the guard time, then in a blanked word
        return [Act(ee(0), 0b1000, ("add", 2, 78, 14)), Act(ee(3), 0b1001, ("add", 1, 78, 260)),
                Act(ee(1), 0b1101, ("release", 1, 60, 0))]
    if name == "bounce":
        acts = [Act(ee(3), bounce(rng, 0, 0b0010), ("tap", 18.0)),
                Act(ee(2), [(0.0, 0b0001), (2.5, 0b0101), (5.5, 0b1101)], ("release", 1, 40, 0)),
                Act(ee(3), [(0.0, 0b1000), (4.0, 0b1111)], ("tap", 16.0)),
                Act(ee(3), 0b0010, ("add", 1, 44, 0.1)),
                Act(ee(3), bounce(rng, 0b0010, 0b0011), ("release", 1, 70, 0))]
        return acts
    assert name.startswith("random")
    acts, held = [], 0
    for i in range(6):
        bsl = rng.randrange(4)
        new = rng.choice([m for m in range(1, 16) if m & held == held and m != held])
        lev = bounce(rng, held, new) if rng.random() < 0.5 else new
        vl = acts[-1].vlow if held else low()
        # A word's last pulse is 78; the next slot is more than 27 typical elements later.
        where = rng.choice([rng.randrange(4, 71), RISES])
        extra = rng.uniform(5, 14) if where == RISES else rng.uniform(0, 2.5)
        if new != 15 and i < 5 and rng.random() < 0.4:
            end, held = ("add", rng.randrange(1, 3), where, extra), new
        else:
            end, held = ("release", rng.randrange(1, 4 if bsl else 3), where, extra), 0
            if rng.random() < 0.3:
                end = ("tap", rng.uniform(15.5, 20))
        acts.append(Act(ee(bsl), lev, end, vlow=vl))
    return acts


LONG = ["rates", "buttons_a", "buttons_b", "chain", "content", "release", "bounce", "random1", "random2", "random3"]
REAL = ["repeat"]


def judge(name, clk_hz, kinds=None):
    acts = script(name)
    bad = [t for k, t in examine(run_fw(acts, clk_hz), acts) if kinds is None or k in kinds]
    assert not bad, "%d faults: %s" % (len(bad), "; ".join(bad[:6]))


NOT_TIMING = ("line", "words", "content", "stop", "outbox")


# ---------------------------------------------------------------- the firmware's tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_hcs301_fits(clk_hz):
    _, _, words = pj.assemble(firmware(), clk_hz, max_words=512)
    assert words <= 512
    pj.assemble(firmware(), LOW, max_words=512)
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), firmware(), "--check-timing"],
                       capture_output=True, text=True, timeout=120)          # as the file stands, no -D
    for ok, report in (pj.check_timing(firmware(), clk_hz), (p.returncode == 0, p.stdout + p.stderr)):
        assert ok, report
        assert not any(w in report for w in ("LATE", "UNBOUNDED", "LIMIT")), report


@pytest.mark.parametrize("name", LONG)
def test_hcs301_decodes(name):
    judge(name, LOW, NOT_TIMING)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", REAL)
def test_hcs301_decodes_real_clock(name, clk_hz):
    judge(name, clk_hz, NOT_TIMING)


@pytest.mark.parametrize("name,clk_hz", [("rates", LOW), ("bounce", LOW), ("tap", pj.CLOCKS[0]),
                                         ("tap", pj.CLOCKS[1]), ("slow", pj.CLOCKS[0])])
def test_hcs301_timing(name, clk_hz):
    judge(name, clk_hz)


@pytest.mark.parametrize("name,clk_hz", [("abort_a", LOW), ("abort_b", LOW), ("stop", pj.CLOCKS[0])])
def test_hcs301_errors(name, clk_hz):
    """A new button in the middle of a transmission: the code word stops at
    once and a new activation follows (KR35.14). The one incoming event the
    source gives a required reaction to; the encoder receives no check."""
    judge(name, clk_hz)


def test_hcs301_broken():
    for name in ("repeat", "abort_a"):
        acts = script(name)
        rec = run_fw(acts, LOW)
        assert not examine(rec, acts), examine(rec, acts)[:4]
        for what, copy_ in broken_copies(rec, acts):
            assert examine(copy_, acts), "a broken copy passed: " + what


# ---------------------------------------------------------------- broken copies

def with_edges(rec, edges):
    r = copy.copy(rec)
    r.edges = edges
    return r


def from_pulses(pulses):
    return [(0, 0)] + [x for r, f in pulses for x in ((int(round(r)), 1), (int(round(f)), 0))]


def broken_copies(rec, acts):
    """[(what, recording)]: each is wrong for any firmware the sheet allows.
    Every edit is placed from the recording's own edges and the limit it
    breaks, not from where a typical firmware would put them."""
    out = []
    bursts = receive([x for x in rec.edges if x[0] > 0], rec.t_end)
    whole = [i for i, b in enumerate(bursts) if b.whole]
    all_p = [list(b.pulses) for b in bursts]

    def make(ps):
        return with_edges(rec, from_pulses([p for b in ps for p in b]))

    def edit(i, j, p):
        ps = [list(b) for b in all_p]
        ps[i][j] = p
        return make(ps)

    assert not examine(make(all_p), acts), "the unedited copy must pass"
    for i in (whole[0], whole[-1]):
        b = bursts[i]
        for bit in (0, 15, 27, 28, 31, 32, 59, 60, 63, 64, 65):
            r, f = b.pulses[12 + bit]
            # the middle third of the bit is the bit
            out.append(("word %d bit %d inverted" % (i, bit), edit(i, 12 + bit, (r, r + (2 if b.bits[bit] else 1) * b.te))))
        # a falling edge moved from its nominal place to half as far again as the limit
        for j in (0, 11, 40, 77):
            want = nominal(j) + (1 if j < 12 or b.bits[j - 12] else 2)
            for s in (-1, 1):
                out.append(("word %d pulse %d ends %+.2f TE off" % (i, j + 1, s * 0.15),
                            edit(i, j, (b.pulses[j][0], b.start + (want + s * 1.5 * EDGE_TOL) * b.te))))
        ps = [list(x) for x in all_p]
        del ps[i][3]
        out.append(("word %d without preamble pulse 4" % i, make(ps)))
        ps = [list(x) for x in all_p]
        del ps[i][-1]
        out.append(("word %d without its last bit" % i, make(ps)))
        ps = [list(x) for x in all_p]
        del ps[i]
        out.append(("word %d missing" % i, make(ps)))
    out.append(("PWM inverted", with_edges(rec, [(c, 1 - v) for c, v in rec.edges])))
    # one word too many after the last release, in the slot it would have
    a, b = acts[-1], bursts[-1]
    d = a.one_in * WORD_TE * b.te
    more = make(all_p + [[(r + d, f + d) for r, f in b.pulses]])
    more.t_end = max(rec.t_end, more.edges[-1][0] + 1)
    out.append(("a word after the last button is up", more))
    for k in range(len(rec.out)):
        r = copy.copy(rec)
        r.out = bytes(x ^ (1 if i == k else 0) for i, x in enumerate(rec.out))
        out.append(("outbox byte %d" % k, r))
    if len(acts) == 1:
        press, ms, first = rec.presses[0], rec.clk / 1000.0, bursts[0].start
        t_min, _, t_max, one_in = RATES[acts[0].ee.bsl]
        for lim, s in ((TTD_MS[0], -1), (TTD_MS[1], 1)):       # 0.05 ms outside the limit
            d = press + (lim + s * 0.05) * ms - first
            r = make([[(x + d, y + d) for x, y in p] for p in all_p])
            r.t_end = rec.t_end + max(0, int(d)) + 1
            out.append(("first word %+.2f ms outside its limit" % (s * 0.05), r))
        for te, s in ((t_min, 0.99), (t_max, 1.01)):          # the whole line stretched about P1
            k = te * s * 1e-6 * rec.clk / bursts[0].te
            r = make([[(first + (x - first) * k, first + (y - first) * k) for x, y in p] for p in all_p])
            r.t_end = max(rec.t_end, r.edges[-1][0] + 1)
            out.append(("TE of %.1f us" % (te * s), r))
        for s in (-1, 1):                                     # the second word 0.5 TE outside its slot
            p = bursts[0]
            d = p.start + (one_in * WORD_TE + s * (SLOT_TOL + 0.5)) * p.te - bursts[1].start
            r = make([all_p[0]] + [[(x + d, y + d) for x, y in q] for q in all_p[1:]])
            r.t_end = rec.t_end + max(0, int(d)) + 1
            out.append(("second word %+.1f TE outside its slot" % (s * 0.5), r))
    for i, a in enumerate(acts):
        if a.end[0] == "add" and i + 1 < len(rec.presses):
            lim, te = rec.presses[i + 1] + STOP_TE * a.te * rec.clk, a.te * rec.clk
            # any right firmware is low at the limit and until its next first word
            out.append(("activation %d still sending at the stop limit" % (i + 1),
                        with_edges(rec, pj.invert(rec.edges, int(lim - te / 2), int(lim + te / 2)))))
    return out


# ---------------------------------------------------------------- the judge's own encoder

class Device:
    """An HCS301 as the sheet describes it, driven by events. The arguments
    place it anywhere inside the sheet's limits; `wrong` names one mistake."""

    def __init__(self, clk, images, te=0.5, ttd=15.0, sample=10.0, jitter=0.0, slot=0.0, stop=1.0, wrong=None, seed=1):
        self.clk, self.images, self.te_at, self.ttd, self.sample = clk, list(images), te, ttd, sample
        self.jitter, self.slot, self.stop, self.wrong = jitter, slot, stop, wrong
        self.rng = random.Random(seed)
        self.state, self.due, self.queue = "idle", INF, []
        self.level, self.trace, self.out, self.out_at = 0, [(0, 0)], b"", []

    def put(self, c, v):
        if v != self.level:
            self.level = v
            self.trace.append((c, v))

    def step(self, c, buttons, vlow):
        w = self.wrong
        while self.queue and c >= self.queue[0][0]:
            t, v = self.queue.pop(0)
            self.put(t, v)
        if self.state == "idle":
            if buttons:
                self.begin(c)
        elif self.state == "wait":
            if c >= self.due:
                self.activate(c, buttons, vlow)
        elif self.state == "send":
            if buttons & ~self.mask and w != "ignores a new button" and not (w == "looks once a word" and c < self.next):
                te = self.typ
                lim = c + int(self.stop * te) if w != "stops late" else c + int(9 * te)
                self.queue = [x for x in self.queue if x[0] <= lim]
                last = self.queue[-1][1] if self.queue else self.level
                if last:
                    self.queue.append((lim, 0))
                if w == "stops high":
                    self.queue = [(c, 1), (c + int(8 * te), 0)]
                if w == "no new activation":
                    self.state, self.due = "off", INF
                else:
                    self.begin(c)
            elif c >= self.next:
                if w == "takes the buttons again" and buttons:
                    self.mask = buttons
                if not buttons and not (w == "one word too many" and not self.extra):
                    self.state = "idle"
                else:
                    self.extra |= not buttons
                    self.word(self.start + self.pitch)
            elif w == "cuts the word on release" and not buttons and self.queue:
                self.queue = [(c, 0)]
                self.state = "idle"
        self.due2 = min([self.due if self.state == "wait" else self.next if self.state == "send" else INF]
                        + [t for t, _ in self.queue[:1]])

    def begin(self, c):
        self.press, self.state = c, "wait"
        self.due = c + int(self.sample * self.clk / 1000)

    def activate(self, c, buttons, vlow):
        w = self.wrong
        self.mask, self.vlow, self.extra = buttons, vlow, False
        if not buttons or not self.images:
            self.state = "idle"
            return
        e = self.ee = copy.copy(self.images.pop(0))
        rates = RATES[e.bsl if w != "BSL0 and BSL1 swapped" else (e.bsl >> 1 | (e.bsl & 1) << 1)]
        self.typ = RATES[e.bsl][1] * 1e-6 * self.clk
        self.te = (rates[0] + self.te_at * (rates[2] - rates[0])) * 1e-6 * self.clk
        self.one_in = rates[3] if w != "sends every word" else 1
        self.pitch = (self.one_in * WORD_TE + self.slot) * self.te
        rec = e.record(buttons)
        if w == "no OVR":
            rec = rec[:3] + bytes([e.config >> 8])
        if w == "wrong record":
            rec = rec[:1] + e.sync.to_bytes(2, "little") + rec[3:]
        self.out += rec
        late = int((self.ttd + 5) * self.clk / 1000) if w == "late record" else 0
        self.out_at += [(self.press + late) if late else c] * 4
        self.count, self.state = 0, "send"
        self.word(self.press + self.ttd * self.clk / 1000)

    def value(self):
        e, w, m, rpt = self.ee, self.wrong, self.mask, 1 if self.count else 0
        v = e.word(m, self.vlow, rpt)
        code, hop = button_code(m), v & 0xFFFFFFFF
        p = e.plaintext(m)
        if w == "counts after sending":
            p = p & 0xFFFF0000 | e.sync
        if w == "no OVR":
            p = p & 0xF000FFFF | (e.config & 0xFFF) << 16
        if w == "buttons S0 to S3 in pin order":
            code, p = m, p & 0x0FFFFFFF | m << 28
        if w in ("counts after sending", "no OVR", "buttons S0 to S3 in pin order"):
            hop = e.seed if m == 15 else keeloq_encrypt(p, e.key)
        if w == "527 rounds":
            hop = keeloq_encrypt(p, e.key, 527)
        if w == "key bytes reversed":
            hop = keeloq_encrypt(p, int.from_bytes(e.key.to_bytes(8, "little"), "big"))
        if w == "seed never sent":
            hop = keeloq_encrypt(p, e.key)
        if w == "new hop in every word":
            hop = keeloq_encrypt((p + self.count) & 0xFFFFFFFF, e.key)
        v = hop | (e.serial & 0xFFFFFFF) << 32 | code << 60 | self.vlow << 64 | rpt << 65
        if w == "32-bit serial number":
            v = v & ~(0xF << 60) | (e.serial >> 28) << 60
        if w == "RPT never set":
            v &= ~(1 << 65)
        if w == "RPT always set":
            v |= 1 << 65
        if w == "VLOW inverted":
            v ^= 1 << 64
        if w == "VLOW and RPT swapped":
            v = v & ((1 << 64) - 1) | rpt << 64 | self.vlow << 65
        if w == "most significant bit first":
            v = int("{:066b}".format(v)[::-1], 2)
        if w == "bits inverted":
            v ^= (1 << 66) - 1
        return v

    def word(self, start):
        v, te, q = self.value(), self.te, []
        for i in range(RISES):
            if i < 12:
                high = 1
            else:
                high = 1 if v >> (i - 12) & 1 else 2
            j = lambda: self.rng.choice((-1, 1)) * self.jitter        # noqa: E731
            at = nominal(i) + (j() if 0 < i < RISES - 1 else 0)       # the two edges TE is measured by
            q.append((int(round(start + at * te)), 1))
            q.append((int(round(start + (nominal(i) + high + j()) * te)), 0))
        if self.wrong == "header of 9 TE":
            q = [(t - int(te), x) if k >= 24 else (t, x) for k, (t, x) in enumerate(q)]
        if self.wrong == "11 preamble pulses":
            q = q[2:]
        self.queue += q
        self.start, self.count = start, self.count + 1
        self.next = start + self.pitch - 0.8e-3 * self.clk        # the last look at the buttons


class FakeRig:
    """The Rig interface for a Device, moved from event to event."""

    def __init__(self, dev, clk):
        self.dev, self.clk_hz, self.cycle, self.ext, self.moved = dev, clk, 0, {}, False

    @property
    def trace(self):
        return [(self.cycle, self.dev.level << PWM)]

    def set_ext(self, pin, v):
        self.moved |= self.ext.get(pin, 0) != v
        self.ext[pin] = v


def run_model(acts, clk=pj.CLOCKS[0], **kw):
    dev = Device(clk, [a.ee for a in acts], **kw)
    rig, p = FakeRig(dev, clk), Presser(acts, clk)
    while not p.done and rig.cycle < 60 * clk:
        rig.moved = False
        p(rig)
        dev.step(rig.cycle, sum(rig.ext.get(S0 + k, 0) << k for k in range(4)), rig.ext.get(VLOW, 0))
        p(rig)
        if p.done:
            break
        rig.cycle = rig.cycle + 1 if rig.moved else max(rig.cycle + 1, int(min(p.due, dev.due2, 60 * clk)))
    return Recording(clk, dev.trace, p.presses, dev.out, dev.out_at, rig.cycle)


# right devices: at each end and in the middle of every limit of the sheet
RIGHT = {
    "typical": dict(te=(400 - 260) / 400, ttd=15.0, sample=10.0),
    "fast": dict(te=0.0, ttd=10.0, sample=6.0, jitter=0.095, slot=-1.95, stop=0.0),
    "slow": dict(te=1.0, ttd=26.0, sample=15.0, jitter=0.095, slot=1.95, stop=5.95),
    "slow, early": dict(te=1.0, ttd=10.0, sample=6.0, slot=-1.9, stop=3.0),
    "fast, late": dict(te=0.0, ttd=26.0, sample=15.0, jitter=0.06, slot=1.9, stop=5.9),
    "middle": dict(te=0.5, ttd=18.0, sample=10.5, jitter=0.03, slot=0.0, stop=3.0),
}
ALL = LONG + REAL + ["tap", "slow", "stop", "abort_a", "abort_b"]

WRONG = ["counts after sending", "no OVR", "buttons S0 to S3 in pin order", "527 rounds", "key bytes reversed",
         "seed never sent", "new hop in every word", "32-bit serial number", "RPT never set", "RPT always set",
         "VLOW inverted", "VLOW and RPT swapped", "most significant bit first", "bits inverted", "header of 9 TE",
         "11 preamble pulses", "BSL0 and BSL1 swapped", "sends every word", "ignores a new button", "looks once a word",
         "stops late", "stops high", "no new activation", "takes the buttons again", "one word too many",
         "cuts the word on release", "wrong record", "late record"]


def test_hcs301_selfcheck_vectors():
    """The data sheet prints no code word or cipher vector. The cipher's: a
    printed one (KR35.23), one from an HCS301-compatible chip (KR35.24)."""
    for key, plain, cipher in ((0x5CEC6701B79FD949, 0xF741E2DB, 0xE44F4CDF),
                               (0x5CEF6603971DD949, 0xF741E2DB, 0xBBB828BC),
                               (0xBEEFDEADBEEFDEAD, 0x2000C022, 0x054C90C2)):
        assert keeloq_encrypt(plain, key) == cipher and keeloq_decrypt(cipher, key) == plain
    # The algebraic form printed beside the table gives the same function (KR35.21).
    for i in range(32):
        x0, x1, x2, x3, x4 = (i >> k & 1 for k in range(5))
        anf = (x4 & x3 & x2) ^ (x4 & x3 & x1) ^ (x4 & x2 & x0) ^ (x4 & x1 & x0) ^ (x4 & x2) ^ (x4 & x0) \
            ^ (x3 & x2) ^ (x3 & x0) ^ (x2 & x1) ^ (x1 & x0) ^ x1 ^ x0
        assert anf == NLF >> i & 1
    # The worked example of TASK.md: the chip's vector as a whole code word.
    e = Eeprom(0xBEEFDEADBEEFDEAD, 0xC021, 0x6000, 0x81234567, 0x89ABCDEF)
    assert e.image().hex() == "addeefbeaddeefbe21c0006067452381efcdab89"
    assert e.plaintext(1) == 0x2000C022 and e.record(1).hex() == "0222c060"
    assert e.word(1, 0, 0) == 0x21234567054C90C2 and e.word(1, 1, 1) == 0x321234567054C90C2
    assert e.word(15, 0, 0) == 0xF123456789ABCDEF
    # Table 8-4's own sums: 23 + 10 + 96 + 102 + 39 = 270 TE (KR35.10).
    assert nominal(77) == REF_TE and REF_TE + 3 + 39 == WORD_TE
    # and the encoder and the receiver on that word
    a = [Act(e, 1, ("release", 2, 40, 0))]
    rec = run_model(a)
    assert [b.value for b in receive(rec.edges, rec.t_end)] == [e.word(1, 0, 0), e.word(1, 0, 1)]


@pytest.mark.parametrize("who", sorted(RIGHT))
def test_hcs301_selfcheck_model(who):
    """Right devices at the limits pass every script; every broken copy of
    their recordings fails."""
    for clk in (LOW, pj.CLOCKS[0]):
        for name in ALL:
            acts = script(name)
            bad = examine(run_model(acts, clk, **RIGHT[who]), acts)
            assert not bad, "%s at %d Hz: %s" % (name, clk, bad[:4])
        for name in ("repeat", "abort_a"):
            acts = script(name)
            rec = run_model(acts, clk, **RIGHT[who])
            copies = broken_copies(rec, acts)
            assert len(copies) > 40
            for what, c in copies:
                assert examine(c, acts), "%s: a broken copy passed: %s" % (name, what)


@pytest.mark.parametrize("wrong", WRONG)
def test_hcs301_selfcheck_wrong_devices(wrong):
    """A device with one mistake fails the scripts the firmware must pass."""
    caught = [n for n in ALL if examine(run_model(script(n), wrong=wrong), script(n))]
    assert caught, "no script catches a device that " + wrong


@pytest.mark.parametrize("limit,kw", [("samples too early", dict(sample=5.0)), ("samples too late", dict(sample=16.0, ttd=20.0)),
                                      ("starts too early", dict(ttd=9.9, sample=8.0)), ("starts too late", dict(ttd=26.1)),
                                      ("TE too long", dict(te=1.01)), ("TE too short", dict(te=-0.01)),
                                      ("edges off", dict(jitter=0.12)), ("slots off", dict(slot=2.3))])
def test_hcs301_selfcheck_limits(limit, kw):
    caught = [n for n in ALL if examine(run_model(script(n), **kw), script(n))]
    assert caught, "no script catches a device that " + limit


def test_hcs301_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for name in ("tap", "stop"):
        acts = script(name)
        assert examine(run_fw(acts, LOW, str(null)), acts)


# ---------------------------------------------------------------- the RTL run

def rtl_parts(clk_hz):
    """(activation, cycles, button model, check) of rtl_case, which describes them."""
    rng = random.Random("hcs301 rtl")
    act = Act(rand_eeprom(rng, 3), 0b1010, ("tap", 17.0), vlow=1)
    on, off = int(0.001 * clk_hz), int(0.018 * clk_hz)
    state = {"mask": None}

    def fingers(rig):
        m = act.mask if on <= rig.cycle < off else 0
        if m != state["mask"]:
            if state["mask"] is None:
                rig.set_ext(VLOW, act.vlow)
            state["mask"] = m
            for k in range(4):
                rig.set_ext(S0 + k, m >> k & 1)

    def check(rig):
        press = min(c for k in range(4) for c, v in rig.edges(S0 + k) if v)
        rec = Recording(rig.clk_hz, rig.edges(PWM), [press], bytes(rig.out[0]), None, rig.cycle)
        bad = examine(rec, [act])
        assert not bad, bad[:6]

    return act, int(0.0664 * clk_hz), fingers, check


def rtl_case(clk_hz=RTL_CLK_HZ):
    """One short press (S1 and S3 from 1 ms to 18 ms) and one code word at the
    fastest rate, at 2.5 MHz. The inbox holds the first 16 bytes of the image,
    all that this press needs; the seed is never sent. 66.4 ms: the latest
    allowed word ends 65.0 ms after the start."""
    act, cycles, fingers, check = rtl_parts(clk_hz)
    _, _, words = pj.assemble(firmware(), clk_hz, max_words=512)
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(act.ee.image()[:16]), models=[fingers],
                cycles=cycles, drain=True, max_words=512 if words > 256 else 256,
                pins={"pwm": PWM, "s0": S0, "s1": S0 + 1, "s2": S0 + 2, "s3": S0 + 3, "vlow": VLOW}, check=check)


class RtlRig(FakeRig):
    """A Device under the RTL run's button model, cycle by cycle."""

    def __init__(self, dev, clk):
        super().__init__(dev, clk)
        self.seen, self.out = {}, {0: b"", 1: b""}

    def set_ext(self, pin, v):
        super().set_ext(pin, v)
        self.seen.setdefault(pin, []).append((self.cycle, v))

    def edges(self, pin):
        return self.dev.trace if pin == PWM else self.seen[pin]


@pytest.mark.parametrize("who", sorted(RIGHT))
def test_hcs301_selfcheck_rtl(who):
    """The RTL run is long enough for the slowest right device, and its check
    fails when the word or a byte is wrong."""
    for wrong in (None, "counts after sending", "RPT always set", "wrong record"):
        act, cycles, fingers, check = rtl_parts(RTL_CLK_HZ)
        dev = Device(RTL_CLK_HZ, [act.ee], wrong=wrong, **RIGHT[who])
        rig = RtlRig(dev, RTL_CLK_HZ)
        while rig.cycle < cycles:
            fingers(rig)
            dev.step(rig.cycle, sum(rig.ext.get(S0 + k, 0) << k for k in range(4)), rig.ext.get(VLOW, 0))
            rig.cycle += 1
        rig.out[0] = dev.out
        if wrong is None:
            check(rig)
        else:
            with pytest.raises(AssertionError):
                check(rig)


def test_hcs301_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
