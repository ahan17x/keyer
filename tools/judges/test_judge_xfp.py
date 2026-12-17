"""Judge for catalogue protocol T2-35, `xfp` (XFP module management over
the 2-wire serial interface), tier 2: sigrok's `xfp` decoder stacked on
`i2c` (docs/FACTORY.md, TASK.md beside this file, facts KT35.n).

Keyer plays the XFP module: an I2C target at 1010000x (A0h) on SCL = uio4
and SDA = uio5, both open-drain with pull-ups. The judge plays the host: an
I2C controller model on the pins (clock stretching supported) that reads
the module's memory map with random reads (a dummy write of the start
address, a repeated START, a read) and current-address reads, plus a few
probes of other addresses that the module must not acknowledge. The host
side of Keyer's SPI interface streams the memory map's bytes into thread
0's inbox in read order, without the two check codes (bytes 191 CC_BASE
and 223 CC_EXT), which the firmware computes. sigrok's `i2c` must read the
same bytes and the same ACK/NACK pattern, and `xfp` the same fields.

Tests: fits, decodes (60 MHz: a Fast-mode and a Standard-mode dump; 50 MHz:
a Fast-mode dump), timing (the rules of TASK.md that the decoders do not
check), broken (one inverted SDA bit), the self-checks on the judge's own
Python module model, and rtl_case.
"""

import bisect
import collections
import functools
import os
import random
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "xfp.s"
SCL = 4                         # uio4, pad pin 4 (bench set)
SDA = 5                         # uio5, pad pin 5
PINS = {"scl": SCL, "sda": SDA}
STACK = ["i2c:scl=scl:sda=sda", "xfp"]
ADDR7 = 0x50                    # KT35.3: 1010000x, A0h with the R/W bit
CC_BASE, CC_EXT = 191, 223      # KT35.12, KT35.13: check codes the firmware computes

# Limits on Keyer, in ns (TASK.md "Timing").
T_SU_DAT = 250                  # KT35.17: data set-up before SCL rises (Standard-mode figure)
T_VD_DAT = 900                  # KT35.18: SCL low to data valid, Fast-mode, when not stretching
T_CLOCK_HOLD = 500_000          # KT35.7: longest single clock stretch
STRETCH_PER_BYTE = 25_000       # judge's run budget: total stretching per byte on the bus
IDLE = 100_000                  # the first START comes this long after the run starts
TAIL = 50_000                   # the run goes on this long after the last STOP

# The host's timing (KT35.5, KT35.16). Times in ns; (lo, hi) are drawn per clock.
PROFILES = {
    "fast": dict(low=(1400, 2000), high=(1100, 1500), su_sta=800, hd_sta=800, su_sto=800,
                 buf=(20_000, 30_000)),
    "std": dict(low=(5000, 5500), high=(5000, 5500), su_sta=5000, hd_sta=5000, su_sto=5000,
                buf=(20_000, 30_000)),
    "rtl": dict(low=(5000, 5000), high=(5000, 5000), su_sta=5000, hd_sta=5000, su_sto=5000,
                buf=(20_000, 20_000)),
}

ASCII = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-"


# ---------------------------------------------------------------- content

def ascii_field(rng, size, min_len=1):
    n = rng.randint(min_len, size)
    s = rng.choice(ASCII[:26]) + "".join(rng.choice(ASCII) for _ in range(n - 1))
    return s, list(s.ljust(size).encode())


