"""Judge of catalogue protocol T2-41, `mcp230xx` (Microchip MCP23017 I2C
I/O expander), tier 2: sigrok's `mcp230xx` decoder stacked on `i2c`.

Keyer is the I2C controller (master). It takes register writes and reads
from the host (thread 0's inbox) and performs them on a Standard-mode bus
(SCL uio4, SDA uio5, open drain with the pull-ups). The judge models the
other side on the pins: MCP23017 expanders at addresses 0x20 and 0x25
(BANK = 0, sequential mode) and no device at 0x27. The recording is decoded
with ["i2c:scl=scl:sda=sda", "mcp230xx:type=MCP23017"]; the decoder's
"Write <reg>: <vv>" and "Read <reg>: <vv>" annotations must equal what was
asked for and what the expanders answered, the outbox must hold the bytes
read, and the expander model's log must show the transfers byte for byte.
Facts: facts.md (KT41.n) beside this file; the writer's sheet is TASK.md.
"""

import collections
import functools
import os
import re
import subprocess
import sys
import random

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "mcp230xx.s"
SCL = 4                        # uio4 (pin 4), bench set F-007
SDA = 5                        # uio5 (pin 5)
PINS = {"scl": SCL, "sda": SDA}
STACK = ["i2c:scl=scl:sda=sda", "mcp230xx:type=MCP23017"]

DEVICES = {0: (0x5A, 0xC3), 5: (0x3C, 0x96)}   # A2..A0 -> input levels of ports A and B
ABSENT = 7                                      # 0x27: no device answers
CONTROL = 0x20                                  # 0100 A2 A1 A0 (KT41.6)

# Standard-mode limits (KT41.10 to KT41.17), in ns
T_LOW, T_HIGH, T_PERIOD = 4700, 4000, 10000
T_HD_STA, T_SU_STA, T_SU_STO, T_BUF = 4000, 4700, 4000, 4700
T_SU_DAT, T_VD_DAT = 250, 3450
T_AA = 3450                    # MCP23017 output valid from clock, max (KT41.18)

# run length (TASK.md "Runs"): 100 us, plus 50 us per message, plus 12.5 us
# per SCL pulse the message needs on the wire (9 per byte)
RUN_START_NS, RUN_MSG_NS, RUN_PULSE_NS = 100_000, 50_000, 12_500

# MCP23017 register names, IOCON.BANK = 0 (KT41.7): the datasheet's table,
# written here, not read from the decoder
_PAIRS = ["IODIR", "IPOL", "GPINTEN", "DEFVAL", "INTCON", "IOCON", "GPPU", "INTF", "INTCAP", "GPIO", "OLAT"]
REG_NAMES = [p if p == "IOCON" else p + "AB"[i % 2] for p in _PAIRS for i in range(2)]
NREGS = 22

Msg = collections.namedtuple("Msg", "kind a reg data")   # kind 'w' or 'r'; data bytes (w) or count (r)


# ---------------------------------------------------------------- the expander

class Expander:
    """MCP23017 registers, BANK = 0, SEQOP = 0 (KT41.7 to KT41.9). Port pins
    configured as inputs read `pins`; INTF and INTCAP stay 0 (no interrupt)."""

    def __init__(self, pins):
        self.r = [0] * NREGS
        self.r[0] = self.r[1] = 0xFF                 # IODIR resets to inputs
        self.pins = list(pins)

    def read(self, a):
        if a in (0x0A, 0x0B):
            return self.r[0x0A]
        if a in (0x12, 0x13):
            p = a - 0x12
            iodir, ipol, olat = self.r[p], self.r[2 + p], self.r[0x14 + p]
            return (((self.pins[p] ^ ipol) & iodir) | (olat & ~iodir)) & 0xFF
        return self.r[a]

    def write(self, a, v):
        if a in (0x0A, 0x0B):
            self.r[0x0A] = v & 0xFE                  # bit 0 reads 0
        elif 0x0E <= a <= 0x11:
            pass                                     # INTF, INTCAP: read-only
        elif a in (0x12, 0x13):
            self.r[a + 2] = v                        # GPIO write goes to OLAT
        else:
            self.r[a] = v


