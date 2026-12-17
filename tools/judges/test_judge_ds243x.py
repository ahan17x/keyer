"""Judge for catalogue protocol T2-14, `ds243x` (Maxim DS2432/3 memory and
SHA-1 function commands over 1-Wire), tier 2.

Keyer is the 1-Wire bus master on uio4 (open drain, pull-up). The judge
plays a DS2432 (family 33h) on the same line, bit by bit, timed by the
master's falling edges (class DS2432). The host queues messages in thread
0's inbox; each is one transaction: reset/presence, a ROM command (Skip,
Match with the CRC-8 the firmware computes, or Read ROM), one memory/SHA
function command with its parameters, and the read slots the command
needs. The firmware pushes the presence flag and every byte it read to its
outbox.

The recording is decoded through all three layers: sigrok's onewire_link,
onewire_network and ds243x at the pinned commit. The ds243x annotations
must equal the transactions, no layer may show a warning or error, the
outbox must hold what the device sent, and the master's edges must meet
the datasheet's timing (TASK.md, facts KT14.n in facts.md).

The SHA-1 MACs of the device are stand-ins (SHA-1 of the same inputs in
an order of the judge's choosing, mac_*() below), not the DS2432's own
algorithm: the decoder shows MAC bytes and checks only their CRC-16, and
the firmware only relays them. The host supplies the Copy Scratchpad MAC
(a coprocessor role, as the datasheet allows), so no SHA-1 runs on Keyer.
"""

import bisect
import hashlib
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "ds243x.s"
LINE = 4                       # uio4: the 1-Wire line (open drain, pull-up)
RTL_CLK_HZ = 4_000_000         # the nightly RTL run (F-005); wire timing stays real
FAMILY = 0x33                  # DS2432 (KT14.1)
SEED = 14
STACK = ["onewire_link:owr=owr", "onewire_network", "ds243x"]

# master timing limits in microseconds (KT14.7 to KT14.11; TASK.md "Timing")
# The datasheet's limits, narrowed where sigrok measures the recording (10 ns
# steps) against the same number: 0.1 us at the slot limits, 1 us at the reset.
RSTL = (481.0, 959.0)          # reset low, inclusive (480 to 960)
RSTH = 485.0                   # reset release to the next falling edge (tRSTH 480 + tREC 5:
                               # onewire_link restarts its recovery count at 480 us)
LOW_SHORT = (1.1, 14.9)        # write-1 and read low time, inclusive (1 to 15)
LOW_LONG = (60.1, 119.9)       # write-0 low time, inclusive (60 to 120)
SLOT = 65.0                    # falling edge to the next falling edge, at least (tSLOT 60 + tREC 5)
REC = 5.0                      # line high before every falling edge, at least
RESET_SEEN = 400.0             # the model takes a low this long as a reset (lenient)
EPS = 1e-9
WAITS = {0x5A: 10000.0, 0x55: 10000.0, 0x33: 12000.0, 0xA5: 2000.0}   # KT14.18 to KT14.21

# the judge's device: presence and read-0 timing, rotated (TASK.md "Device")
PDH = (16.0, 59.0, 59.0, 16.0, 30.0)       # rise to presence start (tPDH 15..60)
PDL = (61.0, 61.0, 239.0, 239.0, 120.0)    # presence length (tPDL 60..240)
HOLD = (16.0, 45.0, 30.0)                  # a read-0 held from the master's fall (tRDV + tRELEASE)
SAMPLE = (15.0, 59.0)                      # the device samples a write slot here (KT14.10)

NAMES = {0x0F: "Write scratchpad", 0xAA: "Read scratchpad", 0x55: "Copy scratchpad",
         0xF0: "Read memory", 0x5A: "Load first secret", 0x33: "Compute next secret",
         0xA5: "Read authenticated page"}


# ---------------------------------------------------------------- CRCs (KT14.4, KT14.15)

def crc8(data):
    """1-Wire CRC-8: X^8 + X^5 + X^4 + 1, register cleared, least significant bit first."""
    c = 0
    for b in data:
        for i in range(8):
            fb = (c ^ (b >> i)) & 1
            c >>= 1
            if fb:
                c ^= 0x8C
    return c


def crc16_inv(data):
    """CRC-16 X^16 + X^15 + X^2 + 1, register cleared, LSB first, sent inverted
    (low byte first). Returns the inverted value."""
    c = 0
    for b in data:
        for i in range(8):
            fb = (c ^ (b >> i)) & 1
            c >>= 1
            if fb:
                c ^= 0xA001
    return c ^ 0xFFFF


def mac_copy(secret, page28, sp, rom7):
    return hashlib.sha1(b"KT14-copy" + bytes(secret) + bytes(page28) + bytes(sp) + bytes(rom7)).digest()


def mac_auth(secret, page32, rom7, challenge):
    return hashlib.sha1(b"KT14-auth" + bytes(secret) + bytes(page32) + bytes(rom7) + bytes(challenge)).digest()


def next_secret(secret, page32, sp):
    return hashlib.sha1(b"KT14-next" + bytes(secret) + bytes(page32) + bytes(sp)).digest()[:8]


