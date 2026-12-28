"""Hidden judge for R2-13 gpib: Keyer as an IEEE 488 (GPIB) device, a talker and
listener with service request, serial poll, device clear and device trigger
(SH1 AH1 T6 L4 SR1 RL0 PP0 DC1 DT1 C0). Facts: facts.md (KR13.n), sheet: TASK.md.

The judge plays the rest of the bus on the pins: the controller in charge, a
second device that accepts every command and sometimes listens or talks, and
the transceivers between the chip and the bus (direction from the chip's TE).

What is recorded is the chip's pads. The receivers show the bus on ui3..ui7
all the time and the DIO lines on uio0..7 whenever TE is 0, so the whole bus
is in the recording. `transfers()` reads the three-wire handshake from those
edges alone, `content()` follows the addressing commands it finds there, and
`faults()` measures the source's limits on the same edges. No sigrok decoder
reads this protocol.

- fits: 60 and 50 MHz, at most 512 words, keyerasm --check-timing clean;
- decodes: what the wire carries is what the host and the controller sent, and
  the outbox holds what the wire carried to the device;
- timing: the source's limits and handshake rules on the edges;
- errors: no listener on the bus, interface clear;
- broken: an edited recording decodes to something else or shows a fault;
- self-checks: the judge's own device passes at the limits, 27 wrong devices
  and the null firmware fail.
"""

import bisect
import collections
import functools
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, ".."), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import proto_judge as pj  # noqa: E402

FW = "round2/gpib.s"

# The pads. DIO1..DIO8 are uio0..uio7.
ATN, IFC, DAV, NRFD, NDAC = 11, 12, 13, 14, 15           # ui3..ui7: bus level, low = true
O_DAV, O_NRFD, O_NDAC, O_EOI, O_SRQ, O_TE = 18, 19, 20, 21, 22, 23    # uo2..uo7: 1 = true
PINS = dict(ATN=ATN, IFC=IFC, DAV=DAV, NRFD=NRFD, NDAC=NDAC, oDAV=O_DAV, oNRFD=O_NRFD,
            oNDAC=O_NDAC, oEOI=O_EOI, oSRQ=O_SRQ, TE=O_TE, **{"D%d" % i: i for i in range(8)})
DNAMES = ["D%d" % i for i in range(8)]

# Limits. The first three are the source's, the others are the judge's own
# patience, stated in TASK.md as such.
T_ATN = 200e-9          # KR13.20: response to ATN, at most
T1 = 2e-6               # KR13.19: data settling before DAV, at least
T_IFC = 100e-6          # KR13.21: response to IFC, less than
T_OFF = 5e-6            # handshake lines released (or TE dropped) after ATN goes false
T_STEP = 100e-6         # any step of a handshake the device owes, and SRQ after a record
T_FIGHT = 200e-9        # uio pins driven while TE is 0

# Commands (KR13.12..16): the seven low bits; DIO8 is "don't care".
GTL, SDC, PPC, GET, TCT = 0x01, 0x04, 0x05, 0x08, 0x09
LLO, DCL, PPU, SPE, SPD = 0x11, 0x14, 0x15, 0x18, 0x19
LAG, TAG, SCG, UNL, UNT = 0x20, 0x40, 0x60, 0x3F, 0x5F

# Host records and events (TASK.md).
R_DATA, R_STATUS = 1, 2
E_DATA, E_CMD, E_POLL = 1, 2, 3


def record(msg):
    return [R_DATA, len(msg)] + list(msg)


# ------------------------------------------------------------- the bus model

class BusError(Exception):
    pass


