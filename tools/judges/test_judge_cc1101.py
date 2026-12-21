"""Judge T2-19, `cc1101` (Texas Instruments CC1101 sub-GHz transceiver,
datasheet SWRS061I), tier 2: sigrok's stacked decoder `cc1101` on `spi`.

Keyer is the SPI master (the radio's microcontroller). It runs the host's
transactions on uo5 SCLK, uo6 SI, uo7 CSn and reads the radio's SO on ui3.
The radio is the Python model below (`Radio`, the register file, FIFOs,
PATABLE, strobes and status byte; `RadioPins`, the same on the pins): it
answers the status byte and register values on SO, holds SO high (CHIP_RDYn)
after CSn falls while it wakes from SLEEP/XOFF or finishes an SRES, and
records any SCLK edge clocked before it was ready. The firmware puts every
byte it read on SO in its outbox.

What the judge checks (TASK.md states each rule):
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: `spi` (mode 0, MSB first, CS# active low) and `cc1101` read the
  host's transactions and the model's answers, with no warning annotation
  in either layer; the outbox holds the bytes the model put on SO;
- timing: the SPI rules of TASK.md, on the edges in core cycles;
- broken: an edited copy of the recording reads differently;
- self-checks without firmware.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "cc1101.s"
SCLK, SI, CSN = 21, 22, 23        # uo5, uo6, uo7 (bench pins, F-007)
SO = 11                           # ui3
PINS = {"sclk": SCLK, "si": SI, "csn": CSN, "so": SO}
STACK = ["spi:clk=sclk:miso=so:mosi=si:cs=csn:cpol=0:cpha=0:bitorder=msb-first:wordsize=8",
         "cc1101"]

PHASE_NS = 2000       # each SCLK phase, CSn-to-SCLK, SCLK-to-CSn, CSn high: >= 2 us
SETUP_NS = 1000       # SI settled before each SCLK rise
TOL = 2               # cycles the judge allows below each minimum
WAKE_NS = 150_000     # SO high after CSn falls in SLEEP or XOFF (KT19.9)
SRES_NS = 50_000      # SO high after an SRES header (model's choice; SWRS061 gives none)
START_NS = 50_000     # budget: from reset to the first transaction
BYTE_NS = 40_000      # budget: per byte on the wire (32 us at 250 kHz)
TRANS_NS = 30_000     # budget: per transaction (CSn, chip ready, gaps)

# SWRS061I Table 42 (KT19.11). 0x37 is not a strobe.
STROBES = {0x30: "SRES", 0x31: "SFSTXON", 0x32: "SXOFF", 0x33: "SCAL", 0x34: "SRX",
           0x35: "STX", 0x36: "SIDLE", 0x38: "SWOR", 0x39: "SPWD", 0x3A: "SFRX",
           0x3B: "SFTX", 0x3C: "SWORRST", 0x3D: "SNOP"}
STROBE_ADDR = {v: k for k, v in STROBES.items()}
IDLE, RX, TX, FSTXON = 0, 1, 2, 3          # status byte STATE (KT19.6)
MARC = {IDLE: 0x01, RX: 0x0D, TX: 0x13, FSTXON: 0x12}    # MARCSTATE values (KT19.12)


# ---------------------------------------------------------------- the radio

class Radio:
    """The CC1101 at byte level: one CSn-low window at a time.

    cs_fall(); first_status(rw) after the header's first bit; byte(b) after
    each whole byte on SI, returning the next byte to put on SO (None: the
    next byte is a header, whose status waits for its R/W bit); cs_rise().
    """

    def __init__(self, seed=1101):
        self.rng = random.Random(seed)
        self.init_regs = [self.rng.randrange(256) for _ in range(0x2F)]
        self.init_pa = [self.rng.randrange(256) for _ in range(8)]
        self.misc = {a: self.rng.randrange(256) for a in range(0x30, 0x3E)}
        self.misc[0x30] = 0x00                  # PARTNUM (KT19.13)
        self.misc[0x31] = 0x14                  # VERSION (KT19.13)
        self.asleep = None
        self.reset()

    def reset(self):
        self.regs = list(self.init_regs)
        self.pa = list(self.init_pa)
        self.tx, self.rx = [], []
        self.state = IDLE
        self.sleep_at_rise = None
        self.pa_i = 0
        self.hdr = None
        self.sres = False

    # CSn
    def cs_fall(self):
        """Returns True if the chip was asleep (SO stays high while it wakes)."""
        self.hdr = None
        if self.asleep:
            if self.asleep == "SLEEP":           # FIFOs flushed, PATABLE 1-7 and TEST lost
                self.tx, self.rx = [], []
                self.pa[1:] = [0] * 7
                self.regs[0x29:0x2F] = self.init_regs[0x29:0x2F]
            self.asleep = None
            self.state = IDLE
            return True
        return False

    def cs_rise(self):
        self.hdr = None
        self.pa_i = 0
        if self.sleep_at_rise:
            self.asleep, self.sleep_at_rise = self.sleep_at_rise, None

    # bytes
    def status(self, rw):
        n = len(self.rx) if rw else 64 - len(self.tx)
        return (self.state << 4) | min(n, 15)

    def first_status(self, rw):
        return self.status(rw)

    def byte(self, b):
        if self.hdr is None:
            rw, burst, addr = b >> 7, (b >> 6) & 1, b & 0x3F
            if 0x30 <= addr <= 0x3D and not burst:
                self.strobe(addr)
                return None
            self.hdr, self.k = b, 0
            return self.out()
        rw, burst, addr = self.hdr >> 7, (self.hdr >> 6) & 1, self.hdr & 0x3F
        if addr == 0x3F:
            if rw:
                if self.rx:
                    self.rx.pop(0)
            elif len(self.tx) < 64:
                self.tx.append(b)
        elif addr == 0x3E:
            if not rw:
                self.pa[self.pa_i] = b
            self.pa_i = (self.pa_i + 1) % 8
        elif addr < 0x2F and not rw and addr + self.k < 0x2F:
            self.regs[addr + self.k] = b
        self.k += 1
        if not burst:
            self.hdr = None
            return None
        return self.out()

    def out(self):
        rw, addr = self.hdr >> 7, self.hdr & 0x3F
        if not rw:
            return self.status(0)
        if addr == 0x3F:
            return self.rx[0] if self.rx else 0x00
        if addr == 0x3E:
            return self.pa[self.pa_i]
        if addr >= 0x30:
            return self.status_reg(addr)
        return self.regs[addr + self.k] if addr + self.k < 0x2F else 0x00

    def status_reg(self, addr):
        if addr == 0x35:
            return MARC[self.state]
        if addr == 0x3A:
            return len(self.tx)
        if addr == 0x3B:
            return len(self.rx)
        return self.misc[addr]

    def strobe(self, addr):
        name = STROBES.get(addr)
        if name == "SRES":
            self.reset()
            self.sres = True
        elif name == "SFSTXON":
            self.state = FSTXON
        elif name in ("SXOFF", "SPWD"):
            self.sleep_at_rise = "XOFF" if name == "SXOFF" else "SLEEP"
        elif name == "SRX":
            self.state = RX
            self.rx += [self.rng.randrange(256) for _ in range(min(6, 64 - len(self.rx)))]
        elif name == "STX":
            self.state = TX
        elif name in ("SIDLE", "SCAL"):
            self.state = IDLE
        elif name == "SFRX":
            self.rx = []
        elif name == "SFTX":
            self.tx = []
        # SWOR, SWORRST, SNOP: no change in this model

    # a whole transaction, offline
    def transaction(self, header, si):
        """The bytes the radio puts on SO for one CSn-low window."""
        self.cs_fall()
        so = [self.first_status(header >> 7)]
        nxt = self.byte(header)
        for b in si:
            so.append(nxt if nxt is not None else self.status(b >> 7))
            nxt = self.byte(b)
        self.sres = False
        self.cs_rise()
        return so


class RadioPins:
    """The radio on the pins, a Rig model (rig.cycle, rig.level, rig.set_ext,
    rig.cycles only). SO is high while CSn is high (the line's idle level in
    this model), goes low when the chip is ready after CSn falls, and changes
    one cycle after each falling SCLK edge (mode 0)."""

    def __init__(self, radio=None):
        self.radio = radio or Radio()
        self.prev = None
        self.ready_at = None        # cycle SO may go low; None: ready (or CSn high)
        self.busy_until = -1
        self.nbits = self.sr = 0
        self.cur = None
        self.win_in, self.win_out = [], []
        self.log = []               # [(bytes on SI, bytes on SO)] per CSn-low window
        self.errors = []

    def _so(self, rig, v):
        rig.set_ext(SO, v)
        self.so = v

    def __call__(self, rig):
        c = rig.cycle
        cs, ck, si = rig.level(CSN), rig.level(SCLK), rig.level(SI)
        if self.prev is None:
            self.prev = (1, 0)
            self.so = None
            if cs:
                self._so(rig, 1)
        pcs, pck = self.prev
        self.prev = (cs, ck)
        if cs != pcs:
            if cs == 0:
                self._fall(rig, c)
            else:
                self._rise(rig, c)
        elif cs == 0 and ck != pck:
            if ck:
                self._clk_rise(rig, c, si)
            else:
                self._clk_fall(rig)
        if cs == 0 and self.ready_at is not None and c >= self.ready_at:
            self.ready_at = None
            if self.nbits == 0:
                self._so(rig, 0)

    def _fall(self, rig, c):
        woke = self.radio.cs_fall()
        self.nbits = self.sr = 0
        self.cur = None
        self.win_in, self.win_out = [], []
        at = c
        if woke:
            at = c + rig.cycles(WAKE_NS)
        at = max(at, self.busy_until)
        if at > c:
            self.ready_at = at
            self._so(rig, 1)
        else:
            self.ready_at = None
            self._so(rig, 0)                    # CHIP_RDYn, bit 7 of the status byte

    def _rise(self, rig, c):
        if self.nbits:
            self.errors.append("cycle %d: CSn rose after %d bits of a byte" % (c, self.nbits))
        if self.win_in:
            self.log.append((self.win_in, self.win_out))
        self.radio.cs_rise()
        self.ready_at = None
        self.nbits = self.sr = 0
        self._so(rig, 1)

    def _clk_rise(self, rig, c, si):
        if self.ready_at is not None:
            self.errors.append("cycle %d: SCLK rose while SO was high (CHIP_RDYn)" % c)
        self.sr = ((self.sr << 1) | si) & 0xFF
        self.nbits += 1
        if self.nbits == 1 and self.cur is None:
            self.cur = self.radio.first_status(si)
        if self.nbits == 8:
            b = self.sr
            self.win_in.append(b)
            self.win_out.append(self.cur)
            self.cur = self.radio.byte(b)
            if self.radio.sres:
                self.radio.sres = False
                self.busy_until = c + 1 + rig.cycles(SRES_NS)
                self.ready_at = self.busy_until
            self.nbits = self.sr = 0

    def _clk_fall(self, rig):
        if self.ready_at is not None:
            self._so(rig, 1)
        elif self.nbits == 0:
            self._so(rig, (self.cur >> 7) & 1 if self.cur is not None else 0)
        else:
            self._so(rig, (self.cur >> (7 - self.nbits)) & 1)


# ---------------------------------------------------------------- transactions

def _rnd(rng, n):
    return [rng.randrange(256) for _ in range(n)]


def _make(kind, rng, radio):
    """One (header, SI bytes) of a kind, valid for the radio's state, or a
    list of them when the state needs a strobe first."""
    if kind == "write":
        return [(rng.randrange(0x2F), _rnd(rng, 1))]
    if kind == "burst_write":
        n = rng.randrange(2, 9)
        return [(0x40 | rng.randrange(0x2F - n + 1), _rnd(rng, n))]
    if kind == "read":
        return [(0x80 | rng.randrange(0x2F), [0])]
    if kind == "burst_read":
        n = rng.randrange(2, 9)
        return [(0xC0 | rng.randrange(0x2F - n + 1), [0] * n)]
    if kind == "status_read":
        return [(0xC0 | rng.randrange(0x30, 0x3E), [0])]
    if kind == "patable_write":
        return [(0x3E, _rnd(rng, 1))] if rng.random() < 0.3 else [(0x7E, _rnd(rng, rng.randrange(2, 9)))]
    if kind == "patable_read":
        return [(0xBE, [0])] if rng.random() < 0.3 else [(0xFE, [0] * rng.randrange(2, 9))]
    if kind == "fifo_write":
        n = min(rng.randrange(1, 9), 64 - len(radio.tx))
        return [(0x3F if n == 1 else 0x7F, _rnd(rng, n))]
    if kind == "fifo_read":
        pre, avail = [], len(radio.rx)
        if not avail:
            pre, avail = [(0x34, [])], 6                         # SRX first (6 bytes arrive)
        n = min(rng.randrange(1, 7), avail)
        return pre + [(0xBF if n == 1 else 0xFF, [0] * n)]
    if kind in ("sleep", "flush"):
        pre = [] if radio.state == IDLE else [(0x36 | (rng.randrange(2) << 7), [])]   # SIDLE first
        if kind == "sleep":
            return pre + [(STROBE_ADDR[rng.choice(("SPWD", "SXOFF"))], [])]
        return pre + [(STROBE_ADDR[rng.choice(("SFRX", "SFTX"))] | (rng.randrange(2) << 7), [])]
    if kind == "sres":
        return [(0x30, [])]
    if kind == "strobe":
        name = rng.choice(("SFSTXON", "SCAL", "SRX", "STX", "SIDLE", "SWORRST", "SNOP"))
        return [(STROBE_ADDR[name] | (rng.randrange(2) << 7), [])]
    raise ValueError(kind)


KINDS = ["write", "burst_write", "read", "burst_read", "status_read", "patable_write",
         "patable_read", "fifo_write", "fifo_read", "strobe", "sleep", "sres", "flush"]


def transactions(seed=19, extra=6):
    """[(header, SI bytes, SO bytes)]: every kind once and `extra` random
    ones in a shuffled order, then a status read of VERSION (so that a
    final SPWD, SXOFF or SRES is followed by a wake); SO from the model."""
    rng = random.Random(seed)
    radio = Radio()
    plan = KINDS + [rng.choice(KINDS[:10]) for _ in range(extra)]
    rng.shuffle(plan)
    out = []
    for kind in plan + ["version"]:
        for h, si in (_make(kind, rng, radio) if kind != "version" else [(0xF1, [0])]):
            out.append((h, si, radio.transaction(h, si)))
    return out


# rtl_case: a burst write of FREQ2..FREQ0, a read of FREQ1, a status read of
# VERSION, and the STX strobe: 13 inbox bytes, 9 outbox bytes.
RTL_TXS = [(0x4D, [0x10, 0xB1, 0x3B]), (0x8E, [0x00]), (0xF1, [0x00]), (0x35, [])]


def with_so(txs):
    radio = Radio()
    return [(h, list(si), radio.transaction(h, si)) for h, si in txs]


def inbox(txs):
    out = []
    for h, si, _ in txs:
        out += [h, len(si)] + list(si)
    return out


def outbox(txs):
    return [b for _, _, so in txs for b in so]


def budget_ns(txs):
    """The run length the judge gives a set of transactions (TASK.md)."""
    t = START_NS
    asleep = False
    for h, si, _ in txs:
        t += TRANS_NS + BYTE_NS * (1 + len(si))
        if asleep:
            t += WAKE_NS
        asleep = h in (STROBE_ADDR["SPWD"], STROBE_ADDR["SXOFF"])
        if h & 0x7F == 0x30:
            t += SRES_NS
    return t


# ---------------------------------------------------------------- expected decode

def kind_of(h):
    addr = h & 0x3F
    if 0x30 <= addr <= 0x3D:
        return "Strobe" if not h & 0x40 else "Status read"
    return {0x00: "Write", 0x40: "Burst write", 0x80: "Read", 0xC0: "Burst read"}[h & 0xC0]


def expected(txs):
    """(commands, status bytes) the decoder should show."""
    cmds, status = [], []
    for h, si, so in txs:
        status.append(so[0])
        k = kind_of(h)
        if k == "Strobe":
            cmds.append(("Strobe", h & 0x3F))
        else:
            cmds.append((k, h & 0x3F, tuple(si if not h & 0x80 else so[1:])))
    return cmds, status


_STROBE = re.compile(r"^Strobe (\w+)$")
_DATA = re.compile(r"^(Read|Write|Burst read|Burst write|Status read): \S+ \(([0-9A-F]{2})\) = "
                   r"([0-9A-F]{2}(?: [0-9A-F]{2})*)$")
_STATUS = re.compile(r"^Status = ([0-9A-F]{2})")


def is_problem(a):
    return "arning" in a.row or "other" in a.row.lower() or "rror" in a.text


def decoded(vcd):
    """(commands, status bytes, problems, unparsed): what sigrok's spi and
    cc1101 read in a recording."""
    anns = pj.decode(vcd, STACK)
    cmds, status, problems, unparsed = [], [], [], []
    for a in anns:
        if is_problem(a):
            problems.append(a)
            continue
        if not a.pd.startswith("cc1101"):
            continue
        m = _STROBE.match(a.text)
        if m:
            cmds.append(("Strobe", STROBE_ADDR.get(m.group(1), m.group(1))))
            continue
        m = _DATA.match(a.text)
        if m:
            cmds.append((m.group(1), int(m.group(2), 16),
                         tuple(int(x, 16) for x in m.group(3).split())))
            continue
        m = _STATUS.match(a.text)
        if m:
            status.append(int(m.group(1), 16))
            continue
        unparsed.append(a)
    return cmds, status, problems, unparsed


def assert_decodes(vcd, txs):
    cmds, status, problems, unparsed = decoded(vcd)
    want_cmds, want_status = expected(txs)
    assert not problems, "warning annotations: %s" % (problems[:5],)
    assert not unparsed, "annotations the judge cannot read: %s" % (unparsed[:5],)
    assert cmds == want_cmds, "sent %s\nsigrok read %s" % (want_cmds, cmds)
    assert status == want_status, "status bytes %s, sigrok read %s" % (
        [hex(x) for x in want_status], [hex(x) for x in status])


# ---------------------------------------------------------------- timing

def _level(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def timing_problems(sig, clk_hz, n_trans=None):
    """The SPI rules of TASK.md on {name: [(cycle, level)]}; [] when met."""
    def cyc(ns):
        return int(round(ns * clk_hz / 1e9))
    G, S = cyc(PHASE_NS) - TOL, cyc(SETUP_NS) - TOL
    cs, ck, si, so = sig["csn"], sig["sclk"], sig["si"], sig["so"]
    P = []
    if ck[0][1] != 0:
        P.append("SCLK not low at reset")
    rises = [c for c, v in cs[1:] if v == 1]
    falls = [c for c, v in cs[1:] if v == 0]
    if not rises:
        return P + ["CSn never rose"]
    r0 = rises[0]
    ck_e = ck[1:]
    if any(c <= r0 for c, _ in ck_e):
        P.append("SCLK edge before CSn first rose (cycle %d)" % ck_e[0][0])
    wins = []
    for f in falls:
        if f < r0:
            continue
        r = next((x for x in rises if x > f), None)
        if r is None:
            P.append("CSn still low at the end (fell at cycle %d)" % f)
            r = 1 << 62
        wins.append((f, r))
    for r in rises:
        f = next((x for x in falls if x > r), None)
        if f is not None and f - r < G:
            P.append("CSn high for %d cycles at cycle %d (minimum %d)" % (f - r, r, G + TOL))
    inside = set()
    for f, r in wins:
        E = [(c, v) for c, v in ck_e if f < c < r]
        inside.update(c for c, _ in E)
        if not E:
            P.append("no SCLK edge while CSn low at cycle %d" % f)
            continue
        if any(v != (1 - i % 2) for i, (c, v) in enumerate(E)) or len(E) % 16:
            P.append("window at cycle %d: %d SCLK edges, not whole bytes of rise-fall pairs"
                     % (f, len(E)))
        first = E[0][0]
        if first - f < G:
            P.append("first SCLK rise %d cycles after CSn fell at %d (minimum %d)" % (first - f, f, G + TOL))
        if _level(so, first) != 0:
            P.append("SCLK rose at cycle %d while SO was high (chip not ready)" % first)
        else:
            so_low = max([f] + [c for c, v in so[1:] if c <= first and v == 0])
            if first - so_low < G:
                P.append("first SCLK rise %d cycles after SO went low at %d (minimum %d)"
                         % (first - so_low, so_low, G + TOL))
        for (a, _), (b, _) in zip(E, E[1:]):
            if b - a < G:
                P.append("SCLK phase of %d cycles at cycle %d (minimum %d)" % (b - a, a, G + TOL))
        if r - E[-1][0] < G:
            P.append("CSn rose %d cycles after the last SCLK edge at %d (minimum %d)"
                     % (r - E[-1][0], E[-1][0], G + TOL))
        ck_rises = [c for c, v in E if v == 1]
        for c, _ in si[1:]:
            if not f <= c <= r:
                continue
            if _level(ck, c) != 0:
                P.append("SI changed at cycle %d while SCLK was high" % c)
                continue
            nxt = next((x for x in ck_rises if x >= c), None)
            if nxt is not None and nxt - c < S:
                P.append("SI changed %d cycles before the SCLK rise at %d (minimum %d)"
                         % (nxt - c, nxt, S + TOL))
    for c, _ in ck_e:
        if c > r0 and c not in inside:
            P.append("SCLK edge at cycle %d while CSn was high or changing" % c)
    if n_trans is not None and len(wins) != n_trans:
        P.append("%d CSn-low windows for %d transactions" % (len(wins), n_trans))
    return P


# ---------------------------------------------------------------- the judge's own master

class Sim:
    """A stand-in for pj.Rig for the judge's own waveform: a Python master
    drives SCLK, SI and CSn, the radio model drives SO. A level set in cycle
    c is on the pad from cycle c + 1, as on the Rig."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.lv = {p: 0 for p in PINS.values()}
        self.rec = {p: [(0, 0)] for p in PINS.values()}

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def level(self, pin):
        return self.lv[pin]

    def set_ext(self, pin, v):
        v = 1 if v else 0
        if self.lv[pin] != v:
            self.lv[pin] = v
            self.rec[pin].append((self.cycle + 1, v))

    def edges(self):
        return {n: self.rec[p] for n, p in PINS.items()}


