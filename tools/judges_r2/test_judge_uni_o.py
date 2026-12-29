"""Round 2 judge, R2-30: a UNI/O serial EEPROM (Microchip 11XX family, DS22067J) in Keyer.

Keyer is the slave: the device at address 0xA0 on the one-wire line SCIO. The
judge's master (and, in some runs, a second slave) plays the other side on the
pin from a schedule made in advance; the memory array is the host's: read data
comes from thread 0's inbox and everything the device accepts is reported in
thread 0's outbox.

Three parts that do not share code:
- `Bus` makes the master's schedule and, with a reference of the device's
  rules, what the device has to answer and report;
- `decode_wire` reads the recorded edges of SCIO alone (header, bit period,
  Manchester bits, acknowledge bits) and knows nothing of the schedule;
- `device` (self-checks only) is a right device in Python that sees nothing
  but the line, with its output edges anywhere in the limits.
"""

import bisect
import functools
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/uni_o.s"
SCIO = 4                       # uio4
ADDR = 0xA0                    # Figure 3-5, 11XXXX0
READ, CRRD, WRITE, WREN, WRDI, RDSR, WRSR, ERAL, SETAL = (
    0x03, 0x06, 0x6C, 0x96, 0x91, 0x05, 0x6E, 0x6D, 0x67)                    # Table 4-1
COMMANDS = {READ, CRRD, WRITE, WREN, WRDI, RDSR, WRSR, ERAL, SETAL}
BUSY_REFUSED = {READ, CRRD, WRITE, WRSR, ERAL, SETAL}                        # section 3.3
T_CMD, T_BYTE, T_DONE = 1, 2, 4                                              # outbox reports
TOL = 0.25                     # UI, Table 1-2 no. 6 (output edge jitter)
TOL_MOVING = 0.20              # TASK.md: where the master jitters or drifts (the decoder's grid is the MAK edges)
FINAL_RELEASE_US = 5.0         # TASK.md: release after the SAK that ends a command
STANDBY_US = 600.0             # Table 1-2 no. 9
TW_MIN_US, TW_MAX_US = 1200.0, 2000.0      # TASK.md: the write cycle (Table 1-2 no. 13: at most 5 ms)
FUDGE = 3                      # cycles: rounding of the schedule and the recording's one-cycle step


# ------------------------------------------------------------ the schedule

class U:
    """One byte of a command and its acknowledge bits. kind: 'tx' master to
    slave, 'rx' Keyer to master, 'ox' the other slave to master. ack: 'M' MAK,
    'N' NoMAK, 'H' the master holds the line high instead (no edge). flat:
    (bit 7..0, level): that bit has no middle edge."""

    def __init__(self, kind, val=None, ack="M", flat=None):
        self.kind, self.val, self.ack, self.flat = kind, val, ack, flat


def tx(*vals, end="M"):
    us = [U("tx", v) for v in vals]
    us[-1].ack = end
    return us


def rx(n, end="N"):
    us = [U("rx") for _ in range(n)]
    us[-1].ack = end
    return us