def make_image(rng):
    """(image, key texts): a 256-byte memory map (lower page, then table 01h)
    and the `xfp` texts its fields must decode to, in order."""
    img = [rng.randrange(256) for _ in range(256)]
    img[0] = 0x06                                   # KT35.10: identifier XFP
    img[1] = rng.randrange(1, 256)
    for a in range(42, 58):                         # AUX thresholds: see report.md (decoder)
        img[a] = 0
    img[127] = 0x01                                 # KT35.11: table select 01h
    img[128] = 0x06
    img[130] = rng.choice((0x01, 0x07, 0x08, 0x09, 0x0B))
    vendor, img[148:164] = ascii_field(rng, 16)
    img[165:168] = [rng.randrange(1, 256) for _ in range(3)]
    pn, img[168:184] = ascii_field(rng, 16)
    rev, img[184:186] = ascii_field(rng, 2)
    nm = rng.choice((850, 1310, 1550)) + rng.randrange(-5, 6)
    img[186:188] = [(nm * 20) >> 8, (nm * 20) & 0xFF]
    tcase = rng.randrange(60, 100)
    img[190] = tcase
    sn, img[196:212] = ascii_field(rng, 16)
    y, mo, d = rng.randrange(100), rng.randint(1, 12), rng.randint(1, 28)
    lot = "".join(rng.choice(ASCII[:36]) for _ in range(2))
    img[212:220] = list(("%02d%02d%02d" % (y, mo, d) + lot).encode())
    for a in range(224, 256):                       # no '"' or '\\' in the decoder's texts
        if img[a] in (0x22, 0x5C):
            img[a] ^= 1
    img[CC_BASE] = sum(img[128:191]) & 0xFF          # KT35.12
    img[CC_EXT] = sum(img[192:223]) & 0xFF           # KT35.13
    keys = ["Module identifier: XFP", "Signal Conditioner Control: %.2x" % img[1],
            "Module identifier: XFP",
            "Vendor: " + vendor, "Vendor OUI: %.2X-%.2X-%.2X" % tuple(img[165:168]),
            "Vendor part number: " + pn, "Vendor revision: " + rev,
            "Wavelength: %d nm" % nm, "Maximum case temperature: %d C" % tcase,
            "Vendor serial number: " + sn,
            "Manufacturing date: %04d-%02d-%02d lot %s" % (2000 + y, mo, d, lot)]
    return img, keys


def host_stream(img, addrs):
    """The bytes the host puts in thread 0's inbox: the image in read order,
    without the check codes."""
    return [img[a] for a in addrs if a not in (CC_BASE, CC_EXT)]


def make_script(rng, probes=2, max_chunk=64):
    """Reads of 0..127 and 128..255 in chunks; each page starts with a random
    read, later chunks are random or current-address reads. Probes of other
    addresses are put in between."""
    trs = []
    for lo, hi in ((0, 128), (128, 256)):
        a = lo
        while a < hi:
            n = min(hi - a, rng.randint(1, max_chunk))
            trs.append(("rread" if a == lo or rng.random() < 0.5 else "cread", a, n))
            a += n
    for _ in range(probes):
        addr = rng.choice([x for x in range(0x08, 0x78) if x != ADDR7])
        trs.insert(rng.randrange(len(trs) + 1), ("probe", addr, rng.randrange(2)))
    return trs


def read_addrs(script):
    out = []
    for t in script:
        if t[0] in ("rread", "cread"):
            out += list(range(t[1], t[1] + t[2]))
    return out


def messages():
    """[(profile, script, image, keys)]: 0 and 1 run at 60 MHz, 2 at 50 MHz."""
    out = []
    for seed, profile in ((35, "fast"), (36, "std"), (37, "fast")):
        rng = random.Random(seed)
        img, keys = make_image(rng)
        if profile == "std":     # the two reads INF-8077i 4.5.2 describes
            addr = rng.choice([x for x in range(0x08, 0x78) if x != ADDR7])
            script = [("probe", addr, 1), ("rread", 0, 128), ("rread", 128, 128)]
        else:
            script = make_script(rng)
        out.append((profile, script, img, keys))
    return out


def expected_i2c(script, img):
    """The `i2c` decoder's address/data row for the script with a correct module."""
    seq = []
    for t in script:
        if t[0] == "probe":
            seq += ["Start", "Address %s: %02X" % ("read" if t[2] else "write", t[1]),
                    "Read" if t[2] else "Write", "NACK", "Stop"]
            continue
        kind, a, n = t
        seq += ["Start"]
        if kind == "rread":
            seq += ["Address write: %02X" % ADDR7, "Write", "ACK", "Data write: %02X" % a, "ACK",
                    "Start repeat"]
        seq += ["Address read: %02X" % ADDR7, "Read", "ACK"]
        for i in range(n):
            seq += ["Data read: %02X" % img[a + i], "ACK" if i < n - 1 else "NACK"]
        seq += ["Stop"]
    return seq