def model_run(txs, clk_hz, wait_so=True):
    """The judge's master on the model radio: (edges, t_end, RadioPins)."""
    sim = Sim(clk_hz)
    radio = RadioPins()
    half = sim.cycles(PHASE_NS)

    def master():
        yield 2
        sim.set_ext(CSN, 1)
        yield half
        for h, si, _ in txs:
            sim.set_ext(CSN, 0)
            yield "so" if wait_so else 1
            yield half
            for b in [h] + list(si):
                for i in range(7, -1, -1):
                    sim.set_ext(SI, (b >> i) & 1)
                    yield half
                    sim.set_ext(SCLK, 1)
                    yield half
                    sim.set_ext(SCLK, 0)
            yield half
            sim.set_ext(CSN, 1)
            yield half

    gen = master()
    nxt, want_so = 0, False
    while True:
        radio(sim)
        if sim.cycle >= nxt and (not want_so or sim.level(SO) == 0):
            want_so = False
            try:
                w = next(gen)
            except StopIteration:
                break
            if w == "so":
                want_so, nxt = True, sim.cycle + 1
            else:
                nxt = sim.cycle + w
        sim.cycle += 1
    return sim.edges(), sim.cycle + half, radio


# ---------------------------------------------------------------- firmware runs

_RUNS = {}


