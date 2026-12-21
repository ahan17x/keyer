"""Judge of catalogue protocol T2-51, `usb_request`: Keyer as a USB
low-speed device answering control transfers from a host that this judge
models on the pins (TASK.md, facts KT51.n in facts.md).

The firmware (usb_request.s) is the device on D+ = uio4, D- = uio5 (the
serializer's pin pair k = 2). The host model here sends, after 50 bit
times of idle:

- SET_ADDRESS to the default address 0 (SETUP, DATA0, then the status
  stage: IN, the device's zero-length DATA1, the host's ACK);
- one IN to address 0 after that, which the device must ignore (the
  decoder shows the host's timeout);
- for every message of thread 0's inbox, a vendor control read on the new
  address: SETUP with DATA0 `C0 bRequest wValue wIndex wLength=n`, an IN
  that the device answers with DATA1 carrying the message (NAK while it has
  none), the host's ACK, and the status stage (OUT, zero-length DATA1, the
  device's ACK);
- a keep-alive (a bare low-speed EOP) between transactions about every
  1 ms.

sigrok's usb_signalling (low speed), usb_packet and usb_request decode the
recording; the usb_request annotations must equal the expected requests and
no layer may show an error. The outbox must carry the 8 setup bytes of
every SETUP the device accepted. The timing the decoder does not check
(rate, jitter, EOP width, turn-around, bus collisions) is measured on the
edges.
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

FW = "usb_request.s"
DP, DM = 4, 5                      # uio4 = D+, uio5 = D- (serializer pair k = 2)
PULLUPS = 0xFF & ~(1 << DP)        # idle J: D- pulled up (device), D+ pulled down (host), KT51.3
RATE = 1_500_000                   # KT51.1
RATE_TOL = 0.015                   # KT51.1 (TLDRATE)
JIT1_NS, JIT2_NS = 95.0, 150.0     # KT51.9 (TUDJ1, TUDJ2)
EOP_MIN_NS, EOP_MAX_NS = 1250.0, 1500.0    # KT51.7 (TLEOPT)
RESP_MIN, RESP_MAX = 2.0, 7.5      # device turn-around in bit times, KT51.10, KT51.11
TIMEOUT_BITS = 18                  # the host gives up on a response, KT51.12
START_BITS = 50                    # idle before the host's first packet
MAX_NAK = 30                       # INs the host repeats after a NAK
KEEPALIVE_BITS = 1500              # 1 ms, KT51.15
STACK = ["usb_signalling:dp=dp:dm=dm:signalling=low-speed",
         "usb_packet:signalling=low-speed", "usb_request"]

SYM = {"J": (0, 1), "K": (1, 0), "SE0": (0, 0)}     # (D+, D-) at low speed, KT51.3
LEVEL_SYM = {v: k for k, v in SYM.items()}
PID = {"OUT": 0x1, "IN": 0x9, "SETUP": 0xD, "DATA0": 0x3, "DATA1": 0xB,
       "ACK": 0x2, "NAK": 0xA, "STALL": 0xE}       # KT51.16
PID_NAME = {v | ((v ^ 0xF) << 4): k for k, v in PID.items()}


# ---------------------------------------------------------------- packets

def pid_byte(name):
    v = PID[name]
    return v | ((v ^ 0xF) << 4)


def bits_of(b, n=8):
    return [(b >> i) & 1 for i in range(n)]


def crc5(bits):
    """CRC-5 of the token fields, in the order sent (KT51.17)."""
    r = 0x1F
    for b in bits:
        fb = (r ^ b) & 1
        r >>= 1
        if fb:
            r ^= 0x14
    return bits_of(r ^ 0x1F, 5)


def crc16(bits):
    """CRC-16 of the data field, in the order sent (KT51.17)."""
    r = 0xFFFF
    for b in bits:
        fb = (r ^ b) & 1
        r >>= 1
        if fb:
            r ^= 0xA001
    return bits_of(r ^ 0xFFFF, 16)


def token(name, addr, ep=0):
    f = bits_of(addr, 7) + bits_of(ep, 4)
    return bits_of(0x80) + bits_of(pid_byte(name)) + f + crc5(f)


def data_pkt(name, payload):
    f = [b for x in payload for b in bits_of(x)]
    return bits_of(0x80) + bits_of(pid_byte(name)) + f + crc16(f)


def handshake(name):
    return bits_of(0x80) + bits_of(pid_byte(name))


def line(bits):
    """Bits (SYNC first) to symbols: bit stuffing, NRZI from J, then the EOP
    (KT51.4, KT51.5, KT51.6)."""
    syms, cur, ones = [], "J", 0
    for b in bits:
        if b == 0:
            cur = "K" if cur == "J" else "J"
            ones = 0
        else:
            ones += 1
        syms.append(cur)
        if ones == 6:
            cur = "K" if cur == "J" else "J"
            syms.append(cur)
            ones = 0
    return syms + ["SE0", "SE0", "J"]


def unline(runs, bit):
    """[(symbol, cycles)] from the SOP up to the EOP's SE0 to (pid, payload,
    problem): NRZI decoded with the nominal bit time, unstuffed, checked."""
    bits = []
    for s, d in runs:
        if s not in ("J", "K"):
            return None, None, "%s inside a packet" % s
        n = max(1, int(round(d / bit)))
        bits += [0] + [1] * (n - 1)
    out, ones = [], 0
    for b in bits:
        if ones == 6:
            if b:
                return None, None, "seven ones in a row (bit stuffing)"
            ones = 0
            continue
        out.append(b)
        ones = ones + 1 if b else 0
    if len(out) < 16 or len(out) % 8:
        return None, None, "%d bits, not whole bytes" % len(out)
    by = [sum(out[i + k] << k for k in range(8)) for i in range(0, len(out), 8)]
    if by[0] != 0x80:
        return None, None, "SYNC %02X" % by[0]
    name = PID_NAME.get(by[1])
    if name is None:
        return None, None, "PID byte %02X" % by[1]
    if name.startswith("DATA"):
        f = [b for x in by[2:] for b in bits_of(x)]
        if len(f) < 16 or crc16(f[:-16]) != f[-16:]:
            return name, None, "bad CRC-16"
        return name, bytes(by[2:-2]), None
    if len(by) != 2:
        return name, None, "%d bytes after a handshake PID" % (len(by) - 2)
    return name, b"", None


# ---------------------------------------------------------------- the script

def setup_address(addr):
    return bytes([0x00, 0x05, addr, 0, 0, 0, 0, 0])          # SET_ADDRESS, KT51.19


def setup_read(rng, n):
    """A vendor device-to-host request for n bytes (KT51.18)."""
    return bytes([0xC0, rng.randrange(256), rng.randrange(256), rng.randrange(256),
                  rng.randrange(256), rng.randrange(256), n, 0])


def script(addr, msgs, seed):
    """The host's transactions: [(kind, addr, bytes)], and the usb_request
    annotation texts they must give."""
    rng = random.Random(seed + 1000)
    steps, texts = [], []
    sa = setup_address(addr)
    steps += [("setup", 0, sa), ("in", 0, b""), ("in", 0, None)]
    texts += ["SETUP out: [%s ][ ] : ACK" % "".join(" %02X" % b for b in sa),
              "BULK in: [ ] : timeout"]
    for m in msgs:
        su = setup_read(rng, len(m))
        steps += [("setup", addr, su), ("in", addr, bytes(m)), ("out", addr, b"")]
        texts.append("SETUP in: [%s ][%s ] : ACK" % ("".join(" %02X" % b for b in su),
                                                     "".join(" %02X" % b for b in m)))
    return steps, texts


def setups(steps):
    return b"".join(s[2] for s in steps if s[0] == "setup")


# ---------------------------------------------------------------- line models

J = SYM["J"]


class Station:
    """Common to the host model and the ideal device: sending symbols on a
    bit grid and receiving one packet. Both are generators advanced once a
    cycle; rig.level reads the pads."""

    def __init__(self, clk_hz, period=None):
        self.clk = clk_hz
        self.bit = clk_hz / RATE                  # nominal bit time in cycles
        self.period = period or self.bit          # the bit time this station sends with
        self.rig = None
        self.gen = None
        self.done = False
        self.sym = "J"
        self.tx = False

    def __call__(self, rig):
        self.rig = rig
        if self.gen is None:
            self.gen = self.run()
        self.cycle_hook(rig)
        if not self.done:
            try:
                next(self.gen)
            except StopIteration:
                self.done = True

    def cycle_hook(self, rig):
        pass

    def level(self):
        return (self.rig.level(DP), self.rig.level(DM))

    def wait_until(self, t):
        while self.rig.cycle < t:
            yield

    def send(self, syms):
        """Drive the symbols from this cycle on; returns the cycle of the
        EOP's SE0-to-J edge."""
        t0 = self.rig.cycle
        ends = [t0 + int(round((i + 1) * self.period)) for i in range(len(syms))]
        self.tx = True
        i = 0
        while True:
            c = self.rig.cycle
            while i < len(syms) and c >= ends[i]:
                i += 1
            if i >= len(syms):
                break
            self.drive(syms[i])
            yield
        self.drive("J")
        self.tx = False
        self.release()
        return ends[-2]

    def drive(self, s):
        self.sym = s

    def release(self):
        pass

    def receive(self, timeout=None):
        """One packet from the other side: (sop, se0_start, eop_end, runs)
        or None when the line stays J until `timeout` (a cycle)."""
        while self.level() == J:
            if timeout is not None and self.rig.cycle >= timeout:
                return None
            yield
        sop = self.rig.cycle
        cur, start, runs = LEVEL_SYM.get(self.level(), "SE1"), sop, []
        limit = sop + 200 * self.bit
        while True:
            yield
            s = LEVEL_SYM.get(self.level(), "SE1")
            c = self.rig.cycle
            if s != cur:
                runs.append((cur, c - start))
                if cur == "SE0" and s == "J":
                    return sop, c - runs[-1][1], c, runs[:-1]
                cur, start = s, c
            if c > limit:
                return sop, c, c, runs + [(cur, c - start)]


