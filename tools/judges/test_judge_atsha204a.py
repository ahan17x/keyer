"""Judge for catalogue protocol T2-31 (tier 2): the Microchip ATSHA204A
CryptoAuthentication device on I2C, decoded by sigrok's `i2c` and, stacked
on it, `atsha204a` at the pinned commit. Facts KT31.* are in facts.md.

Keyer is the host (the I2C controller): it wakes the device, reads the
wake status block, sends one command packet whose CRC-16 it computes, waits
the execution time, reads the response block, checks its CRC and puts the
device back to idle or sleep. The judge plays the ATSHA204A on the pins
(Atsha204aModel): a target at 0x64 that sleeps, wakes on a long SDA low,
is busy for the execution time, checks the command CRC and answers from
the judge's plan. Commands are the decoder's main content (word address,
count, opcode, both parameters, data, CRC), so the host side is the one
the decoder shows best.

Wire: SDA on uio4 (pin 4), SCL on uio5 (pin 5), both open drain with the
pull-ups; 100 kHz Standard-mode I2C. The decode runs are at 60 and 50 MHz,
the RTL run at RTL_CLK_HZ (12 MHz); the wire timing is the same at every
clock.
"""

import functools
import os
import random
import re
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "atsha204a.s"
SDA = 4                      # uio4, pin 4
SCL = 5                      # uio5, pin 5
PINS = {"scl": SCL, "sda": SDA}
STACK = ["i2c:scl=scl:sda=sda", "atsha204a"]
ADDR = 0x64                  # 7-bit; 0xC8 write, 0xC9 read (KT31.6)
RTL_CLK_HZ = 12_000_000      # the nightly RTL run (rtl_case); wire timing unchanged
TOL = 2                      # cycles of slack on every minimum (the two-cycle slot grid)

# Wire limits in ns: UM10204 Table 11, Standard-mode (KT31.20), and the
# ATSHA204A's wake timing (KT31.7).
T_LOW, T_HIGH, T_PERIOD = 4700, 4000, 10_000
T_HD_STA, T_SU_STA, T_SU_STO, T_BUF, T_SU_DAT = 4000, 4700, 4000, 4700, 250
T_WLO, T_WHI = 60_000, 2_500_000
T_AA = 300                   # the model's SCL-low-to-data-out delay (KT31.15: 50 to 550 ns)
MS = 1_000_000

# Budget of a run, per message: 3 ms + W ms + 0.15 ms for every byte on
# the bus (TASK.md, "Runs").
BUDGET_FIXED, BUDGET_BYTE, TAIL = 3 * MS, 150_000, 100_000

WADDR = {0: "RESET", 1: "SLEEP", 2: "IDLE", 3: "COMMAND"}
STATUS = {0x00: "Command success", 0x01: "Checkmac failure", 0x03: "Parse error",
          0x0F: "Execution error", 0x11: "Ready", 0xFF: "CRC / communications error"}
ZONES = {0: "CONFIG", 1: "OTP", 2: "DATA"}
OPCODES = {0x01: "Pause", 0x02: "Read", 0x08: "MAC", 0x11: "HMAC", 0x12: "Write",
           0x15: "GenDig", 0x16: "Nonce", 0x17: "Lock", 0x1B: "Random",
           0x1C: "DeriveKey", 0x20: "UpdateExtra", 0x28: "CheckMac", 0x30: "DevRev",
           0x47: "SHA"}


# ---------------------------------------------------------------- packets

def crc16(data):
    """The ATSHA204A packet CRC (KT31.2): polynomial 0x8005, register 0,
    each byte fed least significant bit first, sent low byte first."""
    r = 0
    for b in data:
        for i in range(8):
            fb = ((b >> i) & 1) ^ (r >> 15)
            r = (r << 1) & 0xFFFF
            if fb:
                r ^= 0x8005
    return bytes([r & 0xFF, r >> 8])


def block(body):
    """count, body, CRC (KT31.1): count includes itself and the CRC."""
    b = bytes([len(body) + 3]) + bytes(body)
    return b + crc16(b)


WAKE_BLOCK = block([0x11])   # 04 11 33 43 (KT31.2, KT31.8)


class Msg:
    """One host message: a command packet, the execution wait W (ms), the
    closing word address E (1 sleep, 2 idle), and the device's answer."""

    def __init__(self, opcode, p1, p2, data, wait_ms, end, resp, bad_crc=False):
        self.packet = bytes([opcode, p1, p2 & 0xFF, p2 >> 8]) + bytes(data)
        self.wait_ms, self.end, self.bad_crc = wait_ms, end, bad_crc
        self.cmd = block(self.packet)
        r = bytearray(block(resp))
        if bad_crc:
            r[-1] ^= 0x01
        self.resp = bytes(r)

    def inbox(self):
        return [len(self.packet), self.wait_ms, self.end] + list(self.packet)

    def outbox(self):
        return list(WAKE_BLOCK) + list(self.resp) + [1 if self.bad_crc else 0]

    def bus_bytes(self):
        """Bytes on the bus, address bytes included: wake 1, status read 5,
        command L + 5, response read 1 + N, end 2."""
        return len(self.packet) + len(self.resp) + 14


