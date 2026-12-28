"""Round 2 judge R2-3, mfm_floppy: Keyer is the disk controller on an MFM
floppy drive's read, write, index and write-gate lines (ECMA-70, 2nd ed.,
June 1986: MFM at 250 kbit/s, 256-byte sectors of track format 1 and
512-byte sectors of track format 2; the interface timing of a TEAC
FD-55BV-06). READ finds a sector identifier on the read data and returns the
sector; WRITE finds the identifier and writes the Data Block behind it.

The judge plays the disk: flux transitions at the source's rate limits, with
bit shift, speed ripple and write splices. Its decoder (Flux, marks, writes)
works on recorded edges alone: it reads the identifiers from RDATA and the
written block from WDATA and WGATE. No sigrok decoder exists for this
protocol, and no lower layer that sigrok decodes. Fact ids: facts.md, KR3.n.
"""

import bisect
import binascii
import functools
import math
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/mfm_floppy.s"
RDATA, INDEX = 11, 12               # ui3, ui4: from the drive, 1 = active
WDATA, WGATE = 21, 22               # uo5, uo6: to the drive, 1 = active
RTL_CLK_HZ = 16_000_000             # the RTL run (one WRITE)
REV_CLK_HZ = 20_000_000             # the run of a whole revolution

CELL = 4000.0                       # ns, the nominal bit cell (KR3.2, KR3.3)
HALF = CELL / 2
BYTE = 8 * CELL
RATE = 0.035                        # average cell length over a sector (KR3.4)
RIPPLE = 0.015                      # slow speed ripple of the drive (KR3.26)
SHIFT = 220.0                       # ns, displacement of any one transition
GAP3 = {1: 54, 2: 80}               # Data Block Gap by format (KR3.17)
READ, WRITE = 1, 2
OK, BAD_EDC, NOT_FOUND = 0, 1, 2

W_TOL = 0.005                       # written intervals (KR3.21)
START_TOL = 48_000.0                # ns, the new Data Block's place
GATE_EDGE = 8_000.0                 # ns, WGATE edges to WDATA pulses (KR3.22)
TAIL = (28_000.0, 256_000.0)        # ns, end of the EDC to WGATE off
STATUS_NS = 1e6                     # ns, status byte after the end of the work
MUTE_NS = 1e6                       # ns, no read data after WGATE off (KR3.24)


# ------------------------------------------------------------ line code, EDC

def edc(data, reg=0xFFFF):
    """The shift register of ECMA-70 Appendix F, bit by bit (KR3.12, 13)."""
    for b in data:
        for i in range(7, -1, -1):
            fb = ((reg >> 15) ^ (b >> i)) & 1
            reg = (reg << 1) & 0xFFFF
            if fb:
                reg ^= 0x1021
    return reg


def with_edc(data):
    r = edc(data)
    return bytes(data) + bytes([r >> 8, r & 0xFF])


def encode(data, prev, star=False):
    """MFM half cells ('1' = a flux transition): for each bit the cell
    boundary, then the cell's centre (KR3.5, 6). B8 first (KR3.8). `prev` is
    the bit before. star: every byte lacks the transition between B4 and B3
    (KR3.9)."""
    out = []
    for b in data:
        for i in range(7, -1, -1):
            d = (b >> i) & 1
            c = 0 if (prev or d or (star and i == 2)) else 1
            out.append("%d%d" % (c, d))
            prev = d
    return "".join(out)


SYNC = "0100010010001001"           # (A1)*, 0x4489
assert encode(b"\xa1", 0, True) == SYNC


# ------------------------------------------------------------ the disk

class Disk:
    """Builds the flux of a stretch of track, in ns."""

    def __init__(self, seed, t0=0.0, shift=SHIFT, ripple=RIPPLE):
        self.rng = random.Random(seed)
        self.t = t0                 # start of the next cell
        self.shift, self.ripple = shift, ripple
        self.phase = self.rng.random() * 6.28
        self.rate = 0.0
        self.prev = 0
        self.flux = []              # ns
        self.index = []             # ns, rising edges
        self.splices = []           # ns
        self.fresh = False
        self.last_ideal = None

    def splice(self, rate):
        """Another writing starts here: new rate, new phase (KR3.18)."""
        self.rate = rate
        self.t += self.rng.random() * CELL
        self.splices.append(self.t)
        self.fresh = True

    def half(self):
        w = self.ripple * math.sin(self.phase + 2 * math.pi * self.t / 5e6)
        return HALF * (1 + self.rate + w)

    def raw(self, s):
        for ch in s:
            if ch == "1":
                r = self.rng.random()
                j = self.shift * (-1 if r < .25 else 1 if r < .5 else self.rng.uniform(-1, 1))
                if self.fresh and self.last_ideal is not None:
                    gap = self.t - self.last_ideal
                    if gap < 3500:
                        self.t += 3500 - gap
                    elif gap > 11500:
                        self.t -= gap - 11500
                self.fresh = False
                self.last_ideal = self.t
                self.flux.append(self.t + j)
            self.t += self.half()

    def put(self, data, star=False):
        self.raw(encode(data, self.prev, star))
        self.prev = data[-1] & 1

    def gap(self, n):
        if n:
            self.put(b"\x4e" * n)

    def ident(self, chrn, bad=0):
        self.put(bytes(12))
        self.put(b"\xa1" * 3, True)
        b = bytearray(with_edc(b"\xa1\xa1\xa1\xfe" + bytes(chrn))[3:])
        if bad:
            b[1 + (bad >> 3) % 6] ^= 1 << (bad & 7)
        self.put(bytes(b))

    def block(self, mark, data, bad=0):
        self.put(bytes(12))
        self.put(b"\xa1" * 3, True)
        b = bytearray(with_edc(b"\xa1\xa1\xa1" + bytes([mark]) + bytes(data))[3:])
        if bad:
            b[1 + (bad >> 3) % (len(b) - 1)] ^= 1 << (bad & 7)
        self.put(bytes(b))

    def sector(self, chrn, mark, data, frate, drate, bad_id=0, bad_data=0, gap3=None):
        """Identifier, gap, a Data Block written later at another rate, gap."""
        n = chrn[3]
        assert len(data) == 128 << n
        self.ident(chrn, bad_id)
        self.gap(21)
        self.splice(drate)
        self.block(mark, data, bad_data)
        k = self.rng.randrange(1, 8)
        self.gap(k)
        self.splice(frate)
        self.gap((GAP3[n] if gap3 is None else gap3) - k)

    def index_at(self, t):
        self.index.append(t)


