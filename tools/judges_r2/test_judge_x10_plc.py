"""Hidden judge for R2-15, x10_plc: the O.E.M. side of an X-10 two-way power
line interface (TW523; the PL513 is the same without the receive output).

The firmware is an X-10 controller. The host gives it codes to send; it puts
them on TX as 1 ms envelopes timed from the zero crossing square wave ZC,
reads the TW523's "X-10 received" output RX, compares what comes back while it
sends with what it sent (the source's collision detection), hands every other
code it hears to the host, and starts only on a free line.

This file holds:
- read_tx(): the judge's decoder of TX, written from the technical note,
  working on the recorded edges of TX and ZC alone;
- Line: the TW523 and the power line behind it, on the pins ZC, RX and TX
  only (zero crossings up to 100 us late, the receive output in step with the
  second block of a pair, every third block of a Bright or Dim run, another
  transmitter, a two-way module that answers a Status Request);
- Script: the host;
- checks of the frames, the source's timing limits, the free-line rule and the
  records in the outbox;
- self-checks without firmware: the source's two worked examples, a device in
  Python that follows the task sheet at both ends and in the middle of every
  limit (it must pass), broken copies and faulty devices (each must fail), and
  a firmware that only halts (it must fail).

The line runs at 60 Hz, so a pair of blocks lasts 0.37 s. One pair is run at
60 MHz and one at 50 MHz; everything longer runs at 300 kHz (RTL_CLK_HZ) with
the wire timing unchanged, as TASK.md says.
"""

import collections
import heapq
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/x10_plc.s"
RTL_CLK_HZ = 300_000

ZC, RX, TX = 11, 12, 21                 # ui3, ui4, uo5

HALF_US = 1e6 / 120                     # half a power line cycle at 60 Hz
PHASES = (0.0, 1e6 / 360, 1e6 / 180)    # the three phases: 0, 2.778, 5.556 ms
START_TOL = 50.0                        # an envelope starts within 50 us of its place
W_MIN, W_MAX = 950.0, 1100.0            # 1 ms -50 +100 us
BLOCK = 22                              # half cycles of one block (11 cycles)
SILENCE = 6                             # half cycles between transmissions (3 cycles)
START_LATEST = 4                        # half cycles more the firmware may take to start
RECORD_LATEST = 4                       # half cycles after a block in which its record is due
FIRST_US = 2000.0                       # the first zero crossing after reset

DIM, BRIGHT = 0b01001, 0b01011
EXT_CODE, EXT_DATA = 0b01111, 0b11001
STATUS_ON, STATUS_OFF, STATUS_REQ = 0b11011, 0b11101, 0b11111
KEYS = [k for k in range(32) if k not in (EXT_CODE, EXT_DATA)]
REC_CODE, REC_OK, REC_CORRUPT, REC_BAD = 0x10, 0x20, 0x21, 0x30


# ---------------------------------------------------------------- the code

def block_bits(house, key):
    """The 22 half cycles of one block: the start code 1110, then H1 H2 H4 H8
    and D1 D2 D4 D8 D16, each true and then complemented (figure 4). house and
    key are the printed codes, first printed bit most significant."""
    out = [1, 1, 1, 0]
    for v, n in ((house, 4), (key, 5)):
        for i in range(n - 1, -1, -1):
            b = (v >> i) & 1
            out += [b, 1 - b]
    return out


def block_code(bits):
    """(house, key) of 22 half cycles, or a string saying what is wrong."""
    if list(bits[:4]) != [1, 1, 1, 0]:
        return "start code %s" % "".join(map(str, bits[:4]))
    v = 0
    for i in range(9):
        a, b = bits[4 + 2 * i], bits[5 + 2 * i]
        if a == b:
            return "bit %d of the code is sent as %d%d, not true and complement" % (i + 1, a, b)
        v = (v << 1) | a
    return v >> 5, v & 31


# ---------------------------------------------------------------- the decoder of TX

Tx = collections.namedtuple("Tx", "start codes")       # first half cycle, [(house, key), ...]


class Reading:
    def __init__(self):
        self.groups = []        # Tx: blocks that follow each other without a gap
        self.framing = []       # what is not an X-10 block
        self.timing = []        # what breaks a limit of the technical note

    def sent(self):
        """[(house, key, blocks)] of the transmissions."""
        return [(g.codes[0][0], g.codes[0][1], len(g.codes)) if len(set(g.codes)) == 1
                else tuple(g.codes) for g in self.groups]

    def clean(self):
        return not self.framing and not self.timing


def read_tx(edges, zc, clk_hz):
    """Decode TX from its edges [(cycle, level)] and the cycles of the ZC
    edges. A limit is widened by one clock cycle, the rounding of an edge."""
    us = clk_hz / 1e6
    r = Reading()
    n = len(zc)
    seen = [dict() for _ in range(n)]
    slack = 1.0 / us + 1e-6
    if edges and edges[0][1] == 1:
        r.timing.append("TX is high at the start of the recording")
    if edges and edges[-1][1] == 1:
        r.timing.append("TX is still high at the end of the recording")
    i = 0
    for start, length, level in pj.pulses(edges):
        if not level:
            continue
        while i + 1 < n and start >= zc[i + 1] - 500 * us:
            i += 1
        off = (start - zc[i]) / us
        if off < -500:
            r.framing.append("an envelope at cycle %d, before the first zero crossing" % start)
            continue
        ph = min(range(3), key=lambda p: abs(off - PHASES[p]))
        where = "half cycle %d, envelope %d" % (i, ph + 1)
        if ph in seen[i]:
            r.timing.append("%s: a second one at %.1f us" % (where, off))
            continue
        seen[i][ph] = off
        if abs(off - PHASES[ph]) > START_TOL + slack:
            r.timing.append("%s starts %.1f us after the ZC edge, its place is %.1f +- %.0f us"
                            % (where, off, PHASES[ph], START_TOL))
        w = length / us
        if not W_MIN - slack <= w <= W_MAX + slack:
            r.timing.append("%s is %.1f us wide, allowed %.0f to %.0f" % (where, w, W_MIN, W_MAX))
    bits = []
    for i, s in enumerate(seen):
        bits.append(1 if 0 in s else 0)
        if s and len(s) < 3:
            r.timing.append("half cycle %d has envelope(s) %s, a binary 1 has all three"
                            % (i, ", ".join(str(p + 1) for p in sorted(s))))
    i = 0
    cur = None
    while i < n:
        if not bits[i]:
            cur = None
            i += 1
            continue
        chunk = bits[i:i + BLOCK]
        code = block_code(chunk) if len(chunk) == BLOCK else "cut off by the end of the recording"
        if isinstance(code, str):
            r.framing.append("block at half cycle %d: %s (%s)" % (i, code, "".join(map(str, chunk))))
            cur = None
        elif cur is None:
            cur = Tx(i, [code])
            r.groups.append(cur)
        else:
            cur.codes.append(code)
        i += BLOCK
    return r