def messages(seed=31):
    """Commands of the datasheet's table with realistic sizes (KT31.17);
    parameters, data, answers and the closing word address are random."""
    rng = random.Random(seed)

    def rb(n):
        return bytes(rng.randrange(256) for _ in range(n))

    def e():
        return rng.choice((1, 2))
    return [
        Msg(0x16, rng.choice((0, 1)), 0, rb(20), 1, e(), rb(32)),                    # Nonce
        Msg(0x02, rng.randrange(3), rng.randrange(16), b"", 0, e(), rb(4)),          # Read, 4 bytes
        Msg(0x08, 0x00, rng.randrange(16), rb(32), 2, e(), rb(32), bad_crc=True),    # MAC; answer CRC broken
        Msg(0x30, 0, 0, b"", 1, e(), rb(4)),                                         # DevRev
        Msg(0x12, 0x02, rng.randrange(128), rb(4), 1, e(), b"\x00"),                 # Write, 4 bytes
        Msg(0x28, 0x00, rng.randrange(16), rb(77), 2, e(), b"\x01"),                 # CheckMac: count 84
    ]


def rtl_message():
    return Msg(0x30, 0, 0, b"", 1, 2, b"\x00\x00\x00\x09")                          # DevRev, idle


def budget_ns(msgs):
    return sum(BUDGET_FIXED + m.wait_ms * MS + BUDGET_BYTE * m.bus_bytes() for m in msgs)


# ---------------------------------------------------------------- expected decode

def _hex(bs):
    return " ".join("%02x" % b for b in bs)


def command_texts(m):
    """What `atsha204a` shows for a command packet (its put_* formats)."""
    op, p1 = m.packet[0], m.packet[1]
    lo, hi = m.packet[2], m.packet[3]
    data = m.packet[4:]
    out = ["Word addr: COMMAND", "Count: %d" % m.cmd[0], "Opcode: %s" % OPCODES[op]]
    if op in (0x28, 0x30, 0x11, 0x08, 0x16, 0x1B, 0x47):
        out.append("Mode: %02X" % p1)
    elif op == 0x1C:
        out.append("Random: %s" % p1)
    elif op == 0x15:
        out.append("Zone: %s" % ZONES[p1])
    elif op == 0x17:
        out.append("Zone: %s, Summary: %s" % ("DATA/OTP" if p1 else "CONFIG", "Ignored" if p1 & 0x80 else "Used"))
    elif op == 0x01:
        out.append("Selector: %02X" % p1)
    elif op == 0x02:
        out.append("Zone: %s, Length: %s" % (ZONES[p1 & 3], "32 bytes" if p1 & 0x90 else "4 bytes"))
    elif op == 0x12:
        out.append("Zone: %s, Encrypted: %s, Length: %s" % (
            ZONES[p1 & 3], "Yes" if p1 & 0x40 else "No", "32 bytes" if p1 & 0x90 else "4 bytes"))
    else:
        out.append("Param1: %02X" % p1)
    p2 = "%02x %02x" % (hi, lo)
    if op == 0x1C:
        out.append("TargetKey: " + p2)
    elif op in (0x16, 0x01, 0x1B):
        out.append("Zero: " + p2)
    elif op in (0x11, 0x08, 0x28, 0x15):
        out.append("SlotID: " + p2)
    elif op == 0x17:
        out.append("Summary: " + p2)
    elif op in (0x02, 0x12):
        out.append("Address: " + p2)
    elif op == 0x20:
        out.append("NewValue: %02x" % lo)
    else:
        out.append("-")
    if data:
        if op == 0x28:
            out += ["ClientChal: " + _hex(data[0:32]), "ClientResp: " + _hex(data[32:64]),
                    "OtherData: " + _hex(data[64:77])]
        elif op == 0x1C:
            out.append("MAC: " + _hex(data))
        elif op == 0x15:
            out.append("OtherData: " + _hex(data))
        elif op == 0x08:
            out.append("Challenge: " + _hex(data))
        elif op == 0x12:
            out.append("Value: " + _hex(data))
        else:
            out.append("Data: " + _hex(data))
    out.append("CRC: %02X %02X" % (m.cmd[-2], m.cmd[-1]))
    return out


