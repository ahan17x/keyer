"""Judge of the I2C controller firmware i2c_master.s: a true 400 kHz
Fast-mode controller and a correct 100 kHz Standard-mode one (TASK.md of
this judge states the rules R1 to R11; the facts are KI.1 to KI.18 of
docs/FACTS_PROTOCOLS.md).

The firmware runs on the golden model through proto_judge. The judge's
target (`Bus`) sits on SCL and SDA: it acknowledges, supplies read data,
holds SCL low (clock stretching) and records, cycle by cycle, the pads and
what the core drives. The recording goes to sigrok's `i2c` decoder at the
pinned commit and to the judge's own reader of the bus; the timing rules
are measured on it in core cycles.

- fits: 60 and 50 MHz, both modes, at most 144 words, --check-timing clean;
- decodes, long: R7, the content on the bus and in the outbox;
- timing: R1 to R6, with the measured numbers printed;
- stretch: R8; timeout: R9; nack: R10; other_bytes: R11;
- broken: an edited recording reads differently, and a recording edited to
  break one timing rule fails that rule;
- self-checks that need no firmware: the judge's own controller model (a
  Python model of the host interface at the mode's minimums) passes every
  check, copies of it that break one rule fail the matching check, and a
  firmware that only halts fails;
- rtl_case: one short Fast-mode transfer for the RTL run.
"""

import bisect
import collections
import functools
import os
import random
import re
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402
import keyerasm  # noqa: E402  (proto_judge has put tools/ on the path)

FW = "i2c_master.s"
SCL, SDA = 2, 3                       # uio2, uio3
PINS = {"scl": SCL, "sda": SDA}
MAX_WORDS = 144                       # another program is loaded at word 0x90
HOST_GAP = pj.HOST_GAP                # one host byte every 64 cycles

