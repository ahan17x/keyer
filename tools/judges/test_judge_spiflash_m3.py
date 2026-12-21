"""Judge of catalogue protocol T2-50 spiflash, second version (spiflash_m3):
Keyer is the SPI master of a flash chip, as in test_judge_spiflash.py, but
SCK, MOSI and MISO come from the serializer's mode 3 (the hardware SPI
master of tile 0, docs/SPI_MODE3.md) with pin set k = 2. For every message
the firmware sends WREN, Page Program (PP) with the message's address and
data, polls Read Status Register (RDSR) until the Write In Progress bit
(WIP) is 0, reads the bytes back with READ and puts them in thread 0's
outbox. The other side is the judge's model of the chip (FlashModel) on the
pins, with the datasheet's MISO output time (tCLQV).

Sources: facts.md (KT50.n rows, those of the first version plus KT50.21 to
KT50.24); the task sheet is TASK.md.

Pins (the catalogue's bench set, F-007, and mode 3's pin set 2): SCK uio4
(pin 4), MOSI uio5 (pin 5), MISO ui5 (pin 13, driven by the model), CS_n
uo5 (pin 21, written by the firmware; 0 at reset).

The recording is decoded by sigrok's `spi` (mode 0, MSB first, 8-bit words,
CS# active low) stacked with `spiflash` (chip macronix_mx25l1605d) at the
pinned commit; the content compared is spiflash's Commands row. Besides the
first version's checks this judge reads the serializer's configuration
from the golden model at every SCK and MOSI edge (SerProbe), measures the
SCK reached and writes it to sck.json, and checks it against fC and fR.
"""

import bisect
import functools
import json
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402
import keyersim  # noqa: E402  (proto_judge put tools/ on the path)

FW = "spiflash_m3.s"
MAX_WORDS = 512                               # tile 0 (SPI_MODE3.md section 1)
SCK, MOSI, MISO, CS = 4, 5, 13, 21            # uio4, uio5, ui5, uo5
PINS = {"cs": CS, "sck": SCK, "mosi": MOSI, "miso": MISO}
K_PINSET = 2                                  # SERCFG bits 7:6
SERCFG_FIXED = 0x2C                           # cpol (bit 2), cpha (bit 3), msb (bit 5)
SERCFG_WANT = 0x20                            # cpol 0, cpha 0, msb first

MIN_SCK_HZ = 10_000_000      # TASK.md: SCK_HZ at least 10 MHz, and reached at 60 MHz
MODEL_SCK_HZ = 15_000_000    # the judge's own master (HALF = 2 at 60 and 50 MHz)
SLOW_SCK_HZ = 250_000        # test_..._timing and rtl_case: the firmware honours -D SCK_HZ
FMIN_HZ = 10_000             # KT50.12: fC and fR are at least 10 kHz (MX25L1605D)
FR_HZ = 33_000_000           # KT50.12: fR, READ
FC_HZ = 66_000_000           # KT50.22: fC, WREN and RDSR at 66 MHz (PP 86 MHz; the lower taken)
TCHL_READ_NS = 13.0          # KT50.13: tCH, tCL at fR
TCHL_NS = 5.5                # KT50.13: tCH, tCL at fC
TSHSL_NS = 40                # KT50.14: CS# deselect time
TCLQV_NS = 8                 # KT50.15: SO valid at most 8 ns after SCK falls (16 Mb part)
PAD_NS = 10                  # SPI_MODE3.md section 3: the pad round trip, "about 10 ns, an estimate"
SETUP_NS = 1000              # TASK.md: CS_n high and SCK low within 1 us of reset
RUN_US = 5000                # a decode run: 5 ms of wire time from reset
RTL_RUN_US = 1600            # rtl_case's run, at SCK_HZ = 250 kHz
BUSY_US = (40, 8, 120, 25)   # the model's WIP time after each PP, in turn
RTL_BUSY_US = 20
MAX_POLLS = 200              # the judge's own master: RDSR polls per message before it gives up

WREN, PP, READ, RDSR = 0x06, 0x02, 0x03, 0x05
CHIP = "macronix_mx25l1605d"
STACK = ["spi:clk=sck:miso=miso:mosi=mosi:cs=cs:cpol=0:cpha=0:bitorder=msb-first:wordsize=8"
         ":cs_polarity=active-low", "spiflash:chip=%s:format=hex" % CHIP]

JUDGE_DIR = os.path.dirname(os.path.abspath(__file__))
SCK_JSON = os.environ.get("KEYER_SCK_JSON") or os.path.join(JUDGE_DIR, "sck.json")


