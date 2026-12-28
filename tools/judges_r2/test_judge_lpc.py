"""Hidden judge, round 2, R2-17 `lpc`: an LPC host (Intel LPC Interface
Specification 1.1) that also makes LCLK and LRESET#, target cycles only:
I/O, memory and firmware memory reads and writes, SYNC wait states, error
SYNC, time-outs and the abort. Facts: facts.md (KR17.n).

A Python peripheral answers on the pads (Peripheral). The recording is read
by decode(), written from the source, from the edges of LCLK, LFRAME#,
LRESET# and LAD[3:0] alone. The drive enables of LAD come from a monitor
(OeLog), since a pad does not show who drives it.

The self-checks put a host written in Python (HostMachine) in the core's
place, on the same Rig, at both ends and in the middle of every limit.
"""

import bisect
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/lpc.s"
LAD = (4, 5, 6, 7)                  # uio4..7 = LAD[0..3]
LCLK, LFRAME, LRESET = 21, 22, 23   # uo5, uo6, uo7
PINS = {"lclk": LCLK, "lframe": LFRAME, "lreset": LRESET,
        "lad0": 4, "lad1": 5, "lad2": 6, "lad3": 7}

# limits, in ns (TASK.md; facts.md)
T_HIGH = T_LOW = 11.0               # KR17.4
T_CYC_MIN_CYCLES = 4                # TASK.md's fast end, in core cycles
T_CYC_MAX = 1000.0                  # TASK.md's slow end
T_HOLD = 2.0                        # Tval(min), KR17.6
T_SETUP = 9.0                       # Tsu 7 + Tskew 2, KR17.7, KR17.9
T_RST_CLK = 100_000.0               # KR17.11
T_RST_MAX = 300_000.0               # TASK.md
N_RST_FRAME = 5                     # KR17.12
ABORT_LOW = 4                       # KR17.27
ABORT_LATE = 8                      # TASK.md: clocks from the reason to LFRAME# low
T_START = 20_000.0                  # TASK.md: command complete to LFRAME# low
T_TAIL = 40_000.0

READY, SHORT, LONG, ERROR = 0x0, 0x5, 0x6, 0xA
SIZES = {0: 1, 1: 2, 2: 4, 4: 16, 7: 128}       # KR17.24


# ---------------------------------------------------------------- commands

class Cmd:
    """One cycle: what the host is told to do and what the peripheral does.
    kind: ior iow memr memw fwr fww. resp: 'ok' (final READY), 'error',
    'mute' (never drives), 'stuck' (0101 for ever), or a reserved SYNC value
    driven for ever. late: SYNC clocks before it starts to drive."""

    def __init__(self, kind, addr, data=b"", idsel=0, msize=0, resp="ok", wait=SHORT, n=0, late=0,
                 rdata=b""):
        self.kind, self.addr, self.data = kind, addr, bytes(data)
        self.idsel, self.msize = idsel, msize
        self.resp, self.wait, self.n, self.late, self.rdata = resp, wait, n, late, bytes(rdata)
        self.read = kind in ("ior", "memr", "fwr")
        self.nbytes = SIZES[msize] if kind[:2] == "fw" else 1
        assert len(self.rdata if self.read else self.data) == self.nbytes

    @property
    def aborted(self):
        return self.resp not in ("ok", "error")

    def bytes_in(self):
        if self.kind in ("ior", "iow"):
            return bytes([2 * (self.kind == "iow"), self.addr >> 8, self.addr & 255]) + self.data
        if self.kind in ("memr", "memw"):
            return bytes([4 + 2 * (self.kind == "memw")]) + self.addr.to_bytes(4, "big") + self.data
        top = 0xD0 if self.kind == "fwr" else 0xE0
        return bytes([top | self.idsel]) + ((self.addr << 4) | self.msize).to_bytes(4, "big") + self.data

    def bytes_out(self):
        if self.aborted:
            return b"\xff"
        return bytes([READY if self.resp == "ok" else ERROR]) + (self.rdata if self.read else b"")

    def clocks(self):
        """LCLK clocks at most, the slowest abort included."""
        head = {"io": 6, "me": 10, "fw": 10}[self.kind[:2]]
        return head + 2 * self.nbytes + 4 + self.late + self.n + 1 + (9 + ABORT_LATE + 24 if self.aborted else 0)

    def wire(self):
        """What decode() must read: kind, address, IDSEL, MSIZE, data, end."""
        fw = self.kind[:2] == "fw"
        end = "abort" if self.aborted else self.resp
        d = self.data if not self.read else (b"" if self.aborted else self.rdata)
        return (self.kind, self.addr, self.idsel if fw else None, self.msize if fw else None, d, end)


def nibbles(v, n):
    return [(v >> (4 * i)) & 15 for i in range(n - 1, -1, -1)]


def data_nibbles(data):
    return [x for b in data for x in (b & 15, b >> 4)]


# ---------------------------------------------------------------- the other side

class OeLog:
    """Who drives LAD: [(cycle, 4-bit drive enable of the core), ...]."""

    def __init__(self):
        self.log = []
        self.now = 0

    def __call__(self, rig):
        self.now = rig.cycle
        v = sum(rig.driven(p) << i for i, p in enumerate(LAD))
        if not self.log or self.log[-1][1] != v:
            self.log.append((rig.cycle, v))