class Bus:
    """Schedule of the line's other side in cycles (floats, rounded at the
    end), and what the device must do."""

    def __init__(self, clk, seed):
        self.clk, self.rng = clk, random.Random(seed)
        self.t = 0.0
        self.ev = []            # (cycle, level): the level the other side or the pull-up gives
        self.kbits = []         # (start, end, value, period, last bit of a command): Keyer's bits
        self.wire = []          # what decode_wire must read: a list of commands
        self.tokens = []        # each a set of allowed values
        self.feed = []          # the host's array bytes, in order
        self.polls = []         # (write cycle number, index of command, index of byte)
        self.tol = TOL
        self.mode = "off"       # the device: off, idle, standby
        self.bus_ready = False  # the next header is one a listener on the bus reads
        self.wel, self.bp, self.tw, self.nwrite = False, 0, None, 0

    def us(self, x):
        return x * self.clk / 1e6

    def _lv(self, t, v):
        self.ev.append((t, v))

    # gaps
    def low(self, us):
        self._lv(self.t, 0)
        self.t += self.us(us)

    def high(self, us):
        """The master holds SCIO high: at least 600 us is a standby pulse."""
        assert us >= STANDBY_US or us <= 150
        self._lv(self.t, 1)
        self.t += self.us(us)
        if us >= STANDBY_US:
            self.mode, self.bus_ready = "standby", True

    def settle(self):
        """High until the write cycle is over for any device TASK.md allows."""
        if self.tw is not None:
            left = (self.tw + self.us(TW_MAX_US + 100) - self.t) * 1e6 / self.clk
            if left > 0:
                self.high(max(STANDBY_US, left))

    def busy(self, t0, t1):
        """True, False or None (either is allowed) for a moment in t0..t1."""
        if self.tw is None or t0 > self.tw + self.us(TW_MAX_US):
            return False
        if t1 < self.tw + self.us(TW_MIN_US):
            return True
        return None

    def status(self, t0, t1):
        """The allowed values of the STATUS register at a moment in t0..t1.
        WEL is not judged while a write cycle runs."""
        b = self.busy(t0, t1)
        idle = {self.bp | (2 if self.wel else 0)}
        run = {self.bp | 1, self.bp | 3}
        return run if b else idle if b is False else idle | run

    # one command
    def command(self, rate, units, thdr=5.0, drift=None, jitter=(0.0, 0.0)):
        """rate in bit/s. drift: the frequency factor of byte i (0 is the first
        after the header). jitter: the largest error in UI of (the MAK's middle
        edge, every other master edge); the header has none."""
        rng = self.rng
        T0 = self.clk / rate
        jm, jo = jitter

        def j(lim, T):
            if not lim:
                return 0.0
            return T * (rng.choice((-lim, lim)) if rng.random() < 0.4 else rng.uniform(-lim, lim))

        def bit(v, T, mid_j=0.0, edge_j=0.0, flat=None):
            """One Manchester bit: 0 is high then low, 1 is low then high."""
            t = self.t
            if flat is not None:
                self._lv(t + edge_j, flat)
            else:
                self._lv(t + edge_j, 1 - v)
                self._lv(t + T / 2 + mid_j, v)
            self.t = t + T

        self._lv(self.t, 0)
        self.t += self.us(thdr)
        for v in (0, 1, 0, 1, 0, 1, 0, 1, 1):              # the header and its MAK
            bit(v, T0)
        self._lv(self.t, 1)                                 # released: NoSAK
        self.t += T0
        cmd = {"t": self.t, "units": [], "rate": rate}
        listening = self.bus_ready
        if listening:
            self.wire.append(cmd)
        self.bus_ready = False
        active = self.mode == "standby"
        self.mode = "idle"
        op, last_factor = None, 1.0
        for i, u in enumerate(units):
            f = drift(i) if drift else 1.0
            assert abs(f / last_factor - 1) < 0.00501 and abs(f - 1) <= 0.0501
            last_factor = f
            T = T0 / f
            assert 9999 <= self.clk / T <= 100001, "off the source's 10 to 100 kHz"
            t0 = self.t
            val = u.val
            if u.kind == "tx":
                for b in range(7, -1, -1):
                    fl = u.flat[1] if u.flat and u.flat[0] == b else None
                    bit(val >> b & 1, T, edge_j=j(jo, T), mid_j=j(jo, T), flat=fl)
                seen = None if u.flat else {val}
            elif u.kind == "ox":
                for b in range(7, -1, -1):
                    bit(val >> b & 1, T, edge_j=j(0.1, T), mid_j=j(0.1, T))
                seen = {val}
            else:
                assert active, "the schedule asks a silent device for data"
                self._lv(self.t, 1)
                if op == RDSR:
                    allowed = self.status(t0 - 3 * T, t0 + 8 * T)
                    if self.nwrite:
                        self.polls.append((self.nwrite, len(self.wire) - 1, i))
                else:
                    val = rng.choice((0, 0xFF, 0x55, 0xAA)) if rng.random() < 0.15 else rng.randrange(256)
                    self.feed.append(val)
                    allowed = {val}
                for b in range(7, -1, -1):
                    v = None if len(allowed) > 1 else next(iter(allowed)) >> b & 1
                    self.kbits.append((self.t, self.t + T, v, T, False))
                    self.t += T
                seen = allowed
            # the acknowledge: the master's bit, then the slave's
            if u.ack == "H":
                self._lv(self.t, 1)
                self.t += T
            else:
                bit(1 if u.ack == "M" else 0, T, edge_j=j(jo, T), mid_j=j(jm, T))
            t_ack = self.t
            self._lv(self.t, 1)                             # released
            sak = other = False
            if u.kind == "ox" or getattr(u, "other", False):
                other = True
                bit(1, T, edge_j=j(0.1, T), mid_j=j(0.1, T))
                self._lv(self.t, 1)
            else:
                if active and not u.flat and u.ack != "H":
                    sak, op = self._device(i, u, op, t0, t_ack, T)
                if sak:
                    self.kbits.append((self.t, self.t + T, 1, T, u.ack == "N"))
                self.t += T
            if not (sak or other):
                active = False
            if listening:
                cmd["units"].append((seen, {"M": "M", "N": "N", "H": "-"}[u.ack], sak or other))
                if not (sak or other):
                    listening = False
            if u.ack == "N":
                assert i == len(units) - 1
                if sak or other:
                    self.bus_ready = cmd["units"] != [] and listening
                if sak:
                    self.mode = "standby"

    def _device(self, i, u, op, t0, t, T):
        """(SAK or not, command) after byte i; t is the end of the MAK bit."""
        end = u.ack == "N"
        rep = []
        ok = True
        execute = False
        if i == 0:
            ok = u.val == ADDR                              # NoMAK here is a valid end (3.3)
        elif i == 1:
            op = u.val
            ok = op in COMMANDS
            if ok and op in BUSY_REFUSED:
                b = self.busy(t0 - 12 * T, t + T)
                assert b is not None, "an array command where the write cycle may or may not be over"
                ok = not b
            if ok:
                ok = end == (op in (WREN, WRDI, ERAL, SETAL))
            assert op not in (WREN, WRDI) or not ok or self.busy(t0, t) is False, "TASK.md: not in a write cycle"
            execute = ok and end
            rep = [{T_CMD}, {op}]
        elif u.kind == "rx":
            pass
        elif op in (READ, WRITE) and i in (2, 3):
            ok = not end
            rep = [{T_BYTE}, {u.val}]
        elif op == WRITE:
            execute = end
            rep = [{T_BYTE}, {u.val}]
        elif op == WRSR and i == 2:
            ok = execute = end
            rep = [{T_BYTE}, {u.val}]
        else:
            raise AssertionError("schedule: byte %d of command 0x%02X" % (i, op))
        if not ok:
            return False, op
        self.tokens += rep
        if execute:
            if op == WREN:
                self.wel = True
            elif op == WRDI:
                self.wel = False
            elif self.wel:                                  # WRITE, WRSR, ERAL, SETAL
                assert op == WRSR or not self.bp, "TASK.md: no array write while BP is not 0"
                if op == WRSR:
                    self.bp = u.val & 0x0C
                self.wel, self.tw = False, t
                self.nwrite += 1
        if end:
            self.tokens += [{T_DONE}, self.status(t - T, t + 2 * T)]
        return True, op

    # whole commands
    def do(self, rate, op, *vals, n=0, end="N", **kw):
        """A command to Keyer: op, the bytes the master sends, n bytes read."""
        self.command(rate, tx(ADDR, op, *vals, end=end if not n else "M") + (rx(n, end) if n else []), **kw)

    def other(self, rate, addr, vals, n, **kw):
        """A whole command to another slave that answers."""
        us = tx(addr, *vals, end="M" if n else "N")
        for u in us:
            u.other = True
        us += [U("ox", self.rng.choice((0x55, 0xA0, self.rng.randrange(256)))) for _ in range(n)]
        us[-1].ack = "N"
        self.command(rate, us, **kw)

    def events(self):
        """[(cycle, level)] of the other side, in order, changes only."""
        out = []
        for t, v in self.ev:
            c = int(round(t))
            while out and out[-1][0] >= c:
                out.pop()
            if not out or out[-1][1] != v:
                out.append((c, v))
        return out


class Master:
    """The schedule as a model on the Rig, and a log of Keyer's output enable."""

    def __init__(self, bus):
        self.ev = bus.events()
        self.i = 0
        self.driven = [(0, False)]

    def __call__(self, rig):
        c = rig.cycle
        while self.i < len(self.ev) and self.ev[self.i][0] <= c:
            rig.set_ext(SCIO, self.ev[self.i][1])
            self.i += 1
        d = rig.driven(SCIO)
        if d != self.driven[-1][1]:
            self.driven.append((c, d))


# ------------------------------------------------------------ the sessions

ALL = {}


def session(f):
    ALL[f.__name__] = f
    return f


def power_up(b, low=50.0):
    b.low(low)
    b.high(STANDBY_US)