def nominal_ns(script, profile):
    """The host's script at its slowest timing, with no stretching."""
    p = PROFILES[profile]
    clk = p["low"][1] + p["high"][1]
    t = IDLE
    for i, tr in enumerate(script):
        if i:
            t += p["buf"][1]
        t += p["hd_sta"] + p["low"][1] + p["su_sto"]          # START, STOP
        if tr[0] == "probe":
            t += 9 * clk
        else:
            nbytes = tr[2] + (3 if tr[0] == "rread" else 1)
            t += 9 * clk * nbytes
            if tr[0] == "rread":
                t += p["low"][1] + p["su_sta"] + p["hd_sta"]   # repeated START
    return t


def bus_bytes(script):
    return sum(1 if t[0] == "probe" else t[2] + (3 if t[0] == "rread" else 1) for t in script)


def run_cycles(script, profile, clk_hz):
    ns = nominal_ns(script, profile) + STRETCH_PER_BYTE * bus_bytes(script) + TAIL
    return int(round(ns * clk_hz / 1e9))


# ---------------------------------------------------------------- line models

class Bus:
    """Wired-AND of the open-drain parties' drives on top of the pull-ups."""

    def __init__(self):
        self.drv = {}

    def set(self, rig, who, pin, v):
        self.drv[(who, pin)] = 1 if v else 0
        rig.set_ext(pin, all(x for (w, p), x in self.drv.items() if p == pin))