# ---------------------------------------------------------------- the device

class DS2432:
    """The judge's DS2432. session() is the device's side of one transaction,
    a generator that yields ('rx',) for a bit from the master (and is sent
    the line level), ('tx', bit) for a bit it puts on the line, and
    ('busy', us) when it stops answering for us microseconds. Three drivers
    use it: exchange() at byte level (the expected outbox and annotations),
    synth() (the judge's own waveform) and __call__ (a model on the Rig,
    timed by the master's edges)."""

    def __init__(self, seed=SEED, absent=()):
        rng = random.Random(seed)
        rom7 = bytes([FAMILY] + [rng.randrange(256) for _ in range(6)])
        self.rom = rom7 + bytes([crc8(rom7)])
        self.mem = bytearray(rng.randrange(256) for _ in range(0x80))       # 4 pages of 32
        self.secret = bytearray(rng.randrange(256) for _ in range(8))     # 80h..87h
        self.reg = bytearray(rng.choice([b for b in range(256) if b not in (0x55, 0xAA)])
                             for _ in range(8))                         # 88h..8Fh, unprotected
        self.sp = bytearray(rng.randrange(256) for _ in range(8))
        self.ta = 0
        self.es = 0x7F                                                  # PF set at power-up
        self.absent = set(absent)
        self.resets = 0
        self.gen = None
        self.req = None
        self.busy_us = 0.0
        # cycle model state
        self.k = None
        self.mlow = False
        self.medges = [(0, 0)]          # the master's own drive: (cycle, 1 = pulling low)
        self.violations = []
        self.events = []
        self.fall = None
        self.busy_until = -1
        self.busy_pending = 0.0
        self.ext_low = False
        self.line_low = False
        self.last_rise = 0
        self.pres = None
        self.n_pres = 0
        self.n_hold = 0

    # memory
    def read(self, a):
        if a < 0x80:
            return self.mem[a]
        if a < 0x88:
            return 0xFF                  # the secret reads FFh (KT14.22)
        if a < 0x90:
            return self.reg[a - 0x88]
        if a < 0x98:
            return self.rom[a - 0x90]
        return 0xFF

    def page(self, a):
        p = a & 0x60
        return self.mem[p:p + 32]

    # protocol
    def _rx(self):
        v = 0
        for i in range(8):
            b = yield ("rx",)
            v |= (b & 1) << i
        return v

    def _tx(self, byte):
        for i in range(8):
            yield ("tx", (byte >> i) & 1)

    def _alternate(self):
        while True:
            yield ("tx", 0)
            yield ("tx", 1)

    def session(self):
        rc = yield from self._rx()
        if rc == 0x33:                                   # Read ROM
            for b in self.rom:
                yield from self._tx(b)
        elif rc == 0x55:                                 # Match ROM
            for b in self.rom:
                got = yield from self._rx()
                if got != b:
                    return
        elif rc != 0xCC:                                 # Skip ROM, else not ours
            return
        f = yield from self._rx()
        if f == 0x0F:                                    # Write Scratchpad
            t1 = yield from self._rx()
            t2 = yield from self._rx()
            ta = t1 | t2 << 8
            if ta >= 0x90:
                return
            self.ta, self.es = ta & ~7, 0x5F
            crc = [0x0F, t1, t2]
            for i in range(8):
                d = yield from self._rx()
                self.sp[i] = d
                crc.append(d)
            c = crc16_inv(crc)
            yield from self._tx(c & 0xFF)
            yield from self._tx(c >> 8)
        elif f == 0xAA:                                  # Read Scratchpad
            out = [self.ta & 0xFF, self.ta >> 8, self.es] + list(self.sp)
            c = crc16_inv([0xAA] + out)
            for b in out + [c & 0xFF, c >> 8]:
                yield from self._tx(b)
        elif f == 0xF0:                                  # Read Memory
            t1 = yield from self._rx()
            t2 = yield from self._rx()
            a = t1 | t2 << 8
            while True:
                yield from self._tx(self.read(a))
                a += 1
        elif f == 0x5A:                                  # Load First Secret
            p = []
            for _ in range(3):
                p.append((yield from self._rx()))
            if p != [self.ta & 0xFF, self.ta >> 8, self.es] or self.ta != 0x80:
                return
            self.secret[:] = self.sp
            self.es |= 0x80
            yield ("busy", WAITS[0x5A])
            yield from self._alternate()
        elif f == 0x33:                                  # Compute Next Secret
            t1 = yield from self._rx()
            t2 = yield from self._rx()
            ta = t1 | t2 << 8
            if ta >= 0x80:
                return
            self.secret[:] = next_secret(self.secret, self.page(ta), self.sp)
            self.sp[:] = b"\xAA" * 8
            yield ("busy", WAITS[0x33])
            yield from self._alternate()
        elif f == 0x55:                                  # Copy Scratchpad
            p = []
            for _ in range(3):
                p.append((yield from self._rx()))
            if p != [self.ta & 0xFF, self.ta >> 8, self.es]:
                return
            mac = []
            for _ in range(20):
                mac.append((yield from self._rx()))
            want = mac_copy(self.secret, self.page(self.ta)[:28], self.sp, self.rom[:7])
            yield ("busy", WAITS[0x55])
            if bytes(mac) != want:
                while True:
                    yield ("tx", 0)
            if self.ta < 0x80:
                self.mem[self.ta:self.ta + 8] = self.sp
            elif 0x88 <= self.ta < 0x90:
                self.reg[:] = self.sp
            self.es |= 0x80
            yield from self._alternate()
        elif f == 0xA5:                                  # Read Authenticated Page
            t1 = yield from self._rx()
            t2 = yield from self._rx()
            ta = t1 | t2 << 8
            if ta >= 0x80:
                return
            out = list(self.mem[ta:(ta | 0x1F) + 1]) + [0xFF]
            c = crc16_inv([0xA5, t1, t2] + out)
            for b in out + [c & 0xFF, c >> 8]:
                yield from self._tx(b)
            mac = mac_auth(self.secret, self.page(ta), self.rom[:7], self.sp[4:7])
            yield ("busy", WAITS[0xA5])
            c = crc16_inv(mac)
            for b in list(mac) + [c & 0xFF, c >> 8]:
                yield from self._tx(b)
            yield from self._alternate()

    # bit-level driver shared by exchange() and synth()
    def _advance(self, v):
        """Send v to the session; returns the busy time it asked for (us)."""
        busy = 0.0
        try:
            self.req = self.gen.send(v)
            while self.req[0] == "busy":
                busy = self.req[1]
                self.req = next(self.gen)
        except StopIteration:
            self.gen, self.req = None, None
        return busy

    def on_reset(self):
        """A reset pulse ended: True if the device answers with a presence pulse."""
        idx = self.resets
        self.resets += 1
        self.busy_us = 0.0
        if idx in self.absent:
            self.gen, self.req = None, None
            return False
        self.gen = self.session()
        self.busy_us = self._advance(None)
        return True

    def slot(self, mbit):
        """One time slot: the master writes mbit (1 also for a read slot).
        Returns (line level, whether the device pulled the line low)."""
        assert self.busy_us == 0, "a slot while the device is busy"
        if self.gen is None:
            return mbit, False
        if self.req[0] == "tx":
            b = self.req[1]
            self.busy_us = self._advance(None)
            return mbit & b, b == 0
        self.busy_us = self._advance(mbit)
        return mbit, False

    def wait(self, us):
        assert us >= self.busy_us, "a wait of %g us for a busy time of %g us" % (us, self.busy_us)
        self.busy_us = 0.0

    # the model on the Rig (rig.m, rig.cycle, rig.level, rig.set_ext, rig.cycles)
    def _us(self, us):
        return self.k * us

    def _violate(self, c, what):
        if len(self.violations) < 50:
            self.violations.append((c, what))

    def _at(self, c, ev):
        self.events.append((c, ev))
        self.events.sort(key=lambda e: e[0])

    def __call__(self, rig):
        c = rig.cycle
        if self.k is None:
            self.k = rig.cycles(1_000_000) / 1000.0          # cycles per microsecond
            self._ext(rig, 1)
        m = rig.m
        bit = 1 << LINE
        oe = m.uio_oe & bit
        out = m.uio_out & bit
        if oe and out:
            self._violate(c, "the master drives the line high")
        low = bool(oe) and not out
        if low != self.mlow:
            self.mlow = low
            self.medges.append((c, 1 if low else 0))
            if low:
                self._on_fall(rig, c)
            else:
                self._on_rise(rig, c)
        while self.events and c >= self.events[0][0]:
            _, ev = self.events.pop(0)
            self._event(rig, c, ev)
        ll = self.mlow or self.ext_low
        if self.line_low and not ll:
            self.last_rise = c
            if self.busy_pending:
                self.busy_until = c + int(round(self._us(self.busy_pending)))
                self.busy_pending = 0.0
        self.line_low = ll

    def _ext(self, rig, v):
        rig.set_ext(LINE, v)
        self.ext_low = not v

    def _on_fall(self, rig, c):
        if self.fall is not None and any(ev[0] == "sample2" for _, ev in self.events):
            self._violate(c, "a falling edge before the device sampled the previous write slot")
            self.events = [e for e in self.events if e[1][0] not in ("sample1", "sample2")]
        self.fall = c
        if self.pres is not None and self.pres[0] <= c < self.pres[1] + self._us(1):
            self._violate(c, "the master pulled the line during the presence pulse")
            return
        if self.gen is None:
            return
        if c < self.busy_until:
            self._violate(c, "a slot %.1f us before the device's busy time ended" % ((self.busy_until - c) / self.k))
            return
        if self.req[0] == "tx":
            if self.req[1] == 0:
                hold = HOLD[self.n_hold % len(HOLD)]
                self.n_hold += 1
                self._ext(rig, 0)
                self._at(c + int(round(self._us(hold))), ("release",))
            self._busy(c, self._advance(None))
        else:
            self._at(c + int(round(self._us(SAMPLE[0]))), ("sample1",))
            self._at(c + int(round(self._us(SAMPLE[1]))), ("sample2",))

    def _on_rise(self, rig, c):
        if self.fall is None:
            return
        if c - self.fall >= self._us(RESET_SEEN):
            # a reset pulse: drop what was pending, answer with a presence pulse
            self.events = []
            self._ext(rig, 1)
            self.busy_until = -1
            self.busy_pending = 0.0
            if self.on_reset_cycle():
                i = self.n_pres
                self.n_pres += 1
                a = c + int(round(self._us(PDH[i % len(PDH)])))
                b = a + int(round(self._us(PDL[i % len(PDL)])))
                self.pres = (a, b)
                self._at(a, ("pres_on",))
                self._at(b, ("pres_off",))

    def on_reset_cycle(self):
        return self.on_reset()

    def _busy(self, c, us):
        """The device is busy for `us` from the line's rise that ends the
        current slot (TASK.md "Waits")."""
        if not us:
            return
        if self.mlow or self.ext_low:
            self.busy_pending = us
        else:
            self.busy_until = self.last_rise + int(round(self._us(us)))

    def _event(self, rig, c, ev):
        kind = ev[0]
        if kind in ("release", "pres_off"):
            self._ext(rig, 1)
        elif kind == "pres_on":
            self._ext(rig, 0)
        elif kind == "sample1":
            self._s1 = rig.level(LINE)
        elif kind == "sample2":
            s2 = rig.level(LINE)
            if s2 != self._s1:
                self._violate(c, "the line changed between %g and %g us of a write slot" % SAMPLE)
            if self.gen is not None and self.req[0] == "rx":
                self._busy(c, self._advance(self._s1))