# Minimums in ns: KI.5 Fast-mode, KI.6 Standard-mode, KI.7 tSU;DAT, KI.8 the
# Standard-mode tSU;STA, KI.9 the Fast-mode tSU;STA (from INF-8077i's table,
# not from a quoted row of UM10204: unverified as a UM10204 figure), KI.11
# the target's data valid time (the target's limit, no rule on the firmware).
MODES = {
    "fast": dict(hz=400_000, symbols={"I2C_HZ": 400_000}, t_low=1300, t_high=600, su_dat=100,
                 su_sta=600, hd_sta=600, su_sto=600, buf=1300, vd_dat=900),
    "std": dict(hz=100_000, symbols={}, t_low=4700, t_high=4000, su_dat=250,
                su_sta=4700, hd_sta=4000, su_sto=4000, buf=4700, vd_dat=3450),
}
PARAMS = [(clk, mode) for mode in ("fast", "std") for clk in pj.CLOCKS]
IDS = ["%s-%d" % (mode, clk // 1_000_000) for clk, mode in PARAMS]

TMO_PERIOD, TMO_TICKS = 1000, 4       # the timeout runs: TMO = 4000 cycles
TMO_SLACK = 200                       # cycles (R9)
STRETCH_MAX_US = 500                  # the longest stretch of R8


def need(ns, clk_hz):
    """The smallest whole number of cycles that lasts at least `ns`."""
    return -(-int(ns) * int(clk_hz) // 10**9)


def even_period(clk_hz, hz):
    """Pe: the smallest even number of cycles that is at least clk_hz / hz
    (a thread's pin writes are an even number of cycles apart, isa.md 1)."""
    p = -(-int(clk_hz) // int(hz))
    return p + (p & 1)


def level_at(edges, c):
    """The level of an edge list [(cycle, level), ...] during cycle c."""
    i = bisect.bisect_right(edges, (c, 2)) - 1
    return edges[max(i, 0)][1]


def cut(edges, c0, c1):
    """The part of an edge list in [c0, c1), cycles unchanged."""
    return [(c0, level_at(edges, c0))] + [(c, v) for c, v in edges if c0 < c < c1]


def shifted(edges, c0, c1):
    """cut(), with cycle c0 moved to 0 (a recording of its own for sigrok)."""
    return [(c - c0, v) for c, v in cut(edges, c0, c1)]


# ---------------------------------------------------------------- the script

class Script:
    """Host commands, and what they must put on the bus and in the outbox."""

    def __init__(self):
        self.inbox, self.texts, self.out = [], [], []
        self.acks, self.reads = [], []        # the target's plan
        self.held, self.first, self.rd = False, False, False
        self.t, self.nb = -1, 0               # transaction, bytes so far in it
        self.nbytes = self.nconds = self.stops = 0
        self.hang = None                      # the clock a timeout run holds for good
        self.partial = None                   # (bits, value) of the byte cut by it

    def start(self, hang=False):
        """START; returns the key of its SCL release (a repeated START)."""
        self.inbox.append(0x01)
        self.nconds += 1
        key = (self.t, self.nb, 1) if self.held else None
        if hang:
            assert self.held
            self.hang = key
            self.out.append(0xFF)
            return key
        self.texts.append("Start repeat" if self.held else "Start")
        self.held, self.first = True, True
        self.t, self.nb = self.t + 1, 0
        return key

    def stop(self, hang=False):
        self.inbox.append(0x02)
        self.nconds += 1
        key = (self.t, self.nb, 1)
        if hang:
            self.hang = key
            self.out.append(0xFF)
            return key
        self.texts.append("Stop")
        self.held = False
        self.stops += 1
        return key

    def _byte_texts(self, b, write):
        if self.first:
            self.rd = bool(b & 1)
            self.first = False
            return ["Address %s: %02X" % ("read" if self.rd else "write", b >> 1),
                    "Read" if self.rd else "Write"]
        return ["Data %s: %02X" % ("write" if write else "read", b)]

    def write(self, data, nack=None, hang=None):
        """WRITE; `nack` = the byte (from 1) the target does not acknowledge;
        `hang` = (byte from 1, clock 1..9) held low for good."""
        data = list(data)
        self.inbox += [0x03, len(data)] + data
        for i, b in enumerate(data, 1):
            if hang and hang[0] == i:
                self.hang = (self.t, self.nb, hang[1])
                self.partial = (hang[1] - 1, b >> (9 - hang[1]))
                if hang[1] == 9:
                    self.texts += self._byte_texts(b, True)
                    self.acks.append(True)
                self.out.append(0xFF)
                return
            self.texts += self._byte_texts(b, True)
            self.acks.append(i != nack)
            self.texts.append("NACK" if i == nack else "ACK")
            self.nb += 1
            self.nbytes += 1
            if i == nack:
                break
        self.out.append(nack or 0)

    def read(self, data, hang=None):
        """READ of len(data) bytes; the target supplies `data`."""
        data = list(data)
        self.inbox += [0x04, len(data)]
        for i, b in enumerate(data, 1):
            self.reads.append(b)
            if hang and hang[0] == i:
                assert hang[1] <= 8
                self.hang = (self.t, self.nb, hang[1])
                self.partial = (hang[1] - 1, b >> (9 - hang[1]))
                self.out.append(0xFF)
                return
            self.texts += ["Data read: %02X" % b, "ACK" if i < len(data) else "NACK"]
            self.out.append(b)
            self.nb += 1
            self.nbytes += 1

    def junk(self, *bs):
        self.inbox += list(bs)

    def budget(self, clk_hz, mode):
        """The longest a run of this script may last, in cycles (TASK.md
        'Runs'): twice its bus time at the nominal rate, 64 cycles per host
        byte and 20,000 cycles."""
        pe = even_period(clk_hz, MODES[mode]["hz"])
        return 2 * (9 * self.nbytes + 12 * self.nconds) * pe + HOST_GAP * len(self.inbox) + 20_000


# ---------------------------------------------------------------- the target

class Bus:
    """The judge's target on SCL and SDA, written against the Rig interface.

    It follows the pads: START and STOP, bits at SCL's rise, its own SDA
    changes `tvd` cycles after SCL's fall (between 1 cycle and tVD;DAT,
    KI.11; one value per transaction). It acknowledges the controller's bytes
    by the plan `acks` and sends the bytes of `reads`. `stretch` maps the
    clock (transaction, byte, clock 1..9) to the cycles SCL is held low
    after the controller releases it (None: until let_go()); the SCL release
    of a repeated START or STOP after n bytes is (transaction, n, 1).
    With `record` it also logs, per cycle and on change, the pads and what
    the core drives."""

    def __init__(self, clk_hz, mode, acks=(), reads=(), stretch=None, tvd=None, record=True):
        vmax = MODES[mode]["vd_dat"] * int(clk_hz) // 10**9
        self.tvds = list(tvd) if tvd else [1, vmax, 2, vmax // 2]
        self.tvd = self.tvds[0]
        self.acks, self.reads = collections.deque(acks), collections.deque(reads)
        self.stretch = dict(stretch or {})
        self.record = record
        self.t, self.nrise, self.mode = -1, 0, "idle"
        self.shift, self.ack, self.racked, self.rbyte = 0, False, False, 0xFF
        self.p_scl = self.p_sda = 1
        self.sda_at, self.sda_v = None, 1
        self.hold = None                 # [key, cycles, release cycle of the controller, own release]
        self.was_oe = False
        self.free = False
        self.used, self.stretches = set(), []
        self.starts = self.stops = 0
        self.log, self.last = [], None

    def let_go(self):
        """End a hold for good: the target resets and releases both lines."""
        self.free = True

    def __call__(self, rig):
        c = rig.cycle
        if self.free:
            self.free = False
            rig.set_ext(SCL, 1)
            rig.set_ext(SDA, 1)
            self.sda_at, self.mode = None, "idle"
            if self.hold:
                self.stretches.append((self.hold[0], self.hold[2], None, c))
                self.hold = None
        if self.sda_at is not None and c >= self.sda_at:
            rig.set_ext(SDA, self.sda_v)
            self.sda_at = None
        h = self.hold
        if h is not None or self.record:
            oe = rig.driven(SCL)
            if h is not None:
                if h[2] is None and self.was_oe and not oe:
                    h[2] = c
                    if h[1] is not None:
                        h[3] = c + h[1]
                if h[3] is not None and c >= h[3]:
                    rig.set_ext(SCL, 1)
                    self.stretches.append((h[0], h[2], h[1], c))
                    self.hold = None
            self.was_oe = oe
        scl, sda = rig.level(SCL), rig.level(SDA)
        if scl and self.p_scl:
            if sda != self.p_sda:
                if sda:
                    self.stops += 1
                    self.mode, self.sda_at = "idle", None
                else:
                    self.starts += 1
                    self.t += 1
                    self.nrise, self.shift, self.mode, self.sda_at = 0, 0, "addr", None
                    self.tvd = max(1, self.tvds[self.t % len(self.tvds)])
        elif scl:
            self._rise(sda)
        elif self.p_scl:
            self._fall(rig, c)
        self.p_scl, self.p_sda = scl, sda
        if self.record:
            st = (scl, sda, oe, rig.driven(SDA), bool(rig.m.uio_out & rig.m.uio_oe & 0x0C))
            if st != self.last:
                self.log.append((c,) + st)
                self.last = st

    def _rise(self, sda):
        self.nrise += 1
        k = (self.nrise - 1) % 9 + 1
        if self.mode in ("addr", "wdata"):
            if k <= 8:
                self.shift = ((self.shift << 1) | sda) & 0xFF
            if k == 8:
                self.ack = self.acks.popleft() if self.acks else False
        elif self.mode == "rdata" and k == 9:
            self.racked = not sda

    def _drive(self, v, c):
        self.sda_v, self.sda_at = v, c + self.tvd

    def _next_read(self, c):
        self.rbyte = self.reads.popleft() if self.reads else 0xFF
        self._drive(self.rbyte >> 7, c)

    def _fall(self, rig, c):
        b, k = divmod(self.nrise, 9)          # the next clock is clock k + 1 of byte b
        key = (self.t, b, k + 1)
        if key in self.stretch and key not in self.used:
            self.used.add(key)
            rig.set_ext(SCL, 0)
            self.hold = [key, self.stretch[key], None, None]
            self.was_oe = True
        if self.nrise == 0:
            return
        if self.mode in ("addr", "wdata"):
            if k == 8:
                self._drive(0 if self.ack else 1, c)
            elif k == 0:
                if not self.ack:
                    self.mode = "idle"
                    self._drive(1, c)
                elif self.mode == "addr" and self.shift & 1:
                    self.mode = "rdata"
                    self._next_read(c)
                else:
                    self.mode = "wdata"
                    self._drive(1, c)
        elif self.mode == "rdata":
            if k == 0:
                if self.racked:
                    self._next_read(c)
                else:
                    self.mode = "idle"
                    self._drive(1, c)
            elif k == 8:
                self._drive(1, c)
            else:
                self._drive((self.rbyte >> (7 - k)) & 1, c)


# ---------------------------------------------------------------- recordings

class Rec:
    """A recording of the bus: pad edge lists of SCL and SDA, [(cycle,
    level), ...] with the first entry the level at the start. `ctl` is the
    cycles at which the controller changed its drive of SDA (None: every
    change of the pad counts as the controller's), `drv` what the core
    drives [(cycle, scl driven, sda driven), ...], `bad` the cycles from
    which it drove a line high, `stretched` the SCL rises the target
    delayed. `clk_hz` is the time base of the cycles, `core_hz` the core
    clock, `slack` the cycles a measurement may be short by (0 when the
    recording is in core cycles)."""

    def __init__(self, clk_hz, mode, scl, sda, t_end, ctl=None, drv=None, bad=(), stretched=(),
                 core_hz=None):
        self.clk_hz, self.mode = int(clk_hz), mode
        self.core_hz = int(core_hz or clk_hz)
        self.slack = 0 if self.core_hz == self.clk_hz else 1
        self.scl, self.sda, self.t_end = list(scl), list(sda), t_end
        self.ctl = None if ctl is None else list(ctl)
        self.drv = None if drv is None else list(drv)
        self.bad, self.stretched = list(bad), set(stretched)

    @classmethod
    def of_bus(cls, rig, bus, mode, c0=0, c1=None):
        c1 = rig.cycle if c1 is None else c1
        scl, sda, drv, ctl, bad = [], [], [], [], []
        for c, s, d, os_, od, hi in bus.log:
            if not scl or scl[-1][1] != s:
                scl.append((c, s))
            if not sda or sda[-1][1] != d:
                sda.append((c, d))
            if not drv or drv[-1][1:] != (os_, od):
                if drv and drv[-1][2] != od:
                    ctl.append(c)
                elif not drv and od:
                    ctl.append(c)
                drv.append((c, os_, od))
            if hi:
                bad.append(c)
        if not scl:
            scl, sda, drv = [(0, 1)], [(0, 1)], [(0, False, False)]
        d0 = [(c0,) + _state_at(drv, c0)] + [e for e in drv if c0 < e[0] < c1]
        return cls(rig.clk_hz, mode, cut(scl, c0, c1), cut(sda, c0, c1), c1,
                   ctl=[c for c in ctl if c0 < c < c1], drv=d0,
                   bad=[c for c in bad if c0 <= c < c1],
                   stretched=[s[3] for s in bus.stretches])

    def copy(self):
        return Rec(self.clk_hz, self.mode, self.scl, self.sda, self.t_end, self.ctl, self.drv,
                   self.bad, self.stretched, self.core_hz)

    # edits, for the broken copies
    def move(self, line, old, new):
        """Move one edge of 'scl' or 'sda' (and the controller's change with
        it) from cycle `old` to cycle `new`."""
        e = getattr(self, line)
        i = [c for c, _ in e].index(old)
        e[i] = (new, e[i][1])
        e[1:] = sorted(e[1:])
        if line == "sda" and self.ctl is not None and old in self.ctl:
            self.ctl[self.ctl.index(old)] = new
            self.ctl.sort()

    def squeeze(self, at, n):
        """Take n cycles out of the recording after cycle `at`."""
        def mv(c):
            return c - n if c > at else c
        self.scl = [(mv(c), v) for c, v in self.scl]
        self.sda = [(mv(c), v) for c, v in self.sda]
        if self.ctl is not None:
            self.ctl = [mv(c) for c in self.ctl]
        if self.drv is not None:
            self.drv = [(mv(e[0]),) + tuple(e[1:]) for e in self.drv]
        self.stretched = {mv(c) for c in self.stretched}
        self.t_end -= n


def _state_at(drv, c):
    i = bisect.bisect_right(drv, (c, 2, 2)) - 1
    return tuple(drv[max(i, 0)][1:])


def bus_events(scl, sda, t_end):
    """The judge's own reading of the bus (KI.1): ("S", cycle), ("Sr",
    cycle), ("P", cycle), ("B", [the nine SCL rises], value, nack),
    ("X", cycle, bits, value, cause, [its SCL rises]) for a byte cut short by
    a START ("S"), a STOP ("P") or the end of the recording ("end"), ("C", cycle) for a
    clock while the bus is free and ("!", cycle) where both lines change in
    one cycle. One SCL rise before a repeated START or a STOP is that
    condition's own and no bit."""
    ch = {}
    for c, v in scl[1:]:
        ch.setdefault(c, [None, None])[0] = v
    for c, v in sda[1:]:
        ch.setdefault(c, [None, None])[1] = v
    s, d = scl[0][1], sda[0][1]
    ev, bits = [], None

    def val():
        v = 0
        for _, b in bits[:8]:
            v = (v << 1) | b
        return v

    for c in sorted(ch):
        ns_, nd = ch[c]
        if ns_ is not None and nd is not None:
            ev.append(("!", c))
        rose = ns_ == 1
        if nd is not None and ns_ is None and s == 1:
            d = nd
            if bits and len(bits) > 1:        # one rise is the condition's own SCL rise
                ev.append(("X", c, len(bits), val(), "P" if d else "S", [r for r, _ in bits]))
            if d:
                ev.append(("P", c))
                bits = None
            else:
                ev.append(("Sr" if bits is not None else "S", c))
                bits = []
            continue
        if ns_ is not None:
            s = ns_
        if nd is not None:
            d = nd
        if rose:
            if bits is None:
                ev.append(("C", c))
            else:
                bits.append((c, d))
                if len(bits) == 9:
                    ev.append(("B", [r for r, _ in bits], val(), bits[8][1]))
                    bits = []
    if bits:
        ev.append(("X", t_end, len(bits), val(), "end", [r for r, _ in bits]))
    return ev


def event_texts(ev):
    """bus_events() in the words of sigrok's i2c decoder (its Address/data
    row), so that both are compared with the same list. A byte with eight
    bits and no ninth clock at the end of the recording reads as sigrok
    reads it: the byte, no ACK."""
    out, first, rd = [], False, False

    def byte(v):
        nonlocal first, rd
        if first:
            first, rd = False, bool(v & 1)
            return ["Address %s: %02X" % ("read" if rd else "write", v >> 1), "Read" if rd else "Write"]
        return ["Data %s: %02X" % ("read" if rd else "write", v)]

    for e in ev:
        if e[0] in ("S", "Sr"):
            out.append("Start" if e[0] == "S" else "Start repeat")
            first = True
        elif e[0] == "P":
            out.append("Stop")
        elif e[0] == "B":
            out += byte(e[2]) + ["NACK" if e[3] else "ACK"]
        elif e[0] == "X":
            if e[4] == "end":
                if e[2] == 8:
                    out += byte(e[3])
            else:
                out.append("(%d bits of a byte, then a %s)" % (e[2], "STOP" if e[4] == "P" else "START"))
        elif e[0] == "C":
            out.append("(a clock while the bus is free)")
        else:
            out.append("(SCL and SDA changed in one cycle)")
    return out


def sigrok_texts(vcd):
    """(the Address/data row of sigrok's i2c decoder, its warnings)."""
    anns = pj.decode(vcd, ["i2c:scl=scl:sda=sda"])
    warn = [a.text for a in anns if "arning" in a.row or "rror" in a.text]
    return pj.texts(anns, "Address/data"), warn


def diff(want, got):
    """Where two text lists first differ, for a message."""
    i = 0
    while i < len(want) and i < len(got) and want[i] == got[i]:
        i += 1
    return "%d items expected, %d read; first difference at item %d: expected %s, read %s" % (
        len(want), len(got), i, want[i:i + 4], got[i:i + 4])


# ---------------------------------------------------------------- timing rules

RULES = ("R1", "R2", "R3", "R4", "R5", "R6")
UNVERIFIED = {("fast", "su_sta"): " (KI.9: this figure is INF-8077i's; unverified as UM10204's own)"}


def timing(rec):
    """({rule: [messages]}, {name: (least, greatest) in cycles}) of R1 to R6
    on a recording."""
    m, clk = MODES[rec.mode], rec.clk_hz
    sl = rec.slack
    pr = {r: [] for r in RULES}
    meas = {}

    def ns(cyc):
        return cyc * 1e9 / clk

    def t(cyc):
        return "%d cycles = %.0f ns" % (cyc, ns(cyc))

    def note(name, v):
        lo, hi = meas.get(name, (v, v))
        meas[name] = (min(lo, v), max(hi, v))

    def low(rule, name, got, key, at):
        note(name, got)
        lim = need(m[key], clk)
        if got < lim - sl:
            pr[rule].append("%s: %s is %s at cycle %d, less than the %d ns (%d cycles) of the mode%s"
                            % (rule, name, t(got), at, m[key], lim, UNVERIFIED.get((rec.mode, key), "")))

    ev = bus_events(rec.scl, rec.sda, rec.t_end)
    scl = rec.scl
    rises = [c for c, v in scl[1:] if v]
    falls = [c for c, v in scl[1:] if not v]
    sda_changes = set(c for c, _ in rec.sda[1:])

    # R1: the rate
    hz = m["hz"]
    span_max = 8 * even_period(rec.core_hz, hz) * clk / rec.core_hz
    prev = None                      # (last clock, stretched) of the byte before, in the same transfer
    for e in ev:
        if e[0] not in ("B", "X"):
            prev = None
            continue
        r = e[1] if e[0] == "B" else e[5]
        held = any(x in rec.stretched for x in r)       # R1 is for bytes the target does not stretch
        pairs = list(zip(r, r[1:]))
        for a, b in pairs:
            note("SCL period in a byte", b - a)
        if prev is not None and not prev[1]:
            pairs.insert(0, (prev[0], r[0]))
        prev = (r[-1], held)
        if held:
            continue
        for a, b in pairs:
            if (b - a + sl) * hz < clk:
                pr["R1"].append("R1: the clocks that rise at cycles %d and %d are %s apart, %.3f kHz, above "
                                "%d kHz" % (a, b, t(b - a), clk / (b - a) / 1e3, hz // 1000))
        if e[0] != "B":
            continue
        span = r[8] - r[0]
        note("eight periods of a byte", span)
        if span - sl > span_max:
            pr["R1"].append("R1: the byte %02X whose first clock rises at cycle %d takes %s for eight periods, "
                            "%.3f kHz; it must be %.3f kHz (at most %d cycles)"
                            % (e[2], r[0], t(span), 8 * clk / span / 1e3, 8 * clk / span_max / 1e3, span_max))

    # R2: low and high periods
    for (c0, v0), (c1, _) in zip(scl[1:], scl[2:]):
        if v0:
            low("R2", "SCL high", c1 - c0, "t_high", c0)
        else:
            low("R2", "SCL low", c1 - c0, "t_low", c0)

    # R3, R4: the controller's changes of SDA
    ctl = sorted(sda_changes) if rec.ctl is None else rec.ctl
    for s in ctl:
        i = bisect.bisect_left(rises, s)
        if i < len(rises):
            low("R3", "tSU;DAT (SDA change to SCL rise)", rises[i] - s, "su_dat", s)
        now, before = level_at(scl, s), level_at(scl, s - 1)
        if now and before:
            if s not in sda_changes:
                pr["R4"].append("R4: the controller changed its drive of SDA at cycle %d while SCL was high, "
                                "outside a START or STOP" % s)
        elif now != before:
            pr["R4"].append("R4: SDA changed at cycle %d, the cycle SCL %s (tHD;DAT must be at least one cycle)"
                            % (s, "rose" if now else "fell"))
        else:
            j = bisect.bisect_right(falls, s) - 1
            if j >= 0:
                note("tHD;DAT (SCL fall to SDA change)", s - falls[j])
    for e in ev:
        if e[0] == "X" and e[4] != "end":
            pr["R4"].append("R4: SDA changed at cycle %d while SCL was high, after %d bits of a byte (a %s there)"
                            % (e[1], e[2], "STOP" if e[4] == "P" else "START"))
        elif e[0] == "!":
            pr["R4"].append("R4: SCL and SDA changed in the same cycle %d" % e[1])

    # R5: START and STOP
    conds = [e for e in ev if e[0] in ("S", "Sr", "P")]
    for i, e in enumerate(conds):
        c = e[1]
        j = bisect.bisect_left(rises, c) - 1
        if e[0] == "P":
            if j >= 0:
                low("R5", "tSU;STO (SCL rise to the STOP)", c - rises[j], "su_sto", c)
            continue
        k = bisect.bisect_right(falls, c)
        if k < len(falls):
            low("R5", "tHD;STA (START to SCL fall)", falls[k] - c, "hd_sta", c)
        if e[0] == "Sr" and j >= 0:
            low("R5", "tSU;STA (SCL rise to the repeated START)", c - rises[j], "su_sta", c)
        if i and conds[i - 1][0] == "P":
            low("R5", "tBUF (STOP to START)", c - conds[i - 1][1], "buf", c)

    # R6: open drain, and a free bus is released
    if rec.bad:
        pr["R6"].append("R6: the core drove SCL or SDA high (uio_out with uio_oe) from cycle %d (%d times)"
                        % (rec.bad[0], len(rec.bad)))
    wins = []
    t0 = scl[0][0]
    if not conds:
        wins.append((t0 - 1, rec.t_end, "in the whole run"))
    else:
        if conds[0][0] == "S":
            wins.append((t0 - 1, conds[0][1], "before the first START"))
        for i, e in enumerate(conds):
            if e[0] == "P":
                nxt = conds[i + 1][1] if i + 1 < len(conds) else rec.t_end
                wins.append((e[1], nxt, "after the STOP at cycle %d" % e[1]))
    for a, b, where in wins:
        if a < t0 and not (scl[0][1] and rec.sda[0][1]):
            pr["R6"].append("R6: SCL and SDA are not both high at the start of the run")
        moved = [c for c, _ in scl[1:] + rec.sda[1:] if a < c < b]
        if moved:
            pr["R6"].append("R6: a line moved at cycle %d %s, while the bus is free" % (min(moved), where))
        if rec.drv is not None:
            held = [e[0] for e in rec.drv if (e[1] or e[2]) and a < e[0] < b]
            if held:
                pr["R6"].append("R6: the core drives SCL or SDA at cycle %d %s; both must be released"
                                % (min(held), where))
    return pr, meas


def all_of(pr):
    return [x for r in RULES for x in pr[r]]


def numbers(rec, meas, head):
    """The measured numbers of a run, for the test's output."""
    clk = rec.clk_hz
    out = [head]
    if "eight periods of a byte" in meas:
        lo, hi = meas["eight periods of a byte"]
        out.append("  SCL frequency over a byte: %.3f to %.3f kHz (eight periods: %d to %d cycles)"
                   % (8 * clk / hi / 1e3, 8 * clk / lo / 1e3, lo, hi))
    for name in ("SCL period in a byte", "SCL low", "SCL high", "tSU;DAT (SDA change to SCL rise)",
                 "tHD;DAT (SCL fall to SDA change)", "tSU;STA (SCL rise to the repeated START)",
                 "tHD;STA (START to SCL fall)", "tSU;STO (SCL rise to the STOP)", "tBUF (STOP to START)"):
        if name in meas:
            lo, hi = meas[name]
            out.append("  %-42s least %6d cycles = %8.0f ns, greatest %7d cycles = %9.0f ns"
                       % (name + ":", lo, lo * 1e9 / clk, hi, hi * 1e9 / clk))
    return "\n".join(out)


# ---------------------------------------------------------------- the judge's own controller

class _Abort(Exception):
    pass


class Controller:
    """The judge's own model of the controller, in Python: the host
    interface of TASK.md with every time at the mode's minimum. It stands
    where the golden model stands in a Rig (cycle, pad(), step(), the host's
    push and pop), so every check of the judge runs on it without any
    firmware. `profile` "low" gives the least SCL low time (the rest of the
    period high) with SDA changing tSU;DAT before SCL rises; "high" the
    least high time with SDA changing one cycle after SCL falls. `fault`
    breaks one rule (the self-checks)."""

    def __init__(self, clk_hz, mode, symbols=None, profile="low", fault=None):
        md = MODES[mode]
        sy = dict(symbols or {})
        per = sy.get("I2C_TMO_PERIOD", clk_hz // 1000)
        self.tmo = per * sy.get("I2C_TMO_TICKS", 25)
        self.tmo_wait = self.tmo + per // 2
        self.fault = f = fault

        def n(key):
            return need(md[key], clk_hz)

        pe = even_period(clk_hz, md["hz"])
        if profile == "low":
            self.low, self.high = n("t_low"), pe - n("t_low")
            self.dat, self.sample = self.low - n("su_dat"), self.high - 1
        else:
            self.low, self.high = pe - n("t_high"), n("t_high")
            self.dat, self.sample = 1, 0
        self.su = n("su_dat")
        self.su_sta, self.hd_sta, self.su_sto, self.buf = n("su_sta"), n("hd_sta"), n("su_sto"), n("buf")
        if f == "fast":                               # a 420 kHz clock
            self.low = n("t_low")
            self.high = clk_hz * 100 // (md["hz"] * 105) - self.low
            self.dat, self.sample = min(self.dat, self.low - n("su_dat")), 0
        elif f == "slow":
            self.high += 2
        elif f == "high":                             # 0.5 us in Fast-mode
            self.high = n("t_high") - max(1, n("t_high") // 6)
            self.low, self.sample = pe - self.high, 0
        elif f == "low":
            self.low = n("t_low") - 1
            self.high, self.dat = pe - self.low, 1
        elif f == "setup":                            # about 60 ns
            self.dat, self.su = self.low - 4, 4
        elif f == "hold0":
            self.dat = 0
        elif f in ("su_sta", "hd_sta", "su_sto", "buf"):
            setattr(self, f, getattr(self, f) - (max(1, n("hd_sta") // 6) if f == "hd_sta" else 1))
        elif f == "tmo_short":
            self.tmo_wait = self.tmo - per - TMO_SLACK - 100
        elif f == "tmo_early":
            self.tmo_wait = self.tmo - 10
        elif f == "tmo_late":
            self.tmo_wait = self.tmo + per + TMO_SLACK + 50
        self.cycle = 0
        self.uio_out = self.uio_oe = 0
        self.ext_uio, self.ext_ui = 0xFF, 0
        self.inbox, self.outbox = collections.deque(), collections.deque()
        self.held, self.f, self.last_stop, self.left, self.clocks = False, 0, -10**9, 0, 0
        self.gen = self._main()

    # the machine as a Rig sees it
    def pad(self):
        oe = self.uio_oe
        return ((self.uio_out & oe) | (self.ext_uio & ~oe)) & 0xFF

    def step(self):
        next(self.gen)
        self.cycle += 1

    def host_inbox_push(self, tid, byte):
        if tid or len(self.inbox) >= 16:
            return False
        self.inbox.append(byte & 0xFF)
        return True

    def host_outbox_pop(self, tid):
        # as the golden model: a byte pushed in cycle c is taken after the next step
        if tid == 0 and self.outbox and self.cycle >= self.outbox[0][1] + 2:
            return self.outbox.popleft()[0]
        return None

    # pins: a write in this step is on the pad from the next cycle
    def _pin(self, bit, v):
        if v:
            self.uio_oe &= ~bit
        else:
            self.uio_oe |= bit

    def _lv(self, pin):
        return (self.pad() >> pin) & 1

    def _goto(self, c):
        """Wait so that a pin write made next is on the pad at cycle c."""
        while self.cycle < c - 1:
            yield

    def _pop(self):
        while not self.inbox:
            yield
        return self.inbox.popleft()

    def _push(self, b):
        self.outbox.append((b, self.cycle))

    def _high(self):
        """After releasing SCL in this step: wait for the pad to be high;
        the cycle it is seen high. Gives up after the timeout."""
        r = self.cycle + 1
        while True:
            yield
            if self._lv(SCL) or self.fault == "no_wait":
                return self.cycle
            if self.cycle - r >= self.tmo_wait:
                raise _Abort()

    def _release(self, v):
        """SCL is low since cycle self.f: put SDA at v, then release SCL (a
        late start keeps the set-up); (the cycle SCL is released, the cycle
        it is seen high)."""
        f = self.f
        c = max(f + self.dat, self.cycle + 1)
        yield from self._goto(c)
        self._pin(8, v)
        yield from self._goto(max(f + self.low, c + self.su))
        if self.fault == "drive_high" and self.clocks == 5:
            self.uio_out |= 4
            yield
            self.uio_out &= ~4
        self._pin(4, 1)
        r = self.cycle + 1
        h = yield from self._high()
        return r, h

    def _clock(self, v):
        """One SCL pulse with SDA at v (1 = released); returns SDA as sampled."""
        f, flt = self.f, self.fault
        self.clocks += 1
        early = None
        if flt == "sample_early":
            yield from self._goto(f + 3)
            yield
            early = self._lv(SDA)
        r, h = yield from self._release(v)
        fall = max((r if flt == "high_from_release" else h) + self.high, self.cycle + 2)
        if flt == "sda_high" and self.clocks == 14:
            yield
            self._pin(8, 1 - v)
        yield from self._goto(h + (0 if flt == "high_from_release" else self.sample) + 1)
        bit = self._lv(SDA)
        yield from self._goto(fall)
        self._pin(4, 0)
        self.f = self.cycle + 1
        if flt == "sample_late":
            yield from self._goto(self.f + 3)
            yield
            bit = self._lv(SDA)
        return bit if early is None else early

    def _start(self):
        if self.held:
            _, h = yield from self._release(1)
            yield from self._goto(h + self.su_sta)
        else:
            self._pin(8, 1)
            self._pin(4, 1)
            yield from self._high()
            yield from self._goto(self.last_stop + self.buf)
        self._pin(8, 0)
        s = self.cycle + 1
        yield from self._goto(s + self.hd_sta)
        self._pin(4, 0)
        self.f, self.held = self.cycle + 1, True

    def _stop(self):
        if not self.held:
            return
        _, h = yield from self._release(0)
        yield from self._goto(h + self.su_sto)
        self._pin(8, 1)
        self.last_stop, self.held = self.cycle + 1, False

    def _write(self):
        flt = self.fault
        n = yield from self._pop()
        self.left, status = n, 0
        for i in range(1, n + 1):
            b = yield from self._pop()
            self.left -= 1
            if flt == "lsb_first":
                b = int("{:08b}".format(b)[::-1], 2)
            for j in range(7, -1, -1):
                yield from self._clock((b >> j) & 1)
            if (yield from self._clock(1)):
                status = status or i
                if flt == "send_after_nack":
                    continue
                if flt != "no_drain_nack":
                    for _ in range(self.left):
                        yield from self._pop()
                self.left = 0
                break
        if flt == "status" and status:
            status = 1
        if n or flt != "write0":
            self._push(status)

    def _read(self):
        n = yield from self._pop()
        for i in range(n):
            v = 0
            for _ in range(8):
                v = (v << 1) | (yield from self._clock(1))
            yield from self._clock(0 if i < n - 1 or self.fault == "ack_all" else 1)
            self._push(v)

    def _main(self):
        flt = self.fault
        while True:
            cmd = yield from self._pop()
            try:
                if cmd == 1:
                    yield from self._start()
                elif cmd == 2:
                    yield from self._stop()
                elif cmd == 3:
                    yield from self._write()
                elif cmd == 4:
                    yield from self._read()
                elif cmd == 0x06 and flt == "junk":
                    self._push(0)
                elif cmd == 0xFE and flt == "junk_stop":
                    yield from self._stop()
            except _Abort:
                if flt != "tmo_hold":
                    self._pin(8, 1)
                self._pin(4, 1)
                self.held = False
                if flt != "no_drain":
                    for _ in range(self.left):
                        yield from self._pop()
                self.left = 0
                if not (flt == "tmo_noff" and cmd == 4):
                    self._push(0xFF)
            yield


_NULL = []


def null_path():
    """A firmware that is only `halt` (the null firmware, and what a
    ModelRig assembles before the judge's controller takes the core's
    place)."""
    if not _NULL:
        d = tempfile.mkdtemp(prefix="keyer_i2c_judge_")
        import atexit
        import shutil
        atexit.register(shutil.rmtree, d, True)
        p = os.path.join(d, "null.s")
        with open(p, "w") as f:
            f.write("        halt\n")
        _NULL.append(p)
    return _NULL[0]


class ModelRig(pj.Rig):
    """A Rig whose core is the judge's Controller."""

    def __init__(self, clk_hz, mode, symbols=None, profile="low", fault=None):
        super().__init__(null_path(), clk_hz)
        self.m = Controller(clk_hz, mode, symbols, profile, fault)
        self.trace = [(0, self.m.pad())]


@functools.lru_cache(maxsize=None)
def model(profile="low", fault=None):
    """A rig maker for the judge's controller (one object per variant, so
    that runs are kept per maker)."""
    def make(clk_hz, mode, symbols=None):
        return ModelRig(clk_hz, mode, symbols, profile, fault)
    return make


def fw_rig(clk_hz, mode, symbols=None):
    """The firmware on the golden model."""
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("the firmware %s is not in %s (KEYER_FW_DIR, or the repository's fw/)"
                    % (FW, os.path.dirname(path)), pytrace=False)
    sym = dict(MODES[mode]["symbols"])
    sym.update(symbols or {})
    return pj.Rig(path, clk_hz, sym)


def null_rig(clk_hz, mode, symbols=None):
    return pj.Rig(null_path(), clk_hz)


# ---------------------------------------------------------------- running a script

def play(make, clk_hz, mode, s, stretch=None, symbols=None, rig=None, bus=None):
    """Run a script on a rig with the target; (rig, bus, finished)."""
    if rig is None:
        rig = make(clk_hz, mode, symbols)
        bus = rig.add(Bus(clk_hz, mode, stretch=stretch))
    bus.acks.clear()
    bus.acks.extend(s.acks)
    bus.reads.clear()
    bus.reads.extend(s.reads)
    n0, p0 = len(rig.out[0]), bus.stops
    rig.send(s.inbox)
    extra = sum(d for d in (stretch or {}).values() if d)

    def done(r):
        return len(r.out[0]) >= n0 + len(s.out) and not r.pending() and bus.stops >= p0 + s.stops

    ok = rig.run(until=done, limit=s.budget(clk_hz, mode) + extra)
    rig.run(cycles=need(MODES[mode]["buf"], clk_hz) + 4 * even_period(clk_hz, MODES[mode]["hz"]))
    return rig, bus, ok


def content(rig, bus, s, mode, tmp, name, c0=0, c1=None, out=None, texts=None, partial=False):
    """R7 on [c0, c1) of a run: the judge's own reading and sigrok's both
    equal the script's texts, sigrok shows no warning, and the outbox holds
    the script's bytes. Returns the problems."""
    pr = []
    c1 = rig.cycle if c1 is None else c1
    want = s.texts if texts is None else texts
    rec = Rec.of_bus(rig, bus, mode, c0, c1)
    ev = bus_events(rec.scl, rec.sda, rec.t_end)
    got = event_texts(ev)
    if got != want:
        pr.append("R7: the bus does not carry what was sent (the judge's own reading): " + diff(want, got))
    cutoff = [e for e in ev if e[0] == "X"]
    if not partial and cutoff:
        pr.append("R7: a byte is cut short after %d bits at cycle %d" % (cutoff[0][2], cutoff[0][1]))
    if tmp is not None and pj.sigrok_ready():
        e = {"scl": shifted(rig.edges(SCL), c0, c1), "sda": shifted(rig.edges(SDA), c0, c1)}
        vcd = rig.vcd(os.path.join(str(tmp), name + ".vcd"), PINS, edges=e, res_ns=10, t_end=c1 - c0)
        st, warn = sigrok_texts(vcd)
        if warn:
            pr.append("R7: sigrok's i2c decoder warns: %s" % warn[:3])
        if st != want:
            pr.append("R7: sigrok's i2c decoder does not read what was sent: " + diff(want, st))
    want_out = s.out if out is None else out
    if rig.out[0] != want_out:
        i = next((k for k, (x, y) in enumerate(zip(rig.out[0], want_out)) if x != y),
                 min(len(rig.out[0]), len(want_out)))
        pr.append("R7: the outbox holds %d bytes, the bytecode defines %d; from byte %d on it holds %s, expected %s"
                  % (len(rig.out[0]), len(want_out), i, hexs(rig.out[0][i:]), hexs(want_out[i:])))
    if rig.out[1]:
        pr.append("R7: thread 1's outbox holds %d bytes" % len(rig.out[1]))
    return pr


def hexs(bs, n=40):
    return (" ".join("%02X" % b for b in bs[:n]) or "nothing") + (
        " ... (%d bytes)" % len(bs) if len(bs) > n else "")


def verdict(pr, head, text=""):
    """Fail with the problems: the first two of each kind (the same words
    with other numbers), how many there are, and the measured numbers."""
    kinds = collections.OrderedDict()
    for p in pr:
        kinds.setdefault(re.sub(r"[0-9A-F]*\d[0-9A-F]*", "#", p), []).append(p)
    lines = []
    for ps in kinds.values():
        lines += ps[:2]
        if len(ps) > 2:
            lines.append("  (and %d more of this kind)" % (len(ps) - 2))
    assert not pr, "%s: %d problems\n  %s%s" % (head, len(pr), "\n  ".join(lines[:40]), text and "\n" + text)


def tag(clk_hz, mode):
    return "%s-mode at %d MHz" % ("Fast" if mode == "fast" else "Standard", clk_hz // 1_000_000)


# ---------------------------------------------------------------- the scripts

def main_script(seed=1):
    """R7's transfers: writes of 1 to 6 bytes, reads of 1 to 4, a write,
    repeated START and read, a NACKed address, a NACKed data byte, the
    address and the data in separate WRITEs, a write and a read longer than
    a FIFO."""
    rng = random.Random(seed)
    s = Script()

    def addr():
        return rng.randrange(0x08, 0x78)

    def data(n):
        return [rng.randrange(256) for _ in range(n)]

    for n in (1, 6, rng.randrange(2, 6)):
        s.start()
        s.write([addr() << 1] + data(n))
        s.stop()
    for n in (1, 4, rng.randrange(2, 4)):
        s.start()
        s.write([addr() << 1 | 1])
        s.read(data(n))
        s.stop()
    a = addr()
    s.start()
    s.write([a << 1] + data(2))
    s.start()
    s.write([a << 1 | 1])
    s.read(data(3))
    s.stop()
    s.start()
    s.write([addr() << 1, 0x00, 0xFF, 0x55, 0xAA])
    s.start()
    s.write([addr() << 1 | 1])
    s.read([0xFF, 0x00, 0xAA, 0x55])
    s.start()
    s.write([addr() << 1])
    s.write(data(3))
    s.write(data(1))
    s.stop()
    s.start()
    s.write([addr() << 1] + data(2), nack=1)
    s.stop()
    s.start()
    s.write([addr() << 1 | 1], nack=1)
    s.stop()
    s.start()
    s.write([addr() << 1] + data(5), nack=3)
    s.stop()
    s.start()
    s.write([addr() << 1] + data(17))
    s.start()
    s.write([addr() << 1 | 1])
    s.read(data(17))
    s.stop()
    return s


def long_script():
    """The longest WRITE and READ: 255 bytes each."""
    rng = random.Random(2)
    s = Script()
    s.start()
    s.write([0x53 << 1] + [rng.randrange(256) for _ in range(254)])
    s.start()
    s.write([0x53 << 1 | 1])
    s.read([rng.randrange(256) for _ in range(255)])
    s.stop()
    return s


def stretch_script(clk_hz, mode):
    """R8's transfers and the stretch of each clock: (script, {clock: cycles})."""
    rng = random.Random(8)
    s, st = Script(), {}
    pe = even_period(clk_hz, MODES[mode]["hz"])

    def us(u):
        return need(u * 1000, clk_hz)

    def xfer(nw, nr, wr=(), sr=None, rd=(), sp=None):
        """A write of nw data bytes, a repeated START, a read of nr bytes, a
        STOP; wr and rd are ((byte, clock), cycles) in the write and the
        read parts, sr and sp the cycles at the two SCL releases."""
        a = rng.randrange(0x08, 0x78)
        s.start()
        for (b, k), d in wr:
            st[(s.t, b, k)] = d
        s.write([a << 1] + [rng.randrange(256) for _ in range(nw)])
        key = s.start()
        if sr:
            st[key] = sr
        for (b, k), d in rd:
            st[(s.t, b, k)] = d
        s.write([a << 1 | 1])
        s.read([rng.randrange(256) for _ in range(nr)])
        key = s.stop()
        if sp:
            st[key] = sp

    # a few cycles, odd and even, at every kind of clock
    xfer(3, 3, wr=[((0, 1), 1), ((0, 5), 2), ((0, 9), 3), ((1, 3), 5), ((2, 9), 8), ((3, 8), 4)], sr=1,
         rd=[((0, 2), 7), ((0, 9), 2), ((1, 1), 2), ((1, 9), 5), ((2, 4), 3), ((3, 9), 3)], sp=2)
    # every clock of a byte, by one cycle and by two
    xfer(2, 2, wr=[((1, k), 1) for k in range(1, 10)], rd=[((1, k), 2) for k in range(1, 10)])
    # around a clock period
    xfer(2, 2, wr=[((0, 8), 21), ((1, 9), pe - 1), ((2, 1), pe)], sr=77,
         rd=[((0, 9), 4 * pe + 1), ((1, 5), pe // 2), ((2, 9), 33)], sp=pe + 1)
    # no stretch at all
    xfer(2, 2)
    # hundreds of microseconds
    xfer(1, 2, wr=[((1, 2), us(100)), ((1, 9), us(400))], sr=us(250),
         rd=[((1, 9), us(300)), ((2, 3), us(120))], sp=us(STRETCH_MAX_US))
    return s, st


def nack_script():
    """R10: NACKs at the address and at data bytes, the bytes after them
    made to look like commands, then a STOP or a repeated START."""
    rng = random.Random(10)
    s = Script()

    def addr():
        return rng.randrange(0x08, 0x78)

    s.start()
    s.write([addr() << 1, rng.randrange(256), 0x5A, 0x02, 0x01], nack=3)
    s.stop()
    s.start()
    s.write([addr() << 1, 0x02, 0x01, 0x04, 0x03], nack=1)
    a = addr()
    s.start()
    s.write([a << 1 | 1])
    s.read([rng.randrange(256), rng.randrange(256)])
    s.stop()
    s.start()
    s.write([addr() << 1, 0x11, 0x22])
    s.write([0x33, 0x01, 0x02, 0x03, 0x00], nack=1)
    s.stop()
    s.start()
    s.write([addr() << 1, 0x44, 0x55, 0x66], nack=4)
    s.start()
    s.write([a << 1, 0x77])
    s.stop()
    s.start()
    s.write([addr() << 1 | 1, 0x02, 0x02], nack=1)
    s.stop()
    return s


OTHER = [0x00] + list(range(0x06, 0x100))      # every byte that is no command (0x05 is never sent)


def other_script(junk):
    """R11: one set of transfers, with or without other bytes (and WRITE 0,
    READ 0) between the commands: every other byte once while the bus is
    free and once while it is held, and a few at every other place."""
    rng = random.Random(11)
    s = Script()
    few = iter(OTHER[::9] * 4)

    def j(n=1):
        if junk:
            s.junk(*[next(few) for _ in range(n)])

    def zero():
        if junk:
            s.write([])
            s.read([])

    a = rng.randrange(0x08, 0x78)
    j(3)
    zero()
    s.start()
    j(2)
    s.write([a << 1, rng.randrange(256), rng.randrange(256)])
    if junk:
        s.junk(*OTHER)
    zero()
    s.write([rng.randrange(256)])
    j()
    s.start()
    j(2)
    s.write([a << 1 | 1])
    zero()
    j(3)
    s.read([rng.randrange(256) for _ in range(3)])
    j(2)
    zero()
    s.stop()
    if junk:
        s.junk(*OTHER)
    zero()
    s.start()
    s.write([rng.randrange(0x08, 0x78) << 1], nack=1)
    j(3)
    s.stop()
    j(2)
    return s


# ---------------------------------------------------------------- the checks

_RUNS = {}


def main_run(make, clk_hz, mode):
    key = (make, clk_hz, mode)
    if key not in _RUNS:
        s = main_script()
        _RUNS[key] = play(make, clk_hz, mode, s) + (s,)
    return _RUNS[key]


def judge_decodes(make, clk_hz, mode, tmp):
    rig, bus, ok, s = main_run(make, clk_hz, mode)
    pr = content(rig, bus, s, mode, tmp, "decodes")
    if not ok:
        pr.append("the run ended at its limit of %d cycles before the last STOP and status" % rig.cycle)
    verdict(pr, "R7 content, " + tag(clk_hz, mode))


def judge_timing(make, clk_hz, mode):
    """R1 to R6 on the transfers of R7; returns the measured numbers."""
    rig, bus, ok, s = main_run(make, clk_hz, mode)
    rec = Rec.of_bus(rig, bus, mode)
    pr, meas = timing(rec)
    text = numbers(rec, meas, "i2c_master, %s, %d bytes on the bus:" % (tag(clk_hz, mode), s.nbytes))
    nb = len([e for e in bus_events(rec.scl, rec.sda, rec.t_end) if e[0] == "B"])
    out = all_of(pr)
    if nb != s.nbytes:
        out.append("R7: %d whole bytes on the bus, %d sent" % (nb, s.nbytes))
    verdict(out, "timing, " + tag(clk_hz, mode), text)
    return text


def judge_long(make, clk_hz, mode, tmp):
    s = long_script()
    rig, bus, ok = play(make, clk_hz, mode, s)
    pr = content(rig, bus, s, mode, tmp, "long")
    pr += all_of(timing(Rec.of_bus(rig, bus, mode))[0])
    verdict(pr, "WRITE and READ of 255 bytes, " + tag(clk_hz, mode))


def judge_stretch(make, clk_hz, mode, tmp):
    s, st = stretch_script(clk_hz, mode)
    rig, bus, ok = play(make, clk_hz, mode, s, stretch=st)
    pr = []
    missed = sorted(set(st) - set(x[0] for x in bus.stretches))
    if missed:
        pr.append("the controller never released SCL at %d of the %d stretched clocks, first at "
                  "(transfer, byte, clock) %s" % (len(missed), len(st), missed[0]))
    if 0xFF in rig.out[0] and 0xFF not in s.out:
        pr.append("the outbox holds FF: a stretch of at most %d us was taken for a timeout" % STRETCH_MAX_US)
    pr += content(rig, bus, s, mode, tmp, "stretch")
    rec = Rec.of_bus(rig, bus, mode)
    tpr, meas = timing(rec)
    text = numbers(rec, meas, "i2c_master with %d stretched clocks (1 cycle to %d us), %s:"
                   % (len(st), STRETCH_MAX_US, tag(clk_hz, mode)))
    verdict(["R8 stretch: " + p for p in pr + all_of(tpr)], "R8 clock stretching, " + tag(clk_hz, mode), text)
    return text


TMO_CASES = ("write-data", "write-ack", "read-data", "start", "stop")


def timeout_script(case):
    """One transfer that the target hangs, and what was on the bus before."""
    rng = random.Random(TMO_CASES.index(case) + 90)
    a = rng.randrange(0x08, 0x78)
    s = Script()
    s.start()
    if case == "write-data":
        s.write([a << 1, rng.randrange(256), 0x01, 0x03, 0x00], hang=(2, 4))
    elif case == "write-ack":
        s.write([a << 1, 0x02, 0x01], hang=(1, 9))
    elif case == "read-data":
        s.write([a << 1 | 1])
        s.read([rng.randrange(256) for _ in range(3)], hang=(2, 5))
    else:
        s.write([a << 1, rng.randrange(256)])
        if case == "start":
            s.start(hang=True)
        else:
            s.stop(hang=True)
    return s


def recovery_script():
    rng = random.Random(99)
    a = rng.randrange(0x08, 0x78)
    s = Script()
    s.start()
    s.write([a << 1, rng.randrange(256), rng.randrange(256)])
    s.start()
    s.write([a << 1 | 1])
    s.read([rng.randrange(256), rng.randrange(256)])
    s.stop()
    return s


def judge_timeout_case(make, clk_hz, mode, tmp, case):
    """R9: SCL held low for good at one clock; then a new transfer."""
    sym = {"I2C_TMO_PERIOD": TMO_PERIOD, "I2C_TMO_TICKS": TMO_TICKS}
    tmo = TMO_PERIOD * TMO_TICKS
    head = "R9 timeout (%s), %s" % (case, tag(clk_hz, mode))
    s = timeout_script(case)
    rig = make(clk_hz, mode, sym)
    bus = rig.add(Bus(clk_hz, mode, s.acks, s.reads, stretch={s.hang: None}))
    rig.send(s.inbox)
    ok = rig.run(until=lambda r: bus.hold is not None and bus.hold[2] is not None, limit=s.budget(clk_hz, mode))
    assert ok, "%s: R9: the controller never released SCL at the clock (transfer, byte, clock) %s" % (
        head, s.hang)
    r = bus.hold[2]
    last = r + tmo + TMO_PERIOD + TMO_SLACK
    rig.run(cycles=last - rig.cycle)
    pr = []
    out, at = list(rig.out[0]), rig.out_at[0]
    if out != s.out:
        pr.append("R9: SCL released at cycle %d and still low %d cycles later: the outbox holds %s, expected %s"
                  % (r, last - r, hexs(out), hexs(s.out)))
    elif at[-1] < r + tmo:
        pr.append("R9: FF came %d cycles after the controller released SCL, before the timeout of %d cycles"
                  % (at[-1] - r, tmo))
    if rig.driven(SCL) or rig.driven(SDA):
        pr.append("R9: %d cycles after the timeout the core still drives %s"
                  % (last - r - tmo, "SCL" if rig.driven(SCL) else "SDA"))
    rig.run(cycles=tmo + TMO_PERIOD + TMO_SLACK + 100)       # a second timeout would show here
    c_a = rig.cycle
    if rig.out[0] != out:
        pr.append("R9: more bytes in the outbox after the timeout: %s" % rig.out[0][len(out):])
    rec = Rec.of_bus(rig, bus, mode, 0, c_a)
    if any(e[1] or e[2] for e in rec.drv if e[0] > last):
        pr.append("R9: the core drove a line again after the timeout, with no new command")
    pr += content(rig, bus, s, mode, tmp, "tmo_a", 0, c_a, partial=True)
    part = [tuple(e[2:4]) for e in bus_events(rec.scl, rec.sda, rec.t_end) if e[0] == "X"]
    if part != ([s.partial] if s.partial and s.partial[0] else []):
        pr.append("R9: the byte cut by the timeout shows (bits, value) %s on the bus, expected %s"
                  % (part, s.partial))
    pr += all_of(timing(rec)[0])
    # the target lets go; a new START and a whole transfer
    bus.let_go()
    rig.run(cycles=HOST_GAP)
    c_b = rig.cycle
    if not (rig.level(SCL) and rig.level(SDA)):
        pr.append("R9: the bus is not high after the target let go of SCL")
        verdict(pr, head)
    s2 = recovery_script()
    _, _, ok = play(make, clk_hz, mode, s2, rig=rig, bus=bus)
    pr += ["after the timeout: " + p for p in
           content(rig, bus, s2, mode, tmp, "tmo_b", c_b, None, out=out + s2.out)
           + all_of(timing(Rec.of_bus(rig, bus, mode, c_b))[0])]
    verdict(pr, head)


def honoured_script(clk_hz, mode):
    """A stretch just under the timeout at every kind of clock."""
    d = TMO_PERIOD * TMO_TICKS - TMO_PERIOD - TMO_SLACK
    s, st = Script(), {}
    s.start()
    st[(0, 0, 3)] = st[(0, 1, 9)] = d
    s.write([0x31 << 1, 0xC3])
    st[s.start()] = d
    st[(1, 1, 6)] = st[(1, 2, 9)] = d
    s.write([0x31 << 1 | 1])
    s.read([0x96, 0x0F])
    st[s.stop()] = d
    return s, st


def judge_timeout(make, clk_hz, mode, tmp):
    sym = {"I2C_TMO_PERIOD": TMO_PERIOD, "I2C_TMO_TICKS": TMO_TICKS}
    s, st = honoured_script(clk_hz, mode)
    rig, bus, ok = play(make, clk_hz, mode, s, stretch=st, symbols=sym)
    pr = content(rig, bus, s, mode, tmp, "honoured") + all_of(timing(Rec.of_bus(rig, bus, mode))[0])
    verdict(["R9: a stretch of %d cycles, with a timeout of %d: %s" % (st[(0, 0, 3)], TMO_PERIOD * TMO_TICKS, p)
             for p in pr], "R9 a stretch under the timeout, " + tag(clk_hz, mode))
    for case in TMO_CASES:
        judge_timeout_case(make, clk_hz, mode, tmp, case)


def judge_nack(make, clk_hz, mode, tmp):
    s = nack_script()
    rig, bus, ok = play(make, clk_hz, mode, s)
    pr = content(rig, bus, s, mode, tmp, "nack") + all_of(timing(Rec.of_bus(rig, bus, mode))[0])
    verdict(["R10 NACK: " + p for p in pr], "R10 NACK, " + tag(clk_hz, mode))


def judge_other(make, clk_hz, mode, tmp):
    plain, s = other_script(False), other_script(True)
    assert plain.texts == s.texts
    rig, bus, ok = play(make, clk_hz, mode, s)
    pr = content(rig, bus, s, mode, tmp, "other") + all_of(timing(Rec.of_bus(rig, bus, mode))[0])
    verdict(["R11 other bytes: " + p for p in pr], "R11 other bytes, WRITE 0 and READ 0, " + tag(clk_hz, mode))


def broken_copies(rec):
    """{rule: an edited copy of a recording that breaks that rule} for R1
    to R5, each in the second byte of the first transfer or at its START."""
    m, clk = MODES[rec.mode], rec.clk_hz
    ev = bus_events(rec.scl, rec.sda, rec.t_end)
    start = next(e[1] for e in ev if e[0] == "S")
    whole = [e[1] for e in ev if e[0] == "B"]
    r = whole[1]
    falls = [c for c, v in rec.scl[1:] if not v]
    f5 = falls[bisect.bisect_left(falls, r[4])]                 # the fall after the fifth rise
    ctl = sorted(c for c, _ in rec.sda[1:]) if rec.ctl is None else rec.ctl
    pad = set(c for c, _ in rec.sda[1:])
    # a change of SDA by the controller between two clocks of one byte (SCL low), and the rise after it
    s, nxt = next((c, b) for rr in whole[1:] for a, b in zip(rr, rr[1:]) for c in ctl
                  if a < c < b and c in pad and not level_at(rec.scl, c) and not level_at(rec.scl, c - 1))
    out = {}
    out["R1"] = rec.copy()
    out["R1"].squeeze(r[5] - 2, max(2, need(10**9 // m["hz"], clk) // 12))
    out["R2"] = rec.copy()
    out["R2"].move("scl", f5, r[4] + need(m["t_high"], clk) * 5 // 6)
    out["R3"] = rec.copy()
    out["R3"].move("sda", s, nxt - 3)
    out["R4"] = rec.copy()
    out["R4"].move("sda", s, nxt + 3)
    out["R5"] = rec.copy()
    out["R5"].move("sda", start, falls[0] - need(m["hd_sta"], clk) * 5 // 6)
    return out


def judge_broken(make, clk_hz, mode, tmp):
    rig, bus, ok, s = main_run(make, clk_hz, mode)
    rec = Rec.of_bus(rig, bus, mode)
    assert event_texts(bus_events(rec.scl, rec.sda, rec.t_end)) == s.texts, "the run itself does not decode"
    # one data bit of the second byte inverted, between two SCL falls
    r = [e for e in bus_events(rec.scl, rec.sda, rec.t_end) if e[0] == "B"][1][1]
    falls = [c for c, v in rec.scl[1:] if not v]
    i = bisect.bisect_left(falls, r[4])
    c0, c1 = falls[i - 1] + 2, falls[i] + 2
    sda = pj.invert(rec.sda, c0, c1)
    assert event_texts(bus_events(rec.scl, sda, rec.t_end)) != s.texts, \
        "a recording with one data bit inverted reads the same (the judge's own reading)"
    if pj.sigrok_ready():
        vcd = rig.vcd(os.path.join(str(tmp), "broken.vcd"), PINS,
                      edges={"sda": pj.invert(rig.edges(SDA), c0, c1)}, res_ns=10)
        assert sigrok_texts(vcd)[0] != s.texts, "a recording with one data bit inverted decodes the same"
    for rule, bad in broken_copies(rec).items():
        assert timing(bad)[0][rule], "a recording edited to break %s passes %s" % (rule, rule)


# ---------------------------------------------------------------- the firmware's tests

def judge_fits(path, clk_hz, mode):
    """Assembles in the mode at the clock in at most 144 words; the
    defaults are Standard-mode, 60 MHz and a timeout of 25 ms;
    --check-timing exits 0 with no LATE, UNBOUNDED or LIMIT line."""
    sym = MODES[mode]["symbols"]
    try:
        _, syms, words = pj.assemble(path, clk_hz, sym, max_words=MAX_WORDS)
    except ValueError as e:
        raise AssertionError("%s (the program must end below word 0x90)" % e)
    assert words <= MAX_WORDS, "%d words, more than %d" % (words, MAX_WORDS)
    assert syms.get("I2C_HZ") == MODES[mode]["hz"], "I2C_HZ is %s in %s" % (syms.get("I2C_HZ"), tag(clk_hz, mode))
    per, ticks = syms.get("I2C_TMO_PERIOD"), syms.get("I2C_TMO_TICKS")
    assert per and ticks and per * ticks * 1000 == 25 * clk_hz, (
        "the default timeout is I2C_TMO_TICKS * I2C_TMO_PERIOD = %s * %s cycles; 25 ms is %d cycles at %d Hz"
        % (ticks, per, 25 * clk_hz // 1000, clk_hz))
    with open(path) as f:
        plain = keyerasm.assemble(f.read())[1]
    assert plain.get("CLK_HZ") == 60_000_000 and plain.get("I2C_HZ") == 100_000, (
        "with no -D the firmware must assemble for CLK_HZ = 60000000 and I2C_HZ = 100000; it has %s and %s"
        % (plain.get("CLK_HZ"), plain.get("I2C_HZ")))
    ok, report = pj.check_timing(path, clk_hz, sym)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "--check-timing shows a LATE, UNBOUNDED or LIMIT line (a waived one counts):\n" + "\n".join(bad)


@pytest.mark.parametrize("clk_hz, mode", PARAMS, ids=IDS)
def test_i2c_master_fits(clk_hz, mode):
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("the firmware %s is not in %s" % (FW, os.path.dirname(path)), pytrace=False)
    judge_fits(path, clk_hz, mode)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz, mode", PARAMS, ids=IDS)
def test_i2c_master_decodes(clk_hz, mode, tmp_path):
    judge_decodes(fw_rig, clk_hz, mode, tmp_path)


@pj.need_sigrok()
def test_i2c_master_long(tmp_path):
    judge_long(fw_rig, pj.CLOCKS[0], "fast", tmp_path)


@pytest.mark.parametrize("clk_hz, mode", PARAMS, ids=IDS)
def test_i2c_master_timing(clk_hz, mode):
    print(judge_timing(fw_rig, clk_hz, mode))


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz, mode", PARAMS, ids=IDS)
def test_i2c_master_stretch(clk_hz, mode, tmp_path):
    print(judge_stretch(fw_rig, clk_hz, mode, tmp_path))


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz, mode", PARAMS, ids=IDS)
def test_i2c_master_timeout(clk_hz, mode, tmp_path):
    judge_timeout(fw_rig, clk_hz, mode, tmp_path)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz, mode", PARAMS, ids=IDS)
def test_i2c_master_nack(clk_hz, mode, tmp_path):
    judge_nack(fw_rig, clk_hz, mode, tmp_path)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz, mode", PARAMS, ids=IDS)
def test_i2c_master_other_bytes(clk_hz, mode, tmp_path):
    judge_other(fw_rig, clk_hz, mode, tmp_path)


@pj.need_sigrok()
@pytest.mark.parametrize("mode", ("fast", "std"))
def test_i2c_master_broken(mode, tmp_path):
    judge_broken(fw_rig, pj.CLOCKS[0], mode, tmp_path)


# ---------------------------------------------------------------- self-checks (no firmware)

@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz, mode", PARAMS, ids=IDS)
def test_i2c_master_selfcheck_model(clk_hz, mode, tmp_path):
    """The judge's own waveform of R7's transfers at the mode's minimums
    passes the decode and timing checks (both profiles), and copies that
    break R1 to R5 in turn fail the matching check: a 420 kHz clock (105 kHz
    in Standard-mode), a high time a sixth short (0.5 us in Fast-mode), a
    set-up of four cycles (about 60 ns), an SDA change while SCL is high, a
    tHD;STA a sixth short. Edited copies of the recording fail likewise."""
    for profile in ("low", "high"):
        judge_decodes(model(profile), clk_hz, mode, tmp_path)
        print(judge_timing(model(profile), clk_hz, mode))
    judge_broken(model("low"), clk_hz, mode, tmp_path)
    for rule, fault in (("R1", "fast"), ("R2", "high"), ("R3", "setup"), ("R4", "sda_high"), ("R5", "hd_sta")):
        rig, bus, ok, s = main_run(model("low", fault), clk_hz, mode)
        pr = timing(Rec.of_bus(rig, bus, mode))[0]
        assert pr[rule], "a waveform with the fault '%s' passes %s" % (fault, rule)
        others = [r for r in RULES if pr[r] and r != rule]
        assert not others or fault == "sda_high", "the fault '%s' also fails %s: %s" % (
            fault, others, all_of(pr)[:3])
    # the same checks on the pads alone, as rtl_case's check reads a recording
    rig, bus, ok, s = main_run(model("low"), clk_hz, mode)
    pads = Rec(clk_hz, mode, rig.edges(SCL), rig.edges(SDA), rig.cycle)
    assert not all_of(timing(pads)[0]), all_of(timing(pads)[0])[:5]
    for rule, bad in broken_copies(pads).items():
        assert timing(bad)[0][rule], "a pad recording edited to break %s passes %s" % (rule, rule)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz, mode", PARAMS, ids=IDS)
def test_i2c_master_selfcheck_model_all(clk_hz, mode, tmp_path):
    """The judge's controller passes R8 to R11 as well, in both profiles."""
    for profile in ("low", "high"):
        mk = model(profile)
        judge_stretch(mk, clk_hz, mode, tmp_path)
        judge_timeout(mk, clk_hz, mode, tmp_path)
        judge_nack(mk, clk_hz, mode, tmp_path)
        judge_other(mk, clk_hz, mode, tmp_path)
    if (clk_hz, mode) == (pj.CLOCKS[0], "fast"):
        judge_long(model("low"), clk_hz, mode, tmp_path)


# fault of the judge's controller -> (the check that must fail, words its message must hold)
FAULTS = {
    "slow": ("timing", "R1:"),
    "low": ("timing", "R2: SCL low"),
    "hold0": ("timing", "R4:"),
    "su_sta": ("timing", "tSU;STA"),
    "su_sto": ("timing", "tSU;STO"),
    "buf": ("timing", "tBUF"),
    "drive_high": ("timing", "R6:"),
    "lsb_first": ("decodes", "R7:"),
    "ack_all": ("decodes", "R7:"),
    "sample_late": ("decodes", "R7:"),
    "sample_early": ("decodes", "R7:"),
    "no_wait": ("stretch", "R8 stretch:"),
    "high_from_release": ("stretch", "R2: SCL high"),
    "tmo_short": ("timeout", "R9:"),
    "tmo_early": ("timeout", "before the timeout"),
    "tmo_late": ("timeout", "R9:"),
    "no_drain": ("timeout", "R9"),
    "tmo_hold": ("timeout", "still drives SDA"),
    "tmo_noff": ("timeout", "R9"),
    "status": ("nack", "R10 NACK: R7: the outbox holds"),
    "send_after_nack": ("nack", "R10 NACK:"),
    "no_drain_nack": ("nack", "R10 NACK:"),
    "junk": ("other", "R11 other bytes:"),
    "junk_stop": ("other", "R11 other bytes:"),
    "write0": ("other", "R11 other bytes:"),
}


@pj.need_sigrok()
@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_i2c_master_selfcheck_faults(fault, tmp_path):
    """A controller with one fault fails the check that covers it, with the
    rule named in the message (Fast-mode at 60 MHz; the timeouts in
    Standard-mode at 50 MHz)."""
    check, words = FAULTS[fault]
    mk = model("low", fault)
    clk_hz, mode = (pj.CLOCKS[1], "std") if check == "timeout" else (pj.CLOCKS[0], "fast")
    with pytest.raises(AssertionError) as e:
        if check == "timing":
            judge_timing(mk, clk_hz, mode)
        else:
            {"decodes": judge_decodes, "stretch": judge_stretch, "timeout": judge_timeout,
             "nack": judge_nack, "other": judge_other}[check](mk, clk_hz, mode, tmp_path)
    assert words in str(e.value), "the fault '%s' fails %s without '%s':\n%s" % (
        fault, check, words, str(e.value)[:600])


STUB = """        .equ CLK_HZ, 60000000
        .equ I2C_HZ, %d
        .equ I2C_TMO_PERIOD, CLK_HZ/1000
        .equ I2C_TMO_TICKS, %d
%s        halt
"""
STUB_LATE = """        ldi r0, 4
        sett r0
loop:   nop
        nop
        nop
        nop
        waitd 1 %s
        bra loop
"""


def test_i2c_master_selfcheck_fits(tmp_path):
    """The fits check on stubs (the load options and a halt): the right
    one passes; a wrong default rate, a timeout that is not 25 ms, a program
    that reaches word 0x90, and a LATE line, waived or not, each fail."""
    def stub(name, hz=100000, ticks=25, body=""):
        p = tmp_path / name
        p.write_text(STUB % (hz, ticks, body))
        return str(p)

    for clk_hz, mode in PARAMS:
        judge_fits(stub("good.s"), clk_hz, mode)
    for name, kw, words in (
            ("rate.s", dict(hz=400000), "I2C_HZ"),
            ("tmo.s", dict(ticks=20), "25 ms"),
            ("long.s", dict(body="        .org 0x90\n"), "0x90"),
            ("late.s", dict(body=STUB_LATE % ""), "LATE"),
            ("waived.s", dict(body=STUB_LATE % "; timing: late on purpose"), "LATE")):
        with pytest.raises(AssertionError) as e:
            judge_fits(stub(name, **kw), pj.CLOCKS[0], "std")
        assert words in str(e.value), "%s: %s" % (name, str(e.value)[:300])


@pj.need_sigrok()
def test_i2c_master_selfcheck_null(tmp_path):
    """A firmware that is only `halt` fails the decode check (and the
    others that need a bus)."""
    with pytest.raises(AssertionError) as e:
        judge_decodes(null_rig, pj.CLOCKS[0], "fast", tmp_path)
    assert "R7:" in str(e.value)
    with pytest.raises(AssertionError):
        judge_timing(null_rig, pj.CLOCKS[0], "fast")
    with pytest.raises(AssertionError):
        _rtl_run(null_path())


# ---------------------------------------------------------------- the RTL case

def _rtl_script():
    s = Script()
    s.start()
    s.write([0x2A << 1, 0x4B, 0xA5])
    s.start()
    s.write([0x2A << 1 | 1])
    s.read([0x3C, 0xE1])
    s.stop()
    return s


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: Fast-mode, a write of two
    bytes, a repeated START, a read of two bytes, a STOP, in 100 clock
    periods and 1000 cycles. `check` reads the pads only: the content (R7)
    and R1 to R6 as far as the pads show them (every SDA change is held to
    R3 and R4, the target's too; the target changes SDA 300 ns after SCL
    falls)."""
    mode = "fast"
    s = _rtl_script()
    bus = Bus(clk_hz, mode, s.acks, s.reads, tvd=[need(300, clk_hz)], record=False)

    def check(rig):
        scl, sda = rig.edges(SCL), rig.edges(SDA)
        t_end = max(scl[-1][0], sda[-1][0]) + rig.cycles(10_000)
        rec = Rec(rig.clk_hz, mode, scl, sda, t_end, core_hz=clk_hz)
        got = event_texts(bus_events(scl, sda, t_end))
        assert got == s.texts, "R7: the bus does not carry what was sent: " + diff(s.texts, got)
        if pj.sigrok_ready():
            with tempfile.TemporaryDirectory() as d:
                st, warn = sigrok_texts(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
            assert not warn, warn[:3]
            assert st == s.texts, "R7: sigrok's i2c decoder does not read what was sent: " + diff(s.texts, st)
        pr, meas = timing(rec)
        assert not all_of(pr), "\n".join(all_of(pr)[:8])
        return numbers(rec, meas, "i2c_master RTL case, Fast-mode:")

    return dict(fw=FW, clk_hz=clk_hz, symbols={"I2C_HZ": 400_000}, inbox=list(s.inbox), models=[bus],
                cycles=100 * even_period(clk_hz, MODES[mode]["hz"]) + 1000, pins=dict(PINS), check=check)


def _rtl_run(path):
    case = rtl_case()
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    text = case["check"](rig)
    assert rig.out[0] == _rtl_script().out, "the outbox holds %s" % rig.out[0]
    return text


def test_i2c_master_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    path = pj.fw_path(case["fw"])
    if not os.path.exists(path):
        pytest.fail("the firmware %s is not in %s" % (FW, os.path.dirname(path)), pytrace=False)
    print(_rtl_run(path))


def test_i2c_master_selfcheck_rtl_case():
    """rtl_case()'s check on the judge's own controller: it passes, and a
    controller with a fault fails it."""
    for fault, passes in ((None, True), ("fast", False), ("lsb_first", False), ("hd_sta", False)):
        case = rtl_case()
        rig = ModelRig(case["clk_hz"], "fast", fault=fault)
        rig.host_gap = 0
        rig.send(case["inbox"])
        for f in case["models"]:
            rig.add(f)
        rig.run(cycles=case["cycles"])
        if passes:
            case["check"](rig)
            assert rig.out[0] == _rtl_script().out
        else:
            with pytest.raises(AssertionError):
                case["check"](rig)