def devices():
    return {a: Expander(p) for a, p in DEVICES.items()}


# ---------------------------------------------------------------- messages

def inbox_bytes(msgs):
    out = []
    for m in msgs:
        if m.kind == "w":
            out += [m.a, m.reg, len(m.data)] + list(m.data)
        else:
            out += [0x80 | m.a, m.reg, m.data]
    return out


def wire_bytes(m):
    if m.a not in DEVICES:
        return 1
    return 2 + len(m.data) if m.kind == "w" else 3 + m.data


def run_ns(msgs):
    return RUN_START_NS + sum(RUN_MSG_NS + RUN_PULSE_NS * 9 * wire_bytes(m) for m in msgs)


def messages(seed=41, count=10):
    """Random register writes and reads to the two expanders, with one write
    and one read to the absent address, and a read of the ports after their
    direction and polarity were written. Within registers 0x00 to 0x15; an
    IOCON byte keeps BANK and SEQOP 0."""
    rng = random.Random(seed)
    out = []
    for i in range(count):
        a = ABSENT if i in (3, 6) else rng.choice(sorted(DEVICES))
        kind = "w" if i in (0, 3) else "r" if i in (1, 6) else rng.choice("wwr")
        reg = rng.randrange(NREGS) if i > 1 else 0x00
        n = rng.randrange(1, min(8, NREGS - reg) + 1) if i > 1 else 4
        if i == 8:
            kind, a, reg, n = "r", 5, 0x12, 4               # GPIOA, GPIOB, OLATA, OLATB
        if kind == "w":
            data = bytes((rng.randrange(256) & (0x5E if reg + j in (0x0A, 0x0B) else 0xFF))
                         for j in range(n))
            out.append(Msg("w", a, reg, data))
        else:
            out.append(Msg("r", a, reg, n))
    return out


def expect(msgs):
    """(annotation texts, outbox bytes, expander log) the messages must give."""
    devs = devices()
    anns, outbox, log = [], [], []
    for m in msgs:
        addr = CONTROL | m.a
        if m.a not in devs:
            outbox.append(0x01)
            log.append(dict(a=addr, rw=0, acked=False, bytes=[], acks=[]))
            continue
        d = devs[m.a]
        outbox.append(0x00)
        if m.kind == "w":
            for j, v in enumerate(m.data):
                anns.append("Write %s: %02X" % (REG_NAMES[m.reg + j], v))
                d.write(m.reg + j, v)
            log.append(dict(a=addr, rw=0, acked=True, bytes=[m.reg] + list(m.data), acks=[]))
        else:
            vals = [d.read(m.reg + j) for j in range(m.data)]
            anns += ["Read %s: %02X" % (REG_NAMES[m.reg + j], v) for j, v in enumerate(vals)]
            outbox += vals
            log.append(dict(a=addr, rw=0, acked=True, bytes=[m.reg], acks=[]))
            log.append(dict(a=addr, rw=1, acked=True, bytes=vals, acks=[0] * (m.data - 1) + [1]))
    return anns, outbox, log


# ---------------------------------------------------------------- line model

