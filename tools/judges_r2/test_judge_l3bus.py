"""Judge for round 2, R2-24 `l3bus`: Keyer as an L3-bus device, the control
port of a Philips UDA1341TS (data sheet of 2002 May 16; facts.md KR24.n).

The judge plays the microcontroller: it drives L3MODE and L3CLOCK, writes
addresses and data on L3DATA, lets go of L3DATA for the peak level read-out,
and samples it at the rising clock edge. The recording is decoded by this
file's own decoder of the wire (no sigrok decoder for L3 exists), and the
byte layer once more by sigrok's SPI decoder (clock idle high, sampled on the
rising edge, least significant bit first, L3MODE as the select).

Time convention. An external level set before step c is on the pad during
cycle c but is recorded at c + 1; a pin the core writes in step c is on the
pad, and recorded, at c + 1. `record()` takes the one cycle off L3MODE and
L3CLOCK, so every delay below is the true one, pad to pad.
"""

import math
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/l3bus.s"
MODE, CLOCK, DATA = 11, 12, 4          # ui3, ui4, uio4
DEVICE = 0b000101                      # KR24.5
DATA0, DATA1, STATUS = 0, 1, 2         # KR24.6

# the source's minima, ns (KR24.12 to KR24.18)
T_CY, T_H, T_L, T_SU_MODE, T_H_MODE, T_SU_DA, T_H_DA, T_STP = 500, 250, 250, 190, 190, 190, 30, 190
# the sheet's own limits for what the device drives (KR24.10, KR24.19)
T_OUT = 180                            # L3CLOCK fall to a read bit valid, at most
T_REL = 190                            # L3MODE fall to L3DATA released, at most
LEAD_NS, TAIL_NS = 100_000, 100_000    # before the first edge, after the last
T_REFILL = 25_000                      # late host values: this long before the next address


def up(ns, clk):
    return int(math.ceil(ns * clk / 1e9 - 1e-6))


def down(ns, clk):
    return int(math.floor(ns * clk / 1e9 + 1e-6))


def lsb(byte, n=8):
    return [(byte >> i) & 1 for i in range(n)]


def value(bits):
    return sum(b << i for i, b in enumerate(bits))


def adr(dev, typ):
    return (dev << 2) | typ


# ---------------------------------------------------------------- the microcontroller

