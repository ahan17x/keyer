"""Judge for catalogue protocol T2-59, `mlx90614` (Melexis MLX90614 infrared
thermometer, SMBus): Keyer is the bus master that writes the readings
sigrok's `mlx90614` decoder shows. Task sheet: TASK.md beside this file
(the writer's only description); sources and facts: facts.md (KT59.n).

The decoder stacks on `i2c`. It waits for a repeated START, then an address
byte with the write bit, then takes the next two DATA WRITE bytes as a
16-bit reading (low byte first) and shows it on the third DATA WRITE byte as
reading * 0.02 K and as degrees Celsius (KT59.10). So every reading is one
transaction (KT59.10, KT59.11):

    S  B4 A  07 A  Sr  B4 A  LSB A  MSB A  PEC A  P

address 0x5A with the write bit (KT59.3), the RAM command 0x07 (Tobj1,
KT59.4), the reading, and the SMBus PEC, a CRC-8 with polynomial
x^8 + x^2 + x + 1 over the five bytes (KT59.6). SCL is uio4 and SDA uio5,
open drain with pull-ups. The judge's device model acknowledges every byte;
rtl_case runs with no device (every byte NACKed), which the bench can
record as well.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, --check-timing at 0 faults and
  no LATE, UNBOUNDED or LIMIT line (also with no -D);
- decodes: the readings, the PEC and the whole i2c byte sequence, no
  warning annotation; Keyer never drives a line high and releases SDA in
  every acknowledge slot;
- timing: the SMBus 100 kHz class limits on the edges (TASK.md T1 to T9);
- broken: one inverted SDA bit changes the reading the decoder shows;
- self-checks: the judge's own waveform passes, a broken copy and a fast
  copy fail, the device model acknowledges, a halting firmware fails.
"""

import functools
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "mlx90614.s"
SCL = 4                    # uio4, bench pin 4
SDA = 5                    # uio5, bench pin 5
PINS = {"scl": SCL, "sda": SDA}
ADDR = 0x5A                # KT59.3: factory default slave address
CMD = 0x07                 # KT59.4: RAM address 0x07, Tobj1
STACK = ["i2c:scl=scl:sda=sda", "mlx90614"]

START_NS = 200_000         # run length: 0.2 ms to start ...
READING_NS = 1_500_000     # ... plus 1.5 ms per reading (TASK.md "Runs")
DEV_NS = 1_000             # the device model pulls/releases SDA 1 us after SCL falls

# TASK.md T1 to T8, in ns (KT59.1, KT59.7, KT59.8)
PERIOD_MIN, PERIOD_MAX = 10_000, 20_000
T_LOW = 4_700
T_HIGH_MIN, T_HIGH_MAX = 4_000, 50_000
T_HD_STA = 4_000
T_SU_STA = 4_700
T_SU_STO = 4_000
T_BUF = 4_700
T_HD_DAT = 300
T_SU_DAT = 250


def readings():
    """The decode runs' readings: the datasheet's example value, both ends of
    the range, then random 16-bit values (fixed seed)."""
    rng = random.Random(59)
    return [0x3AD2, 0x0000, 0xFFFF] + [rng.randrange(0x10000) for _ in range(9)]


def inbox(vals):
    out = []
    for v in vals:
        out += [v & 0xFF, v >> 8]
    return out


def pec(data):
    """SMBus PEC (KT59.6): CRC-8, x^8 + x^2 + x + 1, initial 0, MSB first."""
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def frame(v):
    """The bytes of one reading's transaction: (first part, after Sr)."""
    lsb, msb = v & 0xFF, v >> 8
    aw = ADDR << 1
    return [aw, CMD], [aw, lsb, msb, pec([aw, CMD, aw, lsb, msb])]


def expected(vals, ack="ACK"):
    """(i2c Address/data texts, [kelvin text], [celsius text]) the stack
    shows for these readings: the decoder's own formula (KT59.10)."""
    toks, kel, cel = [], [], []
    for v in vals:
        a, b = frame(v)
        toks += ["Start", "Address write: %02X" % ADDR, "Write", ack, "Data write: %02X" % a[1], ack,
                 "Start repeat", "Address write: %02X" % ADDR, "Write", ack]
        for x in b[1:]:
            toks += ["Data write: %02X" % x, ack]
        toks += ["Stop"]
        kelvin = v * 0.02
        kel.append("Temperature: %3.2f K" % kelvin)
        cel.append("Temperature: %3.2f °C" % (kelvin - 273.15))
    return toks, kel, cel