class ExpanderBus:
    """The expanders on the pins, a line model model(rig) run before every
    cycle. It uses rig.cycle, rig.level and rig.set_ext only.
    It never holds SCL low. It drives SDA (ACK and read data) T_AA after the
    SCL fall, less two cycles, and releases it the same way. `log` holds
    every address byte seen after a START and what followed; `errors` the
    controller's faults the model sees (SDA driven high while the expander
    pulls it low; SCL rising before the expander's output was valid)."""

    def __init__(self, clk_hz, devs=None):
        self.devs = devs if devs is not None else devices()
        self.delay = int(T_AA * clk_hz // 1_000_000_000) - 2
        self.prev = None
        self.mode = "idle"           # idle addr wr rd ignore
        self.k = 0                   # clock pulse in the byte frame (0..8)
        self.rose = False
        self.shift = 0
        self.drive = 1               # what the model puts on SDA (1 = released)
        self.sched = None            # (cycle, level)
        self.log, self.errors = [], []
        self.cur = self.dev = None
        self.ptr = 0
        self.first = False
        self.out = 0
        self.after_addr = None
        self.mack = 1

    def _later(self, rig, level):
        self.sched = (rig.cycle + self.delay - 1, level)

    def _err(self, rig, text):
        if len(self.errors) < 20:
            self.errors.append("cycle %d: %s" % (rig.cycle, text))

    def __call__(self, rig):
        scl, sda = rig.level(SCL), rig.level(SDA)
        if self.prev is None:
            self.prev = (scl, sda)
            return
        pscl, psda = self.prev
        if self.drive == 0 and sda == 1:
            self._err(rig, "SDA is high while the expander pulls it low (the controller drives it)")
        if scl and pscl and psda and not sda:                   # START or repeated START
            self.mode, self.k, self.rose, self.shift = "addr", 0, False, 0
            self.sched = None
        elif scl and pscl and not psda and sda:                 # STOP
            self.mode, self.sched = "idle", None
            self.drive = 1
            rig.set_ext(SDA, 1)
        elif scl and not pscl:                                  # SCL rises: a bit is sampled
            if self.sched is not None:
                self._err(rig, "SCL rose before the expander's SDA output was valid")
            self.rose = True
            if self.k < 8 and self.mode in ("addr", "wr"):
                self.shift = (self.shift << 1) | sda
            elif self.k == 8 and self.mode == "rd":
                self.cur["acks"].append(sda)
                self.mack = sda
        elif pscl and not scl and self.rose and self.mode != "idle":   # SCL falls after a bit
            self.rose = False
            self.k += 1
            self._fall(rig)
        if self.sched is not None and rig.cycle >= self.sched[0]:
            self.drive = self.sched[1]
            rig.set_ext(SDA, self.drive)
            self.sched = None
        self.prev = (scl, rig.level(SDA))

    def _fall(self, rig):
        if self.k == 8:
            byte, self.shift = self.shift & 0xFF, 0
            if self.mode == "addr":
                a7, rw = byte >> 1, byte & 1
                ok = (a7 & 0x78) == CONTROL and (a7 & 7) in self.devs
                self.cur = dict(a=a7, rw=rw, acked=ok, bytes=[], acks=[])
                self.log.append(self.cur)
                if ok:
                    self.dev = self.devs[a7 & 7]
                    self.after_addr = "rd" if rw else "wr"
                    self.first = not rw
                    self._later(rig, 0)
                else:
                    self.mode = "ignore"
            elif self.mode == "wr":
                if self.first:
                    self.ptr, self.first = byte, False
                else:
                    if self.ptr < NREGS:
                        self.dev.write(self.ptr, byte)
                    self.ptr = (self.ptr + 1) % NREGS
                self.cur["bytes"].append(byte)
                self._later(rig, 0)
            elif self.mode == "rd":
                self._later(rig, 1)                             # release for the controller's ACK
        elif self.k == 9:
            self.k = 0
            if self.mode == "addr":
                self.mode = self.after_addr
                if self.mode == "rd":
                    self._load()
                    self._later(rig, (self.out >> 7) & 1)
                else:
                    self._later(rig, 1)
            elif self.mode == "wr":
                self._later(rig, 1)
            elif self.mode == "rd":
                if self.mack == 0:
                    self.ptr = (self.ptr + 1) % NREGS
                    self._load()
                    self._later(rig, (self.out >> 7) & 1)
                else:
                    self.mode = "ignore"
        elif self.mode == "rd":
            self._later(rig, (self.out >> (7 - self.k)) & 1)

    def _load(self):
        self.out = self.dev.read(self.ptr) if self.ptr < NREGS else 0xFF
        self.cur["bytes"].append(self.out)


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(register annotations, problems): the mcp230xx decoder's "Read/Write"
    texts in order, and every warning or error annotation of either layer."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text]
    regs = [a.text for a in anns if a.pd.startswith("mcp230xx") and a.text.startswith(("Read ", "Write "))]
    return regs, problems


def timing_problems(scl, sda, clk_hz):
    """Standard-mode timing on the recorded edges ([(cycle, level)] of SCL
    and SDA, the first entry being the level from cycle 0): the limits of
    TASK.md "Timing" that the decoder does not check."""
    ns = lambda c: c * 1e9 / clk_hz  # noqa: E731
    eps = 1e-6
    out = []

    def bad(c, text):
        if len(out) < 20:
            out.append("cycle %d (%.3f us): %s" % (c, ns(c) / 1000, text))

    ev = sorted([(c, 0, v) for c, v in scl[1:]] + [(c, 1, v) for c, v in sda[1:]])
    if scl[0][1] != 1 or sda[0][1] != 1:
        bad(0, "the bus is not idle (both lines high) at the start")
    scl_c = set(c for c, p, _ in ev if p == 0)
    sda_c = set(c for c, p, _ in ev if p == 1)
    lv_scl = scl[0][1]
    busy = False
    last_rise = last_fall = None
    last_stop = None
    start_at = None                 # a START waiting for its SCL fall (tHD;STA)
    data_edges = []                 # SDA edges in this SCL low phase
    for c, pin, v in ev:
        if pin == 0:
            if c in sda_c:
                bad(c, "SDA and SCL change in the same cycle")
            if v == 0:
                if not busy:
                    bad(c, "SCL falls outside a transfer (no START before it)")
                if last_rise is not None and ns(c - last_rise) < T_HIGH - eps:
                    bad(c, "SCL high for %.3f us, under tHIGH 4.0 us" % (ns(c - last_rise) / 1000))
                if start_at is not None:
                    if ns(c - start_at) < T_HD_STA - eps:
                        bad(c, "SCL falls %.3f us after START, under tHD;STA 4.0 us" % (ns(c - start_at) / 1000))
                    start_at = None
                last_fall, data_edges = c, []
            else:
                if not busy:
                    bad(c, "SCL rises outside a transfer")
                if last_fall is not None and ns(c - last_fall) < T_LOW - eps:
                    bad(c, "SCL low for %.3f us, under tLOW 4.7 us" % (ns(c - last_fall) / 1000))
                if last_rise is not None and ns(c - last_rise) < T_PERIOD - eps:
                    bad(c, "SCL period %.3f us, under 10 us (fSCL above 100 kHz)" % (ns(c - last_rise) / 1000))
                for e in data_edges:
                    if ns(c - e) < T_SU_DAT - eps:
                        bad(c, "SDA changed %.0f ns before SCL rose, under tSU;DAT 250 ns" % ns(c - e))
                last_rise = c
            lv_scl = v
        else:
            if c in scl_c:
                continue            # reported above
            if lv_scl == 0:
                if not busy:
                    bad(c, "SDA changes while SCL is low outside a transfer")
                elif last_fall is not None and ns(c - last_fall) > T_VD_DAT + eps:
                    bad(c, "SDA changed %.3f us after SCL fell, over tVD;DAT 3.45 us" % (ns(c - last_fall) / 1000))
                data_edges.append(c)
            elif v == 0:            # START (or repeated START)
                if busy and last_rise is not None and ns(c - last_rise) < T_SU_STA - eps:
                    bad(c, "repeated START %.3f us after SCL rose, under tSU;STA 4.7 us" % (ns(c - last_rise) / 1000))
                if not busy and last_stop is not None and ns(c - last_stop) < T_BUF - eps:
                    bad(c, "START %.3f us after STOP, under tBUF 4.7 us" % (ns(c - last_stop) / 1000))
                busy, start_at = True, c
            else:                   # STOP
                if not busy:
                    bad(c, "STOP outside a transfer")
                if last_rise is not None and ns(c - last_rise) < T_SU_STO - eps:
                    bad(c, "STOP %.3f us after SCL rose, under tSU;STO 4.0 us" % (ns(c - last_rise) / 1000))
                busy, last_stop = False, c
    if busy:
        bad(ev[-1][0] if ev else 0, "the recording ends inside a transfer (no STOP)")
    return out


# ---------------------------------------------------------------- firmware runs

def fw_file():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s not found: the firmware has not been written yet (KEYER_FW_DIR=%s)"
                    % (path, os.environ.get("KEYER_FW_DIR")))
    return path