class Master:
    """The microcontroller as a model on the Rig interface. The script is laid
    out as a list of timed events first; then the model only plays them.
    `pace` "min" puts every phase at the source's minimum; "mix" stretches
    phases at random. L3DATA carries the wanted bit only from the set-up time
    before a rising edge to the hold time after it, and the opposite level
    around that, except in "plain" mode (changes on the falling edge)."""

    def __init__(self, clk_hz, seed=0, pace="min", plain=False, lead_ns=LEAD_NS):
        self.clk = clk_hz
        self.rng = random.Random(seed)
        self.pace, self.plain = pace, plain
        self.ev = []
        self.t = up(lead_ns, clk_hz)
        self.typ = None                 # selected type, None when deselected
        self.queue = []                 # peak values the host has given, not yet read
        self.first = []                 # those given before the run
        self.stored, self.reads = [], []        # the truth
        self.owner_out = False          # the last window was a read-out
        self.i = 0
        self.idle_done = False
        self.drv = []                   # [(cycle, driven)]: does the core drive L3DATA

    # phases
    def d(self, ns):
        m = up(ns, self.clk)
        if self.pace == "min":
            return m
        r = self.rng.random()
        if r < 0.5:
            return m
        if r < 0.985:
            return m + self.rng.randrange(up(1500, self.clk))
        return m + self.rng.randrange(up(30_000, self.clk))

    def put(self, t, pin, v):
        self.ev.append((t, len(self.ev), pin, v))

    # windows
    def _clocks(self, bits, drive, release=False):
        """Clock pulses from self.t (the first falling edge) on; leaves self.t
        at the last rising edge."""
        t = self.t
        for k, b in enumerate(bits):
            low, high = self.d(T_L), self.d(T_H)
            rise = t + low
            if drive:
                if self.plain:
                    self.put(t, DATA, b)
                else:
                    self.put(t, DATA, 1 - b)
                    self.put(rise - up(T_SU_DA, self.clk), DATA, b)
                    self.put(rise + up(T_H_DA, self.clk), DATA, 1 - b)
            self.put(t, CLOCK, 0)
            self.put(rise, CLOCK, 1)
            last = rise
            t = rise + high
        if release:
            self.put(last + up(T_H_DA, self.clk), DATA, 1)       # let go: the pull-up
        self.t = last

    def address(self, byte):
        self.put(self.t, MODE, 0)
        self.t += self.d(T_SU_MODE)
        self._clocks(lsb(byte), True, release=(byte & 3) == DATA1)
        self.t += self.d(T_H_MODE)
        self.put(self.t, MODE, 1)
        self.typ = (byte & 3) if byte >> 2 == DEVICE else None
        assert self.typ != 3, "type 11 is not used: never sent to the device"
        self.fresh = True

    def _open(self):
        """L3MODE is high; a halt pulse first unless an address just ended."""
        if not self.fresh:
            self.put(self.t, MODE, 0)
            self.t += self.d(T_STP)
            self.put(self.t, MODE, 1)
        self.fresh = False
        self.t += self.d(T_SU_MODE)

    def data(self, byte, n=8):
        """One data window with n of the byte's bits (n < 8: cut short)."""
        assert self.typ != DATA1
        self._open()
        self._clocks(lsb(byte)[:n], True)
        self.t += self.d(T_H_MODE)
        if n == 8 and self.typ is not None:
            self.stored.append((adr(DEVICE, self.typ), byte))

    def read(self):
        assert self.typ == DATA1
        self._open()
        self._clocks([0] * 8, False)
        self.t += self.d(T_H_MODE)
        self.reads.append(self.queue.pop(0) if self.queue else 0)

    def no_data(self):
        """An address with no data after it: L3MODE high, no clocks."""
        self.fresh = False
        self.t += self.d(500)

    def write(self, typ, data, dev=DEVICE):
        self.address(adr(dev, typ))
        if not data:
            self.no_data()
        for b in data:
            self.data(b)

    def peak(self, n):
        self.address(adr(DEVICE, DATA1))
        if not n:
            self.no_data()
        for _ in range(n):
            self.read()

    def give(self, values):
        """Host values: before the run, or later (then the next address waits)."""
        self.queue += values
        if not self.ev:
            self.first += values
        else:
            t = self.t + up(5_000, self.clk)      # after the read-outs before it
            self.put(t, None, list(values))
            self.t = t + up(T_REFILL, self.clk)

    # playing
    def finish(self):
        self.ev.sort(key=lambda e: (e[0], e[1]))
        self.end = self.t + up(TAIL_NS, self.clk)
        return self

    def __call__(self, rig):
        if not self.idle_done:
            for p in (MODE, CLOCK, DATA):
                rig.set_ext(p, 1)
            self.idle_done = True
        c = rig.cycle
        while self.i < len(self.ev) and self.ev[self.i][0] <= c:
            _, _, pin, v = self.ev[self.i]
            self.i += 1
            if pin is None:
                rig.send(v)
            else:
                rig.set_ext(pin, v)
        dr = bool(rig.driven(DATA))
        if not self.drv or self.drv[-1][1] != dr:
            self.drv.append((c, dr))


# ---------------------------------------------------------------- scripts

def others(rng, n):
    """Device addresses that are not ours: near misses first."""
    near = [DEVICE ^ (1 << i) for i in range(6)] + [0b101000, 0, 63]
    rng.shuffle(near)
    return (near + [a for a in range(64) if a != DEVICE])[:n]


def rnd(rng, n):
    return [rng.randrange(256) for _ in range(n)]


