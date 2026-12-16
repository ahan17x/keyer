"""Judge for catalogue protocol 8, `swim`: the STM8 SWIM single-wire debug
bus (ST UM0470), judged by sigrok's `swim` decoder at the pinned commit.

Keyer plays the target (the STM8 being debugged). The judge's Python host
(a programmer such as an ST-LINK) drives the other side of the open-drain
line: the entry sequence, then SRST, ROTF and WOTF commands. The firmware
answers with the synchronization frame, acknowledges every frame, sends
the bytes of each ROTF from thread 0's inbox and reports what it received
in thread 0's outbox. Facts: facts.md (K8.n), task sheet: TASK.md.

The decoder fails with sigrok-cli 0.7.2's VCD input ('Decoder' object has
no attribute 'samplerate': it reads the rate in start(), before the VCD
input sends it), so every recording is converted to a sigrok session file
(.sr) first and that file is decoded.
"""

import collections
import os
import random
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "swim.s"
PIN = 4                   # uio4: the SWIM line, open drain, pull-up on the pad
RTL_CLK_HZ = 20_000_000   # the RTL run: the 6 ms entry sequence fits in about 132k cycles
F_SWIM = 8_000_000        # K8.6: SWIM clock = HSI/2 = 8 MHz
F_TOL = 0.03              # K8.13: HSI factory calibrated within +-3 %
SYNC = 128                # K8.5: synchronization frame, 128 SWIM clocks low
BIT = 22                  # K8.7: a low-speed bit is 22 SWIM clocks
THRESH = 8.5              # K8.8: low for <= 8 samples is '1', >= 9 is '0'
TB1 = (1.5, 2.5)          # K8.10 (Table 3 scaled to the SWIM clock): low time of a '1'
TB0 = (16.0, 20.5)        # K8.10 allows 16 to 24; sigrok drops a '0' whose low lasts as
                          # long as the header bit of its frame (22 clocks from the host)
PERIOD = (21.0, 23.0)     # judge: a target bit lasts 22 SWIM clocks (K8.7) within +-1
RESP = (21.0, 66.0)       # judge: target ack or header 21 to 66 SWIM clocks after the bit before
SYNC_DELAY_NS = 50_000    # judge: sync within 50 us of the entry sequence or a reset
READY_NS = 300            # K8.11: line released at least 300 ns before the host starts
RESET = 128               # K8.12: communication reset, the host holds the line low 128 clocks
CMD = {"srst": 0, "rotf": 1, "wotf": 2}
NAME = {0: "SRST", 1: "ROTF", 2: "WOTF"}
SIGROK_CMD = {"system reset": "SRST", "read on-the-fly": "ROTF", "write on-the-fly": "WOTF"}


class Abort(Exception):
    pass


def parity(v):
    return bin(v).count("1") & 1


# ---------------------------------------------------------------- scripts

def messages(seed=8):
    """The host's session for the decode test: SRST, then WOTF and ROTF of 1
    to 8 random bytes at random 24-bit addresses."""
    rng = random.Random(seed)
    items = [("entry", True), ("srst",)]
    for k in range(4):
        kind = ("wotf", "rotf")[k % 2]
        n = rng.randrange(1, 9)
        items.append((kind, rng.randrange(1 << 24), bytes(rng.randrange(256) for _ in range(n))))
    return items


def protocol_script(seed=9):
    """The protocol test: a wrong entry sequence (eight 1 kHz pulses), the
    right one, frames with a parity error (bad: frame index 0 = command, 1 =
    N, 2-4 = address, 5.. = data), read bytes the host refuses once (nack),
    a WOTF cut off by a communication reset, then more commands."""
    rng = random.Random(seed)

    def rnd(n):
        return bytes(rng.randrange(256) for _ in range(n))
    return [("entry", False), ("entry", True),
            ("wotf", 0x007F80, b"\xa0", {0}),
            ("wotf", rng.randrange(1 << 24), rnd(3), {1, 6}),
            ("rotf", rng.randrange(1 << 24), rnd(3), {0, 2}),
            ("partial", rng.randrange(1 << 24), 4),
            ("reset",),
            ("rotf", rng.randrange(1 << 24), rnd(2), {1}),
            ("srst",)]