def expected(msgs):
    """(frames, statuses, transfers): the `atsha204a` frame-row and status-row
    texts in order, and each I2C transfer as (address text, data bytes,
    acknowledge bits: A or N for the address byte and each data byte)."""
    frames, status, transfers = [], [], []
    for m in msgs:
        frames.append("Count: 4")                    # the wake block: no word address before it
        frames += command_texts(m)
        r = m.resp
        frames += ["Count: %d" % r[0], "Data: " + _hex(r[1:-2]), "CRC: %02X %02X" % (r[-2], r[-1])]
        if r[0] == 4:
            status.append("Status: " + STATUS[r[1]])
        frames.append("Word addr: " + WADDR[m.end])
        rd = lambda n: "A" * n + "N"                 # noqa: E731  address ACK, data ACKs, the last NACKed
        transfers += [("Address write: 00", b"", "N"),
                      ("Address read: %02X" % ADDR, WAKE_BLOCK, rd(4)),
                      ("Address write: %02X" % ADDR, b"\x03" + m.cmd, "A" * (2 + len(m.cmd))),
                      ("Address read: %02X" % ADDR, m.resp, rd(len(m.resp))),
                      ("Address write: %02X" % ADDR, bytes([m.end]), "AA")]
    return frames, status, transfers


def i2c_transfers(anns):
    """[(address text, data bytes, acknowledge bits)] from the i2c layer, one
    per START..STOP."""
    out, cur = [], None
    for a in anns:
        if not a.pd.startswith("i2c") or "arning" in a.row or "Bits" in a.row:
            continue
        t = a.text
        if t in ("Start", "Start repeat"):
            cur = [None, bytearray(), ""]
        elif t == "Stop":
            if cur is not None:
                out.append((cur[0], bytes(cur[1]), cur[2]))
            cur = None
        elif cur is None:
            continue
        elif t.startswith("Address "):
            cur[0] = t
        elif t.startswith("Data "):
            cur[1].append(int(t.split(": ")[1], 16))
        elif t in ("ACK", "NACK"):
            cur[2] += t[0]
    return out


def decode_problems(vcd, msgs):
    """Everything wrong with a recording of `msgs`, as strings (empty: it
    decodes to exactly what was sent)."""
    try:
        anns = pj.decode(vcd, STACK)
    except pj.SigrokError as e:
        return ["sigrok failed: %s" % str(e)[-600:]]
    probs = ["%s %s: %s" % (a.pd, a.row, a.text) for a in anns if "arning" in a.row or "arning" in a.text]
    at = [a for a in anns if a.pd.startswith("atsha204a")]
    frames = [a.text for a in at if a.row.startswith("Frame")]
    status = [a.text for a in at if a.row.startswith("Status")]
    want_f, want_s, want_t = expected(msgs)
    got_t = i2c_transfers(anns)
    for i, (addr, data, _) in enumerate(got_t):
        if addr == "Address write: %02X" % ADDR and len(data) >= 8 and data[0] == 3:
            blk = data[1:]
            if blk[0] != len(blk) or crc16(blk[:-2]) != blk[-2:]:
                probs.append("transfer %d: command packet %s fails its count or CRC-16" % (i, blk.hex()))
    if got_t != want_t:
        k = next((i for i, (a, b) in enumerate(zip(got_t, want_t)) if a != b), min(len(got_t), len(want_t)))
        probs.append("i2c transfers differ at %d of %d (got %d): want %r, got %r" % (
            k, len(want_t), len(got_t), want_t[k] if k < len(want_t) else None,
            got_t[k] if k < len(got_t) else None))
    if frames != want_f:
        k = next((i for i, (a, b) in enumerate(zip(frames, want_f)) if a != b), min(len(frames), len(want_f)))
        probs.append("atsha204a frames differ at %d of %d (got %d): want %r, got %r" % (
            k, len(want_f), len(frames), want_f[k] if k < len(want_f) else None,
            frames[k] if k < len(frames) else None))
    if status != want_s:
        probs.append("atsha204a status row: want %r, got %r" % (want_s, status))
    return probs


# ---------------------------------------------------------------- wire timing