# ---------------------------------------------------------------- the master's job

def plan(msg):
    """The wire actions of one host message (TASK.md "Host interface"):
    ('reset',), ('w', byte), ('r', n), ('wait', us). Returns (actions,
    message length)."""
    acts = [("reset",)]
    rc = msg[0]
    if rc == 0xCC:
        acts.append(("w", 0xCC))
        i = 1
    elif rc == 0x55:
        rom7 = list(msg[1:8])
        acts += [("w", b) for b in [0x55] + rom7 + [crc8(rom7)]]
        i = 8
    elif rc == 0x33:
        acts += [("w", 0x33), ("r", 8)]
        i = 1
    else:
        raise ValueError("ROM byte %02x" % rc)
    f = msg[i]
    acts.append(("w", f))
    p = list(msg[i + 1:])
    n = {0x0F: 10, 0xAA: 0, 0xF0: 3, 0x5A: 3, 0x55: 23, 0x33: 2, 0xA5: 2}[f]
    w = [("w", b) for b in p[:n]]
    if f == 0x0F:
        acts += w + [("r", 2)]
    elif f == 0xAA:
        acts += [("r", 13)]
    elif f == 0xF0:
        acts += w[:2] + [("r", p[2])]
    elif f in (0x5A, 0x55, 0x33):
        acts += w + [("wait", WAITS[f]), ("r", 1)]
    elif f == 0xA5:
        acts += w + [("r", 35), ("wait", WAITS[f]), ("r", 23)]
    return acts, i + 1 + n