def run_fw(clk_hz, path=None, txs=None):
    """The firmware on the golden model with the radio model: (rig, radio, txs)."""
    key = (clk_hz, path)
    if txs is None and key in _RUNS:
        return _RUNS[key]
    txs = txs or transactions()
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    radio = rig.add(RadioPins())
    rig.send(inbox(txs))
    rig.run(cycles=rig.cycles(budget_ns(txs)))
    _RUNS[key] = (rig, radio, txs)
    return _RUNS[key]


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (the writer's hand-in)" % pj.fw_path(FW))


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_cc1101_fits(clk_hz):
    need_fw()
    with open(pj.fw_path(FW)) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M | re.I), \
            "cc1101.s must set .equ CLK_HZ, 60000000"
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    # with no -D too; no LATE, UNBOUNDED or LIMIT line, even a waived one
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW),
                        "--check-timing"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    for line in (report + "\n" + p.stdout + p.stderr).splitlines():
        assert not re.match(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", line), line


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_cc1101_decodes(clk_hz, tmp_path):
    need_fw()
    rig, radio, txs = run_fw(clk_hz)
    assert not radio.errors, radio.errors[:5]
    assert radio.log == [([h] + list(si), so) for h, si, so in txs], \
        "the model saw %s" % [[hex(b) for b in w] for w, _ in radio.log]
    assert_decodes(rig.vcd(tmp_path / "cc.vcd", PINS), txs)
    assert rig.out[0] == outbox(txs), "outbox %s, the model sent %s on SO" % (
        bytes(rig.out[0]).hex(), bytes(outbox(txs)).hex())


def test_cc1101_timing():
    """The SPI rules of TASK.md, measured on the firmware's edges at 60 MHz
    (the decoder checks none of them)."""
    need_fw()
    rig, radio, txs = run_fw(pj.CLOCKS[0])
    sig = {n: rig.edges(p) for n, p in PINS.items()}
    P = timing_problems(sig, rig.clk_hz, len(txs))
    assert not P, P[:8]
    assert not radio.errors, radio.errors[:5]


def _broken(sig, txs):
    """SI inverted over the first data byte of the first write: the decoder
    must then read another value."""
    i = next(i for i, (h, si, _) in enumerate(txs) if si and not h & 0x80)
    cs = sig["csn"]
    falls = [c for c, v in cs[1:] if v == 0 and c > next(c for c, v in cs[1:] if v == 1)]
    f = falls[i]
    rises = [c for c, v in sig["sclk"][1:] if v == 1 and c > f]
    return pj.invert(sig["si"], rises[8] - 5, rises[15] + 5)


@pj.need_sigrok()
def test_cc1101_broken(tmp_path):
    need_fw()
    rig, _, txs = run_fw(pj.CLOCKS[0])
    sig = {n: rig.edges(p) for n, p in PINS.items()}
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges={"si": _broken(sig, txs)})
    cmds, status, _, _ = decoded(vcd)
    assert (cmds, status) != expected(txs)