@functools.lru_cache(maxsize=None)
def _run(path, clk_hz):
    msgs = messages()
    rig = pj.Rig(path, clk_hz)
    bus = rig.add(ExpanderBus(clk_hz))
    rig.send(inbox_bytes(msgs))
    rig.run(cycles=rig.cycles(run_ns(msgs)))
    return rig, bus


def run_fw(clk_hz, path=None):
    return _run(path or fw_file(), clk_hz)


def assert_run(rig, bus, regs, problems):
    anns, outbox, log = expect(messages())
    assert not problems, "decoder warnings/errors: %s" % (problems[:5],)
    assert not bus.errors, "the expander model saw: %s" % bus.errors[:5]
    assert regs == anns, "sigrok read\n  %s\nexpected\n  %s" % (regs, anns)
    assert bus.log == log, "the expanders saw\n  %s\nexpected\n  %s" % (bus.log, log)
    assert rig.out[0] == outbox, "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(outbox).hex())


TIMING_FAULT = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


def _check_timing_plain(path):
    cmd = [sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"), path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mcp230xx_fits(clk_hz):
    path = fw_file()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not TIMING_FAULT.search(report), report
    ok, report = _check_timing_plain(path)
    assert ok, report
    assert not TIMING_FAULT.search(report), report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mcp230xx_decodes(clk_hz, tmp_path):
    rig, bus = run_fw(clk_hz)
    regs, problems = decoded(rig.vcd(tmp_path / "fw.vcd", PINS))
    assert_run(rig, bus, regs, problems)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mcp230xx_timing(clk_hz):
    rig, bus = run_fw(clk_hz)
    probs = timing_problems(rig.edges(SCL), rig.edges(SDA), clk_hz)
    assert not probs, "\n".join(probs)
    assert not bus.errors, bus.errors[:5]


def _broken(scl, sda):
    """SDA inverted over bit 5 of the second byte of the first transfer (the
    register address): from two cycles after the SCL fall before that bit's
    clock pulse to two cycles after the fall that ends it."""
    falls = [c for c, v in scl[1:] if v == 0]
    c0, c1 = falls[9 + 2] + 2, falls[9 + 3] + 2      # falls[0] ends the START
    return pj.invert(sda, c0, c1)


@pj.need_sigrok()
def test_mcp230xx_broken(tmp_path):
    rig, _ = run_fw(pj.CLOCKS[0])
    broken = _broken(rig.edges(SCL), rig.edges(SDA))
    regs, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}))
    assert regs != expect(messages())[0]


