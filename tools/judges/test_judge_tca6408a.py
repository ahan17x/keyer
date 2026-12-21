"""Judge for catalogue protocol T2-36, `tca6408a` (tier 2): Keyer is the I2C
controller (master) of a Texas Instruments TCA6408A 8-bit I/O expander. The
host asks for register writes and register reads; the firmware runs them on
SCL (uio4) and SDA (uio5), open drain, at 100 kHz (Standard-mode), and puts
every byte it reads into its outbox. The judge's Python model is the
expander (two of them, at 0x20 and 0x21): it acknowledges, keeps the four
registers and answers reads. sigrok's `i2c` decoder with `tca6408a` stacked
on it reads the recording.

Facts (facts.md): KT36.1-KT36.23. The task sheet is TASK.md.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "tca6408a.s"
SCL, SDA = 4, 5                      # uio4, uio5 (bench set, F-007)
PINS = {"scl": SCL, "sda": SDA}
STACK = ["i2c:scl=scl:sda=sda", "tca6408a"]
BUS_HZ = 100_000                     # Standard-mode, KT36.3, KT36.4
EXT = {0x20: 0x5A, 0x21: 0xC3}       # the model's P-port input levels (KT36.15, KT36.18)
RESP_NS = 300                        # the model drives SDA 300 ns after SCL falls (KT36.20: at most 1 us)
LEAD_US = 100                        # run length: 100 us + 500 us per transaction (TASK.md)
TXN_US = 500

# sigrok's tca6408a texts (the decoder's handle_write_reg and handle_reg_0x0N)
REG_NAME = {0: "Input port", 1: "Output port", 2: "Polarity inversion register",
            3: "Configuration register"}
REG_VALUE = {0: "State of inputs: %02X", 1: "Outputs set: %02X", 2: "Polarity inverted: %02X",
             3: "Configuration: %02X"}

# Standard-mode limits in ns (KT36.4-KT36.8, UM10204 Table 11, TCA6408A 6.6)
T_HIGH, T_LOW, T_PERIOD = 4000, 4700, 10000
T_HD_STA, T_SU_STA, T_SU_STO, T_BUF, T_SU_DAT = 4000, 4700, 4000, 4700, 250


# ---------------------------------------------------------------- messages

def messages(seed=36, n=14):
    """Transactions: ("w", addr, reg, value) or ("r", addr, reg). The first
    sets the configuration register; every register is written and read."""
    rng = random.Random(seed)
    t = [("w", 0x20, 3, rng.randrange(256)), ("w", 0x21, 1, rng.randrange(256)),
         ("w", 0x20, 2, rng.randrange(256)), ("r", 0x20, 0), ("r", 0x21, 1),
         ("r", 0x20, 2), ("r", 0x21, 3)]
    while len(t) < n:
        a = 0x20 + rng.randrange(2)
        if rng.randrange(2):
            t.append(("w", a, 1 + rng.randrange(3), rng.randrange(256)))
        else:
            t.append(("r", a, rng.randrange(4)))
    return t


def host_bytes(txns):
    """The inbox bytes: a command (bit 7 read, bit 6 ADDR, bits 1:0 register)
    and, for a write, the value."""
    out = []
    for x in txns:
        cmd = ((x[1] & 1) << 6) | x[2]
        if x[0] == "w":
            out += [cmd, x[3]]
        else:
            out += [0x80 | cmd]
    return out


class Regs:
    """One TCA6408A's registers (KT36.16, KT36.18, KT36.19): defaults FF, 00, FF for the
    output, polarity and configuration registers; the input port reads the
    pin levels (the output register on pins configured as outputs, the
    external level on inputs), inverted where an input's polarity bit is 1."""

    def __init__(self, ext):
        self.ext, self.out, self.pol, self.cfg, self.ptr = ext, 0xFF, 0x00, 0xFF, 0

    def read(self, reg):
        if reg == 0:
            pins = (self.out & ~self.cfg) | (self.ext & self.cfg)
            return (pins ^ (self.pol & self.cfg)) & 0xFF
        return [None, self.out, self.pol, self.cfg][reg & 3]

    def write(self, reg, v):
        if reg == 1:
            self.out = v
        elif reg == 2:
            self.pol = v
        elif reg == 3:
            self.cfg = v