def slots(acts):
    return 8 * sum(1 if a[0] == "w" else a[1] if a[0] == "r" else 0 for a in acts)


def run_us(msgs):
    """How long the judge runs the firmware (TASK.md "Run length")."""
    t = 1000.0
    for msg in msgs:
        acts, _ = plan(msg)
        t += 3000.0 + 130.0 * slots(acts) + sum(a[1] + 1000.0 for a in acts if a[0] == "wait")
    return t


def exchange(dev, msg):
    """One message at byte level against `dev`: {present, out (the expected
    outbox bytes), wire (every byte on the line after the reset)}."""
    acts, _ = plan(msg)
    res = dict(present=False, out=[], wire=[])
    for a in acts:
        if a[0] == "reset":
            res["present"] = dev.on_reset()
            res["out"].append(1 if res["present"] else 0)
        elif a[0] == "w":
            for i in range(8):
                dev.slot((a[1] >> i) & 1)
            res["wire"].append(a[1])
        elif a[0] == "r":
            for _ in range(a[1]):
                v = 0
                for i in range(8):
                    lv, _ = dev.slot(1)
                    v |= lv << i
                res["out"].append(v)
                res["wire"].append(v)
        elif a[0] == "wait":
            dev.wait(a[1])
    return res


def messages(seed=SEED):
    """The host messages and the absent set: one session of every command,
    each built from the device's state at that point (the expected run)."""
    rng = random.Random(seed + 1)
    absent = {4}
    dev = DS2432(seed, absent)
    rom7 = list(dev.rom[:7])
    msgs = []

    def add(m):
        msgs.append(bytes(m))
        exchange(dev, m)

    add([0x33, 0xF0, rng.randrange(0, 0x78), 0x00, 8])                       # Read ROM, Read Memory
    add([0xCC, 0x0F, 0x80, 0x00] + [rng.randrange(256) for _ in range(8)])   # the secret, to the scratchpad
    add([0x55] + rom7 + [0xAA])                                              # Read Scratchpad
    add([0xCC, 0x5A, 0x80, 0x00, dev.es])                                    # Load First Secret
    add([0xCC, 0xF0, rng.randrange(0, 0x60), 0x00, 4])                       # no device on the bus
    ta = 0x20 | 8 * rng.randrange(1, 4)
    add([0x55] + rom7 + [0x0F, ta, 0x00] + [rng.randrange(256) for _ in range(8)])
    mac = mac_copy(dev.secret, dev.page(dev.ta)[:28], dev.sp, dev.rom[:7])
    add([0xCC, 0x55, dev.ta & 0xFF, dev.ta >> 8, dev.es] + list(mac))       # Copy Scratchpad
    add([0x55] + rom7 + [0xF0, 0x20, 0x00, 16])                              # the copied bytes
    add([0xCC, 0x33, 0x40, 0x00])                                            # Compute Next Secret
    add([0x55] + rom7 + [0xA5, 0x20, 0x00])                                  # Read Authenticated Page
    return msgs, absent