# ---------------------------------------------------------------- self-checks

class ModelRig:
    """The judge's own controller on the two lines, no firmware: open drain
    with pull-ups, by default 100 kHz (5 us low, 5 us high), SDA changed one
    cycle after the SCL fall, 5 us for every START/STOP time. `t` overrides
    any of low, high, dat (SCL fall to SDA change), hd_sta, su_sta, su_sto,
    buf, in ns. Offers the Rig interface the line model and the checks use."""

    NOMINAL = dict(low=5000, high=5000, dat=None, hd_sta=5000, su_sta=5000, su_sto=5000, buf=5000,
                   push_pull=False, ack_last=False)

    def __init__(self, clk_hz, t=None):
        self.t = dict(self.NOMINAL, **(t or {}))
        self.push_pull = self.t.pop("push_pull")      # a faulty controller: SDA driven high
        self.ack_last = self.t.pop("ack_last")        # a faulty controller: ACKs the last byte read
        self.clk_hz = clk_hz
        self.cycle = 0
        self.drv = {SCL: 1, SDA: 1}
        self.ext = {SCL: 1, SDA: 1}
        self.trace = [(0, (1, 1))]
        self.out = {0: []}

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def level(self, pin):
        if pin == SDA and self.push_pull:
            return self.drv[pin]
        return self.drv[pin] & self.ext[pin]

    def set_ext(self, pin, v):
        self.ext[pin] = 1 if v else 0

    def edges(self, pin):
        i = (SCL, SDA).index(pin)
        out = []
        for c, p in self.trace:
            if not out or out[-1][1] != p[i]:
                out.append((c, p[i]))
        return out

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)

    def _controller(self, msgs):
        t = {k: (self.cycles(v) if v is not None else 1) for k, v in self.t.items()}
        lo, hi, d = t["low"], t["high"], t["dat"]

        def put(pin, v):
            self.drv[pin] = v

        def bit_out(v):                 # SCL has just fallen
            yield d
            put(SDA, v)
            yield lo - d
            put(SCL, 1)
            yield hi
            put(SCL, 0)

        def bit_in():
            yield 1
            put(SDA, 1)
            yield lo - 1
            put(SCL, 1)
            yield hi // 2
            b = self.level(SDA)
            yield hi - hi // 2
            put(SCL, 0)
            return b

        def byte_out(v):
            for i in range(7, -1, -1):
                yield from bit_out((v >> i) & 1)
            return (yield from bit_in())

        def byte_in(ack):
            v = 0
            for _ in range(8):
                v = (v << 1) | (yield from bit_in())
            yield from bit_out(ack)
            return v

        def start():
            put(SDA, 0)
            yield t["hd_sta"]
            put(SCL, 0)

        def restart():
            yield d
            put(SDA, 1)
            yield lo - d
            put(SCL, 1)
            yield t["su_sta"]
            put(SDA, 0)
            yield t["hd_sta"]
            put(SCL, 0)

        def stop():
            yield d
            put(SDA, 0)
            yield lo - d
            put(SCL, 1)
            yield t["su_sto"]
            put(SDA, 1)
            yield t["buf"]

        yield t["buf"]
        for m in msgs:
            addr = (CONTROL | m.a) << 1
            yield from start()
            if (yield from byte_out(addr)):
                yield from stop()
                self.out[0].append(1)
                continue
            yield from byte_out(m.reg)
            if m.kind == "w":
                for v in m.data:
                    yield from byte_out(v)
                yield from stop()
                self.out[0].append(0)
            else:
                yield from restart()
                yield from byte_out(addr | 1)
                vals = []
                for j in range(m.data):
                    last = j == m.data - 1 and not self.ack_last
                    vals.append((yield from byte_in(1 if last else 0)))
                yield from stop()
                self.out[0] += [0] + vals

    def run(self, msgs, models):
        gen = self._controller(msgs)
        wait = 0
        while True:
            for f in models:
                f(self)
            if wait == 0:
                try:
                    wait = next(gen)
                except StopIteration:
                    break
            self.cycle += 1
            wait -= 1
            p = (self.level(SCL), self.level(SDA))
            if p != self.trace[-1][1]:
                self.trace.append((self.cycle, p))