# ---------------------------------------------------------------- the TW523 and the power line

Out = collections.namedtuple("Out", "start bits own clean")      # a block on RX; bits None: held back


class Line:
    """The other side of the pins, a model(rig) that uses rig.cycle, rig.level
    and rig.set_ext alone. Half cycle i begins at ZC edge i.

    ZC: a square wave, each edge 0 to 100 us after the true zero crossing
    (jitter: 'none', 'max', 'alt', 'rand'), low before the first edge.
    RX: high at rest; a 1 is low from 50..200 us to 1000..1300 us after the
    true crossing. With junk=True RX moves at random outside 450..750 us after
    each ZC edge. A block comes out in step with the block after the one it
    copies, of a run of equal blocks the first and then every third.
    """

    def __init__(self, clk_hz, n_half, jitter="rand", seed=1, junk=False, stray=()):
        self.us = us = clk_hz / 1e6
        rng = self.rng = random.Random(seed)
        self.n = n_half
        self.true = [FIRST_US + i * HALF_US for i in range(n_half + 1)]
        d = {"none": lambda i: 0.0, "max": lambda i: 100.0, "alt": lambda i: 100.0 * (i & 1),
             "rand": lambda i: rng.uniform(0, 100)}[jitter]
        self.zc_us = [t + d(i) for i, t in enumerate(self.true)]
        self.zc = [int(round(t * us)) for t in self.zc_us]
        self.junk = junk
        self.stray = set(stray)
        self.foreign = {}               # half cycle: 1 where the other transmitter sends a burst
        self.foreign_end = -1
        self.mut = collections.deque()  # what is done to the coming RX blocks: None, "none", [bits to flip]
        self.replies = {}               # (house, key): (gap, house, key), the two-way module
        self.outs = []                  # Out, in order
        self.em = None                  # (start, bits) on RX now
        self.cand = None                # (half cycle, bits) ready to come out
        self.rx_block = None            # (start, [bits]) being heard
        self.prev = None                # (end, code, run) of the last whole block heard
        self.hc = -1                    # half cycle now
        self.heap = []
        self.seq = 0
        for i in range(n_half):
            self.at(self.zc[i], self.on_zc, i)
        self.wave(0)
        self.next = 0

    def at(self, c, f, *a):
        heapq.heappush(self.heap, (int(c), self.seq, f, a))
        self.seq += 1

    def __call__(self, rig):
        c = rig.cycle
        if c < self.next:
            return
        if c == 0:                      # also while a bench still loads the program
            rig.set_ext(ZC, 0)
            rig.set_ext(RX, 1)
            return
        h = self.heap
        while h and h[0][0] <= c:
            _, _, f, a = heapq.heappop(h)
            f(rig, *a)
        self.next = h[0][0] if h else 1 << 60

    def set(self, rig, pin, v):
        rig.set_ext(pin, v)

    def on_zc(self, rig, i):
        self.hc = i
        rig.set_ext(ZC, (i + 1) & 1)
        self.at(self.zc[i] + 60 * self.us, self.on_gate, i)
        self.at(self.zc[i] + 500 * self.us, self.on_sample, i)

    def on_gate(self, rig, i):
        """60 us after the ZC edge: has the block started whose copy is due?"""
        if self.cand is not None:
            j, bits = self.cand
            self.cand = None
            own = bool(rig.level(TX))
            if j == i and (own or self.foreign.get(i)):
                m = self.mut.popleft() if self.mut else None
                if m == "none":
                    self.outs.append(Out(i, None, own, False))
                else:
                    b = [v ^ (1 if k in (m or ()) else 0) for k, v in enumerate(bits)]
                    self.outs.append(Out(i, b, own, not m))
                    self.em = (i, b)
                    self.wave(i, rig.cycle)
        self.wave(i + 1)

    def wave(self, i, now=0):
        """Put half cycle i of RX on the calendar."""
        if i >= self.n:
            return
        k = i - self.em[0] if self.em else -1
        bit = 1 if (0 <= k < BLOCK and self.em[1][k]) or i in self.stray else 0
        us, rng = self.us, self.rng
        if self.junk:
            if now == 0:                # the start bit is settled below, long before 450 us
                t = self.zc_us[i] - HALF_US + 850 if i else 300.0
                while t < self.zc_us[i] + 420:
                    self.at(t * us, self.set, RX, rng.randrange(2))
                    t += rng.uniform(60, 700)
                self.at((self.zc_us[i] + 750) * us, self.set, RX, rng.randrange(2))
            self.at((self.zc_us[i] + 450) * us, self.set, RX, 1 - bit)
            return
        if bit:
            self.at(max(now, (self.true[i] + rng.uniform(50, 200)) * us), self.set, RX, 0)
            self.at((self.true[i] + rng.uniform(1000, 1300)) * us, self.set, RX, 1)

    def on_sample(self, rig, i):
        """The receiver of the TW523 on the power line."""
        bit = 1 if rig.level(TX) or self.foreign.get(i) else 0
        if self.rx_block is None:
            if not bit:
                return
            self.rx_block = (i, [])
        start, bits = self.rx_block
        bits.append(bit)
        if len(bits) < BLOCK:
            return
        self.rx_block = None
        code = block_code(bits)
        if isinstance(code, str):
            self.prev = None
            return                      # not a valid X-10 code: nothing comes out
        run = 1
        if self.prev and self.prev[0] == start - 1 and self.prev[1] == code:
            run = self.prev[2] + 1
        self.prev = (i, code, run)
        if run % 3 == 1:
            self.cand = (i + 1, bits)
        if run == 2 and code in self.replies:
            gap, h, k = self.replies.pop(code)
            self.send(i + 1 + gap, h, k, 2)

    def busy(self):
        """A block is on RX or the other transmitter is not done: no step begins."""
        return (self.em is not None and self.hc < self.em[0] + BLOCK) or self.foreign_end >= self.hc

    def send(self, start, house, key, n):
        """The other transmitter sends n blocks from half cycle start on."""
        for b in range(n):
            for k, v in enumerate(block_bits(house, key)):
                if v:
                    self.foreign[start + b * BLOCK + k] = 1
        self.foreign_end = start + n * BLOCK - 1