def reads_of(script):
    """The bytes the host reads: what thread 0's inbox must hold."""
    return b"".join(it[2] for it in script if it[0] == "rotf")


def outbox_of(script):
    """What the firmware reports: every acknowledged host frame."""
    out = []
    for it in script:
        if it[0] == "srst":
            out.append(0)
        elif it[0] in ("wotf", "rotf", "partial"):
            n = len(it[2]) if it[0] != "partial" else it[2]
            out += [CMD["rotf" if it[0] == "rotf" else "wotf"], n,
                    (it[1] >> 16) & 0xFF, (it[1] >> 8) & 0xFF, it[1] & 0xFF]
            if it[0] == "wotf":
                out += list(it[2])
    return out


def expected_anns(script):
    """What sigrok's protocol row must read, in order."""
    out = []
    for it in script:
        if it[0] == "srst":
            out.append("SRST")
        elif it[0] in ("wotf", "rotf", "partial"):
            n = len(it[2]) if it[0] != "partial" else it[2]
            out += ["ROTF" if it[0] == "rotf" else "WOTF", "N %02x" % n, "A %06x" % it[1]]
            if it[0] != "partial":
                out += ["%s %02x" % ("R" if it[0] == "rotf" else "W", b) for b in it[2]]
    return out


def nacks_of(script):
    return sum(len(it[3]) for it in script if it[0] in ("wotf", "rotf") and len(it) > 3)


def script_cycles(script, clk_hz):
    """An upper bound on the run, for rtl_case and as the simulation limit."""
    T = clk_hz / F_SWIM
    ns = 20_000
    t = 0.0
    for it in script:
        if it[0] == "entry":
            ns += 16_000 + (6_000_000 if it[1] else 9_000_000) + SYNC_DELAY_NS + 17_000
        elif it[0] == "reset":
            t += RESET + 30
            ns += SYNC_DELAY_NS + 17_000
        elif it[0] == "srst":
            t += 6 * 25 + 70
        else:
            n = len(it[2]) if it[0] != "partial" else it[2]
            extra = len(it[3]) if len(it) > 3 else 0
            frames = 4 + n + extra
            t += 6 * 25 + 70 + frames * (11 * 25 + 70)
    return int((ns * clk_hz / 1e9 + t * T) * 1.05) + 1000


# ---------------------------------------------------------------- line models

class Proc:
    """A line model driven by a generator. The generator yields
    ('t', cycle) to resume at that cycle, or ('lv', level, deadline) to
    resume when the line is at level (gets the cycle) or the deadline passes
    (gets None). Models see the rig only through rig.cycle, rig.level,
    rig.set_ext and rig.m."""

    def __init__(self, clk_hz):
        self.T = clk_hz / F_SWIM
        self.clk_hz = clk_hz
        self.gen = None
        self.w = None
        self.done = False
        self.rig = None

    def __call__(self, rig):
        self.rig = rig
        if self.gen is None:
            self.gen = self.main()
            self.w = self.gen.send(None)
        while not self.done:
            w = self.w
            c = rig.cycle
            if w[0] == "t":
                if c < w[1]:
                    return
                v = c
            else:
                if rig.level(PIN) != w[1]:
                    if w[2] is None or c < w[2]:
                        return
                    v = None
                else:
                    v = c
            try:
                self.w = self.gen.send(v)
            except StopIteration:
                self.done = True

    def main(self):
        raise NotImplementedError


