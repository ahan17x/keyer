"""Judge T2-21, `lm75` (tier 2): Keyer as a National (now TI) LM75
temperature sensor, an I2C slave at address 0x48 answering reads of its
temperature register. The judge plays the bus master with a Python model on
the pins and decodes the bus with sigrok's `i2c` and, stacked on it, `lm75`
at the pinned commit (facts: facts.md, KT21.*).

Why the sensor: the pinned `lm75` decoder never changes its register
pointer (`self.reg` stays 0x00), so every data byte is read as the
temperature register, and a write shows the warning "The temperature
register is read-only!". The only traffic it shows cleanly is a two-byte
read of the temperature, and that content comes from the sensor.

What it checks:
- fits: 60 and 50 MHz, at most 256 words, --check-timing with no -D and at
  60 and 50 MHz exits 0 with no LATE, UNBOUNDED or LIMIT line;
- decodes: the i2c layer reads the whole transaction sequence (START,
  address, ACK/NACK, data bytes, STOP) and lm75 the temperatures sent, with
  no warning annotation, at 100 kHz and 400 kHz;
- timing: each change of the firmware's SDA drive happens while SCL is low,
  after an SCL fall, within tVD;DAT of it; SCL is never driven; SDA is
  never driven high;
- broken: one inverted data bit does not decode to the same;
- self-checks: the judge's own waveform passes (at both slave delay
  limits) and a broken copy fails; a firmware that only halts fails.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "lm75.s"
SCL, SDA = 4, 5                 # uio4, uio5 (bench set, F-007)
PINS = {"scl": SCL, "sda": SDA}
ADDR = 0x48                     # 1001 A2 A1 A0 with A2 = A1 = A0 = 0 (KT21.3)
FOREIGN = (0x49, 0x4C)          # other LM75 addresses on the bus: not ours, NACKed
STACK = ["i2c:scl=scl:sda=sda", "lm75"]

# Master timing per SCL rate, ns (KT21.6, KT21.7): SCL high, SCL low, where
# in the low phase the master changes SDA, the slave's tVD;DAT / tVD;ACK.
BUS = {
    100_000: dict(high=5000, low=5000, mdat=1700, tvd=3450),
    400_000: dict(high=1000, low=1500, mdat=500, tvd=900),
}
LEAD_NS = 50_000                # run start to the first START
GAP_NS = 20_000                 # STOP to the next START (tBUF >= 4.7 us)
TAIL_NS = 20_000                # last STOP to the end of the run


# ---------------------------------------------------------------- content

def reading(half_degrees):
    """The temperature register for a temperature in 0.5 degC steps: 9-bit
    two's complement in D15..D7, D6..D0 = 0 (KT21.4, KT21.5). (msb, lsb)."""
    reg = (half_degrees & 0x1FF) << 7
    return reg >> 8, reg & 0xFF


def readings(n, seed):
    rng = random.Random(seed)
    return [reading(rng.randint(-110, 250)) for _ in range(n)]     # -55.0 .. 125.0 degC


def script(rds, foreign_after=None):
    """The bus transactions: ("own", (msb, lsb)) is a read of 0x48 that
    returns that reading; ("foreign", addr) a read of another address.
    foreign_after: {index of an own read: addr} puts a foreign read after it."""
    out = []
    for i, r in enumerate(rds):
        out.append(("own", r))
        if foreign_after and i in foreign_after:
            out.append(("foreign", foreign_after[i]))
    return out


def decode_main():
    """The decode tests' traffic: 8 readings and two foreign reads."""
    return script(readings(8, 21), {1: FOREIGN[0], 4: FOREIGN[1]})


def inbox(txs):
    return [b for kind, v in txs if kind == "own" for b in v]


def lm75_texts(msb, lsb):
    """What the pinned decoder writes for a two-byte temperature read: its
    own formula (output_temperature), including that it prints the first
    byte unsigned, so -25.0 degC reads as 231.0 degC."""
    celsius = float("%d.%d" % (msb, (lsb >> 7) * 5))
    return ["Temperature: %.1f °C" % celsius, "Temperature: %.1f K" % (celsius + 273.15)]


def expected(txs):
    """(i2c Address/data texts, lm75 texts) for a transaction list."""
    i2c, lm = [], []
    for kind, v in txs:
        if kind == "own":
            msb, lsb = v
            i2c += ["Start", "Address read: %02X" % ADDR, "Read", "ACK",
                    "Data read: %02X" % msb, "ACK", "Data read: %02X" % lsb, "NACK", "Stop"]
            lm += lm75_texts(msb, lsb)
        else:
            i2c += ["Start", "Address read: %02X" % v, "Read", "NACK", "Stop"]
    return i2c, lm