def outputs_of(n):
    """Blocks on RX for a run of n blocks: with the 2nd, the 5th, the 8th..."""
    return (n - 2) // 3 + 1


# ---------------------------------------------------------------- the host

def records(data):
    """The outbox bytes as records: [(tuple of bytes, index of the last), ...]."""
    out, i = [], 0
    while i < len(data):
        n = 2 if (data[i] & 0xF0) == REC_CODE else 1
        out.append((tuple(data[i:i + n]), min(i + n, len(data)) - 1))
        i += n
    return out


class Script:
    """Steps, each begun when the records of the steps before it are in:
    ("tx", [(house, key, blocks)], [what is done to each RX block])
    ("rx", gap, (house, key), blocks, [mutations])   the other transmitter
    ("rxtx", gap, (house, key), [mutations], (house, key, blocks))   a command
        that comes in the middle of a block on RX
    ("poll", (house, key), (house, STATUS_REQ), gap, answer)."""

    def __init__(self, steps, line):
        self.steps = collections.deque(steps)
        self.line = line
        self.want = 0                   # records due by now
        self.cmds = []                  # commands given
        self.ready = []                 # the cycle by which each was in the inbox
        self.sent = 0                   # bytes given to the rig
        self.later = None               # (half cycle, command)
        self.next = 0
        self.done_hc = None

    def command(self, rig, *cmds):
        for h, k, n in cmds:
            rig.send([h, k, n])
            self.sent += 3
            self.cmds.append((h, k, n))

    def __call__(self, rig):
        c = rig.cycle
        if c < self.next:
            return
        self.next = c + int(50 * self.line.us)
        line = self.line
        if self.later and line.hc >= self.later[0]:
            self.command(rig, self.later[1])
            self.later = None
        while len(self.ready) < len(self.cmds) and self.sent - rig.pending() >= 3 * len(self.ready) + 3:
            self.ready.append(c)
        if self.later or len(records(rig.out[0])) < self.want or line.busy():
            return
        if not self.steps:
            if self.done_hc is None:
                self.done_hc = line.hc
            return
        s = self.steps.popleft()
        if s[0] == "tx":
            line.mut.extend(s[2] if len(s) > 2 else [None] * sum(outputs_of(n) for _, _, n in s[1]))
            self.command(rig, *s[1])
            self.want += len(s[1])
        elif s[0] == "rx":
            _, gap, (h, k), n, mut = s
            line.mut.extend(mut or [None] * outputs_of(n))
            line.send(line.hc + gap, h, k, n)
            self.want += outputs_of(n)
        elif s[0] == "rxtx":
            _, gap, (h, k), mut, cmd = s
            line.mut.extend((mut or [None]) + [None] * outputs_of(cmd[2]))
            line.send(line.hc + gap, h, k, 2)
            self.later = (line.hc + gap + BLOCK + 12, cmd)
            self.want += 2
        elif s[0] == "poll":
            _, (h, u), gap, ans = s
            line.replies[(h, STATUS_REQ)] = (gap, h, ans)
            line.mut.extend([None] * 3)
            self.command(rig, (h, u, 2), (h, STATUS_REQ, 2))
            self.want += 3


def half_cycles(steps, start=0):
    """Half cycles a run of `steps` may last when every limit is used up."""
    n = 12 + start
    for s in steps:
        if s[0] == "tx":
            n += sum(SILENCE + START_LATEST + 1 + BLOCK * c[2] for c in s[1]) + RECORD_LATEST + 2
        elif s[0] == "rx":
            n += s[1] + BLOCK * s[3] + RECORD_LATEST + 3
        elif s[0] == "rxtx":
            n += s[1] + 2 * BLOCK + SILENCE + START_LATEST + BLOCK * s[4][2] + RECORD_LATEST + 6
        else:
            n += 2 * (SILENCE + START_LATEST + 2 + 2 * BLOCK) + s[2] + 2 * BLOCK + RECORD_LATEST + 6
    return n


# ---------------------------------------------------------------- the checks

def zc_edges(rig):
    return [c for c, _ in rig.edges(ZC)[1:]]


