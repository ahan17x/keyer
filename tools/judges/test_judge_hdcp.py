"""Judge for catalogue protocol T2-27, `hdcp` (tier 2): HDCP authentication
register traffic on the HDMI DDC bus, read by sigrok's stacked decoder
`hdcp` on top of `i2c` at the pinned commit.

Keyer plays the HDCP Transmitter: the I2C master (controller) on the DDC
lines. The judge plays the HDCP Receiver, an I2C slave at 0x74/0x75 with
the HDCP 1.4 and HDCP 2.2 port registers (KT27 facts in facts.md), as a
Python model on the pins. The host gives the firmware one transaction at
a time (a read or a write of N bytes at an offset); the firmware runs it on
the bus and puts the bytes it read in its outbox. No cryptography: every
value comes from the host or from the receiver model.

What is checked:
- fits: 60 and 50 MHz (and the file's own CLK_HZ), at most 256 words,
  keyerasm --check-timing with no fault and no LATE, UNBOUNDED or LIMIT line;
- decodes: sigrok's `i2c` and `hdcp` read every transaction as sent, with no
  warning annotation;
- receives: the outbox holds the bytes the receiver returned and the
  receiver got the bytes the host asked written;
- timing: UM10204 Standard-mode timing and HDCP 2.2's 50 kHz floor, which
  the decoders do not check, on the recorded edges;
- broken: an edited recording does not decode to the same;
- self-checks without firmware.
"""

import collections
import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "hdcp.s"
SCL = 4                    # uio4 (pad 4), bench set F-007
SDA = 5                    # uio5 (pad 5)
PINS = {"scl": SCL, "sda": SDA}
ADDR7 = 0x3A               # KT27.1: 0x74 written as an 8-bit address with R/W = 0
STACK = ["i2c:scl=scl:sda=sda", "hdcp"]

# UM10204 Table 11, Standard-mode (KT27.10 to KT27.18), and HDCP 2.2's floor
# of 50 kHz (KT27.9), in ns.
T_HD_STA = 4000
T_LOW = 4700
T_HIGH = 4000
T_SU_STA = 4700
T_SU_DAT = 250
T_VD_DAT = 3450
T_SU_STO = 4000
T_BUF = 4700
PERIOD_MIN = 10000         # fSCL <= 100 kHz
PERIOD_MAX = 20000         # fSCL >= 50 kHz (HDCP 2.2)

RECV_DELAY_NS = 1000       # the receiver model changes SDA 1 us after SCL falls

# Run length (TASK.md): 200 us, plus per transaction 100 us and 180 us per
# byte on the wire (nine clocks at 50 kHz). After the receiver has seen the
# last STOP and the host's bytes are all taken, the judge records 200 us more.
RUN_BASE_NS = 200_000
RUN_TX_NS = 100_000
RUN_BYTE_NS = 180_000
TAIL_NS = 200_000

# The names sigrok's `hdcp` gives the port offsets and the HDCP 2.2 msg_id
# values (the pinned hdcp/pd.py, `write_items` and `msg_ids`).
NAMES = {
    0x00: "1.4 Bksv - Receiver KSV", 0x08: "1.4 Ri' - Link Verification",
    0x0a: "1.4 Pj' - Enhanced Link Verification", 0x10: "1.4 Aksv - Transmitter KSV",
    0x15: "1.4 Ainfo - Transmitter KSV", 0x18: "1.4 An - Session random number",
    0x20: "1.4 V'H0", 0x24: "1.4 V'H1", 0x28: "1.4 V'H2", 0x2c: "1.4 V'H3", 0x30: "1.4 V'H4",
    0x40: "1.4 Bcaps", 0x41: "1.4 Bstatus", 0x43: "1.4 KSV FIFO", 0x50: "HDCP2Version",
    0x60: "Write_Message", 0x70: "RxStatus", 0x80: "Read_Message",
}
MSG = {2: "AKE_Init", 3: "AKE_Send_Cert", 4: "AKE_No_stored_km", 5: "AKE_Stored_km",
       7: "AKE_Send_H_prime", 8: "AKE_Send_Pairing_Info", 9: "LC_Init", 10: "LC_Send_L_prime",
       11: "SKE_Send_Eks", 12: "RepeaterAuth_Send_ReceiverID_List", 15: "RepeaterAuth_Send_Ack",
       16: "RepeaterAuth_Stream_Manage", 17: "RepeaterAuth_Stream_Ready"}