def half(clk_hz, sck_hz):
    """HALF of TASK.md: the fewest cycles in an SCK phase, so that SCK is
    at most sck_hz: ceil(CLK_HZ / (2 SCK_HZ))."""
    return -(-clk_hz // (2 * sck_hz))


def gap_min(clk_hz, h):
    """CS_n high between frames: HALF cycles and at least tSHSL."""
    return max(h, -(-TSHSL_NS * clk_hz // 1_000_000_000))


def miso_delay(clk_hz):
    """Cycles from SCK's fall on Keyer's pad to the new MISO bit there:
    tCLQV plus the pad round trip, rounded up (2 at 60 MHz, 1 at 50 MHz)."""
    return max(1, -(-(TCLQV_NS + PAD_NS) * clk_hz // 1_000_000_000))


# ---------------------------------------------------------------- messages

class Msg:
    def __init__(self, addr, data):
        self.addr, self.data = addr, bytes(data)

    def inbox(self):
        return [len(self.data), (self.addr >> 16) & 0xFF, (self.addr >> 8) & 0xFF, self.addr & 0xFF] + list(self.data)

    def __repr__(self):
        return "Msg(0x%06x, %s)" % (self.addr, self.data.hex())


def messages():
    """Four messages of 1 to 8 random bytes, each inside one 256-byte page of
    its own (KT50.7: PP wraps inside the page), addresses below 2 MiB
    (MX25L1605D, 16 Mbit). The same as the first version's."""
    rng = random.Random(50)
    lens = [8, 1] + [rng.randrange(1, 9) for _ in range(2)]
    pages = rng.sample(range(0x2000), len(lens))
    out = []
    for n, p in zip(lens, pages):
        off = rng.randrange(0, 257 - n)
        out.append(Msg(p * 256 + off, [rng.randrange(256) for _ in range(n)]))
    return out


def inbox(msgs):
    return [b for m in msgs for b in m.inbox()]


def readback(msgs):
    return b"".join(m.data for m in msgs)


RTL_MSG = Msg(0x012340, b"Keyer!")


# ---------------------------------------------------------------- the chip

class FlashModel:
    """The judge's SPI flash on the pins, written against the Rig interface
    (rig.cycle, rig.level, rig.set_ext, rig.cycles, rig.clk_hz). Mode 0: MOSI
    is sampled at each SCK rise (KT50.2). MISO: after each SCK fall the chip
    drives the next bit tCLQV later (KT50.15), seen on Keyer's pad after the
    pad round trip too (miso_delay); until then, since the output hold time
    is 0 (KT50.21), the line holds the wrong value. Outside status and data
    bytes MISO is 0. Memory starts erased (0xFF) or as `mem`; PP clears bits
    (KT50.17) after WREN set WEL (KT50.5) and makes WIP 1 for the next busy
    time (KT50.8); while WIP is 1 every command but RDSR is ignored (KT50.11).

    Reset: CS_n (uo5) is 0 and SCK is pulled up. Frames count from t0, the
    first cycle with CS_n high and SCK low, with no SCK rise before it
    (the 1 us limit on t0 is timing_problems' rule T0).

    `errors` lists what a real chip would reject or ignore; `frames` logs
    every frame (cmd, start, end, bytes in, bytes out)."""

    def __init__(self, busy_us=BUSY_US, mem=None, delay=None):
        self.busy_us = list(busy_us)
        self.delay = delay
        self.mem = dict(mem or {})
        self.wel = 0
        self.busy_until = -1
        self.n_pp = 0
        self.errors = []
        self.frames = []
        self.cs = self.sck = None
        self.t0 = None
        self.prev_sck = None
        self.pending = None
        self.d = None

    def busy(self, c):
        return c < self.busy_until

    def __call__(self, rig):
        c = rig.cycle
        cs, sck, mosi = rig.level(CS), rig.level(SCK), rig.level(MOSI)
        if self.t0 is None:
            if self.prev_sck is None:
                rig.set_ext(MISO, 0)
                self.d = self.delay or miso_delay(rig.clk_hz)
            elif sck == 1 and self.prev_sck == 0:
                self.errors.append("SCK rose at cycle %d, before CS_n was high with SCK low" % c)
            self.prev_sck = sck
            if cs == 1 and sck == 0:              # its 1 us limit is checked on the edges (T0)
                self.t0 = c
                self.cs, self.sck = cs, sck
            return
        if self.pending is not None and c >= self.pending[0]:
            rig.set_ext(MISO, self.pending[1])
            self.pending = None
        if cs != self.cs:
            if cs == 0:
                self._begin(c)
            else:
                self._end(c, rig)
        if cs == 0 and sck != self.sck:
            if sck == 1:
                self._rise(mosi)
            else:
                self._fall(c, rig)
        self.cs, self.sck = cs, sck

    def _begin(self, c):
        self.start, self.bits, self.cur, self.rx, self.tx = c, 0, 0, [], []
        self.was_busy = self.busy(c)
        self.outbyte = 0
        self.driving = False

    def _rise(self, mosi):
        self.cur = ((self.cur << 1) | mosi) & 0xFF
        self.bits += 1
        if self.bits % 8 == 0:
            self.rx.append(self.cur)

    def _fall(self, c, rig):
        i = self.bits
        if i % 8 == 0 and i > 0:
            self.outbyte, self.driving = self._next_out(c)
            self.tx.append(self.outbyte)
        b = (self.outbyte >> (7 - i % 8)) & 1 if i > 0 else 0
        if self.driving and self.d > 1:
            rig.set_ext(MISO, 1 - b)                 # not yet valid (tCLQX = 0)
            self.pending = (c + self.d - 1, b)
        else:
            rig.set_ext(MISO, b)
            self.pending = None

    def _next_out(self, c):
        """(byte, driven): the chip's next output byte, and whether it drives SO."""
        cmd = self.rx[0]
        if cmd == RDSR:
            return (1 if self.busy(c) else 0) | (self.wel << 1), True
        if cmd == READ and not self.was_busy and len(self.rx) >= 4:
            a = ((self.rx[1] << 16) | (self.rx[2] << 8) | self.rx[3]) + len(self.rx) - 4
            return self.mem.get(a & 0x1FFFFF, 0xFF), True
        return 0, False                  # the chip's SO is high impedance: the line reads 0

    def _end(self, c, rig):
        rig.set_ext(MISO, 0)
        self.pending = None
        rx, bits = self.rx, self.bits
        cmd = rx[0] if rx else None
        self.frames.append((cmd, self.start, c, list(rx), list(self.tx)))
        where = "frame %d (cycles %d to %d)" % (len(self.frames), self.start, c)
        if bits == 0:
            self.errors.append("%s: CS_n low with no SCK rise" % where)
            return
        if bits % 8:
            self.errors.append("%s: %d bits, not whole bytes (KT50.4)" % (where, bits))
            return
        if self.was_busy and cmd != RDSR:
            self.errors.append("%s: command %02Xh while WIP = 1 (KT50.11)" % (where, cmd))
            return
        if cmd == WREN:
            if len(rx) != 1:
                self.errors.append("%s: WREN of %d bytes" % (where, len(rx)))
            else:
                self.wel = 1
        elif cmd == PP:
            if len(rx) < 5:
                self.errors.append("%s: PP of %d bytes, needs 5 or more (KT50.6)" % (where, len(rx)))
            elif not self.wel:
                self.errors.append("%s: PP without WREN (KT50.5)" % where)
            else:
                a = (rx[1] << 16) | (rx[2] << 8) | rx[3]
                for i, d in enumerate(rx[4:]):
                    aa = ((a & ~0xFF) | ((a + i) & 0xFF)) & 0x1FFFFF
                    self.mem[aa] = self.mem.get(aa, 0xFF) & d
                us = self.busy_us[self.n_pp % len(self.busy_us)]
                self.n_pp += 1
                self.busy_until = c + rig.cycles(us * 1000)
                self.wel = 0
        elif cmd == RDSR:
            if len(rx) < 2:
                self.errors.append("%s: RDSR with no status byte read" % where)
        elif cmd == READ:
            if len(rx) < 5:
                self.errors.append("%s: READ of %d bytes, needs 5 or more" % (where, len(rx)))
        else:
            self.errors.append("%s: command %02Xh is not one of WREN, PP, RDSR, READ" % (where, cmd))


class SerProbe:
    """Golden model only (it reads rig.m.ser, keyersim's Serializer): logs
    (cycle, cfg, tx_state, owner's timer period) whenever one changes. A
    model runs before each step, so at cycle c it sees the state after the
    tick that wrote the pad level recorded at c."""

    def __init__(self):
        self.log = []

    def __call__(self, rig):
        s = rig.m.ser
        st = (s.cfg, s.tx_state, rig.m.threads[s.owner].period)
        if not self.log or self.log[-1][1:] != st:
            self.log.append((rig.cycle,) + st)

    def at(self, c):
        """The logged state at cycle c."""
        keys = [x[0] for x in self.log]
        i = bisect.bisect_right(keys, c) - 1
        return self.log[max(i, 0)]

    def at_all(self, cycles):
        keys = [x[0] for x in self.log]
        return [self.log[max(bisect.bisect_right(keys, c) - 1, 0)] for c in cycles]


# ---------------------------------------------------------------- the judge's own master

class PyRig:
    """A Rig without a core: the judge's Python master drives CS_n, SCK and
    MOSI, the FlashModel drives MISO. Same interface as proto_judge.Rig for
    what models and checks use. Starts as the chip does: CS_n 0 (uo5 at
    reset), SCK and MOSI 1 (uio pull-ups)."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.lv = {CS: 0, SCK: 1, MOSI: 1, MISO: 0}
        self._e = {p: [(0, v)] for p, v in self.lv.items()}

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def level(self, pin):
        return self.lv[pin]

    def drive(self, pin, v):
        v = 1 if v else 0
        if self.lv[pin] == v:
            return
        self.lv[pin] = v
        e = self._e[pin]
        if e[-1][0] == self.cycle:
            e.pop()
            if e and e[-1][1] == v:
                return
        e.append((self.cycle, v))

    set_ext = drive

    def edges(self, pin):
        return list(self._e[pin])

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


def py_master(rig, msgs, h, out, t=None):
    """TASK.md's sequence. Timing `t` (cycles): start, reset to CS_n high
    (SCK falls a cycle later); lo and hi, the SCK low and high phases; lead,
    MOSI set this long before each rise (at most lo); setup, CS_n fall to the
    first rise; tail, the last fall to CS_n rise (0: the same cycle); gap,
    CS_n high between frames. MISO is sampled at each rise, as sigrok does."""
    t = dict(dict(start=1, lo=h, hi=h, lead=h, setup=h, tail=1, gap=gap_min(rig.clk_hz, h)), **(t or {}))

    def frame(tx):
        rx = []
        rig.drive(CS, 0)
        first = True
        for b in tx:
            v = 0
            for i in range(7, -1, -1):
                yield (t["setup"] if first else t["lo"]) - t["lead"]
                first = False
                rig.drive(MOSI, (b >> i) & 1)
                yield t["lead"]
                rig.drive(SCK, 1)
                v = (v << 1) | rig.level(MISO)
                yield t["hi"]
                rig.drive(SCK, 0)
            rx.append(v)
        yield t["tail"]
        rig.drive(CS, 1)
        yield t["gap"]
        return rx

    yield t["start"]
    rig.drive(CS, 1)
    yield 1
    rig.drive(SCK, 0)
    rig.drive(MOSI, 0)
    yield h
    for m in msgs:
        a = [(m.addr >> 16) & 0xFF, (m.addr >> 8) & 0xFF, m.addr & 0xFF]
        yield from frame([WREN])
        yield from frame([PP] + a + list(m.data))
        for _ in range(MAX_POLLS):               # a master that reads MISO wrongly gives up
            st = (yield from frame([RDSR, 0]))[1]
            if not st & 1:
                break
        rd = yield from frame([READ] + a + [0] * len(m.data))
        out.extend(rd[4:])


def run_model(msgs, clk_hz, sck_hz=MODEL_SCK_HZ, busy_us=BUSY_US, t=None):
    """(rig, model, bytes read back): the judge's master and chip."""
    rig = PyRig(clk_hz)
    model = FlashModel(busy_us)
    out = []
    gen = py_master(rig, msgs, half(clk_hz, sck_hz), out, t)
    wait = 0
    while True:
        model(rig)
        try:
            while wait <= 0:
                wait = next(gen)
        except StopIteration:
            break
        rig.cycle += 1
        wait -= 1
    rig.cycle += half(clk_hz, sck_hz) + 4
    return rig, model, bytes(out)


# ---------------------------------------------------------------- decoding

_PP = re.compile(r"^Page program \(addr 0x([0-9a-f]{6}), (\d+) bytes\): ?([0-9a-f ]*)$")
_RD = re.compile(r"^Read data \(addr 0x([0-9a-f]{6}), (\d+) bytes\): ?([0-9a-f ]*)$")


def decoded(vcd):
    """(events, problems). events: ('WREN',), ('PP', addr, data),
    ('RDSR', wip), ('READ', addr, data) or ('?', text), from spiflash's
    Commands row in order; problems: warning annotations of either layer,
    spiflash's 'Unknown command' and spi's 'CS# was deasserted' notes."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row in ("Warnings", "Other") or "arning" in a.row
                or "Unknown command" in a.text or "Warning" in a.text or "deasserted" in a.text]
    sf = [a for a in anns if a.pd.startswith("spiflash")]
    status = {a.end: a.text for a in sf if a.row == "Bits" and "operation in progress" in a.text}
    events = []
    for a in sf:
        if a.row != "Commands":
            continue
        t = a.text
        m = _PP.match(t) or _RD.match(t)
        if m:
            data = bytes(int(x, 16) for x in m.group(3).split())
            kind = "PP" if t.startswith("Page") else "READ"
            if len(data) != int(m.group(2)):
                events.append(("?", t))
            else:
                events.append((kind, int(m.group(1), 16), data))
        elif "(WREN)" in t:
            events.append(("WREN",))
        elif "(RDSR)" in t:
            s = status.get(a.end, "")
            wip = 0 if s.startswith("No write operation in progress") else 1 if s.startswith("Write operation") else None
            events.append(("RDSR", wip))
        else:
            events.append(("?", t))
    return events, problems


def mismatch(events, msgs):
    """None when the events are, for each message in turn: WREN, PP of its
    address and data, one or more RDSR of which the last reads WIP = 0, READ
    of its address and data; otherwise what differs."""
    got = []
    for e in events:
        if e[0] == "RDSR" and got and got[-1][0] == "POLL":
            got[-1] = ("POLL", got[-1][1] + (e[1],))
        elif e[0] == "RDSR":
            got.append(("POLL", (e[1],)))
        else:
            got.append(e)
    want = []
    for m in msgs:
        want += [("WREN",), ("PP", m.addr, m.data), ("POLL",), ("READ", m.addr, m.data)]
    for i, w in enumerate(want):
        if i >= len(got):
            return "item %d: wanted %s, the recording ends (decoded %s)" % (i, show(w), [show(g) for g in got])
        g = got[i]
        if w[0] == "POLL":
            if g[0] != "POLL" or g[1][-1] != 0:
                return "item %d: wanted RDSR until WIP = 0, got %s" % (i, show(g))
        elif g != w:
            return "item %d: wanted %s, got %s" % (i, show(w), show(g))
    if len(got) > len(want):
        return "after the last message: %s" % [show(g) for g in got[len(want):]]
    return None


def show(e):
    if e[0] in ("PP", "READ"):
        return "%s 0x%06x %s" % (e[0], e[1], e[2].hex())
    if e[0] == "POLL":
        return "RDSR WIP %s" % list(e[1]) if len(e) > 1 else "RDSR until WIP = 0"
    return " ".join(str(x) for x in e)


# ---------------------------------------------------------------- timing

def _level(edges, c):
    """The level after the changes of cycle c."""
    i = bisect.bisect_right([x for x, _ in edges], c) - 1
    return edges[max(i, 0)][1]


def setup_end(cs, sck):
    """t0: the first cycle at which CS_n is high and SCK low, or None."""
    for c in sorted({x for x, _ in cs} | {x for x, _ in sck}):
        if _level(cs, c) == 1 and _level(sck, c) == 0:
            return c
    return None


def frames_of(cs, t0, t_end=None):
    """[(fall, rise)] of CS_n after t0; a frame still open ends at t_end."""
    out, start = [], None
    for c, v in cs:
        if c <= t0:
            continue
        if v == 0:
            start = c
        elif start is not None:
            out.append((start, c))
            start = None
    if start is not None:
        out.append((start, t_end if t_end is not None else float("inf")))
    return out


def timing_problems(cs, sck, mosi, clk_hz, sck_hz, t_end=None):
    """TASK.md's timing rules T0 to T6 and T8 on the edge lists; [] when all hold."""
    h = half(clk_hz, sck_hz)
    dq = miso_delay(clk_hz)
    pmax = clk_hz // FMIN_HZ
    gap = gap_min(clk_hz, h)
    out = []
    t0 = setup_end(cs, sck)
    if t0 is None:
        return ["CS_n is never high with SCK low"]
    if t0 > clk_hz // 1_000_000:
        out.append("CS_n high with SCK low only at cycle %d, more than 1 us after reset" % t0)
    for c, v in sck[1:]:
        if c <= t0 and v == 1:
            out.append("SCK rises at cycle %d, before CS_n is high with SCK low" % c)
    frames = frames_of(cs, t0, t_end)
    if frames and frames[-1][1] == (t_end if t_end is not None else float("inf")):
        out.append("CS_n still low at the end of the run (frame from cycle %d)" % frames[-1][0])
    for (f0, r0), (f1, _) in zip(frames, frames[1:]):
        if f1 - r0 < gap:
            out.append("CS_n high for %d cycles at %d, the minimum is %d (tSHSL, HALF)" % (f1 - r0, r0, gap))
    starts = [f for f, _ in frames]
    # SCK high only inside a frame (from t0 on)
    for (c0, v), nxt in zip(sck, sck[1:] + [(t_end if t_end is not None else float("inf"), None)]):
        if v != 1 or c0 < t0:
            continue
        i = bisect.bisect_right(starts, c0) - 1
        if i < 0 or not (frames[i][0] <= c0 and nxt[0] <= frames[i][1]):
            out.append("SCK high from cycle %d to %d while CS_n is high" % (c0, nxt[0]))
    for f, r in frames:
        rises = [c for c, v in sck if v == 1 and f <= c < r]
        falls = [c for c, v in sck if v == 0 and f <= c <= r]
        if not rises:
            out.append("frame at %d: no SCK rise" % f)
            continue
        if len(rises) % 8:
            out.append("frame at %d: %d SCK rises, not whole bytes" % (f, len(rises)))
        if rises[0] - f < h:
            out.append("frame at %d: first SCK rise %d cycles after CS_n fell, minimum %d" % (f, rises[0] - f, h))
        if r - rises[-1] < h:
            out.append("frame at %d: CS_n rose %d cycles after the last SCK rise, minimum %d" % (f, r - rises[-1], h))
        for a in rises:
            j = bisect.bisect_right(falls, a)
            if j < len(falls) and falls[j] - a < h:
                out.append("SCK high for %d cycles at %d, minimum %d" % (falls[j] - a, a, h))
        for a in falls:
            j = bisect.bisect_right(rises, a)
            if j < len(rises) and rises[j] - a < h:
                out.append("SCK low for %d cycles at %d, minimum %d" % (rises[j] - a, a, h))
            elif j < len(rises) and rises[j] - a < dq:
                out.append("SCK low for %d cycles at %d: MISO is valid only %d cycles after SCK falls "
                           "(tCLQV + 10 ns, T8)" % (rises[j] - a, a, dq))
        for a, b in zip(rises, rises[1:]):
            if b - a > pmax:
                out.append("SCK period of %d cycles at %d, longer than 1/10 kHz = %d cycles" % (b - a, a, pmax))
        for c, _ in mosi:
            if not f <= c < r:
                continue
            if _level(sck, c) == 1:
                out.append("MOSI changes at cycle %d while SCK is high" % c)
                continue
            j = bisect.bisect_right(rises, c)
            if j < len(rises) and rises[j] - c < max(1, h // 2):
                out.append("MOSI changes %d cycles before an SCK rise (at %d), minimum %d"
                           % (rises[j] - c, c, max(1, h // 2)))
    return out[:20]


def mode_problems(probe, cs, sck, mosi, t_end=None):
    """T7: every SCK edge from t0 on, and every MOSI edge inside a frame,
    was written by the serializer: configuration mode 3, pin set 2, cpol 0,
    cpha 0, MSB first, and the transmitter not idle after the edge."""
    t0 = setup_end(cs, sck)
    if t0 is None:
        return ["CS_n is never high with SCK low"]
    frames = frames_of(cs, t0, t_end)
    starts = [f for f, _ in frames]

    def in_frame(c):
        i = bisect.bisect_right(starts, c) - 1
        return i >= 0 and frames[i][0] <= c <= frames[i][1]

    out = []
    for name, edges, always in (("SCK", sck, True), ("MOSI", mosi, False)):
        cyc = [c for c, _ in edges[1:] if c > t0 and (always or in_frame(c))]
        for c, (_, cfg, st, _) in zip(cyc, probe.at_all(cyc)):
            if cfg & 3 != 3 or (cfg >> 6) & 3 != K_PINSET:
                out.append("%s edge at cycle %d with the serializer in mode %d, pin set %d (SERCFG %02Xh)"
                           % (name, c, cfg & 3, (cfg >> 6) & 3, cfg))
            elif cfg & SERCFG_FIXED != SERCFG_WANT:
                out.append("%s edge at cycle %d with SERCFG %02Xh: cpol %d, cpha %d, msb %d"
                           % (name, c, cfg, (cfg >> 2) & 1, (cfg >> 3) & 1, (cfg >> 5) & 1))
            elif st not in (keyersim.SER_TX_DATA, keyersim.SER_TX_TAIL):
                out.append("%s edge at cycle %d while the serializer's transmitter is idle: "
                           "a pin instruction moved it" % (name, c))
            if len(out) >= 10:
                return out
    return out


def sck_report(rig, model, probe=None):
    """(stats, problems): the SCK the recording reached, per frame and per
    byte, and the datasheet's limits on it (KT50.12, KT50.13, KT50.22):
    each period inside a frame at least 1/fR for READ and 1/fC otherwise,
    each high and low phase at least tCH/tCL."""
    clk = rig.clk_hz
    sck = rig.edges(SCK)
    rises_all = [c for c, v in sck if v == 1]
    falls_all = [c for c, v in sck if v == 0]
    problems = []
    byte_periods = {"read": [], "other": []}
    phases = []
    nbytes = 0
    for cmd, f, r, rx, tx in model.frames:
        rises = [c for c in rises_all if f <= c < r]
        falls = [c for c in falls_all if f <= c <= r]
        kind = "read" if cmd == READ else "other"
        lim_hz = FR_HZ if cmd == READ else FC_HZ
        tmin = TCHL_READ_NS if cmd == READ else TCHL_NS
        for seq in (rises, falls):
            for a, b in zip(seq, seq[1:]):
                if rig.ns(b - a) < 1e9 / lim_hz - 1e-6:
                    problems.append("SCK period %.1f ns at cycle %d in a %02Xh frame, faster than %d MHz"
                                    % (rig.ns(b - a), a, cmd if cmd is not None else 0, lim_hz // 1_000_000))
        for a in rises:
            j = bisect.bisect_right(falls, a)
            if j < len(falls):
                phases.append(falls[j] - a)
                if rig.ns(falls[j] - a) < tmin - 1e-6:
                    problems.append("SCK high %.1f ns at cycle %d, tCH minimum %.1f ns" % (rig.ns(falls[j] - a), a, tmin))
        for a in falls:
            j = bisect.bisect_right(rises, a)
            if j < len(rises):
                phases.append(rises[j] - a)
                if rig.ns(rises[j] - a) < tmin - 1e-6:
                    problems.append("SCK low %.1f ns at cycle %d, tCL minimum %.1f ns" % (rig.ns(rises[j] - a), a, tmin))
        for k in range(0, len(rises) - 7, 8):
            byte = rises[k:k + 8]
            nbytes += 1
            byte_periods[kind] += [b - a for a, b in zip(byte, byte[1:])]
    allp = byte_periods["read"] + byte_periods["other"]

    def hz(p):
        return round(clk / p) if p else None

    stats = {
        "clk_hz": clk,
        "sck_hz_fastest": hz(min(allp)) if allp else None,
        "sck_hz_slowest_in_a_byte": hz(max(allp)) if allp else None,
        "sck_hz_read": hz(min(byte_periods["read"])) if byte_periods["read"] else None,
        "sck_hz_other": hz(min(byte_periods["other"])) if byte_periods["other"] else None,
        "min_phase_ns": round(rig.ns(min(phases)), 2) if phases else None,
        "frames": len(model.frames),
        "bytes": nbytes,
        "wire_us_first_cs_fall_to_last_cs_rise": (round(rig.ns(model.frames[-1][2] - model.frames[0][1]) / 1000, 2)
                                                  if model.frames else None),
        "readback_done_us": round(rig.ns(rig.out_at[0][-1]) / 1000, 2) if getattr(rig, "out_at", {0: []})[0] else None,
    }
    if probe is not None:
        t0 = setup_end(rig.edges(CS), sck) or 0
        stats["timer_periods_T_at_sck_edges"] = sorted({x[3] for x in probe.at_all([c for c, _ in sck[1:] if c > t0])})
    first = [b for b in problems if "faster than" in b][:5]
    return stats, first + [b for b in problems if "faster than" not in b][:5]


def write_sck_json(stats):
    data = {}
    if os.path.exists(SCK_JSON):
        try:
            with open(SCK_JSON) as f:
                data = json.load(f)
        except ValueError:
            data = {}
    data[str(stats["clk_hz"])] = stats
    with open(SCK_JSON, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")


# ---------------------------------------------------------------- the firmware

def fw():
    p = pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the firmware for T2-50 spiflash_m3 is not written yet" % p)
    return p


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, sck_hz=None, path=None, n_msgs=4):
    """(rig, model, probe, msgs): the firmware with the judge's chip, all
    messages queued in thread 0's inbox at the start, RUN_US of wire time."""
    msgs = messages()[:n_msgs]
    rig = pj.Rig(path or fw(), clk_hz, {"SCK_HZ": sck_hz} if sck_hz else None, max_words=MAX_WORDS)
    model = rig.add(FlashModel())
    probe = rig.add(SerProbe())
    rig.send(inbox(msgs))
    rig.run(cycles=clk_hz // 1_000_000 * RUN_US)
    return rig, model, probe, msgs


def fw_sck_hz(rig):
    sck = rig.syms.get("SCK_HZ")
    assert sck, "the source must define .equ SCK_HZ"
    return sck


def fw_timing(rig, sck_hz):
    return timing_problems(rig.edges(CS), rig.edges(SCK), rig.edges(MOSI), rig.clk_hz, sck_hz, rig.cycle)


def fw_mode(rig, probe):
    return mode_problems(probe, rig.edges(CS), rig.edges(SCK), rig.edges(MOSI), rig.cycle)


_FAULT_LINE = re.compile(r"^\s+(LATE|UNBOUNDED|LIMIT)\b", re.M)


def _check_timing_nod(path):
    import subprocess
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_spiflash_m3_fits(clk_hz):
    path = fw()
    _, syms, words = pj.assemble(path, clk_hz, max_words=MAX_WORDS)
    assert words <= MAX_WORDS, "%d words" % words
    sck = syms.get("SCK_HZ")
    assert sck is not None and sck >= MIN_SCK_HZ, \
        "the source must define .equ SCK_HZ, at least %d (got %s)" % (MIN_SCK_HZ, sck)
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not _FAULT_LINE.search(report), "LATE, UNBOUNDED or LIMIT line, waived or not:\n" + report
    ok, report = _check_timing_nod(path)
    assert ok, "keyerasm --check-timing with no -D:\n" + report
    assert not _FAULT_LINE.search(report), "LATE, UNBOUNDED or LIMIT line with no -D:\n" + report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_spiflash_m3_decodes(clk_hz, tmp_path):
    rig, model, _, msgs = run_fw(clk_hz)
    events, problems = decoded(rig.vcd(tmp_path / "f.vcd", PINS))
    assert not problems, problems[:5]
    bad = mismatch(events, msgs)
    assert bad is None, bad
    assert not model.errors, model.errors[:5]
    got = bytes(rig.out[0])
    assert got == readback(msgs), "outbox %s, wanted %s" % (got.hex(), readback(msgs).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_spiflash_m3_mode(clk_hz):
    """T7: SCK and MOSI moved by serializer mode 3, pin set 2, SPI mode 0, MSB first."""
    rig, model, probe, _ = run_fw(clk_hz)
    bad = fw_mode(rig, probe)
    assert not bad, bad
    assert model.frames, "no frame on the bus"


def test_spiflash_m3_timing():
    """The datasheet's timing that sigrok does not check (TASK.md T0 to T7),
    at 60 MHz with the source's SCK_HZ and with -D SCK_HZ=250000 (one
    message)."""
    rig, model, probe, msgs = run_fw(pj.CLOCKS[0])
    bad = fw_timing(rig, fw_sck_hz(rig))
    assert not bad, bad
    assert not fw_mode(rig, probe), fw_mode(rig, probe)
    assert not model.errors, model.errors[:5]
    assert bytes(rig.out[0]) == readback(msgs), "outbox %s" % bytes(rig.out[0]).hex()
    rig, model, probe, msgs = run_fw(pj.CLOCKS[0], SLOW_SCK_HZ, n_msgs=1)
    bad = fw_timing(rig, SLOW_SCK_HZ)
    assert not bad, ["at SCK_HZ = %d" % SLOW_SCK_HZ] + bad
    assert not fw_mode(rig, probe), fw_mode(rig, probe)
    assert not model.errors, model.errors[:5]
    assert bytes(rig.out[0]) == readback(msgs), "outbox at SCK_HZ = %d: %s" % (SLOW_SCK_HZ, bytes(rig.out[0]).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_spiflash_m3_sck(clk_hz):
    """The SCK reached, printed and written to sck.json; checked against fR
    (READ), fC (the rest), tCH and tCL; at 60 MHz at least 10 MHz in every byte."""
    rig, model, probe, _ = run_fw(clk_hz)
    stats, bad = sck_report(rig, model, probe)
    stats["sck_hz_source"] = fw_sck_hz(rig)
    print("spiflash_m3 SCK at %d Hz: %s" % (clk_hz, json.dumps(stats, sort_keys=True)))
    write_sck_json(stats)
    assert stats["bytes"] > 0, "no byte on the bus"
    assert not bad, bad
    if clk_hz == pj.CLOCKS[0]:
        assert stats["sck_hz_slowest_in_a_byte"] >= MIN_SCK_HZ, \
            "SCK inside a byte as slow as %d Hz at 60 MHz, the minimum is %d" % (
                stats["sck_hz_slowest_in_a_byte"], MIN_SCK_HZ)


def broken_mosi(cs, sck, mosi, frame_no=1, bit=32):
    """MOSI inverted around SCK rise `bit` of frame `frame_no` (0-based,
    counted from t0): with the defaults, the first data bit of the first PP."""
    t0 = setup_end(cs, sck)
    f = frames_of(cs, t0)[frame_no][0]
    rises = [c for c, v in sck if v == 1 and c >= f]
    falls = [c for c, v in sck if v == 0 and c >= f]
    a = max(x for x in [f] + falls if x < rises[bit])
    b = min(x for x in falls if x > rises[bit])
    return pj.invert(mosi, a, b)


@pj.need_sigrok()
def test_spiflash_m3_broken(tmp_path):
    rig, _, _, msgs = run_fw(pj.CLOCKS[0])
    bad = broken_mosi(rig.edges(CS), rig.edges(SCK), rig.edges(MOSI))
    events, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"mosi": bad}))
    assert mismatch(events, msgs) is not None


def model_timing(rig, sck_hz=MODEL_SCK_HZ, mosi=None):
    return timing_problems(rig.edges(CS), rig.edges(SCK), mosi or rig.edges(MOSI), rig.clk_hz, sck_hz, rig.cycle)


@pj.need_sigrok()
def test_spiflash_m3_selfcheck_model(tmp_path):
    """The judge's own master and chip pass the decode and timing checks, at
    both clocks and at the limits TASK.md gives; broken copies fail."""
    for clk in pj.CLOCKS:
        msgs = messages()
        rig, model, out = run_model(msgs, clk)
        assert not model.errors, model.errors
        assert out == readback(msgs)
        assert model_timing(rig) == []
        assert rig.cycle < clk // 1_000_000 * RUN_US / 2, "the judge's master needs %d cycles" % rig.cycle
        events, problems = decoded(rig.vcd(tmp_path / "m.vcd", PINS))
        assert not problems, problems[:5]
        assert mismatch(events, msgs) is None, mismatch(events, msgs)
        assert sum(1 for e in events if e == ("RDSR", 1)) >= 3      # the model was busy when polled
        bad = broken_mosi(rig.edges(CS), rig.edges(SCK), rig.edges(MOSI))
        events, _ = decoded(rig.vcd(tmp_path / "mb.vcd", PINS, edges={"mosi": bad}))
        assert mismatch(events, msgs) is not None
        # TASK.md's limits: phases of HALF, MOSI max(1, HALF / 2) before the
        # rise, CS_n rising in the cycle of the last fall, CS_n high for the
        # minimum gap, CS_n high with SCK low 1 us after reset
        h = half(clk, MODEL_SCK_HZ)
        us = clk // 1_000_000
        lim = dict(lo=h, hi=h, lead=max(1, h // 2), setup=h, tail=0, gap=gap_min(clk, h), start=us - 1)
        rig, model, out = run_model(msgs, clk, t=lim)
        assert not model.errors and out == readback(msgs), (model.errors, out.hex())
        assert model_timing(rig) == []
        events, problems = decoded(rig.vcd(tmp_path / "ml.vcd", PINS))
        assert not problems and mismatch(events, msgs) is None, (problems[:3], mismatch(events, msgs))
        # one cycle past each limit
        for k, v in (("lo", h - 1), ("hi", h - 1), ("lead", max(1, h // 2) - 1), ("setup", h - 1),
                     ("gap", gap_min(clk, h) - 1), ("start", us)):
            rig, model, _ = run_model(msgs[:1], clk, t=dict(lim, **{k: v}))
            assert model_timing(rig), "%s = %d passed the timing check" % (k, v)
    clk = pj.CLOCKS[0]
    # the slowest SCK: a period of 1 / 10 kHz passes, one cycle more fails
    p = clk // FMIN_HZ
    rig, model, out = run_model(messages()[:1], clk, t=dict(lo=p // 2, hi=p - p // 2))
    assert model_timing(rig) == [] and not model.errors and out == readback(messages()[:1])
    events, problems = decoded(rig.vcd(tmp_path / "ms.vcd", PINS))
    assert not problems and mismatch(events, messages()[:1]) is None
    rig, _, _ = run_model(messages()[:1], clk, t=dict(lo=p // 2 + 1, hi=p - p // 2))
    assert model_timing(rig)
    # a MOSI change in the cycle of an SCK rise
    rig, _, _ = run_model(messages()[:1], clk)
    r = [c for c, v in rig.edges(SCK) if v == 1][3]
    assert model_timing(rig, mosi=pj.invert(rig.edges(MOSI), r, r + 2 * half(clk, MODEL_SCK_HZ)))
    # SCK rising before CS_n goes high after reset
    rig, _, _ = run_model(messages()[:1], clk)
    sck = [(0, 1), (2, 0), (3, 1), (4, 0)] + [e for e in rig.edges(SCK) if e[0] > 4]
    assert timing_problems(rig.edges(CS), sck, rig.edges(MOSI), clk, MODEL_SCK_HZ, rig.cycle)
    # rtl_case's check on the judge's own waveform, at 60 MHz and at the
    # bench's 50 MHz, the latter written at 1 us like the AD3
    for clk in pj.CLOCKS:
        case = rtl_case(clk)
        sck_hz = case["symbols"]["SCK_HZ"]
        rig, model, out = run_model([RTL_MSG], clk, sck_hz, (RTL_BUSY_US,))
        assert not model.errors and out == RTL_MSG.data and model_timing(rig, sck_hz) == []
        assert 2 * rig.cycle < case["cycles"], "rtl_case runs %d cycles, the judge's master needs %d" % (
            case["cycles"], rig.cycle)
        case["check"](rig)
        if clk == 50_000_000:
            us = clk // 1_000_000
            coarse = PyRig(clk)
            coarse._e = {q: [(int(round(c / us)) * us, v) for c, v in rig.edges(q)] for q in PINS.values()}
            coarse.cycle = rig.cycle
            case["check"](coarse)


def test_spiflash_m3_selfcheck_sck():
    """The fC / fR / tCH check: SCK at 30 MHz (HALF 1 at 60 MHz) is inside
    the datasheet; 50 MHz (HALF 1 at 100 MHz) is past fR for READ, and the
    phases are under tCH. The 60 MHz waveform also fails on MISO (late)."""
    msgs = messages()[:1]
    rig, model, out = run_model(msgs, 60_000_000, 30_000_000)
    stats, bad = sck_report(rig, model)
    assert not bad and stats["sck_hz_fastest"] == 30_000_000 and stats["sck_hz_read"] == 30_000_000, (stats, bad)
    assert out != readback(msgs), "MISO sampled one cycle after SCK rose read the bytes at HALF 1"
    rig, model, out = run_model(msgs, 100_000_000, 50_000_000)
    stats, bad = sck_report(rig, model)
    assert any("faster than 33 MHz" in b for b in bad), bad
    assert any("tCH" in b or "tCL" in b for b in bad), bad
    assert not any("faster than 66 MHz" in b for b in bad), bad


# A short mode-3 program (not the task's firmware): CS_n low, READ of
# RTL_MSG's address, 6 bytes read with one SERRX each and pushed to the
# outbox, CS_n high. PER is the owner's timer period T.
PROBE_M3 = """
        .equ CLK_HZ, 60000000
        .equ PER, 2
        set uo5
        clr uio4
        oen uio4
        clr uio5
        oen uio5
        ldi r0, PER
        sett r0
        ldi r0, 0xB3
        sercfg r0
        delay 4
        clr uo5
        seri 0x03
        serrx r1
        seri 0x01
        serrx r1
        seri 0x23
        serrx r1
        seri 0x40
        serrx r1
        ldi r2, 6
rd:     seri 0
        serrx r1
        push r1
        djnz r2, rd
        serwt
        set uo5
        halt
"""

# The same READ with SCK and MOSI moved by pin instructions (mode 3 never set).
PROBE_BITBANG = """
        .equ CLK_HZ, 60000000
        set uo5
        clr uio4
        oen uio4
        clr uio5
        oen uio5
        delay 4
        clr uo5
        ldi r2, 80
bit:    set uio4
        clr uio4
        djnz r2, bit
        set uo5
        halt
"""


def run_probe(tmp_path, src, clk_hz, per=None, delay=None):
    path = tmp_path / "probe.s"
    path.write_text(src)
    rig = pj.Rig(str(path), clk_hz, {"PER": per} if per else None, max_words=MAX_WORDS)
    mem = {RTL_MSG.addr + i: b for i, b in enumerate(RTL_MSG.data)}
    model = rig.add(FlashModel(mem=mem, delay=delay))
    probe = rig.add(SerProbe())
    rig.run(cycles=4000)
    return rig, model, probe


def probe_timing(rig, per):
    return timing_problems(rig.edges(CS), rig.edges(SCK), rig.edges(MOSI), rig.clk_hz,
                           rig.clk_hz // (2 * per), rig.cycle)


@pj.need_sigrok()
def test_spiflash_m3_selfcheck_miso(tmp_path):
    """The chip model's MISO time against the real engine, with a short
    mode-3 READ. At 60 MHz the new bit is valid 2 cycles after SCK falls
    (tCLQV + 10 ns = 18 ns): at T = 2 the engine, sigrok and every rule
    agree on the bytes. At T = 1 (30 MHz, inside fR) MISO is still the old
    bit at SCK's rise, the sampling edge of SPI mode 0: sigrok reads wrong
    bytes and rule T8 fails, although the engine, which takes MISO 2 T
    cycles after the fall, still reads them right. A chip slower than 2 T
    cycles makes the engine itself read wrong bytes (the model's invalid
    window works on the real engine). A bit-banged frame fails the mode
    check (T7)."""
    clk = pj.CLOCKS[0]
    rig, model, probe = run_probe(tmp_path, PROBE_M3, clk, 2)
    assert bytes(rig.out[0]) == RTL_MSG.data, bytes(rig.out[0]).hex()
    assert not model.errors and not fw_mode(rig, probe), (model.errors, fw_mode(rig, probe))
    assert probe_timing(rig, 2) == []
    events, problems = decoded(rig.vcd(tmp_path / "p2.vcd", PINS))
    assert not problems and events == [("READ", RTL_MSG.addr, RTL_MSG.data)], (events, problems)
    rig, model, probe = run_probe(tmp_path, PROBE_M3, clk, 1)
    assert bytes(rig.out[0]) == RTL_MSG.data, bytes(rig.out[0]).hex()
    assert not fw_mode(rig, probe)
    stats, bad = sck_report(rig, model, probe)
    assert not bad and stats["sck_hz_fastest"] == 30_000_000, (stats, bad)
    assert any("T8" in x for x in probe_timing(rig, 1)), probe_timing(rig, 1)
    events, _ = decoded(rig.vcd(tmp_path / "p1.vcd", PINS))
    assert events and events != [("READ", RTL_MSG.addr, RTL_MSG.data)], events
    for per in (1, 2, 3):
        rig, _, _ = run_probe(tmp_path, PROBE_M3, clk, per, delay=2 * per)
        assert bytes(rig.out[0]) == RTL_MSG.data, (per, bytes(rig.out[0]).hex())
        rig, _, _ = run_probe(tmp_path, PROBE_M3, clk, per, delay=2 * per + 1)
        assert len(rig.out[0]) == 6 and bytes(rig.out[0]) != RTL_MSG.data, (per, bytes(rig.out[0]).hex())
    rig, model, probe = run_probe(tmp_path, PROBE_BITBANG, clk)
    assert len(model.frames) == 1 and len(model.frames[0][3]) == 10, model.frames
    assert fw_mode(rig, probe), "bit-banged SCK passed the mode check"


@pj.need_sigrok()
def test_spiflash_m3_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, model, probe, msgs = run_fw(pj.CLOCKS[0], path=str(null), n_msgs=1)
    events, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert mismatch(events, msgs) is not None
    assert model.errors or fw_timing(rig, MODEL_SCK_HZ), "a halting firmware passed the reset rule"


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py at the board's 50 MHz): one message, Keyer
    with the judge's chip, SCK_HZ = 250 kHz at every clock (the AD3 records
    at 1 MS/s; it also keeps the RTL run short of fast edges)."""
    msg = RTL_MSG
    model = FlashModel((RTL_BUSY_US,))

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            events, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        bad = mismatch(events, [msg])
        assert bad is None, bad

    return dict(fw=FW, clk_hz=clk_hz, symbols={"SCK_HZ": SLOW_SCK_HZ}, inbox=msg.inbox(), models=[model],
                cycles=clk_hz // 1_000_000 * RTL_RUN_US, pins=dict(PINS), check=check, max_words=MAX_WORDS)


@pj.need_sigrok()
def test_spiflash_m3_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0, max_words=case["max_words"])
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