class Master:
    """The host: an I2C controller on SCL and SDA (open drain), written
    against the Rig interface only (rig.cycle, rig.level, rig.set_ext,
    rig.cycles). Called before every cycle. Times it logs are recording
    times (a change made before cycle c shows in the recording at c + 1)."""

    def __init__(self, script, profile, seed=0, bus=None):
        self.script = list(script)
        self.p = PROFILES[profile]
        self.rng = random.Random(seed)
        self.bus = bus or Bus()
        self.gen = None
        self.until = 0
        self.want_high = False
        self.done = False
        self.errors = []
        self.clocks = []            # {rel, rise, fall, owner}: one per SCL high period the host makes
        self.falls = set()          # recording times of the host's SCL pulls
        self.sda_log = [(0, 1)]     # the host's own SDA drive (1 = released)
        self.reads = []             # (address, value, [clock records])
        self.acks = []
        self.stretch = 0            # cycles Keyer added to SCL low periods, in all
        self.budget = None
        self.drive = {SCL: 1, SDA: 1}

    # rig interface
    def __call__(self, rig):
        if self.done:
            return
        if self.gen is None:
            self.rig = rig
            self.budget = rig.cycles(STRETCH_PER_BYTE * bus_bytes(self.script))
            self.gen = self._script()
        c = rig.cycle
        if self.want_high:
            if not rig.level(SCL):
                if c - self.rel_at - 1 > self.budget - self.stretch:
                    self.errors.append("SCL held low %.1f us at %d: the run's stretch budget is spent"
                                       % (rig.ns(c - self.rel_at) / 1000, c))
                    self.done = True
                return
            self.want_high = False
            st = c - self.rel_at - 1            # 0 when nobody holds SCL low
            self.stretch += st
            if st > rig.cycles(T_CLOCK_HOLD):
                self.errors.append("clock stretched %.1f us at %d (at most 500 us)" % (rig.ns(st) / 1000, c))
        elif c < self.until:
            return
        while True:
            try:
                req = next(self.gen)
            except StopIteration:
                self.done = True
                return
            if req is None:             # wait for SCL high
                self.want_high = True
                self.rel_at = c
                return
            if req > 0:
                self.until = c + req
                return

    # helpers
    def _set(self, pin, v):
        rig = self.rig
        self.drive[pin] = v
        self.bus.set(rig, "M", pin, v)
        t = rig.cycle + 1
        if pin == SCL and not v:
            self.falls.add(t)
            if self.clocks and self.clocks[-1]["fall"] is None:
                self.clocks[-1]["fall"] = t
        if pin == SDA:
            self.sda_log.append((t, v))
        if not v and rig.level(pin):
            self.errors.append("%s pulled low by the host reads high at %d: Keyer drives it high"
                               % ("SCL" if pin == SCL else "SDA", rig.cycle))

    def _ns(self, ns):
        return max(1, self.rig.cycles(ns))

    def _rand(self, key):
        lo, hi = self.p[key]
        return self._ns(self.rng.uniform(lo, hi))

    def _check_low(self):
        for pin in (SCL, SDA):
            if not self.drive[pin] and self.rig.level(pin):
                self.errors.append("%s high while the host pulls it low at %d"
                                   % ("SCL" if pin == SCL else "SDA", self.rig.cycle))

    def _clock(self, owner, value=1):
        """One clock from SCL low: SDA set at mid-low, SCL released, wait for it
        to be high (stretching), sample, hold high, pull low. Returns SDA."""
        tl = self._rand("low")
        yield tl // 2
        self._check_low()
        self._set(SDA, value if owner == "M" else 1)
        yield tl - tl // 2
        self._check_low()
        rel = self.rig.cycle + 1
        self._set(SCL, 1)
        yield None
        rise = self.rig.cycle
        v = self.rig.level(SDA)
        rec = dict(rel=rel, rise=rise, fall=None, owner=owner)
        self.clocks.append(rec)
        yield self._rand("high")
        if self.rig.level(SDA) != v:
            self.errors.append("SDA changed while SCL was high at %d" % self.rig.cycle)
        self._check_low()
        self._set(SCL, 0)
        self.last = rec
        return v

    def _start(self):
        if not (self.rig.level(SCL) and self.rig.level(SDA)):
            self.errors.append("bus not idle at START, %d" % self.rig.cycle)
        self._set(SDA, 0)
        yield self._ns(self.p["hd_sta"])
        self._set(SCL, 0)

    def _restart(self):
        tl = self._rand("low")
        yield tl // 2
        self._set(SDA, 1)
        yield tl - tl // 2
        rel = self.rig.cycle + 1
        self._set(SCL, 1)
        yield None
        self.clocks.append(dict(rel=rel, rise=self.rig.cycle, fall=None, owner="M"))
        yield self._ns(self.p["su_sta"])
        if not self.rig.level(SDA):
            self.errors.append("SDA low before the repeated START at %d" % self.rig.cycle)
        self._set(SDA, 0)
        yield self._ns(self.p["hd_sta"])
        self._set(SCL, 0)

    def _stop(self):
        tl = self._rand("low")
        yield tl // 2
        self._set(SDA, 0)
        yield tl - tl // 2
        rel = self.rig.cycle + 1
        self._set(SCL, 1)
        yield None
        self.clocks.append(dict(rel=rel, rise=self.rig.cycle, fall=None, owner="M"))
        yield self._ns(self.p["su_sto"])
        self._set(SDA, 1)
        if not self.rig.level(SDA):
            self.errors.append("SDA held low at the STOP at %d" % self.rig.cycle)

    def _write(self, byte):
        for i in range(7, -1, -1):
            yield from self._clock("M", (byte >> i) & 1)
        ack = (yield from self._clock("S")) == 0
        self.acks.append(ack)
        return ack

    def _read(self, addr, last):
        v, recs = 0, []
        for _ in range(8):
            v = (v << 1) | (yield from self._clock("S"))
            recs.append(self.last)
        yield from self._clock("M", 1 if last else 0)
        self.reads.append((addr, v, recs))
        return v

    def _script(self):
        yield self._ns(IDLE)
        for i, tr in enumerate(self.script):
            if i:
                yield self._rand("buf")
            yield from self._start()
            if tr[0] == "probe":
                ack = yield from self._write((tr[1] << 1) | tr[2])
                if ack:
                    self.errors.append("address %02X acknowledged" % tr[1])
                    if tr[2]:
                        yield from self._read(None, True)
                yield from self._stop()
                continue
            kind, a, n = tr
            ok = True
            if kind == "rread":
                ok = (yield from self._write(ADDR7 << 1)) and (yield from self._write(a))
                if ok:
                    yield from self._restart()
            if ok:
                ok = yield from self._write((ADDR7 << 1) | 1)
            if ok:
                for k in range(n):
                    yield from self._read(a + k, k == n - 1)
            else:
                self.errors.append("no ACK in %s at %02X" % (kind, a))
            yield from self._stop()