Tx = collections.namedtuple("Tx", "kind off data")      # kind 'r' or 'w'; data: bytes read or written


# ---------------------------------------------------------------- the receiver's port

class Port:
    """The HDCP Receiver's port (KT27.3 to KT27.8): 256 offsets, auto-increment,
    except that reads at 0x43 (KSV FIFO) and 0x80 (Read_Message) stream
    their data and writes at 0x60 (Write_Message) collect a message, all
    without moving the offset."""

    def __init__(self, mem, ksv_fifo, read_msg):
        self.mem = list(mem)
        self.ksv_fifo = collections.deque(ksv_fifo)
        self.read_msg = collections.deque(read_msg)
        self.ptr = 0

    def read(self):
        if self.ptr == 0x43:
            return self.ksv_fifo.popleft() if self.ksv_fifo else 0
        if self.ptr == 0x80:
            return self.read_msg.popleft() if self.read_msg else 0     # KT27.8: stuffed with 0
        b = self.mem[self.ptr]
        self.ptr = (self.ptr + 1) & 0xFF
        return b

    def write(self, b):
        if self.ptr != 0x60:
            self.mem[self.ptr] = b
            self.ptr = (self.ptr + 1) & 0xFF


def ksv(rng):
    """A KSV: 40 bits, 20 of them ones (KT27.4), least significant byte first."""
    bits = [1] * 20 + [0] * 20
    rng.shuffle(bits)
    v = sum(b << i for i, b in enumerate(bits))
    return bytes((v >> (8 * i)) & 0xFF for i in range(5))


def scenario(seed=27):
    """(port contents, transactions without read data): one HDCP 1.4
    authentication with a repeater's second part, then HDCP 2.2 messages."""
    rng = random.Random(seed)
    rnd = lambda n: bytes(rng.randrange(256) for _ in range(n))  # noqa: E731
    mem = [0] * 256
    mem[0x00:0x05] = ksv(rng)                                   # Bksv
    mem[0x08:0x0a] = rnd(2)                                     # Ri'
    mem[0x0a] = rng.randrange(256)                              # Pj'
    mem[0x20:0x24] = rnd(4)                                     # V'.H0
    mem[0x40] = rng.choice([0x80, 0x82, 0x83]) | 0x40 | rng.choice([0, 0x20])   # Bcaps: HDMI, REPEATER
    count = rng.randint(1, 2)
    bstatus = count | (rng.randint(1, 7) << 8) | (rng.choice([0, 1]) << 12)
    mem[0x41], mem[0x42] = bstatus & 0xFF, bstatus >> 8
    mem[0x50] = rng.choice([0x04, 0x04, 0x00])                  # HDCP2Version
    pairing = bytes([8]) + rnd(16)                              # AKE_Send_Pairing_Info, 17 bytes
    rxstatus = len(pairing) | (rng.choice([0, 1]) << 10)
    mem[0x70], mem[0x71] = rxstatus & 0xFF, rxstatus >> 8
    fifo = b"".join(ksv(rng) for _ in range(count))
    txs = [
        ("r", 0x40, 1), ("r", 0x00, 5),
        ("w", 0x18, rnd(8)), ("w", 0x15, bytes([rng.choice([0, 2])])), ("w", 0x10, ksv(rng)),
        ("r", 0x08, 2), ("r", 0x41, 2), ("r", 0x0a, 1), ("r", 0x20, 4), ("r", 0x43, 5 * count),
        ("r", 0x50, 1),
        ("w", 0x60, bytes([2]) + rnd(8) + bytes([2, 0, 0])),    # AKE_Init, 12 bytes
        ("w", 0x60, bytes([9]) + rnd(8)),                       # LC_Init, 9 bytes
        ("r", 0x70, 2), ("r", 0x80, len(pairing)),
    ]
    return (mem, fifo, pairing), txs