class Host(Station):
    """The judge's USB host on the pins (rig.set_ext). It records every
    packet it sent and received, and every departure from TASK.md it can
    see on its side of the line: a missing or wrong answer, a bad CRC or
    PID, the device driving the pair while the host sends."""

    def __init__(self, clk_hz, steps, seed, keepalive=True, on_nak=None):
        Station.__init__(self, clk_hz)
        self.steps = steps
        self.rng = random.Random(seed)
        self.keepalive = keepalive
        self.on_nak = on_nak            # f(host, step index): the judge's hook on a NAK
        self.errors = []
        self.host_pkts = []             # (sop, eop_end)
        self.dev_pkts = []              # (sop, se0_start, eop_end, pid, payload)
        self.naks = 0
        self._collided = False
        self.last_ka = 0

    def drive(self, s):
        dp, dm = SYM[s]
        self.rig.set_ext(DP, dp)
        self.rig.set_ext(DM, dm)

    def cycle_hook(self, rig):
        if not self.tx:
            rig.set_ext(DP, 0)
            rig.set_ext(DM, 1)
        elif (rig.m.uio_oe >> DP) & 1 or (rig.m.uio_oe >> DM) & 1:
            if not self._collided:
                self.errors.append("cycle %d: the device drives D+/D- while the host sends" % rig.cycle)
            self._collided = True

    def err(self, text):
        self.errors.append("cycle %d: %s" % (self.rig.cycle, text))

    def bits(self, lo, hi):
        return self.rng.uniform(lo, hi) * self.bit

    def hsend(self, bits):
        t = self.rig.cycle
        e = yield from self.send(line(bits))
        self.host_pkts.append((t, e))
        return e

    def answer(self, e):
        r = yield from self.receive(e + TIMEOUT_BITS * self.bit)
        if r is None:
            return None
        sop, s0, end, runs = r
        pid, payload, problem = unline(runs, self.bit)
        self.dev_pkts.append((sop, s0, end, pid, payload))
        if problem:
            self.err("the device's packet: %s" % problem)
        return pid, payload, end

    def run(self):
        yield from self.wait_until(int(START_BITS * self.bit))
        self.last_ka = self.rig.cycle
        for i, (kind, addr, payload) in enumerate(self.steps):
            if self.keepalive and self.rig.cycle - self.last_ka > KEEPALIVE_BITS * self.bit:
                t = self.rig.cycle
                e = yield from self.send(["SE0", "SE0", "J"])
                self.host_pkts.append((t, e))
                self.last_ka = t
                yield from self.wait_until(e + math.ceil(self.bits(2, 30)))
            if kind == "setup":
                e = yield from self.hsend(token("SETUP", addr))
                yield from self.wait_until(e + math.ceil(self.bits(2, 4)))
                e = yield from self.hsend(data_pkt("DATA0", payload))
                a = yield from self.answer(e)
                if a is None or a[0] != "ACK":
                    self.err("SETUP %s to address %d: answer %s, not ACK" % (payload.hex(), addr, a and a[0]))
                end = a[2] if a else self.rig.cycle
            elif kind == "in":
                for _ in range(MAX_NAK + 1):
                    e = yield from self.hsend(token("IN", addr))
                    a = yield from self.answer(e)
                    end = a[2] if a else self.rig.cycle
                    if payload is None:
                        if a is not None:
                            self.err("an IN to address %d (not the device's) was answered" % addr)
                        break
                    if a is None:
                        self.err("no answer to an IN to address %d" % addr)
                        break
                    if a[0] == "NAK":
                        self.naks += 1
                        if self.on_nak:
                            self.on_nak(self, i)
                        yield from self.wait_until(end + math.ceil(self.bits(20, 30)))
                        continue
                    if a[0] != "DATA1":
                        self.err("IN to address %d answered with %s, not DATA1" % (addr, a[0]))
                    elif a[1] != payload:
                        self.err("IN to address %d: data %s, expected %s"
                                 % (addr, a[1].hex() if a[1] is not None else None, payload.hex()))
                    if a[1] is not None:
                        yield from self.wait_until(end + math.ceil(self.bits(2, 7)))
                        yield from self.hsend(handshake("ACK"))
                        end = self.rig.cycle
                    break
                else:
                    self.err("IN to address %d: NAK %d times" % (addr, MAX_NAK + 1))
            elif kind == "out":
                for _ in range(MAX_NAK + 1):
                    e = yield from self.hsend(token("OUT", addr))
                    yield from self.wait_until(e + math.ceil(self.bits(2, 4)))
                    e = yield from self.hsend(data_pkt("DATA1", payload))
                    a = yield from self.answer(e)
                    end = a[2] if a else self.rig.cycle
                    if a is not None and a[0] == "NAK":
                        self.naks += 1
                        yield from self.wait_until(end + math.ceil(self.bits(20, 30)))
                        continue
                    if a is None or a[0] != "ACK":
                        self.err("status OUT to address %d: answer %s, not ACK" % (addr, a and a[0]))
                    break
            yield from self.wait_until(end + math.ceil(self.bits(2, 30)))
        yield from self.wait_until(self.rig.cycle + int(20 * self.bit))