def check_frames(rig, cmds):
    r = read_tx(rig.edges(TX), zc_edges(rig), rig.clk_hz)
    assert not r.framing, "on TX, not X-10: %s" % r.framing[:4]
    assert r.sent() == cmds, "commands (house, key, blocks) %s, read on TX %s" % (cmds, r.sent())
    return r


def check_timing(r):
    assert not r.timing, "TX timing: %s" % r.timing[:6]


def check_starts(rig, r, outs, ready, stray=()):
    """The free-line rule and the latest start. outs: blocks on RX."""
    zc = zc_edges(rig)
    ends = [o.start + BLOCK - 1 for o in outs if not o.own] + list(stray)
    for g, rdy in zip(r.groups, ready):
        last = max([-1] + [e for e in ends if e < g.start])
        over = [o.start for o in outs if not o.own and o.start <= g.start < o.start + BLOCK]
        assert not over, "transmission at half cycle %d starts during a block on RX (from %s)" % (g.start, over)
        free = g.start - last - 1
        assert free >= SILENCE, ("transmission at half cycle %d: %d free half cycles before it, "
                                 "at least %d needed" % (g.start, free, SILENCE))
        first = next((i for i, c in enumerate(zc) if c > rdy), len(zc))
        latest = max(last + 1 + SILENCE, first) + START_LATEST
        assert g.start <= latest, ("transmission starts at half cycle %d, the line was free and the "
                                   "command in for a start at %d, latest %d"
                                   % (g.start, latest - START_LATEST, latest))
        ends.append(g.start + BLOCK * len(g.codes) - 1)


def expected_records(r, outs):
    """[(last half cycle, bytes)] from the frames on TX and the blocks on RX."""
    ev = []
    for g in r.groups:
        end = g.start + BLOCK * len(g.codes)
        mine = [o for o in outs if g.start <= o.start < end]
        good = [o for o in mine if o.bits and block_code(o.bits) == g.codes[0]]
        ok = bool(mine) and len(good) == len(mine)
        ev.append((end - 1, (REC_OK if ok else REC_CORRUPT,)))
    for o in outs:
        if o.own or o.bits is None:
            continue
        code = block_code(o.bits)
        ev.append((o.start + BLOCK - 1,
                   (REC_BAD,) if isinstance(code, str) else (REC_CODE | code[0], code[1])))
    return sorted(ev)


def check_records(rig, r, outs):
    zc = zc_edges(rig)
    want = expected_records(r, outs)
    recs = records(rig.out[0])
    assert [x[0] for x in recs] == [w[1] for w in want], (
        "outbox records %s, expected %s" % ([bytes(x[0]).hex() for x in recs],
                                            [bytes(w[1]).hex() for w in want]))
    assert not rig.out[1], "bytes in thread 1's outbox: %s" % bytes(rig.out[1]).hex()
    for (b, last), (end, _) in zip(recs, want):
        t = rig.out_at[0][last]
        due = end + 1 + RECORD_LATEST
        assert due >= len(zc) or t <= zc[due], (     # it is in: a run that ended before `due` is in time
            "record %s came %.1f ms after the last half cycle (%d) of its block began, "
            "due within %d half cycles of its end"
            % (bytes(b).hex(), rig.ns(t - zc[end]) / 1e6, end, RECORD_LATEST))


def check_all(rig, line, script, steps):
    assert not script.steps and script.done_hc is not None, (
        "the run stopped waiting: %d of %d records came in %d half cycles (outbox %s, TX %s)"
        % (len(records(rig.out[0])), script.want, line.hc, bytes(rig.out[0]).hex(),
           read_tx(rig.edges(TX), zc_edges(rig), rig.clk_hz).sent()))
    r = check_frames(rig, script.cmds)
    check_timing(r)
    check_starts(rig, r, line.outs, script.ready, line.stray)
    check_records(rig, r, line.outs)
    return r


# ---------------------------------------------------------------- running

def fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("the firmware x10_plc.s does not exist (%s)" % path)
    return path


def run(steps, clk_hz=RTL_CLK_HZ, jitter="rand", seed=1, junk=False, stray=(), make=None, tail=8):
    """Run the steps; then `tail` more half cycles, in which nothing may come."""
    rig = make(clk_hz) if make else pj.Rig(fw(), clk_hz, max_words=512)
    n = half_cycles(steps, max(stray, default=0)) + tail
    line = Line(clk_hz, n, jitter, seed, junk, stray)
    script = Script(steps, line)
    if make and isinstance(rig, PyRig):
        rig.add(line)
        rig.add(script)
    else:                               # both behind one test of the cycle: 26 million cycles at 60 MHz
        m, due = rig.m, [0]

        def both(rig):
            if m.cycle >= due[0]:
                line(rig)
                script(rig)
                due[0] = min(line.next, script.next)
        rig.add(both)
    while line.hc < n - 1:
        rig.run(cycles=int(HALF_US * line.us))
        if script.done_hc is not None and line.hc >= script.done_hc + tail:
            break
    return rig, line, script


def judge(steps, **kw):
    rig, line, script = run(steps, **kw)
    return rig, line, check_all(rig, line, script, steps)


# ---------------------------------------------------------------- what is sent

def cmd(rng, key=None):
    k = rng.choice(KEYS) if key is None else key
    return rng.randrange(16), k, rng.choice((2, 3, 4, 5, 6, 8)) if k in (DIM, BRIGHT) else 2


def every_key(seed, part):
    """Every key code but the two extended ones once, houses from a shuffled list."""
    rng = random.Random(seed)
    keys, houses = KEYS[:], list(range(16)) * 2
    rng.shuffle(keys)
    rng.shuffle(houses)
    return [(h, k, 5 if k in (DIM, BRIGHT) else 2) for h, k in zip(houses, keys)][part::2]