@session
def basic(b):
    """Every kind of command once at 100 kbit/s, a write cycle polled with one
    long RDSR."""
    r = 100_000
    power_up(b)
    b.do(r, RDSR, n=1); b.high(10)
    b.do(r, WREN); b.high(10)
    b.do(r, RDSR, n=2); b.high(10)
    b.do(r, WRDI); b.high(10)
    b.do(r, RDSR, n=1); b.high(10)
    b.do(r, READ, 0x01, 0x7F, n=1); b.high(10)
    b.do(r, WREN); b.high(10)
    b.do(r, WRITE, 0x00, 0x30, 0xA5); b.high(10)
    b.do(r, RDSR, n=24); b.high(10)
    b.do(r, CRRD, n=2); b.high(10)
    b.command(r, tx(ADDR, end="N")); b.high(10)             # address only: a valid end
    b.do(r, READ, 0x07, 0xFF, n=3); b.high(200 + STANDBY_US)


@session
def long(b):
    """Long transfers at 100 kbit/s."""
    r, g = 100_000, b.rng
    power_up(b, 20)
    b.do(r, READ, g.randrange(8), g.randrange(256), n=40); b.high(10)
    b.do(r, WREN); b.high(10)
    b.do(r, WRITE, g.randrange(8), 0x20, *[g.randrange(256) for _ in range(16)])
    b.settle()
    b.do(r, CRRD, n=9); b.high(12)
    b.do(r, WREN); b.high(STANDBY_US)
    b.do(r, WRITE, 0, 0x45, *[g.randrange(256) for _ in range(19)])   # past the page: the host's business
    b.high(STANDBY_US)


def random_ops(b, rates, count):
    g = b.rng
    for _ in range(count):
        r = g.choice(rates) if isinstance(rates, tuple) else int(g.uniform(*rates))
        thdr = g.choice((5.0, g.uniform(5, 60)))

        def gap():
            b.high(g.choice((10, 10, g.uniform(10, 150), STANDBY_US)))
        k = g.randrange(5)
        if k == 0:
            b.do(r, RDSR, n=g.randrange(1, 3), thdr=thdr)
        elif k == 1:
            b.do(r, READ, g.randrange(256), g.randrange(256), n=g.randrange(1, 6), thdr=thdr)
        elif k == 2:
            b.do(r, CRRD, n=g.randrange(1, 5), thdr=thdr)
        elif k == 3:
            b.do(r, g.choice((WREN, WRDI)), thdr=thdr)
        else:
            b.do(r, WREN, thdr=thdr)
            gap()
            b.do(r, WRITE, g.randrange(256), g.randrange(256),
                 *[g.randrange(256) for _ in range(g.randrange(1, 6))], thdr=thdr)
            b.settle()
        gap()


@session
def rates(b):
    """A new bit rate between 10 and 100 kbit/s in every command."""
    power_up(b, 130)
    for r in (99_900, 71_300, 33_333):
        b.do(r, RDSR, n=1); b.high(10)
    random_ops(b, [20_000, 100_000], 9)
    b.high(STANDBY_US)


@session
def slow(b):
    """The lowest rate, with the shortest header set-up and low pulse."""
    r = 10_000
    power_up(b)
    b.do(r, WREN); b.high(10)
    b.do(r, WRITE, 0x05, 0xC3, 0x00); b.high(10)
    b.do(r, RDSR, n=1); b.high(10)
    b.do(r, READ, 0x02, 0x81, n=2); b.high(STANDBY_US)


@session
def status(b):
    """STATUS register, block protection bits, ERAL and SETAL, commands
    refused in a write cycle, writes without the enable latch."""
    r = 100_000
    power_up(b)
    b.do(r, WRITE, 0, 1, 0x77); b.high(10)                   # WEL = 0: no write cycle
    b.do(r, RDSR, n=1); b.high(10)
    b.do(r, ERAL); b.high(10)                                 # the same
    b.do(r, CRRD, n=1); b.high(10)
    b.do(r, WRSR, 0x0C); b.high(10)
    b.do(r, RDSR, n=1); b.high(10)
    b.do(r, WREN); b.high(10)
    b.do(r, SETAL); b.high(10)
    b.do(r, RDSR, n=1); b.high(10)
    b.command(r, tx(ADDR, READ)); b.settle()                  # refused: NoSAK
    b.do(r, RDSR, n=1); b.high(10)
    for v in (0xF7, 0x08, 0xF3):                              # BP = 01, 10, 00; the other bits do not stick
        b.do(r, WREN); b.high(10)
        b.do(r, WRSR, v); b.high(10)
        b.do(r, RDSR, n=1); b.high(10)
        b.command(r, tx(ADDR, b.rng.choice((WRITE, WRSR, CRRD, READ)))); b.settle()
        b.do(r, RDSR, n=1); b.high(10)
    b.do(r, WREN); b.high(10)
    b.do(r, ERAL); b.high(10)
    b.command(r, tx(ADDR, SETAL, end="N")); b.settle()
    b.do(r, CRRD, n=1); b.high(STANDBY_US)


@session
def drift(b):
    """The master's frequency moves 0.5 % a byte to 5 % off the header's."""
    b.tol = TOL_MOVING
    power_up(b)

    def ramp(sign):
        return lambda i: 1 + sign * min(0.0047 * (i + 1), 0.05)
    g = b.rng
    b.do(50_000, READ, 3, 0x5A, n=14, drift=ramp(+1)); b.high(10)
    b.do(50_000, READ, 4, 0xA5, n=14, drift=ramp(-1)); b.high(10)
    b.do(95_000, READ, 1, 0x11, n=12, drift=ramp(+1)); b.high(10)
    b.do(95_000, WREN, drift=ramp(-1)); b.high(10)
    b.do(95_000, WRITE, 0, 0xF0, *[g.randrange(256) for _ in range(12)], drift=ramp(-1))
    b.settle()
    b.do(26_000, CRRD, n=5, drift=ramp(+1)); b.high(STANDBY_US)


@session
def jitter(b):
    """Master edges off by up to 0.06 UI from the last MAK's grid."""
    b.tol = TOL_MOVING
    power_up(b)
    g = b.rng
    for r, jj in ((100_000, (0, 0.06)), (100_000, (0.03, 0.03)), (41_000, (0, 0.06))):
        b.do(r, WREN, jitter=jj); b.high(10)
        b.do(r, WRITE, g.randrange(8), g.randrange(256), *[g.randrange(256) for _ in range(7)], jitter=jj)
        b.settle()
        b.do(r, READ, g.randrange(8), g.randrange(256), n=6, jitter=jj); b.high(10)
        b.do(r, RDSR, n=1, jitter=jj); b.high(10)
    b.high(STANDBY_US)