def expected(msgs, absent, seed=SEED):
    """(outbox bytes, ds243x annotation texts) for the messages."""
    dev = DS2432(seed, absent)
    out, texts = [], []
    for msg in msgs:
        r = exchange(dev, msg)
        out += r["out"]
        texts += ann_texts(r["present"], r["wire"])
    return bytes(out), texts


def ann_texts(present, wire):
    """What ds243x shows for one transaction (its own wording, pd.py at the
    pinned commit): the device's CRCs are right by construction, so 'ok'."""
    hx = lambda bs: ",".join("0x%02x" % b for b in bs)
    t = ["Reset/presence: %s" % ("true" if present else "false")]
    k = 1
    if wire[0] in (0x55, 0x33):
        rom = int.from_bytes(bytes(wire[1:9]), "little")
        fam = rom & 0xFF
        name = {0x33: "DS2432", 0x23: "DS2433"}.get(fam)
        t.append("ROM: 0x%016x (family code %s)" % (rom, "is 0x%02x, %s detected" % (fam, name) if name
                                                   else "0x%02x unknown" % fam))
        k = 9
    fb = wire[k:]
    f = fb[0]
    t.append("Function command: %s (0x%02x)" % (NAMES[f], f))
    ta = lambda: "Target address: 0x%04x" % (fb[1] | fb[2] << 8)
    if f == 0x0F:
        t += [ta(), "Data: " + hx(fb[3:11]), "CRC: ok"]
    elif f == 0xAA:
        t += [ta(), "Data status (E/S): 0x%02x" % fb[3], "Data: " + hx(fb[4:12]), "CRC: ok"]
    elif f == 0xF0:
        t += [ta()] + ["Data: 0x%02x" % b for b in fb[3:]]
    elif f == 0x5A:
        t += ["Authorization pattern (TA1, TA2, E/S): " + hx(fb[1:4])]
        t += ["End of operation" for b in fb[4:] if b in (0xAA, 0x55)]
    elif f == 0x33:
        t += [ta()] + ["End of operation" for b in fb[3:] if b in (0xAA, 0x55)]
    elif f == 0x55:
        t += ["Authorization pattern (TA1, TA2, E/S): " + hx(fb[1:4]),
              "Message authentication code: " + hx(fb[4:24])]
        t += ["Operation succeeded" if b in (0xAA, 0x55) else "Operation failed"
              for b in fb[24:] if b in (0xAA, 0x55, 0)]
    elif f == 0xA5:
        t += [ta(), "Data: " + hx(fb[3:35]), "Padding: ok", "CRC: ok",
              "Message authentication code: " + hx(fb[38:58]), "MAC CRC: ok"]
        t += ["Operation completed" for b in fb[60:] if b in (0xAA, 0x55)]
    return t


# ---------------------------------------------------------------- the judge's own waveform

SYNTH = dict(rstl=500.0, rsth=500.0, w1=6.0, w0=64.0, rl=3.0, slot=70.0, extra=100.0)