def script(name, clk):
    if name == "write":                 # every phase at its minimum; one long transfer
        m = Master(clk, 11)
        m.write(DATA0, [0x00, 0xFF, 0x01, 0x80, 0x55, 0xAA, 0xC5, 0xF3])
        m.write(STATUS, [0x44])
        for k in range(8):
            m.write(m.rng.choice([DATA0, STATUS]), rnd(m.rng, m.rng.randrange(1, 9)))
        m.write(STATUS, rnd(m.rng, 64))
        m.write(DATA0, [])
        m.write(DATA0, rnd(m.rng, 3))
    elif name == "read":                # all 64 values in one read-out, then the queue runs dry
        m = Master(clk, 12)
        v = list(range(64))
        m.rng.shuffle(v)
        m.give(v + [0b101101, 0b000001, 0b100000])
        m.peak(1)
        m.write(DATA0, rnd(m.rng, 2))
        m.peak(65)
        m.peak(0)
        m.write(STATUS, rnd(m.rng, 1))
        m.peak(3)                       # one value left, then none: 0, 0
        m.peak(1)
        m.give([63, 21, 42])
        m.peak(2)
        m.write(DATA0, rnd(m.rng, 2))
        m.peak(1)
    elif name == "select":              # other devices on the bus, and re-selection
        m = Master(clk, 13)
        m.give([m.rng.randrange(1, 64) for _ in range(12)])
        for k, a in enumerate(others(m.rng, 14)):
            if k % 3 == 0:
                m.peak(m.rng.randrange(1, 3))
            else:
                m.write(m.rng.choice([DATA0, STATUS]), rnd(m.rng, m.rng.randrange(1, 3)))
            m.write([DATA0, DATA1, STATUS, 3][k % 4], rnd(m.rng, m.rng.randrange(0, 4)), dev=a)
        m.write(DATA0, rnd(m.rng, 2))
    elif name == "mix":                 # phases of any length
        m = Master(clk, 14, pace="mix")
        m.give([m.rng.randrange(64) for _ in range(60)])
        for _ in range(45):
            r = m.rng.random()
            if r < 0.4:
                m.peak(m.rng.randrange(1, 4))
            elif r < 0.85:
                m.write(m.rng.choice([DATA0, STATUS]), rnd(m.rng, m.rng.randrange(1, 6)))
            else:
                m.write(m.rng.randrange(4), rnd(m.rng, 2), dev=others(m.rng, 63)[m.rng.randrange(63)])
    elif name == "plain":               # data changing on the falling edge, as Fig. 5 and 6 draw it
        m = Master(clk, 15, pace="mix", plain=True)
        m.give([m.rng.randrange(64) for _ in range(10)])
        for k in range(6):
            m.write(m.rng.choice([DATA0, STATUS]), rnd(m.rng, m.rng.randrange(1, 6)))
            m.peak(1 + k % 2)
    elif name == "cut":                 # bytes that stop before the eighth bit
        m = Master(clk, 16)
        m.give([m.rng.randrange(1, 64) for _ in range(8)])
        for n in range(1, 8):           # the cut byte last, then a new address
            m.write(DATA0 if n & 1 else STATUS, rnd(m.rng, n % 3))
            if m.fresh is False and n % 3 == 0:
                m.address(adr(DEVICE, STATUS))
            m.data(m.rng.randrange(256), n)
            if n % 2:
                m.peak(1)
        for n in (7, 1, 4, 6, 3):       # the cut byte in the middle of a transfer
            m.write(DATA0, rnd(m.rng, 1))
            m.data(m.rng.randrange(256), n)
            m.data(m.rng.randrange(256))
            m.data(m.rng.randrange(256))
        m.peak(2)
        m.write(DATA0, rnd(m.rng, 2))
    elif name == "rtl":                 # short: 10 outbox bytes in all
        m = Master(clk, 17)
        m.give([0b101101, 0b010011, 63])
        m.write(STATUS, [0x44])
        m.peak(2)
        m.write(DATA0, [0x5A], dev=0b000100)
        m.write(DATA0, [0xC5, 0xF3])
        m.data(0xFF, 5)
        m.data(0x81)
        m.peak(1)
        m.write(DATA0, [0x3C])
    else:
        raise KeyError(name)
    return m.finish()


DECODE = ("write", "read", "select", "mix", "plain")


# ---------------------------------------------------------------- the decoder of the wire

def lead_off(edges):
    """An input pin's recording moved to the cycles its levels are on the pad."""
    return [(max(0, c - 1), v) for c, v in edges]


def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def windows(mode, clock, data):
    """The bus as windows between L3MODE changes: [dict(level, t0, t1, falls,
    rises, bits)]; bits are L3DATA at each rising clock edge. Works on the
    recorded edges alone. t1 of the last window is None."""
    ev = sorted([(c, 0, v) for c, v in mode[1:]] + [(c, 1, v) for c, v in clock[1:]])
    # the inputs read 0 in the recording's first entry and are high from cycle 0
    out = [dict(level=1, t0=0, t1=None, falls=[], rises=[], bits=[])]
    lv = 1
    j = 0
    dv = data[0][1]
    for c, which, v in ev:
        while j < len(data) and data[j][0] <= c:
            dv = data[j][1]
            j += 1
        if c == 0:
            continue
        if which == 0:
            if v != lv:
                out[-1]["t1"] = c
                out.append(dict(level=v, t0=c, t1=None, falls=[], rises=[], bits=[]))
                lv = v
        elif v == 0:
            out[-1]["falls"].append(c)
        else:
            out[-1]["rises"].append(c)
            out[-1]["bits"].append(dv)
    return out


def transactions(win):
    """(stored [(address byte, data)], reads [value], read windows, problems):
    what a UDA1341TS at 000101 stores and gives, from the windows."""
    stored, reads, rwin, bad = [], [], [], []
    sel = None
    for w in win:
        n = len(w["bits"])
        w["ours"] = w["level"] == 1 and sel is not None and sel & 3 == DATA1     # L3DATA is the device's
        if n == 0:
            continue                    # a halt pulse, an address without data, idle
        if w["level"] == 0:
            if n != 8:
                bad.append("address of %d bits at cycle %d" % (n, w["t0"]))
                continue
            a = value(w["bits"])
            sel = a if a >> 2 == DEVICE else None
            if sel is not None and sel & 3 == 3:
                bad.append("transfer type 11 at cycle %d" % w["t0"])
        elif n > 8:
            bad.append("%d clocks in a data window at cycle %d" % (n, w["t0"]))
        elif sel is None or n < 8:
            continue                    # another device's byte; a cut byte is not stored
        elif sel & 3 == DATA1:
            rwin.append(w)
            if w["bits"][0] or w["bits"][7]:
                bad.append("read-out at cycle %d: clocks 1 and 8 read %d and %d, both must be 0"
                           % (w["t0"], w["bits"][0], w["bits"][7]))
            reads.append(value(w["bits"][1:7]))
        else:
            stored.append((sel, value(w["bits"])))
    return stored, reads, rwin, bad