# ---------------------------------------------------------------- the bus plan

def plan(txs, clk_hz, rate):
    """The master's pin events [(cycle, pin, level)], the slave's ideal bit
    windows [(fall, next_fall, level)] (the slave drives `level` from just
    after `fall` to just after `next_fall`), and the run length in cycles."""
    b = BUS[rate]

    def c(ns):
        return int(round(ns * clk_hz / 1e9))
    hi, lo, md = c(b["high"]), c(b["low"]), c(b["mdat"])
    m, s = [], []
    t = c(LEAD_NS)
    for kind, v in txs:
        m.append((t, SDA, 0))                       # START: SDA falls, SCL high
        t += hi
        m.append((t, SCL, 0))
        addr = ((ADDR if kind == "own" else v) << 1) | 1
        slots = [("m", (addr >> (7 - i)) & 1) for i in range(8)]
        if kind == "own":
            msb, lsb = v
            slots += [("s", 0)]                                         # slave ACK
            slots += [("s", (msb >> (7 - i)) & 1) for i in range(8)] + [("m", 0)]   # master ACK
            slots += [("s", (lsb >> (7 - i)) & 1) for i in range(8)] + [("m", 1)]   # master NACK
        else:
            slots += [("m", 1)]                                         # nobody answers
        for who, bit in slots:                      # t: the SCL fall that opens the slot
            if who == "m":
                m.append((t + md, SDA, bit))
            else:
                m.append((t + md, SDA, 1))          # released for the slave
                s.append((t, t + lo + hi, bit))
            m.append((t + lo, SCL, 1))
            m.append((t + lo + hi, SCL, 0))
            t += lo + hi
        m.append((t + md, SDA, 0))                  # STOP: SDA low, SCL high, SDA rises
        m.append((t + lo, SCL, 1))
        m.append((t + lo + hi, SDA, 1))
        t += lo + hi + c(GAP_NS)
    t += c(TAIL_NS) - c(GAP_NS)
    return sorted(m, key=lambda e: e[0]), s, t


def model_edges(txs, clk_hz, rate, delay_ns):
    """The judge's own waveform: the master's plan and an ideal slave that
    changes SDA delay_ns after each SCL fall. ({name: edges}, t_end)."""
    m, s, t_end = plan(txs, clk_hz, rate)
    d = int(round(delay_ns * clk_hz / 1e9))
    pts = sorted({0, t_end} | {e[0] for e in m} | {w[0] + d for w in s} | {w[1] + d for w in s})
    mi, lv = 0, {SCL: 1, SDA: 1}
    out = {"scl": [], "sda": []}
    wi = 0
    for p in pts:
        while mi < len(m) and m[mi][0] <= p:
            lv[m[mi][1]] = m[mi][2]
            mi += 1
        while wi < len(s) and s[wi][1] + d <= p:
            wi += 1
        slave = s[wi][2] if wi < len(s) and s[wi][0] + d <= p else 1
        for name, v in (("scl", lv[SCL]), ("sda", lv[SDA] & slave)):
            if not out[name] or out[name][-1][1] != v:
                out[name].append((p, v))
    return out, t_end


class Master:
    """The bus master on the pins, against the Rig interface only (rig.cycle,
    rig.set_ext, rig.level, rig.m): it plays the plan's events and records
    every change of the core's SDA drive and any drive the bus forbids."""

    def __init__(self, events):
        self.ev = events
        self.i = 0
        self.pull = []              # [(cycle, 1 = core pulls SDA low / 0 = releases)]
        self.bad = []               # [(cycle, what)]
        self._oe = 0

    def __call__(self, rig):
        cy = rig.cycle
        while self.i < len(self.ev) and self.ev[self.i][0] <= cy:
            _, pin, v = self.ev[self.i]
            rig.set_ext(pin, v)
            self.i += 1
        oe = rig.m.uio_oe
        if len(self.bad) < 20:
            if (oe >> SCL) & 1:
                self.bad.append((cy, "the core drives SCL"))
            if (oe >> SDA) & 1 and (rig.m.uio_out >> SDA) & 1:
                self.bad.append((cy, "the core drives SDA high"))
        p = (oe >> SDA) & 1
        if p != self._oe:
            self.pull.append((cy, p))
            self._oe = p


# ---------------------------------------------------------------- judging