def resolve(contents, txs):
    """[Tx] with the bytes each read returns, from a fresh port."""
    port = Port(*contents)
    out = []
    for kind, off, d in txs:
        port.ptr = off
        if kind == "r":
            out.append(Tx("r", off, bytes(port.read() for _ in range(d))))
        else:
            for b in d:
                port.write(b)
            out.append(Tx("w", off, bytes(d)))
    return out


def inbox(txs):
    """The host bytes: per transaction a header (bit 7 = read, bits 6:0 =
    byte count), the offset, and for a write the bytes."""
    out = []
    for t in txs:
        out += [(0x80 if t.kind == "r" else 0) | len(t.data), t.off]
        if t.kind == "w":
            out += list(t.data)
    return out


def hdcp_text(t):
    """The annotation sigrok's `hdcp` gives one transaction."""
    name = NAMES[t.off]
    v = t.data[0] | (t.data[1] << 8) if len(t.data) > 1 else t.data[0]
    if t.off == 0x41:
        return "%s, %s devices, depth %s, hdmi mode %s" % (name, v & 0x7f, (v >> 8) & 7, bool(v & 0x1000))
    if t.off == 0x70:
        return "%s, reauth %s, ready %s, length %s" % (name, bool(v & 0x800), bool(v & 0x400), v & 0x3ff)
    if t.off == 0x50:
        return "HDCP2" if t.data[0] & 4 else "NOT HDCP2"
    if t.off in (0x60, 0x80):
        return "%s, %s" % (name, MSG.get(t.data[0], "Invalid"))
    return name


def i2c_texts(t):
    """The `i2c` decoder's address/data row for one transaction."""
    out = ["Start", "Address write: %02X" % ADDR7, "Write", "ACK", "Data write: %02X" % t.off, "ACK"]
    if t.kind == "w":
        for b in t.data:
            out += ["Data write: %02X" % b, "ACK"]
    else:
        out += ["Start repeat", "Address read: %02X" % ADDR7, "Read", "ACK"]
        for i, b in enumerate(t.data):
            out += ["Data read: %02X" % b, "NACK" if i == len(t.data) - 1 else "ACK"]
    return out + ["Stop"]


def wire_bytes(t):
    return (2 if t.kind == "w" else 3) + len(t.data)


def run_ns(txs):
    return RUN_BASE_NS + sum(RUN_TX_NS + RUN_BYTE_NS * wire_bytes(t) for t in txs)


# ---------------------------------------------------------------- the receiver on the pins