def expected(txns):
    """(tca6408a texts, i2c Address/data texts, outbox bytes) for a list of
    transactions on the model's two expanders."""
    dev = {a: Regs(e) for a, e in EXT.items()}
    tca, i2c, out = [], [], []
    for x in txns:
        kind, a, r = x[:3]
        i2c += ["Start", "Address write: %02X" % a, "Write", "ACK", "Data write: %02X" % r, "ACK"]
        if kind == "w":
            v = x[3]
            dev[a].write(r, v)
            i2c += ["Data write: %02X" % v, "ACK", "Stop"]
        else:
            v = dev[a].read(r)
            out.append(v)
            i2c += ["Start repeat", "Address read: %02X" % a, "Read", "ACK", "Data read: %02X" % v,
                    "NACK", "Stop"]
        tca += [REG_NAME[r], REG_VALUE[r] % v]
    return tca, i2c, out


def run_cycles(clk_hz, n):
    return int(round((LEAD_US + TXN_US * n) * clk_hz / 1e6))


# ---------------------------------------------------------------- the expander

class Tca6408a:
    """The judge's line model of two TCA6408As (addresses 0x20 and 0x21) on
    the bus, written against the Rig interface (rig.cycle, rig.level,
    rig.set_ext, rig.cycles, and rig.m only to see whether the core drives a
    line high). It acknowledges its address, the command byte and written
    data, sends a register on a read until the controller does not
    acknowledge, and never stretches the clock (KT36.21, unverified). It changes SDA
    RESP_NS after SCL falls. `errors` lists what it saw go wrong; `log` the
    register traffic."""

    def __init__(self, ext=None):
        self.dev = {a: Regs(e) for a, e in (ext or EXT).items()}
        self.prev = None
        self.state = "idle"
        self.due = None              # (cycle, SDA level) to apply
        self.pull = False
        self.errors, self.log = [], []
        self.resp = None
        self.high_seen = set()

    def _sda(self, rig, level):
        self.pull = not level
        rig.set_ext(SDA, 1 if level else 0)

    def _drive(self, rig, level):
        self.due = (rig.cycle + self.resp, level)

    def __call__(self, rig):
        if self.resp is None:
            self.resp = max(1, rig.cycles(RESP_NS))
        now = rig.cycle
        m = getattr(rig, "m", None)
        if m is not None and hasattr(m, "uio_oe"):
            for name, p in PINS.items():
                if (m.uio_oe & m.uio_out) >> p & 1 and name not in self.high_seen:
                    self.high_seen.add(name)
                    self.errors.append("cycle %d: the core drives %s high (not open drain)" % (now, name.upper()))
        scl, sda = rig.level(SCL), rig.level(SDA)
        if self.pull and sda:
            self.errors.append("cycle %d: SDA high while the expander pulls it low" % now)
        if self.prev is None:
            self.prev = (scl, sda)
            return
        pscl, psda = self.prev
        self.prev = (scl, sda)
        if self.due is not None and now >= self.due[0]:
            if scl:
                self.errors.append("cycle %d: SCL rose before the expander could change SDA" % now)
            else:
                self._sda(rig, self.due[1])
            self.due = None
        if scl and pscl and psda and not sda:              # START or repeated START
            self.state, self.phase, self.bits, self.byte = "rx", "addr", 0, 0
            self.addr = None
            return
        if scl and pscl and not psda and sda:              # STOP
            self.state = "idle"
            return
        if scl and not pscl:                               # SCL rising: sample
            if self.state == "rx" and self.bits < 8:
                self.byte = (self.byte << 1) | sda
                self.bits += 1
            elif self.state == "tx":
                self.bits += 1
                if self.bits == 9:
                    self.acked = not sda
            return
        if pscl and not scl:                               # SCL falling: act
            if self.state == "rx" and self.bits == 8:
                self._got_byte(rig)
            elif self.state == "ack":
                if self.next == "tx":
                    self._load(rig)
                else:
                    self.state, self.phase, self.bits, self.byte = "rx", self.next, 0, 0
                    self._drive(rig, 1)
            elif self.state == "tx":
                if self.bits < 8:
                    self._drive(rig, (self.value >> (7 - self.bits)) & 1)
                elif self.bits == 8:
                    self._drive(rig, 1)
                elif self.acked:
                    self._load(rig)
                else:
                    self.state = "idle"

    def _got_byte(self, rig):
        b = self.byte
        if self.phase == "addr":
            a = b >> 1
            if a not in self.dev:
                self.state = "idle"                        # not ours: no acknowledge
                return
            self.addr = a
            self.next = "tx" if b & 1 else "cmd"
        elif self.phase == "cmd":
            self.dev[self.addr].ptr = b
            self.next = "data"
        else:
            d = self.dev[self.addr]
            d.write(d.ptr, b)
            self.log.append(("w", self.addr, d.ptr, b))
            self.next = "data"
        self.state = "ack"
        self._drive(rig, 0)

    def _load(self, rig):
        d = self.dev[self.addr]
        self.value = d.read(d.ptr) if d.ptr <= 3 else 0xFF
        self.log.append(("r", self.addr, d.ptr, self.value))
        self.state, self.bits = "tx", 0
        self._drive(rig, (self.value >> 7) & 1)