class Host(Proc):
    """The judge's SWIM host. It measures the SWIM clock T from the target's
    synchronization frame and times its own bits from it.

    log: ('sync', fall, rise, ref) ref = end of entry or reset;
         ('ack', fall, rise, ref) ref = the host's parity bit fall;
         ('hdr', fall, rise, ref) ref = the ack before the target's frame;
         ('bit', fall, rise, ref, i) ref = the target's previous bit fall."""

    def __init__(self, script, clk_hz, seed=1, jitter=True):
        super().__init__(clk_hz)
        self.script = script
        self.rng = random.Random(seed)
        self.jitter = jitter
        self.log = []
        self.errors = []
        self.reads = []
        self.nacked = 0          # target NACKs of frames with a parity error
        self.drive = 1
        self.t_low = None
        self.collisions = []
        self.drove_high = []
        self.next_t = 0.0

    # every cycle: who pulls the line
    def __call__(self, rig):
        m = rig.m
        oe = (m.uio_oe >> PIN) & 1
        out = (m.uio_out >> PIN) & 1
        if oe and out and len(self.drove_high) < 5:
            self.drove_high.append(rig.cycle)
        low = oe and not out
        if low and self.t_low is None:
            self.t_low = rig.cycle
            if self.drive == 0 and len(self.collisions) < 5:
                self.collisions.append(rig.cycle)
        elif not low:
            self.t_low = None
        super().__call__(rig)

    def err(self, msg):
        self.errors.append("%s (cycle %d)" % (msg, self.rig.cycle))

    def set(self, v):
        self.rig.set_ext(PIN, v)
        self.drive = v

    # timing choices of the host
    def low_time(self, bit):
        if not self.jitter:
            return (2.0 if bit else 20.0) * self.T
        return self.rng.uniform(*((1.5, 2.5) if bit else (16.0, 20.0))) * self.T

    def period(self):
        return (BIT + (self.rng.uniform(0, 3) if self.jitter else 0.0)) * self.T

    def gap(self):
        if not self.jitter:
            return 2 * self.T
        return self.rng.choice((0.0, self.rng.uniform(0, 4))) * self.T

    def us(self, x):
        return x * self.clk_hz / 1e6

    # bits
    def send_bit(self, t, bit):
        c = yield ("t", int(round(t)))
        if self.rig.level(PIN) == 0:
            self.err("the line is low when the host starts a bit")
            c = yield ("lv", 1, c + 400 * self.T)
            if c is None:
                self.err("the line stays low")
                raise Abort
        self.set(0)
        yield ("t", int(round(c + self.low_time(bit))))
        self.set(1)
        return c

    def host_frame(self, value, nbits, t0, bad):
        data = [(value >> i) & 1 for i in reversed(range(nbits))]
        bits = [0] + data + [parity(value) ^ (1 if bad else 0)]
        t = t0
        for b in bits:
            fall = yield from self.send_bit(t, b)
            t = fall + self.period()
        a = yield ("lv", 0, fall + 400 * self.T)
        if a is None:
            self.err("no acknowledge from the target")
            raise Abort
        r = yield ("lv", 1, a + 200 * self.T)
        if r is None:
            self.err("the target holds the line low after its acknowledge")
            raise Abort
        self.log.append(("ack", a, r, fall))
        return (r - a) < THRESH * self.T, a

    def frame(self, value, nbits, bad, what):
        tries = 0
        while True:
            ack, a = yield from self.host_frame(value, nbits, self.next_t, bad)
            self.next_t = a + (BIT * self.T) + self.gap()
            if bad:
                if ack:
                    self.err("%s with a parity error was acknowledged" % what)
                    return a
                self.nacked += 1
                bad = False
                continue
            if ack:
                return a
            self.err("%s was not acknowledged" % what)
            tries += 1
            if tries > 1:
                raise Abort

    def read_byte(self, ref, nack):
        bits = []
        prev = ref
        for i in range(10):
            f = yield ("lv", 0, prev + (1000 if i == 0 else 200) * self.T)
            if f is None:
                self.err("target data frame: bit %d never came" % i)
                raise Abort
            r = yield ("lv", 1, f + 200 * self.T)
            if r is None:
                self.err("the target holds the line low")
                raise Abort
            bits.append(1 if (r - f) < THRESH * self.T else 0)
            self.log.append(("hdr", f, r, prev) if i == 0 else ("bit", f, r, prev, i))
            prev = f
        if bits[0] != 1:
            self.err("target data frame with a host header ('0')")
        v = 0
        for b in bits[1:9]:
            v = (v << 1) | b
        if parity(v) != bits[9]:
            self.err("target data frame 0x%02x with a wrong parity bit" % v)
        t = max(r, f + BIT * self.T) + (self.rng.uniform(0, 2) * self.T if self.jitter else self.T)
        a = yield from self.send_bit(t, 0 if nack else 1)
        return v, a

    def wait_sync(self, ref, what):
        f = yield ("lv", 0, ref + self.us(1000))
        if f is None:
            self.err("no synchronization frame after the %s" % what)
            raise Abort
        r = yield ("lv", 1, f + self.us(100))
        if r is None:
            self.err("the synchronization frame does not end")
            raise Abort
        self.log.append(("sync", f, r, ref))
        self.T = (r - f) / SYNC
        wait = READY_NS if (self.jitter and self.rng.random() < 0.5) else \
            (self.rng.uniform(READY_NS, 2000) if self.jitter else 2000)
        self.next_t = r + wait * self.clk_hz / 1e9

    def entry(self, good):
        c = yield ("t", int(round(self.next_t)))
        self.set(0)
        c = yield ("t", c + int(round(self.us(16))))          # K8.3
        self.set(1)
        for k in range(8):                                     # K8.4
            half = self.us(500 if (k < 4 or not good) else 250)
            c = yield ("t", c + int(round(half)))
            self.set(0)
            c = yield ("t", c + int(round(half)))
            self.set(1)
        if good:
            yield from self.wait_sync(c, "entry sequence")
        else:
            f = yield ("lv", 0, c + self.us(1000))
            if f is not None:
                self.err("the target answered a wrong entry sequence")
            self.next_t = c + self.us(200)

    def reset(self):
        c = yield ("t", int(round(self.next_t)))
        self.set(0)
        c = yield ("t", c + int(round(RESET * self.T)))
        self.set(1)
        yield from self.wait_sync(c, "communication reset")

    def command(self, it):
        kind = it[0]
        bad = it[3] if len(it) > 3 and kind == "wotf" else set()
        nack = it[3] if len(it) > 3 and kind == "rotf" else set()
        code = CMD["wotf" if kind == "partial" else kind]
        a = yield from self.frame(code, 3, 0 in bad, NAME[code])
        if kind == "srst":
            return
        n = it[2] if kind == "partial" else len(it[2])
        addr = it[1]
        for k, v in enumerate((n, addr >> 16, (addr >> 8) & 0xFF, addr & 0xFF)):
            a = yield from self.frame(v & 0xFF, 8, (k + 1) in bad, "%s byte %d" % (NAME[code], k + 1))
        if kind == "partial":
            return
        if kind == "wotf":
            for k, v in enumerate(it[2]):
                a = yield from self.frame(v, 8, (k + 5) in bad, "WOTF data byte %d" % k)
            return
        ref = a
        for k in range(n):
            v, ref = yield from self.read_byte(ref, k in nack)
            if k in nack:
                v2, ref = yield from self.read_byte(ref, False)
                if v2 != v:
                    self.err("after a NACK the target sent 0x%02x, not 0x%02x again" % (v2, v))
                v = v2
            self.reads.append(v)
        self.next_t = ref + BIT * self.T + self.gap()

    def main(self):
        self.next_t = self.us(20)
        try:
            for it in self.script:
                if it[0] == "entry":
                    yield from self.entry(it[1])
                elif it[0] == "reset":
                    yield from self.reset()
                else:
                    yield from self.command(it)
            yield ("t", int(round(self.next_t + 100 * self.T)))
        except Abort:
            pass