class KeyerDrive:
    """What the core drives on SCL and SDA ('L' pulls low, 'Z' released, 'H'
    drives high), by recording time: reads the golden model's pin state."""

    def __init__(self):
        self.log = {SCL: [(0, "Z")], SDA: [(0, "Z")]}

    def __call__(self, rig):
        oe, out = rig.m.uio_oe, rig.m.uio_out
        for p in (SCL, SDA):
            s = "Z" if not (oe >> p) & 1 else ("H" if (out >> p) & 1 else "L")
            if s != self.log[p][-1][1]:
                self.log[p].append((rig.cycle, s))


class XfpModel:
    """The judge's own XFP module (self-checks): an I2C target at A0h that
    sends the host stream with the check codes inserted, changes SDA a fixed
    time after SCL falls and stretches the first clock of every fifth byte
    it sends."""

    def __init__(self, bus, stream, delay_ns=200, stretch_ns=3000, every=5):
        self.bus, self.stream = bus, collections.deque(stream)
        self.delay_ns, self.stretch_ns, self.every = delay_ns, stretch_ns, every
        self.prev = (1, 1)
        self.state = "idle"
        self.fc = 0
        self.bits = 0
        self.ptr = 0
        self.sum = 0
        self.sent = 0
        self.byte = 0
        self.master_ack = False
        self.pending = []
        self.log = {SCL: [(0, "Z")], SDA: [(0, "Z")]}

    def _drive(self, rig, pin, v):
        self.bus.set(rig, "S", pin, v)
        s = "Z" if v else "L"
        if self.log[pin][-1][1] != s:
            self.log[pin].append((rig.cycle + 1, s))

    def _later(self, rig, ns, pin, v):
        self.pending.append((rig.cycle + max(1, rig.cycles(ns)), pin, v))

    def _load(self):
        a = self.ptr
        if a in (CC_BASE, CC_EXT):
            b = self.sum & 0xFF
        else:
            b = self.stream.popleft() if self.stream else 0xFF
            self.sum = b if a in (128, 192) else self.sum + b
        self.ptr = (a & 0x80) | ((a + 1) & 0x7F)
        self.byte = b
        self.sent += 1

    def __call__(self, rig):
        c = rig.cycle
        if self.pending:
            due = [x for x in self.pending if x[0] <= c]
            if due:
                self.pending = [x for x in self.pending if x[0] > c]
                for _, pin, v in due:
                    self._drive(rig, pin, v)
        scl, sda = rig.level(SCL), rig.level(SDA)
        pscl, psda = self.prev
        self.prev = (scl, sda)
        if pscl and scl and psda != sda:
            if not sda:                                     # START
                self.state, self.fc, self.bits = "addr", 0, 0
            else:                                           # STOP
                self.state = "idle"
            return
        if self.state == "idle":
            return
        if not pscl and scl:                                # rising: sample
            if 1 <= self.fc <= 8 and self.state in ("addr", "off", "wdata"):
                self.bits = (self.bits << 1) | sda
            elif self.fc == 9 and self.state == "read":
                self.master_ack = not sda
            return
        if not (pscl and not scl):
            return
        was = self.fc                                       # falling
        self.fc = 1 if was == 9 else was + 1
        if self.fc == 9:                                    # the ACK clock begins
            if self.state == "addr":
                if self.bits >> 1 != ADDR7:
                    self.state = "idle"
                    return
                self.next = "read" if self.bits & 1 else "off"
                self._later(rig, self.delay_ns, SDA, 0)
            elif self.state in ("off", "wdata"):
                if self.state == "off":
                    self.ptr = self.bits
                self.next = "wdata"
                self._later(rig, self.delay_ns, SDA, 0)
            elif self.state == "read":
                self._later(rig, self.delay_ns, SDA, 1)
            return
        if was == 9:                                        # the next byte begins
            if self.state == "read" and not self.master_ack:
                self.state = "idle"
                return
            if self.state in ("addr", "off", "wdata"):
                self.state = self.next
            self.bits = 0
            if self.state != "read":
                self._later(rig, self.delay_ns, SDA, 1)
                return
            self._load()
            if self.sent % self.every == 0:
                self._drive(rig, SCL, 0)
                self._later(rig, self.stretch_ns, SCL, 1)
        if self.state == "read":
            self._later(rig, self.delay_ns, SDA, (self.byte >> (8 - self.fc)) & 1)


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """{'seq', 'reads', 'xfp', 'problems'}: the i2c address/data row, its
    data-read bytes, the xfp field texts, and any warning annotation."""
    anns = pj.decode(vcd, STACK)
    i2c = [a for a in anns if a.pd.startswith("i2c")]
    xfp = [a for a in anns if a.pd.startswith("xfp")]
    problems = [a for a in anns if "arning" in a.row or "rror" in a.row]
    seq = [a.text for a in i2c if a.row == "Address/data"]
    reads = [int(t.split(": ")[1], 16) for t in seq if t.startswith("Data read: ")]
    names = [a.text for a in xfp if a.row == "Field names and values"]
    return dict(seq=seq, reads=reads, xfp=names, problems=problems, anns=anns)