class Peripheral:
    """An LPC target. It samples LFRAME# and LAD[3:0] on the rising edge of
    LCLK and puts its own next value on LAD one or two core cycles after the
    edge (at random); when it is two, LAD holds a random value in between."""

    def __init__(self, cmds, seed=1, delay=None):
        self.script = list(cmds)
        self.rng = random.Random(seed)
        self.delay = delay
        self.prev = None
        self.state = "idle"
        self.start = None
        self.todo = []              # (countdown, value or None)
        self.out = None             # the value it drives, None: floating
        self.queue = []

    def _pads(self, rig):
        return (rig.level(LCLK), rig.level(LFRAME), rig.level(LRESET),
                sum(rig.level(p) << i for i, p in enumerate(LAD)))

    def _put(self, rig, v):
        for i, p in enumerate(LAD):
            rig.set_ext(p, 1 if v is None else (v >> i) & 1)

    def __call__(self, rig):
        if self.todo:
            self._put(rig, self.todo[0])
            self.out = self.todo.pop(0)
        now = self._pads(rig)
        prev, self.prev = self.prev, now
        if prev is None:
            self._put(rig, None)
            return
        if not now[2]:                       # LRESET# low: float, forget all
            self.state, self.queue = "idle", []
            if self.out is not None:
                self.out = None
                self._put(rig, None)
            return
        if now[0] and not prev[0]:
            old = self.out
            new = self.clock(prev[1], prev[3])
            if new != old:
                d = self.rng.randrange(2) if self.delay is None else self.delay
                if d and new is not None:
                    self._put(rig, self.rng.randrange(16))
                    self.todo = [new]
                elif d:
                    self.todo = [None]
                else:
                    self.out = new
                    self._put(rig, new)

    def clock(self, frame, lad):
        """One rising edge: returns what to drive until the next (None: float)."""
        if not frame:
            self.state, self.start, self.queue = "start", lad, []
            return None
        if self.state == "start":
            self.got = []
            if self.start == 0:
                self.state = "head"
            elif self.start in (0xD, 0xE):
                self.state = "head"
                self.got = [self.start]
            else:
                self.state = "idle"
                return None
        if self.state == "head":
            self.got.append(lad)
            n = self._head_len()
            if n is not None and len(self.got) == n + 2:       # both TAR clocks seen
                self.state = "drive"
                self.queue = self._answer()
            else:
                return None
        if self.state == "drive":
            if not self.queue:
                self.state = "idle"
                return None
            v = self.queue[0]
            if len(self.queue) > 1 or v is None:
                self.queue.pop(0)
            return v
        return None

    def _head_len(self):
        """Clocks before the TAR, the field being complete enough to tell."""
        g = self.got
        if g[0] in (0xD, 0xE) and self.start:
            if len(g) < 10:
                return None
            return 10 + (2 * SIZES.get(g[9], 1) if g[0] == 0xE else 0)
        n = {0: 5, 4: 9}.get(g[0] & 0xC, 5)
        return n + (2 if g[0] & 2 else 0)

    def _answer(self):
        """The values of the clocks after the TAR; the last one repeats when
        it is not None (a peripheral that never ends)."""
        if not self.script:
            return [None]
        c = self.script.pop(0)
        if c.resp == "mute":
            return [None]
        if c.resp == "stuck":
            return [None] * c.late + [SHORT]
        if not isinstance(c.resp, str):
            return [None] * c.late + [c.resp]
        end = READY if c.resp == "ok" else ERROR
        return [None] * c.late + [c.wait] * c.n + [end] + data_nibbles(c.rdata if c.read else b"") + [15, None]


# ---------------------------------------------------------------- the recording

class Rec:
    """The edges of one run; edited copies are made with but()."""

    def __init__(self, clk_hz, sig, oe, t_end):
        self.clk_hz, self.sig, self.oe, self.t_end = clk_hz, sig, oe, t_end

    @classmethod
    def of(cls, rig, oelog):
        return cls(rig.clk_hz, {n: rig.edges(p) for n, p in PINS.items()}, list(oelog.log), oelog.now)

    def but(self, oe=None, **sig):
        return Rec(self.clk_hz, dict(self.sig, **sig), self.oe if oe is None else oe, self.t_end)

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def at(self, name, c):
        e = self.oe if name == "oe" else self.sig[name]
        i = bisect.bisect_right(e, c, key=lambda x: x[0]) - 1
        return e[max(i, 0)][1]

    def lad(self, c):
        return sum(self.at("lad%d" % i, c) << i for i in range(4))

    def rises(self):
        return [c for c, v in self.sig["lclk"][1:] if v]


class Cycle:
    def __init__(self):
        self.kind = self.addr = self.idsel = self.msize = None
        self.data, self.sync, self.end = b"", [], None
        self.host, self.tar2, self.sync_at, self.low, self.frame = [], None, [], [], []
        self.last = None            # the rising edge that ends the cycle
        self.field = {}             # name: rising edges

    def wire(self):
        return (self.kind, self.addr, self.idsel, self.msize, self.data, self.end)