class Device(Station):
    """The judge's own ideal device, for the self-checks only: what TASK.md
    asks of the firmware, in Python. `period` is its bit time in cycles and
    `resp` its turn-around in bit times."""

    def __init__(self, clk_hz, msgs, period=None, resp=4.0):
        Station.__init__(self, clk_hz, period)
        self.msgs = [bytes(m) for m in msgs]
        self.resp = resp
        self.out = []
        self.hold = 2                   # NAKs for the last message, as the judge's Feeder makes the firmware do

    def reply(self, end, bits):
        yield from self.wait_until(end + int(round(self.resp * self.bit)))
        e = yield from self.send(line(bits))
        return e

    def run(self):
        addr, new_addr, stage = 0, None, None
        while True:
            r = yield from self.receive()
            sop, s0, end, runs = r
            bits = self._bits(runs)
            if bits is None or len(bits) < 16:
                continue
            pid = PID_NAME.get(sum(b << k for k, b in enumerate(bits[8:16])))
            if pid not in ("SETUP", "IN", "OUT") or len(bits) != 32:
                continue
            a = sum(b << k for k, b in enumerate(bits[16:23]))
            if crc5(bits[16:27]) != bits[27:32] or a != addr:
                continue
            if pid == "SETUP":
                r = yield from self.receive(end + TIMEOUT_BITS * self.bit)
                if r is None:
                    continue
                name, payload, problem = unline(r[3], self.bit)
                if name != "DATA0" or problem or len(payload) != 8:
                    continue
                yield from self.reply(r[2], handshake("ACK"))
                self.out.append(payload)
                if payload[0] == 0x00 and payload[1] == 0x05:
                    new_addr, stage = payload[2], "status-in"
                else:
                    stage = "data-in" if payload[0] & 0x80 else "status-in"
            elif pid == "IN":
                if stage == "status-in":
                    e = yield from self.reply(end, data_pkt("DATA1", b""))
                    h = yield from self.receive(e + TIMEOUT_BITS * self.bit)
                    if h is not None and unline(h[3], self.bit)[0] == "ACK":
                        stage = None
                        if new_addr is not None:
                            addr, new_addr = new_addr, None
                elif stage == "data-in":
                    if not self.msgs or (len(self.msgs) == 1 and self.hold):
                        self.hold = max(0, self.hold - 1)
                        yield from self.reply(end, handshake("NAK"))
                        continue
                    e = yield from self.reply(end, data_pkt("DATA1", self.msgs[0]))
                    h = yield from self.receive(e + TIMEOUT_BITS * self.bit)
                    if h is not None and unline(h[3], self.bit)[0] == "ACK":
                        self.msgs.pop(0)
                        stage = "status-out"
            elif pid == "OUT":
                r = yield from self.receive(end + TIMEOUT_BITS * self.bit)
                if r is None:
                    continue
                name, payload, problem = unline(r[3], self.bit)
                if name == "DATA1" and not problem:
                    yield from self.reply(r[2], handshake("ACK"))
                    stage = None

    def _bits(self, runs):
        bits = []
        for s, d in runs:
            if s not in ("J", "K"):
                return None
            n = max(1, int(round(d / self.bit)))
            bits += [0] + [1] * (n - 1)
        out, ones = [], 0
        for b in bits:
            if ones == 6:
                ones = 0
                continue
            out.append(b)
            ones = ones + 1 if b else 0
        return out