class Receiver:
    """The HDCP Receiver as an I2C slave at 0x74/0x75 on the Rig's pins.
    Written against the Rig interface only (cycle, level, set_ext, cycles).
    It never holds SCL low. It drives SDA (low, or released to the pull-up)
    RECV_DELAY_NS after SCL falls: its ACKs and the bits of the bytes read.
    It records every transaction it saw, and problems: Keyer driving SDA
    high while the receiver pulls it low, or SCL rising before the
    receiver's change was due."""

    def __init__(self, contents, scl=SCL, sda=SDA):
        self.port = Port(*contents)
        self.scl, self.sda = scl, sda
        self.prev = None
        self.mode = "idle"          # idle, rx (byte from master), tx (byte to master), wait
        self.role = None            # addr, offset, data
        self.bit = 0
        self.shift = 0
        self.rw = 0
        self.ack = 1
        self.byte = 0
        self.out = 1                # level the receiver puts on SDA (1 = released)
        self.out_at = 0
        self.due = None             # (cycle, level) of a scheduled SDA change
        self.delay = None
        self.txs = []               # [Tx] seen: kind, offset, bytes
        self.cur = None
        self.stops = 0
        self.problems = []

    def drive(self, rig, v):
        self.out = v
        self.out_at = rig.cycle
        rig.set_ext(self.sda, v)

    def later(self, rig, v):
        self.due = (rig.cycle + self.delay, v)

    def __call__(self, rig):
        if self.delay is None:
            self.delay = max(1, rig.cycles(RECV_DELAY_NS))
        if self.due and rig.cycle >= self.due[0]:
            self.drive(rig, self.due[1])
            self.due = None
        scl, sda = rig.level(self.scl), rig.level(self.sda)
        if self.out == 0 and sda == 1 and rig.cycle - self.out_at >= 2 and len(self.problems) < 20:
            self.problems.append("cycle %d: SDA high while the receiver pulls it low "
                                 "(Keyer drives SDA high)" % rig.cycle)
        if self.prev is None:
            self.prev = (scl, sda)
            return
        pscl, psda = self.prev
        self.prev = (scl, sda)
        if pscl == 1 and scl == 1 and sda != psda:
            if sda == 0:                                   # START or repeated START
                self.mode, self.role, self.bit, self.shift = "rx", "addr", 0, 0
            else:                                          # STOP
                if self.cur is not None:
                    self.txs.append(Tx(self.cur.kind, self.cur.off, bytes(self.cur.data)))
                    self.cur = None
                self.stops += 1
                self.mode = "idle"
            return
        if pscl == 0 and scl == 1:
            if self.due:
                self.drive(rig, self.due[1])
                self.due = None
                if len(self.problems) < 20:
                    self.problems.append("cycle %d: SCL rose less than %d ns after it fell"
                                         % (rig.cycle, RECV_DELAY_NS))
            if self.mode == "rx" and self.bit < 8:
                self.shift = (self.shift << 1) | sda
            elif self.mode == "tx" and self.bit == 8:
                self.ack = sda
            self.bit += 1
            return
        if pscl == 1 and scl == 0:
            if self.mode == "rx":
                if self.bit == 8:
                    self.byte_in(rig)
                elif self.bit == 9:
                    self.bit, self.shift = 0, 0
                    if self.role == "addr" and self.rw == 1:
                        self.mode = "tx"
                        self.load(rig)
                    else:
                        self.later(rig, 1)
                        self.role = "offset" if self.role == "addr" else "data"
            elif self.mode == "tx":
                if self.bit < 8:
                    self.later(rig, (self.byte >> (7 - self.bit)) & 1)
                elif self.bit == 8:
                    self.later(rig, 1)                     # the master's ACK slot
                elif self.bit == 9:
                    if self.ack == 0:
                        self.load(rig)
                    else:
                        self.mode = "wait"
                        self.later(rig, 1)

    def load(self, rig):
        self.byte = self.port.read()
        self.cur.data.append(self.byte)
        self.bit = 0
        self.later(rig, (self.byte >> 7) & 1)

    def byte_in(self, rig):
        b = self.shift
        if self.role == "addr":
            if b >> 1 != ADDR7:
                self.mode = "wait"                         # not this device: no ACK
                return
            self.rw = b & 1
            if self.rw == 0:
                if self.cur is not None:                   # a new write after Sr: close the old one
                    self.txs.append(Tx(self.cur.kind, self.cur.off, bytes(self.cur.data)))
                self.cur = Tx("w", None, bytearray())
            elif self.cur is not None and self.cur.kind == "w" and not self.cur.data:
                self.cur = Tx("r", self.cur.off, bytearray())
            else:
                self.cur = Tx("r", self.port.ptr, bytearray())
        elif self.role == "offset":
            self.port.ptr = b
            self.cur = Tx(self.cur.kind, b, self.cur.data)
        else:
            self.port.write(b)
            self.cur.data.append(b)
        self.later(rig, 0)                                 # ACK


# ---------------------------------------------------------------- the judge's own waveform