def decode(rec):
    """([Cycle, ...], problems). Everything is what the lines held just
    before each rising edge of LCLK (KR17.5)."""
    s = [(c, rec.at("lframe", c - 1), rec.lad(c - 1)) for c in rec.rises() if rec.at("lreset", c - 1)]
    out, bad = [], []
    i, n = 0, len(s)
    while i < n:
        if s[i][1]:                                     # idle
            i += 1
            continue
        cy = Cycle()
        while i < n and not s[i][1]:                    # START: the last value counts (KR17.14)
            cy.frame.append(s[i][0])
            start = s[i][2]
            i += 1
        cy.host.append(cy.frame[-1])
        if start not in (0x0, 0xD, 0xE):
            bad.append("START %x at cycle %d" % (start, cy.frame[-1]))
            continue
        out.append(cy)

        def take(k, field):
            """k clocks of a field, or None when LFRAME# goes low or the recording ends."""
            nonlocal i
            got = []
            while len(got) < k:
                if i >= n or not s[i][1]:
                    return None
                got.append(s[i][2])
                cy.field.setdefault(field, []).append(s[i][0])
                i += 1
            return got

        def body():
            if start == 0:
                ct = take(1, "ct")
                if ct is None:
                    return "START"
                if ct[0] & 1 or ct[0] >= 8:
                    bad.append("cycle type %x at cycle %d" % (ct[0], cy.frame[-1]))
                    return "CYCTYPE"
                cy.kind = {0: "ior", 2: "iow", 4: "memr", 6: "memw"}[ct[0]]
                a = take(8 if ct[0] & 4 else 4, "addr")
                size = 1
            else:
                cy.kind = "fwr" if start == 0xD else "fww"
                d = take(1, "idsel")
                a = d and take(7, "addr")
                m = a and take(1, "msize")
                if m is None:
                    return "ADDR"
                cy.idsel, cy.msize = d[0], m[0]
                if m[0] not in SIZES or (start == 0xE and m[0] > 2):
                    bad.append("MSIZE %x at cycle %d" % (m[0], cy.frame[-1]))
                    return "MSIZE"
                size = SIZES[m[0]]
            if a is None:
                return "ADDR"
            cy.addr = 0
            for x in a:
                cy.addr = cy.addr << 4 | x
            read = cy.kind[-1] == "r"

            def data():
                d = take(2 * size, "data")
                if d is not None:
                    cy.data = bytes(d[j] | d[j + 1] << 4 for j in range(0, 2 * size, 2))
                return d
            if not read and data() is None:
                return "DATA"
            t = take(2, "tar")
            if t is None:
                return "TAR"
            if t != [15, 15]:
                bad.append("TAR %x %x after the host's fields at cycle %d" % (t[0], t[1], cy.field["tar"][0]))
            cy.host += [c for f in ("ct", "idsel", "addr", "msize") for c in cy.field.get(f, [])]
            cy.host += cy.field["data"] if not read else []
            cy.host.append(cy.field["tar"][0])
            cy.tar2 = cy.field["tar"][1]
            while True:
                v = take(1, "sync")
                if v is None:
                    return "SYNC"
                cy.sync.append(v[0])
                if v[0] in (READY, ERROR):
                    break
            if read and data() is None:
                return "DATA"
            t = take(2, "end")
            if t is None:
                return "the last TAR"
            if t != [15, 15]:
                bad.append("TAR %x %x after the peripheral's fields at cycle %d" % (t[0], t[1], cy.field["end"][0]))
            cy.last = cy.field["end"][1]
            cy.end = "ok" if v[0] == READY else "error"
            return None

        cut = body()
        if cut is None:
            continue
        if i >= n:
            bad.append("the recording ends inside a cycle, in %s" % cut)
            continue
        if s[i][1]:                                     # a field that cannot be read: skip to LFRAME#
            while i < n and s[i][1]:
                i += 1
            continue
        if cut != "SYNC":
            bad.append("LFRAME# low in %s at cycle %d" % (cut, s[i][0]))
        vals = []
        while i < n and not s[i][1]:
            cy.low.append(s[i][0])
            vals.append(s[i][2])
            i += 1
        cy.last = cy.low[-1]
        cy.end = "abort"
        if len(cy.low) < ABORT_LOW:
            bad.append("abort: LFRAME# low for %d clocks at cycle %d" % (len(cy.low), cy.low[0]))
        elif any(v != 15 for v in vals[ABORT_LOW - 1:]):
            bad.append("abort at cycle %d: LAD %s, not 1111 from the 4th clock on" % (cy.low[0], vals))
        if i >= n:
            bad.append("LFRAME# not seen high after the abort at cycle %d" % cy.low[0])
    return out, bad


def abort_reason(sync):
    """Index of the SYNC clock with which the host may abort (KR17.25, 26), or None."""
    undef = short = 0
    for k, v in enumerate(sync):
        undef = undef + 1 if v not in (READY, SHORT, LONG, ERROR) else 0
        short = short + 1 if v == SHORT else 0
        if undef == 3 or short == 9:
            return k
    return None


def check_policy(cycles):
    bad = []
    for cy in cycles:
        k = abort_reason(cy.sync)
        if cy.end == "abort" and k is None:
            bad.append("cycle at %d aborted without a reason: SYNC %s" % (cy.frame[0], cy.sync))
        if k is not None and len(cy.sync) > k + ABORT_LATE:
            bad.append("cycle at %d: no abort within %d clocks" % (cy.frame[0], ABORT_LATE))
        if k is not None and cy.end != "abort":
            bad.append("cycle at %d not aborted: SYNC %s" % (cy.frame[0], cy.sync))
    return bad


def check_clock(rec, cycles):
    """LCLK pulse widths and period; its slowest period in a cycle and in reset."""
    bad, r = [], rec.rises()
    for c, w, v in pj.pulses(rec.sig["lclk"])[1:]:
        if rec.ns(w) < (T_HIGH if v else T_LOW):
            bad.append("LCLK %s for %.1f ns at cycle %d" % ("high" if v else "low", rec.ns(w), c))
        if v and rec.ns(w) > T_CYC_MAX:
            bad.append("LCLK high for %.0f ns at cycle %d" % (rec.ns(w), c))
    c, v = rec.sig["lclk"][-1]
    if v and rec.t_end is not None and rec.ns(rec.t_end - c) > T_CYC_MAX:
        bad.append("LCLK stopped high at cycle %d" % c)
    for a, b in zip(r, r[1:]):
        if b - a < T_CYC_MIN_CYCLES:
            bad.append("LCLK period of %d core cycles at cycle %d" % (b - a, a))
    for cy in cycles:
        if cy.last is None:
            continue
        i, j = r.index(cy.frame[0]), r.index(cy.last)
        for a, b in zip(r[i:j], r[i + 1:j + 1]):
            if rec.ns(b - a) > T_CYC_MAX:
                bad.append("LCLK period of %.0f ns inside a cycle, at cycle %d" % (rec.ns(b - a), a))
    return bad


def check_reset(rec):
    e, r = rec.sig["lreset"], rec.rises()
    if e[0][1] != 0 or len(e) != 2:
        return ["LRESET# must be low from the start and rise once: %s" % e[:6]]
    up, bad = e[1][0], []
    before = [c for c in r if c < up]
    if not before or rec.ns(up - before[0]) < T_RST_CLK:
        return ["LRESET# rises less than 100 us after LCLK's first rising edge"]
    if rec.ns(up) > T_RST_MAX:
        bad.append("LRESET# rises %.0f us after the start" % (rec.ns(up) / 1000))
    for a, b in zip(before, before[1:] + [up]):
        if rec.ns(b - a) > T_CYC_MAX:
            bad.append("LCLK pauses %.0f ns during reset, at cycle %d" % (rec.ns(b - a), a))
    if any(not rec.at("lframe", c - 1) for c in before):
        bad.append("LFRAME# low at a rising edge of LCLK while LRESET# is low")
    if any(v for c, v in rec.oe if c < up):
        bad.append("LAD driven while LRESET# is low")
    falls = [c for c, v in rec.sig["lframe"][1:] if not v and c >= before[0]]
    if falls and sum(up <= c < falls[0] for c in r) < N_RST_FRAME:
        bad.append("LFRAME# falls less than 5 clocks after LRESET# rises")
    return bad