class Target(Proc):
    """The judge's own SWIM target, for the self-checks only. Its timing, in
    SWIM clocks, can be set to the limits of TASK.md or past them: the low
    time of a '1' and a '0', the bit period, when the ack and the header of
    a data frame start, the clock (scale x 8 MHz) and the delay of the
    synchronization frame."""

    def __init__(self, clk_hz, reads, one_low=2.0, zero_low=20.0, period=22.0, ack_at=22.0,
                 hdr_at=23.0, scale=1.0, sync_us=2.0):
        super().__init__(clk_hz)
        self.T = clk_hz / (F_SWIM * scale)
        self.reads = collections.deque(reads)
        self.out = []
        self.one_low, self.zero_low, self.period = one_low, zero_low, period
        self.ack_at, self.hdr_at, self.sync_us = ack_at, hdr_at, sync_us

    def pull(self, low):
        m = self.rig.m
        m.uio_oe = (m.uio_oe | (1 << PIN)) if low else (m.uio_oe & ~(1 << PIN))

    def main(self):
        yield from self.entry()
        c = yield ("t", self.rig.cycle + int(self.sync_us * 1e-6 * self.clk_hz))
        yield from self.sync()
        while True:
            r = yield from self.serve()
            if r == "reset":
                c = yield ("lv", 1, None)
                c = yield ("t", c + int(2e-6 * self.clk_hz))
                yield from self.sync()

    def entry(self):
        ms = self.clk_hz / 1000
        last, periods = None, []
        while True:
            yield ("lv", 0, None)
            r = yield ("lv", 1, None)
            if last is not None:
                periods.append(r - last)
            last = r
            p = periods[-8:]
            if len(p) == 8 and all(abs(x - ms) < 0.1 * ms for x in p[:4]) and \
                    all(abs(x - ms / 2) < 0.05 * ms for x in p[4:]):
                return

    def sync(self):
        c = yield ("t", self.rig.cycle)
        self.pull(1)
        yield ("t", int(round(c + SYNC * self.T)))
        self.pull(0)

    def rx(self, nbits):
        bits = []
        for _ in range(nbits + 2):
            f = yield ("lv", 0, None)
            yield ("t", int(round(f + THRESH * self.T)))
            b = self.rig.level(PIN)
            if b == 0:
                r = yield ("lv", 1, int(round(f + 64 * self.T)))
                if r is None:
                    return "reset"
            bits.append(b)
        v = 0
        for b in bits[1:-1]:
            v = (v << 1) | b
        return v, parity(v) == bits[-1], f

    def send(self, t, bit):
        c = yield ("t", int(round(t)))
        if self.rig.level(PIN) == 0:
            c = yield ("lv", 1, None)
        self.pull(1)
        yield ("t", int(round(c + (self.one_low if bit else self.zero_low) * self.T)))
        self.pull(0)
        return c

    def ack(self, pfall, ok):
        return (yield from self.send(pfall + self.ack_at * self.T, 1 if ok else 0))

    def tx(self, v, ref):
        bits = [1] + [(v >> i) & 1 for i in reversed(range(8))] + [parity(v)]
        t = ref + self.hdr_at * self.T
        for b in bits:
            f = yield from self.send(t, b)
            t = f + self.period * self.T
        a = yield ("lv", 0, int(round(f + 200 * self.T)))
        if a is None:
            return True, f
        yield ("t", int(round(a + THRESH * self.T)))
        ok = self.rig.level(PIN)
        if not ok:
            yield ("lv", 1, None)
        return bool(ok), a

    def serve(self):
        r = yield from self.rx(3)
        if r == "reset":
            return r
        cmd, ok, pf = r
        yield from self.ack(pf, ok)
        if not ok:
            return
        self.out.append(cmd)
        if cmd == 0:
            return
        vals = []
        need = 4
        while len(vals) < need:
            r = yield from self.rx(8)
            if r == "reset":
                return r
            v, ok, pf = r
            a = yield from self.ack(pf, ok)
            if ok:
                vals.append(v)
                self.out.append(v)
                if cmd == 2 and len(vals) == 4:
                    need = 4 + vals[0]
        if cmd == 1:
            ref = a
            for _ in range(vals[0]):
                v = self.reads.popleft()
                while True:
                    ok, ref = yield from self.tx(v, ref)
                    if ok:
                        break