def decoded(vcd):
    """(i2c Address/data texts, lm75 temperature texts, problems)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "arning" in a.text]
    i2c = [a.text for a in anns if a.pd.startswith("i2c") and a.row == "Address/data"]
    lm = [a.text for a in anns if a.pd.startswith("lm75") and a.row in ("celsius", "kelvin")]
    return i2c, lm, problems


def assert_decodes(vcd, txs):
    i2c, lm, problems = decoded(vcd)
    want_i2c, want_lm = expected(txs)
    assert not problems, "warning annotations: %s" % [(round(a.start), a.text) for a in problems[:5]]
    assert i2c == want_i2c, "i2c read\n%s\nexpected\n%s" % (i2c, want_i2c)
    assert lm == want_lm, "lm75 read %s, expected %s" % (lm, want_lm)


def need_fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet (the firmware under judgement)" % path)
    return path


def run_fw(clk_hz, rate, txs, path=None):
    m, _, t_end = plan(txs, clk_hz, rate)
    rig = pj.Rig(path or need_fw(), clk_hz)
    master = rig.add(Master(m))
    rig.send(inbox(txs))
    rig.run(cycles=t_end)
    return rig, master


def timing_faults(rig, master, rate):
    """Every change of the core's SDA drive: SCL low at it, an SCL fall
    before it, and at most tVD;DAT after the last fall (KT21.7, KT21.8)."""
    tvd = rig.cycles(BUS[rate]["tvd"])
    scl = rig.edges(SCL)
    faults = list(master.bad)
    for cy, p in master.pull:
        fall = None
        lvl = 1
        for c, v in scl:
            if c > cy:
                break
            lvl = v
            if v == 0:
                fall = c
        what = "pulls SDA low" if p else "releases SDA"
        if lvl != 0:
            faults.append((cy, "%s while SCL is high" % what))
        elif fall is None:
            faults.append((cy, "%s before the first SCL fall" % what))
        elif not 0 < cy - fall <= tvd:
            faults.append((cy, "%s %.0f ns after the SCL fall (limit %d ns)"
                           % (what, rig.ns(cy - fall), BUS[rate]["tvd"])))
    return faults


# ---------------------------------------------------------------- tests

CHECK_FAULT = re.compile(r"^\s*(LATE|UNBOUNDED|LIMIT)\b", re.M)


def _fits(clk_hz):
    path = need_fw()
    _, _, words = pj.assemble(path, clk_hz or pj.CLOCKS[0])
    assert words <= 256, "%d words" % words
    cmd = [sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"), path, "--check-timing"]
    if clk_hz:
        cmd += ["-D", "CLK_HZ=%d" % clk_hz]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    out = (p.stdout + p.stderr).strip()
    assert p.returncode == 0, out
    assert not CHECK_FAULT.search(out), "a LATE, UNBOUNDED or LIMIT line (waived or not):\n" + out


@pytest.mark.parametrize("clk_hz", (None,) + pj.CLOCKS)
def test_lm75_fits(clk_hz):
    _fits(clk_hz)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,rate", [(60_000_000, 100_000), (60_000_000, 400_000),
                                         (50_000_000, 100_000), (50_000_000, 400_000)])
def test_lm75_decodes(clk_hz, rate, tmp_path):
    txs = decode_main()
    rig, _ = run_fw(clk_hz, rate, txs)
    assert_decodes(rig.vcd(tmp_path / "d.vcd", PINS), txs)


@pytest.mark.parametrize("clk_hz,rate", [(60_000_000, 100_000), (60_000_000, 400_000),
                                         (50_000_000, 100_000), (50_000_000, 400_000)])
def test_lm75_timing(clk_hz, rate):
    txs = decode_main()
    rig, master = run_fw(clk_hz, rate, txs)
    faults = timing_faults(rig, master, rate)
    assert not faults, ["cycle %d (%.2f us): %s" % (c, rig.ns(c) / 1000, w) for c, w in faults[:8]]
    assert master.pull, "the core never pulled SDA low"


def _break(edges_scl, edges_sda, clk_hz):
    """Invert SDA across the first data bit (D15) of the first reading: from
    200 ns before its SCL rise to 50 ns after the following SCL fall."""
    rises = [c for c, v in edges_scl if v == 1 and c > 0]
    falls = [c for c, v in edges_scl if v == 0 and c > 0]
    r = rises[9]                                   # rises 0-7 address, 8 ACK, 9 = D15
    f = next(c for c in falls if c > r)
    k = clk_hz / 1e9
    return pj.invert(edges_sda, r - int(200 * k), f + int(50 * k))


@pj.need_sigrok()
def test_lm75_broken(tmp_path):
    clk = pj.CLOCKS[0]
    txs = decode_main()
    rig, _ = run_fw(clk, 100_000, txs)
    broken = _break(rig.edges(SCL), rig.edges(SDA), clk)
    i2c, lm, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": broken}))
    assert (i2c, lm) != expected(txs)


@pj.need_sigrok()
@pytest.mark.parametrize("rate", sorted(BUS))
@pytest.mark.parametrize("edge", ("early", "late"))
def test_lm75_selfcheck_model(rate, edge, tmp_path):
    """The judge's waveform with the slave changing SDA one cycle after each
    SCL fall, and at tVD;DAT (the limits TASK.md gives) decodes; a broken
    copy does not."""
    clk = pj.CLOCKS[0]
    txs = decode_main()
    delay = 1e9 / clk if edge == "early" else BUS[rate]["tvd"]
    sig, t_end = model_edges(txs, clk, rate, delay)
    assert_decodes(pj.write_vcd(tmp_path / "m.vcd", clk, sig, t_end), txs)
    broken = _break(sig["scl"], sig["sda"], clk)
    i2c, lm, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, dict(sig, sda=broken), t_end))
    assert (i2c, lm) != expected(txs)


def test_lm75_selfcheck_plan():
    """The master's plan keeps UM10204's Standard- and Fast-mode minimums
    (KT21.6) and the LM75's 2.5 us SCL period (KT21.2) at both clocks."""
    for clk in pj.CLOCKS:
        for rate, b in BUS.items():
            sm = rate == 100_000
            assert b["high"] >= (4000 if sm else 600) and b["low"] >= (4700 if sm else 1300)
            assert b["high"] + b["low"] >= 2500 and 1e9 / (b["high"] + b["low"]) <= rate
            assert b["mdat"] <= b["tvd"] and b["low"] - b["tvd"] >= (250 if sm else 100)
            assert GAP_NS >= 4700
            txs = decode_main()
            sig, _ = model_edges(txs, clk, rate, b["tvd"])
            # SDA moves while SCL is high only at the STARTs and STOPs
            hi = [c for c, _ in sig["sda"][1:] if [v for cc, v in sig["scl"] if cc <= c][-1] == 1]
            assert len(hi) == 2 * len(txs), len(hi)
            m, s, t_end = plan(txs, clk, rate)
            assert len(s) == 8 * 17 and t_end > m[-1][0]