def subsequence(keys, texts):
    """The keys missing from texts when matched in order."""
    it = iter(texts)
    return [k for k in keys if not any(t == k for t in it)]


def content_problems(got, script, img, keys):
    out = []
    if got["problems"]:
        out.append("warnings: %s" % [a.text for a in got["problems"][:5]])
    want = expected_i2c(script, img)
    if got["seq"] != want:
        i = next((k for k, (x, y) in enumerate(zip(got["seq"], want)) if x != y),
                 min(len(got["seq"]), len(want)))
        out.append("i2c differs at item %d: want %s, sigrok read %s" % (i, want[i:i + 4], got["seq"][i:i + 4]))
    miss = subsequence(keys, got["xfp"])
    if miss:
        out.append("xfp fields missing or wrong: %s" % miss[:4])
    return out


def _at(log, t):
    """The state of a drive log [(time, state), ...] at recording time t."""
    return log[max(0, bisect.bisect_right([x[0] for x in log], t) - 1)][1]


def timing_problems(scl_edges, master, slave_log, clk_hz):
    """TASK.md's timing rules, on the recording and the drive logs."""
    cyc = lambda ns: int(round(ns * clk_hz / 1e9))  # noqa: E731
    out = list(master.errors)
    for pin, name in ((SCL, "SCL"), (SDA, "SDA")):
        for t, s in slave_log[pin]:
            if s == "H":
                out.append("Keyer drives %s high at %d (open-drain only)" % (name, t))
    rises = [t for t, v in scl_edges[1:] if v == 1]
    falls = [t for t, v in scl_edges[1:] if v == 0]
    for t in falls:
        if t not in master.falls:
            out.append("SCL falls at %d without the host: Keyer pulled SCL low while it was high" % t)
    by_rise = {r["rise"]: r for r in master.clocks}
    owner_at_rise = {t: by_rise[t]["owner"] if t in by_rise else "M" for t in rises}
    for t, s in slave_log[SDA][1:]:
        i = bisect.bisect_right(falls, t) - 1
        j = bisect.bisect_right(rises, t)
        f = falls[i] if i >= 0 else None
        r = rises[j] if j < len(rises) else None
        if f is None or (j > 0 and rises[j - 1] > f):
            out.append("Keyer changed SDA to %s at %d while SCL was high" % (s, t))
            continue
        if r is not None and r - t < cyc(T_SU_DAT):
            out.append("SDA change at %d only %d cycles before SCL rises (set-up %d ns)" % (t, r - t, T_SU_DAT))
        rec = by_rise.get(r)
        stretched = rec is not None and r > rec["rel"]
        if not stretched and t - f > cyc(T_VD_DAT):
            out.append("SDA change at %d is %d cycles after SCL fell, no stretch (valid time %d ns)"
                       % (t, t - f, T_VD_DAT))
    times = [x[0] for x in slave_log[SDA]]
    for t in rises:
        k = max(0, bisect.bisect_right(times, t) - 1)
        if owner_at_rise[t] == "M" and slave_log[SDA][k][1] == "L":
            out.append("Keyer holds SDA low at %d during a clock the host sends" % t)
    if _at(slave_log[SDA], 0) == "L":
        out.append("Keyer holds SDA low from reset")
    return out