class Bus:
    """The transceivers, the wired-AND bus, the controller in charge (a
    script: a generator that yields a number of cycles or a condition) and a
    second device. Call it once a cycle with the rig."""

    def __init__(self, clk_hz, script, seed=1, step=T_STEP):
        self.clk = clk_hz
        self.rng = random.Random(seed)
        self.step = step
        self.rig = None
        # contributions, True = true = line low: controller c_, second device b_
        self.c_atn = self.c_ifc = self.c_dav = self.c_nrfd = self.c_ndac = False
        self.c_dio = 0
        self.b_nrfd = self.b_ndac = False
        self.b_on = True                    # the second device accepts commands
        self.b_listen = False               # ... and data
        self.b_fast = False
        self._b = "idle"
        self._bt = 0
        # the bus as it is this cycle, True = true
        self.dav = self.nrfd = self.ndac = self.eoi = self.srq = False
        self.dio = 0
        self.c = 0
        self.t_dav = 0                      # when DAV last went false
        self.t_atn = 0
        self.oe_log = [(0, 0)]              # (cycle label, uio_oe)
        self.done = False
        self.error = None
        self.data = []                      # what the controller read: (byte, end)
        self._wake = 0
        self._cond = None
        self._dead = None
        self._msg = ""
        self._gen = script(self)

    def cyc(self, seconds):
        return int(-(-seconds * self.clk // 1))         # rounded up

    def rnd(self, seconds):
        """A random wait: none at all, or up to `seconds`."""
        return 0 if self.rng.random() < 0.3 else self.rng.randrange(self.cyc(seconds) + 1)

    # -- one cycle
    def __call__(self, rig):
        self.rig = rig
        self.c = c = rig.cycle
        if c == 0:                          # before the firmware runs
            for p in (ATN, IFC, DAV, NRFD, NDAC):
                rig.set_ext(p, 1)
            for p in range(8):
                rig.set_ext(p, 1)
            return
        m = rig.m
        pad = m.pad()
        uo = pad >> 16
        te = uo & 0x80
        oe = m.uio_oe
        if oe != self.oe_log[-1][1]:
            self.oe_log.append((c, oe))
        self._second(c)
        if not self.done:
            self._script(c)
        dev = (not te)
        dav = self.c_dav or bool(te and uo & 0x04)
        if self.dav and not dav:
            self.t_dav = c
        self.dav = dav
        self.nrfd = self.c_nrfd or self.b_nrfd or bool(dev and uo & 0x08)
        self.ndac = self.c_ndac or self.b_ndac or bool(dev and uo & 0x10)
        self.eoi = bool(te and uo & 0x20 and not self.c_atn)
        self.srq = bool(uo & 0x40)
        if te:
            self.dio = self.c_dio | (~pad & 0xFF)
            m.ext_uio = 0xFF                # the receivers are off
        else:
            self.dio = self.c_dio
            m.ext_uio = ~self.c_dio & 0xFF
        m.ext_ui = ((m.ext_ui & 0x07) | (0 if self.c_atn else 0x08) | (0 if self.c_ifc else 0x10)
                    | (0 if dav else 0x20) | (0 if self.nrfd else 0x40) | (0 if self.ndac else 0x80))

    def _second(self, c):
        """The second device's acceptor handshake (KR13.8, table 3-3)."""
        if not (self.b_on and self.c_atn) and not self.b_listen:
            self.b_nrfd = self.b_ndac = False
            self._b = "idle"
            return
        s = self._b
        if s == "idle":
            self.b_nrfd = self.b_ndac = True
            self._b, self._bt = "anrs", c + self._bwait()
        elif s == "anrs":
            if not self.dav and c >= self._bt:
                self.b_nrfd = False
                self._b = "acrs"
        elif s == "acrs":
            if self.dav:
                self.b_nrfd = True
                self._b, self._bt = "acds", c + self._bwait()
        elif s == "acds":
            if c >= self._bt:
                self.b_ndac = False
                self._b = "awns"
        elif not self.dav:
            self.b_ndac = True
            self._b, self._bt = "anrs", c + self._bwait()

    def _bwait(self):
        return 0 if self.b_fast else self.rnd(4e-6)

    def _script(self, c):
        if self._cond is not None:
            if not self._cond():
                if c >= self._dead:
                    self._stop("%s (waited %.0f us)" % (self._msg, (c - self._wake) * 1e6 / self.clk))
                return
        elif c < self._wake:
            return
        try:
            y = next(self._gen)
        except StopIteration:
            self.done = True
            return
        except BusError as e:
            self._stop(str(e))
            return
        if isinstance(y, tuple):
            self._cond, self._msg, limit = y
            self._wake, self._dead = c, c + self.cyc(limit or self.step)
        else:
            self._cond, self._wake = None, c + max(1, y)

    def _stop(self, msg):
        self.error = "at %.1f us: %s" % (self.c * 1e6 / self.clk, msg)
        self.done = True

    # -- what the script is made of
    def us(self, us):
        yield self.cyc(us * 1e-6)

    def atn_on(self):
        """Take control synchronously: ATN true 2 us or more after DAV went
        false and 10 us or more after ATN did."""
        need = max(self.t_dav + self.cyc(2e-6), self.t_atn + self.cyc(10e-6)) - self.c
        yield max(1, need) + self.rnd(3e-6)
        self.b_fast = self.rng.random() < 0.3
        self.c_atn = True
        self.b_listen = False
        self.t_atn = self.c
        yield self.cyc(0.5e-6)              # KR13.22, T7: listeners see ATN
        self.c_nrfd = self.c_ndac = False

    def atn_off(self, listen=False, second=False):
        """Go to standby, as a listener or not; ATN false 2 us or more after DAV."""
        yield max(1, self.t_dav + self.cyc(2e-6) - self.c) + self.rnd(3e-6)
        if listen:
            self.c_nrfd = self.c_ndac = True
        self.b_listen = second
        self.c_atn = False
        self.t_atn = self.c

    def source(self, value):
        """One byte from a source other than the device, at the settling limit
        or slower. The lines carry something else until then and right after."""
        self.c_dio = self.rng.randrange(256)
        yield 1 + self.rnd(2e-6)
        self.c_dio = value & 0xFF
        yield self.cyc(T1) + self.rnd(3e-6)
        yield (lambda: not self.nrfd, "NRFD stays true: the device is not ready for byte 0x%02x "
               "(ATN %s)" % (value, "true" if self.c_atn else "false"), None)
        if not self.ndac:
            raise BusError("NRFD and NDAC are both false: no acceptor for byte 0x%02x (ATN %s)"
                           % (value, "true" if self.c_atn else "false"))
        self.c_dav = True
        yield (lambda: not self.ndac, "NDAC stays true: byte 0x%02x is not accepted (ATN %s)"
               % (value, "true" if self.c_atn else "false"), None)
        yield 1 + self.rnd(1e-6)
        self.c_dav = False
        yield 1
        self.c_dio = self.rng.randrange(256)

    def cmd(self, *codes):
        """Interface messages, DIO8 random (KR13.12)."""
        for b in codes:
            yield from self.source(b | (0x80 if self.rng.random() < 0.5 else 0))
        self.c_dio = 0

    def say(self, data):
        """Data from the controller or another talker to the listeners, 5 us
        or more after ATN went false."""
        yield self.cyc(5e-6) + self.rnd(4e-6)
        for b in data:
            yield from self.source(b)
        self.c_dio = 0

    def read(self, count=None, first=None):
        """Listen: accept `count` bytes, or up to END. NRFD stays true after
        the last one, so the talker cannot start another."""
        n = 0
        while True:
            yield 1 + self.rnd(6e-6)
            self.c_nrfd = False
            yield (lambda: self.dav, "the device does not send (DAV stays false)", first)
            first = None
            self.c_nrfd = True
            yield 1 + self.rnd(4e-6)
            byte, end = self.dio, self.eoi
            self.data.append((byte, end))
            self.c_ndac = False
            yield (lambda: not self.dav, "DAV stays true after the byte is accepted", None)
            self.c_ndac = True
            n += 1
            if n == count or (count is None and end):
                return
            if n > 400:
                raise BusError("400 bytes and no END")

    def ifc(self):
        """Interface clear for 100 us or more (KR13.21, T8)."""
        self.c_ifc = True
        yield self.cyc(120e-6)
        self.c_ifc = False
        self.c_nrfd = self.c_ndac = False
        self.b_listen = False
        yield self.cyc(5e-6)

    def want_srq(self, on, what):
        yield (lambda: self.srq == on, "SRQ is not %s %s" % ("true" if on else "false", what), None)


# ------------------------------------------------------------- the decoder

class Rec:
    """Edge lists by name with lookup: level at a cycle, changes in a span."""

    def __init__(self, edges, clk_hz, t_end):
        self.e, self.clk, self.end = edges, clk_hz, t_end
        self.t = {n: [c for c, _ in v] for n, v in edges.items()}

    def at(self, n, c):
        i = bisect.bisect_right(self.t[n], c) - 1
        return self.e[n][max(i, 0)][1]

    def goes(self, n, level):
        """Cycles at which n changes to level."""
        return [c for c, v in self.e[n][1:] if v == level]

    def next(self, n, level, c):
        """The first cycle >= c at which n is at level (or the end)."""
        if self.at(n, c) == level:
            return c
        i = bisect.bisect_right(self.t[n], c)
        while i < len(self.e[n]):
            if self.e[n][i][1] == level:
                return self.e[n][i][0]
            i += 1
        return self.end

    def last(self, names, c):
        """The last change of any of names at or before cycle c."""
        return max(self.e[n][max(bisect.bisect_right(self.t[n], c) - 1, 0)][0] for n in names)

    def spans(self, n, level):
        out, start = [], None
        for c, v in self.e[n]:
            if v == level and start is None:
                start = c
            elif v != level and start is not None:
                out.append((start, c))
                start = None
        if start is not None:
            out.append((start, self.end))
        return out

    def first(self, names, pred, a, b):
        """The first cycle in [a, b) at which pred(levels) holds, or None."""
        if a >= b:
            return None
        pts = {a}
        for n in names:
            i = bisect.bisect_right(self.t[n], a)
            while i < len(self.t[n]) and self.t[n][i] < b:
                pts.add(self.t[n][i])
                i += 1
        for c in sorted(pts):
            if pred(*(self.at(n, c) for n in names)):
                return c
        return None

    def byte(self, c):
        """DIO8..DIO1 at cycle c; a low line is a 1 (KR13.3)."""
        return sum((1 - self.at(n, c)) << i for i, n in enumerate(DNAMES))

    def us(self, c):
        return "%.2f us" % (c * 1e6 / self.clk)


Xfer = collections.namedtuple("Xfer", "at acc atn own byte end")


def transfers(r):
    """Every byte of the bus: DAV goes true, NDAC goes false while DAV is
    true. own: the device drove DAV. A DAV pulse that nobody accepts is
    returned with acc = None."""
    out = []
    for a, b in r.spans("DAV", 0):
        acc = r.next("NDAC", 1, a)
        own = bool(r.at("TE", a - 1) and r.at("oDAV", a - 1))
        if acc >= b:
            out.append(Xfer(a, None, not r.at("ATN", a), own, None, False))
            continue
        mid = (a + acc) // 2
        atn = not r.at("ATN", a)
        end = bool(own and not atn and r.at("oEOI", mid))
        out.append(Xfer(a, acc, atn, own, r.byte(mid), end))
    return out


class State:
    """T6 and L4 addressing with serial poll mode (KR13.10, KR13.11)."""

    def __init__(self, addr):
        self.addr, self.tads, self.lads, self.spms = addr, False, False, False

    def clear(self):
        self.tads = self.lads = self.spms = False

    def command(self, b):
        """Act on a command; returns the code when it is one the device
        reports (device clear or trigger)."""
        b &= 0x7F
        if b == LAG | self.addr:
            self.lads, self.tads = True, False
        elif b == UNL:
            self.lads = False
        elif b == TAG | self.addr:
            self.tads, self.lads = True, False
        elif b & 0x60 == TAG:
            self.tads = False
        elif b == SPE:
            self.spms = True
        elif b == SPD:
            self.spms = False
        elif b == DCL or (b in (SDC, GET) and self.lads):
            return b
        return None


Content = collections.namedtuple("Content", "commands other sent status events phases lost")


def content(r, addr):
    """The bus traffic by meaning, from the edges alone. `events` is what the
    outbox must hold; `phases` lists each span with ATN false: (start, end,
    tads, lads, spms, IFC start or None)."""
    st = State(addr)
    ev = [(x.at, 0, x) for x in transfers(r)]
    ev += [(c, 1, None) for c in r.goes("IFC", 0)]
    hi = r.spans("ATN", 1)
    ev += [(a, 2, (a, b)) for a, b in hi]
    cmds, other, sent, status, events, phases, lost = [], [], [], [], [], [], []
    for at, kind, x in sorted(ev, key=lambda e: e[:2]):
        if kind == 1:
            st.clear()
        elif kind == 2:
            ifc = [c for c in r.goes("IFC", 0) if x[0] <= c < x[1]]
            phases.append((x[0], x[1], st.tads, st.lads, st.spms, ifc[0] if ifc else None))
        elif x.acc is None:
            lost.append(x)
        elif x.atn:
            cmds.append(x.byte & 0x7F)
            e = st.command(x.byte)
            if e is not None:
                events += [E_CMD, e]
        elif x.own and st.spms:
            status.append((x.byte, x.end))
            events += [E_POLL, x.byte]
        elif x.own:
            sent.append((x.byte, x.end))
        else:
            other.append(x.byte)
            if st.lads:
                events += [E_DATA, x.byte]
    return Content(cmds, other, sent, status, events, phases, lost)


# ------------------------------------------------------------- the limits

def faults(r, addr, oe_log=None):
    """Every breach of the source's limits and handshake order, measured on
    the edges. `oe_log` adds the check of the uio pins' direction."""
    out = []

    def bad(c, text):
        out.append("%s: %s" % (r.us(c), text))

    cyc = lambda s: int(s * r.clk + 1e-6)               # noqa: E731, rounded down
    off = cyc(T_OFF)
    con = content(r, addr)
    # A ui pad changes at the start of the cycle before its label, an output at
    # its label: a response labelled n later took n + 1 cycles.
    lim_atn, lim_ifc = cyc(T_ATN) - 1, cyc(T_IFC) - 1

    def handshake(a, b, what):
        """The acceptor handshake's order in [a, b) (KR13.8)."""
        c = r.first(("oNRFD", "oNDAC"), lambda n, d: not n and not d, a, b)
        if c is not None:
            bad(c, "NRFD and NDAC both false from the device %s" % what)
        for n, lv, dav, text in (("oNDAC", 0, 0, "NDAC released with DAV false"),
                                 ("oNDAC", 1, 1, "NDAC true again before DAV went false"),
                                 ("oNRFD", 0, 1, "ready for data before DAV went false")):
            for c in r.goes(n, lv):
                if a < c < b and r.at("DAV", c) != dav:
                    bad(c, "%s %s" % (text, what))

    for a, b in r.spans("ATN", 0):
        t = a + lim_atn
        if t >= b:
            continue
        if r.at("TE", t):
            bad(t, "TE still 1, %.0f ns after ATN" % (T_ATN * 1e9))
        if not r.at("oNDAC", t):
            bad(t, "NDAC not true %.0f ns after ATN" % (T_ATN * 1e9))
        c = r.first(("TE",), lambda te: te, t, b)
        if c is not None:
            bad(c, "TE is 1 while ATN is true")
        handshake(t, b, "while ATN is true")

    for a, b, tads, lads, spms, ifc in con.phases:
        stop = b if ifc is None else ifc
        if lads:
            handshake(a, stop, "while it is a listener")
        quiet = [] if lads else [(a + (off if a else 0), b)]
        if ifc is not None:
            quiet.append((ifc + lim_ifc, b))
        for qa, qb in quiet:
            c = r.first(("TE", "oNRFD", "oNDAC"), lambda te, n, d: not te and (n or d), qa, qb)
            if c is not None:
                bad(c, "the device holds NRFD or NDAC and is not a listener")
        c = None if tads else r.first(("TE",), lambda te: te, a, b)
        if c is None and ifc is not None:
            c = r.first(("TE",), lambda te: te, ifc + lim_ifc, b)
        if c is not None:
            bad(c, "TE is 1 and the device is not the talker")
        # service request (KR13.17): SRQ stays true until the poll and is
        # false when the status byte is valid
        polls = [x for x in transfers_in(r, a, b) if x.own] if tads and spms else []
        for x in polls[:1]:
            rqs = bool(x.byte is not None and x.byte & 0x40)
            if bool(r.at("oSRQ", a)) != rqs:
                bad(x.at, "status byte 0x%02x with SRQ %s before the poll"
                    % (x.byte or 0, "true" if not rqs else "false"))
            if r.at("oSRQ", x.at):
                bad(x.at, "SRQ still true with the status byte")

    # source handshake (KR13.9): every DAV the device puts on the bus
    lines = DNAMES + ["oEOI", "TE"]
    for y in r.goes("oDAV", 1):
        if not r.at("TE", y):
            continue
        if not r.at("NRFD", y):
            bad(y, "DAV true with NRFD true")
        if r.at("NDAC", y):
            bad(y, "DAV true with NDAC false: no listener is on the bus")
        settle = y - r.last(lines, y)
        if settle < T1 * r.clk - 1e-6:
            bad(y, "DAV %.0f ns after the data (T1 is %.0f ns)" % (settle * 1e9 / r.clk, T1 * 1e9))
        acc = r.next("NDAC", 1, y + 1)
        stop = min(acc, r.next("ATN", 0, y), r.next("IFC", 0, y))
        c = r.first(lines + ["oDAV"], lambda *v, w=tuple(r.at(n, y) for n in lines): v != w + (1,),
                    y, stop)
        if c is not None:
            bad(c, "DAV, DIO, EOI or TE changed before the byte was accepted")
    for x in con.lost:
        bad(x.at, "DAV pulse with no byte accepted")

    if oe_log is not None:
        fight = cyc(T_FIGHT)
        oe = Rec({"oe": oe_log, "TE": r.e["TE"], "oDAV": r.e["oDAV"]}, r.clk, r.end)
        start = None
        for c in sorted(set(oe.t["oe"]) | set(oe.t["TE"]) | {r.end}):
            on = c < r.end and oe.at("oe", c) and not oe.at("TE", c)
            if on and start is None:
                start = c
            elif not on and start is not None:
                if c - start > fight:
                    bad(start, "uio pins driven for %.0f ns while TE is 0" % ((c - start) * 1e9 / r.clk))
                start = None
        for y in r.goes("oDAV", 1):
            if r.at("TE", y) and oe.at("oe", y) != 0xFF:
                bad(y, "DAV true with DIO pins not driven (uio_oe 0x%02x)" % oe.at("oe", y))
    return out


def transfers_in(r, a, b):
    return [x for x in _transfers_cached(r) if a <= x.at < b]


def _transfers_cached(r):
    if not hasattr(r, "_x"):
        r._x = transfers(r)
    return r._x


# ------------------------------------------------------------- the scenarios

class Plan:
    """What a scenario sends, filled in as its script runs."""

    def __init__(self, name, clk_hz):
        self.rng = random.Random("%s %d" % (name, 13))
        self.clk = clk_hz
        self.addr = self.rng.randrange(31)
        self.others = [a for a in range(31) if a != self.addr]
        self.sent, self.status, self.events = [], [], []     # what must be seen
        self.commands, self.other = [], []
        self.bus = None
        self.gap = pj.HOST_GAP
        self.stall = None                                     # (from, to) in us: outbox not read

    @property
    def mla(self):
        return LAG | self.addr

    @property
    def mta(self):
        return TAG | self.addr

    def far(self):
        return self.rng.choice(self.others)

    def data(self, n):
        return [self.rng.randrange(256) for _ in range(n)]

    # the host
    def host(self, data):
        self.bus.rig.send(data)

    def message(self, n):
        """Queue a talk message of n bytes at the host."""
        m = self.data(n)
        self.host(record(m))
        self.sent += [(b, i == n - 1) for i, b in enumerate(m)]
        return m

    # the bus: each command session chooses whether the second device is there
    def session(self, *codes, listen=False, second=False, alone=None):
        b = self.bus
        if not b.c_atn:
            b.b_on = not (self.rng.random() < 0.4 if alone is None else alone)
            yield from b.atn_on()
        self.commands += list(codes)
        yield from b.cmd(*codes)
        yield from b.atn_off(listen, second)

    def heard(self, data, mine):
        yield from self.bus.say(data)
        self.other += data
        if mine:
            for v in data:
                self.events += [E_DATA, v]

    def poll(self, status, codes=None):
        """A serial poll of this device; one status byte (KR13.18)."""
        yield from self.session(UNL, SPE, self.mta, listen=True)
        yield from self.bus.read(1)
        self.status.append((status, False))
        self.events += [E_POLL, status]
        yield from self.session(*(codes or (SPD, UNT)))

    def start(self):
        """The host's address byte, 200 us for the firmware to start, then
        the system controller's interface clear."""
        self.host([self.addr])
        yield from self.bus.us(200)


def s_listen(p, b):
    """The device as a listener: lengths 1 to 128, every byte value, DIO8
    random in commands, other listeners, commands it must ignore."""
    yield from p.start()
    yield from b.ifc()
    for n in (1, 2, 17):
        yield from p.session(UNL, TAG | p.far(), p.mla, second=n == 2)
        yield from p.heard(p.data(n), True)
    yield from p.session(UNL, LAG | p.far(), p.mla, LAG | p.far(), LLO, PPC, SCG | 0x05, PPU,
                         SCG | p.addr, GTL, TCT, second=True)
    every = list(range(256))
    p.rng.shuffle(every)
    yield from p.heard(every[:128], True)
    yield from p.session(LLO)                        # still a listener afterwards
    yield from p.heard(every[128:], True)
    yield from p.session(UNL, UNT)
    yield from b.us(20)


def s_talk(p, b):
    """The device as a talker: lengths 1 to 255, END on the last byte, slow
    and several listeners, control taken in mid message, no data yet."""
    yield from p.start()
    yield from b.ifc()
    for n, second in ((1, False), (2, True), (40, True)):
        m = p.message(n)
        yield from p.session(UNL, p.mta, LAG | p.far(), listen=True, second=second)
        yield from b.read(None, first=2 * T_STEP)
        assert len(m) == n
    # taken in mid message; still the talker, then readdressed: no byte lost
    p.message(30)
    yield from p.session(UNT, UNL, p.mta, listen=True)
    yield from b.read(7)
    yield from p.session(UNL, LLO, listen=True)
    yield from b.read(1)
    yield from p.session(UNT, TAG | p.far(), p.mta, listen=True, second=True)
    yield from b.read(None)
    # addressed before the host has anything to say
    yield from p.session(UNL, p.mta, listen=True)
    yield from b.us(60)
    p.message(3)
    yield from b.read(None, first=2 * T_STEP)
    # two messages at once
    p.message(255)
    p.message(4)
    yield from b.read(None, first=2 * T_STEP)
    yield from b.read(None, first=2 * T_STEP)
    yield from p.session(UNL, UNT)
    yield from b.us(20)


def s_address(p, b):
    """Who the traffic is for: MTA ends listening, MLA ends talking, another
    talk address ends talking, UNL and UNT, data between other devices."""
    yield from p.start()
    yield from b.ifc()
    yield from p.session(UNL, TAG | p.far(), LAG | p.far(), second=True)
    yield from p.heard(p.data(5), False)
    for a in (p.addr ^ 1, p.addr ^ 16, p.addr ^ 4):
        if a < 31:
            yield from p.session(UNL, LAG | a, second=True)
            yield from p.heard(p.data(2), False)
    p.message(6)
    yield from p.session(UNL, p.mta, LAG | p.far(), listen=True)
    yield from b.read(2)
    yield from p.session(p.mla)                      # a listener now, no longer the talker
    yield from p.heard(p.data(3), True)
    yield from p.session(UNL, LAG | p.far(), second=True)     # now neither
    yield from p.heard(p.data(2), False)
    yield from p.session(p.mla)
    yield from p.heard(p.data(1), True)
    yield from p.session(p.mta, listen=True)         # and back
    yield from b.read(1)
    yield from p.session(TAG | p.far(), second=True)          # another talker
    yield from p.heard(p.data(4), False)
    yield from p.session(p.mla, p.mta, UNL, listen=True)
    yield from b.read(1)
    yield from p.session(UNT, LAG | p.far(), second=True)
    yield from p.heard(p.data(3), False)
    yield from p.session(p.mla, UNT)                 # UNT does not end listening
    yield from p.heard(p.data(2), True)
    yield from p.session(UNL, LAG | p.far(), second=True)
    yield from p.heard(p.data(2), False)
    # device clear and trigger: DCL always, SDC and GET only as a listener
    yield from p.session(DCL, SDC, GET)
    p.events += [E_CMD, DCL]
    yield from p.session(p.mla, SDC, GET, DCL, LLO, SCG | 0x04, SCG | 0x14)
    p.events += [E_CMD, SDC, E_CMD, GET, E_CMD, DCL]
    yield from p.heard(p.data(2), True)
    yield from p.session(UNL, p.mta, SDC, GET, listen=True)
    yield from b.read(None)
    yield from p.session(UNT)
    yield from b.us(20)


def s_poll(p, b):
    """Service request and serial poll, alone and in the middle of a talk
    message; a request withdrawn; a request queued behind a message."""
    def st(rqs):
        return (p.rng.randrange(256) & 0xBF) | (0x40 if rqs else 0)

    yield from p.start()
    yield from b.ifc()
    s = st(True)
    p.host([R_STATUS, s])
    yield from b.want_srq(True, "after the request")
    yield from b.us(30)
    yield from p.session(UNL, TAG | p.far(), LAG | p.far(), second=True)
    yield from p.heard(p.data(2), False)             # not polled yet: SRQ stays
    if not b.srq:
        raise BusError("SRQ went false without a poll")
    yield from p.poll(s)
    yield from p.poll(s & 0xBF)                      # polled again: no request
    s = st(False)
    p.host([R_STATUS, s])
    yield from b.us(100)
    yield from p.poll(s)
    s = st(True)
    p.host([R_STATUS, s])
    yield from b.want_srq(True, "after the request")
    s = st(False)
    p.host([R_STATUS, s])
    yield from b.want_srq(False, "after the request is withdrawn")
    yield from p.poll(s)
    # polled with bytes of a message sent and more to come
    s = st(True)
    p.host([R_STATUS, s])
    p.message(20)
    yield from b.want_srq(True, "after the request")
    yield from p.session(UNL, p.mta, listen=True)
    yield from b.read(6)
    yield from p.poll(s, (SPD,))                     # still addressed: the message goes on
    b.c_nrfd = b.c_ndac = True                       # the controller stays a listener
    yield from b.read(None)
    # a request queued behind a message waits for its last byte
    m = p.message(3)
    s = st(True)
    p.host([R_STATUS, s])
    yield from b.read(len(m) - 1, first=2 * T_STEP)
    if b.srq:
        raise BusError("SRQ before the message queued ahead of it was sent")
    yield from b.read(None)
    yield from p.session(UNT)
    yield from b.want_srq(True, "after the message ahead of the request")
    yield from p.poll(s)
    yield from b.us(20)


def s_nolisten(p, b):
    """A talker with no listener: NRFD and NDAC both false. DAV must stay
    false (KR13.9, state SERS); the message goes out when a listener is there."""
    yield from p.start()
    yield from b.ifc()
    p.message(5)
    for _ in range(2):
        yield from p.session(UNL, p.mta)
        for _ in range(60):
            yield from b.us(1)
            if b.dav:
                raise BusError("DAV true with nobody listening")
    yield from p.session(listen=True)
    yield from b.read(None)
    yield from p.session(UNT)
    yield from b.us(20)


def s_ifc(p, b):
    """Interface clear: while talking, while listening, in serial poll mode,
    and with ATN true. The device is unaddressed and out of serial poll mode;
    its unsent byte, its request and its status are kept."""
    yield from p.start()
    yield from b.ifc()
    p.message(12)
    yield from p.session(UNL, p.mta, listen=True)
    yield from b.read(4)
    yield from b.us(10)
    yield from b.ifc()
    yield from p.session(LAG | p.far(), second=True)          # no talk address since: not the talker
    yield from p.heard(p.data(2), False)
    yield from p.session(p.mla)
    yield from p.heard(p.data(3), True)
    yield from b.us(5)
    yield from b.ifc()
    yield from p.session(TAG | p.far(), second=True)          # and not a listener
    yield from p.heard(p.data(3), False)
    # serial poll mode does not outlive IFC: the next bytes are data
    yield from p.session(UNL, SPE)
    yield from b.us(10)
    yield from b.ifc()
    yield from p.session(p.mta, listen=True)
    yield from b.read(3)
    # IFC with ATN true
    yield from b.atn_on()
    yield from b.ifc()
    yield from p.session(LLO, listen=True, second=True)
    yield from b.us(40)
    if b.dav:
        raise BusError("the device talks after IFC")
    yield from p.session(p.mta, listen=True)
    yield from b.read(None)
    yield from p.session(UNT)
    yield from b.us(20)


def s_slow(p, b):
    """A slow host: the outbox is not read for 1.5 ms, so the device holds
    NRFD or NDAC, and the inbox gets a byte every 40 us while it talks."""
    yield from p.start()
    yield from b.ifc()
    b.step = 2.5e-3
    yield from p.session(UNL, p.mla)
    yield from p.heard(p.data(40), True)
    yield from p.session(UNL)
    p.message(12)
    yield from p.session(p.mta, listen=True)
    yield from b.read(None)
    yield from p.session(UNT)
    yield from b.us(20)


SCENARIOS = dict(listen=s_listen, talk=s_talk, address=s_address, poll=s_poll,
                 nolisten=s_nolisten, ifc=s_ifc, slow=s_slow)
DECODES = ("listen", "talk", "address", "poll", "slow")
ERRORS = ("nolisten", "ifc")

Run = collections.namedtuple("Run", "rig rec plan bus")


def prepare(name, clk_hz):
    plan = Plan(name, clk_hz)
    if name == "slow":
        plan.gap = int(40e-6 * clk_hz)
        plan.stall = (300e-6 * clk_hz, 1800e-6 * clk_hz)
    bus = plan.bus = Bus(clk_hz, functools.partial(SCENARIOS[name], plan), seed=name)
    return plan, bus


def execute(rig, plan, bus):
    """Run to the end of the script plus 300 us. A failed script stops the run."""
    if plan.stall:
        pop = rig.m.host_outbox_pop
        lo, hi = plan.stall
        rig.m.host_outbox_pop = lambda tid: None if lo <= rig.cycle < hi else pop(tid)
    rig.add(bus)
    rig.run(until=lambda _: bus.done, limit=0.06 * rig.clk_hz)
    rig.run(cycles=300e-6 * rig.clk_hz)
    return Run(rig, recording(rig), plan, bus)


def recording(rig, edges=None):
    """The pads' edges by name; `edges` replaces some of them. The bus model
    first sets the ui pads in cycle 0, so a level that lasts only until then
    (label 0 to 1) is the recording's start, not the bus."""
    e = {n: rig.edges(p) for n, p in PINS.items()}
    for n in ("ATN", "IFC", "DAV", "NRFD", "NDAC"):
        if len(e[n]) > 1 and e[n][0][1] == 0 and e[n][1][0] <= 1:
            e[n] = [(0, 1)] + e[n][2:]
    e.update(edges or {})
    return Rec(e, rig.clk_hz, rig.cycle)


@functools.lru_cache(maxsize=None)
def run_fw(name, clk_hz):
    plan, bus = prepare(name, clk_hz)
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware to judge: %s does not exist" % path
    return execute(pj.Rig(path, clk_hz, host_gap=plan.gap, max_words=512), plan, bus)


def problems(run):
    """Everything wrong with the content of a run, first cause first."""
    out = []
    p = run.plan
    if run.bus.error:
        out.append("the controller gave up %s" % run.bus.error)
    elif not run.bus.done:
        out.append("the controller's script did not finish")
    c = content(run.rec, p.addr)
    for what, got, want in (("commands on the bus", c.commands, p.commands),
                            ("data from other talkers", c.other, p.other),
                            ("data from the device (byte, END)", c.sent, p.sent),
                            ("status bytes", c.status, p.status),
                            ("events on the wire", c.events, p.events),
                            ("outbox", run.rig.out[0], p.events)):
        if got != want:
            i = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
            out.append("%s: %d items, want %d; first difference at %d: got %s, want %s"
                       % (what, len(got), len(want), i, got[i:i + 4], want[i:i + 4]))
    if run.bus.data != p.sent_and_status():
        out.append("the controller read other bytes than were sent")
    if run.rig.out[1]:
        out.append("thread 1's outbox: %d bytes, want none" % len(run.rig.out[1]))
    return out


def _sent_and_status(self):
    """What the controller must have read, in bus order: the plan's status
    bytes and data interleave, so they are taken in the order read."""
    data, status, out = list(self.sent), list(self.status), []
    for x in self.bus.data:
        if data and x == data[0]:
            out.append(data.pop(0))
        elif status and x == status[0]:
            out.append(status.pop(0))
        else:
            return None
    return out if not data and not status else None


Plan.sent_and_status = _sent_and_status


# ------------------------------------------------------------- firmware tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_gpib_fits(clk_hz):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "no firmware to judge: %s does not exist" % path
    _, _, words = pj.assemble(path, clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    for word in ("LATE", "UNBOUNDED", "LIMIT"):
        assert word not in report, report


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", DECODES)
def test_gpib_decodes(name, clk_hz):
    p = problems(run_fw(name, clk_hz))
    assert not p, "\n".join(p)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", DECODES)
def test_gpib_timing(name, clk_hz):
    run = run_fw(name, clk_hz)
    assert content(run.rec, run.plan.addr).commands, "no traffic on the bus: nothing to measure"
    f = faults(run.rec, run.plan.addr, run.bus.oe_log)
    assert not f, "%d faults\n%s" % (len(f), "\n".join(f[:8]))
    assert run.bus.done and not run.bus.error, run.bus.error


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", ERRORS)
def test_gpib_errors(name, clk_hz):
    run = run_fw(name, clk_hz)
    p = problems(run)
    f = faults(run.rec, run.plan.addr, run.bus.oe_log)
    assert not p and not f, "\n".join(p + f[:8])


def broken_copies(run):
    """Edited recordings: (what, Rec, the fault that must appear, or None when
    the content must differ). Every edit is placed from the recording's own
    edges, so it is wrong whatever legal speed the device has."""
    r = run.rec
    own = [x for x in transfers(r) if x.own and x.acc]
    assert own, "the device sent nothing: no recording to break"
    x = own[len(own) // 2]
    e = r.e
    hold = r.next("DAV", 1, x.at)
    yield "a data line inverted for one byte", recording(run.rig, {
        "D3": pj.invert(e["D3"], x.at - 1, hold + 1)}), None
    yield "the byte's DAV pulse removed", recording(run.rig, {
        "DAV": pj.invert(e["DAV"], x.at, hold)}), None
    last = next(y for y in own if y.end)
    yield "END removed", recording(run.rig, {
        "oEOI": pj.invert(e["oEOI"], last.at - 1, r.next("DAV", 1, last.at) + 1)}), None
    edge, d = early_edge(r, own)
    yield "DAV 1.7 us after the data", recording(run.rig, {
        "oDAV": pj.invert(e["oDAV"], edge, d)}), "(T1 is"


def early_edge(r, own):
    """(edge, d): d is where the device made DAV true for a byte near the middle,
    edge is 1.7 us after the last change of DIO, EOI or TE before it. T1 has no
    upper limit and a byte equal to the one before changes no line, so the byte
    taken is one with DAV false all the way from edge to d. The first byte
    after TE rises always is."""
    for x in sorted(own, key=lambda y: abs(y.at - own[len(own) // 2].at)):
        d = r.last(["oDAV"], x.at)
        edge = min(r.last(DNAMES + ["oEOI", "TE"], d - 1) + int(0.85 * T1 * r.clk), d - 1)
        if r.last(["oDAV"], d - 1) < edge:
            return edge, d
    raise AssertionError("no byte with DAV false for 1.7 us after its data")


def test_gpib_broken():
    run = run_fw("talk", pj.CLOCKS[0])
    check_broken(run)


def check_broken(run):
    assert not problems(run), "the unedited recording is not right: %s" % problems(run)[0]
    good = content(run.rec, run.plan.addr)
    before = set(faults(run.rec, run.plan.addr))
    for what, rec, fault in broken_copies(run):
        c = content(rec, run.plan.addr)
        same = (c.sent, c.status, c.commands) == (good.sent, good.status, good.commands)
        if fault is None:
            assert not same, "%s: decodes to the same content" % what
        else:
            new = [t for t in faults(rec, run.plan.addr) if t not in before]
            assert any(fault in t for t in new), "%s: no fault seen" % what


# ------------------------------------------------------------- the judge's own device

class SimRig:
    """The Rig interface with a Python device in place of the firmware.
    `wrong` names what the device does wrong (one entry of MUTANTS), or is
    "limits": right, but as slow as TASK.md allows."""

    edges, vcd, ns, cycles = pj.Rig.edges, pj.Rig.vcd, pj.Rig.ns, pj.Rig.cycles
    level, set_ext, driven = pj.Rig.level, pj.Rig.set_ext, pj.Rig.driven
    add, run = pj.Rig.add, pj.Rig.run

    def __init__(self, clk_hz, gap, wrong=None, settle=T1):
        self.clk_hz, self.m, self.wrong, self.settle = clk_hz, self, wrong, settle
        self.ext_ui, self.ext_uio, self.uio_oe, self.uio_out, self.uo = 0, 0xFF, 0, 0, 0
        self.cycle = 0
        self.models, self.trace = [], [(0, self.pad())]
        self.out = {0: [], 1: []}
        self.feed, self.inbox, self.outbox = collections.deque(), collections.deque(), collections.deque()
        self.gap, self._push = gap, 0
        self.hist = [0xFFFF] * 3                        # the bus is idle before the run
        self._main, self._guard = self.main(), self.guard()

    def pad(self):
        uio = (self.uio_out & self.uio_oe) | (self.ext_uio & ~self.uio_oe & 0xFF)
        return uio | (self.ext_ui & 0xFF) << 8 | self.uo << 16

    def send(self, data, tid=0):
        self.feed.extend(data)

    def host_outbox_pop(self, tid):
        return self.outbox.popleft() if self.outbox and tid == 0 else None

    def step(self):
        if self.feed and self.cycle >= self._push and len(self.inbox) < 16:
            self.inbox.append(self.feed.popleft())
            self._push = self.cycle + self.gap
        for f in self.models:
            f(self)
        self.hist = [self.pad()] + self.hist[:2]        # seen two cycles late, as on the chip
        next(self._main)
        next(self._guard)
        self.cycle += 1
        b = self.m.host_outbox_pop(0)
        if b is not None:
            self.out[0].append(b)
        p = self.pad()
        if p != self.trace[-1][1]:
            self.trace.append((self.cycle, p))

    # pins
    def low(self, pin):
        return not (self.hist[2] >> pin) & 1

    def put(self, pin, v):
        self.uo = (self.uo & ~(1 << (pin - 16))) | (int(bool(v)) << (pin - 16))

    def guard(self):
        """ATN answered at the last cycle the limit allows."""
        late = 3 if self.wrong == "atn_late" else 0
        wait = int(T_ATN * self.clk_hz + 1e-6) - 1 - 2 + late
        while True:
            while not self.low(ATN):
                yield
            for _ in range(wait):
                yield
            self.put(O_TE, 0)
            if self.wrong != "no_ndac":
                self.put(O_NDAC, 1)
            yield
            if self.wrong == "fight":
                for _ in range(40):
                    yield
            self.uio_oe = 0
            while self.low(ATN):
                yield

    def lag(self):
        """Most of the time TASK.md gives a handshake step, while ATN is true."""
        for _ in range(int(0.8 * T_STEP * self.clk_hz)):
            if not self.low(ATN):
                return
            yield

    def push(self, *v):
        for b in v:
            while len(self.outbox) >= 16:
                yield
            self.outbox.append(b)

    def main(self):
        w = self.wrong
        t1 = -(-int(self.settle * self.clk_hz * 1000) // 1000)
        while not self.inbox:
            yield
        st = State(self.inbox.popleft())
        rec, left, hold, status = [], 0, None, 0
        while True:
            yield
            if self.low(IFC) and w != "ifc_deaf":
                if w in ("limits", "ifc_late") and not self.low(ATN):
                    for _ in range(int(T_IFC * self.clk_hz) - 5 + (120 if w == "ifc_late" else 0)):
                        yield
                keep = st.spms
                st.clear()
                st.spms = keep and w == "ifc_spms"
                if not self.low(ATN):
                    for p in (O_TE, O_DAV, O_NRFD, O_NDAC, O_EOI):
                        self.put(p, 0)
                    self.uio_oe = 0
                    while self.low(IFC) and not self.low(ATN):
                        yield
                    continue
            if self.low(ATN):
                for _ in range(14):                     # the guard has the lines first
                    yield
                self.put(O_DAV, 0)
                self.put(O_EOI, 0)
                ready = False
                while self.low(ATN):
                    if self.low(IFC):
                        st.clear()
                    self.put(O_NDAC, 1)
                    if ready:
                        self.put(O_NRFD, 0)
                    elif w == "limits":
                        self.put(O_NRFD, 1)
                        yield from self.lag()
                        ready = True
                        continue
                    ready = True
                    if not self.low(DAV):
                        yield
                        continue
                    b = ~self.hist[2] & (0xFF if w == "dio8" else 0x7F)
                    if w == "dio8" and b & 0x80:
                        b = 0x7F                        # takes it for no command at all
                    self.put(O_NRFD, 1)
                    yield
                    was = (st.tads, st.lads)
                    e = st.command(b)
                    if w == "talk_and_listen" and b == LAG | st.addr:
                        st.tads = was[0]
                    if w == "unl_deaf" and b == UNL:
                        st.lads = was[1]
                    if w == "sdc_always" and b == SDC:
                        e = SDC
                    if w == "scg_unlisten" and b >= SCG:
                        st.lads = False
                    if w == "srq_early" and st.tads and st.spms:
                        self.put(O_SRQ, 0)
                    if e:
                        yield from self.push(E_CMD, e)
                    self.put(O_NDAC, 0)
                    yield
                    while self.low(DAV):
                        yield
                    self.put(O_NDAC, 1)
                    ready = False
                    yield
                if not st.lads and w in ("limits", "off_late"):
                    for _ in range(int(T_OFF * self.clk_hz) - 5 + (60 if w == "off_late" else 0)):
                        yield
                continue
            if st.lads:
                self.put(O_NRFD, 0)
                if self.low(DAV):
                    self.put(O_NRFD, 1)
                    yield
                    b = ~self.hist[2] & (0x7F if w == "seven_bits" else 0xFF)
                    if w == "early_ndac":
                        self.put(O_NRFD, 0)
                    self.put(O_NDAC, 0)
                    yield
                    while self.low(DAV) and w != "late_latch":
                        yield
                    if w == "late_latch":
                        for _ in range(80):
                            yield
                        b = ~self.hist[0] & 0xFF
                    if w == "ready_first":
                        self.put(O_NRFD, 0)
                        yield
                    self.put(O_NDAC, 1)
                    yield
                    yield from self.push(E_DATA, b)
                    if w != "ready_first":
                        self.put(O_NRFD, 1)
                continue
            if not (st.tads and w == "stuck"):
                self.put(O_NRFD, 0)
                self.put(O_NDAC, 0)
            # records: when idle, and when there is nothing more to send
            if not left and hold is None and not st.spms:
                if not rec and self.inbox:
                    rec = [self.inbox.popleft()]
                if rec and self.inbox:
                    v = self.inbox.popleft()
                    if rec[0] == R_DATA:
                        left = v
                    else:
                        status = v
                        self.put(O_SRQ, v & 0x40)
                    rec = []
            if not st.tads:
                continue
            poll = st.spms
            if poll:
                byte, end = status, w == "end_status"
                self.put(O_SRQ, 0 if w != "srq_stays" else 1)
            else:
                if hold is None:
                    if not left or not self.inbox:
                        continue
                    hold = (self.inbox.popleft(), left == 1 and w != "no_end")
                    left -= 1
                byte, end = hold
            self.put(O_TE, 1)
            self.uio_oe = 0xFF
            self.uio_out = ~byte & 0xFF if w != "positive" else byte
            self.put(O_EOI, end)
            stop = lambda: self.low(ATN) or self.low(IFC)               # noqa: E731
            slow = int(0.8 * T_STEP * self.clk_hz) if w == "limits" else 0
            for _ in range(t1 + slow - (20 if w == "t1_short" else 0)):
                yield
                if stop():
                    break
            while not stop() and not (self.low(NDAC) or w == "nobody"):
                yield
            while not stop() and self.low(NRFD) and w != "not_ready":
                yield
            if stop():
                if w == "drops_byte" and not poll:
                    hold = None
                continue
            self.put(O_DAV, 1)
            yield
            for _ in range(3):
                yield
            while self.low(NDAC) and not stop():
                yield
            self.put(O_DAV, 0)
            yield
            if poll:
                status &= 0xBF if w != "rqs_stays" else 0xFF
                yield from self.push(E_POLL, byte)
                while not stop():
                    yield
            else:
                hold = None


MUTANTS = {             # wrong device -> the scenario that must catch it
    "atn_late": "talk", "no_ndac": "address", "fight": "talk", "t1_short": "talk",
    "no_end": "talk", "positive": "talk", "drops_byte": "talk", "not_ready": "talk",
    "nobody": "nolisten", "ifc_deaf": "ifc", "ifc_spms": "ifc", "dio8": "listen",
    "early_ndac": "listen", "late_latch": "listen", "ready_first": "listen",
    "talk_and_listen": "address", "unl_deaf": "address", "sdc_always": "address",
    "srq_stays": "poll", "rqs_stays": "poll", "stuck": "talk", "ifc_late": "ifc",
    "off_late": "talk", "scg_unlisten": "listen", "srq_early": "poll", "end_status": "poll",
    "seven_bits": "listen",
}


def run_model(name, clk_hz, wrong=None, settle=T1, data=None):
    """`data` replaces the plan's random bytes: data(n) gives n of them."""
    plan, bus = prepare(name, clk_hz)
    if data:
        plan.data = data
    return execute(SimRig(clk_hz, plan.gap, wrong, settle), plan, bus)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_gpib_selfcheck_model(name, clk_hz):
    run = run_model(name, clk_hz)
    p = problems(run)
    f = faults(run.rec, run.plan.addr, run.bus.oe_log)
    assert not p and not f, "\n".join(p + f[:8])
    if name == "talk":
        check_broken(run)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_gpib_selfcheck_limits(name):
    """A right device that takes nearly all the time TASK.md allows it."""
    run = run_model(name, pj.CLOCKS[1], "limits")
    p = problems(run)
    f = faults(run.rec, run.plan.addr, run.bus.oe_log)
    assert not p and not f, "\n".join(p + f[:8])


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("data", (None, lambda n: [0x41] * n), ids=("random", "equal"))
@pytest.mark.parametrize("settle_us, wrong", ((2.0, None), (2.3, None), (2.5, None), (10.0, None),
                                              (2.0, "limits")))
def test_gpib_selfcheck_broken(settle_us, wrong, data, clk_hz):
    """The broken copies are caught on every right device: T1 at the limit,
    longer (it has no upper limit), and near the 100 us of a step; also with
    messages of equal bytes, whose data lines do not change between bytes."""
    run = run_model("talk", clk_hz, wrong, settle_us * 1e-6, data)
    f = faults(run.rec, run.plan.addr, run.bus.oe_log)
    assert not f, "\n".join(f[:8])
    check_broken(run)


@pytest.mark.parametrize("wrong", sorted(MUTANTS))
def test_gpib_selfcheck_wrong_device(wrong):
    run = run_model(MUTANTS[wrong], pj.CLOCKS[0], wrong)
    p = problems(run)
    f = faults(run.rec, run.plan.addr, run.bus.oe_log)
    assert p or f, "a device with the fault %r passes" % wrong


def test_gpib_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for name in ("listen", "talk"):
        plan, bus = prepare(name, pj.CLOCKS[0])
        run = execute(pj.Rig(str(null), pj.CLOCKS[0], max_words=512), plan, bus)
        assert run.bus.error and problems(run)
        assert faults(run.rec, plan.addr, bus.oe_log)


def hand_edges(steps):
    """Edge lists from [(cycle, {name: level})]: a drawing made by hand."""
    names = dict(PINS)
    lv = {n: 1 for n in names}
    lv.update({n: 0 for n in ("oDAV", "oNRFD", "oNDAC", "oEOI", "oSRQ", "TE")})
    e = {n: [(0, lv[n])] for n in names}
    for c, ch in steps:
        for n, v in ch.items():
            if e[n][-1][1] != v:
                e[n].append((c, v))
    return e


def dio(byte):
    return {"D%d" % i: 1 - ((byte >> i) & 1) for i in range(8)}


def test_gpib_selfcheck_vectors():
    """The source's printed examples. (1) Section 2.3's figure: the byte
    written as D0..D7 = 0 1 1 0 1 0 0 1 stands on DIO8..DIO1 as H L L H L H H
    L. (2) Table 3-15's command codes and HP's address table: address 25 is
    listen '9' and talk 'Y'. (3) HP's handshake figure, t-1 to t5, drawn by
    hand for the three bytes 'B' 'U' 'S' that HP's text sends."""
    lv = dio(0b01101001)
    assert "".join("H" if lv["D%d" % i] else "L" for i in range(7, -1, -1)) == "HLLHLHHL"
    assert (LAG | 25, TAG | 25) == (ord("9"), ord("Y"))
    assert (UNL, UNT) == (ord("?"), ord("_"))
    table = {"DCL": "X0010100", "GET": "X0001000", "GTL": "X0000001", "LLO": "X0010001",
             "PPC": "X0000101", "PPU": "X0010101", "SDC": "X0000100", "SPD": "X0011001",
             "SPE": "X0011000", "TCT": "X0001001", "UNL": "X0111111", "UNT": "X1011111"}
    for name, bits in table.items():
        assert globals()[name] == int(bits[1:], 2), name
    us = 60
    steps, t = [], 10 * us
    steps.append((t, {"TE": 1, "NRFD": 0, "NDAC": 0}))
    for i, ch in enumerate(b"BUS"):
        d = dict(dio(ch), oEOI=int(i == 2))
        steps += [(t + 1 * us, d),                                  # preliminary
                  (t + 2 * us, {"NRFD": 1}),                        # t-1
                  (t + 4 * us, {"oDAV": 1}), (t + 4 * us + 1, {"DAV": 0}),      # t0
                  (t + 5 * us, {"NRFD": 0}),                        # t1
                  (t + 6 * us, {"NDAC": 1}),                        # t2
                  (t + 7 * us, {"oDAV": 0}), (t + 7 * us + 1, {"DAV": 1}),      # t3
                  (t + 8 * us, {"NDAC": 0})]                        # t4
        t += 9 * us
    r = Rec(hand_edges(steps), 60_000_000, t + 10 * us)
    x = transfers(r)
    assert bytes(v.byte for v in x) == b"BUS" and [v.end for v in x] == [False, False, True]
    assert all(v.own and not v.atn for v in x)


# ------------------------------------------------------------- RTL

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """One run in under 100,000 cycles: a poll, an 11-byte message, eight bytes
    heard and a trigger, with a host that empties the outbox over SPI."""
    msg = list(b"+12.002E-3\n")[:11]
    heard = [0x46, 0x34, 0xFF, 0x00, 0x80]
    addr, status = 25, 0xD5

    def script(b):
        yield from b.us(200)
        yield from b.want_srq(True, "after the request")
        yield from b.ifc()
        yield from b.atn_on()
        yield from b.cmd(UNL, SPE, TAG | addr)
        yield from b.atn_off(True)
        yield from b.read(1)
        yield from b.atn_on()
        yield from b.cmd(SPD)
        yield from b.atn_off(True)
        yield from b.read(None)
        yield from b.atn_on()
        yield from b.cmd(LAG | addr, GET)
        yield from b.atn_off()
        yield from b.say(heard)
        yield from b.atn_on()
        yield from b.cmd(UNL)
        yield from b.atn_off()

    bus = Bus(clk_hz, script, seed=3, step=500e-6)
    want_events = [E_POLL, status, E_CMD, GET] + [v for h in heard for v in (E_DATA, h)]
    try:
        words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)[0]
        big = max((i for i, w in enumerate(words) if w), default=0) >= 256
    except OSError:
        big = True

    def check(rig):
        assert not bus.error and bus.done, bus.error or "the controller's script did not finish"
        r = recording(rig)
        c = content(r, addr)
        assert c.sent == [(b, i == len(msg) - 1) for i, b in enumerate(msg)], c.sent
        assert c.status == [(status, False)], c.status
        assert c.events == want_events, c.events
        assert list(rig.out[0]) == want_events, list(rig.out[0])
        f = faults(r, addr)
        assert not f, "\n".join(f[:8])

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, cycles=int(1.5e-3 * clk_hz),
                inbox=[addr, R_STATUS, status] + record(msg), models=[bus], pins=dict(PINS),
                max_words=512 if big else 256, drain=True, check=check)


def test_gpib_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    path = pj.fw_path(case["fw"])
    assert os.path.exists(path), "no firmware to judge: %s does not exist" % path
    run_case(case, pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0, max_words=512))


def run_case(case, rig):
    rig.send(case["inbox"])
    assert len(case["inbox"]) <= 16
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


@pytest.mark.parametrize("slow", (0, 2000))
def test_gpib_selfcheck_rtl_case(slow):
    """The judge's device through rtl_case, also with a host that needs 2000
    cycles for a byte."""
    case = rtl_case()
    rig = SimRig(case["clk_hz"], 0)
    if slow:
        pop, last = rig.host_outbox_pop, [0]

        def take(tid):
            if rig.cycle - last[0] < slow:
                return None
            b = pop(tid)
            if b is not None:
                last[0] = rig.cycle
            return b
        rig.host_outbox_pop = take
    run_case(case, rig)
    assert case["models"][0].c > 0 and rig.cycle - rig.trace[-1][0] > 3000