@session
def refused(b):
    """Before the first standby pulse; unknown commands; MAK or NoMAK at the
    wrong place; a command given up; and after each, a header without a
    standby pulse, which a device in Idle mode ignores."""
    r, g = 100_000, b.rng
    b.low(50); b.high(20)
    b.command(r, tx(ADDR, RDSR)); b.high(20)                  # power-up: no standby pulse yet
    b.high(STANDBY_US)
    b.do(r, WREN); b.high(10)
    unknown = [0x00, 0xFF, 0x07, 0x97] + [g.choice([c for c in range(256) if c not in COMMANDS])
                                          for _ in range(2)]
    bad = [tx(ADDR, c, end=g.choice("MN")) for c in unknown]
    bad += [tx(ADDR, WREN), tx(ADDR, WRDI), tx(ADDR, SETAL),  # MAK where a NoMAK must be
            tx(ADDR, WRSR, 0x04),
            tx(ADDR, READ, end="N"), tx(ADDR, RDSR, end="N"), tx(ADDR, WRSR, end="N"),
            tx(ADDR, READ, 1, end="N"), tx(ADDR, WRITE, 1, end="N"),
            tx(ADDR, WRITE, 1, 2, end="N")]                   # no data byte: no write cycle
    g.shuffle(bad)
    for k, us in enumerate(bad):
        b.command(r, us)
        if k % 5 == 0:
            b.high(20)
            b.command(r, tx(ADDR, WRDI, end="N"))             # ignored
        b.high(STANDBY_US)
    b.do(r, RDSR, n=1); b.high(10)                            # WEL is still 1
    b.do(r, WRITE, 2, 3, 0x11, 0x22, end="M"); b.high(STANDBY_US)      # given up: no write cycle
    b.do(r, RDSR, n=1); b.high(STANDBY_US)
    assert b.wel


@session
def corrupted(b):
    """A bit without its middle edge in every kind of byte, and a missing MAK."""
    r, g = 100_000, b.rng
    power_up(b)
    b.do(r, WREN); b.high(10)
    msgs = [[ADDR, RDSR], [ADDR, RDSR], [ADDR, WRDI], [ADDR, READ, 0x12], [ADDR, WRITE, 0x01, 0x40],
            [ADDR, WRITE, 0x02, 0x33, 0x5C], [ADDR, WRITE, 0x02, 0x33, 0x5C, 0x99], [ADDR, WRSR, 0x0C]]
    for k, m in enumerate(msgs):
        rate = r if k % 3 else int(g.uniform(40_000, 100_000))
        us = tx(*m, end="N" if k in (2, 5, 6, 7) else "M")
        us[0 if k == 0 else -1].flat = (g.randrange(8), k & 1)
        b.command(rate, us[:1] if k == 0 else us)
        b.high(STANDBY_US)
        if k & 1:
            b.do(rate, RDSR, n=1)
            b.high(STANDBY_US)
    for us in (tx(ADDR, READ, 0, 9) + rx(2, "H"), tx(ADDR, WRITE, 0, 9, 1, end="H"), tx(ADDR, WREN, end="H")):
        b.command(r, us)
        b.high(STANDBY_US)
    b.do(r, WRITE, 0x03, 0x04, 0xC7, 0x01); b.settle()        # and the device still works
    b.do(r, CRRD, n=2); b.high(STANDBY_US)


@session
def others(b):
    """Addresses that are not Keyer's: nobody answers, or another slave does,
    with traffic that holds 0x55, 0xA0 and whole commands."""
    r, g = 100_000, b.rng
    power_up(b)
    b.do(r, WREN); b.high(STANDBY_US)
    for a in (0xA8, 0x50, 0x20, 0xB0, 0xA4, 0xA2):
        b.command(r, tx(a)); b.high(STANDBY_US)
    b.other(r, 0xA1, [WRDI], 0); b.high(10)
    b.other(r, 0xA1, [READ, 0x55, 0xA0], 6); b.high(STANDBY_US)
    b.do(int(g.uniform(30_000, 90_000)), RDSR, n=1); b.high(STANDBY_US)
    b.other(int(g.uniform(30_000, 90_000)), 0xA1, [WRITE, 0x55, 0xA0, WRDI, 0x55, 0xA0, RDSR], 0)
    b.high(30)
    b.other(r, 0xA1, [RDSR], 2); b.high(STANDBY_US)
    b.do(r, RDSR, n=1); b.high(10)
    b.do(r, READ, 0, 0, n=2); b.high(STANDBY_US)


@functools.lru_cache(maxsize=None)
def schedule(name, clk, seed=1):
    b = Bus(clk, "%s %d" % (name, seed))
    ALL[name](b)
    b.t += b.us(200)
    return b


# ------------------------------------------------------------ the decoder

class Line:
    """Levels and edges of a recording."""

    def __init__(self, edges):
        self.t = [c for c, _ in edges]
        self.v = [v for _, v in edges]

    def level(self, t):
        return self.v[max(0, bisect.bisect_right(self.t, t) - 1)]

    def last(self, t):
        """The time of the last edge up to t."""
        return self.t[max(0, bisect.bisect_right(self.t, t) - 1)]

    def after(self, t, v=None):
        """(time) of the first edge later than t, to level v if given."""
        i = bisect.bisect_right(self.t, t)
        while i < len(self.t) and (i == 0 or (v is not None and self.v[i] != v)):
            i += 1
        return self.t[i] if i < len(self.t) else None

    def near(self, t, w):
        """The edge nearest to t within w, as (time, new level), or None."""
        lo, hi = bisect.bisect_left(self.t, t - w), bisect.bisect_right(self.t, t + w)
        c = [(abs(self.t[i] - t), self.t[i], self.v[i]) for i in range(max(lo, 1), hi)]
        return min(c)[1:] if c else None


class WireError(Exception):
    pass


def decode_wire(edges, clk):
    """The commands on SCIO, from its edges alone: a list of lists of (byte or
    None, 'M' 'N' or '-', slave acknowledged). A header is looked for after a
    standby pulse and after a command that ended with NoMAK and SAK (section
    3.1); after anything else only a standby pulse helps."""
    ln = Line(edges)
    us = clk / 1e6
    out = []
    t = 0
    while True:                                       # Idle: the next high of 600 us
        r = ln.last(t) if ln.level(t) else ln.after(t, 1)
        if r is None:
            return out
        f = ln.after(r, 0)
        if f is None:
            return out
        t = f
        if f - r < STANDBY_US * us - FUDGE:
            continue
        while f is not None:                          # Standby: f is the header's fall
            units, t, done = _command(ln, f, us)
            out.append(units)
            f = ln.after(t, 0) if done else None
            if f is not None and f - t < 0:
                raise WireError("no room before the header")