class _M:
    """The part of the machine a line model reads: the core's drive of uio."""
    uio_oe = 0
    uio_out = 0


class ModelRig:
    """A rig with no core: the judge's Target pulls the line through m.uio_oe
    (open drain), the Host through set_ext; the line is the wired AND."""

    def __init__(self, clk_hz):
        self.clk_hz = clk_hz
        self.m = _M()
        self.ext = 1
        self.cycle = 0
        self.models = []
        self.trace = [(0, 1)]

    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def level(self, pin):
        return self.ext & (0 if (self.m.uio_oe >> PIN) & 1 else 1)

    def set_ext(self, pin, v):
        self.ext = 1 if v else 0

    def add(self, f):
        self.models.append(f)

    def run(self, cycles=None, until=None, limit=None):
        end = self.cycle + int(limit if until else cycles)
        while self.cycle < end:
            if until and until(self):
                return True
            for f in self.models:
                f(self)
            self.cycle += 1
            v = self.level(PIN)
            if v != self.trace[-1][1]:
                self.trace.append((self.cycle, v))
        return bool(until and until(self))

    def edges(self, pin):
        return list(self.trace)

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


# ---------------------------------------------------------------- checks

def sigrok(vcd, ann=None):
    """sigrok's swim decoder on a recording, through a .sr session file."""
    sr = str(vcd)[:-4] + ".sr"
    env = dict(os.environ, SIGROKDECODE_DIR=pj.DECODERS)
    p = subprocess.run(["sigrok-cli", "-i", str(vcd), "-o", sr], capture_output=True, text=True,
                       env=env, timeout=300)
    if p.returncode != 0:
        raise pj.SigrokError("vcd -> sr: %s" % p.stderr[-2000:])
    return pj.decode(sr, ["swim:swim=swim"], ann=ann)