@pytest.mark.parametrize("prog,fault", [
    ("od uio5\n        clr uio5\n        halt\n", "pulls SDA low while SCL is high"),
    ("oen uio5\n        set uio5\n        halt\n", "drives SDA high"),
    ("oen uio4\n        halt\n", "drives SCL"),
])
def test_lm75_selfcheck_faults(prog, fault, tmp_path):
    """The timing check sees a firmware that pulls SDA before any clock,
    drives SDA high, or drives SCL (fixture programs, not an LM75)."""
    src = tmp_path / "f.s"
    src.write_text("        " + prog)
    rig, master = run_fw(pj.CLOCKS[0], 400_000, decode_main()[:2], str(src))
    faults = timing_faults(rig, master, 400_000)
    assert any(fault in w for _, w in faults), faults[:4]


@pj.need_sigrok()
def test_lm75_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    txs = decode_main()
    rig, _ = run_fw(pj.CLOCKS[0], 100_000, txs, str(null))
    i2c, lm, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert (i2c, lm) != expected(txs)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: two readings and a foreign
    read between them, at 100 kHz. The master is a line model, so the FPGA
    bench (which has no I2C master stimulus) refuses this case."""
    clk = clk_hz
    txs = script([reading(51), reading(-50)], {0: FOREIGN[1]})     # 25.5 and -25.0 degC
    m, _, t_end = plan(txs, clk, 100_000)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            assert_decodes(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), txs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=inbox(txs), models=[Master(m)],
                cycles=t_end, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_lm75_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


@pj.need_sigrok()
def test_lm75_selfcheck_rtl_case(tmp_path):
    """rtl_case()'s check passes on the judge's own waveform of its message
    and fails on a broken copy (no firmware needed)."""
    case = rtl_case()
    clk = case["clk_hz"]
    txs = script([reading(51), reading(-50)], {0: FOREIGN[1]})
    assert inbox(txs) == case["inbox"] and len(case["inbox"]) <= 16
    sig, t_end = model_edges(txs, clk, 100_000, 300)
    assert t_end == case["cycles"] < 200_000

    class Rec:
        clk_hz = clk

        def __init__(self, s):
            self.s = s

        def vcd(self, path, pins, edges=None):
            return pj.write_vcd(path, clk, self.s, t_end)

    case["check"](Rec(sig))
    broken = dict(sig, sda=_break(sig["scl"], sig["sda"], clk))
    with pytest.raises(AssertionError):
        case["check"](Rec(broken))
