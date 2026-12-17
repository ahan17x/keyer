"""Hidden judge, catalogue tier 2, T2-32: `mxc6225xu` (MEMSIC MXC6225XU
two-axis accelerometer), stacked on sigrok's `i2c`.

Keyer is the MXC6225XU: an I2C slave at 7-bit address 0x15 (KT32.4) on SCL =
ui3 (pin 11, input only: the device never stretches the clock, KT32.6) and
SDA = uio4 (pin 4, open drain, pull-up). The judge is the bus master, a
Python model on the pins at Standard-mode, 100 kHz (KT32.1). The host puts
samples of three bytes (XOUT, YOUT, STATUS) in thread 0's inbox; the master
reads them back through the register pointer and repeated START (KT32.7,
KT32.8), writes the DETECTION register 0x03 (KT32.9) (the firmware forwards each byte
written there to its outbox), and probes foreign addresses, which must not
be acknowledged. sigrok's `i2c` then `mxc6225xu` decode the recording.

The writer's sheet is TASK.md; the sources are in facts.md (KT32.n).
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "mxc6225xu.s"
SCL = 8 + 3              # ui3, pin 11: the master's clock, an input to Keyer
SDA = 4                  # uio4, pin 4: open drain, pull-up
PINS = {"scl": SCL, "sda": SDA}
ADDR = 0x15              # 7-bit address (KT32.4)
STACK = ["i2c:scl=scl:sda=sda", "mxc6225xu"]

# The master's Standard-mode timing in ns (KT32.1, KT32.2): every figure is at
# or above the Standard-mode minimum it stands for.
T_HALF = 5000            # SCL low and SCL high: 100 kHz (tLOW >= 4700, tHIGH >= 4000)
T_MDATA = 1000           # the master changes SDA this long after SCL falls
T_SAMPLE = 2500          # the master samples SDA this long after SCL rises
T_BUF = 10000            # bus free time after a STOP (tBUF >= 4700)
T_VD = 3450              # tVD;DAT, tVD;ACK maximum: Keyer's SDA changes (KT32.3)
T_SETTLE = 50000         # a new sample to the first START of its round
T_TAIL = 20000           # the run goes on this long after the last STOP
RTL_T0 = 100000          # rtl_case: the first START, after reset


# ---------------------------------------------------------------- the traffic

def rounds():
    """[(sample, [transaction, ...]), ...]: the host's samples (XOUT, YOUT,
    STATUS) and the master's transactions after each, random content from
    a fixed seed. Transactions: ("read", reg, n), ("write", 3, byte),
    ("probe", address, rw)."""
    rng = random.Random(3232)

    def sample(int_bit):
        return [rng.randrange(256), rng.randrange(256), (rng.randrange(128)) | (0x80 if int_bit else 0)]

    def det():
        return rng.randrange(128)            # PD = 0: the device stays powered up

    def foreign():
        return ADDR ^ (1 << rng.randrange(7))

    return [
        (sample(1), [("read", 0, 3), ("read", 2, 1), ("write", 3, det()), ("probe", foreign(), 0)]),
        (sample(1), [("read", 1, 2), ("probe", foreign(), 1), ("read", 0, 3)]),
        (sample(0), [("write", 3, det()), ("read", 0, 1), ("read", 2, 1), ("read", 1, 1)]),
        (sample(1), [("read", 2, 1), ("read", 0, 3), ("write", 3, det())]),
    ]


def expected(rnds):
    """(i2c texts, [(reg, value)], outbox): what sigrok's two layers must show
    and what the firmware must put in its outbox. STATUS's INT bit (bit 7)
    reads 0 after STATUS has been read, until the next sample (KT32.11)."""
    i2c, regs, out = [], [], []
    for smp, txns in rnds:
        r = list(smp)
        for t in txns:
            if t[0] == "read":
                _, reg, n = t
                i2c += ["Start", "Address write: %02X" % ADDR, "Write", "ACK",
                        "Data write: %02X" % reg, "ACK", "Start repeat",
                        "Address read: %02X" % ADDR, "Read", "ACK"]
                for k in range(n):
                    v = r[reg + k]
                    i2c += ["Data read: %02X" % v, "ACK" if k < n - 1 else "NACK"]
                    regs.append((reg + k, v))
                    if reg + k == 2:
                        r[2] &= 0x7F
                i2c.append("Stop")
            elif t[0] == "write":
                _, reg, v = t
                i2c += ["Start", "Address write: %02X" % ADDR, "Write", "ACK",
                        "Data write: %02X" % reg, "ACK", "Data write: %02X" % v, "ACK", "Stop"]
                regs.append((reg, v & 0x7F))     # the decoder does not show PD (bit 7)
                out.append(v)
            else:
                _, a, rw = t
                i2c += ["Start", ("Address read: %02X" if rw else "Address write: %02X") % a,
                        "Read" if rw else "Write", "NACK", "Stop"]
    return i2c, regs, out


def symbols(txn):
    """A transaction as bus symbols: ("S",), ("Sr",), ("P",), ("M", bit) a bit
    the master drives, ("K", None) a bit Keyer drives (the master releases
    SDA and samples it)."""
    def byte(v):
        return [("M", (v >> (7 - i)) & 1) for i in range(8)]
    K = ("K", None)
    s = [("S",)]
    if txn[0] == "read":
        _, reg, n = txn
        s += byte(ADDR << 1) + [K] + byte(reg) + [K] + [("Sr",)] + byte(ADDR << 1 | 1) + [K]
        for k in range(n):
            s += [K] * 8 + [("M", 0 if k < n - 1 else 1)]
    elif txn[0] == "write":
        _, reg, v = txn
        s += byte(ADDR << 1) + [K] + byte(reg) + [K] + byte(v) + [K]
    else:
        _, a, rw = txn
        s += byte(a << 1 | rw) + [K]
    return s + [("P",)]


def plan(txns):
    """The master's timeline for a list of transactions, starting from an
    idle bus at t = 0 (ns): (actions [(t, pin, level)], slots [(kind, a, b)],
    end time). A slot is an SCL high period: "M" a master's bit and "K" a
    Keyer bit from SCL rise to SCL fall, "C" a START (SDA fall to SCL fall),
    repeated START (SCL rise to SCL fall) or STOP (SCL rise to SDA rise)."""
    acts, slots, t = [], [], 0
    for txn in txns:
        for sym in symbols(txn):
            if sym[0] == "S":                    # from idle: SDA falls, then SCL
                acts += [(t, SDA, 0), (t + T_HALF, SCL, 0)]
                slots.append(("C", t, t + T_HALF))
                t += T_HALF
            elif sym[0] in ("M", "K"):           # t is the SCL fall before this bit
                acts += [(t + T_MDATA, SDA, sym[1] if sym[0] == "M" else 1),
                         (t + T_HALF, SCL, 1), (t + 2 * T_HALF, SCL, 0)]
                slots.append((sym[0], t + T_HALF, t + 2 * T_HALF))
                t += 2 * T_HALF
            elif sym[0] == "Sr":
                acts += [(t + T_MDATA, SDA, 1), (t + T_HALF, SCL, 1),
                         (t + 2 * T_HALF, SDA, 0), (t + 3 * T_HALF, SCL, 0)]
                slots.append(("C", t + T_HALF, t + 3 * T_HALF))
                t += 3 * T_HALF
            else:                                # P
                acts += [(t + T_MDATA, SDA, 0), (t + T_HALF, SCL, 1), (t + 2 * T_HALF, SDA, 1)]
                slots.append(("C", t + T_HALF, t + 2 * T_HALF))
                t += 2 * T_HALF + T_BUF
    return acts, slots, t


# ---------------------------------------------------------------- the master

class Master:
    """The bus master, a line model written against the Rig interface only
    (rig.cycle, rig.level, rig.set_ext, rig.cycles). It holds SCL and SDA
    high from its first call, plays a plan's actions at their cycles, and
    notes where the bus disagrees with it (SDA high while it pulls SDA low:
    a device driving SDA high)."""

    def __init__(self, txns=None, t0_ns=None):
        self.queue = []
        self.slots = []
        self.faults = []
        self.sda = 1
        self.end = None
        self.started = False
        self._pending = (txns, t0_ns) if txns is not None else None

    def begin(self, rig, at_cycle, txns):
        acts, slots, t_end = plan(txns)
        self.queue += [(at_cycle + rig.cycles(t), pin, v) for t, pin, v in acts]
        self.queue.sort(key=lambda a: a[0])
        self.slots += [(k, at_cycle + rig.cycles(a), at_cycle + rig.cycles(b)) for k, a, b in slots]
        self.end = at_cycle + rig.cycles(t_end)

    def idle(self, rig):
        return not self.queue and self.end is not None and rig.cycle >= self.end

    def __call__(self, rig):
        if not self.started:
            self.started = True
            rig.set_ext(SCL, 1)
            rig.set_ext(SDA, 1)
            if self._pending:
                txns, t0 = self._pending
                self.begin(rig, rig.cycles(t0), txns)
        while self.queue and self.queue[0][0] <= rig.cycle:
            _, pin, v = self.queue.pop(0)
            rig.set_ext(pin, v)
            if pin == SDA:
                self.sda = v
        if self.sda == 0 and rig.level(SDA) == 1 and len(self.faults) < 20:
            self.faults.append("cycle %d: SDA high while the master pulls it low" % rig.cycle)


class DriveProbe:
    """Golden model only: Keyer's own drive of SDA each cycle, as an edge
    list of "rel" (released), "low", "high" (pushed high: never allowed)."""

    def __init__(self):
        self.edges = [(0, "rel")]

    def __call__(self, rig):
        m = rig.m
        if (m.uio_oe >> SDA) & 1:
            s = "high" if (m.uio_out >> SDA) & 1 else "low"
        else:
            s = "rel"
        if s != self.edges[-1][1]:
            self.edges.append((rig.cycle, s))


# ---------------------------------------------------------------- checks

_STATUS = re.compile(r"INT = (\d).*SH\[1:0\] = ([01]+).*TILT = (\d).*ORI\[1:0\] = ([01]+).*OR\[1:0\] = ([01]+)", re.S)
_DETECT = re.compile(r"SHM = (\d).*SHTH\[1:0\] = ([01]+).*SHC\[1:0\] = ([01]+).*ORC\[1:0\] = ([01]+)", re.S)


def mxc_value(text):
    """(register, value) from one `mxc6225xu` annotation, or None."""
    t = text.replace("\\n", "\n")
    m = re.match(r"([XY])OUT: (\d+)$", t.strip())
    if m:
        return (0 if m.group(1) == "X" else 1, int(m.group(2)))
    m = _STATUS.search(t)
    if m:
        i, sh, tilt, ori, orr = m.groups()
        return (2, int(i) << 7 | int(sh, 2) << 5 | int(tilt) << 4 | int(ori, 2) << 2 | int(orr, 2))
    m = _DETECT.search(t)
    if m:
        shm, shth, shc, orc = m.groups()
        return (3, int(shm) << 6 | int(shth, 2) << 4 | int(shc, 2) << 2 | int(orc, 2))
    return None


def decode(vcd):
    """pj.decode for this stack (it keeps texts with newlines, FB-016)."""
    return pj.decode(vcd, STACK)


def decoded(vcd):
    """(i2c texts, [(reg, value)], problems) as sigrok's i2c then mxc6225xu
    read the recording. problems: warning or error annotations of either
    layer, and mxc6225xu annotations the judge cannot read."""
    anns = decode(vcd)
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text or "arning" in a.text]
    i2c = [a.text for a in anns if a.pd.startswith("i2c") and a.row == "Address/data"]
    regs = []
    for a in anns:
        if a.pd.startswith("mxc6225xu"):
            v = mxc_value(a.text)
            if v is None:
                problems.append(a)
            else:
                regs.append(v)
    return i2c, regs, problems


def verdict(vcd, rnds):
    """Assert that the recording decodes to the traffic of `rnds`."""
    want_i2c, want_regs, _ = expected(rnds)
    i2c, regs, problems = decoded(vcd)
    assert not problems, "warning, error or unreadable annotations: %s" % problems[:5]
    assert i2c == want_i2c, "i2c read %s\nexpected %s" % (i2c[:60], want_i2c[:60])
    assert regs == want_regs, "mxc6225xu read %s, expected %s" % (regs, want_regs)


def timing_faults(scl_edges, drive_edges, slots, clk_hz, t_end):
    """What the decoder does not check, in cycles. drive_edges: Keyer's own
    SDA drive [(cycle, "rel"|"low"|"high")]. Rules (TASK.md): SDA is never
    pushed high; Keyer changes its SDA drive only while SCL is low, after an
    SCL fall and within tVD = 3.45 us of it (none before the first SCL fall);
    in a SCL high period that is not a Keyer bit (the master's bits, START,
    repeated START, STOP) Keyer leaves SDA released."""
    vd = int(T_VD * clk_hz / 1e9)
    falls = [c for c, v in scl_edges[1:] if v == 0]
    rises = [c for c, v in scl_edges[1:] if v == 1]
    out = []
    for c, s in drive_edges:
        if s == "high":
            out.append("cycle %d: SDA driven high (open drain only)" % c)
        if c == 0:
            continue
        f = max([x for x in falls if x < c], default=None)
        if f is None:
            out.append("cycle %d: SDA drive changes before the first SCL fall" % c)
            continue
        if any(f < r <= c for r in rises):
            out.append("cycle %d: SDA drive changes while SCL is high" % c)
        elif c - f > vd:
            out.append("cycle %d: SDA drive changes %d cycles after SCL fell (at most %d)" % (c, c - f, vd))

    def state(c):
        s = "rel"
        for cc, ss in drive_edges:
            if cc > c:
                break
            s = ss
        return s

    for kind, r, f in slots:
        if kind == "K":
            continue
        bad = [cc for cc, ss in drive_edges if r <= cc < f and ss != "rel"]
        if state(r) != "rel" or bad:
            out.append("cycles %d to %d: SDA driven in a high period that is the master's" % (r, f))
    return out


# ---------------------------------------------------------------- runs

def fw():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet" % path, pytrace=False)
    return path


def run_fw(clk_hz, path=None, rnds=None, probe=False):
    rnds = rnds if rnds is not None else rounds()
    rig = pj.Rig(path or fw(), clk_hz)
    master = rig.add(Master())
    drive = rig.add(DriveProbe()) if probe else None
    for smp, txns in rnds:
        rig.send(smp)
        assert rig.run(until=lambda r: r.pending() == 0, limit=rig.cycles(1e6)), "inbox stayed full"
        master.begin(rig, rig.cycle + rig.cycles(T_SETTLE), txns)
        rig.run(until=master.idle, limit=rig.cycles(1e8))
    rig.run(cycles=rig.cycles(T_TAIL))
    return rig, master, drive


def check_fits(path, clk_hz):
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mxc6225xu_fits(clk_hz):
    path = fw()
    with open(path) as f:
        assert re.search(r"^\s*\.equ\s+CLK_HZ\s*,\s*60000000\b", f.read(), re.M | re.I), \
            ".equ CLK_HZ, 60000000 missing"
    check_fits(path, clk_hz)
    # and with no -D: the file's own CLK_HZ
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    report = p.stdout + p.stderr
    assert p.returncode == 0, report
    assert not [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)], report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mxc6225xu_decodes(clk_hz, tmp_path):
    rnds = rounds()
    rig, master, _ = run_fw(clk_hz, rnds=rnds)
    assert not master.faults, master.faults[:5]
    verdict(rig.vcd(tmp_path / "m.vcd", PINS), rnds)
    _, _, out = expected(rnds)
    assert rig.out[0] == out, "outbox %s, DETECTION bytes written %s" % (bytes(rig.out[0]).hex(), bytes(out).hex())


def test_mxc6225xu_timing():
    rig, master, drive = run_fw(pj.CLOCKS[0], probe=True)
    assert not master.faults, master.faults[:5]
    faults = timing_faults(rig.edges(SCL), drive.edges, master.slots, rig.clk_hz, rig.cycle)
    assert not faults, faults[:10]


@pj.need_sigrok()
def test_mxc6225xu_broken(tmp_path):
    rnds = rounds()
    rig, master, _ = run_fw(pj.CLOCKS[0], rnds=rnds)
    k = first_read_bit(master.slots)
    e = pj.invert(rig.edges(SDA), k[1] - rig.cycles(1000), k[2] + rig.cycles(500))
    with pytest.raises(AssertionError):
        verdict(rig.vcd(tmp_path / "b.vcd", PINS, edges={"sda": e}), rnds)


def first_read_bit(slots):
    """The slot of the first data bit Keyer sends: the read's address byte
    and its acknowledge (nine slots) follow the repeated START, the second
    "C" slot of the plan (the first is the START)."""
    cs = [i for i, s in enumerate(slots) if s[0] == "C"]
    i = cs[1]
    assert all(k == "K" for k, _, _ in slots[i + 9:i + 18])
    return slots[i + 10]


# ---------------------------------------------------------------- self-checks

def model_recording(rnds, clk_hz, slave_ns=1500, lead_ns=T_SETTLE):
    """The judge's own waveform of the traffic: the master's plan with an
    ideal MXC6225XU that changes its SDA drive slave_ns after each SCL fall.
    (scl edges, sda edges, Keyer drive edges, slots, t_end) in cycles."""
    cyc = lambda ns: int(round(ns * clk_hz / 1e9))
    acts, slots, t = [], [], 0
    for smp, txns in rnds:
        t += lead_ns
        a, s, dur = plan(txns)
        acts += [(t + x, p, v) for x, p, v in a]
        slots += [(k, cyc(t + x), cyc(t + y)) for k, x, y in s]
        t += dur
    t_end = cyc(t + T_TAIL)
    # what Keyer drives in each of its bits, in order: 0 (low) or 1 (released)
    kbits = []
    for smp, txns in rnds:
        r = list(smp)
        for txn in txns:
            if txn[0] == "read":
                _, reg, n = txn
                kbits += [0, 0, 0]
                for k in range(n):
                    kbits += [(r[reg + k] >> (7 - i)) & 1 for i in range(8)]
                    if reg + k == 2:
                        r[2] &= 0x7F
            elif txn[0] == "write":
                kbits += [0, 0, 0]
            else:
                kbits += [1]
    kslots = [x for x in slots if x[0] == "K"]
    assert len(kslots) == len(kbits)
    # Keyer's drive: from slave_ns after the SCL fall before its bit to
    # slave_ns after the bit's own SCL fall
    when = {}
    half = cyc(T_HALF)
    for (_, rise, fall), b in zip(kslots, kbits):
        when.setdefault(fall + cyc(slave_ns), "rel")
        when[rise - half + cyc(slave_ns)] = "low" if b == 0 else "rel"
    drive = [(0, "rel")]
    for c in sorted(when):
        if when[c] != drive[-1][1]:
            drive.append((c, when[c]))
    # SCL is the master's; SDA is the wired AND of the master and Keyer
    scl = _dedup([(0, 1)] + [(cyc(x), v) for x, p, v in acts if p == SCL])
    ev = sorted([(cyc(x), 0, v) for x, p, v in acts if p == SDA] + [(c, 1, v) for c, v in drive[1:]])
    m, k, sda = 1, "rel", [(0, 1)]
    for c, who, v in ev:
        if who == 0:
            m = v
        else:
            k = v
        lv = 0 if (m == 0 or k == "low") else 1
        if lv != sda[-1][1]:
            sda.append((c, lv))
    return scl, _dedup(sda), drive, slots, t_end


def _dedup(edges):
    out = []
    for c, v in edges:
        if out and out[-1][1] == v:
            continue
        out.append((c, v))
    return out


class _Recording:
    """A recording that is not a Rig: what rtl_case's check may read of one
    (vcd, ns, cycles, clk_hz), as on the bench."""

    def __init__(self, scl, sda, t_end, clk_hz):
        self.sig, self.t_end, self.clk_hz = {"scl": scl, "sda": sda}, t_end, clk_hz

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        return pj.write_vcd(path, self.clk_hz, self.sig, self.t_end, res_ns)

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        return int(round(ns * self.clk_hz / 1e9))


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_mxc6225xu_selfcheck_model(clk_hz, tmp_path):
    """The judge's own waveform passes the decode and timing checks with
    Keyer's SDA changes 100 ns, 1.5 us and 3.4 us after SCL falls (the
    window TASK.md gives), and fails them when broken."""
    clk = clk_hz
    rnds = rounds()
    for slave_ns in (100, 1500, 3400):
        scl, sda, drive, slots, t_end = model_recording(rnds, clk, slave_ns)
        verdict(pj.write_vcd(tmp_path / ("m%d.vcd" % slave_ns), clk, {"scl": scl, "sda": sda}, t_end), rnds)
        assert not timing_faults(scl, drive, slots, clk, t_end), slave_ns
    # broken copies: one data bit inverted; Keyer too slow after SCL falls
    scl, sda, drive, slots, t_end = model_recording(rnds, clk)
    k = first_read_bit(slots)
    bad = pj.invert(sda, k[1] - int(clk * 1e-6), k[2] + int(clk * 0.5e-6))
    with pytest.raises(AssertionError):
        verdict(pj.write_vcd(tmp_path / "mb.vcd", clk, {"scl": scl, "sda": bad}, t_end), rnds)
    _, _, slow, slots2, t2 = model_recording(rnds, clk, slave_ns=4000)
    assert timing_faults(scl, slow, slots2, clk, t2)
    # a Keyer that also pulls SDA low during the master's bits
    noisy = drive + [(slots[1][1] - 10, "low"), (slots[1][2] + 10, "rel")]
    noisy.sort(key=lambda e: e[0])
    assert timing_faults(scl, noisy, slots, clk, t_end)
    # rtl_case's check, on a recording that is not a Rig
    case = rtl_case(clk)
    smp, txns = [0x7F, 0x81, 0xC6], [("read", 0, 3), ("write", 3, 0x2D)]
    scl, sda, _, _, t_end = model_recording([(smp, txns)], clk, lead_ns=RTL_T0)
    assert t_end <= case["cycles"]
    case["check"](_Recording(scl, sda, case["cycles"], clk))


@pj.need_sigrok()
def test_mxc6225xu_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rnds = rounds()
    rig, _, _ = run_fw(pj.CLOCKS[0], str(null), rnds=rnds)
    with pytest.raises(AssertionError):
        verdict(rig.vcd(tmp_path / "n.vcd", PINS), rnds)


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: one sample in the inbox before
    the run, the master's first START at 100 us, a full read and a
    DETECTION write. check() reads only the recording."""
    sample = [0x7F, 0x81, 0xC6]
    txns = [("read", 0, 3), ("write", 3, 0x2D)]
    rnds = [(sample, txns)]
    _, _, t_end = plan(txns)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            verdict(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), rnds)

    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=list(sample),
                models=[Master(txns, RTL_T0)],
                cycles=int((RTL_T0 + t_end + T_TAIL) * clk_hz / 1e9), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_mxc6225xu_rtl_case():
    case = rtl_case()
    rig = pj.Rig(fw(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