# ---------------------------------------------------------------- the judge's own controller

def controller_edges(txns, clk_hz, bus_hz=BUS_HZ, lead_us=20):
    """The judge's own controller: [(cycle, pin, level)] of what it drives
    (1 = released). A bit is four quarters: SDA changes one quarter after SCL
    falls, SCL is low two quarters and high two."""
    q = clk_hz / bus_hz / 4
    ev = []
    t = [lead_us * 1e-6 * clk_hz]

    def at(dq, pin, v):
        ev.append((int(round(t[0] + dq * q)), pin, v))

    def bit(v):
        at(1, SDA, v)
        at(2, SCL, 1)
        at(4, SCL, 0)
        t[0] += 4 * q

    def byte(b, ack=1):
        for i in range(8):
            bit((b >> (7 - i)) & 1)
        bit(ack)

    for x in txns:
        kind, a, r = x[:3]
        at(0, SDA, 0)                       # START
        at(2, SCL, 0)
        t[0] += 2 * q
        byte(a << 1)
        byte(r)
        if kind == "w":
            byte(x[3])
        else:
            at(1, SDA, 1)                   # repeated START
            at(2, SCL, 1)
            at(4, SDA, 0)
            at(6, SCL, 0)
            t[0] += 6 * q
            byte((a << 1) | 1)
            byte(0xFF, ack=1)               # released: the expander drives; then NACK
        at(1, SDA, 0)                       # STOP
        at(2, SCL, 1)
        at(4, SDA, 1)
        t[0] += 8 * q
    return ev, int(t[0] + 20e-6 * clk_hz)


class _Bus:
    """A two-line open-drain bus for the self-checks: the judge's controller
    and the expander model, with the Rig interface the model uses."""

    def __init__(self, clk_hz):
        self.clk_hz, self.cycle, self.m = clk_hz, 0, None
        self.ext = {SCL: 1, SDA: 1}
        self.mst = {SCL: 1, SDA: 1}

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def level(self, pin):
        return self.ext[pin] & self.mst[pin]

    def set_ext(self, pin, v):
        self.ext[pin] = 1 if v else 0


def model_run(txns, clk_hz, bus_hz=BUS_HZ):
    """({name: edges}, t_end, model): the judge's controller and expander."""
    ev, t_end = controller_edges(txns, clk_hz, bus_hz)
    ev.sort(key=lambda e: e[0])
    bus = _Bus(clk_hz)
    tgt = Tca6408a()
    rec = {SCL: [(0, 1)], SDA: [(0, 1)]}
    i = 0
    for c in range(t_end):
        bus.cycle = c
        while i < len(ev) and ev[i][0] <= c:
            bus.mst[ev[i][1]] = ev[i][2]
            i += 1
        tgt(bus)
        for p in (SCL, SDA):
            v = bus.level(p)
            if rec[p][-1][1] != v:
                rec[p].append((c, v))
    return {"scl": rec[SCL], "sda": rec[SDA]}, t_end, tgt


# ---------------------------------------------------------------- checks