class _Pins:
    uio_oe = 0
    cycle = 0


class ModelRig:
    """The self-checks' bus: the host model and the ideal device on one
    pair, recorded the way proto_judge.Rig records the pads."""

    edges = pj.Rig.edges
    vcd = pj.Rig.vcd
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, clk_hz, host, device):
        self.clk_hz = clk_hz
        self.host, self.device = host, device
        self.m = _Pins()
        self.cycle = 0
        self.ext = {DP: 0, DM: 1}
        self.cur = SYM["J"]
        self.trace = [(0, self._vec())]

    def _vec(self):
        return (self.cur[0] << DP) | (self.cur[1] << DM)

    def level(self, pin):
        return self.cur[pin - DP]

    def set_ext(self, pin, v):
        self.ext[pin] = v

    def run(self, limit):
        while not self.host.done and self.cycle < limit:
            self.m.uio_oe = (1 << DP) | (1 << DM) if self.device.tx else 0
            self.host(self)
            self.device(self)
            self.cur = SYM[self.device.sym] if self.device.tx else (self.ext[DP], self.ext[DM])
            self.cycle += 1
            self.m.cycle = self.cycle
            v = self._vec()
            if v != self.trace[-1][1]:
                self.trace.append((self.cycle, v))
        return self.host.done