class Drive:
    """The drive as a Rig model: RDATA pulses 0.5 to 1.5 us (KR3.23), none
    while WGATE is 1 and for 1 ms after (KR3.24), INDEX 2 to 5.5 ms (KR3.25).
    Uses only rig.cycle, rig.level and rig.set_ext."""

    def __init__(self, disk, clk_hz, seed=5):
        rng = random.Random(seed)
        c = lambda ns: max(1, int(round(ns * clk_hz / 1e9)))   # noqa: E731
        lo, hi = -(-clk_hz // 2_000_000) + 1, clk_hz * 3 // 2_000_000 - 1
        ev = []
        for t in disk.flux:
            a = c(t)
            ev.append((a, 1, RDATA))
            ev.append((a + rng.randint(lo, hi), 0, RDATA))
        for t in disk.index:
            ev.append((c(t), 1, INDEX))
            ev.append((c(t + rng.uniform(2.1e6, 5.4e6)), 0, INDEX))
        ev.sort()
        self.ev, self.i = ev, 0
        self.next = ev[0][0] if ev else 1 << 60
        self.mute = c(MUTE_NS)
        self.until = -1

    def __call__(self, rig):
        now = rig.cycle
        if now < self.next:
            return
        while self.i < len(self.ev) and self.ev[self.i][0] <= now:
            _, v, pin = self.ev[self.i]
            self.i += 1
            if pin == RDATA and v:
                if rig.level(WGATE):
                    self.until = now + self.mute
                if now < self.until:
                    continue
            rig.set_ext(pin, v)
        self.next = self.ev[self.i][0] if self.i < len(self.ev) else 1 << 60


# ------------------------------------------------------------ the decoder

class Flux:
    """Half cells from the times (ns) of flux transitions. Fixed windows on
    the nominal cell: below 1.25 cells is 1, below 1.75 is 1.5, else 2; under
    0.6 or over 2.6 cells the string gets an 'X' (a splice or a silence)."""

    def __init__(self, times):
        raw, self.pos, self.at, n = [], [], [], 0
        last = None
        for t in times:
            if last is not None:
                x = (t - last) / CELL
                s = "X1" if not 0.6 <= x <= 2.6 else "01" if x < 1.25 else "001" if x < 1.75 else "0001"
            else:
                s = "1"
            raw.append(s)
            n += len(s)
            self.pos.append(n - 1)
            self.at.append(t)
            last = t
        self.raw = "".join(raw)

    def time(self, idx):
        """ns of the start of half cell idx, from the nearest transition."""
        k = min(max(bisect.bisect_left(self.pos, idx), 0), len(self.pos) - 1)
        if k and abs(self.pos[k - 1] - idx) <= abs(self.pos[k] - idx):
            k -= 1
        return self.at[k] + (idx - self.pos[k]) * HALF

    def bytes(self, idx, n, prev):
        """(n bytes from half cell idx, whether every clock is right)."""
        out, good = bytearray(), True
        for k in range(n):
            s = self.raw[idx + 16 * k:idx + 16 * k + 16]
            if len(s) < 16 or "X" in s:
                return bytes(out), False
            v = int(s[1::2], 2)
            good &= s == encode(bytes([v]), prev)
            prev = v & 1
            out.append(v)
        return bytes(out), good


def rises(edges, clk_hz):
    return [c * 1e9 / clk_hz for c, v in edges[1:] if v]


def marks(flux):
    """[dict]: every identifier and Data Block read from the disk's side.
    A block's length is that of the identifier before it."""
    out, i, n = [], 0, None
    while True:
        i = flux.raw.find(SYNC * 3, i)
        if i < 0:
            return out
        kind, _ = flux.bytes(i + 48, 1, 1)
        if kind == b"\xfe":
            b, good = flux.bytes(i + 48, 7, 1)
            ok = good and edc(b"\xa1\xa1\xa1" + b) == 0
            n = b[4] if good and b[4] in GAP3 else None
            out.append(dict(kind="id", chrn=tuple(b[1:5]), ok=ok, end=flux.time(i + 48 + 7 * 16)))
        elif kind in (b"\xfb", b"\xf8") and n:
            size = 128 << n
            b, good = flux.bytes(i + 48, size + 3, 1)
            if len(b) == size + 3:
                out.append(dict(kind="data", mark=b[0], data=b[1:-2], end=flux.time(i + 48 + 16 * len(b)),
                                ok=good and edc(b"\xa1\xa1\xa1" + b) == 0))
        i += 48


def read_edges(rig):
    return {p: rig.edges(p) for p in (RDATA, INDEX, WDATA, WGATE)}


def writes(edges, clk_hz, ids):
    """[(block, problems)] for each time WGATE was on, from the recorded
    edges and the identifiers read from RDATA. Every limit of TASK.md on the
    written signal is measured here."""
    ns = 1e9 / clk_hz
    gate = [(c0 * ns, (c0 + n) * ns) for c0, n, v in pj.pulses(edges[WGATE]) if v]
    if edges[WGATE][-1][1]:
        return [(None, ["WGATE is still 1 at the end of the run"])]
    pw = [(c0 * ns, n * ns) for c0, n, v in pj.pulses(edges[WDATA]) if v]
    stray = [t for t, _ in pw if not any(a <= t <= b for a, b in gate)]
    out = []
    if stray:
        out.append((None, ["WDATA pulse at %.1f us while WGATE is 0" % (stray[0] / 1e3)]))
    for on, off in gate:
        bad = []
        ps = [(t, w) for t, w in pw if on <= t <= off]
        before = [m for m in ids if m["kind"] == "id" and len(m["chrn"]) == 4 and m["end"] < on]
        blk = dict(on=on, off=off, ident=before[-1] if before else None)
        out.append((blk, bad))
        if not ps or not before:
            bad.append("WGATE on at %.1f us with %d WDATA pulses, %d identifiers read before"
                       % (on / 1e3, len(ps), len(before)))
            continue
        for t, w in ps:
            if not 100 <= w + 1e-6 or w > 2500 + 1e-6:
                bad.append("WDATA pulse of %.0f ns at %.1f us (100 to 2500)" % (w, t / 1e3))
                break
        ts = [t for t, _ in ps]
        for a, b in zip(ts, ts[1:]):
            x = b - a
            if min(abs(x - nom) - W_TOL * nom for nom in (4000, 6000, 8000)) > 1e-3:
                bad.append("WDATA interval of %.0f ns at %.1f us (4, 6 or 8 us, 0.5 %%)" % (x, a / 1e3))
                break
        if ts[0] - on > GATE_EDGE + 1e-3:
            bad.append("first WDATA pulse %.1f us after WGATE" % ((ts[0] - on) / 1e3))
        if off - ts[-1] > GATE_EDGE + 1e-3:
            bad.append("WGATE off %.1f us after the last WDATA pulse" % ((off - ts[-1]) / 1e3))
        f = Flux(ts)
        i = f.raw.find(SYNC * 3)
        if i < 0:
            bad.append("no three (A1)* bytes in what was written")
            continue
        end_id = blk["ident"]["end"]
        if on < end_id + BYTE:
            bad.append("WGATE on %.1f us after the identifier" % ((on - end_id) / 1e3))
        d = f.time(i) - end_id - 34 * BYTE
        blk["place"] = d
        if abs(d) > START_TOL:
            bad.append("the Data Block starts %+.1f us from its place 22 bytes after the identifier" % (d / 1e3))
        z = 0
        while i - 2 * z - 2 >= 0 and f.raw[i - 2 * z - 2:i - 2 * z] == "10":
            z += 1
        if z not in (95, 96):
            bad.append("%d zero bits before the first (A1)*, not 12 (00)-bytes" % z)
        j = i - 192 - 16
        while j >= 0:
            b, good = f.bytes(j, 1, 0)
            if b != b"\x4e" or not good:
                bad.append("%s written in the gap before the Data Block, not (4E)" % b.hex())
                break
            j -= 16
        n = blk["ident"]["chrn"][3]
        size = 128 << n if n in GAP3 else 0
        b, good = f.bytes(i + 48, size + 3, 1)
        if len(b) < size + 3 or not good:
            bad.append("only %d good bytes after the (A1)* bytes, wanted %d" % (len(b), size + 3))
            continue
        blk.update(mark=b[0], data=b[1:-2])
        if edc(b"\xa1\xa1\xa1" + b):
            bad.append("EDC wrong: wrote %s" % b[-2:].hex())
        e = i + 48 + 16 * (size + 3)
        te = f.time(e)
        if not TAIL[0] <= off - te <= TAIL[1]:
            bad.append("WGATE off %.1f us after the EDC (28 to 256)" % ((off - te) / 1e3))
        tail = f.raw[e:]
        want = encode(b"\x4e" * (len(tail) // 16 + 1), b[-1] & 1)
        if tail != want[:len(tail)] or len(tail) < 14:
            bad.append("what follows the EDC is not (4E)")
    return out


# ------------------------------------------------------------ a case

class Case:
    """A disk, the commands the host sends (all at once), and what must come
    back. steps: (op, chrn, mark, payload, mode) in the order of the disk;
    mode is a status."""

    def __init__(self, disk, steps, tail_ns=1.5e6):
        self.disk, self.steps = disk, steps
        self.t_end = max(disk.t, disk.flux[-1]) + tail_ns

    def inbox(self):
        out = b""
        for op, chrn, mark, data, _ in self.steps:
            out += bytes([op]) + bytes(chrn)
            if op == WRITE:
                out += bytes([mark, len(data) & 0xFF, len(data) >> 8]) + bytes(data)
        return out

    def answers(self):
        out = []
        for op, _, mark, data, st in self.steps:
            out.append(bytes([mark]) + bytes(data) + bytes([st]) if op == READ and st != NOT_FOUND
                       else bytes([st]))
        return out


def full(chrn, data):
    return bytes(data) + bytes((128 << chrn[3]) - len(data))


def check_wire(case, edges, clk_hz):
    """The wire alone: every WRITE that finds its sector, and nothing else,
    is on WDATA, right in content, place and timing."""
    ids = marks(Flux(rises(edges[RDATA], clk_hz)))
    got = writes(edges, clk_hz, ids)
    bad = [p for _, ps in got for p in ps]
    assert not bad, bad[:6]
    want = [(tuple(c), m, full(c, d)) for op, c, m, d, st in case.steps if op == WRITE and st == OK]
    have = [(b["ident"]["chrn"], b["mark"], b["data"]) for b, _ in got]
    assert len(have) == len(want), "%d blocks written, %d wanted" % (len(have), len(want))
    for (b, _), h, w in zip(got, have, want):
        assert b["ident"]["ok"], "wrote behind an identifier with a wrong EDC: %s" % (h[0],)
        assert h[0] == w[0], "wrote behind identifier %s, wanted %s" % (h[0], w[0])
        assert h[1] == w[1], "Data Mark %02X, wanted %02X" % (h[1], w[1])
        assert h[2] == w[2], "wrote %s..., wanted %s..." % (h[2][:24].hex(), w[2][:24].hex())
    return ids, got


def check_host(case, edges, clk_hz, out, out_at, ids, got):
    """The outbox: every answer, and when its last byte came."""
    ans = case.answers()
    want = b"".join(ans)
    got_b = bytes(out)
    if got_b != want:
        k = next((i for i, (a, b) in enumerate(zip(got_b, want)) if a != b), min(len(got_b), len(want)))
        raise AssertionError("outbox: %d bytes, wanted %d; first difference at byte %d: %s, wanted %s"
                             % (len(got_b), len(want), k, got_b[k:k + 12].hex(), want[k:k + 12].hex()))
    ns = 1e9 / clk_hz
    idx = [c * ns for c, v in edges[INDEX][1:] if v]
    wr = iter(got)
    pos, prev = 0, 0.0
    blocks = [m for m in ids if m["kind"] == "data"]
    for (op, chrn, mark, data, st), a in zip(case.steps, ans):
        pos += len(a)
        t = out_at[pos - 1] * ns
        if st == NOT_FOUND:
            two = [x for x in idx if x > prev][1]
            lo, hi = two, two + 2 * STATUS_NS
        elif op == WRITE:
            off = next(wr)[0]["off"]
            lo, hi = off, off + STATUS_NS
        else:
            m = next(m for m in blocks if m["end"] > prev and m["data"] == bytes(data) and m["mark"] == mark)
            assert m["ok"] == (st == OK)
            lo, hi = m["end"] - BYTE, m["end"] + STATUS_NS
        assert lo <= t <= hi, "status of %s %s at %.1f us, wanted %.1f to %.1f us" % (
            {READ: "READ", WRITE: "WRITE"}[op], tuple(chrn), t / 1e3, lo / 1e3, hi / 1e3)
        prev = t


def check_run(case, rig, edges=None):
    edges = edges or read_edges(rig)
    ids, got = check_wire(case, edges, rig.clk_hz)
    check_host(case, edges, rig.clk_hz, rig.out[0], rig.out_at[0], ids, got)
    return got


# ------------------------------------------------------------ the cases

def payload(rng, n, mark=0xFB):
    b = bytearray(rng.randrange(256) for _ in range(128 << n))
    if mark == 0xF8:
        b[0] = 0x44                                          # 'D' (KR3.16)
    return bytes(b)


def trap(rng, chrn):
    """A data field that holds, as ordinary data, what the wanted identifier
    and Data Mark look like: (A1) with all its clocks is not (A1)*."""
    b = bytearray(payload(rng, chrn[3]))
    fake = bytes(8) + with_edc(b"\xa1\xa1\xa1\xfe" + bytes(chrn)) + b"\x4e" * 22
    fake += bytes(12) + b"\xa1\xa1\xa1\xfb" + bytes(range(40))
    b[20:20 + len(fake)] = fake
    return bytes(b)


def rates(rng, extreme):
    if extreme:
        a = rng.choice((-1, 1)) * 0.033
        return a, -a
    return rng.uniform(-.033, .033), rng.uniform(-.033, .033)


def start(seed, frate, index=False):
    d = Disk(seed, t0=20_000.0)
    d.rate = frate
    if index:
        d.gap(20)
        d.index_at(d.t)
        d.put(bytes(d.rng.randrange(256) for _ in range(16)))      # may be ill-defined (KR3.19)
        d.gap(16)
    else:
        d.gap(3)
    return d


@functools.lru_cache(None)
def case(name):
    """The cases of the 60 and 50 MHz runs."""
    rng = random.Random("mfm " + name)
    steps = []
    if name == "read256":
        a, b, c = (7, 1, 16, 1), (37, 0, 1, 1), (7, 1, 9, 1)
        d = start(1, 0.033, index=True)
        d.sector(c, 0xFB, trap(rng, a), 0.033, -0.033)
        x = payload(rng, 1)
        d.sector(a, 0xFB, x, 0.033, -0.033)
        y = payload(rng, 1, 0xF8)
        d.sector((36, 0, 1, 1), 0xFB, payload(rng, 1), 0.033, 0.01)
        d.sector(b, 0xF8, y, 0.033, -0.02)
        steps = [(READ, a, 0xFB, x, OK), (READ, b, 0xF8, y, OK)]
    elif name == "read512":
        a, b = (0, 0, 1, 2), (39, 1, 9, 2)
        d = start(2, -0.033)
        x, y = bytes(511) + b"\x01", trap(rng, b)
        d.sector(a, 0xFB, x, -0.033, 0.033)
        d.sector((39, 1, 9, 1), 0xFB, payload(rng, 1), -0.033, 0.0)
        d.sector(b, 0xFB, y, -0.033, 0.033)
        steps = [(READ, a, 0xFB, x, OK), (READ, b, 0xFB, y, OK)]
    elif name == "write256":
        d = start(3, 0.033)
        s = [(5, 0, 1, 1), (5, 0, 2, 1), (5, 0, 3, 1), (5, 0, 4, 1)]
        old = [payload(rng, 1) for _ in s]
        for c, o in zip(s, old):
            d.sector(c, 0xFB, o, 0.033, -0.033)
        steps = [(WRITE, s[0], 0xFB, payload(rng, 1), OK), (WRITE, s[1], 0xF8, b"D", OK),
                 (WRITE, s[2], 0xFB, b"", OK), (READ, s[3], 0xFB, old[3], OK)]
    elif name == "write512":
        d = start(4, -0.033)
        s = [(20, 0, 8, 2), (20, 1, 8, 2), (20, 1, 3, 2)]
        for c in s:
            d.sector(c, 0xFB, payload(rng, 2), -0.033, rng.uniform(-.033, .033))
        steps = [(WRITE, s[1], 0xFB, payload(rng, 2), OK),
                 (WRITE, s[2], 0xFB, payload(rng, 2)[:rng.randrange(257, 511)], OK)]
    elif name == "bad_read":
        # a data field with a wrong EDC; then an identifier with a wrong EDC,
        # its Data Block, and the same identifier again, right
        a, b = (12, 1, 5, 1), (12, 1, 6, 1)
        d = start(5, 0.02)
        x, y = payload(rng, 1), payload(rng, 1)
        d.sector(a, 0xFB, x, 0.02, -0.03, bad_data=8 * 100 + 3)
        d.sector(b, 0xFB, payload(rng, 1), 0.02, 0.0, bad_id=8 * 5 + 1)
        d.sector(b, 0xFB, y, 0.02, 0.03)
        bad = bytearray(x)
        bad[100] ^= 1 << 3                                   # as the disk has it
        steps = [(READ, a, 0xFB, bytes(bad), BAD_EDC), (READ, b, 0xFB, y, OK)]
    elif name == "bad_write":
        b = (33, 0, 11, 1)
        d = start(6, -0.02)
        d.sector(b, 0xFB, payload(rng, 1), -0.02, 0.03, bad_id=8 * 4 + 0)
        d.sector(b, 0xFB, payload(rng, 1), -0.02, 0.0)
        x = payload(rng, 1)
        steps = [(WRITE, b, 0xFB, x[:77], OK)]
    return Case(d, steps)


@functools.lru_cache(None)
def revolution(op):
    """Format 2's whole track, 200 ms from index to index: nine sectors in a
    free order (KR3.20); the wanted one has a wrong identifier EDC (READ) or
    is not on the track (WRITE), so the answer is NOT_FOUND after the second
    index edge; then the first sector of the next turn is read."""
    rng = random.Random("rev %d" % op)
    d = Disk(20 + op, t0=20_000.0, shift=SHIFT)
    f = 0.01
    d.rate = f
    d.gap(20)
    t1 = d.t
    order = [1, 6, 2, 7, 3, 8, 4, 9, 5]
    data = {s: payload(rng, 2) for s in order}
    for turn in range(2):
        d.index_at(t1 + turn * 200e6)
        d.gap(146)
        for s in order[:9 if turn == 0 else 1]:
            c = (17, 1, s, 2)
            if op == WRITE and s == 9:
                c = (17, 0, 9, 2)
            d.sector(c, 0xFB, data[s], f, 0.0, bad_id=17 if (op == READ and s == 7) else 0)
        while turn == 0 and d.t < t1 + 200e6 - BYTE:
            d.gap(1)
    first = (READ, (17, 1, 1, 2), 0xFB, data[1], OK)
    if op == READ:
        steps = [(READ, (17, 1, 7, 2), 0xFB, b"", NOT_FOUND), first]
    else:
        steps = [(WRITE, (17, 1, 9, 2), 0xFB, payload(rng, 1)[:200], NOT_FOUND), first]
    return Case(d, steps)


CASES = ("read256", "read512", "write256", "write512")
ERRORS = ("bad_read", "bad_write")


@functools.lru_cache(None)
def fw_words(path, clk_hz):
    assert os.path.exists(path), "no firmware: %s does not exist" % path
    return pj.assemble(path, clk_hz, max_words=512)[2]


@functools.lru_cache(None)
def run_case(c, clk_hz, path=None):
    path = path or pj.fw_path(FW)
    fw_words(path, clk_hz)
    rig = pj.Rig(path, clk_hz, max_words=512)
    rig.add(Drive(c.disk, clk_hz))
    rig.send(c.inbox())
    rig.run(cycles=rig.cycles(c.t_end))
    return rig


# ------------------------------------------------------------ the firmware

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mfm_floppy_fits(clk_hz):
    path = pj.fw_path(FW)
    assert fw_words(path, clk_hz) <= 512
    for clk in (clk_hz, REV_CLK_HZ, RTL_CLK_HZ):
        fw_words(path, clk)                                  # it assembles for the slower runs
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    lines = [x for x in report.splitlines() if x.split()[:1] in (["LATE"], ["UNBOUNDED"], ["LIMIT"])]
    assert not lines, lines


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", CASES)
def test_mfm_floppy_decodes(name, clk_hz):
    check_run(case(name), run_case(case(name), clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mfm_floppy_timing(clk_hz):
    """The source's own limits (KR3.4, 7) on the written block, on top of the
    drive's tighter ones, which writes() measures in every run."""
    rig = run_case(case("write256"), clk_hz)
    e = read_edges(rig)
    ids = marks(Flux(rises(e[RDATA], clk_hz)))
    got = [b for b, bad in writes(e, clk_hz, ids) if not bad]
    assert len(got) == 3, [p for _, ps in writes(e, clk_hz, ids) for p in ps][:5]
    t = rises(e[WDATA], clk_hz)
    for b in got:
        assert spacing_problems([x for x in t if b["on"] <= x <= b["off"]]) == []


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ERRORS)
def test_mfm_floppy_errors(name, clk_hz):
    """A wrong EDC in the data gives status 01; an identifier with a wrong
    EDC is neither read nor written behind."""
    check_run(case(name), run_case(case(name), clk_hz))


@pytest.mark.parametrize("op", (READ, WRITE))
def test_mfm_floppy_not_found(op):
    c = revolution(op)
    check_run(c, run_case(c, REV_CLK_HZ))


def test_mfm_floppy_broken():
    """One WDATA pulse taken out of the recording, and one of RDATA's."""
    clk = pj.CLOCKS[0]
    c = case("write256")
    rig = run_case(c, clk)
    check_run(c, rig)
    broken_copies_fail(c, rig)


def broken_copies_fail(c, rig):
    for pin, frac in ((WDATA, .5), (WDATA, .11), (WGATE, .0), (RDATA, None)):
        e = read_edges(rig)
        p = [(a, n) for a, n, v in pj.pulses(e[pin]) if v]
        if pin == RDATA:                                     # in the first identifier's bytes
            t = marks(Flux(rises(e[RDATA], rig.clk_hz)))[0]["end"] * rig.clk_hz / 1e9
            a, n = [x for x in p if x[0] < t][-12]
        else:
            a, n = p[int(frac * len(p))]
        e[pin] = pj.invert(e[pin], a, a + n)
        with pytest.raises(AssertionError):
            check_run(c, rig, e)


# ------------------------------------------------------------ self-checks

def spacing_problems(times):
    """KR3.4 and KR3.7 as the source words them: each spacing against the
    average length of the preceding eight bit cells, that average against
    the average over the whole stretch, and that against the nominal cell."""
    cls = []
    for a, b in zip(times, times[1:]):
        x = (b - a) / CELL
        cls.append((b - a, 1.0 if x < 1.25 else 1.5 if x < 1.75 else 2.0))
    out = []
    long_ = sum(x for x, _ in cls) / sum(k for _, k in cls)
    if abs(long_ / CELL - 1) > RATE:
        out.append("long-term average %.0f ns" % long_)
    for i in range(8, len(cls)):
        s = k = 0
        j = i
        while k < 8:
            j -= 1
            s += cls[j][0]
            k += cls[j][1]
        avg = s / k
        if abs(avg / long_ - 1) > 0.08:
            out.append("short-term average %.0f ns" % avg)
        r = cls[i][0] / avg
        lo, hi = {1.0: (.80, 1.20), 1.5: (1.30, 1.65), 2.0: (1.85, 2.25)}[cls[i][1]]
        if not lo - 1e-9 <= r <= hi + 1e-9:
            out.append("spacing %.3f of the average cell, a %.1f" % (r, cls[i][1]))
    return out


class Fake:
    """What a right controller would have recorded for a case: the judge's
    own waveform. It knows the case, not the decoder. `o` holds the free
    choices and the faults."""

    def __init__(self, c, clk_hz, place=0.0, width=500.0, tail=1, pre=0, stretch=0.0,
                 status=0.5e6, zeros=12, star=True, swap=False, lsb=False, fill=0, bad_edc=0,
                 ignore_edc=False, late_gate=0.0, tail_byte=0x4E, early=0.0, noise=False, skip_star=0,
                 data_status=None):
        self.clk_hz = clk_hz
        self.out, self.out_at = {0: []}, {0: []}
        cy = lambda ns: int(round(ns * clk_hz / 1e9))        # noqa: E731
        lv = {WDATA: [], WGATE: []}
        plain = Flux(c.disk.flux)
        ms = marks(plain)
        t, quiet, k = 0.0, [], 0
        for (op, chrn, mark, data, st), ans in zip(c.steps, c.answers()):
            if st == NOT_FOUND:
                t = [x for x in c.disk.index if x > t][1] + status
            else:
                k = next(i for i in range(k, len(ms)) if ms[i]["kind"] == "id" and ms[i]["end"] > t
                         and ms[i]["chrn"] == tuple(chrn) and (ms[i]["ok"] or ignore_edc))
                if op == READ:
                    m = next(x for x in ms[k:] if x["kind"] == "data")
                    t = m["end"] + status
                    ans = bytes([m["mark"]]) + m["data"] + bytes([OK if m["ok"] else BAD_EDC])
                else:
                    s = ms[k]["end"] + 22 * BYTE + place
                    body = full(chrn, data) if not fill else bytes(data) + bytes([fill]) * (
                        (128 << chrn[3]) - len(data))
                    b = with_edc(b"\xa1\xa1\xa1" + bytes([mark]) + body)[3:]
                    if swap:
                        b = b[:-2] + b[:-3:-1]
                    if bad_edc:
                        b = b[:-1] + bytes([b[-1] ^ bad_edc])
                    if lsb:
                        b = b[:1] + bytes(int("{:08b}".format(x)[::-1], 2) for x in b[1:])
                    raw = encode(b"\x4e" * pre, 0) + encode(bytes(zeros), 0)
                    raw += encode(b"\xa1" * (3 - skip_star), 0, star) + encode(b, 1)
                    raw += encode(bytes([tail_byte]) * tail, b[-1] & 1)
                    h = HALF * (1 + stretch)
                    s -= pre * BYTE
                    ts = [s + i * h for i, x in enumerate(raw) if x == "1"]
                    on, off = ts[0] - 1000 - early, s + len(raw) * h + late_gate
                    lv[WGATE] += [(cy(on), 1), (cy(off), 0)]
                    for x in ts:
                        lv[WDATA] += [(cy(x), 1), (cy(x) + cy(width), 0)]
                    quiet.append((on, off + MUTE_NS))
                    t = off + status
            for i, x in enumerate(ans):
                self.out[0].append(x)
                self.out_at[0].append(cy(t))
        rd = []
        rng = random.Random(9)
        for x in c.disk.flux:
            if not any(a <= x < b for a, b in quiet):
                rd += [(cy(x), 1), (cy(x) + cy(rng.uniform(550, 1450)), 0)]
        ix = []
        for x in c.disk.index:
            ix += [(cy(x), 1), (cy(x + 3e6), 0)]
        if noise:
            lv[WDATA] += [(cy(c.t_end) - 500, 1), (cy(c.t_end) - 490, 0)]
        self._e = {RDATA: [(0, 0)] + rd, INDEX: [(0, 0)] + ix,
                   WDATA: [(0, 0)] + lv[WDATA], WGATE: [(0, 0)] + lv[WGATE]}

    def edges(self, pin):
        return list(self._e[pin])


TASK_EDC = (("a1a1a1fe05010302", b"", 0x2778), ("a1a1a1fb", b"Keyer" + bytes(251), 0xA96E),
            ("a1a1a1fb", bytes(512), 0xDA6E))


def test_mfm_floppy_selfcheck_vectors():
    # KR3.6's figure and KR3.21's: 1 1 0 0 1 0 1 is 4, 6, 6, 8 us
    r = encode(bytes([0b11001010]), 0)
    p = [i for i, x in enumerate(r) if x == "1"]
    assert [(b - a) * 2 for a, b in zip(p, p[1:])] == [4, 6, 6, 8]
    # ECMA-70 10.5.3's figure: 1 1 1 0 0 1 0 1: spacings 1, 1, 1.5, 1.5, 2
    p = [i for i, x in enumerate(encode(bytes([0b11100101]), 0)) if x == "1"]
    assert [(b - a) / 2 for a, b in zip(p, p[1:])] == [1, 1, 1.5, 1.5, 2]
    # Appendix E.2: 11 or 000 is t, 10 or 01 is 3t/2, 101 is 2t
    assert [encode(bytes([x]), 1)[:6] for x in (0b11000000, 0b10100000)] == ["010100", "010001"]
    # Appendix F: no example is printed. The register against the standard
    # library's CRC-CCITT, and the all-ZERO residue the appendix names.
    rng = random.Random(3)
    for _ in range(20):
        b = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 40)))
        assert edc(b) == binascii.crc_hqx(b, 0xFFFF)
        assert edc(with_edc(b)) == 0
    # the examples TASK.md prints
    for head, body, e in TASK_EDC:
        assert edc(bytes.fromhex(head) + body) == e
    assert int(SYNC, 2) == 0x4489
    assert "%04x" % int(encode(b"\xa1", 0), 2) == "44a9"
    # a (A1)* never appears in any legal MFM: 8, 6, 8 us needs the missing clock
    for b in range(1 << 11):                                 # every 11-bit stretch, at every offset
        assert SYNC not in encode(bytes([b >> 8, b & 0xFF, 0x00]), 0)
        assert SYNC not in encode(bytes([b >> 8, b & 0xFF, 0xFF]), 0)


def test_mfm_floppy_selfcheck_disk():
    """The judge's disk keeps the source's limits (KR3.4, 7) between splices,
    and the judge's decoder reads it at those limits."""
    for name in CASES + ERRORS:
        d = case(name).disk
        cut = [0.0] + d.splices + [d.t + 1e9]
        worst = 0
        for a, b in zip(cut, cut[1:]):
            t = [x for x in d.flux if a + 1000 <= x < b - 1000]
            if len(t) > 700:
                assert spacing_problems(t) == [], (name, a)
                worst += 1
        assert worst >= 1
        gaps = [y - x for x, y in zip(d.flux, d.flux[1:])]
        assert 3000 <= min(gaps) and max(gaps) <= 12000, (min(gaps), max(gaps))


@pytest.mark.parametrize("name", CASES + ERRORS)
def test_mfm_floppy_selfcheck_model(name):
    c = case(name)
    for clk in pj.CLOCKS + (REV_CLK_HZ, RTL_CLK_HZ):
        check_run(c, Fake(c, clk))
    clk = pj.CLOCKS[0]
    good = [dict(place=47_000, width=100, tail=8, status=.98e6), dict(place=-47_000, width=2500, pre=19),
            dict(pre=3, stretch=.0004), dict(tail=3, late_gate=0.0)]
    for o in good:
        check_run(c, Fake(c, clk, **o))
    if name == "write256":
        broken_copies_fail(c, Fake(c, clk))
        # the rate limit itself, on a clock fine enough to show it
        check_run(c, Fake(c, 10**9, stretch=.0048, tail=7))
        check_run(c, Fake(c, 10**9, stretch=-.0048))
        for x in (.0053, -.0053):
            with pytest.raises(AssertionError):
                check_run(c, Fake(c, 10**9, stretch=x))
    w = any(s[0] == WRITE and s[4] == OK for s in c.steps)
    bad = [dict(status=1.1e6), dict(noise=True)]
    if w:
        bad += [dict(place=60_000), dict(place=-60_000), dict(zeros=11), dict(zeros=13), dict(star=False),
                dict(skip_star=1), dict(swap=True), dict(bad_edc=1), dict(lsb=True), dict(width=80),
                dict(width=2600), dict(stretch=.006), dict(late_gate=4000), dict(tail=9), dict(tail=0),
                dict(tail_byte=0), dict(early=8000), dict(pre=22)]
    if any(s[0] == WRITE and len(s[3]) < 128 << s[1][3] for s in c.steps):
        bad.append(dict(fill=0xE5))
    if name in ("bad_read", "bad_write"):
        bad.append(dict(ignore_edc=True))
    for o in bad:
        with pytest.raises(AssertionError):
            check_run(c, Fake(c, clk, **o))
            print("passed but must not:", name, o)
    # the outbox: a wrong byte, a missing one, one too many
    for f in (lambda x: x[:-1] + [x[-1] ^ 1], lambda x: x[:-1], lambda x: x + [0]):
        r = Fake(c, clk)
        r.out[0] = f(r.out[0])
        with pytest.raises(AssertionError):
            check_run(c, r)


@pytest.mark.parametrize("op", (READ, WRITE))
def test_mfm_floppy_selfcheck_revolution(op):
    c = revolution(op)
    check_run(c, Fake(c, REV_CLK_HZ))
    for o in (dict(status=-1000.0), dict(status=2.2e6)):
        with pytest.raises(AssertionError):
            check_run(c, Fake(c, REV_CLK_HZ, **o))


@pytest.mark.parametrize("name", ("read256", "bad_write"))
def test_mfm_floppy_selfcheck_null(name, tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    c = case(name)
    rig = run_case(c, RTL_CLK_HZ, str(null))
    # the drive itself played the disk right: the decoder reads it all
    ids = marks(Flux(rises(rig.edges(RDATA), RTL_CLK_HZ)))
    assert [m["chrn"] for m in ids if m["kind"] == "id"][-1] == tuple(c.steps[-1][1])
    with pytest.raises(AssertionError):
        check_run(c, rig)


# ------------------------------------------------------------ the RTL run

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """One WRITE of 8 bytes into a 256-byte sector: the firmware must read the
    identifier, check it and write the block, the rest (00) (KR3.15). The
    disk's rate is within 1 % and its shift within 125 ns in this run."""
    chrn, data = (21, 1, 13, 1), b"Keyer\x00\xff\xa1"
    d = Disk(77, t0=2_000.0, shift=125.0, ripple=0.003)
    d.rate = -0.006
    d.gap(3)
    d.sector(chrn, 0xFB, bytes(range(256)), -0.006, 0.0, gap3=20)
    c = Case(d, [(WRITE, chrn, 0xFB, data, OK)])
    ident_end = marks(Flux(d.flux))[0]["end"]
    t_end = ident_end + (22 + 274) * BYTE + START_TOL + TAIL[1] + 60_000
    path = pj.fw_path(FW)
    small = os.path.exists(path) and pj.assemble(path, clk_hz, max_words=512)[2] <= 256

    def check(rig):
        check_wire(c, read_edges(rig), rig.clk_hz)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(c.inbox()), models=[Drive(d, clk_hz)],
                cycles=int(t_end * clk_hz / 1e9), pins={"rdata": RDATA, "index": INDEX, "wdata": WDATA,
                                                        "wgate": WGATE},
                max_words=256 if small else 512, check=check)


def test_mfm_floppy_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    fw_words(pj.fw_path(FW), RTL_CLK_HZ)
    c = rtl_case(RTL_CLK_HZ)
    assert len(c["inbox"]) <= 16 and c["cycles"] < 180_000
    rig = pj.Rig(pj.fw_path(c["fw"]), c["clk_hz"], c["symbols"], host_gap=0, max_words=c["max_words"])
    rig.send(c["inbox"])
    for f in c["models"]:
        rig.add(f)
    rig.run(cycles=c["cycles"])
    c["check"](rig)


def test_mfm_floppy_selfcheck_rtl(tmp_path):
    """The RTL case without firmware: its disk is readable, a right waveform
    passes its check and an idle chip fails it."""
    c = rtl_case(RTL_CLK_HZ)
    assert len(c["inbox"]) <= 16 and c["cycles"] < 180_000
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig = pj.Rig(str(null), c["clk_hz"])
    for f in c["models"]:
        rig.add(f)
    rig.run(cycles=c["cycles"])
    with pytest.raises(AssertionError):
        c["check"](rig)
    ids = marks(Flux(rises(rig.edges(RDATA), rig.clk_hz)))
    assert ids[0]["ok"] and ids[0]["chrn"] == (21, 1, 13, 1)
    ident = ids[0]
    assert ident["end"] - 10 * BYTE > 400_000.0              # TASK.md: the first (A1)* is 400 us in, or later
    w = with_edc(b"\xa1\xa1\xa1\xfb" + full((21, 1, 13, 1), b"Keyer\x00\xff\xa1"))[3:]
    raw = encode(bytes(12), 0) + SYNC * 3 + encode(w, 1) + encode(b"\x4e", w[-1] & 1)
    s = ident["end"] + 22 * BYTE
    cy = lambda ns: int(round(ns * rig.clk_hz / 1e9))        # noqa: E731
    e = read_edges(rig)
    s = cy(s) * 1e9 / rig.clk_hz
    pulses = [cy(s + i * HALF) for i, x in enumerate(raw) if x == "1"]
    e[WDATA] = [(0, 0)] + [y for x in pulses for y in ((x, 1), (x + 8, 0))]
    e[WGATE] = [(0, 0), (pulses[0] - 4, 1), (cy(s + len(raw) * HALF), 0)]
    e[RDATA] = [y for y in e[RDATA] if y[0] < pulses[0]]
    assert e[WGATE][-1][0] < c["cycles"] - cy(START_TOL + 224_000)
    c["check"](type("R", (), dict(edges=lambda self, p: e[p], clk_hz=rig.clk_hz))())
