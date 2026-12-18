"""Judge for catalogue protocol T2-46, eeprom24xx: Keyer as the I2C
controller of a 24xx serial EEPROM (the 24AA01/24LC01B class: 128 bytes,
8-byte pages, one word-address byte), judged by sigrok's `i2c` decoder with
`eeprom24xx` (chip=generic) stacked on it.

The firmware (eeprom24xx.s) takes write and read commands from thread 0's
inbox, does byte and page writes (split at the 8-byte page boundaries, each
followed by the 5 ms write cycle before the next START) and random or
sequential random reads, and puts the bytes it read in thread 0's outbox.
The judge plays the EEPROM on the pins: a Python model that ACKs, stores a
page write at STOP, refuses its control byte during the write cycle and
drives the read data on SDA.

Checks: fits (60 and 50 MHz, 256 words, --check-timing clean); decodes (the
eeprom24xx operations and the i2c layer equal what was asked, no warning,
the outbox holds what was read, the model refused nothing); timing
(UM10204 Standard-mode limits on the pads, tWC, SDA never driven high);
broken (an inverted data bit changes the decode); self-checks (the judge's
own controller waveform with the EEPROM model passes, a broken copy, a
controller that skips the write cycle and a halting firmware fail);
rtl_case.

Facts: facts.md (KT46.n); the writer's sheet is TASK.md.
"""

import functools
import os
import random
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "eeprom24xx.s"
SCL = 4                    # uio4, bench set (F-007)
SDA = 5                    # uio5
PINS = {"scl": SCL, "sda": SDA}
DEV = 0x50                 # 1010 000: control bytes A0 (write) and A1 (read), KT46.9
MEM = 128                  # KT46.8
PAGE = 8                   # KT46.10
STACK = ["i2c:scl=scl:sda=sda", "eeprom24xx:chip=generic"]

# Standard-mode minimums, ns (UM10204 Table 11, KT46.3)
F_PERIOD = 10_000          # fSCL <= 100 kHz: consecutive SCL edges of one direction
T_HD_STA = 4_000
T_LOW = 4_700
T_HIGH = 4_000
T_SU_STA = 4_700
T_SU_DAT = 250
T_SU_STO = 4_000
T_BUF = 4_700
T_VD = 3_450               # the model's SDA change after SCL falls: tVD;DAT, tVD;ACK max (KT46.4)
T_WC = 5_000_000           # tWC max (KT46.12): the model refuses its control byte for 5 ms after a write's STOP

# Run length (TASK.md "Run length"), ns
RUN_START = 200_000
RUN_PER_TRANSACTION = 150_000
RUN_PER_BYTE = 120_000
RUN_PER_WRITE = 6_000_000  # after every write transaction that is not the run's last


def initial_memory():
    rng = random.Random(4601)
    return [rng.randrange(256) for _ in range(MEM)]


def commands():
    """The host's commands, (op, addr, data or n). Fixed seed; covers a page
    write, a write split at a page boundary, a byte write, sequential and
    single-byte random reads, and a read of bytes never written."""
    rng = random.Random(46)

    def rbytes(n):
        return bytes(rng.randrange(256) for _ in range(n))

    a1 = rng.randrange(0, 16) * PAGE + 1                      # 5 bytes inside one page
    a2 = rng.randrange(2, 12) * PAGE - 2                       # 6 bytes over a page boundary
    a3 = rng.randrange(96, 128)                                # 1 byte
    a4 = rng.randrange(40, 80)                                 # never written
    return [("w", a1, rbytes(5)), ("r", a1 - 1, 7),
            ("w", a2, rbytes(6)), ("r", a2 - 1, 8),
            ("w", a3, rbytes(1)), ("r", a3, 1),
            ("r", a4, 3)]


def inbox_bytes(cmds):
    out = []
    for op, addr, x in cmds:
        if op == "w":
            out += [len(x), addr] + list(x)
        else:
            out += [0x80 | x, addr]
    return out


