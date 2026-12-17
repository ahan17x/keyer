"""Judge for catalogue tier 2 T13, `onewire_network`: Keyer as a 1-Wire bus
master (TASK.md). The judge plays the devices: a bus of 1-Wire slaves with
64-bit ROMs that answer the presence pulse, Read ROM, Match ROM, Search ROM,
Conditional (alarm) search, Skip ROM, Overdrive Skip ROM and Overdrive Match
ROM, then a transport layer that takes W written bytes and answers R read
bytes. The recording of the line (uio4) is decoded by sigrok's
`onewire_link` then `onewire_network` at the pinned commit.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: the network layer's annotations are exactly the transactions the
  host asked for (reset/presence, ROM command, ROM, data), no warning from
  `onewire_link` and no unrecognized command; the outbox carries the ROMs
  found and the bytes read;
- timing: the limits of TASK.md measured on Keyer's own lows (uio_oe) and
  the line, and nothing the device model could not read;
- broken: one inverted stretch of the recording does not decode the same;
- self-checks: the judge's own master (an AN126/AN187 master in Python on
  the same device model) passes at nominal and at limit timing, a broken
  copy fails, and a firmware that only halts fails.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "onewire_network.s"
PIN = 4                          # uio4, open drain, pull-up (bench set, F-007)
STACK = ["onewire_link:owr=owr", "onewire_network"]
RTL_CLK_HZ = 4_000_000           # the nightly RTL run: standard speed only

# Limits in microseconds (TASK.md "Timing"; KT13.x in facts.md).
STD, OD = False, True
RSTL = (485.0, 955.0)            # reset low
RSTH = 490.0                     # reset release to Keyer's next fall
LOW1 = {STD: (1.05, 14.0), OD: (1.05, 1.9)}     # write-1 and read-slot low
LOW0 = {STD: (60.0, 115.0), OD: (6.0, 15.0)}    # write-0 low
SLOT = {STD: 61.0, OD: 7.0}      # fall to next fall, by the earlier slot's speed
REC = 1.0                        # line high before each of Keyer's falls
HOLD0 = {STD: 16.0, OD: 3.0}     # a device sending 0 holds the line to fall + this
PDH, PDL = 30.0, 120.0           # presence: 30 us after the release, 120 us long
# how the devices read Keyer's low (AN937 sampling windows)
READ1 = {STD: 15.0, OD: 2.0}     # low < this: 1
READ0 = {STD: (60.0, 120.0), OD: (6.0, 16.0)}   # low in this: 0

# run length (TASK.md "Runs")
RUN_BASE_US, RUN_RESET_US, RUN_SLOT_US = 2000.0, 1600.0, {STD: 150.0, OD: 25.0}
TAIL_US = 2000.0                 # the judge keeps recording this long after the last slot

NAMES = {0x33: "Read ROM", 0x55: "Match ROM", 0xF0: "Search ROM", 0xEC: "Conditional search ROM",
         0xCC: "Skip ROM", 0x3C: "Overdrive skip ROM", 0x69: "Overdrive match ROM"}
SEARCH = (0xF0, 0xEC)
WITH_ROM = (0x55, 0x69)


# ---------------------------------------------------------------- content

def crc8(data):
    """Dallas/Maxim 1-Wire CRC-8: X^8 + X^5 + X^4 + 1, register 0, least
    significant bit first (AN937 appendix; 02 1C B8 01 00 00 00 -> A2)."""
    crc = 0
    for b in data:
        for _ in range(8):
            mix = (crc ^ b) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
            b >>= 1
    return crc


def rom_bytes(rom):
    return bytes((rom >> (8 * i)) & 0xFF for i in range(8))


def make_rom(rng):
    body = bytes([rng.randrange(1, 256)] + [rng.randrange(256) for _ in range(6)])
    return int.from_bytes(body + bytes([crc8(body)]), "little")


class Device:
    """One slave: its ROM, whether it is in alarm (answers Conditional
    search) and its network-layer state."""

    def __init__(self, rom, alarm):
        self.rom, self.alarm = rom, alarm
        self.bits = [(rom >> i) & 1 for i in range(64)]
        self.state = "off"
        self.n = 0

    def tx(self, cur):
        """The bit this device puts on the line in the next slot (1: none)."""
        s = self.state
        if s == "rom_tx":
            return self.bits[self.n]
        if s == "search":
            k, ph = divmod(self.n, 3)
            return self.bits[k] if ph == 0 else (1 - self.bits[k] if ph == 1 else 1)
        if s == "xport" and cur is not None:
            w, reply = cur
            i = self.n - 8 * w
            if 0 <= i < 8 * len(reply):
                return (reply[i // 8] >> (i % 8)) & 1
        return 1


def network():
    """Three devices, two in alarm, ROMs from a fixed seed."""
    rng = random.Random(13)
    roms = set()
    while len(roms) < 3:
        roms.add(make_rom(rng))
    roms = sorted(roms, key=lambda r: rng.random())
    return [(roms[0], True), (roms[1], False), (roms[2], True)]


def single():
    rng = random.Random(1300)
    return [(make_rom(rng), False)]


def _data(rng, lo, hi):
    return bytes(rng.randrange(256) for _ in range(rng.randrange(lo, hi + 1)))


def scenario(kind):
    """(devices, messages, replies): the host messages of one run and, for
    each message that reaches the transport layer, the bytes the devices
    answer to its R read slots."""
    if kind == "net":
        devs = network()
        rng = random.Random(1301)
        m55, m69 = devs[1][0], devs[2][0]
        plan = [(0xF0, None, 0, 0), (0xEC, None, 0, 0),
                (0x55, m55, rng.randrange(1, 9), rng.randrange(1, 9)),
                (0xCC, None, rng.randrange(1, 9), 0),
                (0x3C, None, rng.randrange(1, 9), 0),
                (0x69, m69, rng.randrange(1, 9), rng.randrange(1, 9))]
    else:
        devs = single()
        rng = random.Random(1302)
        plan = [(0x33, None, rng.randrange(1, 9), rng.randrange(1, 9)),
                (0xCC, None, rng.randrange(1, 9), rng.randrange(1, 9))]
    msgs, replies = [], []
    for cmd, rom, w, r in plan:
        if cmd in SEARCH:
            msgs.append(bytes([cmd]))
            continue
        data = bytes(rng.randrange(256) for _ in range(w))
        head = bytes([cmd]) + (rom_bytes(rom)[:7] if cmd in WITH_ROM else b"")
        msgs.append(head + bytes([w, r]) + data)
        replies.append(bytes(rng.randrange(256) for _ in range(r)))
    return devs, msgs, replies


def an187(roms):
    """The ROMs in the order AN187's search finds them (0 path first at a
    discrepancy, LastDiscrepancy for the next pass)."""
    roms = list(roms)
    found, last = [], 0
    while True:
        alive = list(roms)
        rom, last_zero = 0, 0
        for i in range(1, 65):
            bits = {(r >> (i - 1)) & 1 for r in alive}
            if len(bits) == 1:
                d = bits.pop()
            else:
                if i < last:
                    d = (found[-1] >> (i - 1)) & 1
                else:
                    d = 1 if i == last else 0
                if d == 0:
                    last_zero = i
            rom |= d << (i - 1)
            alive = [r for r in alive if ((r >> (i - 1)) & 1) == d]
        found.append(rom)
        last = last_zero
        if last == 0:
            return found


def expected(devs, msgs, replies):
    """(annotation texts of onewire_network, outbox bytes, number of resets,
    standard-speed slots, overdrive slots)."""
    texts, out = [], bytearray()
    resets = std = od = 0
    rep = iter(replies)
    for msg in msgs:
        cmd = msg[0]
        head = ["Reset/presence: true", "ROM command: 0x%02x '%s'" % (cmd, NAMES[cmd])]
        if cmd in SEARCH:
            pool = [r for r, alarm in devs if alarm or cmd == 0xF0]
            for rom in an187(pool):
                texts += head + ["ROM: 0x%016x" % rom]
                out += rom_bytes(rom)
                resets += 1
                std += 8 + 192
            continue
        resets += 1
        std += 8
        fast = cmd in (0x3C, 0x69)
        k = 1
        if cmd == 0x33:
            rom = devs[0][0]
            texts += head + ["ROM: 0x%016x" % rom]
            out += rom_bytes(rom)
        elif cmd in WITH_ROM:
            body = msg[1:8]
            rom = int.from_bytes(body + bytes([crc8(body)]), "little")
            texts += head + ["ROM: 0x%016x" % rom]
            k = 8
        else:
            texts += head
        w, r = msg[k], msg[k + 1]
        data = msg[k + 2:k + 2 + w]
        reply = next(rep)
        texts += ["Data: 0x%02x" % b for b in data + reply]
        out += reply
        nslots = 8 * (w + r) + (64 if cmd in (0x33, 0x55, 0x69) else 0)
        if fast:
            od += nslots
        else:
            std += nslots
    return texts, bytes(out), resets, std, od


def run_cycles(clk_hz, resets, std, od):
    us = RUN_BASE_US + RUN_RESET_US * resets + RUN_SLOT_US[STD] * std + RUN_SLOT_US[OD] * od
    return int(us * clk_hz / 1e6)


# ---------------------------------------------------------------- the devices on the wire

class Bus:
    """The devices and the pull-up, as a line model. Called before each
    cycle (or at least at every cycle where something changes); watches
    Keyer's own drive of uio4 (uio_oe) and pulls the line low through
    set_ext for presence pulses and for 0 bits the devices send. Records
    every low Keyer makes and everything the devices could not read."""

    def __init__(self, devs, msgs, replies, clk_hz):
        self.devs = [Device(r, a) for r, a in devs]
        # the devices' function protocol (TASK.md): after the ROM command
        # (and ROM), W bytes are written, then the devices answer R bytes
        self.script = []
        rep = iter(replies)
        for msg in msgs:
            if msg[0] not in SEARCH:
                self.script.append((msg[8 if msg[0] in WITH_ROM else 1], next(rep)))
        self.clk = clk_hz
        self.cpu = clk_hz / 1e6
        self.oe = 0
        self.ext = 1
        self.fall = None
        self.od = False
        self.pull = (0, 0)
        self.last_rise = 0
        self.line_low = False
        self.records = []        # (kind, fall, release, od, bit, recovery_us)
        self.errors = []
        self.cmd = None          # the ROM command of the current transaction
        self.nbits = 0           # slots since the reset
        self.cur = None          # (W, reply) of the current transport layer
        self.limit = None        # slots this transaction may have
        self.last_slot = None    # release cycle of the latest slot
        self.nslots = 0          # slots in the whole run
        self.drove_high = False

    def us(self, cycles):
        return cycles / self.cpu

    def c(self, us):
        return int(round(us * self.cpu))

    def next_event(self, cyc):
        ev = [t for t in self.pull if t > cyc]
        return min(ev) if ev else None

    def __call__(self, rig):
        m = rig.m
        cyc = rig.cycle
        oe = (m.uio_oe >> PIN) & 1
        if oe and (m.uio_out >> PIN) & 1 and not self.drove_high:
            self.drove_high = True
            self.errors.append("cycle %d: Keyer drives the line high (use open drain)" % cyc)
        if oe != self.oe:
            self.oe = oe
            if oe:
                self._fall(cyc)
            else:
                self._release(cyc)
        want = 0 if self.pull[0] <= cyc < self.pull[1] else 1
        if want != self.ext:
            self.ext = want
            rig.set_ext(PIN, want)
        low = bool(oe) or want == 0
        if self.line_low and not low:
            self.last_rise = cyc
        self.line_low = low

    # Keyer pulls the line low
    def _fall(self, cyc):
        self.fall = cyc
        self.rec = self.us(cyc - self.last_rise) if not self.line_low else 0.0
        if cyc < self.pull[1]:
            what = "a presence pulse" if self.nbits == 0 and self.cmd is None else "a device's 0"
            self.errors.append("cycle %d: Keyer pulls low while the devices still hold %s" % (cyc, what))
        bit = 1
        for d in self.devs:
            bit &= d.tx(self.cur)
        self.tx = bit
        if bit == 0:
            self.pull = (cyc, cyc + self.c(HOLD0[self.od]))

    # Keyer releases the line
    def _release(self, cyc):
        low = self.us(cyc - self.fall)
        if low >= 480.0:
            self.records.append(("reset", self.fall, cyc, False, None, self.rec))
            self.od = False
            self.cmd, self.nbits, self.cur, self.limit = None, 0, None, None
            self.pull = (cyc + self.c(PDH), cyc + self.c(PDH + PDL))
            for d in self.devs:
                d.state, d.n = "cmd", 0
                d.acc = 0
            return
        od = self.od
        if low < READ1[od]:
            v = 1
        elif READ0[od][0] <= low < READ0[od][1]:
            v = 0
        else:
            v = 0
            self.errors.append("cycle %d: a low of %.2f us at %s speed is neither a 1 nor a 0 "
                               "for the devices" % (self.fall, low, "overdrive" if od else "standard"))
        self.records.append(("slot", self.fall, cyc, od, v, self.rec))
        self.last_slot = cyc
        self.nslots += 1
        if self.limit is not None and self.nbits >= self.limit:
            self.errors.append("cycle %d: a slot after the end of the transaction" % self.fall)
        if not any(r[0] == "reset" for r in self.records):
            self.errors.append("cycle %d: a slot before the first reset" % self.fall)
        self.nbits += 1
        if self.nbits <= 8:
            self.cmd = (self.cmd or 0) | (v << (self.nbits - 1))
        if self.nbits == 8:
            c = self.cmd
            if c in (0x3C, 0x69):
                self.od = True
            self.limit = 8 + (192 if c in SEARCH else 64 if c in (0x33, 0x55, 0x69) else 0)
            if c in (0xCC, 0x3C):
                self._enter_xport()
        elif self.nbits == 72 and self.cmd in (0x33, 0x55, 0x69):
            self._enter_xport()
        for d in self.devs:
            self._dev_slot(d, v)

    def _enter_xport(self):
        self.cur = self.script.pop(0) if self.script else (0, b"")
        self.limit += 8 * (self.cur[0] + len(self.cur[1]))

    def _dev_slot(self, d, v):
        s = d.state
        if s == "cmd":
            d.acc |= v << d.n
            d.n += 1
            if d.n == 8:
                c, d.n = d.acc, 0
                if c == 0x33:
                    d.state = "rom_tx"
                elif c in WITH_ROM:
                    d.state = "match"
                elif c == 0xF0 or (c == 0xEC and d.alarm):
                    d.state = "search"
                elif c in (0xCC, 0x3C):
                    d.state = "xport"
                else:
                    d.state = "off"
        elif s == "rom_tx":
            d.n += 1
            if d.n == 64:
                d.state, d.n = "xport", 0
        elif s == "match":
            if v != d.bits[d.n]:
                d.state = "off"
                return
            d.n += 1
            if d.n == 64:
                d.state, d.n = "xport", 0
        elif s == "search":
            k, ph = divmod(d.n, 3)
            if ph == 2 and v != d.bits[k]:
                d.state = "off"
                return
            d.n += 1
            if d.n == 192:
                d.state = "done"
        elif s == "xport":
            d.n += 1


# ---------------------------------------------------------------- timing

def timing_problems(bus, resets=None):
    """Every limit of TASK.md "Timing" on Keyer's lows and the line."""
    p = list(bus.errors)
    rec = bus.records
    us = bus.us
    if not rec:
        return p + ["no traffic on the line"]
    if rec[0][0] != "reset":
        p.append("the first low is not a reset")
    for i, (kind, f, r, od, v, recov) in enumerate(rec):
        low = us(r - f)
        if i and recov < REC:
            p.append("cycle %d: line high only %.2f us before Keyer's fall (at least %.1f)" % (f, recov, REC))
        if kind == "reset":
            if not RSTL[0] <= low <= RSTL[1]:
                p.append("cycle %d: reset low %.1f us (%.0f to %.0f)" % (f, low, RSTL[0], RSTL[1]))
            if i + 1 < len(rec) and us(rec[i + 1][1] - r) < RSTH:
                p.append("cycle %d: next fall %.1f us after the reset release (at least %.0f)"
                         % (rec[i + 1][1], us(rec[i + 1][1] - r), RSTH))
            continue
        lo, hi = (LOW1 if v else LOW0)[od]
        if not lo <= low <= hi:
            p.append("cycle %d: %s-speed %s low %.2f us (%.2f to %.2f)"
                     % (f, "overdrive" if od else "standard", "write-1/read" if v else "write-0", low, lo, hi))
        if i + 1 < len(rec):
            gap = us(rec[i + 1][1] - f)
            if gap < SLOT[od]:
                p.append("cycle %d: next slot %.2f us after this one's fall (at least %.1f)"
                         % (f, gap, SLOT[od]))
    if resets is not None:
        n = sum(1 for x in rec if x[0] == "reset")
        if n != resets:
            p.append("%d resets for %d expected" % (n, resets))
    return p


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(network texts, problems): what onewire_network shows, and every
    warning of onewire_link and every unrecognized command or absent
    presence onewire_network reports."""
    anns = pj.decode(vcd, STACK)
    net = [a for a in anns if a.pd.startswith("onewire_network")]
    link = [a for a in anns if a.pd.startswith("onewire_link")]
    problems = [a for a in link if "arning" in a.row]
    problems += [a for a in net if "unrecognized" in a.text or "error" in a.text or "false" in a.text]
    return [a.text for a in net], problems


VCD_RES_NS = 10


def line_vcd(rig, path, edges=None):
    """The line as a VCD at 10 ns (proto_judge picks 100 ns past 200 ms, and
    its writer orders two changes in one tick by level, which would drop a
    fall in the first tick). A first change inside the first tick moves to
    the end of it."""
    e = list(edges or rig.edges(PIN))
    tick = rig.clk_hz * VCD_RES_NS / 1e9
    if len(e) > 1 and e[1][0] < tick:
        e[1] = (int(tick) + 1, e[1][1])
    return rig.vcd(path, {"owr": PIN}, edges={"owr": e}, res_ns=VCD_RES_NS)


def compare(got, want):
    if got == want:
        return None
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            return "annotation %d: sigrok read %r, expected %r (%d read, %d expected)" % (
                i, g, w, len(got), len(want))
    return "sigrok read %d annotations, expected %d; first extra/missing: %r" % (
        len(got), len(want), (got[len(want):] or want[len(got):])[:3])


# ---------------------------------------------------------------- runs

_RUNS = {}


def run_fw(clk_hz, kind, path=None):
    """Run the firmware with all of a scenario's messages queued in the
    inbox; stop 2 ms after the last expected slot, when every thread has
    stopped, or at the run length of TASK.md."""
    key = (clk_hz, kind, path)
    if key in _RUNS:
        return _RUNS[key]
    devs, msgs, replies = scenario(kind)
    want = expected(devs, msgs, replies)
    texts, out, resets, std, od = want
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    bus = rig.add(Bus(devs, msgs, replies, clk_hz))
    rig.send(b"".join(msgs))
    total = std + od
    tail = rig.cycles(TAIL_US * 1000)

    def done(r):
        if not any(t.running for t in r.m.threads):
            return True
        return bus.nslots >= total and r.cycle >= bus.last_slot + tail
    rig.run(until=done, limit=run_cycles(clk_hz, resets, std, od))
    _RUNS[key] = (rig, bus, want)
    return _RUNS[key]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_onewire_network_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    bad = [l for l in report.splitlines() if any(k in l for k in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, "--check-timing at %d Hz reports %s" % (clk_hz, bad[:3])


def test_onewire_network_fits_default():
    """--check-timing with no -D (the .equ CLK_HZ, 60 MHz) as CI runs it."""
    import subprocess
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW),
                        "--check-timing"], capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    assert p.returncode == 0, out
    bad = [l for l in out.splitlines() if any(k in l for k in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, bad[:3]


@pj.need_sigrok()
@pytest.mark.parametrize("kind", ["net", "single"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_onewire_network_decodes(clk_hz, kind, tmp_path):
    rig, bus, (texts, out, _, _, _) = run_fw(clk_hz, kind)
    got, problems = decoded(line_vcd(rig, tmp_path / "ow.vcd"))
    assert not problems, [(round(a.start / 1000, 1), a.text) for a in problems[:5]]
    msg = compare(got, texts)
    assert msg is None, msg
    assert bytes(rig.out[0]) == out, "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), out.hex())


@pytest.mark.parametrize("kind", ["net", "single"])
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_onewire_network_timing(clk_hz, kind):
    rig, bus, (_, _, resets, _, _) = run_fw(clk_hz, kind)
    p = timing_problems(bus, resets)
    assert not p, p[:8]


def break_edges(edges, clk_hz):
    """Invert 30 us from the fall of the first 1 that Keyer writes after the
    first reset: that slot reads as a 0."""
    us = clk_hz / 1e6
    first_rst = None
    for (c0, v0), (c1, v1) in zip(edges, edges[1:]):
        if v0 == 0 and v1 == 1:
            low = (c1 - c0) / us
            if low >= 480 and first_rst is None:
                first_rst = c1
            elif first_rst is not None and c0 > first_rst + 480 * us and low < 15:
                return pj.invert(edges, c0, c0 + int(30 * us))
    raise AssertionError("no 1 slot found to break")


@pj.need_sigrok()
def test_onewire_network_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, bus, (texts, _, _, _, _) = run_fw(clk, "net")
    broken = break_edges(rig.edges(PIN), clk)
    got, _ = decoded(line_vcd(rig, tmp_path / "b.vcd", broken))
    assert got != texts


# ---------------------------------------------------------------- the judge's own master

class FakeMachine:
    def __init__(self):
        self.cycle = 0
        self.uio_oe = 0
        self.uio_out = 0
        self.ext_uio = 0xFF
        self.ext_ui = 0
        self.threads = []

    def pad(self):
        oe = self.uio_oe
        return ((self.uio_out & oe) | (self.ext_uio & ~oe)) & 0xFF


class FakeRig:
    """The part of pj.Rig a model and a check use, driven by a Python
    master instead of the core; it jumps from event to event."""
    edges = pj.Rig.edges
    vcd = pj.Rig.vcd
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles
    level = pj.Rig.level
    set_ext = pj.Rig.set_ext

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.m = FakeMachine()
        self.trace = [(0, self.m.pad())]
        self.models = []
        self.out = {0: [], 1: []}

    @property
    def cycle(self):
        return self.m.cycle

    def add(self, model):
        self.models.append(model)
        return model

    def run(self, master, tail_cycles):
        m = self.m
        gen = master(self)
        wake, end = 0, None
        c = 0
        while True:
            m.cycle = c
            for f in self.models:
                f(self)
            acted = False
            if end is None and c >= wake:
                acted = True
                try:
                    wake = c + max(1, next(gen))
                except StopIteration:
                    end = c + tail_cycles
            p = m.pad()
            if p != self.trace[-1][1]:
                self.trace.append((c + 1, p))
            nxt = [c + 1] if acted else []
            if end is None:
                nxt.append(wake)
            else:
                nxt.append(end)
            for f in self.models:
                e = getattr(f, "next_event", None)
                e = e(c) if e else None
                if e is not None:
                    nxt.append(e)
            nc = max(c + 1, min(nxt))
            if end is not None and nc >= end:
                m.cycle = end
                return
            c = nc


NOMINAL = dict(H=500, RH=500, I=70, A=6, C=62, SLOT=70, E=8,
               oA=1.5, oC=7.5, oSLOT=10, oE=0.5)
FAST = dict(H=486, RH=491, I=70, A=1.1, C=60.2, SLOT=61.3, E=13.4,
            oA=1.1, oC=6.1, oSLOT=7.15, oE=0.8)
SLOW = dict(H=950, RH=600, I=70, A=13.9, C=115, SLOT=140, E=0.9,
            oA=1.85, oC=14.9, oSLOT=24, oE=0.1)


def py_master(msgs, T):
    """An AN126 master with AN187's search, as a generator of waits in
    cycles. T: the times of NOMINAL/FAST/SLOW in us."""
    def gen(rig):
        m = rig.m
        cy = lambda u: max(1, int(round(u * rig.clk_hz / 1e6)))   # noqa: E731
        speed = {"od": False}

        def low():
            m.uio_oe |= 1 << PIN

        def rel():
            m.uio_oe &= ~(1 << PIN) & 0xFF

        def reset():
            speed["od"] = False
            low()
            yield cy(T["H"])
            rel()
            yield cy(T["I"])
            yield cy(T["RH"] - T["I"])

        def t(k):
            return T[("o" + k) if speed["od"] else k]

        def wbit(b):
            low()
            yield cy(t("A") if b else t("C"))
            rel()
            yield cy(t("SLOT") - (t("A") if b else t("C")))

        def rbit():
            low()
            yield cy(t("A"))
            rel()
            yield cy(t("E"))
            v = rig.level(PIN)
            yield cy(t("SLOT") - t("A") - t("E"))
            return v

        def wbyte(b):
            for i in range(8):
                yield from wbit((b >> i) & 1)

        def rbyte():
            v = 0
            for i in range(8):
                b = yield from rbit()
                v |= b << i
            return v

        for msg in msgs:
            cmd = msg[0]
            if cmd in SEARCH:
                last, prev = 0, 0
                while True:
                    yield from reset()
                    yield from wbyte(cmd)
                    rom, last_zero = 0, 0
                    for i in range(1, 65):
                        a = yield from rbit()
                        b = yield from rbit()
                        if a and b:
                            raise AssertionError("no device answers the search")
                        if a != b:
                            d = a
                        else:
                            d = ((prev >> (i - 1)) & 1) if i < last else (1 if i == last else 0)
                            if d == 0:
                                last_zero = i
                        rom |= d << (i - 1)
                        yield from wbit(d)
                    rig.out[0] += list(rom_bytes(rom))
                    prev, last = rom, last_zero
                    if last == 0:
                        break
                continue
            yield from reset()
            yield from wbyte(cmd)
            if cmd in (0x3C, 0x69):
                speed["od"] = True
            k = 1
            if cmd == 0x33:
                for _ in range(8):
                    v = yield from rbyte()
                    rig.out[0].append(v)
            elif cmd in WITH_ROM:
                for b in msg[1:8] + bytes([crc8(msg[1:8])]):
                    yield from wbyte(b)
                k = 8
            w, r = msg[k], msg[k + 1]
            for b in msg[k + 2:k + 2 + w]:
                yield from wbyte(b)
            for _ in range(r):
                v = yield from rbyte()
                rig.out[0].append(v)
    return gen


def model_run(kind, T, clk_hz=pj.CLOCKS[0]):
    devs, msgs, replies = scenario(kind)
    want = expected(devs, msgs, replies)
    rig = FakeRig(clk_hz)
    bus = rig.add(Bus(devs, msgs, replies, clk_hz))
    rig.run(py_master(msgs, T), rig.cycles(TAIL_US * 1000))
    return rig, bus, want


def test_onewire_network_selfcheck_crc():
    """AN937's worked example: ROM 02 1C B8 01 00 00 00 has CRC A2."""
    assert crc8(bytes([0x02, 0x1C, 0xB8, 0x01, 0, 0, 0])) == 0xA2
    assert crc8(bytes([0x02, 0x1C, 0xB8, 0x01, 0, 0, 0, 0xA2])) == 0