def _command(ln, f, us):
    r0 = ln.after(f, 1)
    if r0 is None or r0 - f < 5 * us - FUDGE:
        raise WireError("no 5 us low pulse at %.1f us" % (f / us))
    e, x = [], r0                                     # the header's edges after the first rise
    for _ in range(10):
        x = ln.after(x)
        if x is None:
            raise WireError("the header at %.1f us breaks off" % (f / us))
        e.append(x)
    T = (e[8] - r0) / 8.0                              # rise at 0, fall at 8.0 bit periods
    if not 10 * us * 0.99 <= T <= 100 * us * 1.01:
        raise WireError("header at %.1f us: bit period %.2f us" % (f / us, T / us))
    for x, want in zip(e, (.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.0, 8.5)):
        if abs((x - r0) / T - want) > 0.06:
            raise WireError("header at %.1f us: an edge at bit %.2f, not %.1f" % (f / us, (x - r0) / T, want))
    ack = e[9]                                        # the MAK's middle edge

    def bit(s, P):
        a, b = ln.level(s + 0.25 * P), ln.level(s + 0.75 * P)
        return None if a == b else b

    if bit(ack + 0.5 * T, T) == 1:
        raise WireError("a slave answered the header at %.1f us" % (f / us))
    units = []
    while True:
        s = ack + 1.5 * T                             # the byte's start
        nxt = ln.after(s + 0.1 * T)
        if nxt is None or nxt > s + 1.9 * T:
            return units, s, False                    # the master gave the command up
        a = ln.near(ack + 10 * T, 0.2 * T)
        P = (a[0] - ack) / 10.0 if a else T            # the period between two acknowledge bits
        bits = [bit(ack + (1.5 + i) * P, P) for i in range(8)]
        val = None if None in bits else int("".join(map(str, bits)), 2)
        if a is None:
            units.append((val, "-", False))
            return units, s + 9 * T, False
        T, ack = P, a[0]
        sak = bit(ack + 0.5 * T, T) == 1
        units.append((val, "M" if a[1] else "N", sak))
        if not sak or not a[1]:
            return units, ack + 1.25 * T, sak


# ------------------------------------------------------------ the checks

class Run:
    def __init__(self, bus, edges, driven, out):
        self.bus, self.edges, self.driven, self.out = bus, edges, driven, out
        self.clk = bus.clk


def show(units):
    return " ".join("%s%s%s" % ("??" if v is None else "%02X" % v, a, "+" if s else "!") for v, a, s in units)


def show_want(units):
    return " ".join("%s%s%s" % ("??" if v is None else "|".join("%02X" % x for x in sorted(v)), a, "+" if s else "!")
                    for v, a, s in units)


def check_wire(run):
    """The commands read from the edges are those of the schedule, with the
    device's answers."""
    bus = run.bus
    try:
        got = decode_wire(run.edges, run.clk)
    except WireError as x:
        pytest.fail("SCIO does not decode: %s" % x)
    for i, c in enumerate(bus.wire):
        assert i < len(got), "command %d of %d is missing on the wire" % (i, len(bus.wire))
        ok = len(got[i]) == len(c["units"]) and all(
            (g[0] is None if w[0] is None else g[0] in w[0]) and g[1:] == w[1:]
            for g, w in zip(got[i], c["units"]))
        assert ok, ("command %d (at %.1f us, %d bit/s; M MAK, N NoMAK, + SAK, ! no SAK, ?? a bit without a middle "
                    "edge)\n  on the wire: %s\n  expected:    %s"
                    % (i, c["t"] * 1e6 / run.clk, c["rate"], show(got[i]), show_want(c["units"])))
    assert len(got) == len(bus.wire), "%d commands on the wire, %d sent" % (len(got), len(bus.wire))
    seen = {}
    for n, ci, ui in bus.polls:                       # WIP falls once in a write cycle
        wip = got[ci][ui][0] & 1
        assert not (wip and seen.get(n) == 0), "write cycle %d: WIP went back to 1" % n
        seen[n] = wip


def check_reports(run):
    want, got = run.bus.tokens, run.out
    for i, w in enumerate(want):
        assert i < len(got), "outbox: %d bytes, %d expected; got %s" % (len(got), len(want), bytes(got).hex(" "))
        assert got[i] in w, "outbox byte %d is 0x%02X, expected %s; so far %s" % (
            i, got[i], " or ".join("0x%02X" % x for x in sorted(w)), bytes(got[:i + 1]).hex(" "))
    assert len(got) == len(want), "outbox: %d bytes too many: %s" % (
        len(got) - len(want), bytes(got[len(want):]).hex(" "))


def check_drive(run):
    """Keyer drives its own bits and nothing else."""
    bus = run.bus
    on = []                                           # intervals of Keyer's output enable
    for (c0, d0), (c1, _) in zip(run.driven, run.driven[1:] + [(int(bus.t), False)]):
        if d0:
            on.append((c0, c1))
    may = []                                          # where it may drive
    for s, e, _, T, last in bus.kbits:
        hi = e + (min(bus.tol * T, bus.us(FINAL_RELEASE_US)) if last else bus.tol * T)
        may.append((s - bus.tol * T - FUDGE, hi + FUDGE))
    merged = []
    for a, z in may:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(z, merged[-1][1])
        else:
            merged.append([a, z])
    starts = [a for a, _ in merged]
    us = 1e6 / run.clk
    for c0, c1 in on:
        k = bisect.bisect_right(starts, c0) - 1
        assert k >= 0 and c1 <= merged[k][1], (
            "Keyer drives SCIO from %.2f to %.2f us; %s" % (c0 * us, c1 * us, "its bits there end at %.2f us "
            "(limit included)" % (merged[k][1] * us) if k >= 0 and merged[k][1] > c0 else "it has no bit there"))
    ends = [c1 for _, c1 in on]
    for s, e, _, T, _ in bus.kbits:
        a, z = s + bus.tol * T + FUDGE, e - bus.tol * T - FUDGE
        k = bisect.bisect_left(ends, z)
        assert k < len(on) and on[k][0] <= a, (
            "Keyer does not drive its bit from %.2f to %.2f us all through" % (s * us, e * us))