def expect(cmds, mem0):
    """What a correct firmware puts on the bus: (transactions, eeprom24xx
    operation texts, outbox, memory after). A transaction is ("w", addr,
    data) or ("r", addr, data read)."""
    mem = list(mem0)
    trans, ops, outbox = [], [], []
    for op, addr, x in cmds:
        if op == "w":
            i = 0
            while i < len(x):
                a = addr + i
                k = min(len(x) - i, PAGE - a % PAGE)
                chunk = bytes(x[i:i + k])
                mem[a:a + k] = list(chunk)
                trans.append(("w", a, chunk))
                i += k
        else:
            chunk = bytes(mem[addr:addr + x])
            trans.append(("r", addr, chunk))
            outbox += list(chunk)
    for kind, a, d in trans:
        if kind == "w":
            name = "Byte write" if len(d) == 1 else "Page write"
        else:
            name = "Random access read" if len(d) == 1 else "Sequential random read"
        ops.append("%s (addr=%02X, %d byte%s): %s" % (name, a, len(d), "" if len(d) == 1 else "s",
                                                      " ".join("%02X" % b for b in d)))
    return trans, ops, bytes(outbox), mem


def i2c_expect(trans):
    """The i2c decoder's address/data row for the transactions (its R/W bit
    annotations "Write"/"Read" left out)."""
    out = []
    for kind, a, d in trans:
        out += ["Start", "Address write: %02X" % DEV, "ACK", "Data write: %02X" % a, "ACK"]
        if kind == "w":
            for b in d:
                out += ["Data write: %02X" % b, "ACK"]
        else:
            out += ["Start repeat", "Address read: %02X" % DEV, "ACK"]
            for i, b in enumerate(d):
                out += ["Data read: %02X" % b, "ACK" if i < len(d) - 1 else "NACK"]
        out.append("Stop")
    return out


def run_ns(trans):
    t = RUN_START
    for i, (kind, _, d) in enumerate(trans):
        t += RUN_PER_TRANSACTION + RUN_PER_BYTE * (2 + len(d) + (1 if kind == "r" else 0))
        if kind == "w" and i < len(trans) - 1:
            t += RUN_PER_WRITE
    return t