def model_bus(txs, clk_hz, rate=100_000, gap_ns=20_000, master_only=False, **tm):
    """Edges {'scl': [...], 'sda': [...]} and the end cycle of the bus both
    sides make for `txs`. By default the clock is half low, half high at
    `rate`, SDA changes 1 us after SCL falls and START, Sr and STOP are
    spaced by half a period; `tm` overrides the master's times in ns
    (low, high, hold, hd_sta, su_sta, su_sto). The receiver's bits always
    change RECV_DELAY_NS after SCL falls. With master_only, SDA is what the
    master alone drives (released, 1, on the bits the receiver sends)."""
    half = 1e9 / rate / 2
    low, high = tm.get("low", half), tm.get("high", half)
    hold = tm.get("hold", RECV_DELAY_NS)
    hd_sta, su_sta, su_sto = (tm.get(k, half) for k in ("hd_sta", "su_sta", "su_sto"))
    ev = []                      # (ns, scl, sda)
    t = [gap_ns]
    st = {"scl": 1, "sda": 1}

    def put(dt, **kw):
        t[0] += dt
        st.update(kw)
        ev.append((t[0], st["scl"], st["sda"]))

    def bit(v, slave=False):     # SCL is low at entry; leaves SCL low
        h = RECV_DELAY_NS if slave else hold
        put(h, sda=1 if (slave and master_only) else v)
        put(low - h, scl=1)
        put(high, scl=0)

    def byte(b, ack, reading=False):
        for i in range(8):
            bit((b >> (7 - i)) & 1, slave=reading)
        bit(ack, slave=not reading)

    for tx in txs:
        put(0, sda=0)                                    # START
        put(hd_sta, scl=0)
        byte(ADDR7 << 1, 0)
        byte(tx.off, 0)
        if tx.kind == "w":
            for b in tx.data:
                byte(b, 0)
        else:
            put(hold, sda=1)                             # Sr
            put(low - hold, scl=1)
            put(su_sta, sda=0)
            put(hd_sta, scl=0)
            byte((ADDR7 << 1) | 1, 0)
            for i, b in enumerate(tx.data):
                byte(b, 1 if i == len(tx.data) - 1 else 0, reading=True)
        put(hold, sda=0)                                 # STOP
        put(low - hold, scl=1)
        put(su_sto, sda=1)
        put(gap_ns)
    k = clk_hz / 1e9
    edges = {"scl": [(0, 1)], "sda": [(0, 1)]}
    for ns, scl, sda in ev:
        c = int(round(ns * k))
        for n, v in (("scl", scl), ("sda", sda)):
            if edges[n][-1][1] != v:
                edges[n].append((c, v))
    return edges, int(round(t[0] * k))


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(hdcp texts, i2c address/data texts, problems)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "arning" in a.text or "rror" in a.text]
    hd = [a.text for a in anns if a.pd.startswith("hdcp")]
    i2 = [a.text for a in anns if a.pd.startswith("i2c") and a.row.lower().startswith("addr")]
    return hd, i2, problems


def expect(txs):
    return [hdcp_text(t) for t in txs], [x for t in txs for x in i2c_texts(t)]