@pj.need_sigrok()
@pytest.mark.parametrize("variant", ["NOMINAL", "FAST", "SLOW"])
def test_onewire_network_selfcheck_model(variant, tmp_path):
    T = globals()[variant]
    for kind in ("net", "single"):
        rig, bus, (texts, out, resets, std, od) = model_run(kind, T)
        assert rig.m.cycle <= run_cycles(rig.clk_hz, resets, std, od), "model run past the run length"
        p = timing_problems(bus, resets)
        assert not p, (variant, kind, p[:5])
        assert bytes(rig.out[0]) == out
        got, problems = decoded(line_vcd(rig, tmp_path / ("m_%s.vcd" % kind)))
        assert not problems, (variant, kind, [(round(a.start / 1000, 1), a.text) for a in problems[:5]])
        msg = compare(got, texts)
        assert msg is None, (variant, kind, msg)
    if variant == "NOMINAL":
        rig, bus, (texts, _, _, _, _) = model_run("net", T)
        broken = break_edges(rig.edges(PIN), rig.clk_hz)
        got, _ = decoded(line_vcd(rig, tmp_path / "mb.vcd", broken))
        assert got != texts


def test_onewire_network_selfcheck_limits():
    """The timing check refuses a master just outside each limit."""
    for k, v in (("H", 480), ("H", 960), ("RH", 485), ("A", 0.9), ("A", 14.3), ("C", 58),
                 ("C", 117), ("SLOT", 60.8), ("oA", 0.95), ("oA", 1.95), ("oC", 5.5), ("oC", 15.5),
                 ("oSLOT", 6.6)):
        T = dict(NOMINAL)
        T[k] = v
        if k == "SLOT":
            T["C"], T["E"] = 60.1, 5
        if k == "A":
            T["E"] = 0.5
        rig, bus, (_, _, resets, _, _) = model_run("net", T)
        assert timing_problems(bus, resets), "%s = %s passed" % (k, v)