def steps_queue(seed):
    """A full queue: figure 4's code first, then random ones and a long Dim."""
    rng = random.Random(seed)
    return [("tx", [(0b0110, 0b11100, 2)] + [cmd(rng) for _ in range(3)] + [(rng.randrange(16), DIM, 8)]),
            ("tx", [cmd(rng)])]


def steps_send(part):
    return [("tx", every_key(11, part))]


def steps_hear(part):
    """The other transmitter sends every key once; silences of 3 cycles and up."""
    rng = random.Random(21 + part)
    return [("rx", rng.randrange(7, 13), (h, k), n, None) for h, k, n in every_key(12, part)]


def steps_mixed(seed):
    rng = random.Random(seed)
    s = []
    for i in range(2):
        s.append(("poll", (rng.randrange(16), rng.choice([k for k in KEYS if not k & 1])),
                  rng.randrange(SILENCE, 12), rng.choice((STATUS_ON, STATUS_OFF))))
        s.append(("rxtx", rng.randrange(7, 13), cmd(rng)[:2], None, cmd(rng)))
        k = rng.choice((DIM, BRIGHT))
        s.append(("rx", rng.randrange(7, 13), (rng.randrange(16), k), rng.choice((2, 4, 5, 8)), None))
        s.append(("tx", [cmd(rng) for _ in range(rng.randrange(1, 3))]))
    return s


def other_code(house, key, bit):
    """The RX half cycles to flip so that code bit `bit` (0 = H1 .. 8 = D16) reads as the other value."""
    return [4 + 2 * bit, 5 + 2 * bit]


def steps_echo(seed):
    """What comes back is absent, another valid code, or not a valid code."""
    rng = random.Random(seed)
    s = []
    for m in ("none", other_code(0, 0, rng.randrange(4)), other_code(0, 0, 4 + rng.randrange(4)),
              other_code(0, 0, 8), [4 + rng.randrange(18)]):
        s.append(("tx", [(rng.randrange(16), rng.choice([k for k in KEYS if k not in (DIM, BRIGHT)]), 2)], [m]))
        s.append(("tx", [cmd(rng)]))
    s.append(("tx", [(rng.randrange(16), BRIGHT, 5)], [None, [21]]))
    s.append(("tx", [(rng.randrange(16), DIM, 8)], [None, other_code(0, 0, 0), None]))
    s.append(("tx", [(rng.randrange(16), DIM, 5)]))
    return s


def steps_bad(seed):
    """Blocks on RX with one half cycle wrong, among good ones. The first makes
    1110 appear inside the block (01 11 10), so a firmware that looks for a
    start code before the block is over reads a false one."""
    rng = random.Random(seed)
    s = [("rx", 8, (0b0010, 0b10110), 2, [[6]]),                  # H1 H2 H4 = 01 01 10 reads 01 11 10
         ("rx", 9, (0b0010, 0b10110), 2, None)]
    for bit in rng.sample(range(4, 22), 5) + [4, 21]:
        s.append(("rx", rng.randrange(7, 13), cmd(rng, rng.choice(KEYS[:9]))[:2], 2, [[bit]]))
        if rng.randrange(2):
            s.append(("rxtx", rng.randrange(7, 13), cmd(rng)[:2], [[rng.randrange(4, 22)]], cmd(rng)))
        else:
            s.append(("rx", rng.randrange(7, 13), cmd(rng)[:2], 2, None))
    return s


# ---------------------------------------------------------------- tests on the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_x10_plc_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report
    assert not re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_x10_plc_decodes(clk_hz):
    """One pair at the real clock, its copy on RX and its record."""
    rng = random.Random(clk_hz)
    judge([("tx", [(rng.randrange(16), rng.choice([k for k in KEYS if k not in (DIM, BRIGHT)]), 2)])],
          clk_hz=clk_hz, seed=clk_hz, tail=1)


@pytest.mark.parametrize("name", ["queue1", "queue2", "send0", "send1", "hear0", "hear1",
                                  "mixed1", "mixed2"])
def test_x10_plc_decodes_long(name):
    """Many messages, both ways, at RTL_CLK_HZ."""
    kind, k = name[:-1], int(name[-1])
    steps = dict(queue=steps_queue, send=steps_send, hear=steps_hear, mixed=steps_mixed)[kind](k)
    judge(steps, seed=100 + k, jitter=("rand", "alt", "max", "none")[k])


@pytest.mark.parametrize("jitter", ["none", "max", "alt", "rand"])
def test_x10_plc_timing(jitter):
    """The limits of the envelopes and the free line, for zero crossing
    signals on time, late, uneven and jittering."""
    rng = random.Random(jitter)
    judge([("tx", [cmd(rng), cmd(rng)]), ("rxtx", 8, cmd(rng)[:2], None, cmd(rng))], jitter=jitter, seed=7)


def test_x10_plc_timing_sample():
    """RX is right only from 450 to 750 us after each ZC edge."""
    judge(steps_mixed(9), junk=True, seed=9)


@pytest.mark.parametrize("kind", ["echo", "bad"])
def test_x10_plc_errors(kind):
    judge(dict(echo=steps_echo, bad=steps_bad)[kind](31), seed=31)


@pytest.mark.parametrize("at", [2, 5])
def test_x10_plc_errors_stray(at):
    """A lone 1 on RX is no code, and the line is not free while it is there."""
    judge([("tx", [(0b1110, 0b00101, 2)])], stray=(at,), seed=at)


# ---------------------------------------------------------------- broken copies