def _walk(scl, sda, clk):
    """Walk the two edge lists: ([transfer], [problem]). A transfer is a
    dict: start, stop, first_fall (SCL), first_sda_rise (cycles) and bytes
    (SDA sampled at SCL rises, 9 bits a byte). Problems are the
    Standard-mode minimums in cycles (none when clk is None)."""
    ev = sorted([(c, 0, v) for c, v in scl[1:]] + [(c, 1, v) for c, v in sda[1:]])
    lscl, lsda = scl[0][1], sda[0][1]
    probs, transfers = [], []
    cur = None
    rise = fall = stop = None
    sda_low_edge = None              # the last SDA edge while SCL was low

    def lim(ns):
        return ns * clk / 1e9 - TOL if clk else -1

    for c, which, v in ev:
        if which == 0:
            if v == lscl:
                continue
            if v == 1:
                if fall is not None and c - fall < lim(T_LOW):
                    probs.append("SCL low %d cycles at %d (tLOW)" % (c - fall, c))
                if rise is not None and c - rise < lim(T_PERIOD):
                    probs.append("SCL period %d cycles at %d (fSCL above 100 kHz)" % (c - rise, c))
                if sda_low_edge is not None and c - sda_low_edge < lim(T_SU_DAT):
                    probs.append("SDA set %d cycles before SCL rose at %d (tSU;DAT)" % (c - sda_low_edge, c))
                if cur is not None:
                    cur["bits"].append(lsda)
                rise = c
            else:
                if rise is not None and c - rise < lim(T_HIGH):
                    probs.append("SCL high %d cycles at %d (tHIGH)" % (c - rise, c))
                if cur is not None and cur["first_fall"] is None:
                    cur["first_fall"] = c
                    if c - cur["start"] < lim(T_HD_STA):
                        probs.append("START held %d cycles at %d (tHD;STA)" % (c - cur["start"], c))
                fall = c
            sda_low_edge = None
            lscl = v
        else:
            if v == lsda:
                continue
            if lscl == 1 and v == 0:                     # START
                if cur is not None:
                    probs.append("repeated START at %d (each transfer ends with a STOP)" % c)
                    transfers.append(cur)
                if stop is not None and c - stop < lim(T_BUF):
                    probs.append("bus free %d cycles before START at %d (tBUF)" % (c - stop, c))
                if rise is not None and c - rise < lim(T_SU_STA):
                    probs.append("START %d cycles after SCL rose at %d (tSU;STA)" % (c - rise, c))
                cur = dict(start=c, stop=None, first_fall=None, first_sda_rise=None, bits=[])
            elif lscl == 1:                              # STOP
                if rise is not None and c - rise < lim(T_SU_STO):
                    probs.append("STOP %d cycles after SCL rose at %d (tSU;STO)" % (c - rise, c))
                if cur is None:
                    probs.append("STOP without a START at %d" % c)
                else:
                    cur["stop"] = c
                    transfers.append(cur)
                cur = None
                stop = c
            else:
                sda_low_edge = c
                if v == 1 and cur is not None and cur["first_sda_rise"] is None:
                    cur["first_sda_rise"] = c
            lsda = v
    if cur is not None:
        probs.append("transfer from %d has no STOP" % cur["start"])
        transfers.append(cur)
    for t in transfers:
        b = t["bits"]
        t["bytes"] = [sum(bit << (7 - i) for i, bit in enumerate(b[k * 9:k * 9 + 8]))
                      for k in range(len(b) // 9)]
    return transfers, probs


def timing_problems(scl, sda, clk, msgs):
    """The limits the decoder does not check (TASK.md, "Timing")."""
    transfers, probs = _walk(scl, sda, clk)
    firsts = [0x00, 2 * ADDR + 1, 2 * ADDR, 2 * ADDR + 1, 2 * ADDR]
    if len(transfers) != 5 * len(msgs):
        probs.append("%d transfers on the bus for %d messages (want 5 each)" % (len(transfers), len(msgs)))
        return probs
    for k, m in enumerate(msgs):
        w, rd, cmd, resp, end = transfers[5 * k:5 * k + 5]
        got = [t["bytes"][0] if t["bytes"] else None for t in (w, rd, cmd, resp, end)]
        if got != firsts:
            probs.append("message %d: transfer address bytes %s, want %s" % (k, got, firsts))
            continue
        if w["first_sda_rise"] is None or w["first_sda_rise"] - w["start"] < T_WLO * clk / 1e9 - TOL:
            probs.append("message %d: wake SDA low for %s cycles (tWLO 60 us)" % (
                k, None if w["first_sda_rise"] is None else w["first_sda_rise"] - w["start"]))
        if w["stop"] is None or rd["start"] - w["stop"] < T_WHI * clk / 1e9 - TOL:
            probs.append("message %d: %s cycles from the wake STOP to the next START (tWHI 2.5 ms)" % (
                k, None if w["stop"] is None else rd["start"] - w["stop"]))
        if cmd["stop"] is None or resp["start"] - cmd["stop"] < m.wait_ms * MS * clk / 1e9 - TOL:
            probs.append("message %d: %s cycles from the command STOP to the response read (W = %d ms)" % (
                k, None if cmd["stop"] is None else resp["start"] - cmd["stop"], m.wait_ms))
    return probs


# ---------------------------------------------------------------- the device

class Atsha204aModel:
    """The ATSHA204A on the pins, written against the Rig interface
    (rig.cycle, rig.level, rig.set_ext, rig.cycles). Asleep at power-up; an
    SDA low of tWLO wakes it, and it answers once SDA has then been high for
    tWHI (KT31.7); its output is then the wake block 04 11 33 43 (KT31.8).
    A 7-bit target at 0x64; it acknowledges a read only when it has an
    answer and is not busy (KT31.9). A command write (word address 3) is
    checked (count, CRC-16): a good one makes it busy for W ms from the STOP
    and then answer the next block of the plan; a bad one answers 04 FF ..
    at once (KT31.11). Word address 1 or 2 puts it to sleep (KT31.12). It
    changes SDA T_AA after SCL falls and never holds SCL."""

    def __init__(self, msgs):
        self.plan = list(msgs)
        self.k = 0
        self.state = "asleep"
        self.prev = None
        self.t_fall = None
        self.t_rise = 0
        self.sched = None
        self.tr = None
        self.out, self.ptr = b"", 0
        self.busy_until = 0
        self.errors = []
        self.answered = []          # (cycle, kind) of what it did, for failure messages
        self._c = None

    def _consts(self, rig):
        # the same TOL of slack as the timing check, so the two agree
        self._c = dict(wlo=rig.cycles(T_WLO) - TOL, whi=rig.cycles(T_WHI) - TOL, aa=max(1, rig.cycles(T_AA)))

    def _drive(self, rig, c, v):
        self.sched = (c + self._c["aa"], v)

    def __call__(self, rig):
        if self._c is None:
            self._consts(rig)
        c = rig.cycle
        if self.sched is not None and c >= self.sched[0]:
            rig.set_ext(SDA, self.sched[1])
            self.sched = None
        scl, sda = rig.level(SCL), rig.level(SDA)
        if self.prev is None:
            self.prev = (scl, sda)
            return
        pscl, psda = self.prev
        self.prev = (scl, sda)
        if self.state == "waking" and psda == 1 and c - self.t_rise >= self._c["whi"]:
            self.state = "awake"                         # SDA was high for tWHI up to this cycle
            self.out, self.ptr = WAKE_BLOCK, 0
            self.answered.append((c, "awake"))
        if self.state != "awake":
            if sda != psda:
                if sda == 0:
                    self.t_fall = c
                else:
                    self.t_rise = c
                    if self.state == "asleep" and self.t_fall is not None and c - self.t_fall >= self._c["wlo"]:
                        self.state = "waking"
            return
        if pscl == 1 and scl == 1 and sda != psda:
            if sda == 0:
                self.tr = dict(start=c, phase="addr", bit=0, byte=0, wbytes=[], mack=False, tx=0, hi=False)
                self.sched = None
                rig.set_ext(SDA, 1)
            else:
                self._stop(rig, c)
            return
        tr = self.tr
        if tr is None or scl == pscl or tr["phase"] == "ignore":
            return
        if scl == 1:                                     # sample
            tr["hi"] = True
            if tr["phase"] in ("addr", "write") and tr["bit"] < 8:
                tr["byte"] = ((tr["byte"] << 1) | sda) & 0xFF
            elif tr["phase"] == "read" and tr["bit"] == 8:
                tr["mack"] = sda == 0
            return
        if not tr["hi"]:                                 # the fall that ends the START
            return
        tr["hi"] = False
        if tr["phase"] in ("addr", "write"):             # SCL fell
            if tr["bit"] == 7:
                ack = self._byte_in(tr, c)
                self._drive(rig, c, 0 if ack else 1)
                tr["bit"] = 8
            elif tr["bit"] == 8:
                tr["bit"], tr["byte"] = 0, 0
                tr["phase"] = tr.get("next", tr["phase"])
                if tr["phase"] == "read":
                    tr["tx"] = self._next_out()
                    self._drive(rig, c, tr["tx"] >> 7)
                else:
                    self._drive(rig, c, 1)
            else:
                tr["bit"] += 1
        elif tr["phase"] == "read":
            if tr["bit"] < 7:
                tr["bit"] += 1
                self._drive(rig, c, (tr["tx"] >> (7 - tr["bit"])) & 1)
            elif tr["bit"] == 7:
                tr["bit"] = 8
                self._drive(rig, c, 1)
            else:
                if tr["mack"]:
                    tr["bit"] = 0
                    tr["tx"] = self._next_out()
                    self._drive(rig, c, tr["tx"] >> 7)
                else:
                    tr["phase"] = "ignore"
                    self._drive(rig, c, 1)

    def _next_out(self):
        b = self.out[self.ptr] if self.ptr < len(self.out) else 0xFF
        self.ptr += 1
        return b

    def _byte_in(self, tr, c):
        b = tr["byte"]
        if tr["phase"] == "addr":
            if b >> 1 != ADDR:
                tr["next"] = "ignore"
                return False
            if b & 1:
                if tr["start"] < self.busy_until or not self.out:
                    self.errors.append("read at cycle %d while busy (until %d)" % (tr["start"], self.busy_until))
                    tr["next"] = "ignore"
                    return False
                tr["next"] = "read"
                return True
            if tr["start"] < self.busy_until:
                self.errors.append("write at cycle %d while busy" % tr["start"])
                tr["next"] = "ignore"
                return False
            tr["next"] = "write"
            return True
        tr["wbytes"].append(b)
        return len(tr["wbytes"]) <= 85               # word address + the 84-byte buffer (KT31.16)

    def _stop(self, rig, c):
        tr, self.tr = self.tr, None
        self.sched = None
        rig.set_ext(SDA, 1)
        if tr is None or not tr["wbytes"]:
            return
        wb = tr["wbytes"]
        if wb[0] == 0x03:
            blk = bytes(wb[1:])
            m = self.plan[self.k] if self.k < len(self.plan) else None
            self.k += 1
            if len(blk) < 7 or blk[0] != len(blk) or crc16(blk[:-2]) != blk[-2:]:
                self.errors.append("command packet %s at cycle %d fails its count or CRC-16" % (blk.hex(), c))
                self.out = block([0xFF])
            elif m is None:
                self.errors.append("command %s at cycle %d past the plan" % (blk.hex(), c))
                self.out = block([0x03])
            else:
                if blk != m.cmd:
                    self.errors.append("command %s, plan %s" % (blk.hex(), m.cmd.hex()))
                self.out = m.resp
                self.busy_until = c + rig.cycles(m.wait_ms * MS) - TOL
            self.ptr = 0
            self.answered.append((c, "command"))
        elif wb[0] in (0x01, 0x02):
            self.state = "asleep"
            self.t_fall = None
            self.out, self.ptr = b"", 0
            self.answered.append((c, WADDR[wb[0]].lower()))
        elif wb[0] == 0x00:
            self.ptr = 0


# ---------------------------------------------------------------- the judge's own controller

# The judge's controller timing in ns: SCL fall to SDA change (a), SDA
# change to SCL rise (b), SCL high, START hold, STOP setup, bus free after
# a STOP, an extra SCL low before every byte, and what it adds to tWHI and
# to the execution wait. NOMINAL is quarter-bit phases; LIMITS is every
# minimum TASK.md gives the firmware (a 10.0 us period, SDA changing at
# the SCL fall, SCL low stretched between bytes).
NOMINAL = dict(a=2500, b=2500, high=5000, hd_sta=5000, su_sto=5000, buf=5000, gap=0,
               whi=20_000, wait=10_000)
LIMITS = dict(a=0, b=T_LOW, high=T_PERIOD - T_LOW, hd_sta=T_HD_STA, su_sto=T_SU_STO, buf=T_BUF,
              gap=25_000, whi=0, wait=0)
LIMITS_SU = dict(LIMITS, a=T_PERIOD - T_HIGH - T_SU_DAT, b=T_SU_DAT, high=T_HIGH)   # 250 ns setup, 4.0 us high


def controller_edges(msgs, clk, tim=NOMINAL):
    """The judge's own host: the controller's drive on SCL and SDA (1 =
    released) for `msgs` at 100 kHz. Returns ({SCL: edges, SDA: edges},
    t_end)."""
    t = [1000.0]
    ev = {SCL: [(0, 1)], SDA: [(0, 1)]}

    def put(pin, v):
        c = int(round(t[0] * clk / 1e9))
        if ev[pin][-1][1] != v:
            ev[pin].append((c, v))

    def wait(ns):
        t[0] += ns

    def start():
        put(SDA, 0); wait(tim["hd_sta"]); put(SCL, 0); wait(tim["a"])

    def bit(v):
        put(SDA, v); wait(tim["b"]); put(SCL, 1); wait(tim["high"]); put(SCL, 0); wait(tim["a"])

    def stop():
        put(SDA, 0); wait(tim["b"]); put(SCL, 1); wait(tim["su_sto"]); put(SDA, 1); wait(tim["buf"])

    def out(b):
        wait(tim["gap"])
        for i in range(8):
            bit((b >> (7 - i)) & 1)
        bit(1)

    def read(n):
        for i in range(n):
            wait(tim["gap"])
            for _ in range(8):
                bit(1)
            bit(0 if i < n - 1 else 1)

    for m in msgs:
        start(); out(0x00); stop(); wait(T_WHI - tim["buf"] + tim["whi"])
        start(); out(2 * ADDR + 1); read(4); stop()
        start(); out(2 * ADDR); out(0x03)
        for b in m.cmd:
            out(b)
        stop(); wait(max(0, m.wait_ms * MS - tim["buf"]) + tim["wait"])
        start(); out(2 * ADDR + 1); read(len(m.resp)); stop()
        start(); out(2 * ADDR); out(m.end); stop()
    wait(TAIL)
    return ev, int(round(t[0] * clk / 1e9))


class LineRig:
    """Enough of pj.Rig to run the line models without firmware: a fixed
    controller drive (wired-AND with the models' set_ext) and a recording."""

    def __init__(self, clk_hz, drive):
        self.clk_hz = int(clk_hz)
        self.cycle = 0
        self.drive = drive
        self.ext = {SCL: 1, SDA: 1}
        self.lv = {SCL: 1, SDA: 1}
        self.rec = {SCL: [(0, 1)], SDA: [(0, 1)]}
        self.m = None

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def level(self, pin):
        return self.lv[pin]

    def set_ext(self, pin, v):
        self.ext[pin] = 1 if v else 0
        self._settle()

    def _settle(self):
        for p in (SCL, SDA):
            v = self.ext[p] & self.dv[p]
            self.lv[p] = v
            r = self.rec[p]
            if r[-1][1] == v:
                continue
            if r[-1][0] == self.cycle and len(r) > 1:
                r.pop()
                if r[-1][1] == v:
                    continue
            r.append((self.cycle, v))

    def run(self, models, t_end):
        idx = {SCL: 0, SDA: 0}
        self.dv = {SCL: 1, SDA: 1}
        for c in range(t_end):
            self.cycle = c
            for p in (SCL, SDA):
                e = self.drive[p]
                while idx[p] + 1 < len(e) and e[idx[p] + 1][0] <= c:
                    idx[p] += 1
                self.dv[p] = e[idx[p]][1]
            self._settle()
            for f in models:
                f(self)
        self.cycle = t_end

    def edges(self, pin):
        return list(self.rec[pin])

    def vcd(self, path, pins, edges=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, self.cycle)


# ---------------------------------------------------------------- firmware runs

def _fw(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the firmware for T2-31 is not written yet" % p)
    return p


def run_fw(clk_hz, msgs, path=None):
    """Firmware, model and host for `msgs`: (rig, model, finished in budget)."""
    rig = pj.Rig(_fw(path), clk_hz)
    model = rig.add(Atsha204aModel(msgs))
    want = sum(len(m.outbox()) for m in msgs)
    for m in msgs:
        rig.send(m.inbox())
    done = rig.run(until=lambda r: len(r.out[0]) >= want, limit=rig.cycles(budget_ns(msgs)))
    rig.run(cycles=rig.cycles(TAIL))
    return rig, model, done


@functools.lru_cache(maxsize=None)
def fw_run(clk_hz):
    return run_fw(clk_hz, messages())


def outcome(rig, model, done, msgs):
    want = [b for m in msgs for b in m.outbox()]
    msg = []
    if not done:
        msg.append("outbox held %d of %d bytes when the budget of %.2f ms ran out" % (
            len(rig.out[0]), len(want), budget_ns(msgs) / 1e6))
    if rig.out[0] != want:
        msg.append("outbox %s, want %s" % (bytes(rig.out[0]).hex(), bytes(want).hex()))
    if model.errors:
        msg.append("device model: %s" % "; ".join(model.errors[:5]))
    return msg


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_atsha204a_fits(clk_hz):
    path = _fw()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, bad
    with open(path) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M), \
            "atsha204a.s must set .equ CLK_HZ, 60000000"


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_atsha204a_decodes(clk_hz, tmp_path):
    msgs = messages()
    rig, model, done = fw_run(clk_hz)
    problems = outcome(rig, model, done, msgs)
    problems += decode_problems(rig.vcd(tmp_path / "a.vcd", PINS), msgs)
    assert not problems, problems


def test_atsha204a_timing():
    msgs = messages()
    rig, model, done = fw_run(pj.CLOCKS[0])
    problems = timing_problems(rig.edges(SCL), rig.edges(SDA), rig.clk_hz, msgs)
    assert not problems, problems[:8]


def _flip_data_bit(scl, sda, transfer, byte, bit):
    """SDA inverted for one bit cell: from the middle of the SCL low before
    the bit to the middle of the SCL low after it, so no START or STOP is
    made. `transfer` counts the transfers on the bus, `byte` the bytes in
    it (0 is the address byte), `bit` the bits from the most significant."""
    tr = _walk(scl, sda, None)[0][transfer]
    rises = [c for c, v in scl if v == 1 and tr["start"] < c < tr["stop"]]
    falls = [c for c, v in scl if v == 0 and tr["start"] < c < tr["stop"]]
    r = rises[9 * byte + bit]
    f0 = max(c for c in falls if c < r)
    f1 = min(c for c in falls if c > r)
    r1 = min(c for c in rises if c > r)
    return pj.invert(sda, (f0 + r) // 2, (f1 + r1) // 2)


@pj.need_sigrok()
def test_atsha204a_broken(tmp_path):
    """SDA inverted for one bit of the first command's first data byte:
    the content differs and the packet's CRC-16 no longer holds."""
    msgs = messages()
    rig, _, _ = fw_run(pj.CLOCKS[0])
    scl, sda = rig.edges(SCL), rig.edges(SDA)
    broken = _flip_data_bit(scl, sda, 2, 7, 3)      # command transfer: addr, waddr, count, op, p1, p2, p2, data0
    problems = decode_problems(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}), msgs)
    assert any("CRC-16" in p for p in problems), problems
    assert any("frames differ" in p for p in problems), problems


@pj.need_sigrok()
def test_atsha204a_selfcheck_model(tmp_path):
    """The judge's own controller against the device model: decodes,
    meets the timing, and every message gets its answer; a broken copy
    fails the decode."""
    assert WAKE_BLOCK == bytes([0x04, 0x11, 0x33, 0x43])            # the datasheet's example (KT31.2)
    msgs = messages()
    clk = RTL_CLK_HZ
    drive, t_end = controller_edges(msgs, clk)
    rig = LineRig(clk, drive)
    model = Atsha204aModel(msgs)
    rig.run([model], t_end)
    assert not model.errors, model.errors
    assert [k for _, k in model.answered].count("command") == len(msgs)
    scl, sda = rig.edges(SCL), rig.edges(SDA)
    assert not timing_problems(scl, sda, clk, msgs), timing_problems(scl, sda, clk, msgs)[:5]
    assert t_end <= rig.cycles(budget_ns(msgs) + TAIL)
    assert not decode_problems(rig.vcd(tmp_path / "m.vcd", PINS), msgs)
    broken = _flip_data_bit(scl, sda, 2, 7, 3)
    problems = decode_problems(rig.vcd(tmp_path / "mb.vcd", PINS, edges={"sda": broken}), msgs)
    assert any("CRC-16" in p for p in problems) and any("frames differ" in p for p in problems), problems
    # a controller that reads 2 ms before the execution time is over: the
    # model refuses the read and the timing check names the wait
    early = [Msg(0x30, 0, 0, b"", 3, 2, b"\x00\x00\x00\x09")]
    d2, t2 = controller_edges(early, clk)
    cmd_stop = _walk(d2[SCL], d2[SDA], None)[0][2]["stop"]
    shift = rig.cycles(2 * MS)
    d2 = {p: [(c if c <= cmd_stop else c - shift, v) for c, v in e] for p, e in d2.items()}
    r2 = LineRig(clk, d2)
    m2 = Atsha204aModel(early)
    r2.run([m2], t2 - shift)
    assert any("busy" in e for e in m2.errors), m2.errors
    assert any("W = 3 ms" in p for p in timing_problems(r2.edges(SCL), r2.edges(SDA), clk, early))


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,tim", [(pj.CLOCKS[0], "LIMITS"), (RTL_CLK_HZ, "LIMITS"),
                                         (pj.CLOCKS[0], "LIMITS_SU")])