# ---------------------------------------------------------------- running

def fw():
    """The firmware's path; fails the test with a plain message when it is
    not there yet."""
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist: the firmware has not been written yet" % path, pytrace=False)
    return path


def run_fw(clk_hz, idx, path=None, probe=True):
    profile, script, img, keys = messages()[idx]
    rig = pj.Rig(path or fw(), clk_hz)
    master = rig.add(Master(script, profile, seed=idx))
    drive = rig.add(KeyerDrive()) if probe else None
    rig.send(host_stream(img, read_addrs(script)))
    limit = run_cycles(script, profile, clk_hz)
    rig.run(until=lambda r: master.done, limit=limit)
    rig.run(cycles=rig.cycles(TAIL))
    return rig, master, drive, (profile, script, img, keys)


@functools.lru_cache(maxsize=None)
def run_cached(clk_hz, idx):
    return run_fw(clk_hz, idx)


def run_model(clk_hz, idx, tmpdir, **kw):
    """The judge's own module on the bus, on a core that only halts."""
    profile, script, img, keys = messages()[idx]
    null = os.path.join(str(tmpdir), "halt.s")
    with open(null, "w") as f:
        f.write("        halt\n")
    rig = pj.Rig(null, clk_hz)
    bus = Bus()
    master = rig.add(Master(script, profile, seed=idx, bus=bus))
    model = rig.add(XfpModel(bus, host_stream(img, read_addrs(script)), **kw))
    rig.run(until=lambda r: master.done, limit=run_cycles(script, profile, clk_hz))
    rig.run(cycles=rig.cycles(TAIL))
    return rig, master, model, (profile, script, img, keys)


def broken_edges(rig, master, addr=150, bit=5):
    """SDA with one bit of the byte read at `addr` inverted (the third
    character of the vendor name)."""
    rec = next(recs for a, _, recs in master.reads if a == addr)[7 - bit]
    return pj.invert(rig.edges(SDA), rec["rise"] - rig.cycles(100), rec["fall"] + 1)


CASES = [(60_000_000, 0), (60_000_000, 1), (50_000_000, 2)]


# ---------------------------------------------------------------- tests

BAD_TIMING = ("LATE", "UNBOUNDED", "LIMIT")


def _fits(clk_hz):
    """At most 256 words; keyerasm --check-timing at clk_hz and with no -D
    (the file's own CLK_HZ) passes with no LATE, UNBOUNDED or LIMIT line,
    waived or not."""
    path = fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    for text in (report, p.stdout + p.stderr):
        bad = [line for line in text.splitlines() if any(b in line for b in BAD_TIMING)]
        assert not bad, bad


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_xfp_fits(clk_hz):
    _fits(clk_hz)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,idx", CASES)