# ---------------------------------------------------------------- the checks

def record(rig, m):
    """The recording every check works on."""
    return dict(mode=lead_off(rig.edges(MODE)), clock=lead_off(rig.edges(CLOCK)),
                data=rig.edges(DATA), drv=list(m.drv), t_end=rig.cycle, clk=rig.clk_hz)


def check_content(rec, m, out):
    """What was said on the wire and to the host, against the script."""
    stored, reads, _, bad = transactions(windows(rec["mode"], rec["clock"], rec["data"]))
    bad = list(bad)
    if stored != m.stored:
        i = next((i for i, (a, b) in enumerate(zip(stored, m.stored)) if a != b),
                 min(len(stored), len(m.stored)))
        bad.append("the wire carries %d stored bytes, %d were sent; first difference at %d "
                   "(does the firmware drive L3DATA during a write?)" % (len(stored), len(m.stored), i))
    if reads != m.reads:
        i = next((i for i, (a, b) in enumerate(zip(reads, m.reads)) if a != b), min(len(reads), len(m.reads)))
        bad.append("peak read-out %d of %d: read %s, expected %s"
                   % (i, len(m.reads), reads[i:i + 4], m.reads[i:i + 4]))
    want = [x for pair in stored for x in pair]
    if out is not None:
        if list(out[0]) != want:
            i = next((i for i, (a, b) in enumerate(zip(out[0], want)) if a != b), min(len(out[0]), len(want)))
            bad.append("outbox: %d bytes, expected %d; from byte %d: got %s, expected %s"
                       % (len(out[0]), len(want), i, bytes(out[0][i:i + 6]).hex(), bytes(want[i:i + 6]).hex()))
        if out[1]:
            bad.append("%d bytes in thread 1's outbox" % len(out[1]))
    return bad


def check_wire_timing(rec, m):
    """When L3DATA is driven and when its read-out bits change."""
    clk = rec["clk"]
    bad = []
    ws = [dict(w, t1=rec["t_end"] if w["t1"] is None else w["t1"])
          for w in windows(rec["mode"], rec["clock"], rec["data"])]
    _, _, rwin, _ = transactions(ws)
    if len(rwin) != len(m.reads):
        bad.append("%d read-outs on the wire, %d were clocked" % (len(rwin), len(m.reads)))
    x, rel = down(T_OUT, clk), down(T_REL, clk)
    changes = [c for c, _ in rec["data"][1:]]
    drv = [(c, d, rec["drv"][i + 1][0] if i + 1 < len(rec["drv"]) else rec["t_end"])
           for i, (c, d) in enumerate(rec["drv"])]
    for w in rwin:
        end = w["falls"][1:] + [w["t1"]]
        for k in range(8):
            f = w["falls"][k]
            late = [c for c in changes if f + x < c < end[k]]
            if late:
                bad.append("read-out at cycle %d, bit %d: L3DATA changes %d cycles after the falling edge "
                           "and %d before the next one (at most %d cycles after, then steady)"
                           % (w["t0"], k + 1, late[0] - f, end[k] - late[0], x))
        a, b = w["falls"][0] + x, w["t1"]
        if not any(d and c <= a and e >= b for c, d, e in drv):
            bad.append("read-out at cycle %d: L3DATA is not driven from cycle %d to %d" % (w["t0"], a, b))
    allowed = []
    for w in ws:
        if not w["ours"]:
            continue
        if allowed and w["t0"] <= allowed[-1][1]:
            allowed[-1][1] = w["t1"] + rel
        else:
            allowed.append([w["t0"], w["t1"] + rel])
    for c, d, e in drv:
        if d and not any(a <= c and e <= b for a, b in allowed):
            bad.append("L3DATA driven from cycle %d to %d, outside a DATA1 window (from L3MODE's rise to %d "
                       "cycles after its fall)" % (c, e, rel))
    return bad