def decoded(vcd):
    """(tca6408a texts, i2c Address/data texts, problems)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "rror" in a.row
                or "arning" in a.text or "rror" in a.text]
    tca = [a.text for a in anns if a.pd.startswith("tca6408a") and a.row == "Registers"]
    i2c = [a.text for a in anns if a.pd.startswith("i2c") and a.row == "Address/data"]
    return tca, i2c, problems


def judge_decode(vcd, txns):
    tca, i2c, problems = decoded(vcd)
    want_tca, want_i2c, _ = expected(txns)
    assert not problems, "warning annotations: %s" % [(a.pd, a.row, a.text) for a in problems[:5]]
    assert i2c == want_i2c, "i2c read %s\nexpected %s" % (i2c[:40], want_i2c[:40])
    assert tca == want_tca, "tca6408a read %s\nexpected %s" % (tca, want_tca)


def limit(ns, clk_hz):
    """A limit of `ns` in whole cycles (rounded up)."""
    return -(-int(ns) * int(clk_hz) // 1_000_000_000)


def timing_problems(scl, sda, clk_hz, t_end):
    """The Standard-mode limits the decoder does not check, measured on the
    pads in cycles (TASK.md): SCL high, low and period; START hold, repeated
    START setup, STOP setup, bus free time, data setup; SDA changes while SCL
    is high only as START or STOP; the bus idle at the end."""
    L = {k: limit(v, clk_hz) for k, v in dict(high=T_HIGH, low=T_LOW, period=T_PERIOD, hd_sta=T_HD_STA,
                                               su_sta=T_SU_STA, su_sto=T_SU_STO, buf=T_BUF,
                                               su_dat=T_SU_DAT).items()}
    ev = sorted([(c, 0, v) for c, v in scl[1:]] + [(c, 1, v) for c, v in sda[1:]])
    bad = []
    lv = {0: scl[0][1], 1: sda[0][1]}
    if lv != {0: 1, 1: 1}:
        bad.append("the bus is not idle (both lines high) at reset")
    last_rise = last_fall = last_stop = last_start = None
    pend_dat = []           # SDA changes while SCL low, waiting for the next SCL rise
    first = True
    for c, pin, v in ev:
        lv[pin] = v
        if first and not (pin == 1 and v == 0 and lv[0] == 1):
            bad.append("cycle %d: the first edge is not a START (SDA falling while SCL is high)" % c)
        first = False
        if pin == 0 and v == 1:
            for d in pend_dat:
                if c - d < L["su_dat"]:
                    bad.append("cycle %d: data setup %d < %d cycles" % (d, c - d, L["su_dat"]))
            pend_dat = []
            if last_fall is not None and c - last_fall < L["low"]:
                bad.append("cycle %d: SCL low %d < %d cycles" % (last_fall, c - last_fall, L["low"]))
            if last_rise is not None and c - last_rise < L["period"]:
                bad.append("cycle %d: SCL period %d < %d cycles" % (last_rise, c - last_rise, L["period"]))
            last_rise = c
        elif pin == 0 and v == 0:
            if last_rise is not None and c - last_rise < L["high"]:
                bad.append("cycle %d: SCL high %d < %d cycles" % (last_rise, c - last_rise, L["high"]))
            if last_start is not None and c - last_start < L["hd_sta"]:
                bad.append("cycle %d: START hold %d < %d cycles" % (last_start, c - last_start, L["hd_sta"]))
            last_start = None
            last_fall = c
        elif lv[0] == 0:
            pend_dat.append(c)
        elif v == 0:                                       # START
            if last_stop is not None and (last_rise is None or last_stop > last_rise):
                if c - last_stop < L["buf"]:
                    bad.append("cycle %d: bus free %d < %d cycles" % (last_stop, c - last_stop, L["buf"]))
            elif last_rise is not None and c - last_rise < L["su_sta"]:
                bad.append("cycle %d: repeated START setup %d < %d cycles" % (c, c - last_rise, L["su_sta"]))
            last_start = c
        else:                                              # STOP
            if last_rise is not None and c - last_rise < L["su_sto"]:
                bad.append("cycle %d: STOP setup %d < %d cycles" % (c, c - last_rise, L["su_sto"]))
            last_stop = c
    if lv != {0: 1, 1: 1}:
        bad.append("the bus is not idle (both lines high) at the end of the run")
    return bad


def broken_edges(sda, scl):
    """SDA inverted for one bit cell: bit 4 (from the MSB) of the first
    transaction's third byte, from the SCL fall before its clock to the fall
    after it."""
    falls = [c for c, v in scl if v == 0 and c > 0]
    return pj.invert(sda, falls[21], falls[22])


# ---------------------------------------------------------------- runs

_RUNS = {}


def run_fw(clk_hz, path=None, txns=None):
    """(rig, transactions, model) of the firmware; cached per clock."""
    key = (clk_hz, path)
    if path is None and key in _RUNS:
        return _RUNS[key]
    txns = txns or messages()
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    tgt = rig.add(Tca6408a())
    rig.send(host_bytes(txns))
    rig.run(cycles=run_cycles(clk_hz, len(txns)))
    if path is None:
        _RUNS[key] = (rig, txns, tgt)
    return rig, txns, tgt


def _need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("firmware %s does not exist yet" % pj.fw_path(FW))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tca6408a_fits(clk_hz):
    _need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    # no LATE, UNBOUNDED or LIMIT line, waived or not, at this clock and with no -D
    p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"),
                        pj.fw_path(FW), "--check-timing"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    for text in (report, p.stdout + p.stderr):
        bad = [ln for ln in text.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
        assert not bad, "check-timing: %s" % bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tca6408a_decodes(clk_hz, tmp_path):
    _need_fw()
    rig, txns, tgt = run_fw(clk_hz)
    judge_decode(rig.vcd(tmp_path / "bus.vcd", PINS), txns)
    _, _, want_out = expected(txns)
    assert rig.out[0] == want_out, "outbox %s, expected %s" % (bytes(rig.out[0]).hex(), bytes(want_out).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_tca6408a_timing(clk_hz):
    _need_fw()
    rig, txns, tgt = run_fw(clk_hz)
    assert not tgt.errors, tgt.errors[:5]
    bad = timing_problems(rig.edges(SCL), rig.edges(SDA), clk_hz, rig.cycle)
    assert not bad, bad[:8]


@pj.need_sigrok()
def test_tca6408a_broken(tmp_path):
    _need_fw()
    rig, txns, _ = run_fw(pj.CLOCKS[0])
    broken = broken_edges(rig.edges(SDA), rig.edges(SCL))
    tca, i2c, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}))
    want_tca, want_i2c, _ = expected(txns)
    assert tca != want_tca and i2c != want_i2c


@pj.need_sigrok()
def test_tca6408a_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    txns = messages()
    sig, t_end, tgt = model_run(txns, clk)
    assert not tgt.errors, tgt.errors[:5]
    assert not timing_problems(sig["scl"], sig["sda"], clk, t_end)
    assert t_end <= run_cycles(clk, len(txns))
    judge_decode(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end), txns)
    assert [x[3] for x in tgt.log if x[0] == "r"] == expected(txns)[2]
    broken = broken_edges(sig["sda"], sig["scl"])
    tca, i2c, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"scl": sig["scl"], "sda": broken}, t_end))
    assert tca != expected(txns)[0] and i2c != expected(txns)[1]
    # the timing check refuses a controller at 125 kHz
    fast, t_fast, _ = model_run(txns[:2], clk, bus_hz=125_000)
    assert timing_problems(fast["scl"], fast["sda"], clk, t_fast)


@pj.need_sigrok()
def test_tca6408a_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, txns, _ = run_fw(pj.CLOCKS[0], str(null))
    with pytest.raises(AssertionError):
        judge_decode(rig.vcd(tmp_path / "n.vcd", PINS), txns)


# ---------------------------------------------------------------- RTL and bench

RTL_TXNS = [("w", 0x20, 3, 0xF0), ("w", 0x20, 1, 0xA6), ("r", 0x20, 0)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py): configure the low nibble as outputs, set
    them, read the input port. The expander model is in `models`, so the
    bench, which cannot run it, refuses this case."""
    clk = clk_hz
    txns = list(RTL_TXNS)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            judge_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), txns)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(txns), models=[Tca6408a()],
                cycles=run_cycles(clk, len(txns)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_tca6408a_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    _need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