def run_cycles(trans, clk_hz):
    return int(run_ns(trans) * clk_hz // 1_000_000_000)


# ---------------------------------------------------------------- the EEPROM model

class Eeprom:
    """A 24XX01 on the pins (KT46.8 to KT46.13), as model(rig): ACKs a
    control byte 1010xxxR unless its write cycle runs, takes a word address,
    stores the data bytes of a write at STOP (wrapping inside the page),
    drives the read data and its ACKs T_VD after SCL falls, moves on at the
    controller's ACK and stops at its NACK. It counts what the controller
    did wrong: control bytes refused, cycles the core drove SDA high."""

    def __init__(self, clk_hz, mem):
        self.mem = list(mem)
        self.tvd = max(1, int(round(T_VD * clk_hz / 1e9)))
        self.twc = int(round(T_WC * clk_hz / 1e9))
        self.busy_until = None
        self.ptr = 0
        self.prev = (1, 1)
        self.state = "idle"
        self.n = 0
        self.byte = 0
        self.rw = 0
        self.addr = 0
        self.buf = []
        self.cur = 0
        self.mack = 1
        self.drive = 1           # the level this model puts on SDA (1: released)
        self.pending = None      # (cycle, level): the next SDA change
        self.nacked = 0          # control bytes refused
        self.drove_high = 0      # cycles the core drove SDA high
        self.writes = []         # (addr, data) committed at STOP

    def __call__(self, rig):
        c = rig.cycle
        own = False
        if self.pending is not None and c >= self.pending[0]:
            own = self.pending[1] != self.drive
            self.drive = self.pending[1]
            rig.set_ext(SDA, self.drive)
            self.pending = None
        m = rig.m
        if (m.uio_oe >> SDA) & 1 and (m.uio_out >> SDA) & 1:
            self.drove_high += 1
        p = m.pad()
        scl, sda = (p >> SCL) & 1, (p >> SDA) & 1
        pscl, psda = self.prev
        self.prev = (scl, sda)
        if scl and pscl and sda != psda and not own:
            if sda == 0:
                self._start(c)
            else:
                self._stop(c)
        elif scl and not pscl:
            self._rise(sda)
        elif pscl and not scl:
            self._fall(c)

    def _later(self, c, v):
        self.pending = (c + self.tvd, v)

    def _start(self, c):
        self.pending = None if self.drive else (c, 1)
        self.state, self.n, self.byte = "ctrl", 0, 0

    def _stop(self, c):
        if self.state == "wdata" and self.buf:
            base = self.addr - self.addr % PAGE
            for i, b in enumerate(self.buf):
                self.mem[base + (self.addr + i) % PAGE] = b
            self.writes.append((self.addr, bytes(self.buf)))
            self.ptr = base + (self.addr + len(self.buf)) % PAGE
            self.busy_until = c + self.twc
        self.state, self.buf = "idle", []
        self.pending = None if self.drive else (c, 1)

    def _rise(self, sda):
        if self.state in ("ctrl", "waddr", "wdata"):
            if self.n < 8:
                self.byte = (self.byte << 1) | sda
            self.n += 1
        elif self.state == "rdata":
            if self.n == 8:
                self.mack = sda
            self.n += 1

    def _fall(self, c):
        st = self.state
        if st in ("ctrl", "waddr", "wdata"):
            if self.n == 8:
                b, ack = self.byte, True
                if st == "ctrl":
                    if (b >> 4) != 0xA or (self.busy_until is not None and c < self.busy_until):
                        ack = False
                        self.nacked += 1
                    self.rw = b & 1
                elif st == "waddr":
                    self.addr = self.ptr = b & (MEM - 1)
                    self.buf = []
                else:
                    self.buf.append(b)
                    if len(self.buf) > PAGE:            # the page rolls over (KT46.10)
                        self.buf = self.buf[1:]
                        self.addr = self.addr - self.addr % PAGE + (self.addr + 1) % PAGE
                if ack:
                    self._later(c, 0)
                else:
                    self.state = "ignore"
            elif self.n == 9:
                self.n, self.byte = 0, 0
                if st == "ctrl" and self.rw:
                    self.state = "rdata"
                    self.cur = self.mem[self.ptr]
                    self._later(c, (self.cur >> 7) & 1)
                    return
                self.state = {"ctrl": "waddr", "waddr": "wdata", "wdata": "wdata"}[st]
                self._later(c, 1)
        elif st == "rdata":
            if 1 <= self.n <= 7:
                self._later(c, (self.cur >> (7 - self.n)) & 1)
            elif self.n == 8:
                self._later(c, 1)
            elif self.n == 9:
                self.ptr = (self.ptr + 1) % MEM
                if self.mack == 0:
                    self.n = 0
                    self.cur = self.mem[self.ptr]
                    self._later(c, (self.cur >> 7) & 1)
                else:
                    self.state = "ignore"


# ---------------------------------------------------------------- the judge's own controller

NOMINAL = dict(low=5_000, high=5_000, dat=1_000, hd_sta=5_000, su_sta=5_000, su_sto=5_000,
               buf=20_000, wc=T_WC + 50_000)
# TASK.md's limits, met exactly: the decoders must read these too
AT_LIMITS = [dict(low=4_700, high=5_300, dat=20, hd_sta=4_000, su_sta=4_700, su_sto=4_000,
                  buf=4_700, wc=T_WC),          # SDA changes one cycle after SCL falls
             dict(low=6_000, high=4_000, dat=5_740, hd_sta=4_000, su_sta=4_700, su_sto=4_000,
                  buf=4_700, wc=T_WC),          # SDA changes 260 ns before SCL rises (250 ns: 12.5 cycles at 50 MHz)
             dict(low=25_000, high=25_000, dat=12_500, hd_sta=25_000, su_sta=25_000, su_sto=25_000,
                  buf=50_000, wc=T_WC)]         # 20 kHz


def controller_edges(trans, clk_hz, timing=None):
    """The judge's own controller (100 kHz with NOMINAL timing): SCL and the
    controller's SDA drive (released, 1, where the EEPROM answers). Times in
    ns after each SCL fall: `dat` the controller's SDA change, `low` the
    rise, `low + high` the next fall; a START holds `hd_sta`, a repeated
    START and a STOP set up `su_sta` and `su_sto` after their SCL rise; `buf`
    after a read's STOP and `wc` after a write's STOP before the next START.
    Returns ({scl, sda}, t_end in cycles)."""
    T = dict(NOMINAL, **(timing or {}))
    ev = []                      # (ns, pin, level)
    st = {"scl": 1, "sda": 1}
    t = [20_000]

    def put(dt, pin, v):
        if st[pin] != v:
            ev.append((t[0] + dt, pin, v))
            st[pin] = v

    def bit(v):
        put(T["dat"], "sda", v)
        put(T["low"], "scl", 1)
        put(T["low"] + T["high"], "scl", 0)
        t[0] += T["low"] + T["high"]

    def byte(b):
        for i in range(7, -1, -1):
            bit((b >> i) & 1)

    for kind, a, d in trans:
        put(0, "sda", 0)                     # S
        put(T["hd_sta"], "scl", 0)
        t[0] += T["hd_sta"]
        byte(DEV << 1)
        bit(1)
        byte(a)
        bit(1)
        if kind == "w":
            for b in d:
                byte(b)
                bit(1)
        else:
            put(T["dat"], "sda", 1)          # Sr
            put(T["low"], "scl", 1)
            put(T["low"] + T["su_sta"], "sda", 0)
            put(T["low"] + T["su_sta"] + T["hd_sta"], "scl", 0)
            t[0] += T["low"] + T["su_sta"] + T["hd_sta"]
            byte((DEV << 1) | 1)
            bit(1)
            for j in range(len(d)):
                byte(0xFF)
                bit(0 if j < len(d) - 1 else 1)
        put(T["dat"], "sda", 0)              # P
        put(T["low"], "scl", 1)
        put(T["low"] + T["su_sto"], "sda", 1)
        t[0] += T["low"] + T["su_sto"] + (T["wc"] if kind == "w" else T["buf"])
    ev.sort(key=lambda e: e[0])
    out = {"scl": [(0, 1)], "sda": [(0, 1)]}
    for ns, pin, v in ev:
        out[pin].append((int(round(ns * clk_hz / 1e9)), v))
    return out, int(round((t[0] + 20_000) * clk_hz / 1e9))


class _Pads:
    """The part of keyersim.Machine the EEPROM model reads, for a controller
    given as edge lists: the bus is the wired AND of the two."""

    uio_oe = 0
    uio_out = 0

    def __init__(self):
        self.scl, self.sda_c, self.ext = 1, 1, 1

    def pad(self):
        return (self.scl << SCL) | ((self.sda_c & self.ext) << SDA)


class _PadRig:
    def __init__(self):
        self.m = _Pads()
        self.cycle = 0

    def set_ext(self, pin, v):
        assert pin == SDA
        self.m.ext = v


def with_eeprom(ctrl, clk_hz, mem0):
    """Run the EEPROM model against a controller's edges, event by event:
    ({scl, sda} bus edges, the model)."""
    ee = Eeprom(clk_hz, mem0)
    rig = _PadRig()
    cev = sorted([(c, "scl", v) for c, v in ctrl["scl"][1:]] + [(c, "sda", v) for c, v in ctrl["sda"][1:]])
    bus = {"scl": [(0, 1)], "sda": [(0, 1)]}
    i = 0
    while i < len(cev) or ee.pending is not None:
        nxt = [cev[i][0]] if i < len(cev) else []
        if ee.pending is not None:
            nxt.append(ee.pending[0])
        c = min(nxt)
        while i < len(cev) and cev[i][0] == c:
            if cev[i][1] == "scl":
                rig.m.scl = cev[i][2]
            else:
                rig.m.sda_c = cev[i][2]
            i += 1
        rig.cycle = c
        ee(rig)
        if ee.pending is not None and ee.pending[0] <= c:      # a release due at once
            ee(rig)
        p = rig.m.pad()
        for name, pin in PINS.items():
            v = (p >> pin) & 1
            if bus[name][-1][1] != v:
                bus[name].append((c, v))
    return bus, ee


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(eeprom24xx operation texts, i2c address/data texts, problems)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "arning" in a.text or "rror" in a.text]
    ops = [a.text for a in anns if a.pd.startswith("eeprom24xx") and a.row == "Operations"]
    i2c = [a.text for a in anns if a.pd.startswith("i2c") and a.row == "Address/data"
           and a.text not in ("Write", "Read")]
    return ops, i2c, problems