def decoded(vcd):
    """(i2c Address/data texts, kelvin texts, celsius texts, problems)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text]
    toks = [a.text for a in anns if a.pd.startswith("i2c") and a.row == "Address/data"]
    kel = [a.text for a in anns if a.pd.startswith("mlx90614") and a.row.endswith("/ K")]
    cel = [a.text for a in anns if a.pd.startswith("mlx90614") and a.row.endswith("°C")]
    return toks, kel, cel, problems


def run_cycles(n, clk_hz):
    return int(round((START_NS + n * READING_NS) * clk_hz / 1e9))


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(vals, clk_hz, quarter_ns=2_500, ack=True):
    """The judge's own master (and acknowledging device) as edge lists: SCL
    in quarter periods (2.5 us: 100 kHz), data set a quarter after SCL falls,
    5 us START hold, repeated-START setup and STOP setup, 10 us between
    transactions. Returns (scl, sda, t_end) in cycles."""
    q = int(round(quarter_ns * clk_hz / 1e9))
    scl, sda = [(0, 1)], [(0, 1)]
    t = 4 * q

    def put(line, v):
        if line[-1][1] != v:
            line.append((t, v))

    def byte(b):
        nonlocal t
        for i in range(9):
            bit = (b >> (7 - i)) & 1 if i < 8 else (0 if ack else 1)
            t += q
            put(sda, bit)
            t += q
            put(scl, 1)
            t += 2 * q
            put(scl, 0)

    for v in vals:
        first, second = frame(v)
        put(sda, 0)                      # S
        t += 2 * q
        put(scl, 0)
        for b in first:
            byte(b)
        t += q                           # Sr
        put(sda, 1)
        t += q
        put(scl, 1)
        t += 2 * q
        put(sda, 0)
        t += 2 * q
        put(scl, 0)
        for b in second:
            byte(b)
        t += q                           # P
        put(sda, 0)
        t += q
        put(scl, 1)
        t += 2 * q
        put(sda, 1)
        t += 4 * q
    return scl, sda, t


# ---------------------------------------------------------------- the device on the bus

class Device:
    """The MLX90614 side, written against the Rig interface (rig.m,
    rig.cycle, rig.level, rig.set_ext, rig.cycles): after a START or
    repeated START it counts SCL rises; it acknowledges an address byte of
    0x5A (either direction) and every later byte of that transaction by
    pulling SDA low 1 us after the eighth SCL fall and releasing it 1 us
    after the ninth (KT59.12). It never stretches SCL.

    With monitor=True it also records where Keyer drives SCL or SDA high
    (uio_oe and uio_out both set) and any acknowledge slot (ninth SCL rise)
    in which Keyer drives SDA."""

    def __init__(self, monitor=False):
        self.monitor = monitor
        self.prev = None
        self.state = "idle"         # idle, addr, data, ignore
        self.nbits = 0
        self.byte = 0
        self.pulling = False
        self.action = None          # (cycle, ext level)
        self.violations = []
        self.acks = 0

    def _note(self, rig, what):
        if len(self.violations) < 20:
            self.violations.append("cycle %d: %s" % (rig.cycle, what))

    def __call__(self, rig):
        c = rig.cycle
        if self.action and c >= self.action[0]:
            rig.set_ext(SDA, self.action[1])
            self.pulling = self.action[1] == 0
            self.action = None
        s, d = rig.level(SCL), rig.level(SDA)
        if self.monitor:
            oe, out = rig.m.uio_oe, rig.m.uio_out
            for name, p in (("SCL", SCL), ("SDA", SDA)):
                if (oe >> p) & 1 and (out >> p) & 1:
                    self._note(rig, "Keyer drives %s high" % name)
        if self.prev is not None:
            ps, pd = self.prev
            if ps == 1 and s == 1 and pd != d and not self.pulling:
                if d == 0:                                   # START or repeated START
                    self.state, self.nbits, self.byte = "addr", 0, 0
                else:                                        # STOP
                    self.state = "idle"
            elif ps == 0 and s == 1 and self.state != "idle":
                self.nbits += 1
                if self.nbits <= 8:
                    self.byte = (self.byte << 1) | d
                elif self.monitor and (rig.m.uio_oe >> SDA) & 1:
                    self._note(rig, "Keyer drives SDA in an acknowledge slot")
            elif ps == 1 and s == 0 and self.state != "idle":
                if self.nbits == 8:
                    if self.state == "addr":
                        self.state = "data" if self.byte >> 1 == ADDR else "ignore"
                    if self.state == "data":
                        self.action = (c + rig.cycles(DEV_NS), 0)
                        self.acks += 1
                elif self.nbits >= 9:
                    if self.pulling or (self.action and self.action[1] == 0):
                        self.action = (c + rig.cycles(DEV_NS), 1)
                    self.nbits, self.byte = 0, 0
        self.prev = (s, d)


# ---------------------------------------------------------------- timing

def timing_problems(scl, sda, clk_hz):
    """TASK.md T1 to T9 on the edge lists (cycle, level) of SCL and SDA as
    they are on the wire. Returns (problems, transactions)."""
    us = lambda cyc: cyc * 1e6 / clk_hz             # noqa: E731
    lim = lambda ns: ns * clk_hz / 1e9               # noqa: E731
    out = []
    if scl[0][1] != 1 or sda[0][1] != 1:
        out.append("T9: a line is low at the start of the recording")
    ev = sorted([(c, 0, v) for c, v in scl[1:]] + [(c, 1, v) for c, v in sda[1:]])
    lv = [scl[0][1], sda[0][1]]
    cyc_of = {}
    for c, line, _ in ev:
        cyc_of.setdefault(c, set()).add(line)
    in_txn = False
    rise = fall = last_rise_txn = last_start = last_stop = None
    last_data_edge = None
    txns = 0

    def bad(c, msg):
        if len(out) < 30:
            out.append("cycle %d (%.3f us): %s" % (c, us(c), msg))

    for c, line, v in ev:
        if len(cyc_of[c]) > 1 and line == 1:
            bad(c, "T8: SDA changes in the same cycle as SCL")
        lv[line] = v
        if line == 0 and v == 1:                                     # SCL rises
            if not in_txn:
                bad(c, "T9: SCL rises outside a transaction")
            if fall is not None and c - fall < lim(T_LOW):
                bad(c, "T2: SCL low %.3f us < 4.7 us" % us(c - fall))
            if last_data_edge is not None and fall is not None and last_data_edge > fall \
                    and c - last_data_edge < lim(T_SU_DAT):
                bad(c, "T8: SDA set up %.3f us before SCL rises < 0.25 us" % us(c - last_data_edge))
            if in_txn and last_rise_txn is not None:
                p = c - last_rise_txn
                if p < lim(PERIOD_MIN) or p > lim(PERIOD_MAX):
                    bad(c, "T1: SCL rise to rise %.3f us, not 10 to 20 us" % us(p))
            rise = c
            if in_txn:
                last_rise_txn = c
        elif line == 0:                                              # SCL falls
            if not in_txn:
                bad(c, "T9: SCL falls outside a transaction")
            if rise is not None:
                h = c - rise
                if h < lim(T_HIGH_MIN) or h > lim(T_HIGH_MAX):
                    bad(c, "T3: SCL high %.3f us, not 4.0 to 50 us" % us(h))
            if last_start is not None and (rise is None or last_start > rise) \
                    and c - last_start < lim(T_HD_STA):
                bad(c, "T4: START hold %.3f us < 4.0 us" % us(c - last_start))
            fall = c
        elif lv[0] == 0:                                             # SDA, SCL low
            if not in_txn:
                bad(c, "T9: SDA changes outside a transaction")
            if fall is not None and c - fall < lim(T_HD_DAT):
                bad(c, "T8: SDA changes %.3f us after SCL falls < 0.3 us" % us(c - fall))
            last_data_edge = c
        elif v == 0:                                                 # START / repeated START
            if in_txn:
                if rise is not None and c - rise < lim(T_SU_STA):
                    bad(c, "T5: repeated START setup %.3f us < 4.7 us" % us(c - rise))
            else:
                if last_stop is not None and c - last_stop < lim(T_BUF):
                    bad(c, "T7: bus free %.3f us < 4.7 us" % us(c - last_stop))
                in_txn, last_rise_txn = True, None
                txns += 1
            last_start = c
        else:                                                        # STOP
            if not in_txn:
                bad(c, "T9: SDA rises with SCL high outside a transaction")
            elif rise is not None and c - rise < lim(T_SU_STO):
                bad(c, "T6: STOP setup %.3f us < 4.0 us" % us(c - rise))
            in_txn = False
            last_stop = c
    if in_txn or lv != [1, 1]:
        out.append("T9: the recording ends inside a transaction or with a line low")
    return out, txns


# ---------------------------------------------------------------- running the firmware

def fw_file():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist: the firmware has not been handed in" % path
    return path


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, path=None):
    vals = readings()
    rig = pj.Rig(path or fw_file(), clk_hz)
    dev = rig.add(Device(monitor=True))
    rig.send(inbox(vals))
    rig.run(cycles=run_cycles(len(vals), clk_hz))
    return rig, dev, vals


def timing_lines(path, clk_hz=None):
    """keyerasm --check-timing; with clk_hz None, no -D (the file's own .equ)."""
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    if clk_hz is not None:
        cmd[3:3] = ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    text = (p.stdout + p.stderr).strip()
    return p.returncode == 0, text


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (None,))
def test_mlx90614_fits(clk_hz):
    path = fw_file()
    _, _, words = pj.assemble(path, clk_hz or pj.CLOCKS[0])
    assert words <= 256, "%d words" % words
    ok, report = timing_lines(path, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "--check-timing (%s) shows %s" % (clk_hz or "no -D", bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mlx90614_decodes(clk_hz, tmp_path):
    rig, dev, vals = run_fw(clk_hz)
    toks, kel, cel, problems = decoded(rig.vcd(tmp_path / "d.vcd", PINS))
    want_t, want_k, want_c = expected(vals)
    assert not problems, problems[:5]
    assert kel == want_k, "sent %s, mlx90614 showed %s" % (want_k, kel)
    assert cel == want_c, "sent %s, mlx90614 showed %s" % (want_c, cel)
    assert toks == want_t, "i2c: expected %s ... got %s ..." % (want_t[:40], toks[:40])
    assert not dev.violations, dev.violations


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mlx90614_timing(clk_hz):
    rig, dev, vals = run_fw(clk_hz)
    problems, txns = timing_problems(rig.edges(SCL), rig.edges(SDA), clk_hz)
    assert not problems, problems
    assert txns == len(vals), "%d transactions for %d readings" % (txns, len(vals))
    assert not dev.violations, dev.violations
    assert dev.acks == 6 * len(vals), "the device acknowledged %d bytes" % dev.acks


def lsb_bit_window(scl_edges, k=0):
    """[c0, c1): from the middle of the SCL low before data bit k of the first
    reading's low byte (the 29th SCL rise: 2 x 9 before the Sr, its own, 9
    for the address) to the middle of the SCL low after it. Inverting SDA
    there flips that bit and adds SDA edges only while SCL is low."""
    rises = [c for c, v in scl_edges if v == 1 and c > 0]
    falls = [c for c, v in scl_edges if v == 0 and c > 0]
    assert len(rises) > 29 + k, "only %d SCL rises in the recording" % len(rises)
    r = rises[28 + k]
    f0 = max(x for x in falls if x < r)
    f1 = min(x for x in falls if x > r)
    r1 = rises[29 + k]
    return (f0 + r) // 2, (f1 + r1) // 2


@pj.need_sigrok()
def test_mlx90614_broken(tmp_path):
    rig, _, vals = run_fw(pj.CLOCKS[0])
    e = rig.edges(SDA)
    c0, c1 = lsb_bit_window(rig.edges(SCL))
    broken = pj.invert(e, c0, c1)
    _, kel, _, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}))
    assert kel != expected(vals)[1]