def broken_copies(edges, zc, clk_hz):
    """[(name, edges)]: copies of a good recording that no reader may take for
    it. Every edit is placed from an event of the recording or a limit."""
    us = clk_hz / 1e6
    r = read_tx(edges, zc, clk_hz)
    g = r.groups[0]
    pulses = [(s, s + n) for s, n, v in pj.pulses(edges) if v]

    def of(i):
        return [p for p in pulses if zc[i] - 500 * us <= p[0] < zc[i + 1] - 500 * us]

    def cyc(u):
        return int(round(u * us))

    def off(e, ps):
        for a, b in ps:
            e = pj.invert(e, a, b)
        return e

    def on(e, i):
        return off(e, [(zc[i] + cyc(p), zc[i] + cyc(p) + cyc(1000)) for p in PHASES])

    def place(e, old, a, b):
        return off(off(e, [old]), [(a, b)])

    past = max(cyc(10), 2)                      # beyond a limit, and beyond its rounding
    bits = block_bits(*g.codes[0])
    ones = [k for k in range(4, BLOCK) if bits[k]]
    k = ones[len(ones) // 2]
    twin = k + 1 if k % 2 == 0 else k - 1       # the other half of the same bit
    s = g.start
    i = s + k
    a, b, c = of(i)
    out = [("a 1 taken away", off(edges, of(i)))]
    out.append(("one bit of one block turned round", on(off(edges, of(i)), s + twin)))
    e = edges
    for n in range(len(g.codes)):
        e = on(off(e, of(i + n * BLOCK)), s + twin + n * BLOCK)
    out.append(("the same bit turned round in every block", e))
    out.append(("start code 1111", on(edges, s + 3)))
    e = edges
    for n in range(BLOCK):
        e = off(e, of(s + BLOCK + n))
    out.append(("only one block", e))
    out.append(("a burst in the silence", on(edges, s + BLOCK * len(g.codes) + 3)))
    out.append(("envelope 2 missing", off(edges, [b])))
    out.append(("envelope 3 missing", off(edges, [c])))
    for name, p, ph in (("1", a, 0), ("2", b, 1), ("3", c, 2)):
        at = zc[i] + cyc(PHASES[ph])
        out.append(("envelope %s too long" % name, place(edges, p, p[0], p[0] + cyc(W_MAX) + past)))
        out.append(("envelope %s too short" % name, place(edges, p, p[0], p[0] + cyc(W_MIN) - past)))
        out.append(("envelope %s too late" % name,
                    place(edges, p, at + cyc(START_TOL) + past, at + cyc(START_TOL) + past + cyc(1000))))
        out.append(("envelope %s too early" % name,
                    place(edges, p, at - cyc(START_TOL) - past, at - cyc(START_TOL) - past + cyc(1000))))
    return out


def same(edges, zc, clk_hz, sent):
    r = read_tx(edges, zc, clk_hz)
    return r.clean() and r.sent() == sent


def check_broken(rig, sent):
    edges, zc = rig.edges(TX), zc_edges(rig)
    assert same(edges, zc, rig.clk_hz, sent), "the recording itself does not decode"
    for name, e in broken_copies(edges, zc, rig.clk_hz):
        assert not same(e, zc, rig.clk_hz, sent), "the broken copy '%s' reads like the original" % name


def test_x10_plc_broken():
    sent = [(0b0110, 0b11100, 2), (0b1001, DIM, 3)]
    rig, _, _ = judge([("tx", sent)], seed=3)
    check_broken(rig, sent)


# ---------------------------------------------------------------- one short run for the RTL

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """One pair at clk_hz (the benches use RTL_CLK_HZ), its copy on RX, and
    the record in the outbox. Long enough for the latest start TASK.md allows."""
    sent = (0b0110, 0b11100, 2)                 # figure 4: house code A, key number 2
    last = SILENCE + START_LATEST + 2 * BLOCK + RECORD_LATEST
    line = Line(clk_hz, last + 2, "rand", 5)
    cycles = line.zc[last] + 3500
    try:
        pj.assemble(pj.fw_path(FW), clk_hz)
        words = 256
    except FileNotFoundError:
        words = 256
    except ValueError:
        words = 512

    def check(rig):
        zc = zc_edges(rig)
        r = check_frames(rig, [sent])
        check_timing(r)
        # what RX carried, read from its own edges 600 us after each ZC edge
        rx, bits = rig.edges(RX), []
        for c in zc:
            t = c + rig.clk_hz * 600e-6
            if t < zc[-1]:
                bits.append(1 - [v for cc, v in rx if cc <= t][-1])
        s = bits.index(1) if 1 in bits else 0
        assert s == r.groups[0].start + BLOCK and block_code(bits[s:s + BLOCK]) == sent[:2], (
            "RX did not carry the copy of the code: %s" % bits)
        check_starts(rig, r, [], [0])
        assert list(rig.out[0]) == [REC_OK], "outbox %s, expected 20" % bytes(rig.out[0]).hex()
        assert not rig.out[1], "bytes in thread 1's outbox"

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(sent), cycles=cycles, models=[line],
                pins={"zc": ZC, "rx": RX, "tx": TX}, max_words=words, drain=True, check=check)


def run_case(case, make=None):
    if make:
        rig = make(case["clk_hz"])
    else:
        rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    return rig


def test_x10_plc_rtl_case():
    fw()
    case = rtl_case(RTL_CLK_HZ)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 160_000
    run_case(case)


# ---------------------------------------------------------------- self-checks: a device in Python