def synth(msgs, absent, clk, seed=SEED, **tm):
    """The judge's waveform of the messages: (line edges, master edges, t_end),
    in cycles of clk. By default reset 500 us low and 500 us high, 70 us
    slots (write-1 low 6 us, write-0 64 us, read 3 us), each wait 100 us
    longer than needed, counted from the line's last rise; the device's
    presence and read-0 times are the model's."""
    tm = dict(SYNTH, **tm)
    dev = DS2432(seed, absent)
    us = lambda x: int(round(x * clk / 1e6))
    line, master = [(0, 1)], [(0, 0)]
    n_pres = n_hold = 0
    rise = 0

    def low(edges, a, b):
        edges.append((a, 0 if edges is line else 1))
        edges.append((b, 1 if edges is line else 0))

    t = us(100)
    for msg in msgs:
        acts, _ = plan(msg)
        for a in acts:
            if a[0] == "reset":
                low(line, t, t + us(tm["rstl"]))
                low(master, t, t + us(tm["rstl"]))
                rise = t + us(tm["rstl"])
                if dev.on_reset():
                    p0 = rise + us(PDH[n_pres % len(PDH)])
                    low(line, p0, p0 + us(PDL[n_pres % len(PDL)]))
                    n_pres += 1
                t = rise + us(tm["rsth"])
            elif a[0] in ("w", "r"):
                bits = [(a[1] >> i) & 1 for i in range(8)] if a[0] == "w" else [1] * (8 * a[1])
                for mb in bits:
                    ml = us((tm["w1"] if mb else tm["w0"]) if a[0] == "w" else tm["rl"])
                    _, pulled = dev.slot(mb)
                    ll = ml
                    if pulled:
                        ll = max(ml, us(HOLD[n_hold % len(HOLD)]))
                        n_hold += 1
                    low(master, t, t + ml)
                    low(line, t, t + ll)
                    rise = t + ll
                    t += us(tm["slot"])
            elif a[0] == "wait":
                dev.wait(a[1])
                t = max(t, rise + us(a[1] + tm["extra"]))
    return line, master, t + us(100)


class FakeRig:
    """The part of the Rig a line model uses, for driving the DS2432 model
    with a waveform of the master's drive and no core (the device self-check).
    The pad is low while the master pulls it, else the model's level."""

    def __init__(self, clk_hz):
        self.clk_hz, self.cycle, self.ext, self.mlow = clk_hz, 0, 1, 0
        self.m = type("M", (), {"uio_oe": 0, "uio_out": 0})()
        self.line = [(0, 1)]

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def level(self, pin):
        return 0 if self.mlow else self.ext

    def set_ext(self, pin, v):
        self.ext = 1 if v else 0
        self._rec()

    def _rec(self):
        lv = self.level(LINE)
        if lv != self.line[-1][1]:
            self.line.append((self.cycle, lv))