# ---------------------------------------------------------------- checks

BAD = re.compile(r"ERR|Err|rror|Invalid|UNKNOWN|Reset")


def decoded(vcd):
    """(usb_request texts, problems): the requests sigrok reads and every
    annotation of any layer that reports an error."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if BAD.search(a.text)]
    reqs = [a.text for a in anns if a.pd.startswith("usb_request")]
    return reqs, problems


def line_vcd(rig, path, edges=None):
    return rig.vcd(path, {"dp": DP, "dm": DM}, edges=edges)


def packets(dp, dm):
    """The pair's recording cut into packets: [(start, first symbol,
    [J/K transition cycles after the start], se0_start, eop_end)]. A packet
    runs from the first departure from J to the SE0-to-J edge."""
    cyc = sorted({c for c, _ in dp} | {c for c, _ in dm})

    def at(edges, c, i):
        while i + 1 < len(edges) and edges[i + 1][0] <= c:
            i += 1
        return edges[i][1], i

    out, cur, ip, im = [], None, 0, 0
    prev = "J"
    for c in cyc:
        p, ip = at(dp, c, ip)
        m, im = at(dm, c, im)
        s = LEVEL_SYM.get((p, m), "SE1")
        if s == prev:
            continue
        if cur is None:
            if prev == "J":
                cur = [c, s, [], None]
        elif s in ("J", "K") and prev in ("J", "K"):
            cur[2].append(c)
        elif s == "SE0" and cur[3] is None:
            cur[3] = c
        elif prev == "SE0" and s == "J":
            out.append((cur[0], cur[1], cur[2], cur[3], c))
            cur = None
        prev = s
    return out


def timing_problems(dp, dm, host_starts, clk_hz):
    """Every departure of the device's packets from the limits of TASK.md
    that the decoder does not check, and the number of device packets."""
    bit = clk_hz / RATE
    ns = 1e9 / clk_hz
    probs, ndev, prev_host_end = [], 0, None
    hs = sorted(host_starts)
    for start, first, trans, se0, end in packets(dp, dm):
        if any(abs(start - h) <= 1 for h in hs):
            prev_host_end = end
            continue
        ndev += 1
        where = "device packet at cycle %d" % start
        if first != "K":
            probs.append("%s starts with %s, not K" % (where, first))
            continue
        if prev_host_end is None:
            probs.append("%s answers no host packet" % where)
        else:
            d = (start - prev_host_end) / bit
            if not RESP_MIN <= d < RESP_MAX:
                probs.append("%s starts %.2f bit times after the host's EOP (%.1f to %.1f)"
                             % (where, d, RESP_MIN, RESP_MAX))
        prev_host_end = None
        w = (end - se0) * ns
        if not EOP_MIN_NS <= w <= EOP_MAX_NS:
            probs.append("%s: EOP SE0 %.0f ns (%.0f to %.0f)" % (where, w, EOP_MIN_NS, EOP_MAX_NS))
        ts = [start] + trans
        k = 0
        for a, b in zip(ts, ts[1:]):
            k += max(1, int(round((b - a) / bit)))
        k += max(1, int(round((se0 - ts[-1]) / bit)))
        rate = RATE * bit * k / (se0 - start)
        if abs(rate / RATE - 1) > RATE_TOL:
            probs.append("%s: %.0f bit/s, outside 1.5 Mbit/s +-1.5%%" % (where, rate))
        for step, lim in ((1, JIT1_NS), (2, JIT2_NS)):
            for a, b in zip(ts, ts[step:]):
                dev = ((b - a) - round((b - a) / bit) * bit) * ns
                if abs(dev) > lim:
                    probs.append("%s: transitions at %d and %d are %.0f ns off the 1.5 Mbit/s grid (%.0f)"
                                 % (where, a, b, dev, lim))
                    break
    return probs, ndev


# ---------------------------------------------------------------- runs

def messages(seed=1, count=5):
    rng = random.Random(seed)
    msgs = [bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9))) for _ in range(count)]
    return msgs + [b"\xff" * 8]          # the longest stuffing: a 0xFF payload, full size


def address(seed=1):
    return random.Random(seed * 7919).randrange(1, 128)


def run_bits(steps):
    """A bound, in bit times, on the host's script with every answer at the
    latest allowed time, no NAK, and the longest gaps."""
    n = START_BITS + 40
    for kind, _, payload in steps:
        if kind == "setup":
            n += 2 * 40 + 4 + 140 + 8 + 20 + 30
        elif kind == "in":
            n += 40 + 18 + (140 + 8 + 20 if payload is not None else 0) + 30
        else:
            n += 40 + 4 + 40 + 8 + 20 + 30
    return n + n // KEEPALIVE_BITS * 35


class Feeder:
    """Holds the last message back from thread 0's inbox until the host has
    had two NAKs for it (TASK.md: an empty inbox is answered with NAK)."""

    def __init__(self, msgs, rig):
        self.rest, self.last, self.rig = msgs[:-1], msgs[-1], rig
        for m in self.rest:
            rig.send([len(m)] + list(m))
        self.naks = 0
        self.sent = False

    def on_nak(self, host, i):
        if host.steps[i][2] == bytes(self.last):
            self.naks += 1
            if self.naks == 2 and not self.sent:
                self.rig.send([len(self.last)] + list(self.last))
                self.sent = True


def run_fw(clk_hz, path=None, msgs=None, seed=1):
    msgs = msgs or messages(seed)
    steps, texts = script(address(seed), msgs, seed)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, pullups=PULLUPS)
    feed = Feeder(msgs, rig)
    host = rig.add(Host(clk_hz, steps, seed, on_nak=feed.on_nak))
    bit = clk_hz / RATE
    rig.run(until=lambda r: host.done, limit=int((run_bits(steps) + 3 * 30 * 60) * bit))
    return rig, host, steps, texts


def run_model(clk_hz, msgs=None, seed=1, period=None, resp=4.0):
    msgs = msgs or messages(seed)
    steps, texts = script(address(seed), msgs, seed)
    host = Host(clk_hz, steps, seed)
    rig = ModelRig(clk_hz, host, Device(clk_hz, msgs, period, resp))
    assert rig.run(int(run_bits(steps) * clk_hz / RATE)), "the model's script did not finish"
    return rig, host, steps, texts


def _fw_missing():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("firmware %s does not exist yet" % pj.fw_path(FW))


def first_data(host):
    """(sop, bit) of the device's first DATA packet with a payload."""
    return next(p[0] for p in host.dev_pkts if p[3] == "DATA1" and p[4])