class PyRig:
    """The part of proto_judge.Rig the judge uses, round a device in Python."""

    edges, ns, cycles = pj.Rig.edges, pj.Rig.ns, pj.Rig.cycles

    def __init__(self, clk_hz, dev):
        self.clk_hz, self.dev, self.cycle = clk_hz, dev, 0
        self.ext = 0
        self.txv = 0
        self.trace = [(0, 0)]
        self.models, self.feed = [], collections.deque()
        self.inbox = collections.deque()
        self.out, self.out_at = {0: [], 1: []}, {0: [], 1: []}
        self.push_at = 0

    def add(self, m):
        self.models.append(m)

    def send(self, data):
        self.feed.extend(data)

    def pending(self, tid=0):
        return len(self.feed)

    def set_ext(self, pin, v):
        self.ext = (self.ext & ~(1 << pin)) | ((1 if v else 0) << pin)

    def level(self, pin):
        return self.txv if pin == TX else (self.ext >> pin) & 1

    def push(self, *data):
        for b in data:
            self.out[0].append(b)
            self.out_at[0].append(self.cycle)

    def run(self, cycles):
        """Step where something happens and skip the cycles between."""
        end = self.cycle + int(cycles)
        while self.cycle < end:
            if self.feed and self.cycle >= self.push_at and len(self.inbox) < 16:
                self.inbox.append(self.feed.popleft())
                self.push_at = self.cycle + pj.HOST_GAP
            for m in self.models:
                m(self)
            self.dev(self)
            p = self.ext | self.txv << TX
            if p != self.trace[-1][1]:
                self.trace.append((self.cycle + 1, p))
            nxt = [m.next for m in self.models] + [h[0] for h in self.dev.heap[:1]]
            if self.feed and len(self.inbox) < 16:
                nxt.append(self.push_at)
            self.cycle = min(end, max(self.cycle + 1, min(nxt)))


class Device:
    """The controller of TASK.md, once. The parameters move it inside the
    limits (lead: envelope starts against their places, in us; width; sample:
    when RX is read; wait: half cycles it dawdles before a start; slow: half
    cycles before a record) or make it faulty (fault)."""

    def __init__(self, clk_hz, lead=5.0, lead23=None, width=1000.0, sample=600.0, wait=0, slow=0.0,
                 fault=None):
        self.us = clk_hz / 1e6
        self.lead = (lead, lead if lead23 is None else lead23, lead if lead23 is None else lead23)
        self.width, self.sample, self.wait, self.slow, self.fault = width, sample, wait, slow, fault
        self.heap, self.seq = [], 0
        self.i = 0                      # the next half cycle
        self.line = None
        self.tx, self.sent_bits, self.got = [], None, None
        self.quiet = SILENCE if fault == "starts at once" else 0
        self.need = 5 if fault == "silence of 5" else SILENCE
        self.dawdle = 0
        self.hunt, self.block = [], None

    def at(self, c, f, *a):
        heapq.heappush(self.heap, (int(round(c)), self.seq, f, a))
        self.seq += 1

    def __call__(self, rig):
        if self.line is None:
            self.line = next(m for m in rig.models if isinstance(m, Line))
            self.plan()
        while self.heap and self.heap[0][0] <= rig.cycle:
            _, _, f, a = heapq.heappop(self.heap)
            f(rig, *a)

    def plan(self):
        if self.i < self.line.n:
            self.at(self.line.zc[self.i] + min(self.lead[0], 0) * self.us, self.begin, self.i)

    def put(self, rig, v):
        rig.txv = v

    def begin(self, rig, i):
        zc, us = self.line.zc[i], self.us
        self.i += 1
        if not self.tx and len(rig.inbox) >= 3 and self.quiet >= self.need:
            if self.dawdle < self.wait + (5 if self.fault == "starts late" else 0):
                self.dawdle += 1
            else:
                self.dawdle = 0
                h, k, n = (rig.inbox.popleft() for _ in range(3))
                if self.fault == "key bits reversed":
                    k = int(format(k, "05b")[::-1], 2)
                if self.fault == "always two blocks":
                    n = 2
                self.sent_bits, self.got = block_bits(h, k), []
                if self.fault == "no complement":
                    self.sent_bits = self.sent_bits[:4] + [v for v in self.sent_bits[4::2] for _ in (0, 1)]
                self.tx = self.sent_bits * n
        own = bool(self.tx)
        if own and self.tx.pop(0):
            for p in range(1 if self.fault == "one envelope" else 3):
                a = round(zc + (PHASES[p] + self.lead[p]) * us)
                self.at(a, self.put, 1)
                self.at(a + round(self.width * us), self.put, 0)
        self.at(zc + self.sample * us, self.read, i, own, own and not self.tx)
        self.plan()

    def record(self, rig, *b):
        t = self.slow * HALF_US * self.us
        if self.slow:
            self.at(rig.cycle + t, lambda g: g.push(*b))
        else:
            rig.push(*b)

    def read(self, rig, i, own, last):
        v = 1 - rig.level(RX)
        self.hunt = (self.hunt + [v])[-4:]
        done = None
        if self.block is not None:
            self.block.append(v)
            if self.fault == "gives up a bad block early" and len(self.block) % 2 == 0 \
                    and len(self.block) > 4 and self.block[-1] == self.block[-2]:
                self.block = None
                self.hunt = self.hunt[-3:]
                self.record(rig, REC_BAD)
            elif len(self.block) == BLOCK:
                done, self.block = self.block, None
                self.hunt = []
        elif self.hunt == [1, 1, 1, 0]:
            self.block = [1, 1, 1, 0]
        if own:
            self.quiet = 0
            if done is not None:
                self.got.append(done)
            if last:
                ok = bool(self.got) and all(g == self.sent_bits for g in self.got)
                if self.fault == "believes its own code":
                    ok = True
                if self.fault == "silence is good":
                    ok = all(g == self.sent_bits for g in self.got)
                if self.fault == "last copy decides":
                    ok = bool(self.got) and self.got[-1] == self.sent_bits
                self.record(rig, REC_OK if ok else REC_CORRUPT)
            return
        busy = v or self.block is not None or done is not None
        if self.fault == "deaf before a start":
            busy = False
        self.quiet = 0 if busy else self.quiet + 1
        if done is not None:
            code = block_code(done)
            if isinstance(code, str) and self.fault == "no complement check":
                w = int("".join(str(b) for b in done[4::2]), 2)
                code = w >> 5, w & 31
            if isinstance(code, str):
                self.record(rig, REC_BAD)
            else:
                self.record(rig, REC_CODE | code[0], code[1])