def check_source_minima(rec):
    """The microcontroller's own waveform against the source's minima (a
    self-check of the judge). Needs a recording without a device."""
    clk = rec["clk"]
    ns = lambda n: n * 1e9 / clk + 1e-6                                # noqa: E731
    data = lead_off(rec["data"])
    bad = []
    ws = windows(rec["mode"], rec["clock"], rec["data"])
    last_rise = None
    for i, w in enumerate(ws):
        F, R = w["falls"], w["rises"]
        assert len(F) == len(R)
        if i and i + 1 < len(ws) and ns(w["t1"] - w["t0"]) < T_STP:
            bad.append("halt")
        if last_rise is not None and i and ns(w["t0"] - last_rise) < T_H_MODE:
            bad.append("mode hold")
        for k, (f, r) in enumerate(zip(F, R)):
            if k == 0 and ns(f - w["t0"]) < T_SU_MODE:
                bad.append("mode set-up")
            if ns(r - f) < T_L or (k + 1 < len(F) and (ns(F[k + 1] - r) < T_H or ns(F[k + 1] - f) < T_CY)):
                bad.append("clock")
            before = [c for c, _ in data if c <= r]
            after = [c for c, _ in data if c > r]
            if ns(r - before[-1]) < T_SU_DA or (after and ns(after[0] - r) < T_H_DA):
                bad.append("data at %d" % r)
            last_rise = r
    return bad


def broken_copies(rec, m):
    """[(name, recording, which check must catch it)]: each is wrong for any
    device TASK.md allows, since every edit is placed on the microcontroller's
    edges and the limits, not on the firmware's edges."""
    ws = windows(rec["mode"], rec["clock"], rec["data"])
    rwin = [w for w in transactions(ws)[2] if w["t1"] is not None]
    x, rel = down(T_OUT, rec["clk"]), down(T_REL, rec["clk"])
    out = []

    def data(name, a, b, which):
        out.append((name, dict(rec, data=pj.invert(rec["data"], a, b)), which))

    for w, tag in ((rwin[0], "first"), (rwin[-1], "last")):
        F = w["falls"] + [w["t1"]]
        for k in (0, 1, 4, 6, 7):
            data("%s read-out, clock %d inverted" % (tag, k + 1), F[k], F[k + 1], "content")
            data("%s read-out, clock %d late by a cycle" % (tag, k + 1), F[k], F[k] + x + 1, "timing")
            data("%s read-out, clock %d changes a cycle early" % (tag, k + 1), F[k + 1] - 1, F[k + 1], "timing")
        out.append(("%s read-out released late" % tag,
                    dict(rec, drv=drive(rec, w["t0"], w["t1"] + rel + 1)), "timing"))
        out.append(("%s read-out driven late" % tag,
                    dict(rec, drv=undrive(rec, w["t0"], F[0] + x + 1)), "timing"))
        out.append(("%s read-out let go before L3MODE falls" % tag,
                    dict(rec, drv=undrive(rec, w["t1"] - 1, w["t1"])), "timing"))
    sel = None
    for w in ws:
        if w["level"] == 0 and len(w["bits"]) == 8:
            sel = value(w["bits"])
        elif len(w["bits"]) == 8 and sel in (adr(DEVICE, DATA0), adr(DEVICE, STATUS)):
            r = w["rises"][3]
            data("a written bit inverted", r - 1, r + 2, "content")
            c = pj.invert(rec["clock"], w["falls"][5], w["rises"][5])
            out.append(("a clock pulse missing", dict(rec, clock=c), "content"))
            out.append(("L3DATA driven during a write",
                        dict(rec, drv=drive(rec, w["rises"][2], w["rises"][2] + 1)), "timing"))
            break
    return out


def _drv_edit(rec, a, b, v):
    e = [(c, 1 if d else 0) for c, d in rec["drv"]]
    pts = sorted({c for c, _ in e} | {a, b})
    out = []
    for c in pts:
        d = bool(v if a <= c < b else level_at(e, c))
        if not out or out[-1][1] != d:
            out.append((c, d))
    return out


def drive(rec, a, b):
    return _drv_edit(rec, a, b, 1)


def undrive(rec, a, b):
    return _drv_edit(rec, a, b, 0)


def caught(rec, m, which, out):
    return check_content(rec, m, out) if which == "content" else check_wire_timing(rec, m)


# ---------------------------------------------------------------- running the firmware