# ---------------------------------------------------------------- self-checks (no firmware)

@pj.need_sigrok()
def test_mlx90614_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    vals = readings()
    scl, sda, t_end = model_edges(vals, clk)
    want_t, want_k, want_c = expected(vals)
    toks, kel, cel, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"scl": scl, "sda": sda}, t_end))
    assert (toks, kel, cel, problems) == (want_t, want_k, want_c, [])
    problems, txns = timing_problems(scl, sda, clk)
    assert not problems and txns == len(vals), problems
    assert t_end <= run_cycles(len(vals), clk)
    c0, c1 = lsb_bit_window(scl)
    broken = pj.invert(sda, c0, c1)
    _, kel, _, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"scl": scl, "sda": broken}, t_end))
    assert kel != want_k
    # the timing check refuses 125 kHz and a STOP with no setup
    fscl, fsda, _ = model_edges(vals[:1], clk, quarter_ns=2_000)
    assert any(p.startswith("cycle") and "T1" in p for p in timing_problems(fscl, fsda, clk)[0])
    last_rise = max(c for c, v in scl if v == 1)
    early = sda[:-1] + [(last_rise + clk // 1_000_000, 1)]      # the last STOP 1 us after SCL rises
    assert any("T6" in p for p in timing_problems(scl, early, clk)[0])


class _FakeRig:
    """A master's edge lists on open-drain lines with Device on them: the
    Rig interface Device uses, without a Keyer."""

    class _M:
        uio_oe = 0
        uio_out = 0

    def __init__(self, scl, sda, clk_hz):
        self.clk_hz, self.m = clk_hz, self._M()
        self.src = {SCL: scl, SDA: sda}
        self.idx = {SCL: 0, SDA: 0}
        self.ext = {SCL: 1, SDA: 1}
        self.cycle = 0

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def master(self, pin):
        e, i = self.src[pin], self.idx[pin]
        while i + 1 < len(e) and e[i + 1][0] <= self.cycle:
            i += 1
        self.idx[pin] = i
        return e[i][1]

    def level(self, pin):
        return self.master(pin) & self.ext[pin]

    def set_ext(self, pin, v):
        self.ext[pin] = 1 if v else 0


@pj.need_sigrok()
def test_mlx90614_selfcheck_device(tmp_path):
    """The device model acknowledges every byte of the judge's own master
    (acknowledge slots released), within the timing rules."""
    clk = pj.CLOCKS[0]
    vals = readings()[:3]
    scl, sda, t_end = model_edges(vals, clk, ack=False)
    rig = _FakeRig(scl, sda, clk)
    dev = Device()
    wire = [(0, 1)]
    while rig.cycle < t_end:
        dev(rig)
        v = rig.level(SDA)
        if v != wire[-1][1]:
            wire.append((rig.cycle, v))
        rig.cycle += 1
    assert dev.acks == 6 * len(vals)
    problems, txns = timing_problems(scl, wire, clk)
    assert not problems and txns == len(vals), problems
    toks, kel, cel, problems = decoded(pj.write_vcd(tmp_path / "dv.vcd", clk, {"scl": scl, "sda": wire}, t_end))
    assert (toks, kel, cel, problems) == expected(vals) + ([],)


@pj.need_sigrok()
def test_mlx90614_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, _, vals = run_fw(pj.CLOCKS[0], str(null))
    toks, kel, cel, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert (toks, kel, cel) != expected(vals)


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): one reading, no device
    on the bus (the pull-ups NACK every byte; the bench has no stimulus).
    SCL runs at 50 to 100 kHz at any core clock."""
    clk = clk_hz
    vals = [0x3AD2]                         # KT59.5: the datasheet's example reading

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            toks, kel, cel, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        want_t, want_k, want_c = expected(vals, ack="NACK")
        assert not problems, problems[:5]
        assert (kel, cel) == (want_k, want_c), "sent %s, mlx90614 showed %s" % (want_k, kel)
        assert toks == want_t, "i2c: expected %s, got %s" % (want_t, toks)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(vals), models=[],
                cycles=run_cycles(len(vals), clk), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_mlx90614_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    fw_file()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