def timing_problems(scl, sda, clk_hz):
    """UM10204 Standard-mode timing and HDCP 2.2's 50 kHz floor on the
    bus edges ([(cycle, level)] of SCL and SDA, both starting at cycle 0
    high). Returns a list of problems (empty when the bus is clean)."""
    ns = lambda c: c * 1e9 / clk_hz   # noqa: E731
    ev = sorted([(c, "scl", v) for c, v in scl[1:]] + [(c, "sda", v) for c, v in sda[1:]])
    out = []

    def bad(c, what):
        if len(out) < 30:
            out.append("cycle %d (%.3f us): %s" % (c, ns(c) / 1000, what))

    if scl[0][1] != 1 or sda[0][1] != 1:
        bad(0, "the bus does not start idle (SCL and SDA high)")
    lv = {"scl": 1, "sda": 1}
    in_tx = False
    last_stop = None
    last_fall = last_rise = None
    start_at = None              # an S or Sr waiting for its SCL fall
    rises = []                   # SCL rises since the last S or Sr
    low_change = None            # last SDA change while SCL is low
    i = 0
    while i < len(ev):
        c = ev[i][0]
        same = [e for e in ev[i:] if e[0] == c]
        i += len(same)
        names = {n for _, n, _ in same}
        if names == {"scl", "sda"}:
            bad(c, "SCL and SDA change in the same cycle")
        for _, n, v in same:
            if lv[n] == v:
                continue
            lv[n] = v
            if n == "sda":
                if lv["scl"] == 1 and "scl" not in names:
                    if v == 0:                                       # S or Sr
                        if in_tx:
                            if last_rise is not None and ns(c - last_rise) < T_SU_STA:
                                bad(c, "Sr %.0f ns after SCL rose (tSU;STA >= %d)" % (ns(c - last_rise), T_SU_STA))
                        else:
                            if last_stop is not None and ns(c - last_stop) < T_BUF:
                                bad(c, "START %.0f ns after STOP (tBUF >= %d)" % (ns(c - last_stop), T_BUF))
                            in_tx = True
                        start_at = c
                        rises = []
                    else:                                            # P
                        if not in_tx:
                            bad(c, "STOP with no START")
                        if last_rise is not None and ns(c - last_rise) < T_SU_STO:
                            bad(c, "STOP %.0f ns after SCL rose (tSU;STO >= %d)" % (ns(c - last_rise), T_SU_STO))
                        in_tx = False
                        last_stop = c
                        rises = []
                elif lv["scl"] == 0 and "scl" not in names:
                    if last_fall is not None and ns(c - last_fall) > T_VD_DAT:
                        bad(c, "SDA changed %.0f ns after SCL fell (tVD;DAT <= %d)" % (ns(c - last_fall), T_VD_DAT))
                    low_change = c
            else:
                if not in_tx:
                    bad(c, "SCL changes outside START ... STOP")
                if v == 1:
                    if last_fall is not None and ns(c - last_fall) < T_LOW:
                        bad(c, "SCL low for %.0f ns (tLOW >= %d)" % (ns(c - last_fall), T_LOW))
                    if low_change is not None and ns(c - low_change) < T_SU_DAT:
                        bad(c, "SDA changed %.0f ns before SCL rose (tSU;DAT >= %d)" % (ns(c - low_change), T_SU_DAT))
                    if rises:
                        p = ns(c - rises[-1])
                        if p < PERIOD_MIN or p > PERIOD_MAX:
                            bad(c, "SCL period %.0f ns (%d to %d ns: 50 to 100 kHz)" % (p, PERIOD_MIN, PERIOD_MAX))
                    rises.append(c)
                    last_rise = c
                    low_change = None
                else:
                    if last_rise is not None and ns(c - last_rise) < T_HIGH:
                        bad(c, "SCL high for %.0f ns (tHIGH >= %d)" % (ns(c - last_rise), T_HIGH))
                    if start_at is not None:
                        if ns(c - start_at) < T_HD_STA:
                            bad(c, "SCL fell %.0f ns after START (tHD;STA >= %d)" % (ns(c - start_at), T_HD_STA))
                        start_at = None
                        rises = []
                    last_fall = c
                    low_change = None
    if in_tx or lv["scl"] != 1 or lv["sda"] != 1:
        bad(ev[-1][0] if ev else 0, "the recording ends inside a transaction (no STOP, or a line low)")
    return out


# ---------------------------------------------------------------- running the firmware

_RUNS = {}


def need_fw(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist yet: the firmware under test is missing "
                    "(write hdcp.s, or set KEYER_FW_DIR to its directory)" % p)
    return p


def run_fw(clk_hz, path=None, seed=27):
    """Run the scenario on the golden model. Returns (rig, receiver, txs)."""
    key = (clk_hz, path, seed)
    if key in _RUNS:
        return _RUNS[key]
    p = need_fw(path)
    contents, plan = scenario(seed)
    txs = resolve(contents, plan)
    rig = pj.Rig(p, clk_hz)
    rig.send(inbox(txs))
    rx = rig.add(Receiver(contents))
    limit = rig.cycles(run_ns(txs))
    rig.run(until=lambda r: rx.stops >= len(txs) and not r.pending(), limit=limit)
    tail = min(rig.cycles(TAIL_NS), max(0, limit - rig.cycle))
    rig.run(cycles=tail)
    _RUNS[key] = (rig, rx, txs)
    return _RUNS[key]