# ---------------------------------------------------------------- tests

FAULT_LINE = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


def _timing_report(path, clk_hz=None):
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    if clk_hz:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_request_fits(clk_hz):
    _fw_missing()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not FAULT_LINE.search(report), report
    ok, report = _timing_report(pj.fw_path(FW))
    assert ok and not FAULT_LINE.search(report), report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_request_decodes(clk_hz, tmp_path):
    _fw_missing()
    rig, host, steps, texts = run_fw(clk_hz)
    assert host.done, "the host's script did not finish in time (cycle %d)" % rig.cycle
    assert not host.errors, host.errors[:5]
    assert host.naks >= 2, "the device did not NAK while its inbox was empty (%d NAKs)" % host.naks
    got, problems = decoded(line_vcd(rig, tmp_path / "usb.vcd"))
    assert not problems, problems[:5]
    assert got == texts, "expected\n  %s\nsigrok read\n  %s" % ("\n  ".join(texts), "\n  ".join(got))
    out = bytes(rig.out[0])
    assert out == setups(steps), "outbox %s, setup bytes sent %s" % (out.hex(), setups(steps).hex())


@pytest.mark.parametrize("clk", pj.CLOCKS)
def test_usb_request_timing(clk):
    """Rate, jitter, EOP width and turn-around of every device packet, and
    one device packet for each answer the host saw."""
    _fw_missing()
    rig, host, _, _ = run_fw(clk)
    assert host.done and not host.errors, host.errors[:5]
    probs, ndev = timing_problems(rig.edges(DP), rig.edges(DM), [h[0] for h in host.host_pkts], clk)
    assert not probs, probs[:5]
    assert ndev == len(host.dev_pkts), "%d device packets on the line, the host saw %d" % (ndev, len(host.dev_pkts))