def check_edges(run):
    """Every edge Keyer owes is within bus.tol UI of the master's grid, and there
    is no other between them. Returns the number of edges and the worst error."""
    bus, ln = run.bus, Line(run.edges)
    us = 1e6 / run.clk
    worst, n = 0.0, 0
    prev = None
    for s, e, v, T, _ in bus.kbits:
        first = prev is None or abs(prev[0] - s) > 1
        lo, hi = s + bus.tol * T, e - bus.tol * T
        inside = [i for i in range(bisect.bisect_right(ln.t, lo + FUDGE), bisect.bisect_left(ln.t, hi - FUDGE))]
        mid = ln.near((s + e) / 2, bus.tol * T + FUDGE)
        assert mid is not None, "no middle edge within %.2f UI in Keyer's bit at %.2f us" % (bus.tol, s * us)
        assert len(inside) <= 1, "%d edges inside Keyer's bit at %.2f us" % (len(inside), s * us)
        assert v is None or mid[1] == v, "Keyer's bit at %.2f us is a %d" % (s * us, mid[1])
        worst = max(worst, abs(mid[0] - (s + e) / 2) / T)
        n += 1
        if not first:                                 # one edge between two equal bits, none between two others
            between = bisect.bisect_left(ln.t, mid[0]) - bisect.bisect_right(ln.t, prev[2])
            x = ln.near(s, bus.tol * T + FUDGE)
            if prev[1] == mid[1]:
                assert between == 1 and x is not None and x[1] != mid[1], (
                    "not one edge within %.2f UI of the bit boundary at %.2f us" % (bus.tol, s * us))
                worst = max(worst, abs(x[0] - s) / T)
                n += 1
            else:
                assert between == 0, "an edge at the bit boundary at %.2f us, where none is due" % (s * us)
        prev = (e, mid[1], mid[0])
    assert n, "no bit of Keyer's in this run"
    return n, worst


def check_all(run):
    check_wire(run)
    check_reports(run)
    check_drive(run)
    if run.bus.kbits:
        check_edges(run)


# ------------------------------------------------------------ the firmware

def fw():
    p = pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("no firmware: %s does not exist" % p, pytrace=False)
    return p


def run_fw(name, clk, path=None):
    bus = schedule(name, clk)
    rig = pj.Rig(path or fw(), clk, max_words=512)
    rig.send(bus.feed)
    m = rig.add(Master(bus))
    rig.run(cycles=int(bus.t))
    return Run(bus, rig.edges(SCIO), m.driven, list(rig.out[0]))


@functools.lru_cache(maxsize=None)
def fw_run(name, clk):
    return run_fw(name, clk)


C60, C50 = pj.CLOCKS


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_uni_o_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(fw(), clk_hz)
    reports = [(ok, report)]
    if clk_hz == C60:                                 # and as the file stands, without -D
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), fw(), "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        reports.append((p.returncode == 0, (p.stdout + p.stderr).strip()))
    for ok, report in reports:
        assert ok, report
        assert not re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M), report


@pytest.mark.parametrize("name,clk_hz", [
    ("basic", C60), ("basic", C50), ("long", C60), ("long", C50), ("rates", C60), ("rates", C50),
    ("slow", C60), ("slow", C50), ("status", C60), ("drift", C50), ("jitter", C60)])
def test_uni_o_decodes(name, clk_hz):
    run = fw_run(name, clk_hz)
    check_wire(run)
    check_reports(run)


@pytest.mark.parametrize("name,clk_hz", [
    ("basic", C60), ("rates", C50), ("slow", C60), ("status", C50), ("drift", C60), ("jitter", C50)])
def test_uni_o_timing(name, clk_hz):
    run = fw_run(name, clk_hz)
    check_drive(run)
    check_edges(run)


@pytest.mark.parametrize("name,clk_hz", [
    ("refused", C60), ("corrupted", C60), ("others", C60), ("refused", C50), ("corrupted", C50)])
def test_uni_o_errors(name, clk_hz):
    check_all(fw_run(name, clk_hz))


# ------------------------------------------------------------ broken copies

def force(edges, c0, c1, v):
    """A copy with the level v in [c0, c1), made of pj.invert's."""
    c0, c1 = int(round(c0)), int(round(c1))
    ln = Line(edges)
    cuts = [c0] + [t for t in ln.t if c0 < t < c1] + [c1]
    out = edges
    for a, z in zip(cuts, cuts[1:]):
        if ln.level(a) != v:
            out = pj.invert(out, a, z)
    return out