def test_atsha204a_selfcheck_limits(clk_hz, tim, tmp_path):
    """The decoder and the device model accept a controller at every limit
    TASK.md gives (so neither is stricter than the sheet)."""
    msgs = messages()
    drive, t_end = controller_edges(msgs, clk_hz, globals()[tim])
    rig = LineRig(clk_hz, drive)
    model = Atsha204aModel(msgs)
    rig.run([model], t_end)
    assert not model.errors, model.errors
    assert [k for _, k in model.answered].count("command") == len(msgs)
    problems = timing_problems(rig.edges(SCL), rig.edges(SDA), clk_hz, msgs)
    assert not problems, problems[:5]
    problems = decode_problems(rig.vcd(tmp_path / "l.vcd", PINS), msgs)
    assert not problems, problems


def test_atsha204a_selfcheck_crc():
    """The CRC against the datasheet's wake block and cryptoauthlib's
    algorithm read as a register (no sigrok needed)."""
    assert crc16([0x04, 0x11]) == bytes([0x33, 0x43])
    m = rtl_message()
    assert m.cmd == bytes([0x07, 0x30, 0x00, 0x00, 0x00]) + crc16([0x07, 0x30, 0, 0, 0])
    assert len(messages()[-1].cmd) == 84                          # the I/O buffer limit (KT31.16)


@pj.need_sigrok()
def test_atsha204a_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    msgs = messages()[:2]
    rig, model, done = run_fw(pj.CLOCKS[0], msgs, str(null))
    assert outcome(rig, model, done, msgs)
    assert decode_problems(rig.vcd(tmp_path / "n.vcd", PINS), msgs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (at the board's
    50 MHz): one DevRev message, W = 1 ms, ending in idle."""
    msg = rtl_message()

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            problems = decode_problems(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), [msg])
        assert not problems, problems

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=msg.inbox(),
                cycles=int(round((budget_ns([msg]) + TAIL) * clk_hz / 1e9)),
                models=[Atsha204aModel([msg])], pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_atsha204a_rtl_case():
    """rtl_case() on the golden model at RTL_CLK_HZ, the way the RTL run
    uses it; the wire timing is checked here too (TASK.md)."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    msg = rtl_message()
    assert rig.out[0] == msg.outbox(), bytes(rig.out[0]).hex()
    problems = timing_problems(rig.edges(SCL), rig.edges(SDA), rig.clk_hz, [msg])
    assert not problems, problems[:8]