def run_fw(name, clk_hz, path=None):
    m = script(name, clk_hz)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=512)
    rig.send(m.first)
    rig.add(m)
    rig.run(cycles=m.end)
    return rig, m, record(rig, m)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_l3bus_fits(clk_hz):
    path = pj.fw_path(FW)
    _, syms, words = pj.assemble(path, clk_hz, max_words=512)
    assert words <= 512
    with open(path) as f:
        assert re.search(r"(?mi)^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read()), "no `.equ CLK_HZ, 60000000`"
    reports = [pj.check_timing(path, clk_hz)]
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    reports.append((p.returncode == 0, p.stdout + p.stderr))
    for ok, report in reports:
        assert ok, report
        assert not re.search(r"(?m)^\s*(LATE|UNBOUNDED|LIMIT)\b", report), report


@pytest.mark.parametrize("name", DECODE)
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_l3bus_decodes(clk_hz, name):
    rig, m, rec = run_fw(name, clk_hz)
    bad = check_content(rec, m, rig.out)
    assert not bad, "\n".join(bad[:8])


@pytest.mark.parametrize("name", ("read", "select", "mix"))
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_l3bus_timing(clk_hz, name):
    rig, m, rec = run_fw(name, clk_hz)
    bad = check_wire_timing(rec, m)
    assert not bad, "%d faults\n%s" % (len(bad), "\n".join(bad[:8]))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_l3bus_errors(clk_hz):
    """A data byte cut short before its eighth bit is not stored, and the
    bytes after it are read from their own first bit."""
    rig, m, rec = run_fw("cut", clk_hz)
    bad = check_content(rec, m, rig.out) + check_wire_timing(rec, m)
    assert not bad, "\n".join(bad[:8])


def sigrok_bytes(rig, tmp_path, tag):
    """(bytes with L3MODE low, bytes with L3MODE high), from sigrok's SPI decoder."""
    vcd = rig.vcd(tmp_path / ("%s.vcd" % tag), {"mode": MODE, "clk": CLOCK, "data": DATA})
    got = []
    for pol in ("active-low", "active-high"):
        anns = pj.decode(vcd, ["spi:clk=clk:mosi=data:cs=mode:cs_polarity=%s:cpol=1:cpha=1:bitorder=lsb-first"
                               % pol])
        got.append([int(t, 16) for t in pj.texts(anns, "MOSI data") if len(t) == 2])
    return got


def own_bytes(rec):
    ws = [w for w in windows(rec["mode"], rec["clock"], rec["data"]) if len(w["bits"]) == 8]
    return [[value(w["bits"]) for w in ws if w["level"] == lv] for lv in (0, 1)]


@pj.need_sigrok()
@pytest.mark.parametrize("name", ("read", "select"))
def test_l3bus_sigrok(name, tmp_path):
    """sigrok's SPI decoder reads the same address and data bytes."""
    rig, m, rec = run_fw(name, pj.CLOCKS[0])
    got = sigrok_bytes(rig, tmp_path, "fw")
    assert got == own_bytes(rec)
    # clocks 1 and 8 of a read-out are 0 and the value sits between: value << 1
    sel, reads, it = None, [], iter(got[1])
    for w in windows(rec["mode"], rec["clock"], rec["data"]):
        if len(w["bits"]) == 8 and w["level"] == 0:
            sel = value(w["bits"])
        elif len(w["bits"]) == 8:
            b = next(it)
            if sel == adr(DEVICE, DATA1):
                reads.append(b)
    assert reads == [v << 1 for v in m.reads]


def test_l3bus_broken():
    rig, m, rec = run_fw("rtl", pj.CLOCKS[0])
    assert not check_content(rec, m, rig.out) and not check_wire_timing(rec, m), "the unedited recording fails"
    for name, r, which in broken_copies(rec, m):
        assert caught(r, m, which, rig.out), "not caught: %s" % name


# ---------------------------------------------------------------- self-checks, no firmware

class _FakeM:
    """The pads of a chip that is not there: what Rig needs of a Machine."""

    def __init__(self):
        self.cycle, self.ext_uio, self.ext_ui = 0, 0xFF, 0
        self.uio_oe, self.uio_out = 0, 0

    def pad(self):
        u = (self.uio_out & self.uio_oe) | (self.ext_uio & ~self.uio_oe & 0xFF)
        return u | (self.ext_ui << 8)


class Device:
    """The judge's own UDA1341TS on the pads, with its delays as parameters
    (cycles): `out` from L3CLOCK's fall to a read-out bit, `rel` from L3MODE's
    fall to release, `smp` from L3CLOCK's rise to the sample of L3DATA. `bug`
    names one mistake a firmware could make."""

    LAG = 6                             # rising edges are handled this much later

    def __init__(self, out=5, rel=5, smp=0, early=True, bug=None):
        self.out, self.rel, self.smp, self.early, self.bug = out, rel, smp, early, bug
        self.h = []                     # pad history: (mode, clock, data)
        self.todo = {}
        self.sel, self.bits, self.k, self.sh = None, [], 0, 0
        self.last = 0

    def at(self, cycle, f):
        self.todo.setdefault(cycle, []).append(f)

    def step(self, rig):
        m, c, bug = rig.m, rig.m.cycle, self.bug
        p = m.pad()
        self.h.append(((p >> MODE) & 1, (p >> CLOCK) & 1, (p >> DATA) & 1))
        bit = 1 << DATA

        def write(v):
            m.uio_out = (m.uio_out | bit) if v else (m.uio_out & ~bit)
            m.uio_oe = (m.uio_oe & ~bit) if bug == "open drain" and v else (m.uio_oe | bit)

        def release():
            m.uio_oe &= ~bit

        def pop():
            q = rig.inbox
            if q:
                self.last = q.pop(0)
                return self.last
            return self.last if bug == "repeats the last value" else 0

        if c > 0:
            (m0, k0, _), (m1, k1, _) = self.h[c - 1], self.h[c]
            reading = self.sel is not None and self.sel & 3 == DATA1
            if m1 and not m0:                                       # L3MODE rises
                self.k = 0
                if reading and self.early:
                    self.at(c + 1, lambda: write(1))
            if m0 and not m1:
                self.at(c + self.rel, release)
                if bug != "bit count kept over a cut":
                    self.at(c + 1, self.bits.clear)
            if k0 and not k1 and m1 and reading:                    # a read-out bit
                if self.k == 0:
                    v = pop()
                    v = value(lsb(v, 6)[::-1]) if bug == "read-out most significant bit first" else v
                    self.sh = v if bug == "PL0 on the first clock" else v << 1
                b = (self.sh >> self.k) & 1
                self.k += 1
                self.at(c + self.out, lambda b=b: write(b))
        e = c - self.LAG
        if e > 0 and self.h[e][1] and not self.h[e - 1][1]:         # L3CLOCK rose at e
            b = self.h[max(0, e + self.smp)][2]
            self.bits.append(b)
            n = len(self.bits)
            if self.h[e][0] == 0 and n == 8:
                v = value(self.bits[::-1] if bug == "address most significant bit first" else self.bits)
                ok = v >> 2 == DEVICE or bug == "any address"
                if ok or bug != "never deselects":
                    self.sel = v if ok else None
                self.bits.clear()
            elif self.h[e][0] and self.sel is not None:
                if self.sel & 3 != DATA1 and (n == 8 or (bug == "stores cut bytes" and n == 5)):
                    rig.out[0] += [self.sel, value(self.bits)]
                    if bug == "selection lost after a byte":
                        self.sel = None
                if n == 8:
                    self.bits.clear()
            elif n == 8:
                self.bits.clear()
        for f in self.todo.pop(c + 1, []):
            f()


class SimRig(pj.Rig):
    """Rig's interface and recording with a Device in place of the chip."""

    def __init__(self, device, clk_hz):
        self.clk_hz, self.dev = clk_hz, device
        self.m = _FakeM()
        self.models, self.inbox = [], []
        self.out, self.out_at = {0: [], 1: []}, {0: [], 1: []}
        self.trace = [(0, self.m.pad())]

    def send(self, data, tid=0):
        self.inbox.extend(data)

    def step(self):
        for f in self.models:
            f(self)
        if self.dev:
            self.dev.step(self)
        self.m.cycle += 1
        p = self.m.pad()
        if p != self.trace[-1][1]:
            self.trace.append((self.m.cycle, p))


def run_sim(name, clk_hz, device):
    m = script(name, clk_hz)
    rig = SimRig(device, clk_hz)
    rig.send(m.first)
    rig.add(m)
    rig.run(cycles=m.end)
    return rig, m, record(rig, m)


def devices(clk):
    """Right devices at the ends and in the middle of every limit."""
    x, rel, su, h = down(T_OUT, clk), down(T_REL, clk), up(T_SU_DA, clk), up(T_H_DA, clk)
    return [dict(out=1, rel=1, smp=-su, early=True), dict(out=x // 2, rel=rel // 2, smp=-su // 2, early=False),
            dict(out=x // 2, rel=rel, smp=0, early=True), dict(out=x, rel=rel, smp=h - 1, early=False),
            dict(out=x, rel=1, smp=h - 1, early=True)]


BUGS = {"address most significant bit first": "select", "any address": "select", "never deselects": "select",
        "stores cut bytes": "cut", "bit count kept over a cut": "cut", "selection lost after a byte": "write",
        "repeats the last value": "read", "read-out most significant bit first": "read",
        "PL0 on the first clock": "read", "open drain": "read"}


def test_l3bus_selfcheck_vectors():
    """The source prints no example frame; these are its bit tables, by hand:
    the address byte of Table 4 and 000101, and the read-out order of Fig. 6."""
    # bit 0 first: type bits, then the address with its least significant bit (bit 2) first
    assert lsb(adr(DEVICE, DATA0)) == [0, 0, 1, 0, 1, 0, 0, 0] and adr(DEVICE, DATA0) == 0x14
    assert lsb(adr(DEVICE, DATA1)) == [1, 0, 1, 0, 1, 0, 0, 0] and adr(DEVICE, DATA1) == 0x15
    assert lsb(adr(DEVICE, STATUS)) == [0, 1, 1, 0, 1, 0, 0, 0] and adr(DEVICE, STATUS) == 0x16

    def frame(level, bits, t):
        """Hand-made edges of one window: (mode, clock, data, next cycle)."""
        mo, ck, da = [(t, level)], [], []
        t += 20
        for b in bits:
            ck += [(t, 0), (t + 20, 1)]
            da += [(t, b)]
            t += 40
        return mo, ck, da, t

    mode, clock, data, t = [(0, 0), (0, 1)], [(0, 0), (0, 1)], [(0, 1)], 100
    for level, bits in ((0, "00101000"), (1, "10100011"), (0, "10101000"), (1, "01011010"), (0, ""), (1, "01111110"),
                        (0, "01101000"), (1, "0010"), (0, "00001000"), (1, "11111111")):
        a, b, c, t = frame(level, [int(x) for x in bits], t)
        mode, clock, data = mode + a, clock + b, data + c
    stored, reads, _, bad = transactions(windows(mode, clock, data))
    assert not bad
    assert stored == [(0x14, 0xC5)]                     # DATA0 11000101: extended address 101 (Table 17)
    assert reads == [0b101101, 0b111111]                # PL0 first, on the second clock


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("name", DECODE + ("cut", "rtl"))
def test_l3bus_selfcheck_master(name, clk_hz):
    """The microcontroller keeps the source's minima, with and without junk."""
    m = script(name, clk_hz)
    rig = SimRig(None, clk_hz)
    rig.add(m)
    rig.run(cycles=m.end)
    assert check_source_minima(record(rig, m)) == []
    assert max(m.first + [0]) < 64


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_l3bus_selfcheck_model(clk_hz):
    """Right devices at the limits pass; one cycle past a limit fails; every
    mistake in BUGS is caught; every broken copy is caught on every device."""
    for kw in devices(clk_hz):
        for name in DECODE + ("cut", "rtl"):
            rig, m, rec = run_sim(name, clk_hz, Device(**kw))
            bad = check_content(rec, m, rig.out) + check_wire_timing(rec, m)
            assert not bad, (kw, name, bad[:4])
            if name in ("rtl", "read"):
                for what, r, which in broken_copies(rec, m):
                    assert caught(r, m, which, rig.out), "not caught on %s: %s" % (kw, what)
    x, rel, su, h = down(T_OUT, clk_hz), down(T_REL, clk_hz), up(T_SU_DA, clk_hz), up(T_H_DA, clk_hz)
    for kw, name, check in ((dict(out=x + 1), "read", "timing"), (dict(rel=rel + 1), "read", "timing"),
                            (dict(smp=h), "write", "content"), (dict(smp=-su - 1), "write", "content")):
        rig, m, rec = run_sim(name, clk_hz, Device(**kw))
        assert caught(rec, m, check, rig.out), "one cycle past the limit passes: %s" % kw
    for bug, name in BUGS.items():
        rig, m, rec = run_sim(name, clk_hz, Device(bug=bug))
        assert check_content(rec, m, rig.out) + check_wire_timing(rec, m), "passes: %s" % bug


@pj.need_sigrok()
def test_l3bus_selfcheck_sigrok(tmp_path):
    rig, m, rec = run_sim("select", pj.CLOCKS[0], Device())
    got = sigrok_bytes(rig, tmp_path, "m")
    assert got == own_bytes(rec) and len(got[0]) > 20 and len(got[1]) > 20


def test_l3bus_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, m, rec = run_fw("rtl", pj.CLOCKS[0], str(null))
    bad = check_content(rec, m, rig.out)
    assert any("outbox" in b for b in bad) and any("read-out" in b for b in bad)
    assert any("not driven" in b for b in check_wire_timing(rec, m))


# ---------------------------------------------------------------- the RTL

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """One short exchange: five stored bytes, one cut, one for another
    device, three read-outs. The host drains the outbox."""
    m = script("rtl", clk_hz)
    n = 2 * len(m.stored)

    def check(rig):
        rec = record(rig, m)
        bad = check_content(rec, m, rig.out) + check_wire_timing(rec, m)
        assert not bad, "\n".join(bad[:8])

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(m.first), models=[m],
                cycles=m.end + 2000 * n + 4000, pins={"mode": MODE, "clk": CLOCK, "data": DATA},
                max_words=512 if fw_words(clk_hz) > 256 else 256, drain=True, check=check)


def fw_words(clk_hz):
    """The words the firmware needs (256 when there is no firmware yet)."""
    path = pj.fw_path(FW)
    return pj.assemble(path, clk_hz, max_words=512)[2] if os.path.exists(path) else 256


def test_l3bus_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_l3bus_selfcheck_rtl_case():
    """The same case with the judge's own device in place of the chip."""
    case = rtl_case()
    rig = SimRig(Device(), case["clk_hz"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