@pj.need_sigrok()
def test_onewire_network_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    for kind in ("net", "single"):
        rig, bus, (texts, out, _, _, _) = run_fw(pj.CLOCKS[0], kind, str(null))
        got, _ = decoded(line_vcd(rig, tmp_path / "n.vcd"))
        assert got != texts
        assert timing_problems(bus)


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's clock): one Match
    ROM transaction, standard speed, on a bus with one device: Keyer
    computes the ROM's CRC-8, writes two bytes and reads one."""
    clk = clk_hz
    rng = random.Random(1303)
    devs = [(make_rom(rng), False)]
    rom = devs[0][0]
    data = bytes([0x4E, rng.randrange(256)])
    reply = bytes([rng.randrange(256)])
    msg = bytes([0x55]) + rom_bytes(rom)[:7] + bytes([len(data), len(reply)]) + data
    texts, out, resets, std, od = expected(devs, [msg], [reply])
    bus = Bus(devs, [msg], [reply], clk)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(line_vcd(rig, os.path.join(d, "rtl.vcd")))
        assert not problems, [(round(a.start / 1000, 1), a.text) for a in problems[:5]]
        msg_ = compare(got, texts)
        assert msg_ is None, msg_

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[bus],
                cycles=run_cycles(clk, resets, std, od), pins={"owr": PIN}, check=check)


@pj.need_sigrok()
def test_onewire_network_rtl_case():
    """rtl_case(RTL_CLK_HZ) on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