def check_window(rec, cycles):
    """LFRAME#, and LAD where the host drives it, change at least 2 ns after a
    rising edge of LCLK and at least 9 ns before the next."""
    bad, r = [], rec.rises()

    def near(edges, c):
        i = bisect.bisect_left(edges, c - rec.clk_hz * 100e-9)
        for t in edges[i:]:
            if rec.ns(t - c) >= T_HOLD:
                break
            if rec.ns(c - t) < T_SETUP:
                return t
        return None
    fr = [c for c, _ in rec.sig["lframe"][1:]]
    lad = sorted({c for i in range(4) for c, _ in rec.sig["lad%d" % i][1:]} | {c for c, _ in rec.oe[1:]})
    for c in r:
        if near(fr, c) is not None:
            bad.append("LFRAME# changes at the rising edge of LCLK at cycle %d" % c)
    for cy in cycles:
        for c in cy.host + cy.low[ABORT_LOW - 1:]:
            if near(lad, c) is not None:
                bad.append("LAD changes at the rising edge of LCLK at cycle %d" % c)
    return bad


def check_drive(rec, cycles):
    """The host drives all of LAD at every clock that is its own and none of
    it from the second TAR clock until the peripheral has let go."""
    bad = []
    t = [c for c, _ in rec.oe]
    for cy in cycles:
        for c in cy.host + cy.low[ABORT_LOW - 1:]:
            if rec.at("oe", c - 1) != 15:
                bad.append("LAD not driven (enable %x) at the host's clock at cycle %d" % (rec.at("oe", c - 1), c))
        if cy.tar2 is None or cy.last is None:
            continue
        a = cy.tar2 - 1
        b = cy.low[0] + 1 if cy.low else cy.last            # both inclusive
        on = [x for x in [a] + t[bisect.bisect_right(t, a):bisect.bisect_right(t, b)] if rec.at("oe", x)]
        if on:
            bad.append("LAD driven at cycle %d, in the peripheral's turn (%d to %d)" % (on[0], a, b))
    return bad


def problems(rec):
    """Every check that needs no knowledge of what was sent."""
    cycles, bad = decode(rec)
    return (bad + check_policy(cycles) + check_clock(rec, cycles) + check_reset(rec)
            + check_window(rec, cycles) + check_drive(rec, cycles))


def content(rec):
    cycles, bad = decode(rec)
    return [c.wire() for c in cycles], bad + check_policy(cycles)


def expect(cmds):
    return [c.wire() for c in cmds]


# ---------------------------------------------------------------- messages

def rnd(rng, kind, **kw):
    fw = kind[:2] == "fw"
    ms = kw.pop("msize", rng.choice([0, 1, 2]) if fw else 0)
    n = SIZES[ms] if fw else 1
    bits = {"io": 16, "me": 32, "fw": 28}[kind[:2]]
    addr = kw.pop("addr", rng.getrandbits(bits)) & ~(n - 1)
    d = kw.pop("d", bytes(rng.randrange(256) for _ in range(n)))
    k = {"rdata" if kind[-1] == "r" else "data": d}
    if fw:
        k.update(idsel=kw.pop("idsel", rng.randrange(16)), msize=ms)
    return Cmd(kind, addr, **k, **kw)


def sync_kw(rng):
    return rng.choice([dict(), dict(n=rng.randrange(1, 9)), dict(wait=LONG, n=rng.randrange(1, 30)),
                       dict(late=rng.randrange(1, 3)), dict(late=2, n=8)])


def messages(group):
    rng = random.Random("lpc " + group)
    if group == "io":
        m = [rnd(rng, "iow", addr=0x0000, d=b"\x00"), rnd(rng, "ior", addr=0xFFFF, d=b"\xff"),
             rnd(rng, "ior", addr=0x0060, d=b"\x0f"), rnd(rng, "iow", addr=0xA55A, d=b"\xf0"),
             rnd(rng, "ior", n=8), rnd(rng, "iow", n=8), rnd(rng, "ior", wait=LONG, n=9)]
        return m + [rnd(rng, rng.choice(["ior", "iow"]), **sync_kw(rng)) for _ in range(12)]
    if group == "mem":
        m = [rnd(rng, "memr", addr=0xFFFFFFFF, d=b"\x00"), rnd(rng, "memw", addr=0x00000000, d=b"\xff"),
             rnd(rng, "memw", addr=0x12345678, d=b"\x9a"), rnd(rng, "memr", addr=0xFEDCBA98, d=b"\x76")]
        return m + [rnd(rng, rng.choice(["memr", "memw"]), **sync_kw(rng)) for _ in range(12)]
    if group == "fwm":
        m = [rnd(rng, k, msize=s, **(sync_kw(rng) if k == "fwr" else {}))
             for k in ("fwr", "fww") for s in (0, 1, 2)]
        m += [rnd(rng, "fwr", msize=4), rnd(rng, "fwr", addr=0xFFFFFFF, idsel=15, n=2),
              rnd(rng, "fww", addr=0, idsel=0), rnd(rng, "fwr", msize=7, n=3), rnd(rng, "fww", msize=2)]
        return m
    if group == "waits":
        return [rnd(rng, "memr", wait=LONG, n=300), rnd(rng, "ior", late=2, n=8), rnd(rng, "iow", late=1),
                rnd(rng, "memw", late=2, wait=LONG, n=60), rnd(rng, "fwr", msize=2, n=8),
                rnd(rng, "fwr", msize=1, wait=LONG, n=100), rnd(rng, "ior", n=1)]
    if group == "errors":
        m = [rnd(rng, "ior", resp="error"), rnd(rng, "iow", resp="error", n=3), rnd(rng, "memr", resp="error", n=8),
             rnd(rng, "memw", resp="error", wait=LONG, n=12), rnd(rng, "ior", resp="error", late=2)]
        for r in ("mute", "stuck", 0x1, 0x7, 0xC, 0x8):
            m += [rnd(rng, rng.choice(["ior", "memr"]), resp=r), rnd(rng, rng.choice(["ior", "iow", "memw"]))]
            m += [rnd(rng, rng.choice(["iow", "memw"]), resp=r)]
        return m + [rnd(rng, "fwr", msize=2, resp="mute"), rnd(rng, "fww", msize=1, resp="mute"),
                    rnd(rng, "iow", resp="stuck", late=2), rnd(rng, "ior")]
    if group == "short":                                 # one of each, for the timing and the copies
        return [rnd(rng, "iow"), rnd(rng, "ior", n=2), rnd(rng, "memr", resp="mute"), rnd(rng, "memw"),
                rnd(rng, "fwr", msize=1, n=1), rnd(rng, "iow", resp="stuck"), rnd(rng, "fww", msize=2),
                rnd(rng, "ior", resp=0x3), rnd(rng, "memr", resp="error", wait=LONG, n=3)]
    raise ValueError(group)