def decoded(vcd):
    """(items, problems, entries, syncs): the protocol row as 'WOTF', 'N 03',
    'A 007f80', 'W 12', 'R 34', 'SRST'; NACK and unknown-command
    annotations; how many enter sequences and synchronization frames."""
    anns = sigrok(vcd)
    reads = {round(a.start) for a in sigrok(vcd, "swim=data-read")}
    items, problems, entries, syncs = [], [], 0, 0
    for a in anns:
        if a.row == "Framing" and a.text == "nack":
            problems.append(a)
        if a.row != "Protocol":
            continue
        t = a.text
        if t in SIGROK_CMD:
            items.append(SIGROK_CMD[t])
        elif t.startswith("byte count 0x"):
            items.append("N " + t[-2:])
        elif t.startswith("address 0x"):
            items.append("A " + t[-6:])
        elif t.startswith("0x") and len(t) == 4:
            items.append(("R " if round(a.start) in reads else "W ") + t[2:])
        elif t == "enter sequence":
            entries += 1
        elif t == "synchronization frame":
            syncs += 1
        else:
            problems.append(a)
    return items, problems, entries, syncs


def timing_problems(host):
    """What the decoder does not check, from the host's log (cycles)."""
    out = list(host.errors)
    if host.collisions:
        out.append("the target starts pulling the line low while the host holds it low, at cycles %s"
                   % host.collisions)
    if host.drove_high:
        out.append("the target drives the line high (it must be open drain), at cycles %s" % host.drove_high)
    T = None
    ns = 1e9 / host.clk_hz
    nominal = host.clk_hz / F_SWIM
    for e in host.log:
        kind, f, r = e[0], e[1], e[2]
        if kind == "sync":
            T = (r - f) / SYNC
            if abs(T / nominal - 1) > F_TOL:
                out.append("sync at cycle %d: %d cycles low, a SWIM clock of %.2f MHz (8 MHz +-3%%)"
                           % (f, r - f, host.clk_hz / T / 1e6))
            if not 0 < (f - e[3]) * ns <= SYNC_DELAY_NS:
                out.append("sync at cycle %d starts %.1f us after the entry or reset (0 to 50 us)"
                           % (f, (f - e[3]) * ns / 1000))
            continue
        if T is None:
            out.append("target bit at cycle %d before any synchronization frame" % f)
            continue
        low = (r - f) / T
        if not (TB1[0] <= low <= TB1[1] or TB0[0] <= low <= TB0[1]):
            out.append("%s at cycle %d: low for %.2f SWIM clocks ('1': 1.5 to 2.5, '0': 16 to 20.5)"
                       % (kind, f, low))
        d = (f - e[3]) / T
        if kind in ("ack", "hdr") and not RESP[0] <= d <= RESP[1]:
            out.append("%s at cycle %d: %.1f SWIM clocks after the bit before (21 to 66)" % (kind, f, d))
        if kind == "bit" and not PERIOD[0] <= d <= PERIOD[1]:
            out.append("target bit %d at cycle %d: %.1f SWIM clocks after the bit before (21 to 23)"
                       % (e[4], f, d))
    if not any(e[0] == "sync" for e in host.log):
        out.append("no synchronization frame")
    return out