def judge_recording(vcd, trans, ops):
    """Assert that a recording decodes to the transactions, with no warning."""
    got_ops, got_i2c, problems = decoded(vcd)
    assert not problems, ["%s: %s" % (a.row, a.text) for a in problems[:5]]
    assert got_ops == ops, "asked for\n  %s\nsigrok's eeprom24xx read\n  %s" % (
        "\n  ".join(ops), "\n  ".join(got_ops))
    want = i2c_expect(trans)
    assert got_i2c == want, "i2c layer: expected %s\nread %s" % (want, got_i2c)


def timing_problems(scl, sda, clk_hz, limit=20):
    """UM10204 Standard-mode minimums (KT46.3) and TASK.md's bus rules on the
    pad edges: [text, ...], empty when all hold. A measured interval in
    cycles is compared with the minimum in ns, exactly."""
    def ns(c):
        return c * 1e9 / clk_hz

    out = []

    def low(name, c0, c, lim):
        if c0 is not None and ns(c - c0) < lim - 1e-6:
            out.append("%s %.0f ns < %d ns, at cycle %d" % (name, ns(c - c0), lim, c))

    if scl[0][1] != 1 or sda[0][1] != 1:
        out.append("bus not idle at reset (SCL=%d SDA=%d)" % (scl[0][1], sda[0][1]))
    ev = sorted([(c, 0, v) for c, v in scl[1:]] + [(c, 1, v) for c, v in sda[1:]])
    lscl = 1
    in_tr = False
    last_stop = start_at = last_rise = last_fall = sda_change = None
    for k, (c, p, v) in enumerate(ev):
        if len(out) >= limit:
            break
        if k and ev[k - 1][0] == c and ev[k - 1][1] != p:
            out.append("SCL and SDA change in the same cycle %d" % c)
        if p == 0:
            lscl = v
            if not in_tr:
                out.append("SCL %s at cycle %d outside a transaction" % ("rises" if v else "falls", c))
            elif v:
                low("tLOW", last_fall, c, T_LOW)
                low("SCL rise-to-rise", last_rise, c, F_PERIOD)
                low("tSU;DAT", sda_change, c, T_SU_DAT)
                last_rise, sda_change = c, None
            else:
                low("tHD;STA", start_at, c, T_HD_STA)
                low("tHIGH", last_rise, c, T_HIGH)
                low("SCL fall-to-fall", last_fall, c, F_PERIOD)
                start_at, last_fall = None, c
        elif lscl == 0:
            if not in_tr:
                out.append("SDA moves at cycle %d outside a transaction" % c)
            sda_change = c
        elif v == 0:                          # START or repeated START
            if in_tr:
                low("tSU;STA", last_rise, c, T_SU_STA)
            else:
                low("tBUF", last_stop, c, T_BUF)
            in_tr, start_at = True, c
        else:                                 # STOP
            if not in_tr:
                out.append("SDA rises with SCL high at cycle %d outside a transaction" % c)
            else:
                low("tSU;STO", last_rise, c, T_SU_STO)
            in_tr, last_stop = False, c
            last_rise = last_fall = start_at = sda_change = None
    if in_tr and len(out) < limit:
        out.append("the recording ends inside a transaction")
    return out


