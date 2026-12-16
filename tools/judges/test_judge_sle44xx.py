"""Judge of catalogue protocol 3: an SLE 4432/4442 memory card emulator
(sigrok decoder `sle44xx`). Keyer is the card; the judge plays the card
reader (protomodels_sle44xx.Reader) on the pins and the host behind the
card (the inbox supplies the ATR, the memory bytes the reader asks for and
the processing lengths; the outbox reports the commands received).

Pins (bench set, F-007): RST on ui3 (pin 11), CLK on ui4 (pin 12), I/O on
uio4 (pin 4, open drain, pull-up). The reader clocks at 38 to 50 kHz (half
periods drawn per pulse), one stretch at about 20 kHz.

What it checks:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's `sle44xx` reads the ATR, every command, the outgoing
  bytes and each processing length; the judge's own wire decoder and the
  reader read the same; the outbox holds the commands;
- timing: every change of the card's drive comes at most 2.5 us after the
  CLK falling edge (or RST edge) that calls for it and never while CLK is
  high; the card never drives I/O high (open drain);
- broken: a recording with one ATR bit inverted does not decode the same;
- self-checks without firmware: the judge's own card waveform passes, an
  inverted bit and a slow card fail; a firmware that only halts fails.
"""

import functools
import os
import random
import re
import sys
import tempfile
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from protomodels_sle44xx import US, Reader, decode_wire  # noqa: E402

FW = "sle44xx.s"
RST, CLK, IO = 11, 12, 4            # ui3, ui4, uio4
PINS = {"rst": RST, "clk": CLK, "io": IO}
STACK = ["sle44xx:rst=rst:clk=clk:io=io"]
ATR = bytes([0xA2, 0x13, 0x10, 0x91])   # K3.12: Structure 1 ATR header
T_VALID_NS = 2500                   # K3.8: t7, t8, t9, t13, t17, t19


# ---------------------------------------------------------------- the plan