def _model_run(clk_hz, msgs, t=None):
    rig = ModelRig(clk_hz, t)
    bus = ExpanderBus(clk_hz)
    rig.run(msgs, [bus])
    return rig, bus


@pj.need_sigrok()
def test_mcp230xx_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    rig, bus = _model_run(clk, msgs)
    assert rig.cycle <= rig.cycles(run_ns(msgs)), "the model needs longer than a run lasts"
    regs, problems = decoded(rig.vcd(tmp_path / "m.vcd", PINS))
    assert_run(rig, bus, regs, problems)
    probs = timing_problems(rig.edges(SCL), rig.edges(SDA), clk)
    assert not probs, probs
    broken = _broken(rig.edges(SCL), rig.edges(SDA))
    regs, _ = decoded(rig.vcd(tmp_path / "mb.vcd", PINS, edges={"sda": broken}))
    assert regs != expect(msgs)[0]


def test_mcp230xx_selfcheck_timing():
    """The timing check passes the model's waveform at both clocks and
    refuses copies that break one limit each."""
    msgs = messages()[:3]
    for clk in pj.CLOCKS:
        rig, bus = _model_run(clk, msgs)
        scl, sda = rig.edges(SCL), rig.edges(SDA)
        assert not timing_problems(scl, sda, clk)
        assert not bus.errors
        falls = [i for i, (c, v) in enumerate(scl) if v == 0]
        i = falls[5]
        short = scl[:i + 1] + [(scl[i + 1][0] - rig.cycles(1000), 1)] + scl[i + 2:]
        assert any("tLOW" in p for p in timing_problems(short, sda, clk))
        k = next(c for c, v in sda[1:] if (c - 1, 0) in scl)      # an SDA change one cycle after a fall
        same = [(c - 1 if c == k else c, v) for c, v in sda]
        assert any("same cycle" in p for p in timing_problems(scl, same, clk))
    for t, word in ((dict(dat=3600), "tVD;DAT"), (dict(high=3900, low=6100), "tHIGH"),
                    (dict(low=4700, high=4700), "10 us"), (dict(hd_sta=3900), "tHD;STA"),
                    (dict(su_sta=4600), "tSU;STA"), (dict(su_sto=3900), "tSU;STO"),
                    (dict(buf=4600), "tBUF")):
        rig, _ = _model_run(pj.CLOCKS[0], msgs, t)
        probs = timing_problems(rig.edges(SCL), rig.edges(SDA), pj.CLOCKS[0])
        assert any(word in p for p in probs), (t, probs[:3])