def stops_starts(scl, sda):
    """(STOP cycles, START cycles, repeated STARTs included)."""
    ev = sorted([(c, 0, v) for c, v in scl[1:]] + [(c, 1, v) for c, v in sda[1:]])
    lscl = 1
    stops, starts = [], []
    for c, p, v in ev:
        if p == 0:
            lscl = v
        elif lscl:
            (starts if v == 0 else stops).append(c)
    return stops, starts


def write_cycle_problems(scl, sda, trans, clk_hz):
    """tWC (KT46.12): the START after each write's STOP comes at least 5 ms
    later."""
    stops, starts = stops_starts(scl, sda)
    firsts = []                               # the first START of each transaction
    for s in starts:
        if not firsts or any(firsts[-1] < x < s for x in stops):
            firsts.append(s)
    out = []
    for k, (kind, _, _) in enumerate(trans[:-1]):
        if kind == "w" and k + 1 < len(firsts) and k < len(stops):
            gap = (firsts[k + 1] - stops[k]) * 1e9 / clk_hz
            if gap < T_WC:
                out.append("START %.3f ms after the STOP of write %d (tWC 5 ms)" % (gap / 1e6, k))
    return out


def data_bit_window(scl, sda):
    """[c0, c1): from one cycle before the 20th SCL rise of the first
    transaction (bit 6 of its first data byte) to one cycle after that
    clock's fall, so the inverted SDA edges fall while SCL is low."""
    _, starts = stops_starts(scl, sda)
    rises = [c for c, v in scl if v == 1 and c > starts[0]]
    falls = [c for c, v in scl if v == 0 and c > rises[19]]
    return rises[19] - 1, falls[0] + 1