# ---------------------------------------------------------------- runs

_RUNS = {}


def run_fw(script, clk_hz, path=None, seed=1, jitter=True):
    key = (repr(script), clk_hz, path, seed, jitter)
    if path is None and key in _RUNS:
        return _RUNS[key]
    rig = pj.Rig(path or fw(), clk_hz)
    rig.send(reads_of(script))
    host = Host(script, clk_hz, seed=seed, jitter=jitter)
    rig.add(host)
    limit = script_cycles(script, clk_hz)
    if not rig.run(until=lambda r: host.done, limit=limit):
        host.errors.append("the session did not finish in %d cycles" % limit)
    rig.run(cycles=int(200 * clk_hz / F_SWIM))
    if path is None:
        _RUNS[key] = (rig, host)
    return rig, host


def run_model(script, clk_hz, seed=1, jitter=True, **target):
    rig = ModelRig(clk_hz)
    tgt = Target(clk_hz, reads_of(script), **target)
    host = Host(script, clk_hz, seed=seed, jitter=jitter)
    rig.add(host)
    rig.add(tgt)
    rig.run(until=lambda r: host.done, limit=script_cycles(script, clk_hz))
    rig.run(cycles=int(200 * clk_hz / F_SWIM))
    return rig, host, tgt


def judge_decode(rig, script, tmp, name, nacks=0):
    """Assert sigrok reads the script from the recording."""
    items, problems, entries, syncs = decoded(rig.vcd(os.path.join(str(tmp), name + ".vcd"),
                                                       {"swim": PIN}, res_ns=10))
    want = expected_anns(script)
    assert len(problems) == nacks and all(a.text == "nack" for a in problems), \
        "sigrok: %d NACK/unknown annotations, expected %d: %s" % (len(problems), nacks, problems[:5])
    assert entries == sum(1 for it in script if it[0] == "entry" and it[1]), \
        "sigrok saw %d enter sequences" % entries
    assert items == want, "sigrok read\n %s\nexpected\n %s" % (items, want)


# targets just inside the limits of TASK.md (SWIM clocks)
LIMITS = ({"one_low": 1.55, "zero_low": 16.1, "period": 21.1, "ack_at": 21.2, "hdr_at": 21.2,
           "scale": 0.975},
          {"one_low": 2.45, "zero_low": 20.4, "period": 22.9, "ack_at": 65.5, "hdr_at": 65.5,
           "scale": 1.025, "sync_us": 49.0})


def fw():
    """The firmware's path; a clear failure while it does not exist."""
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist (set KEYER_FW_DIR to the folder of the hand-in)" % path)
    return path


def first_read_bit(host):
    """(fall, rise) of the first data bit (b7) of the first byte the target sent."""
    return next((e[1], e[2]) for e in host.log if e[0] == "bit" and e[4] == 1)


def flip(edges, bit, T):
    """A copy of the line where one target data bit has the other value."""
    f, r = bit
    if (r - f) < THRESH * T:
        return pj.invert(edges, r, int(f + 17 * T))      # '1' -> low for 17 clocks
    return pj.invert(edges, int(f + 3 * T), r)           # '0' -> low for 3 clocks


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_swim_fits(clk_hz):
    _, _, words = pj.assemble(fw(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw(), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_swim_decodes(clk_hz, tmp_path):
    script = messages()
    rig, host = run_fw(script, clk_hz)
    assert not host.errors, host.errors[:5]
    judge_decode(rig, script, tmp_path, "fw")
    assert host.reads == list(reads_of(script)), "the host read %s" % bytes(host.reads).hex()
    assert rig.out[0] == outbox_of(script), "outbox %s, expected %s" % (rig.out[0], outbox_of(script))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_swim_timing(clk_hz):
    _, host = run_fw(messages(), clk_hz)
    probs = timing_problems(host)
    assert not probs, "\n".join(probs[:10])


@pj.need_sigrok()
def test_swim_protocol(tmp_path):
    """UM0470 rules the decoder does not check: the 1 kHz / 2 kHz ratio of the
    entry sequence, NACK of a parity error, a read byte sent again after the
    host's NACK, the communication reset."""
    script = protocol_script()
    rig, host = run_fw(script, pj.CLOCKS[0])
    probs = timing_problems(host)
    assert not probs, "\n".join(probs[:10])
    want = sum(len(it[3]) for it in script if it[0] == "wotf")
    assert host.nacked == want, "%d parity errors NACKed of %d" % (host.nacked, want)
    assert rig.out[0] == outbox_of(script), "outbox %s, expected %s" % (rig.out[0], outbox_of(script))
    judge_decode(rig, script, tmp_path, "proto", nacks=nacks_of(script))


@pj.need_sigrok()
def test_swim_broken(tmp_path):
    script = messages()
    rig, host = run_fw(script, pj.CLOCKS[0])
    T = pj.CLOCKS[0] / F_SWIM
    broken = flip(rig.edges(PIN), first_read_bit(host), T)
    items, _, _, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"swim": PIN}, edges={"swim": broken}, res_ns=10))
    assert items != expected_anns(script)