def drive(dev, master, clk_hz, t_end):
    """Run the cycle model `dev` against the master's drive edges, calling it
    only at the master's edges and its own scheduled events. Returns the
    line's edges."""
    rig = FakeRig(clk_hz)
    i = 0
    while True:
        nxt = [master[i][0]] if i < len(master) else []
        if dev.events:
            nxt.append(dev.events[0][0])
        if not nxt or min(nxt) > t_end:
            break
        rig.cycle = min(nxt)
        while i < len(master) and master[i][0] <= rig.cycle:
            rig.mlow = master[i][1]
            rig.m.uio_oe = (1 << LINE) if rig.mlow else 0
            i += 1
        rig._rec()
        dev(rig)
    return rig.line


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(ds243x texts, problems): problems are warning-row annotations of any
    layer and texts that report an error, an unrecognised command or a
    failed operation."""
    anns = pj.decode(vcd, STACK)
    bad = [a for a in anns if "arning" in a.row or re.search(
        r"rror|nrecognized|rroneous|too short|too long|too early|too low|failed|ROM error", a.text)]
    return [a.text for a in anns if a.pd.startswith("ds243x")], bad


def low_runs(edges):
    """[(start, end)] of the low periods of an edge list with 1 = low."""
    out, s = [], None
    for c, v in edges:
        if v and s is None:
            s = c
        elif not v and s is not None:
            out.append((s, c))
            s = None
    return out


def timing_problems(master, line, clk, msgs):
    """The master's timing against TASK.md "Timing", measured on its own drive
    (master: [(cycle, 1 = pulling low)]) and on the line ([(cycle, level)])."""
    k = clk / 1e6
    us = lambda c: c / k
    probs = []
    lows = low_runs(master)
    rises = [c for c, v in line if v == 1 and c > 0]
    plans = [plan(m)[0] for m in msgs]
    if not lows:
        return ["the master never pulled the line low"]
    resets = []
    groups = []
    prev_fall = None
    prev_reset_end = None
    for i, (a, b) in enumerate(lows):
        L = us(b - a)
        inside = lambda lim: lim[0] - EPS <= L <= lim[1] + EPS
        reset = inside(RSTL)
        if i == 0 and not reset:
            probs.append("the first low pulse (%.2f us at %.1f us) is not a reset of %g to %g us"
                         % (L, us(a), RSTL[0], RSTL[1]))
        if not reset and not inside(LOW_SHORT) and not inside(LOW_LONG):
            probs.append("a low pulse of %.2f us at %.1f us (allowed: %g to %g, %g to %g, %g to %g)"
                         % ((L, us(a)) + LOW_SHORT + LOW_LONG + RSTL))
        if prev_reset_end is not None:
            if us(a - prev_reset_end) < RSTH - EPS:
                probs.append("a falling edge %.1f us after the reset released (at least %g) at %.1f us"
                             % (us(a - prev_reset_end), RSTH, us(a)))
        elif prev_fall is not None and us(a - prev_fall) < SLOT - EPS:
            probs.append("falling edges %.1f us apart at %.1f us (at least 65)" % (us(a - prev_fall), us(a)))
        if prev_fall is not None:
            j = bisect.bisect_left(rises, a)
            if j and us(a - rises[j - 1]) < REC - EPS:
                probs.append("the line high for %.2f us before the falling edge at %.1f us (at least 5)"
                             % (us(a - rises[j - 1]), us(a)))
        if reset:
            resets.append((a, b))
            groups.append([])
            prev_reset_end = b
        else:
            prev_reset_end = None
            if groups:
                groups[-1].append((a, b))
        prev_fall = a
    if len(resets) != len(msgs):
        probs.append("%d reset pulses for %d messages" % (len(resets), len(msgs)))
    for n, (acts, g) in enumerate(zip(plans, groups)):
        if len(g) != slots(acts):
            probs.append("message %d: %d time slots, the transaction has %d" % (n, len(g), slots(acts)))
            continue
        pos = 0
        for a in acts:
            if a[0] == "w":
                pos += 8
            elif a[0] == "r":
                pos += 8 * a[1]
            elif a[0] == "wait":
                f_next = g[pos][0]
                j = bisect.bisect_left(rises, f_next)
                gap = us(f_next - rises[j - 1]) if j else 0
                if gap < a[1]:
                    probs.append("message %d: the line high %.1f us before slot %d, the command needs %g us"
                                 % (n, gap, pos, a[1]))
    return probs


# ---------------------------------------------------------------- runs

_runs = {}


def run_fw(clk_hz, path=None):
    """The firmware on the golden model with the judge's device (cached per clock)."""
    key = (clk_hz, path)
    if key in _runs:
        return _runs[key]
    msgs, absent = messages()
    dev = DS2432(SEED, absent)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.add(dev)
    rig.send(b"".join(msgs))
    # until the outbox holds every byte the transactions read (or thread 0
    # has halted), then 1 ms more; at most run_us() (TASK.md "Run length")
    n = len(expected(msgs, absent)[0])
    limit = rig.cycles(run_us(msgs) * 1000)
    if rig.run(until=lambda r: len(r.out[0]) >= n or r.halted(0), limit=limit):
        rig.run(cycles=min(rig.cycles(1_000_000), max(0, limit - rig.cycle)))
    _runs[key] = (rig, dev, msgs, absent)
    return _runs[key]


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet (set KEYER_FW_DIR to the writer's hand-in)" % pj.fw_path(FW))


# ---------------------------------------------------------------- tests

TIMING_FAULT = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ds243x_fits(clk_hz):
    need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not TIMING_FAULT.search(report), report
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW), "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0 and not TIMING_FAULT.search(p.stdout + p.stderr), p.stdout + p.stderr


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_ds243x_decodes(clk_hz, tmp_path):
    need_fw()
    rig, dev, msgs, absent = run_fw(clk_hz)
    want_out, want = expected(msgs, absent)
    got, bad = decoded(rig.vcd(tmp_path / "owr.vcd", {"owr": LINE}))
    assert not bad, bad[:5]
    assert got == want, "ds243x read:\n  %s\nwanted:\n  %s" % ("\n  ".join(got[:80]), "\n  ".join(want[:80]))
    assert bytes(rig.out[0]) == want_out, "outbox %s, wanted %s" % (bytes(rig.out[0]).hex(), want_out.hex())


def test_ds243x_timing():
    need_fw()
    rig, dev, msgs, absent = run_fw(pj.CLOCKS[0])
    probs = timing_problems(dev.medges, rig.edges(LINE), rig.clk_hz, msgs)
    probs += ["device model at %.1f us: %s" % (rig.ns(c) / 1000, w) for c, w in dev.violations]
    assert not probs, probs[:10]


@pj.need_sigrok()
def test_ds243x_broken(tmp_path):
    need_fw()
    rig, dev, msgs, absent = run_fw(pj.CLOCKS[0])
    _, want = expected(msgs, absent)
    e = rig.edges(LINE)
    falls = [c for c, v in e if v == 0 and c > 0]
    f = falls[len(falls) // 3]
    broken = pj.invert(e, f + rig.cycles(20_000), f + rig.cycles(40_000))
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"owr": LINE}, edges={"owr": broken}))
    assert got != want