# ---------------------------------------------------------------- runs

def run_fw(clk_hz, path=None, cmds=None):
    """Run a firmware with the commands queued at once and the EEPROM model
    on the pins: (rig, model, transactions, ops texts, outbox, memory)."""
    cmds = cmds or commands()
    mem0 = initial_memory()
    trans, ops, outbox, mem = expect(cmds, mem0)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    ee = rig.add(Eeprom(clk_hz, mem0))
    rig.send(inbox_bytes(cmds))
    rig.run(cycles=run_cycles(trans, clk_hz))
    return rig, ee, trans, ops, outbox, mem


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet: no firmware handed in" % pj.fw_path(FW))


@functools.lru_cache(maxsize=None)
def fw_run(clk_hz):
    need_fw()
    return run_fw(clk_hz)


def timing_faults(report):
    return [ln for ln in report.splitlines() if ln.split() and ln.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_eeprom24xx_fits(clk_hz):
    need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    assert not timing_faults(report), timing_faults(report)
    if clk_hz == pj.CLOCKS[0]:              # and with no -D: the source's own CLK_HZ
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), pj.fw_path(FW),
                            "--check-timing"], capture_output=True, text=True, timeout=120)
        report = (p.stdout + p.stderr).strip()
        assert p.returncode == 0, report
        assert not timing_faults(report), timing_faults(report)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_eeprom24xx_decodes(clk_hz, tmp_path):
    rig, ee, trans, ops, outbox, mem = fw_run(clk_hz)
    assert ee.nacked == 0, "the EEPROM refused %d control bytes (a START inside the write cycle)" % ee.nacked
    judge_recording(rig.vcd(tmp_path / "ee.vcd", PINS), trans, ops)
    got = bytes(rig.out[0])
    assert got == outbox, "outbox %s; the reads returned %s" % (got.hex(), outbox.hex())
    assert ee.mem == mem, "the EEPROM's memory differs from the writes asked for"


def test_eeprom24xx_timing():
    """UM10204 Standard-mode limits on the pads (the decoders check none of
    them), the write cycle, and SDA never driven high."""
    clk = pj.CLOCKS[0]
    rig, ee, trans, _, _, _ = fw_run(clk)
    scl, sda = rig.edges(SCL), rig.edges(SDA)
    probs = timing_problems(scl, sda, clk)
    assert not probs, probs
    probs = write_cycle_problems(scl, sda, trans, clk)
    assert not probs, probs
    assert ee.drove_high == 0, "the core drove SDA high for %d cycles (SDA is open drain)" % ee.drove_high