def dev(**kw):
    return lambda clk_hz: PyRig(clk_hz, Device(clk_hz, **kw))


CORNERS = [dict(),
           dict(lead=0.0, width=950.0, sample=500.0),
           dict(lead=50.0, width=1100.0, sample=700.0, wait=START_LATEST, slow=4.3),
           dict(lead=-50.0, width=1100.0, sample=700.0, wait=2),
           dict(lead=50.0, width=950.0, sample=500.0, slow=2.0),
           dict(lead=-50.0, lead23=50.0, width=950.0, sample=600.0, wait=START_LATEST),
           dict(lead=50.0, lead23=-50.0, width=1100.0, sample=600.0),
           dict(lead=25.0, lead23=0.0, width=1025.0, wait=1)]


def test_x10_plc_selfcheck_vectors():
    """The technical note's two worked examples. Figure 4: house code A, key
    number 2, half cycle by half cycle. Figure 8: address A 1 sent twice, one
    printed bit a cycle, and the bursts drawn under it."""
    fig4 = [int(c) for c in "1110" "01101001" "1010100101"]
    assert block_bits(0b0110, 0b11100) == fig4 and block_code(fig4) == (0b0110, 0b11100)
    fig8_bits = "1110" "0110" "01100"                       # the start code, H1..H8, D1..D16
    fig8_bursts = [0, 1, 2, 5, 6, 8, 11, 13, 14, 16, 19, 21]    # half cycles with bursts, as drawn
    b = block_bits(0b0110, 0b01100)
    assert "".join(map(str, b[:4] + b[4::2])) == fig8_bits
    assert [i for i, v in enumerate(b) if v] == fig8_bursts
    # a waveform of figure 8 from those half cycles alone, read by the decoder
    clk = RTL_CLK_HZ
    zc = [int(round((FIRST_US + i * HALF_US) * clk / 1e6)) for i in range(70)]
    e = [(0, 0)]
    for i in [7 + x + n * BLOCK for n in (0, 1) for x in fig8_bursts]:
        for p in PHASES:
            a = zc[i] + int(round((p + 10) * clk / 1e6))
            e += [(a, 1), (a + 300, 0)]
    r = read_tx(e, zc, clk)
    assert r.clean() and r.groups == [Tx(7, [(0b0110, 0b01100)] * 2)]
    # and the tables: 16 house codes and 32 key codes round trip
    for h in range(16):
        for k in range(32):
            assert block_code(block_bits(h, k)) == (h, k)


@pytest.mark.parametrize("n", range(len(CORNERS)))
def test_x10_plc_selfcheck_model(n):
    """A device that keeps TASK.md, at the ends and in the middle of every
    limit, passes every check; and every broken copy of its line is caught."""
    make = dev(**CORNERS[n])
    jitter = ("rand", "none", "max", "alt")[n % 4]
    judge(steps_queue(1), make=make, jitter=jitter)
    judge(steps_mixed(1 + n), make=make, seed=n, junk=bool(n % 2))
    judge(steps_echo(31), make=make, jitter=jitter)
    judge(steps_bad(31 + n), make=make, seed=n)
    judge([("tx", [(0b1110, 0b00101, 2)])], make=make, stray=(5,))
    sent = [(0b0110, 0b11100, 2), (0b1001, DIM, 3)]
    rig, _, _ = judge([("tx", sent)], make=make, jitter=jitter)
    check_broken(rig, sent)
    run_case(rtl_case(RTL_CLK_HZ), make)


# fault: (steps, seed, words of the message it must fail with)
FAULTS = {
    "starts at once": (steps_queue, 1, "free half cycles"),
    "silence of 5": (steps_queue, 1, "free half cycles"),
    "starts late": (steps_queue, 1, "latest"),
    "deaf before a start": (steps_mixed, 1, "stopped waiting"),
    "key bits reversed": (steps_queue, 1, "read on TX"),
    "always two blocks": (steps_queue, 1, "read on TX"),
    "no complement": (steps_queue, 1, "not true and complement"),
    "one envelope": (steps_queue, 1, "has all three"),
    "believes its own code": (steps_echo, 31, "outbox records"),
    "silence is good": (steps_echo, 31, "outbox records"),
    "last copy decides": (steps_echo, 31, "outbox records"),
    "no complement check": (steps_bad, 31, "outbox records"),
    "gives up a bad block early": (steps_bad, 31, "outbox records|not X-10"),
}


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_x10_plc_selfcheck_faults(fault):
    """Each faulty device fails for its fault, and a good one passes the same run."""
    steps, seed, word = FAULTS[fault]
    judge(steps(seed), make=dev())
    with pytest.raises(AssertionError, match=word):
        judge(steps(seed), make=dev(fault=fault))


@pytest.mark.parametrize("kw", [dict(sample=400.0), dict(sample=800.0), dict(lead=60.0), dict(lead=-60.0),
                                dict(lead23=65.0), dict(width=1110.0), dict(width=940.0), dict(slow=5.0)],
                         ids=str)
def test_x10_plc_selfcheck_outside(kw):
    """A device just outside one limit fails."""
    with pytest.raises(AssertionError):
        judge(steps_mixed(9), make=dev(**kw), junk=True, seed=9)


def test_x10_plc_selfcheck_null(tmp_path):
    """A firmware that only halts fails, on the long run and on the RTL case."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")

    def make(clk_hz):
        return pj.Rig(str(null), clk_hz, max_words=512)
    with pytest.raises(AssertionError):
        judge([("tx", [(0b0110, 0b11100, 2)])], make=make)
    with pytest.raises(AssertionError):
        run_case(rtl_case(RTL_CLK_HZ), make)