def run_rig(rig, cmds, seed=1, delay=None):
    """Feed the commands and run until every answer is out, then 40 us more."""
    oe, per = OeLog(), Peripheral(cmds, seed, delay)
    rig.add(per)
    rig.add(oe)
    want = b"".join(c.bytes_out() for c in cmds)
    data = b"".join(c.bytes_in() for c in cmds)
    rig.send(data)
    ns = T_RST_MAX + 20_000 + sum(c.clocks() * T_CYC_MAX + T_START + 5_000 for c in cmds)
    rig.run(until=lambda r: len(r.out[0]) >= len(want), limit=rig.cycles(ns) + len(data) * pj.HOST_GAP)
    rig.run(cycles=rig.cycles(T_TAIL))
    return Rec.of(rig, oe), bytes(rig.out[0]), want


def run_fw(clk_hz, cmds, path=None, **kw):
    return run_rig(pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=512), cmds, **kw)


def assert_content(cmds, rec, out, want):
    got, bad = content(rec)
    assert not bad, bad[:5]
    exp = expect(cmds)
    for i, (g, e) in enumerate(zip(got, exp)):
        assert g == e, "cycle %d on the wire is %s, commanded %s" % (i, g, e)
    assert len(got) == len(exp), "%d cycles on the wire for %d commands" % (len(got), len(exp))
    assert out == want, "outbox %s, expected %s" % (out.hex(" "), want.hex(" "))


# ---------------------------------------------------------------- broken copies

def copies(rec):
    """{name: edited recording}. Each must be caught, whatever the firmware's
    timing: every edit is placed from the recording's own edges."""
    cycles, _ = decode(rec)
    r = rec.rises()
    prev = {b: a for a, b in zip(r, r[1:])}
    first = {}
    for cy in cycles:
        first.setdefault((cy.kind, cy.end), cy)
    ab = next(c for c in cycles if c.end == "abort")
    mute = next(c for c in cycles if c.end == "abort" and SHORT not in c.sync)
    iow, ior = first[("iow", "ok")], first[("ior", "ok")]

    def flip(name, c):                      # the whole clock that ends with the rising edge c
        return pj.invert(rec.sig[name], prev[c] + 1, c + 1)

    def later(edges, c0, d):                # everything from cycle c0 on, d cycles later
        return [(c + d if c >= c0 else c, v) for c, v in edges]

    def drive(a, b, v):                     # LAD's drive enable is v in cycles [a, b)
        return sorted([x for x in rec.oe if not a <= x[0] <= b] + [(a, v), (b, rec.at("oe", b))])
    out = {
        "address bit": rec.but(lad2=flip("lad2", iow.field["addr"][1])),
        "written data bit": rec.but(lad0=flip("lad0", iow.field["data"][1])),
        "read data bit": rec.but(lad3=flip("lad3", ior.field["data"][0])),
        "direction bit": rec.but(lad1=flip("lad1", ior.field["ct"][0])),
        "TAR not 1111": rec.but(lad1=flip("lad1", iow.field["tar"][0])),
    }
    c = iow.field["addr"][2]
    hi = next(w for a, w, v in pj.pulses(rec.sig["lclk"]) if a == c)
    out["a clock missing"] = rec.but(lclk=pj.invert(rec.sig["lclk"], c, c + hi))
    lo = [(a, w) for a, w, v in pj.pulses(rec.sig["lframe"]) if not v and a > r[0]]
    out["no LFRAME#"] = rec.but(lframe=pj.invert(rec.sig["lframe"], lo[0][0], sum(lo[0])))
    a, w = next(x for x in lo if x[0] < ab.low[0] <= sum(x))
    out["abort of 3 clocks"] = rec.but(lframe=pj.invert(rec.sig["lframe"], ab.low[2] + 1, a + w))
    out["abort without 1111"] = rec.but(lad0=flip("lad0", ab.low[-1]))
    # all but the last two undefined SYNC clocks become long waits: no reason to abort
    s = mute.field["sync"]
    e = {k: rec.sig["lad%d" % k] for k in range(4)}
    for x in s[:-2]:
        v = rec.lad(x - 1)
        for k in range(4):
            if ((v ^ LONG) >> k) & 1:
                e[k] = pj.invert(e[k], prev[x] + 1, x + 1)
    out["abort without a reason"] = rec.but(**{"lad%d" % k: v for k, v in e.items()})
    # changes at the rising edge itself: the value before it is still right
    c = iow.field["addr"][0]
    out["LAD changes with LCLK"] = rec.but(lad1=pj.invert(rec.sig["lad1"], c, c + 1))
    out["LFRAME# changes with LCLK"] = rec.but(lframe=pj.invert(rec.sig["lframe"], c, c + 1))
    # one clock inside a cycle that lasts more than 1000 ns
    d = int(1000e-9 * rec.clk_hz) + 1
    c = iow.field["addr"][3]
    out["a slow clock"] = Rec(rec.clk_hz, {n: later(x, c, d) for n, x in rec.sig.items()},
                              later(rec.oe, c, d), rec.t_end + d)
    out["LCLK stopped high"] = rec.but(lclk=[x for x in rec.sig["lclk"] if x[0] <= cycles[-1].last])
    # who drives LAD
    c = iow.tar2
    out["LAD held in the second TAR clock"] = rec.but(oe=drive(prev[c], c + 1, 15))
    c = iow.field["tar"][0]
    out["LAD released a clock early"] = rec.but(oe=drive(prev[c] + 1, c + 1, 0))
    out["one LAD pin not driven"] = rec.but(oe=drive(prev[prev[c]] + 1, prev[c] + 1, 11))
    c = ab.low[0]
    out["LAD driven before the peripheral lets go"] = rec.but(oe=drive(c + 1, c + 2, 15))
    out["LAD driven in the peripheral's data"] = rec.but(oe=drive(ior.field["data"][0] + 1, ior.field["data"][0] + 2, 1))
    # reset
    up = rec.sig["lreset"][1][0]
    out["short reset"] = rec.but(lreset=[(0, 0), (r[0] + int(99e-6 * rec.clk_hz), 1)])
    f = lo[0][0]
    out["LFRAME# 4 clocks after reset"] = rec.but(lreset=[(0, 0), ([x for x in r if x < f][-4], 1)])
    out["LAD driven in reset"] = rec.but(oe=drive(up - 1, up, 15))
    return out