def _fits(clk_hz):
    """(passed, report): keyerasm --check-timing at clk_hz (None: the
    file's own CLK_HZ) with no fault and no LATE, UNBOUNDED or LIMIT line,
    waived or not."""
    path = need_fw()
    if clk_hz is None:
        cmd = [sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"), path,
               "--check-timing"]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        ok, report = p.returncode == 0, (p.stdout + p.stderr).strip()
    else:
        ok, report = pj.check_timing(path, clk_hz)
    if re.search(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", report, re.M):
        ok = False
    return ok, report


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (None,))
def test_hdcp_fits(clk_hz):
    path = need_fw()
    with open(path) as f:
        src = f.read()
    assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", src, re.M | re.I), \
        "hdcp.s must define .equ CLK_HZ, 60000000"
    _, _, words = pj.assemble(path, clk_hz or pj.CLOCKS[0])
    assert words <= 256, "%d words" % words
    ok, report = _fits(clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_hdcp_decodes(clk_hz, tmp_path):
    rig, rx, txs = run_fw(clk_hz)
    hd, i2, problems = decoded(rig.vcd(tmp_path / "d.vcd", PINS))
    want_hd, want_i2 = expect(txs)
    assert not problems, problems[:5]
    assert i2 == want_i2, "i2c read\n%s\nexpected\n%s" % (i2[:60], want_i2[:60])
    assert hd == want_hd, "hdcp read %s, expected %s" % (hd, want_hd)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_hdcp_receives(clk_hz):
    """The outbox holds the bytes the receiver returned, in order, and the
    receiver saw exactly the transactions the host asked for."""
    rig, rx, txs = run_fw(clk_hz)
    want = b"".join(t.data for t in txs if t.kind == "r")
    got = bytes(rig.out[0])
    assert got == want, "outbox %s, expected %s" % (got.hex(), want.hex())
    assert rx.txs == txs, "the receiver saw %s, expected %s" % (rx.txs, txs)
    assert not rx.problems, rx.problems[:5]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_hdcp_timing(clk_hz):
    rig, rx, txs = run_fw(clk_hz)
    probs = timing_problems(rig.edges(SCL), rig.edges(SDA), rig.clk_hz)
    assert not probs, "\n".join(probs[:15])
    assert not rx.problems, rx.problems[:5]


@pj.need_sigrok()
def test_hdcp_broken(tmp_path):
    rig, rx, txs = run_fw(pj.CLOCKS[0])
    sda = rig.edges(SDA)
    rises = [c for c, v in rig.edges(SCL) if v == 1 and c > 0]
    falls = [c for c, v in rig.edges(SCL) if v == 0 and c > 0]
    assert len(rises) >= 16, "too few SCL clocks to break"
    r = rises[15]                                  # the 16th clock: bit 1 of the first offset
    f = next(x for x in falls if x > r)
    broken = pj.invert(sda, r - rig.cycles(100), f + 1)
    hd, i2, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}))
    assert (hd, i2) != expect(txs)


@pj.need_sigrok()
def test_hdcp_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    contents, plan = scenario()
    txs = resolve(contents, plan)
    edges, t_end = model_bus(txs, clk)
    assert timing_problems(edges["scl"], edges["sda"], clk) == []
    hd, i2, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, edges, t_end))
    want_hd, want_i2 = expect(txs)
    assert not problems, problems[:5]
    assert i2 == want_i2
    assert hd == want_hd
    assert len(set(want_hd)) >= 12                 # the scenario reaches most registers
    rises = [c for c, v in edges["scl"] if v == 1]
    r = rises[16]                                  # rises[0] is the level at cycle 0
    f = next(c for c, v in edges["scl"] if v == 0 and c > r)
    broken = pj.invert(edges["sda"], r - 6, f + 1)
    hd, i2, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"scl": edges["scl"], "sda": broken}, t_end))
    assert (hd, i2) != (want_hd, want_i2)
    # The timing check sees a bus that is too fast, and one with a short tBUF.
    fast, _ = model_bus(txs[:2], clk, rate=125_000)
    assert any("period" in p for p in timing_problems(fast["scl"], fast["sda"], clk))
    tight, _ = model_bus(txs[:2], clk, gap_ns=3000)
    assert any("tBUF" in p for p in timing_problems(tight["scl"], tight["sda"], clk))
    slow, _ = model_bus(txs[:1], clk, rate=40_000)
    assert any("period" in p or "tVD" in p for p in timing_problems(slow["scl"], slow["sda"], clk))