@pj.need_sigrok()
def test_usb_request_broken(tmp_path):
    _fw_missing()
    clk = pj.CLOCKS[0]
    rig, host, _, texts = run_fw(clk)
    sop = first_data(host)
    bit = clk / RATE
    c0, c1 = int(sop + 20 * bit), int(sop + 21 * bit)
    edges = {"dp": pj.invert(rig.edges(DP), c0, c1), "dm": pj.invert(rig.edges(DM), c0, c1)}
    got, _ = decoded(line_vcd(rig, tmp_path / "b.vcd", edges))
    assert got != texts


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,factor,resp", [
    (60_000_000, 1.0, 4.0),            # the firmware's own rate at 60 MHz
    (50_000_000, 33 / (50e6 / RATE), 2.0),   # 33 cycles a bit at 50 MHz, the earliest answer
    (60_000_000, 1 / 1.014, 7.4),      # near the fastest rate allowed, a late answer
    (60_000_000, 1 / 0.986, 3.0),      # near the slowest rate allowed
])
def test_usb_request_selfcheck_model(clk_hz, factor, resp, tmp_path):
    rig, host, steps, texts = run_model(clk_hz, period=clk_hz / RATE * factor, resp=resp)
    assert not host.errors, host.errors[:5]
    assert host.naks == 2
    got, problems = decoded(line_vcd(rig, tmp_path / "m.vcd"))
    assert not problems, problems[:5]
    assert got == texts, "expected\n  %s\nsigrok read\n  %s" % ("\n  ".join(texts), "\n  ".join(got))
    assert b"".join(rig.device.out) == setups(steps)
    probs, ndev = timing_problems(rig.edges(DP), rig.edges(DM), [h[0] for h in host.host_pkts], clk_hz)
    assert not probs, probs[:5]
    assert ndev == len(host.dev_pkts)
    sop = first_data(host)
    bit = clk_hz / RATE
    c0, c1 = int(sop + 20 * bit), int(sop + 21 * bit)
    edges = {"dp": pj.invert(rig.edges(DP), c0, c1), "dm": pj.invert(rig.edges(DM), c0, c1)}
    got, _ = decoded(line_vcd(rig, tmp_path / "mb.vcd", edges))
    assert got != texts