@pj.need_sigrok()
def test_cc1101_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    txs = transactions()
    sig, t_end, radio = model_run(txs, clk)
    assert not radio.errors, radio.errors[:5]
    assert radio.log == [([h] + list(si), so) for h, si, so in txs]
    assert not timing_problems(sig, clk, len(txs))
    assert t_end <= int(budget_ns(txs) * clk / 1e9), "the judge's master overruns its own budget"
    assert_decodes(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end), txs)
    # a broken copy reads differently
    vcd = pj.write_vcd(tmp_path / "mb.vcd", clk, dict(sig, si=_broken(sig, txs)), t_end)
    cmds, status, _, _ = decoded(vcd)
    assert (cmds, status) != expected(txs)
    # a master that does not wait for SO low after CSn falls fails the timing
    sig2, _, radio2 = model_run(txs, clk, wait_so=False)
    assert radio2.errors
    assert any("SO was high" in p for p in timing_problems(sig2, clk, len(txs)))


@pj.need_sigrok()
def test_cc1101_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, _, txs = run_fw(pj.CLOCKS[0], str(null))
    with pytest.raises(AssertionError):
        assert_decodes(rig.vcd(tmp_path / "n.vcd", PINS), txs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): four transactions,
    13 inbox bytes. SCLK is 250 kHz at every clock."""
    clk = clk_hz
    txs = with_so(RTL_TXS)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            assert_decodes(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), txs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(txs), models=[RadioPins()],
                cycles=int(round(budget_ns(txs) * clk / 1e9)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_cc1101_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