@pj.need_sigrok()
@pytest.mark.parametrize("limits", [
    dict(low=4700, high=5300, hold=17, hd_sta=4000, su_sta=4700, su_sto=4000, gap_ns=4700),
    dict(rate=50_000, hold=3450, hd_sta=4000, su_sta=4700, su_sto=4000, gap_ns=4700),
    dict(rate=50_000, hold=3450, gap_ns=200_000),
])
def test_hdcp_selfcheck_limits(limits, tmp_path):
    """The bus at the limits TASK.md gives (fastest clock with the shortest
    hold, START/STOP times and bus-free time; slowest clock with the latest
    data change) passes the timing check and sigrok decodes it."""
    clk = pj.CLOCKS[0]
    contents, plan = scenario()
    txs = resolve(contents, plan)[:8]
    edges, t_end = model_bus(txs, clk, **limits)
    assert timing_problems(edges["scl"], edges["sda"], clk) == []
    hd, i2, problems = decoded(pj.write_vcd(tmp_path / "l.vcd", clk, edges, t_end))
    assert not problems and (hd, i2) == expect(txs)


@pj.need_sigrok()
def test_hdcp_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, rx, txs = run_fw(pj.CLOCKS[0], str(null))
    hd, i2, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert (hd, i2) != expect(txs)
    assert hd == [] and rig.out[0] == []


def test_hdcp_selfcheck_receiver():
    """The receiver model, driven by the judge's own master (the same
    waveform with SDA released wherever the receiver drives), makes the
    judge's whole-bus waveform and sees the scenario's transactions."""
    clk = pj.CLOCKS[0]
    contents, plan = scenario()
    txs = resolve(contents, plan)
    full, t_end = model_bus(txs, clk)
    master, _ = model_bus(txs, clk, master_only=True)
    bus = _Bus(clk, master)
    rx = Receiver(contents)
    bus.play(rx, t_end)
    assert rx.txs == txs
    assert not rx.problems, rx.problems[:5]
    assert bus.edges == full


class _Bus:
    """A stand-in for the Rig interface (cycle, level, set_ext, cycles) for
    the receiver self-check: the master's SCL and SDA play from edge lists,
    the receiver adds its SDA, the bus is the wired AND."""

    def __init__(self, clk_hz, master):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.ext = 1
        self.master = master
        self.lv = {"scl": 1, "sda": 1}

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def ns(self, c):
        return c * 1e9 / self.clk_hz

    def level(self, pin):
        return self.lv["scl"] if pin == SCL else (self.lv["sda"] & self.ext)

    def set_ext(self, pin, v):
        assert pin == SDA, "the receiver drives only SDA"
        self.ext = v

    def play(self, model, t_end):
        ev = sorted((c, n, v) for n in ("scl", "sda") for c, v in self.master[n][1:])
        self.edges = {"scl": [(0, 1)], "sda": [(0, 1)]}
        i = 0
        for c in range(t_end):
            self.cycle = c
            while i < len(ev) and ev[i][0] <= c:
                self.lv[ev[i][1]] = ev[i][2]
                i += 1
            model(self)
            for n, pin in (("scl", SCL), ("sda", SDA)):
                v = self.level(pin)
                if self.edges[n][-1][1] != v:
                    self.edges[n].append((c, v))


# ---------------------------------------------------------------- the RTL and bench case

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: read Bstatus, write Ainfo.
    The receiver model is the other side of the bus, so the bench (which
    runs no model) refuses this case; the RTL run uses it."""
    contents, _ = scenario()
    plan = [("r", 0x41, 2), ("w", 0x15, bytes([0x02]))]
    txs = resolve(contents, plan)
    want_hd, want_i2 = expect(txs)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            hd, i2, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not problems, problems[:5]
        assert i2 == want_i2, "i2c read %s, expected %s" % (i2, want_i2)
        assert hd == want_hd, "hdcp read %s, expected %s" % (hd, want_hd)

    cycles = int(round(run_ns(txs) * clk_hz / 1e9))
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=inbox(txs), models=[Receiver(contents)],
                cycles=cycles, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_hdcp_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    need_fw()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