def broken_copies(run):
    """[(name, copy, the check that must refuse it)]. Every edit is placed on
    the master's grid and the limit, not on the edges the device made."""
    bus = run.bus
    out = []

    def copy(name, check, edges=None, driven=None, tokens=None):
        out.append((name, Run(bus, edges or run.edges, driven or run.driven,
                              run.out if tokens is None else tokens), check))

    data = [k for k in bus.kbits if k[2] is not None and not k[4]]
    saks = [k for k in bus.kbits if k[4]]
    known = [k for i, k in enumerate(bus.kbits)        # a bit of an array byte (its eight are in a row)
             if k in data and i and abs(bus.kbits[i - 1][1] - k[0]) < 1]
    s, e, v, T, _ = known[len(known) // 2]
    copy("a data bit of the other value", check_wire, edges=pj.invert(run.edges, int(s), int(e)))
    copy("a data bit without its middle edge", check_wire, edges=force(run.edges, s, e, v))
    s0, e0, _, T0, _ = saks[0]
    copy("the first closing SAK missing", check_wire, edges=force(run.edges, s0 - TOL * T0, e0, 1))
    m = (s + e) / 2
    # the middle edge 0.30 UI late, and 0.30 UI early, whatever the device did
    late = force(force(run.edges, s + TOL * T, m + 0.30 * T, 1 - v), m + 0.30 * T, e - 0.1 * T, v)
    copy("a middle edge 0.30 UI late", check_edges, edges=late)
    early = force(force(run.edges, s, m - 0.30 * T, 1 - v), m - 0.30 * T, e - TOL * T, v)
    copy("a middle edge 0.30 UI early", check_edges, edges=early)

    def drive(c0, c1, val):
        ln = Line(run.driven)
        cuts = sorted({0, int(c0), int(c1)} | set(ln.t))
        res = []
        for c in cuts:
            d = val if c0 <= c < c1 else ln.level(c)
            if not res or res[-1][1] != d:
                res.append((c, d))
        return res
    copy("the line held 6 us after a closing SAK", check_drive,
         driven=drive(e0 - 0.3 * T0, int(e0 + bus.us(6)) + 1, True))
    copy("a data bit not driven", check_drive, driven=drive(int(s), int(e), False))
    c = bus.wire[0]["t"]
    P = run.clk / bus.wire[0]["rate"]
    copy("driving in the address byte", check_drive, driven=drive(int(c + 2 * P), int(c + 3 * P), True))
    copy("a report missing", check_reports, tokens=run.out[:2] + run.out[4:])
    copy("a report changed", check_reports, tokens=[run.out[0], run.out[1] ^ 0x10] + run.out[2:])
    return out


def refuse_all(run):
    for name, r, check in broken_copies(run):
        try:
            check(r)
        except (AssertionError, pytest.fail.Exception):
            continue
        pytest.fail("a broken copy passes: %s" % name)


def test_uni_o_broken():
    run = fw_run("basic", C60)
    check_all(run)
    refuse_all(run)


# ------------------------------------------------------------ self-checks

def device(clk, feed, out, err, release, tw_us, wrong=None):
    """A right UNI/O slave that sees the line only. A generator: it yields
    ('until', t) and gets the level then, or ('edge', t) and gets (time,
    level) of the next change or None at t ('edge+' counts t from now);
    ('drive', level or None) sets its output at once, ('level', 0) reads it. err() is the error in UI of the next output edge, release
    the error in UI of letting go. `wrong` names one fault (test_..._faults)."""
    us = clk / 1e6
    feed = list(feed)
    wel, bp, tw = False, 0, None

    def busy(t):
        return tw is not None and t < tw + tw_us * us

    def standby_pulse(power_up):
        lv = yield ("level", 0)
        while power_up and lv == 1:                   # power-up asks for a low-to-high transition (section 6)
            lv = (yield ("edge", None))[1]
        while True:
            while lv == 0:
                lv = (yield ("edge", None))[1]
            x = yield ("edge+", 500 * us)
            if x is None:
                return
            lv = x[1]

    need_standby = power_up = True
    while True:
        if need_standby:
            yield from standby_pulse(power_up)
        power_up = False
        need_standby = True
        x = yield ("edge", None)
        if x[1] != 0:
            continue
        e = []
        for _ in range(11):
            x = yield ("edge", None)
            e.append(x[0])
        T = (e[9] - e[0]) / 8.0
        sync = e[10]
        n, op, send = 0, None, None
        while True:
            s = sync + 1.5 * T                        # start of the byte
            bits = 0
            if send is None:
                bad = False
                for i in range(8):
                    a = yield ("until", s + (i + .25) * T)
                    b = yield ("until", s + (i + .75) * T)
                    bad |= a == b
                    bits = bits << 1 | b
                if bad and wrong != "ignores a flat bit":
                    break
            else:
                for i in range(8):
                    v = send >> (7 - i) & 1
                    if wrong == "lsb first":
                        v = send >> i & 1
                    yield ("until", s + (i + err()) * T)
                    yield ("drive", 1 - v)
                    yield ("until", s + (i + .5 + err()) * T)
                    yield ("drive", v)
                yield ("until", s + (8 + release) * T)
                yield ("drive", None)
                bits = send
            a = yield ("until", s + 8.27 * T)
            x = yield ("edge", s + 8.75 * T)
            if x is None:
                break
            mak = x[1] == 1
            if wrong != "period from the header only":
                T = (x[0] - sync) / 10.0
            sync = x[0]
            # what the byte means
            ok, rep, nxt = True, [], None
            run = False
            if n == 0:
                ok = bits == 0xA0 or (wrong == "answers 0xA1" and bits & 0xFE == 0xA0)
            elif n == 1:
                op = bits
                table = {0x03: 1, 0x06: 1, 0x6C: 1, 0x05: 1, 0x6E: 1, 0x96: 0, 0x91: 0, 0x6D: 0, 0x67: 0}
                ok = op in table and table[op] == int(mak)
                if busy(sync) and op in (3, 6, 0x6C, 0x6E, 0x6D, 0x67) and wrong != "answers in a write cycle":
                    ok = False
                rep = [1, op]
                run = ok and not mak
            elif send is not None:
                pass
            elif n < 4 and op in (3, 0x6C):
                ok, rep = mak, [2, bits]
            elif op == 0x6E:
                ok, rep, run = not mak, [2, bits], not mak
            else:
                rep, run = [2, bits], not mak
            if not ok:
                break
            if run:
                if op == 0x96:
                    wel = True
                elif op == 0x91:
                    wel = False
                elif wel and wrong != "never writes":
                    if op == 0x6E:
                        bp = bits & 12
                    wel, tw = False, sync
            out.extend(rep)
            if not mak:
                out.extend([4, bp | wel << 1 | int(busy(sync))])
            yield ("until", sync + (.5 + err()) * T)
            yield ("drive", 0)
            yield ("until", sync + (1 + err()) * T)
            yield ("drive", 1)
            off = release * T if mak else min(release * T, 4.9 * us)
            keeps = mak and (op == 5 and n >= 1 or op == 6 and n >= 1 or op == 3 and n >= 3)
            if wrong == "holds the line after the last SAK" and not mak:
                off = 8 * us
            if not keeps:
                yield ("until", sync + 1.5 * T + off)
                yield ("drive", None)
                send = None
            elif op == 5:
                send = bp | wel << 1 | int(busy(sync))
            else:
                send = feed.pop(0) if feed else 0xEE
            n += 1
            if not mak:
                need_standby = False
                break


def simulate(bus, dev, out):
    """The schedule and the device on one line; returns a Run."""
    ev = bus.events()
    i, t = 0, 0
    ext, drv = 1, None
    edges = [(0, 1)]
    driven = [(0, False)]
    end = int(bus.t)

    def pad():
        lv = ext if drv is None else drv
        if lv != edges[-1][1]:
            if edges[-1][0] == t and len(edges) > 1:
                edges.pop()
                if edges[-1][1] == lv:
                    return
            edges.append((t, lv))
    req = next(dev)
    while t < end:
        if req[0] == "level":
            req = dev.send(edges[-1][1])
            continue
        if req[0] == "drive":
            drv = req[1]
            pad()
            if (drv is not None) != driven[-1][1]:
                driven.append((t, drv is not None))
            req = dev.send(None)
            continue
        if req[0] == "edge+":
            req = ("edge", t + req[1])
        stop = end if req[1] is None else min(end, max(t, int(round(req[1]))))
        if i < len(ev) and ev[i][0] <= stop:
            t = max(t, ev[i][0])
            ext = ev[i][1]
            i += 1
            n = edges[-1]
            pad()
            if req[0] == "edge" and edges[-1] != n:
                req = dev.send((t, edges[-1][1]))
            continue
        t = stop
        if t >= end:
            break
        req = dev.send(edges[-1][1] if req[0] == "until" else None)
    return Run(bus, edges, driven, out)


def model_run(name, clk, err=0.0, release=0.0, tw_us=1600.0, wrong=None, seed=1):
    bus = schedule(name, clk, seed)
    rng = random.Random(name)
    out = []
    e = (lambda: rng.uniform(-abs(err[0]), abs(err[0]))) if isinstance(err, tuple) else (lambda: err)
    return simulate(bus, device(clk, bus.feed, out, e, release, tw_us, wrong), out)


# (error of the output edges, of the release, write cycle in us)
CORNERS = [(0.0, 0.0, 1600.0), (0.24, 0.24, 1995.0), (-0.24, -0.24, 1215.0), (0.24, -0.24, 1600.0),
           (-0.24, 0.24, 1600.0), ((0.24,), 0.1, 1400.0)]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_uni_o_selfcheck_model(clk_hz):
    """Right devices at both ends and in the middle of every limit pass every
    check; the broken copies of each fail."""
    for name in ALL:
        for err, rel, tw in CORNERS:
            if name in ("drift", "jitter"):           # the device's own estimate of the grid needs room here
                err = (0.1,) if isinstance(err, tuple) else err * 0.4
                rel *= 0.4
            for seed in (1, 2, 3):
                check_all(model_run(name, clk_hz, err, rel, tw, seed=seed))
    for err, rel, tw in CORNERS:
        refuse_all(model_run("basic", clk_hz, err, rel, tw))


@pytest.mark.parametrize("wrong,name", [
    ("ignores a flat bit", "corrupted"), ("answers 0xA1", "others"), ("answers in a write cycle", "status"),
    ("never writes", "basic"), ("holds the line after the last SAK", "basic"), ("lsb first", "long"),
    ("period from the header only", "drift")])
def test_uni_o_selfcheck_faults(wrong, name):
    """A device with one fault does not pass the session meant for it."""
    check_all(model_run(name, C60))                   # without the fault it does
    run = model_run(name, C60, wrong=wrong)
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        check_all(run)


@pytest.mark.parametrize("err,rel,tw,check", [
    (0.27, 0.0, 1600.0, check_edges), (-0.27, 0.0, 1600.0, check_edges),
    (0.0, 0.27, 1600.0, check_drive), (0.0, 0.0, 950.0, check_wire), (0.0, 0.0, 2200.0, check_wire)])
def test_uni_o_selfcheck_limits(err, rel, tw, check):
    """Just outside a limit of TASK.md fails."""
    run = model_run("basic", C60, err, rel, tw)
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        check(run)


def half_bits(text):
    """Levels from a string of half bits."""
    return [int(c) for c in text if c in "01"]


def test_uni_o_selfcheck_vectors():
    """The source's drawings: Figure 3-2 (start header) and Figure 3-1 (device
    address 1 0 1 0 0 0 0 0, MAK, SAK) as half-bit levels, and Table 4-1's
    codes, through the encoder and the decoder."""
    fig_header = half_bits("10 01 10 01 10 01 10 01  01")      # 0 1 0 1 0 1 0 1, MAK
    fig_address = half_bits("01 10 01 10 10 10 10 10  01")     # 1 0 1 0 0 0 0 0, MAK
    clk, r = C60, 100_000
    b = Bus(clk, 0)
    power_up(b)
    t0 = b.t + b.us(5)                                          # after the low pulse
    b.command(r, tx(ADDR))
    ln = Line(b.events())
    T = clk / r
    assert ln.level(t0 - b.us(6)) == 1 and ln.level(t0 - b.us(1)) == 0      # TSS high, THDR low
    assert [ln.level(t0 + (i + .5) * T / 2) for i in range(18)] == fig_header
    assert [ln.level(t0 + (20 + i + .5) * T / 2) for i in range(18)] == fig_address
    table = {"0000 0011": 0x03, "0000 0110": 0x06, "0110 1100": 0x6C, "1001 0110": 0x96, "1001 0001": 0x91,
             "0000 0101": 0x05, "0110 1110": 0x6E, "0110 1101": 0x6D, "0110 0111": 0x67}
    assert {int(k.replace(" ", ""), 2) for k in table} == set(table.values()) == COMMANDS
    # the decoder on a waveform written out from the drawings: standby pulse,
    # header, NoSAK, 0xA0 MAK SAK, then each code of the table with NoMAK SAK
    for text, code in table.items():
        lv = [(0, 0), (6000, 1), (6000 + 36000, 0)]
        t = 6000 + 36000 + 300
        man = {"0": "10", "1": "01"}
        halves = fig_header + [1, 1] + fig_address + [0, 1]
        halves += half_bits("".join(man[c] for c in text if c != " ")) + [1, 0] + [0, 1]
        for h in halves:
            lv.append((t, h))
            t += 300
        lv.append((t, 1))
        edges = [x for i, x in enumerate(lv) if i == 0 or lv[i - 1][1] != x[1]]
        assert decode_wire(edges, C60) == [[(0xA0, "M", True), (code, "N", True)]]


def test_uni_o_selfcheck_null(tmp_path):
    """A firmware that only halts fails; and the master's schedule arrives on
    the pad as made (nothing else drives it)."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    run = run_fw("basic", C60, str(null))
    want = run.bus.events()
    got = [x for x in run.edges if x[0] > 0]
    assert len(got) == len(want) and all(abs(g[0] - w[0]) <= 1 and g[1] == w[1] for g, w in zip(got, want))
    for check in (check_wire, check_reports, check_drive, check_edges):
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            check(run)


# ------------------------------------------------------------ the RTL case

def rtl_session(b):
    r = 100_000
    b.low(20)
    b.high(STANDBY_US)
    b.do(r, READ, 0x02, 0xC5, n=2); b.high(10)
    b.do(r, WREN); b.high(10)
    b.do(r, WRITE, 0x01, 0x3E, 0x96, 0x0F)


ALL_RTL = {"rtl": rtl_session}


def _words():
    try:
        return pj.assemble(pj.fw_path(FW), C60, max_words=512)[2]
    except OSError:
        return 512


def rtl_case(clk_hz=C60):
    """A READ of two bytes, WREN and a WRITE of two bytes at 100 kbit/s."""
    b = Bus(clk_hz, "rtl")
    rtl_session(b)
    b.t += b.us(250)                                  # the host fetches the last reports
    m = Master(b)

    def check(rig):
        check_all(Run(b, rig.edges(SCIO), m.driven, list(rig.out[0])))

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(b.feed), models=[m], cycles=int(b.t),
                pins={"scio": SCIO}, max_words=512 if _words() > 256 else 256, drain=True, check=check)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_uni_o_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way the RTL bench runs it."""
    fw()
    case = rtl_case(clk_hz)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_uni_o_selfcheck_rtl_case():
    """The RTL case is short enough, and a right device passes its check."""
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 170_000
    b = Bus(C60, "rtl")
    rtl_session(b)
    b.t += b.us(250)
    out = []
    run = simulate(b, device(C60, b.feed, out, lambda: 0.1, 0.1, 1600.0), out)
    check_all(run)
    assert len(out) == 24