class Plan:
    """A reader script, the host bytes for it, and what each decoder must
    read back."""

    def __init__(self):
        self.script = []
        self.inbox = bytearray(ATR)
        self.cmds = bytearray()       # the outbox: control, address, data per command
        self.log = []                 # Reader.log
        self.wire = []                # decode_wire
        self.ops = []                 # sigrok operations row: str or compiled regex
        self.syms = {"Reset": 0, "Interrupt": 0, "Start": 0, "Stop": 0}

    def reset(self, nclk=32):
        self.script.append(("reset", nclk))
        got = ATR[:nclk // 8]
        self.log.append(("atr", got))
        self.wire.append(("reset",))
        self.syms["Reset"] += 1
        if got:
            self.wire.append(("atr", got))
            self.ops.append("Answer To Reset: " + got.hex(" "))

    def brk(self):
        self.script.append(("break",))
        self.wire.append(("break",))
        self.syms["Interrupt"] += 1

    def _cmd(self, ctrl, addr, data):
        self.cmds += bytes([ctrl, addr, data])
        self.wire.append(("cmd", ctrl, addr, data))
        self.syms["Start"] += 1
        self.syms["Stop"] += 1
        self.ops.append(CMD_TEXT[ctrl].format(addr=addr, data=data))

    def read(self, ctrl, addr, data, payload):
        n = 256 - addr if ctrl == 0x30 else 4
        assert len(payload) == n
        self._cmd(ctrl, addr, data)
        self.script.append(("cmd", ctrl, addr, data, n))
        self.inbox += payload
        self.log.append(("out", bytes(payload)))
        self.wire.append(("out", bytes(payload)))
        self.ops.append("Outgoing: " + bytes(payload).hex(" "))

    def proc(self, ctrl, addr, data, m, brk=None):
        self._cmd(ctrl, addr, data)
        self.inbox.append(m)
        if brk is None:
            self.script.append(("proc", ctrl, addr, data, m + 4))
            self.log.append(("proc", m, True))
            self.wire.append(("proc", m, True))
            # The decoder counts the release of I/O as one more clock.
            self.ops.append(re.compile(r"Processing: [0-9.]+ ms, %d clocks, I/O 1$" % (m + 1)))
        else:
            self.script.append(("proc", ctrl, addr, data, m + 4, brk))
            self.log.append(("proc", brk, False))
            self.wire.append(("proc", brk, False))
            self.ops.append(re.compile(r"Processing: [0-9.]+ ms, %d clocks, I/O 0$" % brk))
            self.brk_after()

    def brk_after(self):
        self.wire.append(("break",))
        self.syms["Interrupt"] += 1


CMD_TEXT = {
    0x30: "read main memory, addr {addr:02x}",
    0x31: "read security memory",
    0x33: "compare verification data, addr {addr:02x}, data {data:02x}",
    0x34: "read protection memory, addr {addr:02x}",
    0x38: "update main memory, addr {addr:02x}, data {data:02x}",
    0x39: "update security memory, addr {addr:02x}, data {data:02x}",
    0x3C: "write protection memory, addr {addr:02x}, data {data:02x}",
}


def plan():
    """The judged session: a reset cut short by a break, a full reset, reads
    of the last 1 to 8 bytes of main memory, the protection and security
    memories, processing commands (one broken off), a second reset and a
    read at about 20 kHz. Random content, fixed seed."""
    rng = random.Random(3)
    p = Plan()

    def rb(n):
        return bytes(rng.randrange(256) for _ in range(n))

    p.reset(12)
    p.brk()
    p.reset()
    for _ in range(2):
        n = rng.randint(1, 8)
        p.read(0x30, 256 - n, rng.randrange(256), rb(n))
    p.read(0x34, rng.randrange(256), rng.randrange(256), rb(4))
    p.proc(0x38, rng.randrange(256), rng.randrange(256), rng.randint(2, 40))
    for _ in range(2):
        n = rng.randint(1, 8)
        p.read(0x30, 256 - n, rng.randrange(256), rb(n))
    p.read(0x31, rng.randrange(256), rng.randrange(256), rb(4))
    p.proc(0x33, 1, rng.randrange(256), 3)
    p.proc(0x39, 0, rng.randrange(256), 124)
    p.proc(0x3C, rng.randrange(32), rng.randrange(256), 124, brk=10)
    p.reset()
    p.script.append(("slow", 2.5))
    p.read(0x30, 256 - 2, rng.randrange(256), rb(2))
    p.script.append(("slow", 1.0))
    p.read(0x30, 256 - 8, rng.randrange(256), rb(8))
    return p


# ---------------------------------------------------------------- checks

def sigrok_problems(anns, p):
    """[] when sigrok's operations and symbols are exactly what the plan
    sent; otherwise what differs."""
    ops = [a.text for a in anns if a.row == "Operations"]
    out = []
    if len(ops) != len(p.ops):
        out.append("sigrok read %d operations, the plan has %d" % (len(ops), len(p.ops)))
    for i, (got, want) in enumerate(zip(ops, p.ops)):
        ok = want.match(got) if hasattr(want, "match") else got == want
        if not ok:
            out.append("operation %d: sigrok read %r, expected %r" % (i, got, getattr(want, "pattern", want)))
    syms = {}
    for a in anns:
        if a.row == "Symbols" and a.text in p.syms:
            syms[a.text] = syms.get(a.text, 0) + 1
    for k, v in p.syms.items():
        if syms.get(k, 0) != v:
            out.append("%d %s symbols, expected %d" % (syms.get(k, 0), k, v))
    bad = [a.text for a in anns if "unknown" in a.text or a.text.startswith("UNK")]
    if bad:
        out.append("unknown commands: %s" % bad[:3])
    return out


def sigrok_decode(rig, path, edges=None):
    return pj.decode(rig.vcd(path, PINS, edges=edges), STACK)


def wire_events(rig, edges=None):
    e = edges or {}
    return decode_wire(e.get("rst") or rig.edges(RST), e.get("clk") or rig.edges(CLK),
                       e.get("io") or rig.edges(IO))


def timing_faults(drive, rst, clk, clk_hz):
    """drive: [(cycle, pulling_low)] changes of the card's own drive of I/O.
    Each change must come at most 2.5 us after the last CLK falling edge or
    RST edge before it, and while CLK is low (K3.2, K3.8); 2.5 us after a
    RST rise the card has let I/O go (K3.7)."""
    lim = T_VALID_NS * clk_hz / 1e9
    marks = sorted([c for c, v in clk if v == 0 and c > 0] + [c for c, v in rst if c > 0])

    def level(edges, c):
        v = edges[0][1]
        for cc, vv in edges:
            if cc > c:
                break
            v = vv
        return v

    out = []
    j = 0
    for c, low in drive[1:]:
        while j < len(marks) and marks[j] <= c:
            j += 1
        t0 = marks[j - 1] if j else None
        if level(clk, c):
            out.append("cycle %d: the card %s I/O while CLK is high" % (c, "pulls" if low else "releases"))
        elif t0 is None or c - t0 > lim:
            out.append("cycle %d: the card %s I/O %s after the CLK or RST edge before it (at most %.1f us)"
                       % (c, "pulls" if low else "releases",
                          "never" if t0 is None else "%.2f us" % ((c - t0) * 1e6 / clk_hz), T_VALID_NS / 1000))
    for r in [c for c, v in rst if v == 1 and c > 0]:      # K3.7, t19: a RST rise releases I/O
        if level(drive, r + lim):
            out.append("cycle %d: I/O still pulled %.1f us after RST rose" % (r, T_VALID_NS / 1000))
    return out


# ---------------------------------------------------------------- Keyer runs

class Drive:
    """Records the core's drive of I/O: (cycle, pulling low), and any cycle
    at which it drives the pad high."""

    def __init__(self):
        self.tr = []
        self.high = []

    def __call__(self, rig):
        m = rig.m
        on = bool((m.uio_oe >> IO) & 1)
        if not self.tr or self.tr[-1][1] != on:
            self.tr.append((rig.cycle, on))
        if on and (m.uio_out >> IO) & 1 and len(self.high) < 5:
            self.high.append(rig.cycle)


def need_fw(path=None):
    path = path or pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("the firmware %s does not exist yet" % path, pytrace=False)
    return path


def run_fw(clk_hz, path=None):
    p = plan()
    rig = pj.Rig(need_fw(path), clk_hz)
    rd = rig.add(Reader(p.script, RST, CLK, IO, seed=7))
    mon = rig.add(Drive())
    rig.send(p.inbox)
    rig.run(until=lambda r: rd.done, limit=rig.cycles(rd.budget_ns()))
    return rig, rd, mon, p


@functools.lru_cache(maxsize=None)
def run_cached(clk_hz):
    return run_fw(clk_hz)


def content_problems(rig, rd, p):
    out = []
    if not rd.done:
        out.append("the reader's script did not finish")
    if rd.errors:
        out.append("reader: %s" % rd.errors[:3])
    if rd.log != p.log:
        out.append("the reader read " + _diff(rd.log, p.log))
    w = wire_events(rig)
    if w != p.wire:
        out.append("the wire decodes to " + _diff(w, p.wire))
    if hasattr(rig, "out") and bytes(rig.out[0]) != bytes(p.cmds):
        out.append("outbox %s, expected the commands %s" % (bytes(rig.out[0]).hex(), bytes(p.cmds).hex()))
    return out


def _fmt(evs):
    return [tuple(x.hex() if isinstance(x, (bytes, bytearray)) else x for x in e) for e in evs]


def _diff(got, want):
    """The first difference of two event lists, with a little context."""
    g, w = _fmt(got), _fmt(want)
    i = next((k for k, (a, b) in enumerate(zip(g, w)) if a != b), min(len(g), len(w)))
    return "%s from event %d, expected %s (%d events, expected %d)" % (g[i:i + 3], i, w[i:i + 3], len(g), len(w))


# ---------------------------------------------------------------- the judge's own card

class ModelRig:
    """A bare wire with the reader and the judge's card (no Keyer)."""

    edges = pj.Rig.edges
    vcd = pj.Rig.vcd
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.m = types.SimpleNamespace(cycle=0)
        self.ext = {RST: 0, CLK: 0, IO: 1}
        self.card_low = False
        self.models = []
        self.trace = [(0, self._pad())]

    @property
    def cycle(self):
        return self.m.cycle

    def _pad(self):
        io = self.ext[IO] and not self.card_low
        return (self.ext[RST] << RST) | (self.ext[CLK] << CLK) | (int(io) << IO)

    def level(self, pin):
        return (self._pad() >> pin) & 1

    def set_ext(self, pin, v):
        self.ext[pin] = 1 if v else 0

    def add(self, f):
        self.models.append(f)
        return f

    def run(self, until, limit):
        end = self.m.cycle + limit
        while self.m.cycle < end and not until(self):
            for f in self.models:
                f(self)
            self.m.cycle += 1
            p = self._pad()
            if p != self.trace[-1][1]:
                self.trace.append((self.m.cycle, p))


class Card:
    """The card side of the data sheet (2.2, 2.3, 2.6), with its I/O
    changes `lat_ns` after the edge that calls for them. Reads the host
    stream in the order the firmware must: ATR first, then one byte per
    outgoing byte and one length m per processing command."""

    def __init__(self, stream, clk_hz, lat_ns=1000):
        self.atr = [(b >> i) & 1 for b in stream[:4] for i in range(8)]
        self.stream = list(stream[4:])
        self.lat = max(1, int(lat_ns * clk_hz / 1e9))
        self.prev = None
        self.st = "idle"
        self.pend = []
        self.tr = [(0, False)]
        self.cmds = bytearray()

    def _drive(self, rig, low):
        self.pend.append((rig.cycle + self.lat, low))

    def _bit(self, rig, b):
        self._drive(rig, not b)

    def __call__(self, rig):
        while self.pend and self.pend[0][0] <= rig.cycle:
            low = self.pend.pop(0)[1]
            if low != rig.card_low:
                rig.card_low = low
                self.tr.append((rig.cycle, low))
        r, k, d = rig.level(RST), rig.level(CLK), rig.level(IO)
        if self.prev is None:
            self.prev = (r, k, d)
            return
        pr, pk, pd = self.prev
        self.prev = (r, k, d)
        if r and not pr:
            self.st, self.clk_seen = "rst", False
            self._drive(rig, False)
            return
        if r:
            if k and not pk:
                self.clk_seen = True
            return
        if pr and not r:
            if self.clk_seen:
                self.st, self.i = "atr", 0
                self._bit(rig, self.atr[0])
            else:
                self.st = "idle"
            return
        if k and pk and d != pd and self.st in ("idle", "cmd", "stop"):
            if not d:
                self.st, self.bits = "cmd", []
            elif self.st == "cmd" and len(self.bits) >= 24:
                c = [sum(self.bits[j + i] << i for i in range(8)) for j in (0, 8, 16)]
                self.cmds += bytes(c)
                if c[0] == 0x30 or c[0] in (0x31, 0x34):
                    self.st, self.n = "stop", 8 * (256 - c[1] if c[0] == 0x30 else 4)
                    self.mode = "out"
                elif c[0] in (0x33, 0x38, 0x39, 0x3C):
                    self.st, self.mode = "stop", "proc"
                else:
                    self.st = "idle"
            return
        if k and not pk and self.st == "cmd":
            self.bits.append(d)
            return
        if pk and not k:                              # CLK falls
            if self.st == "atr":
                self.i += 1
                if self.i < 32:
                    self._bit(rig, self.atr[self.i])
                else:
                    self._drive(rig, False)
                    self.st = "idle"
            elif self.st == "stop" and self.mode == "out":
                self.st, self.i = "out", 0
                self.byte = self.stream.pop(0)
                self._bit(rig, self.byte & 1)
            elif self.st == "out":
                self.i += 1
                if self.i < self.n:
                    if self.i % 8 == 0:
                        self.byte = self.stream.pop(0)
                    self._bit(rig, (self.byte >> (self.i % 8)) & 1)
                else:
                    self._drive(rig, False)
                    self.st = "idle"
            elif self.st == "stop" and self.mode == "proc":
                self.st, self.m, self.i = "proc", self.stream.pop(0), 1
                self._drive(rig, True)
            elif self.st == "proc":
                self.i += 1
                if self.i >= self.m:
                    self._drive(rig, False)
                    self.st = "idle"


def run_model(p, clk_hz=4_000_000, lat_ns=1000):
    rig = ModelRig(clk_hz)
    rd = rig.add(Reader(p.script, RST, CLK, IO, seed=7))
    card = rig.add(Card(bytes(p.inbox), clk_hz, lat_ns))
    rig.run(until=lambda r: rd.done, limit=rig.cycles(rd.budget_ns()))
    return rig, rd, card


def broken_io(rig):
    """The recording's I/O with ATR bit 2 of the first full reset inverted,
    from 3 us after one CLK falling edge to 3 us after the next."""
    rst, clk, io = rig.edges(RST), rig.edges(CLK), rig.edges(IO)
    t_rst = [c for c, v in rst if v == 0 and c > 0][2]         # third RST fall: the full reset
    falls = [c for c, v in clk if v == 0 and c > t_rst]
    d = rig.cycles(3000)
    return {"io": pj.invert(io, falls[1] + d, falls[2] + d)}


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sle44xx_fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sle44xx_decodes(clk_hz, tmp_path):
    rig, rd, mon, p = run_cached(clk_hz)
    probs = sigrok_problems(sigrok_decode(rig, tmp_path / "card.vcd"), p)
    probs += content_problems(rig, rd, p)
    assert not probs, "\n".join(probs[:8])


def test_sle44xx_timing():
    rig, rd, mon, p = run_cached(pj.CLOCKS[0])
    faults = timing_faults(mon.tr, rig.edges(RST), rig.edges(CLK), rig.clk_hz)
    if mon.high:
        faults.insert(0, "the core drives I/O high at cycles %s; I/O is open drain" % mon.high)
    if len(mon.tr) < 2:
        faults.insert(0, "the core never drives I/O")
    assert not faults, "\n".join(faults[:8])


@pj.need_sigrok()
def test_sle44xx_broken(tmp_path):
    rig, rd, mon, p = run_cached(pj.CLOCKS[0])
    br = broken_io(rig)
    assert sigrok_problems(sigrok_decode(rig, tmp_path / "b.vcd", br), p)
    assert wire_events(rig, br) != p.wire


@pj.need_sigrok()
def test_sle44xx_selfcheck_model(tmp_path):
    p = plan()
    rig, rd, card = run_model(p)
    assert not content_problems(rig, rd, p), content_problems(rig, rd, p)
    assert bytes(card.cmds) == bytes(p.cmds)
    assert not sigrok_problems(sigrok_decode(rig, tmp_path / "m.vcd"), p)
    assert not timing_faults(card.tr, rig.edges(RST), rig.edges(CLK), rig.clk_hz)
    br = broken_io(rig)
    assert sigrok_problems(sigrok_decode(rig, tmp_path / "mb.vcd", br), p)
    assert wire_events(rig, br) != p.wire
    # A card 3 us late answers the same content and fails the timing check.
    rig, rd, card = run_model(p, lat_ns=3000)
    assert not content_problems(rig, rd, p)
    assert timing_faults(card.tr, rig.edges(RST), rig.edges(CLK), rig.clk_hz)


@pj.need_sigrok()
def test_sle44xx_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, rd, mon, p = run_fw(pj.CLOCKS[0], str(null))
    assert sigrok_problems(sigrok_decode(rig, tmp_path / "n.vcd"), p)
    assert content_problems(rig, rd, p)


# ---------------------------------------------------------------- RTL and bench

def rtl_plan():
    p = Plan()
    p.reset()
    p.read(0x30, 0xFC, 0x00, b"Kyr\x5a")
    return p


RTL_TIMING = dict(seed=0, t_high=(10 * US, 10 * US), t_low=(10 * US, 10 * US),
                  lead_ns=100 * US, gap_ns=(20 * US, 20 * US))


def script_ns(script, **kw):
    """The length of a script without processing, from the reader's own
    schedule (fixed half periods)."""
    rd = Reader(script, RST, CLK, IO, **kw)
    stub = types.SimpleNamespace(set_ext=lambda pin, v: None, level=lambda pin: 1, cycle=0)
    return sum(rd._run(stub))


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run: one
    reset with the ATR, one read of the last 4 bytes of main memory. The
    reader is a line model, so the bench (no stimulus) cannot run it yet."""
    clk = clk_hz
    p = rtl_plan()
    rd = Reader(p.script, RST, CLK, IO, **RTL_TIMING)
    cycles = int(script_ns(p.script, **RTL_TIMING) * clk / 1e9 * 1.01) + 1000

    def check(rig):
        w = decode_wire(rig.edges(RST), rig.edges(CLK), rig.edges(IO))
        assert w == p.wire, "the wire decodes to " + _diff(w, p.wire)
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            probs = sigrok_problems(sigrok_decode(rig, os.path.join(d, "rtl.vcd")), p)
        assert not probs, "\n".join(probs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(p.inbox), models=[rd],
                cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_sle44xx_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_sle44xx_rtl_case_model():
    """rtl_case()'s reader and check on the judge's own card: the case's
    cycle budget is enough and its check passes (no firmware needed)."""
    case = rtl_case(pj.CLOCKS[1])
    rig = ModelRig(case["clk_hz"])
    for f in case["models"]:
        rig.add(f)
    rig.add(Card(bytes(case["inbox"]), case["clk_hz"]))
    rig.run(until=lambda r: False, limit=case["cycles"])
    assert case["models"][0].done
    case["check"](rig)