def test_mcp230xx_selfcheck_faults():
    """The expander model reports a controller that drives SDA high against
    it, and its log differs when the controller ACKs the last byte read."""
    msgs = messages()[:2]
    _, bus = _model_run(pj.CLOCKS[0], msgs, dict(push_pull=True))
    assert any("pulls it low" in e for e in bus.errors), bus.errors
    _, bus = _model_run(pj.CLOCKS[0], msgs, dict(ack_last=True))
    assert bus.log != expect(msgs)[2]


# The model controller at the limits TASK.md gives (Timing): the decoder
# reads it and the timing check passes it, at both clocks.
LIMITS = (
    dict(low=4700, high=5300, dat=T_VD_DAT, hd_sta=T_HD_STA, su_sta=T_SU_STA, su_sto=T_SU_STO, buf=T_BUF),
    dict(low=6000, high=4000, dat=None, hd_sta=T_HD_STA, su_sta=T_SU_STA, su_sto=T_SU_STO, buf=T_BUF),
)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("lim", range(len(LIMITS)))
def test_mcp230xx_selfcheck_limits(clk_hz, lim, tmp_path):
    msgs = messages()
    rig, bus = _model_run(clk_hz, msgs, LIMITS[lim])
    probs = timing_problems(rig.edges(SCL), rig.edges(SDA), clk_hz)
    assert not probs, probs
    regs, problems = decoded(rig.vcd(tmp_path / "l.vcd", PINS))
    assert_run(rig, bus, regs, problems)


@pj.need_sigrok()
def test_mcp230xx_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, bus = run_fw(pj.CLOCKS[0], str(null))
    regs, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert regs != expect(messages())[0]
    assert rig.out[0] != expect(messages())[1]


# ---------------------------------------------------------------- RTL and bench

RTL_MSGS = [Msg("w", 0, 0x00, bytes([0x0F, 0xF0])), Msg("r", 0, 0x12, 2)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): set IODIRA/IODIRB of
    the expander at 0x20, then read GPIOA/GPIOB. The expander is a line
    model, so the bench (which runs no models) refuses this case."""
    clk = clk_hz
    msgs = RTL_MSGS
    anns = expect(msgs)[0]
    bus = ExpanderBus(clk)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            regs, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert not bus.errors, bus.errors[:5]
        assert regs == anns, "sigrok read %s, expected %s" % (regs, anns)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox_bytes(msgs), models=[bus],
                cycles=int(round(run_ns(msgs) * clk / 1e9)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_mcp230xx_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