@pj.need_sigrok()
def test_ds243x_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs, absent = messages()
    _, want = expected(msgs, absent)
    line, master, t_end = synth(msgs, absent, clk)
    got, bad = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"owr": line}, t_end))
    assert not bad, bad[:5]
    assert got == want, (got[:40], want[:40])
    assert not timing_problems(master, line, clk, msgs)
    # broken copies: a bit inverted fails the decode, a long write-1 fails the timing
    f = [c for c, v in line if v == 0 and c > 0][40]
    broken = pj.invert(line, f + clk // 50_000, f + clk // 25_000)
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"owr": broken}, t_end))
    assert got != want
    i = next(i for i, (a, b) in enumerate(zip(master, master[1:])) if a[1] == 1 and b[0] - a[0] < clk // 100_000)
    slow = list(master)
    slow[i + 1] = (master[i][0] + clk // 50_000, 0)
    assert timing_problems(slow, line, clk, msgs)


LIMITS = {
    "short": dict(rstl=RSTL[0], rsth=RSTH, w1=LOW_SHORT[0], w0=LOW_LONG[0], rl=LOW_SHORT[0],
                  slot=LOW_LONG[0] + REC, extra=0.0),
    "long": dict(rstl=RSTL[1], rsth=RSTH, w1=LOW_SHORT[1], w0=LOW_LONG[1], rl=LOW_SHORT[1],
                 slot=LOW_LONG[1] + REC, extra=0.0),
}


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("limit", sorted(LIMITS))
def test_ds243x_selfcheck_limits(clk_hz, limit, tmp_path):
    """The judge's waveform with every master time at the limit TASK.md
    gives (and the waits with no margin) decodes cleanly and meets the timing."""
    msgs, absent = messages()
    _, want = expected(msgs, absent)
    line, master, t_end = synth(msgs, absent, clk_hz, **LIMITS[limit])
    got, bad = decoded(pj.write_vcd(tmp_path / "l.vcd", clk_hz, {"owr": line}, t_end))
    assert not bad, bad[:5]
    assert got == want
    assert not timing_problems(master, line, clk_hz, msgs)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [pj.CLOCKS[0], RTL_CLK_HZ])
def test_ds243x_selfcheck_device(clk_hz, tmp_path):
    """The device model on a Rig, driven by the judge's own master waveform:
    the line it makes decodes to the transactions, with no violation; the
    same master reading the presence pulse too early is seen by the model."""
    msgs, absent = messages()
    _, want = expected(msgs, absent)
    _, master, t_end = synth(msgs, absent, clk_hz)
    dev = DS2432(SEED, absent)
    line = drive(dev, master, clk_hz, t_end)
    assert not dev.violations, dev.violations[:5]
    got, bad = decoded(pj.write_vcd(tmp_path / "d.vcd", clk_hz, {"owr": line}, t_end))
    assert not bad, bad[:5]
    assert got == want, (got[:40], want[:40])
    assert not timing_problems(master, line, clk_hz, msgs)
    # every master time at its limit, the waits with no margin: no violation either
    for tm in LIMITS.values():
        _, m2, t2 = synth(msgs, absent, clk_hz, **tm)
        dev = DS2432(SEED, absent)
        drive(dev, m2, clk_hz, t2)
        assert not dev.violations, dev.violations[:5]
    # the waits 1 us short: the model ignores the early slots and the timing check sees it
    _, m3, t3 = synth(msgs, absent, clk_hz, extra=-1.0)
    dev = DS2432(SEED, absent)
    line3 = drive(dev, m3, clk_hz, t3)
    assert dev.violations
    assert any("the command needs" in p for p in timing_problems(m3, line3, clk_hz, msgs))
    # a master that starts its first slot 50 us after the reset: inside the presence pulse
    a, b = low_runs(master)[0], low_runs(master)[1]
    early = [e for e in master if e[0] < b[0] or e[0] >= b[1]]
    early += [(a[1] + clk_hz // 20_000, 1), (a[1] + clk_hz // 20_000 + clk_hz // 200_000, 0)]
    dev = DS2432(SEED, absent)
    drive(dev, sorted(early), clk_hz, t_end)
    assert dev.violations


@pj.need_sigrok()
def test_ds243x_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, dev, msgs, absent = run_fw(pj.CLOCKS[0], str(null))
    _, want = expected(msgs, absent)
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"owr": LINE}))
    assert got != want
    assert timing_problems(dev.medges, rig.edges(LINE), rig.clk_hz, msgs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run: one Match ROM +
    Read Memory transaction (12 inbox bytes) against the judge's DS2432.
    The case has a model, so the FPGA bench (which cannot play the device)
    refuses it."""
    clk = clk_hz
    dev = DS2432(SEED)
    msg = bytes([0x55] + list(dev.rom[:7]) + [0xF0, 0x18, 0x00, 4])
    _, want = expected([msg], set())

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            got, bad = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"owr": LINE}))
        assert not bad, bad[:5]
        assert got == want, "ds243x read %s, wanted %s" % (got, want)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[dev],
                cycles=int(round(run_us([msg]) * clk / 1e6)), pins={"owr": LINE}, check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", [RTL_CLK_HZ, 50_000_000])
def test_ds243x_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it
    (RTL_CLK_HZ) and at the bench's 50 MHz."""
    need_fw()
    case = rtl_case(clk_hz)
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    dev = case["models"][0]
    msg = bytes(case["inbox"])
    want_out, _ = expected([msg], set())
    assert bytes(rig.out[0]) == want_out, "outbox %s, wanted %s" % (bytes(rig.out[0]).hex(), want_out.hex())
    probs = timing_problems(dev.medges, rig.edges(LINE), clk_hz, [msg])
    probs += ["device model at %.1f us: %s" % (rig.ns(c) / 1000, w) for c, w in dev.violations]
    assert not probs, probs[:10]