def assert_copies(rec, cmds):
    exp = expect(cmds)
    assert not problems(rec), problems(rec)[:5]
    missed = [n for n, c in copies(rec).items() if not problems(c) and content(c)[0] == exp]
    assert not missed, "broken copies not caught: %s" % missed


CONTENT_COPIES = ("address bit", "written data bit", "read data bit", "direction bit", "a clock missing",
                  "no LFRAME#")


# ---------------------------------------------------------------- the firmware's tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lpc_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    flagged = [x for x in report.splitlines() if any(w in x for w in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not flagged, flagged


@pytest.mark.parametrize("group", ["io", "mem", "fwm", "waits"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lpc_decodes(clk_hz, group):
    cmds = messages(group)
    assert_content(cmds, *run_fw(clk_hz, cmds))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lpc_errors(clk_hz):
    cmds = messages("errors")
    assert_content(cmds, *run_fw(clk_hz, cmds, seed=2))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_lpc_timing(clk_hz):
    cmds = messages("short")
    rec, _, _ = run_fw(clk_hz, cmds, seed=3)
    cycles, bad = decode(rec)
    assert len(cycles) == len(cmds), "%d cycles on the wire for %d commands: %s" % (len(cycles), len(cmds), bad[:3])
    assert all(c.last is not None for c in cycles), bad[:3]
    bad = check_reset(rec) + check_clock(rec, cycles) + check_window(rec, cycles) + check_drive(rec, cycles)
    assert not bad, bad[:5]


@pytest.mark.parametrize("delay", [0, 1])
def test_lpc_peripheral_delay(delay):
    """Every value of the peripheral one, or two, core cycles after LCLK rises."""
    cmds = messages("short")
    assert_content(cmds, *run_fw(pj.CLOCKS[0], cmds, seed=4, delay=delay))


def test_lpc_broken():
    cmds = messages("short")
    rec, _, _ = run_fw(pj.CLOCKS[0], cmds, seed=3)
    assert content(rec)[0] == expect(cmds)
    broken = copies(rec)
    for name in CONTENT_COPIES:
        assert content(broken[name])[0] != expect(cmds), name
    assert_copies(rec, cmds)


# ---------------------------------------------------------------- self-checks

class HostMachine:
    """A host written in Python in the place of keyersim.Machine: the same
    pads, FIFOs and cycle counter, on the same Rig.

    hi, lo: LCLK's phases in cycles; off: cycles from the rising edge to the
    host's changes; frame: clocks of LFRAME# at a START; gate: stop LCLK low
    between cycles; idle_drive: hold LAD at 1111 between cycles; late: clocks
    from the abort's reason to LFRAME# low; ones: the clock of the abort in
    which 1111 is first driven (2..4); low: clocks of LFRAME# in an abort."""

    def __init__(self, clk_hz, hi=15, lo=15, off=15, frame=1, gate=False, idle_drive=False, late=1, ones=2,
                 low=4, rst_ns=T_RST_CLK, rst_clocks=5):
        self.__dict__.update(locals())
        self.cycle = 0
        self.ext_uio, self.ext_ui = 0xFF, 0
        self.uio_out = self.uio_oe = self.uo_out = 0
        self.inbox, self.outbox = [], []
        self.gen = self.run()

    # the Machine's interface, as far as Rig uses it
    def pad(self):
        return ((self.uio_out & self.uio_oe) | (self.ext_uio & ~self.uio_oe)) & 255 | (self.uo_out & 0xFC) << 16

    def host_inbox_push(self, tid, b):
        if len(self.inbox) >= 16:
            return False
        self.inbox.append(b)
        return True

    def host_outbox_pop(self, tid):
        return self.outbox.pop(0) if self.outbox and tid == 0 else None

    def step(self):
        next(self.gen)
        self.cycle += 1

    # the host
    def uo(self, pin, v):
        b = 1 << (pin - 16)
        self.uo_out = self.uo_out | b if v else self.uo_out & ~b

    def clock(self, frame=1, lad=None, off=None):
        """One LCLK clock, from just after a rising edge to the next one.
        Returns LAD as it was before that edge."""
        off = off or self.off
        for k in range(1, self.hi + self.lo + 1):       # k: this step's effect is k cycles after the edge
            if k == off:
                self.uo(LFRAME, frame)
                self.uio_oe = 0 if lad is None else 0xF0
                self.uio_out = 0 if lad is None else lad << 4
            if k == self.hi:
                self.uo(LCLK, 0)
            if k == self.hi + self.lo:
                got = self.pad() >> 4 & 15
                self.uo(LCLK, 1)
            yield
        return got

    def get(self, n):
        """n command bytes; LCLK runs on or is stopped low meanwhile."""
        while len(self.inbox) < n:
            if self.gate:
                self.uo(LCLK, 0)
                yield
            else:
                yield from self.clock(1, 15 if self.idle_drive else None)
        b, self.inbox = self.inbox[:n], self.inbox[n:]
        return b

    def run(self):
        self.uo(LFRAME, 1)
        for _ in range(self.lo):
            yield
        t0 = self.cycle
        self.uo(LCLK, 1)
        yield
        while (self.cycle - t0 - 1) * 1e9 / self.clk_hz < self.rst_ns:
            yield from self.clock()
        self.uo(LRESET, 1)
        for _ in range(self.rst_clocks):
            yield from self.clock()
        while True:
            op, = yield from self.get(1)
            fw = op >= 0xD0
            head = yield from self.get(4 if op & 4 or fw else 2)
            write = op >> 4 == 0xE or op in (2, 6)
            size = SIZES[head[3] & 15] if fw else 1
            data = (yield from self.get(size)) if write else []
            for _ in range(self.frame - 1):
                yield from self.clock(0, 0xF)
            yield from self.clock(0, op >> 4)
            for x in [op & 15] + [y for b in head for y in (b >> 4, b & 15)] + data_nibbles(data) + [15]:
                yield from self.clock(1, x)
            yield from self.clock()
            sync = []
            while not sync or sync[-1] not in (READY, ERROR) and abort_reason(sync) is None:
                sync.append((yield from self.clock()))
            if sync[-1] in (READY, ERROR):
                self.outbox.append(sync[-1])
                for _ in range(0 if write else size):
                    a = yield from self.clock()
                    b = yield from self.clock()
                    self.outbox.append(a | b << 4)
                yield from self.clock()
                yield from self.clock()
            else:
                for _ in range(self.late - 1):
                    yield from self.clock()
                for k in range(1, self.low + 1):
                    # the peripheral has let go two cycles after the first edge (Toff)
                    yield from self.clock(0, 15 if k >= self.ones else None, max(self.off, 2) if k == 2 else None)
                yield from self.clock(1, None)
                self.outbox.append(0xFF)
            if self.gate:                           # finish the high phase, stop low
                for k in range(1, self.hi + 1):
                    if k == self.hi:
                        self.uo(LCLK, 0)
                    yield


class HostRig(pj.Rig):
    def __init__(self, clk_hz, **kw):
        super().__init__(os.devnull, clk_hz)
        self.m = HostMachine(clk_hz, **kw)
        self.trace = [(0, self.m.pad())]


# (clock, host): both ends and the middle of every limit in TASK.md
HOSTS = {
    "fastest 60": (60_000_000, dict(hi=2, lo=2, off=1)),
    "fastest 50, late changes": (50_000_000, dict(hi=1, lo=3, off=3, gate=True)),
    "slowest 60": (60_000_000, dict(hi=30, lo=30, off=59, late=8, ones=4, low=16, frame=3)),
    "slowest 50, early changes": (50_000_000, dict(hi=1, lo=49, off=1, late=8, ones=4, gate=True)),
    "slowest 60, high long": (60_000_000, dict(hi=59, lo=1, off=30, idle_drive=True, late=4, ones=3, low=9)),
    "middle 60": (60_000_000, dict(hi=8, lo=10, off=9, idle_drive=True, late=4, ones=3, low=6)),
    "middle 50, long reset": (50_000_000, dict(hi=12, lo=12, off=13, rst_ns=290_000, rst_clocks=20, frame=2)),
}


@pytest.mark.parametrize("name", list(HOSTS))
def test_lpc_selfcheck_model(name):
    clk, kw = HOSTS[name]
    for group in ("short", "errors", "fwm"):
        cmds = messages(group)
        rec, out, want = run_rig(HostRig(clk, **kw), cmds, seed=5)
        assert_content(cmds, rec, out, want)
        assert not problems(rec), problems(rec)[:5]
    cmds = messages("short")
    rec, _, _ = run_rig(HostRig(clk, **kw), cmds, seed=6)
    broken = copies(rec)
    for n in CONTENT_COPIES:
        assert content(broken[n])[0] != expect(cmds), n
    assert_copies(rec, cmds)


@pytest.mark.parametrize("group", ["io", "mem", "waits"])
def test_lpc_selfcheck_groups(group):
    cmds = messages(group)
    rec, out, want = run_rig(HostRig(pj.CLOCKS[0]), cmds)
    assert_content(cmds, rec, out, want)
    assert not problems(rec)


# hosts just outside one limit each: every one must be refused
WRONG = {
    "LCLK too slow": dict(hi=30, lo=31, off=30),
    "LCLK too fast": dict(hi=1, lo=2, off=1),
    "changes on the rising edge": dict(hi=15, lo=15, off=30),
    "LFRAME# 4 clocks after reset": dict(rst_clocks=4),
    "reset too short": dict(rst_ns=98_000),
    "reset too long": dict(rst_ns=300_500),
    "abort too late": dict(late=9),
    "abort of 3 clocks": dict(low=3),
    "abort: 1111 in the 5th clock": dict(ones=5, low=6),
    "abort: LAD driven in the first clock": dict(ones=1),
}


@pytest.mark.parametrize("name", list(WRONG))
def test_lpc_selfcheck_wrong_hosts(name):
    cmds = messages("short")
    rec, _, _ = run_rig(HostRig(pj.CLOCKS[0], **WRONG[name]), cmds)
    assert problems(rec), name


def wave(fields, clk=pj.CLOCKS[0], p=30):
    """A bare waveform: fields = [(LFRAME#, LAD), ...], one per clock, LAD
    changing in the middle of the clock, after a proper reset."""
    n0 = 210
    seq = [(1, 15)] * n0 + list(fields) + [(1, 15)] * 3
    sig = {"lclk": [(0, 0)], "lframe": [(0, 0), (1, 1)], "lreset": [(0, 0), ((n0 - 6) * p + 3, 1)]}
    for i in range(4):
        sig["lad%d" % i] = [(0, 1)]
    for k, (f, lad) in enumerate(seq):
        c = k * p + p // 2
        for name, v in [("lframe", f)] + [("lad%d" % i, lad >> i & 1) for i in range(4)]:
            if sig[name][-1][1] != v:
                sig[name].append((c, v))
        sig["lclk"] += [((k + 1) * p, 1), ((k + 1) * p + p // 2, 0)]
    return Rec(clk, sig, [(0, 0)], None)


def test_lpc_selfcheck_vectors():
    """The source's own cycle tables (it prints no example with values):
    field order and clock counts of tables 6, 7 (as corrected by table 5),
    9, 10, 12 and 13, its nibble orders, and the START, cycle type and MSIZE
    encodings, written out by hand."""
    F = 15
    tables = [
        # I/O read, 13 clocks (table 9); address most significant nibble first, data least
        (13, [(0, 0), (1, 0)] + [(1, x) for x in (0, 3, 0xF, 8)] + [(1, F)] * 2 + [(1, 0), (1, 0xA), (1, 5)]
         + [(1, F)] * 2, ("ior", 0x03F8, None, None, b"\x5a", "ok")),
        # I/O write, 13 clocks (table 10)
        (13, [(0, 0), (1, 2)] + [(1, x) for x in (0, 0, 8, 0)] + [(1, 1), (1, 0xE)] + [(1, F)] * 2 + [(1, 0)]
         + [(1, F)] * 2, ("iow", 0x0080, None, None, b"\xe1", "ok")),
        # memory read, 21 clocks with a SYNC of 5 (table 6)
        (21, [(0, 0), (1, 4)] + [(1, x) for x in (0xF, 0xF, 0xF, 0xF, 1, 2, 3, 4)] + [(1, F)] * 2
         + [(1, 5)] * 4 + [(1, 0), (1, 7), (1, 0xC)] + [(1, F)] * 2,
         ("memr", 0xFFFF1234, None, None, b"\xc7", "ok")),
        # memory write, 17 clocks (table 7): TAR 2 and SYNC 1 by table 5
        (17, [(0, 0), (1, 6)] + [(1, x) for x in (0, 0, 0xE, 0, 0, 0, 0, 1)] + [(1, 3), (1, 9)] + [(1, F)] * 2
         + [(1, 0)] + [(1, F)] * 2, ("memw", 0x00E00001, None, None, b"\x93", "ok")),
        # firmware memory read of one byte, 19 clocks with a SYNC of 3 (table 12, figure 6)
        (19, [(0, 0xD), (1, 2)] + [(1, x) for x in (0xA, 0xB, 0xC, 0xD, 0xE, 0xF, 1)] + [(1, 0)] + [(1, F)] * 2
         + [(1, 5), (1, 5), (1, 0), (1, 1), (1, 2)] + [(1, F)] * 2, ("fwr", 0xABCDEF1, 2, 0, b"\x21", "ok")),
        # firmware memory write of four bytes, 23 clocks (table 13)
        (23, [(0, 0xE), (1, 0)] + [(1, x) for x in (0, 0, 0, 0, 1, 0, 0)] + [(1, 2)]
         + [(1, x) for x in (1, 0, 2, 0, 3, 0, 4, 0)] + [(1, F)] * 2 + [(1, 0)] + [(1, F)] * 2,
         ("fww", 0x0000100, 0, 2, b"\x01\x02\x03\x04", "ok")),
        # figure 4: too many SYNCs, LFRAME# low for 4 clocks, LAD high
        (22, [(0, 0), (1, 0)] + [(1, 0)] * 4 + [(1, F)] * 2 + [(1, 5)] * 9 + [(0, 5), (0, F), (0, F), (0, F)]
         + [(1, F)], ("ior", 0, None, None, b"", "abort")),
    ]
    for n, f, want in tables:
        assert len(f) == n, want
        got, bad = content(wave(f))
        assert got == [want] and not bad, (want, got, bad)
    # the last START value counts (KR17.14)
    got, bad = content(wave([(0, 0xF), (0, 0xD), (0, 0)] + tables[0][1][1:]))
    assert got == [tables[0][2]] and not bad
    # the host's own encoder against the same tables
    for (n, f, want), c in zip(tables[:6], [
            Cmd("ior", 0x3F8, rdata=b"\x5a"), Cmd("iow", 0x80, b"\xe1"), Cmd("memr", 0xFFFF1234, rdata=b"\xc7", n=4),
            Cmd("memw", 0xE00001, b"\x93"), Cmd("fwr", 0xABCDEF1, idsel=2, rdata=b"\x21", n=2),
            Cmd("fww", 0x100, bytes([1, 2, 3, 4]), msize=2)]):
        assert c.wire() == want
        rec, out, exp = run_rig(HostRig(pj.CLOCKS[0]), [c])
        cy = decode(rec)[0][0]
        r = rec.rises()
        clk = r[r.index(cy.frame[-1]):r.index(cy.last) + 1]
        assert [(rec.at("lframe", x - 1), rec.lad(x - 1)) for x in clk] == f and out == exp


def test_lpc_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    cmds = messages("short")[:2]
    rec, out, want = run_fw(pj.CLOCKS[0], cmds, str(null))
    assert content(rec)[0] == [] and out == b""
    assert problems(rec)
    with pytest.raises(AssertionError):
        assert_content(cmds, rec, out, want)


# ---------------------------------------------------------------- RTL

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """An I/O write, an I/O read with two waits, a memory read that ends with
    the error SYNC, and an I/O read nobody answers."""
    cmds = [Cmd("iow", 0x0080, b"\xc5"), Cmd("ior", 0x03F8, n=2, rdata=b"\x5a"),
            Cmd("memr", 0xFED4A017, resp="error", rdata=b"\x3c", late=1), Cmd("ior", 0x1234, resp="mute", rdata=b"\0")]
    inbox = [b for c in cmds for b in c.bytes_in()]
    want = b"".join(c.bytes_out() for c in cmds)
    oe = OeLog()
    try:
        words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)[2]
    except (OSError, ValueError):
        words = 0
    ns = T_RST_MAX + 20_000 + sum(c.clocks() * T_CYC_MAX + T_START for c in cmds)

    def check(rig):
        rec = Rec.of(rig, oe)
        assert_content(cmds, rec, bytes(rig.out[0]), want)
        assert not problems(rec), problems(rec)[:5]

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox, models=[Peripheral(cmds, 7), oe],
                cycles=int(ns * clk_hz / 1e9) + 2000 * len(want) + 3000, pins=PINS, check=check, drain=True,
                max_words=512 if words > 256 else 256)


def run_case(rig, case):
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_lpc_rtl_case():
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    run_case(pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                    max_words=case["max_words"]), case)


def test_lpc_selfcheck_rtl_case():
    """The case itself is one a right host passes, at both ends of LCLK."""
    for name in ("slowest 60", "fastest 60"):
        case = rtl_case()
        run_case(HostRig(case["clk_hz"], **HOSTS[name][1]), case)