def test_xfp_decodes(clk_hz, idx, tmp_path):
    rig, master, _, (profile, script, img, keys) = run_cached(clk_hz, idx)
    got = decoded(rig.vcd(tmp_path / "x.vcd", PINS))
    probs = content_problems(got, script, img, keys)
    assert not probs, "%s dump at %d Hz: %s" % (profile, clk_hz, probs)


@pytest.mark.parametrize("clk_hz,idx", CASES)
def test_xfp_timing(clk_hz, idx):
    """TASK.md's timing rules, measured on the edges in cycles (the host's
    own records give which clocks are its and when it released SCL)."""
    rig, master, drive, (profile, script, img, keys) = run_cached(clk_hz, idx)
    assert master.done and len(master.reads) == len(read_addrs(script)), \
        "the host's script did not finish: %s" % master.errors[:3]
    probs = timing_problems(rig.edges(SCL), master, drive.log, clk_hz)
    assert not probs, probs[:6]


@pj.need_sigrok()
def test_xfp_broken(tmp_path):
    rig, master, _, (profile, script, img, keys) = run_cached(*CASES[0])
    got = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken_edges(rig, master)}))
    assert content_problems(got, script, img, keys)


@pj.need_sigrok()
def test_xfp_selfcheck_model(tmp_path):
    """The judge's own module passes the decode and timing checks; one
    inverted bit fails the decode check; a module that changes SDA 1 us after
    SCL falls without stretching fails the timing check."""
    clk = CASES[0][0]
    rig, master, model, (profile, script, img, keys) = run_model(clk, 0, tmp_path)
    got = decoded(rig.vcd(tmp_path / "m.vcd", PINS))
    assert not content_problems(got, script, img, keys), content_problems(got, script, img, keys)
    assert not timing_problems(rig.edges(SCL), master, model.log, clk)
    assert model.sent == len(read_addrs(script)) and master.stretch > 0
    got = decoded(rig.vcd(tmp_path / "mb.vcd", PINS, edges={"sda": broken_edges(rig, master)}))
    assert content_problems(got, script, img, keys)
    slow = run_model(clk, 0, tmp_path, delay_ns=1000, every=10 ** 6)
    probs = timing_problems(slow[0].edges(SCL), slow[1], slow[2].log, clk)
    assert any("valid time" in p for p in probs), probs[:3]


@pj.need_sigrok()
def test_xfp_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, master, _, (profile, script, img, keys) = run_fw(CASES[0][0], 0, str(null))
    got = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert content_problems(got, script, img, keys)


RTL_MSG = [0x06, 0x5A, 0x12, 0x34]      # identifier XFP, signal conditioner control, a threshold


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): one random read of the
    first four bytes at 100 kHz (Standard-mode, at most 250 kHz for the
    analyser), the host modelled on the pins."""
    script = [("rread", 0, len(RTL_MSG))]
    img = RTL_MSG + [0] * (256 - len(RTL_MSG))
    keys = ["Module identifier: XFP", "Signal Conditioner Control: %.2x" % RTL_MSG[1]]

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        probs = content_problems(got, script, img, keys)
        assert not probs, probs
        assert got["xfp"] == keys, got["xfp"]

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(RTL_MSG),
                models=[Master(script, "rtl")], cycles=run_cycles(script, "rtl", clk_hz),
                pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_xfp_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


@pj.need_sigrok()
def test_xfp_selfcheck_rtl_case():
    """rtl_case's host and check on the judge's own module (no firmware)."""
    case = rtl_case()
    with tempfile.TemporaryDirectory() as d:
        null = os.path.join(d, "halt.s")
        with open(null, "w") as f:
            f.write("        halt\n")
        rig = pj.Rig(null, case["clk_hz"], case["symbols"], host_gap=0)
        bus = Bus()
        master = case["models"][0]
        master.bus = bus
        rig.add(master)
        rig.add(XfpModel(bus, case["inbox"]))
        rig.run(cycles=case["cycles"])
        assert master.done
        case["check"](rig)
