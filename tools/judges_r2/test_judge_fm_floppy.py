"""Judge of R2-36, fm_floppy: Keyer is the diskette controller of an IBM 3740
format diskette (ECMA-54: 200 mm disk, two-frequency recording, 250 kbit/s,
26 sectors of 128 bytes). The host asks for one sector to be read or
written; Keyer finds the Sector Identifier in the drive's READ DATA pulses,
checks its EDC, and then reads the Data Block or writes a new one on WRITE
GATE and WRITE DATA.

The other side is this file's `Drive`: a disk that turns. Its track is a list
of flux transitions at angles (unit: one nominal bit cell), played back as
pulses with the speed error, peak shift, jitter and write splices TASK.md
states. What Keyer writes is taken from its own recorded edges, laid on the
track and read back a revolution later.

No sigrok decoder reads this line code, so `parse_write` below decodes the
recorded edges alone, from ECMA-54 (KR36.n of facts.md).
"""

import collections
import os
import random
import subprocess
import sys

import pytest

for _p in (os.environ.get("KEYER_TOOLS"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")):
    if _p:
        sys.path.insert(0, _p)
import proto_judge as pj  # noqa: E402

FW = "round2/fm_floppy.s"
RTL_CLK_HZ = 30_000_000
MAX_WORDS = 512

RD, INDEX, WD, WG = 11, 12, 21, 22        # ui3, ui4, uo5, uo6
CELL_NS = 4000.0                          # KR36.3, KR36.21

IDAM, DAM, DDAM, IXAM = 0xFE, 0xFB, 0xF8, 0xFC
MARK_CLOCK = {IDAM: 0xC7, DAM: 0xC7, DDAM: 0xC7, IXAM: 0xD7}     # KR36.8, KR36.9
READ, WRITE = 0x01, 0x02
OK, BAD_EDC, NOT_FOUND = 0x00, 0x01, 0x10

# Limits of the written signal, ns (TASK.md section 4)
SHORT = (1990.0, 2010.0)                  # clock to data or data to clock, KR36.21
LONG = (3980.0, 4020.0)                   # with nothing between, KR36.21
WIDTH = (150.0, 1100.0)                   # KR36.21
GATE_LEAD = (0.0, 4000.0)                 # WRITE GATE to the first pulse, KR36.22
BLOCK_AT = (320_000.0, 384_000.0)         # end of the ID to the first pulse: 11 bytes +- 1
TAIL_BYTES = (1, 4)                       # (FF) bytes after the EDC
GATE_FALL = 8000.0                        # last pulse to the fall of WRITE GATE
STATUS_NS = 100_000.0                     # the block's end to the status byte
EPS = 0.01


# ---------------------------------------------------------------- source rules

def edc(data):
    """KR36.10, KR36.11: x^16 + x^12 + x^5 + 1, register preset to ones, most
    significant bit first. 0 when the two EDC bytes are run through as well."""
    r = 0xFFFF
    for b in data:
        for i in range(7, -1, -1):
            fb = ((r >> 15) ^ (b >> i)) & 1
            r = ((r << 1) & 0xFFFF) ^ (0x1021 if fb else 0)
    return r


def with_edc(data):
    e = edc(data)
    return list(data) + [e >> 8, e & 0xFF]


def field(data, mark=None):
    """[(clock byte, data byte)]: normal bytes have all eight clocks."""
    out = [(0xFF, b) for b in data]
    if mark is not None:
        out[mark] = (MARK_CLOCK[data[mark]], data[mark])
    return out


def id_field(t, s):
    return field([0] * 6 + with_edc([IDAM, t, 0, s, 0]), mark=6)


def data_field(mark, payload):
    assert len(payload) == 128
    return field([0] * 6 + with_edc([mark] + list(payload)), mark=6)


def halves_of(pairs):
    """Half-cell numbers holding a transition: 2k the clock, 2k + 1 the data
    of cell k; B8 first (KR36.1, KR36.7)."""
    out = []
    for n, (c, d) in enumerate(pairs):
        for i in range(8):
            if (c >> (7 - i)) & 1:
                out.append(16 * n + 2 * i)
            if (d >> (7 - i)) & 1:
                out.append(16 * n + 2 * i + 1)
    return out


def pad(data):
    """KR36.15: a Data Field with less than 128 data bytes is filled with (00)."""
    return list(data) + [0] * (128 - len(data))


# ---------------------------------------------------------------- the disk

Sector = collections.namedtuple("Sector", "t s mark data shift scale bad_id no_data")


def sector(t, s, data=(), mark=DAM, shift=0.0, scale=1.0, bad_id=(), no_data=False):
    """bad_id: bit numbers (0 = B8 of T) of the ID inverted after its EDC was
    computed; shift: cells by which an earlier writer placed the Data Block
    off 11 bytes; scale: that writer's cell length against the ID's."""
    return Sector(t, s, mark, pad(data), shift, scale, tuple(bad_id), no_data)


class Track:
    """Transitions at angles in nominal bit cells, angle 0 at the index hole.
    Layout: KR36.12 to KR36.14, KR36.16, with `gap` (FF) bytes of Track Gap."""

    def __init__(self, sectors, gap=20):
        self.info = []
        pairs = field([0xFF] * 40 + [0] * 6 + [IXAM] + [0xFF] * 26, mark=46)
        blocks = []
        for sec in sectors:
            at = len(pairs) * 8
            idf = id_field(sec.t, sec.s)
            for b in sec.bad_id:
                c, d = idf[7 + b // 8]
                idf[7 + b // 8] = (c, d ^ (0x80 >> (b % 8)))
            pairs += idf + field([0xFF] * 11)
            id_end = at + 13 * 8
            start = id_end + 88 + sec.shift
            pairs += field([0xFF] * (137 + 27))
            self.info.append(dict(id_bits=at + 7 * 8, id_end=float(id_end), start=start,
                                  scale=sec.scale, end=start + 137 * 8 * sec.scale))
            if not sec.no_data:
                blocks.append((start, sec.scale, halves_of(data_field(sec.mark, sec.data)
                                                           + field([0xFF]))))
        pairs += field([0xFF] * gap)
        self.cells = len(pairs) * 8
        self.at = [h / 2.0 for h in halves_of(pairs)]
        for start, scale, hs in blocks:
            self.overwrite(start - 0.25, start + 138 * 8 * scale, [start + h * scale / 2 for h in hs])

    def overwrite(self, a, b, new):
        """Write Splices at both ends (KR36.18): old transitions inside go, and
        one closer than a quarter cell to the new recording is lost too."""
        lo, hi = min([a] + new), max([b] + new)
        keep = [p for p in self.at if p < lo - 0.25 or p > hi + 0.25]
        if new:
            keep = [p for p in keep if p < new[0] - 0.25 or p > new[-1] + 0.25]
        self.at = sorted(keep + new)


class Drive:
    """The drive on the pins: READ DATA and INDEX out, WRITE GATE and WRITE
    DATA in. `speed` is the played cell length over 4 us; `peak` the peak
    shift in ns: a transition with a short spacing on one side and a long one
    on the other moves by it towards the long one; `jitter` a random shift.
    `flips` [(pass, angle)] are soft errors: a transition added or lost there
    in that pass only."""

    def __init__(self, track, clk_hz, start=0.0, speed=1.0, peak=300.0, jitter=40.0, flips=(), seed=1,
                 width=200.0, index_ms=1.7):
        self.track, self.clk_hz, self.start = track, clk_hz, start
        self.L = CELL_NS * speed * clk_hz / 1e9
        self.peak, self.jitter = (x * clk_hz / 1e9 for x in (peak, jitter))
        self.flips, self.rng = flips, random.Random(seed)
        self.width = max(2, int(round(width * clk_hz / 1e9)))
        self.index_len = index_ms * 1e-3 * clk_hz
        self.t0 = None
        self.npass = 0
        self.q = collections.deque()      # (cycle, pin, level)
        self.next = 0
        self.index_at = []
        self.gates_done = 0
        self.fall = None

    def time(self, npass, angle):
        """The cycle at which an angle of a pass is under the head."""
        return self.t0 + (npass * self.track.cells + angle - self.start) * self.L

    def _merge(self, rig):
        """Lay what the chip wrote during the last passes on the track."""
        gates = gate_intervals(rig.edges(WG))
        if len(gates) == self.gates_done:
            return
        wd = rises(rig.edges(WD))
        for a, b in gates[self.gates_done:]:
            ang = [((c - self.t0) / self.L + self.start) for c in [a, b] + [x for x in wd if a <= x < b]]
            base = (ang[0] // self.track.cells) * self.track.cells
            ang = [x - base for x in ang]
            self.track.overwrite(ang[0], ang[1], ang[2:])
        self.gates_done = len(gates)

    def _pass(self, rig):
        if self.npass:
            self._merge(rig)
        p, tr = self.npass, self.track
        at = list(tr.at)
        for fp, ang in self.flips:
            if fp == p:
                near = [x for x in at if abs(x - ang) < 0.2]
                at = [x for x in at if x not in near] if near else sorted(at + [ang])
        ev = []
        for i, x in enumerate(at):
            before = x - at[i - 1] if i else 0.5
            after = at[i + 1] - x if i + 1 < len(at) else 0.5
            sh = 0.0
            if before < 0.75 < after:
                sh = self.peak
            elif after < 0.75 < before:
                sh = -self.peak
            c = self.time(p, x) + sh + self.rng.uniform(-self.jitter, self.jitter)
            ev.append((int(round(c)), RD, 1))
        if p:
            c = int(round(self.time(p, 0)))
            self.index_at.append(c)
            ev += [(c, INDEX, 1), (int(c + self.index_len), INDEX, 0)]
        ev.sort()
        self.q.extend(e for e in ev if e[0] >= self.t0 + 2)
        self.npass += 1

    def __call__(self, rig):
        c = rig.cycle
        if self.t0 is None:
            self.t0 = c
            rig.set_ext(RD, 0)
            rig.set_ext(INDEX, 0)
            self._pass(rig)
            self.next = self.q[0][0]
        if c < self.next:
            return
        if self.fall is not None and c >= self.fall:
            rig.set_ext(RD, 0)
            self.fall = None
        while self.q and self.q[0][0] <= c:
            _, pin, v = self.q.popleft()
            if pin != RD:
                rig.set_ext(pin, v)
            elif not rig.level(WG):        # KR36.23: reading only while WRITE GATE is inactive
                rig.set_ext(RD, 1)
                self.fall = c + self.width
        if not self.q or self.q[0][0] >= self.time(self.npass, 0) - 40 * self.L:
            self._pass(rig)
        self.next = min(self.q[0][0], self.fall if self.fall is not None else self.q[0][0])


# ---------------------------------------------------------------- the decoder

def rises(edges):
    return [c for (c, v), (_, u) in zip(edges[1:], edges) if v == 1 and u == 0]


def gate_intervals(edges):
    """[(rise, fall)] of the finished active times of WRITE GATE."""
    out, r = [], 0 if edges[0][1] else None
    for c, v in edges[1:]:
        if v:
            r = c
        elif r is not None:
            out.append((r, c))
            r = None
    return out


Written = collections.namedtuple("Written", "pairs partial pulses gate problems")


def parse_write(wd, gate, clk_hz):
    """Decode the pulses inside one WRITE GATE interval from the edges alone.
    A spacing under 3 us is one half cell, one under 5 us two; the first pulse
    is the clock of the block's first bit. Returns the [(clock byte, data
    byte)], the pulses of an unfinished last byte, and the coding problems."""
    a, b = gate
    pulses = [(c, n) for c, n, v in pj.pulses(wd, t_end=b) if v == 1 and a <= c < b]
    problems = []
    if not pulses:
        return Written([], "", [], gate, ["no WRITE DATA pulse while WRITE GATE is active"])
    us = clk_hz / 1e6
    bits, prev = [1], pulses[0][0]
    for c, _ in pulses[1:]:
        d = (c - prev) / us
        if d < 1.0 or d >= 5.0:
            problems.append("two WRITE DATA pulses %.2f us apart at cycle %d" % (d, c))
        bits += [1] if d < 3.0 else [0] * (min(int(round(d / 2)), 40) - 1) + [1]
        prev = c
    pairs = []
    n = len(bits) // 16
    for k in range(n):
        w = bits[16 * k:16 * k + 16]
        pairs.append((int("".join(map(str, w[0::2])), 2), int("".join(map(str, w[1::2])), 2)))
    return Written(pairs, "".join(map(str, bits[16 * n:])), pulses, gate, problems)


def block_of(w):
    """((mark, data) or None, problems): the Data Block of ECMA-54 6.2.4 and
    the (FF) bytes after it."""
    pr = list(w.problems)
    p = w.pairs
    if len(p) < 137 + TAIL_BYTES[0]:
        return None, pr + ["the block has %d whole bytes; 6 + 1 + 128 + 2 and one (FF) are due" % len(p)]
    if p[:6] != [(0xFF, 0)] * 6:
        pr.append("the block does not start with 6 (00) bytes: (clock, data) %s" % hexes(p[:7]))
    mark = p[6][1]
    if mark not in (DAM, DDAM) or p[6][0] != MARK_CLOCK[mark]:
        pr.append("byte 7 is no Data Mark: (clock, data) %s" % hexes(p[6:7]))
    for k in range(7, 137):
        if p[k][0] != 0xFF:
            pr.append("byte %d of the block has clocks %02x" % (k + 1, p[k][0]))
            break
    if edc([d for _, d in p[6:137]]) != 0:
        pr.append("the Data Block's EDC is wrong")
    if any(x != (0xFF, 0xFF) for x in p[137:]) or "0" in w.partial:
        pr.append("what follows the EDC is not (FF) bytes")
    if len(p) - 137 + (1 if w.partial else 0) > TAIL_BYTES[1]:
        pr.append("more than %d (FF) bytes after the EDC" % TAIL_BYTES[1])
    return (mark, [d for _, d in p[7:135]]), pr


def hexes(pairs):
    return " ".join("%02x,%02x" % x for x in pairs)


def limits_of(w, clk_hz, id_end):
    """The limits of TASK.md section 4 on one write; a list of faults."""
    out = []

    def ns(c):
        return c * 1e9 / clk_hz

    def chk(name, v, lo_hi):
        if not lo_hi[0] - EPS <= v <= lo_hi[1] + EPS:
            out.append("%s: %.1f ns, allowed %.1f to %.1f" % (name, v, lo_hi[0], lo_hi[1]))
    if not w.pulses:
        return ["no pulse"]
    first, last = w.pulses[0][0], w.pulses[-1][0]
    chk("WRITE GATE to the first pulse", ns(first - w.gate[0]), GATE_LEAD)
    chk("end of the Sector Identifier to the first pulse", ns(first - id_end), BLOCK_AT)
    for (c0, _), (c1, _) in zip(w.pulses, w.pulses[1:]):
        d = ns(c1 - c0)
        chk("spacing at cycle %d" % c1, d, SHORT if d < 3000 else LONG)
    for c, n in w.pulses:
        chk("pulse width at cycle %d" % c, ns(n), WIDTH)
    if last + w.pulses[-1][1] >= w.gate[1]:
        out.append("WRITE GATE falls before the last pulse has ended")
    chk("last pulse to the fall of WRITE GATE", ns(w.gate[1] - last), (0.0, GATE_FALL))
    return out


# ---------------------------------------------------------------- scenarios

Cmd = collections.namedtuple("Cmd", "send reply write npass sec")
Scenario = collections.namedtuple("Scenario", "sectors drive cmds gap")


def do_read(t, s, npass, sec, mark, data, status=OK):
    return Cmd([READ, t, s], [mark] + pad(data) + [status], None, npass, sec)


def do_write(t, s, npass, sec, mark, data):
    return Cmd([WRITE, t, s, mark, len(data)] + list(data), [OK], (mark, pad(data)), npass, sec)


def not_found(send):
    return Cmd(list(send), [NOT_FOUND], None, None, None)


def rnd(rng, n):
    return [rng.randrange(256) for _ in range(n)]


def decoy(t, s, rng):
    """Data bytes that spell a whole sector with ordinary clocks: no mark."""
    d = [0] * 6 + with_edc([IDAM, t, 0, s, 0]) + [0xFF] * 11 + [0] * 6 + [DAM]
    return d + rnd(rng, 128 - len(d))


def scenario(name):
    r = random.Random("fm_floppy " + name)
    if name == "mixed":
        # four sectors served one after the other, then both writes read back
        secs = [sector(17, 5, rnd(r, 128), shift=3.3), sector(17, 13, rnd(r, 128)),
                sector(17, 21, [0x44] + rnd(r, 127), mark=DDAM, shift=-6.7), sector(17, 3, rnd(r, 128), shift=5.0)]
        w1, w3 = rnd(r, 128), rnd(r, 5)
        cmds = [do_read(17, 5, 0, 0, DAM, secs[0].data), do_write(17, 13, 0, 1, DAM, w1),
                do_read(17, 21, 0, 2, DDAM, secs[2].data), do_write(17, 3, 0, 3, DAM, w3),
                do_read(17, 13, 1, 1, DAM, w1), do_read(17, 3, 1, 3, DAM, w3)]
        return Scenario(secs, dict(start=560.0, seed=11), cmds, 20)
    if name == "slow":
        # the run starts inside a Data Field that spells the wanted sector; 3 % slow
        secs = [sector(76, 1, decoy(76, 26, r)), sector(75, 26, rnd(r, 128)), sector(76, 25, rnd(r, 128)),
                sector(76, 26, rnd(r, 128), shift=8.0, scale=0.945), sector(76, 2, [0] * 128, shift=-8.0)]
        w = [0x44] + rnd(r, 126)
        cmds = [do_read(76, 26, 0, 3, DAM, secs[3].data), do_read(76, 2, 0, 4, DAM, secs[4].data),
                do_write(76, 26, 1, 3, DDAM, w), do_write(76, 2, 1, 4, DAM, [])]
        return Scenario(secs, dict(start=(73 + 31 + 2) * 8 + 2.5, speed=1.03, seed=12, width=250.0, index_ms=2.2), cmds, 12)
    if name == "fast":
        # 3 % fast, all ones, all zeros, a decoy before a write
        secs = [sector(0, 1, [0xFF] * 128, shift=8.0, scale=1.06), sector(0, 2, decoy(0, 3, r)),
                sector(0, 3, rnd(r, 128)), sector(0, 4, [0xFE, 0xFB, 0xF8, 0xFC] * 32, shift=-8.0)]
        w = [0xFF] * 128
        cmds = [do_read(0, 1, 0, 0, DAM, secs[0].data), do_write(0, 3, 0, 2, DAM, w),
                do_read(0, 4, 0, 3, DAM, secs[3].data), do_read(0, 3, 1, 2, DAM, w)]
        return Scenario(secs, dict(start=300.0, speed=0.97, seed=13, width=150.0, index_ms=1.2), cmds, 16)
    if name in ("write_slow", "write_fast"):
        secs = [sector(40, 9, rnd(r, 128)), sector(40, 10, rnd(r, 128))]
        cmds = [do_write(40, 9, 0, 0, DAM, rnd(r, 128)), do_write(40, 10, 0, 1, DAM, rnd(r, 60))]
        return Scenario(secs, dict(start=500.0, speed=1.03 if name == "write_slow" else 0.97, seed=14), cmds, 10)
    if name == "bad_id":
        # an ID damaged from 7 to the wanted 5 (its EDC is wrong) comes first
        secs = [sector(8, 7, rnd(r, 128), bad_id=(16 + 6,)), sector(8, 5, rnd(r, 128)),
                sector(8, 6, rnd(r, 128), bad_id=(32 + 3,))]
        assert 7 ^ (0x80 >> 6) == 5
        w = rnd(r, 128)
        w2 = rnd(r, 9)
        cmds = [do_write(8, 5, 0, 1, DAM, w), do_read(8, 5, 1, 1, DAM, w), do_write(8, 5, 2, 1, DAM, w2)]
        return Scenario(secs, dict(start=560.0, seed=15), cmds, 10)
    if name == "soft_id":
        # the only ID of the sector reads wrong in the first pass, well in the next
        secs = [sector(33, 12, rnd(r, 128)), sector(33, 14, rnd(r, 128))]
        cmds = [do_write(33, 12, 1, 0, DAM, rnd(r, 128)), do_read(33, 14, 1, 1, DAM, secs[1].data)]
        return Scenario(secs, dict(start=560.0, seed=16, flips=[(0, ("id", 0, 41))]), cmds, 10)
    if name == "bad_data":
        # one data bit, then one EDC bit, read wrong; the next sector is good
        secs = [sector(50, 1, rnd(r, 128)), sector(50, 2, rnd(r, 128)), sector(50, 3, rnd(r, 128))]
        d0 = list(secs[0].data)
        d0[70] ^= 0x80 >> 3
        cmds = [do_read(50, 1, 0, 0, DAM, d0, BAD_EDC), do_read(50, 2, 0, 1, DAM, secs[1].data, BAD_EDC),
                do_read(50, 3, 0, 2, DAM, secs[2].data)]
        return Scenario(secs, dict(start=560.0, seed=17, flips=[(0, ("data", 0, 7 * 8 + 70 * 8 + 3)),
                                                              (0, ("data", 1, 135 * 8 + 15))]), cmds, 10)
    if name == "not_found":
        secs = [sector(20, 8, rnd(r, 128))]
        cmds = [not_found([READ, 20, 9]), not_found([WRITE, 21, 8, DAM, 40] + rnd(r, 40)),
                do_read(20, 8, 6, 0, DAM, secs[0].data)]
        return Scenario(secs, dict(start=560.0, seed=18), cmds, 10)
    if name == "no_block":
        # the wanted sector has an ID and no Data Block: the next block is another's
        secs = [sector(2, 11, no_data=True), sector(2, 12, rnd(r, 128))]
        cmds = [not_found([READ, 2, 11]), do_read(2, 12, 3, 1, DAM, secs[1].data)]
        return Scenario(secs, dict(start=560.0, seed=19), cmds, 10)
    raise KeyError(name)


def drive_of(sc, clk_hz):
    tr = Track(sc.sectors, sc.gap)
    kw = dict(sc.drive)
    flips = []
    for p, (what, k, bit) in kw.pop("flips", []):
        i = tr.info[k]
        flips.append((p, i["id_bits"] + bit + 0.5 if what == "id" else i["start"] + (bit + 0.5) * i["scale"]))
    return Drive(tr, clk_hz, flips=flips, **kw)


def run_scenario(name, clk_hz, make_rig):
    """Run until every reply due has come (or, at most, 1.5 ms after the last
    sector or the third INDEX the last command needs), then 1 ms more for
    anything that should not come. Returns (rig, drive, scenario)."""
    sc = scenario(name)
    rig = make_rig(clk_hz)
    dr = rig.add(drive_of(sc, clk_hz))
    for c in sc.cmds:
        rig.send(c.send)
    need = sum(len(c.reply) for c in sc.cmds)
    last = sc.cmds[-1]
    L = CELL_NS * sc.drive.get("speed", 1.0) * clk_hz / 1e9
    end = (last.npass * dr.track.cells + dr.track.info[last.sec]["end"] + 40 - dr.start) * L
    rig.run(until=lambda x: len(x.out[0]) >= need, limit=int(end + 1.5e-3 * clk_hz))
    rig.run(cycles=int(1e-3 * clk_hz))
    return rig, dr, sc


def writes_of(rig):
    wd = rig.edges(WD)
    return [parse_write(wd, g, rig.clk_hz) for g in gate_intervals(rig.edges(WG))]


def verify(rig, dr, sc, limits=False):
    """The replies, the writes, where on the track each write lies, and when
    each reply came. A list of faults, empty when all is right."""
    faults = []
    got, at, k = rig.out[0], rig.out_at[0], 0
    ws = writes_of(rig)
    if rig.edges(WG)[-1][1]:
        faults.append("WRITE GATE is still active at the end of the run")
    due = [c for c in sc.cmds if c.write]
    if len(ws) != len(due):
        faults.append("WRITE GATE was active %d times, %d writes are due" % (len(ws), len(due)))
    wi, idx_from = 0, 0
    slack = STATUS_NS * rig.clk_hz / 1e9
    for n, c in enumerate(sc.cmds):
        name = "command %d (%s)" % (n + 1, bytes(c.send[:5]).hex(" "))
        r = got[k:k + len(c.reply)]
        if r != c.reply:
            bad = next((i for i, (x, y) in enumerate(zip(r, c.reply)) if x != y), len(r))
            faults.append("%s: reply differs at byte %d of %d: got %s, due %s"
                          % (name, bad + 1, len(c.reply), bytes(r[bad:bad + 6]).hex(" ") or "nothing",
                             bytes(c.reply[bad:bad + 6]).hex(" ")))
            break
        k += len(c.reply)
        t = at[k - 1]
        if c.sec is None:
            third, fourth = [int(dr.time(p, 0)) for p in (idx_from + 3, idx_from + 4)]
            if not third <= t < fourth:
                faults.append("%s: reply 10 at cycle %d, due after the third INDEX (%d) and before the "
                              "fourth (%d)" % (name, t, third, fourth))
            idx_from += 3
            continue
        idx_from = c.npass
        info = dr.track.info[c.sec]
        if c.write:
            if wi < len(ws):
                w = ws[wi]
                block, pr = block_of(w)
                faults += ["%s: %s" % (name, p) for p in pr]
                if block is not None and block != (c.write[0], c.write[1]):
                    faults.append("%s: mark or data on the wire is not what the host sent" % name)
                id_end = dr.time(c.npass, info["id_end"])
                if w.pulses:
                    off = rig.ns(w.pulses[0][0] - id_end)
                    if not BLOCK_AT[0] <= off <= BLOCK_AT[1]:
                        faults.append("%s: block starts %.1f us after its Sector Identifier" % (name, off / 1e3))
                if limits:
                    faults += ["%s: %s" % (name, x) for x in limits_of(w, rig.clk_hz, id_end)[:4]]
                if not w.gate[1] <= t <= w.gate[1] + slack:
                    faults.append("%s: status at cycle %d, WRITE GATE fell at %d" % (name, t, w.gate[1]))
            wi += 1
        else:
            # a block the chip wrote ends at most this many cells after its ID on this disk
            own = (BLOCK_AT[1] + 137 * 8 * CELL_NS) / rig.ns(dr.L)
            over = max([info["end"]] + [info["id_end"] + own for x in sc.cmds[:n] if x.write and x.sec == c.sec])
            end = dr.time(c.npass, over)
            if t > end + slack:
                faults.append("%s: status %.0f us after the end of the block" % (name, rig.ns(t - end) / 1e3))
    if len(got) > k and not any("reply differs" in f for f in faults):
        faults.append("%d bytes more than due in thread 0's outbox: %s" % (len(got) - k, bytes(got[k:k + 8]).hex(" ")))
    if rig.out[1]:
        faults.append("thread 1's outbox is not empty")
    return faults


def fw_rig(clk_hz, path=None):
    path = path or pj.fw_path(FW)
    assert os.path.exists(path), "the firmware %s does not exist" % path
    return pj.Rig(path, clk_hz, max_words=MAX_WORDS)


def assert_scenario(name, clk_hz, make_rig=fw_rig, limits=False):
    faults = verify(*run_scenario(name, clk_hz, make_rig), limits=limits)
    assert not faults, "%s at %d MHz: %s" % (name, clk_hz // 1_000_000, "; ".join(faults[:6]))


# ---------------------------------------------------------------- broken copies

def replace(edges, old, new):
    """The copy with the pulse old = (start, length) moved to new."""
    e = pj.invert(edges, old[0], old[0] + old[1])
    return pj.invert(e, new[0], new[0] + new[1])


def broken_copies(wd, wg, gate, clk_hz, id_end):
    """[(what, wd, wg, id_end)]: copies of one good write, each past one limit
    of TASK.md for any firmware the sheet allows: every edit is placed from
    the recording's own events and the limit itself."""
    w = parse_write(wd, gate, clk_hz)
    p = w.pulses

    def cyc(ns):
        return ns * clk_hz / 1e9
    at, h = {}, 0                            # half cell -> pulse
    for i, x in enumerate(p):
        if i:
            h += 1 if (x[0] - p[i - 1][0]) < cyc(3000) else 2
        at[h] = x
    w200 = int(cyc(200))

    def add(half):
        a = at[half - 1][0] + int(cyc(2000))
        return pj.invert(wd, a, a + w200)
    data0 = [16 * k + 2 * i + 1 for k in range(7, 135) for i in range(8)]
    hole = next(x for x in data0 if x not in at)
    one = next(x for x in data0 if x in at)
    edc1 = next((x for x in range(16 * 135 + 1, 16 * 137, 2) if x not in at), None)
    out = [("a data bit 0 made 1", add(hole), wg, id_end),
           ("a data bit 1 made 0", pj.invert(wd, at[one][0], sum(at[one])), wg, id_end),
           ("a missing clock of the Data Mark restored", add(16 * 6 + 2 * 3), wg, id_end)]
    if edc1 is not None:
        out.append(("an EDC bit 0 made 1", add(edc1), wg, id_end))
    for half, lim in ((16 * 2 + 2, LONG), (16 * 6 + 1, SHORT), (16 * 6 + 5, None)):
        x = at[half]
        prev = at.get(half - 1) or at[half - 2]
        lim = lim or LONG
        late = prev[0] + int(cyc(lim[1]) + 1e-6) + 1
        early = prev[0] - int(-cyc(lim[0]) // 1) - 1
        out.append(("pulse %d late" % half, replace(wd, x, (late, w200)), wg, id_end))
        out.append(("pulse %d early" % half, replace(wd, x, (early, w200)), wg, id_end))
    x = at[16 * 9]
    out.append(("a pulse too short", replace(wd, x, (x[0], -int(-cyc(WIDTH[0]) // 1) - 1)), wg, id_end))
    out.append(("a pulse too long", replace(wd, x, (x[0], int(cyc(WIDTH[1]) + 1e-6) + 1)), wg, id_end))
    out.append(("WRITE GATE too early", wd,
                pj.invert(wg, p[0][0] - int(cyc(GATE_LEAD[1])) - 1, gate[0]), id_end))
    out.append(("WRITE GATE after the first pulse", wd, pj.invert(wg, gate[0], p[0][0] + 1), id_end))
    ff_end = at[16 * 138 - 1][0]
    out.append(("WRITE GATE off inside the (FF) byte", wd, pj.invert(wg, ff_end, gate[1]), id_end))
    out.append(("WRITE GATE off late", wd, pj.invert(wg, gate[1], p[-1][0] + int(cyc(GATE_FALL)) + 1), id_end))
    out.append(("the block too near its ID", wd, wg, p[0][0] - int(cyc(BLOCK_AT[0])) + 1))
    out.append(("the block too far from its ID", wd, wg, p[0][0] - int(cyc(BLOCK_AT[1])) - 1))
    return out


def judge_copy(wd, wg, clk_hz, id_end, want):
    """Faults of a recording that holds one write."""
    gates = gate_intervals(wg)
    if len(gates) != 1:
        return ["%d gate intervals" % len(gates)]
    w = parse_write(wd, gates[0], clk_hz)
    block, faults = block_of(w)
    if block != want:
        faults = faults + ["the content differs"]
    return faults + limits_of(w, clk_hz, id_end)


def only_gate(rig, k):
    """The WRITE GATE edges with the k-th active time alone."""
    a, b = gate_intervals(rig.edges(WG))[k]
    return [(0, 0), (a, 1), (b, 0)]


def assert_broken(rig, dr, sc):
    c = sc.cmds[0]
    wg = only_gate(rig, 0)
    a, b = wg[1][0], wg[2][0]
    wd = [(0, 0)] + [e for e in rig.edges(WD) if a <= e[0] <= b]    # the first write alone
    id_end = dr.time(c.npass, dr.track.info[c.sec]["id_end"])
    assert judge_copy(wd, wg, rig.clk_hz, id_end, c.write) == []
    for what, wd2, wg2, ie in broken_copies(wd, wg, gate_intervals(wg)[0], rig.clk_hz, id_end):
        assert judge_copy(wd2, wg2, rig.clk_hz, ie, c.write), "not caught: %s" % what


# ---------------------------------------------------------------- the firmware's tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_fm_floppy_fits(clk_hz):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "the firmware %s does not exist" % path
    _, _, words = pj.assemble(path, clk_hz, max_words=MAX_WORDS)
    assert 0 < words <= MAX_WORDS
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bare = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                          capture_output=True, text=True, timeout=120)
    assert bare.returncode == 0, "without -D: " + bare.stdout + bare.stderr
    report += "\n" + bare.stdout
    bad = [x for x in report.splitlines()
           if any(k in x.split() or k + ":" in x.split() for k in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ["mixed", "slow", "fast"])
def test_fm_floppy_decodes(name, clk_hz):
    assert_scenario(name, clk_hz)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ["write_slow", "write_fast"])
def test_fm_floppy_timing(name, clk_hz):
    assert_scenario(name, clk_hz, limits=True)


@pytest.mark.parametrize("name", ["bad_id", "soft_id", "bad_data", "not_found", "no_block"])
def test_fm_floppy_errors(name):
    assert_scenario(name, pj.CLOCKS[0])


def test_fm_floppy_broken():
    rig, dr, sc = run_scenario("write_slow", pj.CLOCKS[0], fw_rig)
    faults = verify(rig, dr, sc, limits=True)
    assert not faults, "; ".join(faults[:6])
    assert_broken(rig, dr, sc)


# ---------------------------------------------------------------- a controller in Python, for the self-checks

class ModelRig:
    """pj.Rig's interface around a Python device in place of the chip. It
    jumps from event to event of the drive and the device."""

    def __init__(self, clk_hz, device):
        self.clk_hz, self.cycle, self.pad = clk_hz, 0, 0
        self.inbox = collections.deque()
        self.models, self.out, self.out_at = [], {0: [], 1: []}, {0: [], 1: []}
        self.trace = [(0, 0)]
        self.dev = device
        device.attach(self)

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def add(self, m):
        self.models.append(m)
        return m

    def send(self, data):
        self.inbox.extend(data)

    def level(self, pin):
        return (self.pad >> pin) & 1

    def set_ext(self, pin, v):
        self.pad = (self.pad & ~(1 << pin)) | (v << pin)
        if self.trace[-1][0] == self.cycle:
            self.trace[-1] = (self.cycle, self.pad)
        elif self.trace[-1][1] != self.pad:
            self.trace.append((self.cycle, self.pad))

    def push(self, b):
        self.out[0].append(b)
        self.out_at[0].append(self.cycle)

    edges = pj.Rig.edges

    def run(self, cycles=None, until=None, limit=None):
        end = self.cycle + int(cycles if until is None else limit)
        while self.cycle < end:
            if until and until(self):
                return True
            for m in self.models:
                m(self)
            self.dev.tick(self)
            self.cycle = min([end, self.dev.next] + [m.next for m in self.models if m.next > self.cycle])
        return bool(until and until(self))


class Controller:
    """What TASK.md asks for, in Python: a right device, with its choices
    inside the limits as parameters, and wrong devices by `fault`."""

    def __init__(self, at=352.0, lead=2.0, width=200.0, tail=8, fall=1.5, reply=5.0, fault=None):
        self.par = (at, lead, width, tail, fall, reply)
        self.fault = fault
        self.next = 1 << 60
        self.jobs = []
        self.state = "idle"

    def attach(self, rig):
        self.us = rig.clk_hz / 1e6
        self.rd = self.ix = 0
        self.last = None
        self.sh = 0
        self.jobs = [(1, "go", None)]
        self.next = 1

    def at_(self, c, what, arg=None):
        self.jobs.append((int(round(c)), what, arg))
        self.jobs.sort(key=lambda j: j[0])

    def tick(self, rig):
        c = rig.cycle
        rd, ix = rig.level(RD), rig.level(INDEX)
        if rd and not self.rd:
            self.pulse(rig, c)
        if ix and not self.ix and self.state != "idle":
            self.turns += 1
            if self.turns >= (2 if self.fault == "gives up early" else 3) and self.state in ("search", "block"):
                self.finish(c, NOT_FOUND)
                if self.op == WRITE and self.fault == "leaves the data in the inbox":
                    rig.inbox.extendleft(reversed(self.pay))
        self.rd, self.ix = rd, ix
        while self.jobs and self.jobs[0][0] <= c:
            _, what, arg = self.jobs.pop(0)
            if what == "go":
                self.command(rig, c)
            elif what == "push":
                rig.push(arg)
            else:
                rig.set_ext(*arg)
        self.next = self.jobs[0][0] if self.jobs else 1 << 60

    def finish(self, c, status):
        self.state = "idle"
        self.at_(c + self.par[5] * self.us, "push", status)
        self.at_(c + (self.par[5] + 2) * self.us, "go")

    def command(self, rig, c):
        if not rig.inbox:
            return
        q = rig.inbox
        self.op, self.t, self.s = q.popleft(), q.popleft(), q.popleft()
        if self.op == WRITE:
            self.mark, n = q.popleft(), q.popleft()
            self.pay = [q.popleft() for _ in range(n)]
        self.state, self.turns, self.field = "search", 0, None

    def pulse(self, rig, c):
        d = (c - self.last) / self.us if self.last is not None else 99
        self.last = c
        for b in ([1] if d < 2.8 else [0, 1] if d < 5 else [0, 0, 0, 0, 1]):
            self.half(rig, c, b)

    def half(self, rig, c, b):
        if self.state not in ("search", "block"):
            return
        self.sh = ((self.sh << 1) | b) & 0xFFFFFFFF
        if self.field is not None:
            self.nh += 1
            if self.nh % 16 == 0:
                # a last bit 0 shows only at the next clock, which starts the next cell
                self.cell_end = c + (2 * self.us if b else 0)
                self.byte(rig, c, sum(((self.sh >> (2 * i)) & 1) << i for i in range(8)))
            return
        # A mark ends with a data half; the zeros before it fix the phase.
        clk = sum(((self.sh >> (2 * i + 1)) & 1) << i for i in range(16))
        dat = sum(((self.sh >> (2 * i)) & 1) << i for i in range(16))
        if clk >> 8 == 0xFF and dat >> 8 == 0 and (clk & 0xFF == 0xC7 or
                                                 (self.fault == "ignores clocks" and clk & 0xFF == 0xFF)):
            m = dat & 0xFF
            if m == IDAM:
                self.field, self.nh = [m], 0
                if self.fault != "takes any later block":
                    self.state = "search"
            elif m in (DAM, DDAM) and self.state == "block":
                self.field, self.nh = [m], 0
                self.at_(c, "push", m)

    def byte(self, rig, c, v):
        self.field.append(v)
        f = self.field
        if f[0] == IDAM:
            if len(f) == 7:
                self.field = None
                match = (f[1] == self.t or self.fault == "ignores the track") and f[3] == self.s
                if match and (edc(f) == 0 or self.fault == "ignores the ID's EDC"):
                    if self.op == WRITE:
                        self.write(self.cell_end)
                    else:
                        self.state = "block"
            return
        if len(f) <= 129:
            self.at_(c, "push", v)
        elif len(f) == 131:
            self.field = None
            self.finish(c, OK if edc(f) == 0 or self.fault == "ignores the data's EDC" else BAD_EDC)

    def write(self, id_end):
        at, lead, width, tail, fall, _ = self.par
        self.state = "writing"
        pay = (self.pay + [0xE5 if self.fault == "pads with E5" else 0] * 128)[:128]
        pairs = data_field(self.mark, pay)
        if self.fault == "no missing clocks":
            pairs[6] = (0xFF, self.mark)
        t = int(round(id_end + at * self.us))
        half = int(round(2 * self.us))
        wide = width * self.us / 1000
        wide = int(wide + 1e-6) if width > 1000 else -int(-(wide - 1e-6) // 1)
        hs = [h for h in halves_of(pairs + field([0xFF] * 5)) if h < 137 * 16 + 2 * tail]
        self.at_(t - lead * self.us, "pin", (WG, 1))
        for h in hs:
            self.jobs.append((t + h * half, "pin", (WD, 1)))
            self.jobs.append((t + h * half + wide, "pin", (WD, 0)))
        done = t + hs[-1] * half + int(round(fall * self.us))
        self.at_(done, "pin", (WG, 0))
        self.finish(done, OK)


def model_rig(**par):
    return lambda clk_hz: ModelRig(clk_hz, Controller(**par))


# Right devices at both ends and in the middle of every limit of TASK.md.
RIGHT = [dict(), dict(at=321.0, lead=0.0, width=150.0, tail=8, fall=0.2, reply=0.0),
         dict(at=383.0, lead=4.0, width=1100.0, tail=32, fall=8.0, reply=97.0),
         dict(at=352.0, lead=1.0, width=600.0, tail=19, fall=4.0, reply=50.0)]


def test_fm_floppy_selfcheck_vectors():
    """The codewords the CRC catalogue records for this format (KR36.25), its
    check value, and ECMA-54's four marks as (clock, data) patterns."""
    assert with_edc(bytes.fromhex("FE00000001"))[-2:] == [0xF1, 0xD3]
    assert with_edc([0xFB] + [0xE5] * 256)[-2:] == [0xA4, 0x0C]
    assert edc(b"123456789") == 0x29B1
    assert edc(bytes.fromhex("FE00000001F1D3")) == 0
    # 6.1.10: "missing" clocks B6 B4 for (FC)*, B6 B5 B4 for the others (B8 is recorded first)
    for m, gone in ((IXAM, (6, 4)), (IDAM, (6, 5, 4)), (DAM, (6, 5, 4)), (DDAM, (6, 5, 4))):
        hs = halves_of([(MARK_CLOCK[m], m)])
        assert {(8 - n) * 2 for n in range(1, 9)} - set(hs) == {(8 - n) * 2 for n in gone}
        assert {h // 2 for h in hs if h % 2} == {8 - n for n in range(1, 9) if (m >> (n - 1)) & 1}


def test_fm_floppy_selfcheck_track():
    """The played track keeps the spacings TASK.md promises and the source's
    limits (6.1.5), and the judge's sectors have the bytes of the layout."""
    seen = 0
    for name in SCENARIOS:
        for clk in pj.CLOCKS:
            rig, dr, sc = run_scenario(name, clk, model_rig(**RIGHT[3]))
            e = rises(rig.edges(RD))
            gates = gate_intervals(rig.edges(WG))
            odd = 0
            for a, b in zip(e, e[1:]):
                ns = rig.ns(b - a)
                if any(a < g1 and b > g0 for g0, g1 in gates):
                    continue                 # READ DATA rests while the chip writes
                if not (1800 <= ns <= 2500 or 3100 <= ns <= 4300):
                    odd += 1
                    assert 900 <= ns <= 6100, "%s: a spacing of %.0f ns" % (name, ns)
            assert odd <= 2 * len(sc.sectors) * dr.npass, "%s: %d odd spacings" % (name, odd)
            for _, n, v in pj.pulses(rig.edges(RD)):
                assert v == 0 or 150 <= rig.ns(n) <= 250
            seen += len(e)
    assert seen > 10000


SCENARIOS = ["mixed", "slow", "fast", "write_slow", "write_fast", "bad_id", "soft_id", "bad_data",
             "not_found", "no_block"]


@pytest.mark.parametrize("k", range(len(RIGHT)))
def test_fm_floppy_selfcheck_model(k):
    """Right devices at the ends of every limit pass every scenario."""
    for name in SCENARIOS:
        for clk in pj.CLOCKS:
            assert_scenario(name, clk, model_rig(**RIGHT[k]), limits=True)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
@pytest.mark.parametrize("k", range(len(RIGHT)))
def test_fm_floppy_selfcheck_copies(k, clk_hz):
    """Every broken copy is caught on every right device."""
    for name in ("write_slow", "write_fast"):
        assert_broken(*run_scenario(name, clk_hz, model_rig(**RIGHT[k])))


@pytest.mark.parametrize("fault,names", [
    ("ignores the ID's EDC", ["bad_id", "soft_id"]), ("ignores the data's EDC", ["bad_data"]),
    ("takes any later block", ["no_block"]), ("leaves the data in the inbox", ["not_found"]),
    ("ignores clocks", ["slow", "fast"]), ("ignores the track", ["slow", "not_found"]),
    ("gives up early", ["not_found", "no_block"]), ("pads with E5", ["mixed", "slow"]),
    ("no missing clocks", ["mixed", "write_slow"])])
def test_fm_floppy_selfcheck_faults(fault, names):
    """A device with one fault fails each scenario meant to show it."""
    for name in names:
        with pytest.raises(AssertionError):
            assert_scenario(name, pj.CLOCKS[0], model_rig(fault=fault), limits=True)


@pytest.mark.parametrize("par", [dict(at=318.0), dict(at=386.0), dict(lead=4.1), dict(lead=-0.1), dict(width=130.0),
                                 dict(width=1150.0), dict(tail=6), dict(tail=34), dict(fall=8.2), dict(reply=103.0)])
def test_fm_floppy_selfcheck_outside(par):
    """A device just outside one limit fails."""
    with pytest.raises(AssertionError):
        assert_scenario("write_slow", pj.CLOCKS[0], model_rig(**par), limits=True)


def test_fm_floppy_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for name in ("write_slow", "bad_data"):
        with pytest.raises(AssertionError):
            assert_scenario(name, pj.CLOCKS[0], lambda clk: fw_rig(clk, str(null)), limits=True)
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(str(null), case["clk_hz"], host_gap=0, max_words=MAX_WORDS)
    with pytest.raises(AssertionError):
        run_case(rig, case)


# ---------------------------------------------------------------- the RTL case

def words_of(clk_hz):
    """max_words for the bench: 256 unless the firmware needs more."""
    try:
        pj.assemble(pj.fw_path(FW), clk_hz)
        return 256
    except (OSError, ValueError):
        return 512


def rtl_case(clk_hz=RTL_CLK_HZ):
    """One short WRITE: find the Sector Identifier, check it, write the Data
    Block (11 host bytes, 117 of fill), report. The host drains the outbox."""
    r = random.Random("fm_floppy rtl")
    data = rnd(r, 11)
    tr = Track([sector(39, 18, rnd(r, 128))], 60)
    info = tr.info[0]
    lead = 13 * 8 + 3 * 8                     # 3 (FF) bytes, then the Sector Identifier
    dr = Drive(tr, clk_hz, start=info["id_end"] - lead, seed=20)
    end = int((lead + 96 + (137 + TAIL_BYTES[1]) * 8 + 4) * dr.L + STATUS_NS * clk_hz / 1e9)

    def check(rig):
        gates = gate_intervals(rig.edges(WG))
        assert len(gates) == 1, "WRITE GATE was active %d times, one write is due" % len(gates)
        faults = judge_copy(rig.edges(WD), rig.edges(WG), rig.clk_hz, dr.time(0, info["id_end"]),
                            (DAM, pad(data)))
        assert not faults, "; ".join(faults[:6])
        assert list(rig.out[0]) == [OK], "outbox %s, one 00 is due" % bytes(rig.out[0]).hex(" ")
        assert not rig.out[1]

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=[WRITE, 39, 18, DAM, len(data)] + data, models=[dr],
                cycles=end + 4000, pins={"rd": RD, "index": INDEX, "wd": WD, "wg": WG},
                max_words=words_of(clk_hz), check=check, drain=True)


def run_case(rig, case):
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_fm_floppy_rtl_case():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "the firmware %s does not exist" % path
    case = rtl_case()
    run_case(pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"]), case)


def test_fm_floppy_selfcheck_rtl_case():
    """The RTL case passes with every right device and is short enough."""
    for par in RIGHT:
        case = rtl_case()
        assert case["cycles"] < 170_000 and len(case["inbox"]) <= 16
        run_case(ModelRig(case["clk_hz"], Controller(**par)), case)