@pj.need_sigrok()
def test_eeprom24xx_broken(tmp_path):
    rig, _, trans, ops, _, _ = fw_run(pj.CLOCKS[0])
    scl, sda = rig.edges(SCL), rig.edges(SDA)
    broken = pj.invert(sda, *data_bit_window(scl, sda))
    got_ops, _, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}))
    assert got_ops != ops


@pj.need_sigrok()
def test_eeprom24xx_selfcheck_model(tmp_path):
    """The judge's own controller with the EEPROM model: decodes, meets the
    timing, the model ends with the memory asked for; a broken copy, a
    controller that does not wait out the write cycle and a too-fast SCL
    are caught."""
    clk = pj.CLOCKS[0]
    trans, ops, outbox, mem = expect(commands(), initial_memory())
    ctrl, t_end = controller_edges(trans, clk)
    bus, ee = with_eeprom(ctrl, clk, initial_memory())
    assert ee.nacked == 0 and ee.mem == mem
    assert timing_problems(bus["scl"], bus["sda"], clk) == []
    assert write_cycle_problems(bus["scl"], bus["sda"], trans, clk) == []
    judge_recording(pj.write_vcd(tmp_path / "m.vcd", clk, bus, t_end), trans, ops)

    broken = dict(bus, sda=pj.invert(bus["sda"], *data_bit_window(bus["scl"], bus["sda"])))
    got_ops, _, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, broken, t_end))
    assert got_ops != ops

    hasty, t2 = controller_edges(trans, clk, dict(wc=1_000_000))
    hbus, hee = with_eeprom(hasty, clk, initial_memory())
    assert hee.nacked > 0 and write_cycle_problems(hbus["scl"], hbus["sda"], trans, clk)
    got_ops, _, problems = decoded(pj.write_vcd(tmp_path / "mh.vcd", clk, hbus, t2))
    assert problems and got_ops != ops

    for clk_l in pj.CLOCKS:                  # TASK.md's limits, met exactly, still decode
        for k, timing in enumerate(AT_LIMITS):
            c2, t3 = controller_edges(trans, clk_l, timing)
            b2, e2 = with_eeprom(c2, clk_l, initial_memory())
            assert e2.nacked == 0 and e2.mem == mem, timing
            assert timing_problems(b2["scl"], b2["sda"], clk_l) == [], timing
            assert write_cycle_problems(b2["scl"], b2["sda"], trans, clk_l) == [], timing
            judge_recording(pj.write_vcd(tmp_path / ("l%d_%d.vcd" % (k, clk_l)), clk_l, b2, t3), trans, ops)

    r = [c for c, v in bus["scl"] if v == 1]
    fast = [(c - 70 if c == r[3] else c, v) for c, v in bus["scl"]]       # one SCL low 1.2 us short
    assert any(p.startswith("tLOW") for p in timing_problems(fast, bus["sda"], clk))


@pj.need_sigrok()
def test_eeprom24xx_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, _, _, ops, outbox, _ = run_fw(pj.CLOCKS[0], str(null), commands()[:2])
    got_ops, _, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got_ops != ops
    assert bytes(rig.out[0]) != outbox


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: a sequential random read of 2
    bytes, then a page write of 3 bytes (the run ends after the write's
    STOP, so no write cycle is waited). The EEPROM model is on the wire, so
    the bench (which cannot run it) refuses the case."""
    clk = clk_hz
    cmds = [("r", 0x2E, 2), ("w", 0x41, b"\x5a\xc3\x0f")]
    mem0 = initial_memory()
    trans, ops, _, _ = expect(cmds, mem0)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            judge_recording(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), trans, ops)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox_bytes(cmds), models=[Eeprom(clk, mem0)],
                cycles=run_cycles(trans, clk), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_eeprom24xx_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    assert len(case["inbox"]) <= 16 and case["cycles"] < 200_000
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