@pj.need_sigrok()
def test_swim_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    script = messages()
    rig, host, tgt = run_model(script, clk)
    assert not timing_problems(host), timing_problems(host)[:5]
    assert tgt.out == outbox_of(script) and host.reads == list(reads_of(script))
    judge_decode(rig, script, tmp_path, "m")
    broken = flip(rig.edges(PIN), first_read_bit(host), clk / F_SWIM)
    items, _, _, _ = decoded(rig.vcd(tmp_path / "mb.vcd", {"swim": PIN}, edges={"swim": broken}, res_ns=10))
    assert items != expected_anns(script)
    # the protocol script on the model target
    pscript = protocol_script()
    rig, host, tgt = run_model(pscript, clk)
    assert not timing_problems(host), timing_problems(host)[:5]
    assert tgt.out == outbox_of(pscript)
    judge_decode(rig, pscript, tmp_path, "mp", nacks=nacks_of(pscript))
    # a target at the limits of TASK.md passes; one past a limit fails
    for kw in LIMITS:
        rig, host, _ = run_model(script, clk, **kw)
        assert not timing_problems(host), (kw, timing_problems(host)[:3])
        judge_decode(rig, script, tmp_path, "lim", 0)
    for kw in ({"one_low": 3.0}, {"zero_low": 21.5, "period": 23.0}, {"period": 24.0},
               {"ack_at": 19.0}, {"hdr_at": 70.0}, {"scale": 0.96}, {"sync_us": 60.0}):
        _, host, _ = run_model(script[:4], clk, **kw)
        assert timing_problems(host), kw


@pj.need_sigrok()
def test_swim_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    script = messages()
    rig, host = run_fw(script, pj.CLOCKS[0], str(null))
    assert host.errors
    items, _, _, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"swim": PIN}, res_ns=10))
    assert items != expected_anns(script)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py): the entry sequence, one WOTF and
    one ROTF. The host is a line model, so the bench (which cannot run one)
    stops on this case."""
    clk = clk_hz
    script = [("entry", True), ("wotf", 0x007F80, b"\xa0"), ("rotf", 0x00505A, b"\x3c\xc5")]
    host = Host(script, clk, jitter=False)
    want = expected_anns(script)

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            items, problems, entries, _ = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"swim": PIN},
                                                          res_ns=10))
        assert not problems, problems[:5]
        assert entries == 1, "sigrok saw %d enter sequences" % entries
        assert items == want, "sigrok read %s, expected %s" % (items, want)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(reads_of(script)), models=[host],
                cycles=script_cycles(script, clk), pins={"swim": PIN}, check=check)


@pj.need_sigrok()
def test_swim_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


@pj.need_sigrok()
def test_swim_selfcheck_rtl_case():
    """rtl_case's host, cycle budget and check on the judge's own target."""
    case = rtl_case(RTL_CLK_HZ)
    rig = ModelRig(case["clk_hz"])
    rig.add(case["models"][0])
    rig.add(Target(case["clk_hz"], bytes(case["inbox"])))
    rig.run(cycles=case["cycles"])
    assert case["models"][0].done, "the session did not finish in %d cycles" % case["cycles"]
    case["check"](rig)