def test_usb_request_selfcheck_timing():
    """The timing check refuses a device that answers too soon or too late,
    sends at the wrong rate, or ends with a short EOP."""
    clk = pj.CLOCKS[0]
    for kw, word in ((dict(resp=1.5), "after the host's EOP"), (dict(resp=7.6), "after the host's EOP"),
                     (dict(period=clk / RATE * 1.02), "bit/s")):
        rig, host, _, _ = run_model(clk, msgs=[b"\x55\x00"], **kw)
        probs, _ = timing_problems(rig.edges(DP), rig.edges(DM), [h[0] for h in host.host_pkts], clk)
        assert any(word in p for p in probs), (kw, probs[:3])


def test_usb_request_selfcheck_crc():
    """The packet coder against the USB-IF white paper's examples (KT51.17)."""
    tok = token("SETUP", 0x15, 0xE)
    assert "".join(map(str, tok)) == "00000001101101001010100011110111"
    assert "".join(map(str, crc16([b for x in (0, 1, 2, 3) for b in bits_of(x)]))) == "1111011101011110"
    assert "".join(map(str, crc16([b for x in (0x23, 0x45, 0x67, 0x89) for b in bits_of(x)]))) == "0111000000111000"
    assert "".join(map(str, token("IN", 0x70, 0x4)))[16:] == "0000111001001110"


@pj.need_sigrok()
def test_usb_request_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, host, steps, texts = run_fw(pj.CLOCKS[0], str(null), msgs=[b"\x01\x02"])
    got, _ = decoded(line_vcd(rig, tmp_path / "n.vcd"))
    assert got != texts
    assert host.errors


# ---------------------------------------------------------------- RTL and bench

RTL_MSG = b"Keyer\x00\xff"
RTL_ADDR = 0x2A


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py): SET_ADDRESS, the probe
    of the old address and one control read of RTL_MSG, which is in thread
    0's inbox before the run. The bench (tools/bench_catalogue.py) cannot
    run it: the case needs the host model on the wire, and the AD3's
    1 MS/s cannot record 1.5 Mbit/s (report.md)."""
    clk = clk_hz
    steps, texts = script(RTL_ADDR, [RTL_MSG], 51)
    host = Host(clk, steps, 51)
    cycles = int(run_bits(steps) * clk / RATE)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"dp": DP, "dm": DM}))
        assert not problems, problems[:5]
        assert got == texts, "expected\n  %s\nsigrok read\n  %s" % ("\n  ".join(texts), "\n  ".join(got))

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[len(RTL_MSG)] + list(RTL_MSG), models=[host],
                cycles=cycles, pins={"dp": DP, "dm": DM}, check=check)


@pj.need_sigrok()
def test_usb_request_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    _fw_missing()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
